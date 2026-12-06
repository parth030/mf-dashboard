"""Parse AMFI NAVAll.txt into unique schemes per AMC, classified into broad class + sub-category."""
import re, json, sys, datetime, collections

DEBT_KW = ('g-sec', 'gsec', 'g sec', 'sdl', 'gilt', 'bond', 'crisil-ibx', 'crisil ibx', 'debt', 'liquid',
           '1d rate', 'overnight', 'money market', 't-bill', 'tbill', 'treasury', 'target maturity', 'income plus')

BROAD_ORDER = ['Equity', 'Debt', 'Hybrid', 'Solution Oriented', 'Index Funds & ETFs', 'Fund of Funds',
               'Close-Ended & Interval', 'Other']

SUB_MAP = {
    # Equity
    'elss': 'ELSS (Tax Saver)', 'elss- tax saver': 'ELSS (Tax Saver)',
    'sectoral': 'Sectoral / Thematic', 'thematic': 'Sectoral / Thematic', 'sectoral/ thematic': 'Sectoral / Thematic',
    'large cap': 'Large Cap', 'mid cap': 'Mid Cap', 'small cap': 'Small Cap', 'large & mid cap': 'Large & Mid Cap',
    'multi cap': 'Multi Cap', 'flexi cap': 'Flexi Cap', 'focused': 'Focused', 'value': 'Value',
    'contra': 'Contra', 'dividend yield': 'Dividend Yield',
    # Debt
    'banking and psu': 'Banking & PSU', 'banking and psu debt': 'Banking & PSU',
    'short term': 'Short Duration', 'short duration': 'Short Duration',
    'medium term': 'Medium Duration', 'medium duration': 'Medium Duration',
    'medium to long term': 'Medium to Long Duration', 'medium to long duration': 'Medium to Long Duration',
    'long term': 'Long Duration', 'long duration': 'Long Duration',
    'ultra short term': 'Ultra Short Duration', 'ultra short duration': 'Ultra Short Duration',
    'low duration': 'Low Duration', 'ultra short to short term': 'Ultra Short to Short Term',
    'dynamic term': 'Dynamic Bond', 'dynamic bond': 'Dynamic Bond',
    'floating interest rates': 'Floater', 'liquid': 'Liquid', 'overnight': 'Overnight',
    'money market': 'Money Market', 'gilt': 'Gilt', 'corporate bond': 'Corporate Bond',
    'credit risk': 'Credit Risk', '10-year constant maturity gilt': 'Gilt with 10-yr Constant Duration',
    # Hybrid
    'aggressive hybrid': 'Aggressive Hybrid', 'conservative hybrid': 'Conservative Hybrid',
    'balanced hybrid': 'Balanced Hybrid', 'arbitrage': 'Arbitrage', 'equity savings': 'Equity Savings',
    'multi asset allocation': 'Multi Asset Allocation',
    'dynamic asset allocation or balanced advantage': 'Balanced Advantage / Dynamic Asset Allocation',
    'balanced advantage fund/ dynamic asset allocation': 'Balanced Advantage / Dynamic Asset Allocation',
}

# Display order of sub-categories inside each broad class (unknowns go at the end, alphabetically)
SUB_ORDER = {
    'Equity': ['Large Cap', 'Large & Mid Cap', 'Mid Cap', 'Small Cap', 'Multi Cap', 'Flexi Cap', 'Focused',
               'Value', 'Contra', 'Dividend Yield', 'ELSS (Tax Saver)', 'Sectoral / Thematic'],
    'Debt': ['Overnight', 'Liquid', 'Money Market', 'Ultra Short Duration', 'Low Duration',
             'Ultra Short to Short Term', 'Short Duration', 'Medium Duration', 'Medium to Long Duration',
             'Long Duration', 'Dynamic Bond', 'Corporate Bond', 'Credit Risk', 'Banking & PSU', 'Gilt',
             'Gilt with 10-yr Constant Duration', 'Floater'],
    'Hybrid': ['Conservative Hybrid', 'Balanced Hybrid', 'Aggressive Hybrid',
               'Balanced Advantage / Dynamic Asset Allocation', 'Multi Asset Allocation', 'Arbitrage',
               'Equity Savings'],
    'Index Funds & ETFs': ['Index Funds – Equity', 'Index Funds – Debt', 'Index Funds – Hybrid',
                           'ETFs – Equity', 'ETFs – Debt', 'ETFs – Gold', 'ETFs – Silver', 'ETFs – Overseas',
                           'ETFs – Hybrid'],
    'Fund of Funds': ['FoF – Domestic', 'FoF – Overseas'],
}


def clean(s):
    return re.sub(r'\s+', ' ', s.replace('�', "'").replace('â\x80\x99', "'")).strip()


