"""Daily build: AMFI NAVs + scheme master + NAV history -> docs/data.json for the dashboard.

Usage: python pipeline/build_data.py [--cache DIR]
Sources (all public, published by AMFI):
  - Latest NAVs:      https://www.amfiindia.com/spages/NAVAll.txt
  - Scheme master:    https://portal.amfiindia.com/DownloadSchemeData_Po.aspx?mf=0  (launch dates)
  - NAV history:      https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx?frmdt=..&todt=..
"""
import csv, datetime as dt, io, json, os, re, sys, time, urllib.request
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from amfi import classify, norm_key, nicer, clean, option_tags, plan_of, BROAD_ORDER, SUB_ORDER

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAV_URL = 'https://www.amfiindia.com/spages/NAVAll.txt'
MASTER_URL = 'https://portal.amfiindia.com/DownloadSchemeData_Po.aspx?mf=0'
HIST_URL = 'https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx?frmdt={a}&todt={b}'
# Return periods: label -> (days back, annualise?)
PERIODS = {'1M': (30, False), '6M': (182, False), '1Y': (365, False), '3Y': (365 * 3, True), '5Y': (365 * 5, True)}
STALE_DAYS = 30      # no NAV for this long => matured / inactive
NFO_DAYS = 120       # launched within this many days => shown as New / NFO

CACHE = None
if '--cache' in sys.argv:
    CACHE = sys.argv[sys.argv.index('--cache') + 1]
    os.makedirs(CACHE, exist_ok=True)


def fetch(url, name, tries=4):
    if CACHE and os.path.exists(os.path.join(CACHE, name)):
        return open(os.path.join(CACHE, name), 'rb').read().decode('utf-8', errors='replace')
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (mf-dashboard)'})
            raw = urllib.request.urlopen(req, timeout=180).read()
            if CACHE: open(os.path.join(CACHE, name), 'wb').write(raw)
            return raw.decode('utf-8', errors='replace')
        except Exception as e:  # network hiccups: retry with backoff
            last = e
            time.sleep(5 * (i + 1))
    raise RuntimeError(f'failed to fetch {url}: {last}')


def pdate(s):
    s = s.strip()
    for f in ('%d-%b-%Y', '%d-%m-%Y', '%Y-%m-%d'):
        try: return dt.datetime.strptime(s, f).date()
        except ValueError: pass
    return None


def fnum(s):
    try:
        v = float(s.replace(',', ''))
        return v if v > 0 else None
    except (ValueError, AttributeError):
        return None


# ---------- 1. latest NAVs ----------
def parse_navall(text):
    rows, cat, amc = [], None, None
    for l in text.splitlines()[1:]:
        l = l.strip()
        if not l: continue
        if ';' not in l:
            if l.startswith(('Open Ended', 'Close Ended', 'Interval')): cat = l
            else: amc = clean(l)
            continue
        p = [x.strip() for x in l.split(';')]
        if len(p) != 8: continue
        rows.append(dict(amc=amc, cat=cat, code=p[0], name=clean(p[3]), plan=p[4], option=clean(p[5]),
                         nav=fnum(p[6]), date=pdate(p[7])))
    return rows


# ---------- 2. scheme master (launch dates, NFOs) ----------
def parse_master(text):
    out = {}
    rd = csv.reader(io.StringIO(text))
    header = next(rd, None)
    for r in rd:
        if len(r) < 9: continue
        out[r[1].strip()] = dict(amc=clean(r[0]), name=clean(r[2]), type=r[3].strip(), cat=clean(r[4]),
                                 navname=clean(r[5]), launch=pdate(r[7]), closure=pdate(r[8]))
    return out