def is_debt_name(name):
    n = name.lower()
    return any(k in n for k in DEBT_KW)


def classify(header, name):
    """Return (broad, sub) for a category header line and scheme name."""
    h = clean(header)
    kind = 'open' if h.startswith('Open') else ('interval' if h.startswith('Interval') else 'close')
    i = h.find('(')
    inner = h[i + 1:-1] if i >= 0 else h
    if ' - ' in inner:
        grp, sub = inner.split(' - ', 1)
    else:
        grp, sub = inner, inner
    grp, sub = grp.replace('**', '').strip(), sub.replace('**', '').strip()
    gl, sl = grp.lower(), sub.lower()
    key = re.sub(r'\s+fund$', '', sl).strip()

    if kind == 'interval':
        return 'Close-Ended & Interval', 'Interval Funds'
    if kind == 'close':
        if 'elss' in gl: return 'Close-Ended & Interval', 'Close-Ended ELSS'
        if gl == 'growth': return 'Close-Ended & Interval', 'Close-Ended Equity (Growth)'
        if 'fixed term' in sl: return 'Close-Ended & Interval', 'Fixed Term Plans'
        if gl.startswith('income/debt'): return 'Close-Ended & Interval', 'Close-Ended Debt – Other'
        # 'Income': FMPs / fixed horizon / infra-debt etc.
        return 'Close-Ended & Interval', 'Fixed Maturity Plans & Other Income'

    if gl.startswith('equity scheme'):
        return 'Equity', SUB_MAP.get(key, sub)
    if gl.startswith('debt scheme') or gl.startswith('income/debt'):
        if key == 'sectoral': return 'Debt', 'Debt – Sectoral (AMFI label)'
        return 'Debt', SUB_MAP.get(key, sub)
    if gl.startswith('hybrid'):
        return 'Hybrid', SUB_MAP.get(key, sub)
    if gl.startswith('solution oriented') or gl.startswith("children") or gl.startswith('life cycle'):
        if 'children' in sl: return 'Solution Oriented', "Children's Fund"
        if 'retirement' in sl: return 'Solution Oriented', 'Retirement Fund'
        if 'life cycle' in sl: return 'Solution Oriented', 'Life Cycle – ' + sub.replace('Life Cycle Fund with ', '')
        return 'Solution Oriented', sub
    if gl.startswith('index funds'):
        if 'debt' in sl: return 'Index Funds & ETFs', 'Index Funds – Debt'
        if 'hybrid' in sl: return 'Index Funds & ETFs', 'Index Funds – Hybrid'
        return 'Index Funds & ETFs', 'Index Funds – Equity'
    if gl.startswith('exchange traded'):
        if 'gold' in sl: return 'Index Funds & ETFs', 'ETFs – Gold'
        if 'silver' in sl: return 'Index Funds & ETFs', 'ETFs – Silver'
        if 'debt' in sl: return 'Index Funds & ETFs', 'ETFs – Debt'
        if 'overseas' in sl: return 'Index Funds & ETFs', 'ETFs – Overseas'
        if 'hybrid' in sl: return 'Index Funds & ETFs', 'ETFs – Hybrid'
        return 'Index Funds & ETFs', etf_by_name(name)
    if gl.startswith('other scheme'):
        if 'index' in sl:
            return 'Index Funds & ETFs', 'Index Funds – Debt' if is_debt_name(name) else 'Index Funds – Equity'
        if 'etf' in sl:
            if 'gold' in sl: return 'Index Funds & ETFs', 'ETFs – Gold'
            return 'Index Funds & ETFs', etf_by_name(name)
        if 'overseas' in sl: return 'Fund of Funds', 'FoF – Overseas'
        if 'fof' in sl: return 'Fund of Funds', 'FoF – Domestic'
    if 'fund of funds' in gl:
        return 'Fund of Funds', 'FoF – Overseas' if 'overseas' in gl + sl else 'FoF – Domestic'
    if gl == 'gilt': return 'Debt', 'Gilt'
    if gl == 'income': return 'Debt', 'Income (older AMFI label)'
    if gl == 'growth': return 'Equity', 'Growth (older AMFI label)'
    return 'Other', inner


def etf_by_name(name):
    n = name.lower()
    if 'gold' in n and 'silver' not in n: return 'ETFs – Gold'
    if 'silver' in n and 'gold' not in n: return 'ETFs – Silver'
    if is_debt_name(n): return 'ETFs – Debt'
    return 'ETFs – Equity'


def plan_of(plan, option, name):
    t = (plan + ' ' + option).lower()
    if 'direct' in t: return 'Direct'
    if 'regular' in t: return 'Regular'
    return None