# ---------- 3. NAV history at past dates ----------
def nav_at(target):
    """Return {code: (nav, date)} using the last NAV on or before `target` (looks back up to 10 days)."""
    a, b = target - dt.timedelta(days=10), target
    fmt = lambda d: d.strftime('%d-%b-%Y')
    text = fetch(HIST_URL.format(a=fmt(a), b=fmt(b)), f'hist_{target.isoformat()}.txt')
    best = {}
    for l in text.splitlines():
        p = l.split(';')
        if len(p) < 8 or not p[0].strip().isdigit(): continue
        d, v = pdate(p[7]), fnum(p[6])
        if not d or not v or d > target: continue
        c = p[0].strip()
        if c not in best or d > best[c][1]: best[c] = (v, d)
    return best


def is_excluded(broad, sub):
    """User asked to drop index funds and fund of funds (ETFs stay)."""
    return broad == 'Fund of Funds' or sub.startswith('Index Funds')


def main():
    rows = parse_navall(fetch(NAV_URL, 'NAVAll.txt'))
    master = parse_master(fetch(MASTER_URL, 'master.csv'))
    latest = max(r['date'] for r in rows if r['date'])
    hist = {k: nav_at(latest - dt.timedelta(days=d)) for k, (d, _) in PERIODS.items()}

    # group NAV lines into unique schemes
    groups = {}
    for r in rows:
        k = (r['amc'], norm_key(r['name']))
        g = groups.setdefault(k, dict(amc=r['amc'], name=r['name'], lines=[]))
        g['name'] = nicer(g['name'], r['name'])
        g['lines'].append(r)

    # schemes in the master that have no NAV yet = NFOs in progress
    nav_codes = {r['code'] for r in rows}
    amc_alias = {}  # master AMC name ("HDFC Asset Management Company Limited") -> NAV file AMC name
    for r in rows:
        m = master.get(r['code'])
        if m: amc_alias.setdefault(m['amc'], r['amc'])

    schemes, managers = [], load_managers()
    cutoff = latest - dt.timedelta(days=STALE_DAYS)
    for g in groups.values():
        lines = g['lines']
        last = max((l['date'] for l in lines if l['date']), default=None)
        newest = max(lines, key=lambda l: l['date'] or dt.date.min)
        broad, sub = classify(newest['cat'], g['name'])
        if is_excluded(broad, sub): continue
        launches = [master[l['code']]['launch'] for l in lines if l['code'] in master and master[l['code']]['launch']]
        launch = min(launches) if launches else None
        plans, opts = set(), set()
        for l in lines:
            pl = plan_of(l['plan'], l['option'], l['name'])
            if pl: plans.add(pl)
            opts |= option_tags(l['option'])

        def pick(plan):
            """The plan's Growth line (else any line of that plan) with a current NAV."""
            c = [l for l in lines if plan_of(l['plan'], l['option'], l['name']) == plan and l['nav']]
            if plan is None:
                c = [l for l in lines if l['nav']]
            gr = [l for l in c if 'Growth' in option_tags(l['option'])]
            c = gr or c
            return max(c, key=lambda l: l['date'] or dt.date.min) if c else None

        def returns(line):
            if not line or not line['nav'] or not line['date']: return {}
            out, prev = {}, line['nav']
            for k, (days, ann) in PERIODS.items():      # walks back in time: 1M, 6M, 1Y, 3Y, 5Y
                h = hist[k].get(line['code'])
                if not h: continue
                # A unit split / consolidation shows up as an implausible jump between two
                # neighbouring points; returns that span it would be wrong, so stop there.
                step = prev / h[0]
                if step > 2.5 or step < 0.4: break
                prev = h[0]
                yrs = (line['date'] - h[1]).days / 365.25
                if yrs <= 0: continue
                ratio = line['nav'] / h[0]
                r = ratio ** (1 / yrs) - 1 if ann else ratio - 1
                out[k] = round(r * 100, 2)
            return out

        d, rg = pick('Direct'), pick('Regular')
        single = None if (d or rg) else pick(None)
        main_line = d or rg or single
        status = 'active' if last and last >= cutoff else 'matured'
        is_new = bool(launch and (latest - launch).days <= NFO_DAYS)
        mgr = managers.get((g['amc'], norm_key(g['name'])))
        schemes.append(dict(
            amc=g['amc'], name=g['name'], broad=broad, sub=sub, status=status, new=is_new,
            launch=launch.isoformat() if launch else None,
            age=round((latest - launch).days / 365.25, 1) if launch else None,
            plans=sorted(plans), options=sorted(opts - {'Unclaimed (admin)'}),
            nav_d=d['nav'] if d else None, nav_r=rg['nav'] if rg else None,
            nav=main_line['nav'] if main_line else None,
            nav_date=main_line['date'].isoformat() if main_line and main_line['date'] else None,
            # single-plan schemes (ETFs, some close-ended): same figures under both toggles
            ret_d=returns(d) if d else returns(single), ret_r=returns(rg) if rg else returns(single),
            code=main_line['code'] if main_line else lines[0]['code'],
            manager=mgr['managers'] if mgr else None,
            last=last.isoformat() if last else None,
        ))

    # NFOs announced in the master that have no NAV yet
    nfo_groups = {}
    for code, m in master.items():
        if code in nav_codes or not m['launch'] or m['launch'] < latest - dt.timedelta(days=NFO_DAYS): continue
        amc = amc_alias.get(m['amc'], m['amc'])
        broad, sub = classify('Open Ended Schemes(' + m['cat'] + ')' if m['type'].lower().startswith('open')
                              else 'Close Ended Schemes(' + m['cat'] + ')', m['name'])
        if is_excluded(broad, sub): continue
        k = (amc, norm_key(m['name']))
        nfo_groups.setdefault(k, dict(amc=amc, name=m['name'], broad=broad, sub=sub, launch=m['launch'],
                                      closure=m['closure'], cat=m['cat']))
    nfos = [dict(amc=v['amc'], name=v['name'], broad=v['broad'], sub=v['sub'], launch=v['launch'].isoformat(),
                 closure=v['closure'].isoformat() if v['closure'] else None)
            for k, v in nfo_groups.items() if k not in groups]

    amc_first = defaultdict(lambda: None)
    for s in schemes:
        if s['launch'] and (amc_first[s['amc']] is None or s['launch'] < amc_first[s['amc']]):
            amc_first[s['amc']] = s['launch']

    data = dict(
        updated=dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).strftime('%d %b %Y, %I:%M %p IST'),
        nav_date=latest.isoformat(), periods=list(PERIODS), broad_order=BROAD_ORDER, sub_order=SUB_ORDER,
        excluded='Index funds and Fund of Funds are excluded.',
        amcs=sorted({s['amc'] for s in schemes}, key=str.lower),
        amc_since={a: v for a, v in amc_first.items()},
        schemes=sorted(schemes, key=lambda s: (s['amc'].lower(), s['name'].lower())),
        nfos=sorted(nfos, key=lambda n: n['launch'], reverse=True),
        manager_coverage=sum(1 for s in schemes if s['manager'] and s['status'] == 'active'),
    )
    out = os.path.join(ROOT, 'docs', 'data.json')
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
    act = [s for s in schemes if s['status'] == 'active']
    print(f"NAV date {latest} | AMCs {len(data['amcs'])} | schemes {len(schemes)} (active {len(act)}) | "
          f"NFOs pending {len(nfos)} | with 1Y return {sum(1 for s in act if '1Y' in (s['ret_d'] or s['ret_r']))} | "
          f"with managers {data['manager_coverage']} | {os.path.getsize(out) // 1024} KB")


def load_managers():
    """data/fund_managers.csv: amc,scheme,managers,source,as_of (compiled from AMC factsheets)."""
    path = os.path.join(ROOT, 'data', 'fund_managers.csv')
    out = {}
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            for r in csv.DictReader(f):
                if r.get('managers'):
                    out[(clean(r['amc']), norm_key(r['scheme']))] = r
    return out


if __name__ == '__main__':
    main()