def option_tags(option):
    o = option.lower()
    tags = set()
    if 'unclaimed' in o: return {'Unclaimed (admin)'}
    if 'growth' in o or 'cumulative' in o: tags.add('Growth')
    if 'idcw' in o or 'dividend' in o or 'income distribution' in o or 'payout' in o or 'reinvest' in o:
        tags.add('IDCW')
    if 'bonus' in o: tags.add('Bonus')
    return tags


def norm_key(name):
    n = clean(name).lower()
    n = re.sub(r'\s*-\s*(growth|direct plan|regular plan)\s*$', '', n)
    n = n.replace('&', 'and')
    n = re.sub(r'[^a-z0-9]+', ' ', n).strip()
    return n


def nicer(a, b):
    """Prefer the display name that is not ALL CAPS."""
    def caps(x): return sum(c.isupper() for c in x) / max(1, sum(c.isalpha() for c in x))
    return a if caps(a) <= caps(b) else b


def parse(path):
    raw = open(path, 'rb').read().decode('utf-8', errors='replace')
    cat = amc = None
    rows = []
    for l in raw.splitlines()[1:]:
        l = l.strip()
        if not l: continue
        if ';' not in l:
            if l.startswith(('Open Ended', 'Close Ended', 'Interval')): cat = l
            else: amc = clean(l)
            continue
        p = [x.strip() for x in l.split(';')]
        if len(p) != 8: continue
        try:
            d = datetime.datetime.strptime(p[7], '%d-%b-%Y').date()
        except ValueError:
            d = None
        rows.append(dict(amc=amc, cat=cat, code=p[0], name=clean(p[3]), plan=p[4], option=clean(p[5]),
                         nav=p[6], date=d))
    return rows


def build(path):
    rows = parse(path)
    latest = max(r['date'] for r in rows if r['date'])
    cutoff = latest - datetime.timedelta(days=30)
    schemes = {}  # (amc, key) -> scheme
    for r in rows:
        k = (r['amc'], norm_key(r['name']))
        s = schemes.get(k)
        if s is None:
            s = schemes[k] = dict(amc=r['amc'], name=r['name'], plans=set(), options=set(), codes=[],
                                  last=r['date'], cat=r['cat'], variants=0, navs={})
        else:
            s['name'] = nicer(s['name'], r['name'])
        s['variants'] += 1
        s['codes'].append(r['code'])
        pl = plan_of(r['plan'], r['option'], r['name'])
        if pl: s['plans'].add(pl)
        s['options'] |= option_tags(r['option'])
        if r['date'] and (s['last'] is None or r['date'] >= s['last']):
            # category follows the most recently priced variant
            if s['last'] is None or r['date'] > s['last']: s['cat'] = r['cat']
            s['last'] = r['date']
        if pl and 'Growth' in option_tags(r['option']) and r['date']:
            s['navs'].setdefault(pl, (r['nav'], r['date']))
    out = []
    for s in schemes.values():
        broad, sub = classify(s['cat'], s['name'])
        active = s['last'] is not None and s['last'] >= cutoff
        out.append(dict(amc=s['amc'], name=s['name'], broad=broad, sub=sub, active=active,
                        plans=sorted(s['plans'], key=lambda x: ['Direct', 'Regular'].index(x)),
                        options=sorted(s['options'] - {'Unclaimed (admin)'},
                                       key=lambda x: ['Growth', 'IDCW', 'Bonus'].index(x)),
                        last=s['last'].isoformat() if s['last'] else None, variants=s['variants'],
                        raw_cat=clean(s['cat']), codes=s['codes'],
                        nav_direct=s['navs'].get('Direct', (None,))[0],
                        nav_regular=s['navs'].get('Regular', (None,))[0]))
    return dict(latest=latest.isoformat(), cutoff=cutoff.isoformat(), total_rows=len(rows), schemes=out)


if __name__ == '__main__':
    data = build(sys.argv[1])
    json.dump(data, open(sys.argv[2], 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    sc = data['schemes']
    print('rows', data['total_rows'], 'unique schemes', len(sc), 'active', sum(s['active'] for s in sc))
    print('latest', data['latest'], 'cutoff', data['cutoff'])
    c = collections.Counter((s['broad'], s['sub']) for s in sc if s['active'])
    for (b, s), n in sorted(c.items()): print(f'{n:5} {b} | {s}')
    h = [s for s in sc if s['amc'].startswith('HDFC')]
    print('\nHDFC unique', len(h), 'active', sum(s['active'] for s in h), 'rows', sum(s['variants'] for s in h))
    for s in sorted(h, key=lambda s: (not s['active'], BROAD_ORDER.index(s['broad']), s['sub'], s['name'])):
        print(('  ' if s['active'] else 'X ') + f"{s['broad']} | {s['sub']} | {s['name']} | {'/'.join(s['plans'])} | {','.join(s['options'])} | {s['last']} | v{s['variants']}")
