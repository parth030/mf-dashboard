"""Extract scheme -> fund manager(s) from any AMC's monthly factsheet PDF(s).

Usage:
  python pipeline/managers_factsheet.py "AMC name as in AMFI" AS_OF file1.pdf [file2.pdf ...] [--dry]

How it works
  1. Each PDF page is matched to one of the AMC's schemes (from docs/data.json) by finding the
     scheme's name near the top of the page (longest match wins).
  2. Manager names are pulled from the wording SEBI requires in factsheets, e.g.
       "Fund Manager: Rajat Chandak (Managing this fund since ...)"
       "Mr. X has been managing this fund since ..."   "Total Schemes managed by Mr. X is 6"
       "The scheme is currently managed by X and Y."
     Names that only appear as the overseas-investment manager are left out.
  3. Rows for this AMC in data/fund_managers.csv are replaced (other AMCs are untouched).
"""
import csv, json, os, re, sys
from collections import OrderedDict, defaultdict
import pypdf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from amfi import norm_key

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV = os.path.join(ROOT, 'data', 'fund_managers.csv')

# A name token: "Rajat", "D'Silva", "B." (initial). Case-sensitive on purpose, so lowercase words
# ("has been") and ALL-CAPS brand words ("ICICI") never become part of a name.
TOK = r"[A-Z](?:[a-z][A-Za-z'’\-]*|['’][A-Za-z][a-z]+|\.)?"
NAME = TOK + r"(?:[ \t]+" + TOK + r"){1,3}"
HON = r"(?:Mr|Ms|Mrs|Dr|Shri|Smt)\.?\s+"
I = lambda s: '(?i:' + s + ')'   # case-insensitive keyword
STOP = set("""fund funds scheme schemes manager managers total equity debt plan plans the since managing managed overall
experience years year date details refer page performance hybrid portfolio direct regular growth option index nifty bse
sensex crisil returns return benchmark tri inception allotment and of for is are by in on as at with from to note notes
investment investments overseas co jointly other others mutual asset assets management company limited ltd amc trustee
aum nav month monthly cap large mid small flexi multi value focused tax saver elss liquid overnight money market gilt
duration short long medium term ultra low credit risk corporate bond banking psu arbitrage savings dynamic balanced
advantage allocation conservative aggressive solution retirement children children's quant quantitative indicators
average maturity yield annualised category type minimum additional purchase exit load expense ratio january february
march april may june july august september october november december last first next previous since structure nil load entry exit details research head chief officer president executive vice senior""".split())


def clean_name(n):
    n = re.sub(r'\s+', ' ', n).strip(" .,;:'’")
    n = re.sub(r'(?<=[a-z])(manages|managing|managed|since|last)\b', '', n)   # "Manammanages" -> "Manam"
    n = re.sub(r'^' + HON, '', n).strip()
    toks = n.split(' ')
    # trim trailing words that are clearly not part of a name
    while toks and toks[-1].lower().strip('.') in STOP: toks.pop()
    while toks and toks[0].lower().strip('.') in STOP: toks.pop(0)
    if not 2 <= len(toks) <= 4: return None
    if any(t.lower().strip('.') in STOP for t in toks): return None
    if sum(len(t.strip('.')) > 1 for t in toks) < 1: return None
    return ' '.join(toks)


def split_names(s):
    out = []
    for part in re.split(r'\s*(?:,|&|\band\b|;|/|•|·|\|)\s*', s):
        n = clean_name(part)
        if n: out.append(n)
    return out


SEP = r'(?:,|&|and|•|·|\||;)'
NAMES = r'(?:[•·]\s*)?(?:' + HON + r')?' + NAME + r'(?:\s*' + SEP + r'\s*(?:' + HON + r')?' + NAME + r')*'
PATTERNS = [
    # "Fund Manager(s)** : Rajat Chandak (Managing this fund since ..." / "Fund Manager: Mr. X, Ms. Y"
    re.compile(I(r'Fund\s*Manager(?:s|\s*\(s\))?') + r'\W{0,6}\s*(' + NAMES + r')\s*\(?\s*' +
               I(r'(?:\(|managing|since|w\.?e\.?f|total|experience|\d)')),
    # "Mr. X has been managing / is managing / managing since"
    re.compile(HON + r'(' + NAME + r')\s*' + I(r'(?:has been managing|is managing|\(?managing|is the fund manager|\(since|since)')),
    # "Sachin Relekar is managing the scheme since ..." (no honorific)
    re.compile(r'(' + NAME + r')\s+' + I(r'(?:is|has been)\s+managing\s+(?:(?:the|this)\s+(?:scheme|fund)|since)')),
    # "Total Schemes managed by Mr. X is 6"
    re.compile(I(r'Total\s+Schemes?\s+(?:co-)?managed\s+by\s+(?:the\s+Fund\s+Manager\s*)?(?:\([^)]*\)\s*)?') +
               HON + r'(' + NAME + r')\s+' + I(r'(?:is|are|:)')),
    # "The scheme is currently managed by X and Y."
    re.compile(I(r'currently\s+managed\s+by\s+') + r'(' + NAMES + r')'),
    # PPFAS: "Mr. Rajeev Thakkar: Chief Investment Officer ... Total Experience" / "Mr. X - Executive Vice President & Fund Manager"
    re.compile(HON + r'(' + NAME + r')\s*[:\-–]\s*' + I(r'(?:Chief|Executive|Senior|Vice|Fund Manager|Head|Assistant|Co-?Fund)')),
    # SBI table: "Name of Fund Managers Total Experience Managing Since Mr. Dinesh Balachandran 24 years May-2018"
    re.compile(HON + r'(' + NAME + r')\s+\d{1,2}\s*' + I(r'(?:years|yrs)')),
    # "Akhil Kalluri (effective September 8, 2022)" / "Rohan Maru (w.e.f. ...)"
    re.compile(r'(?<![A-Za-z])(' + NAME + r')\s*\(\s*' + I(r'(?:effective|w\.?\s?e\.?\s?f)')),
]
OVERSEAS = [
    re.compile(I(r'overseas[^.]{0,80}?(?:managed by|manager[^.]{0,20}?:?)\s*') + r'(?:' + HON + r')?(' + NAME + r')'),
    # "Ms. Krishnaa N (for Foreign Securities)" / "(Overseas Investments)"
    re.compile(r'(' + NAME + r')\s*\(\s*' + I(r'(?:for\s+)?(?:foreign|overseas|international)')),
    # "Mr. Raunak Onkar: Fund Manager Dedicated for Overseas Securities"
    re.compile(r'(' + NAME + r')\s*[:\-–]\s*' + I(r'Fund Manager\s+dedicated\s+for\s+(?:overseas|foreign)')),
]


def page_names(text):
    """(manager names on the page, names marked there as overseas/foreign-securities managers)."""
    flat = re.sub(r'\s+', ' ', text)
    names = OrderedDict()
    for pat in PATTERNS:
        for m in pat.finditer(flat):
            for n in split_names(m.group(1)):
                names.setdefault(n.lower(), n)
    overseas = {(clean_name(m.group(1)) or '').lower() for pat in OVERSEAS for m in pat.finditer(flat)}
    # "Ms. Ritika Behera (w.e.f. ...) & Mr. Gaurav Satra (...) will be managing for Equity overseas investment portion"
    for m in re.finditer(r'((?:' + HON + r')?' + NAME + r'(?:\s*\([^)]{0,40}\))?(?:\s*' + SEP + r'\s*(?:' + HON + r')?' +
                         NAME + r'(?:\s*\([^)]{0,40}\))?)*)\s+' +
                         I(r'(?:will be managing|has been designated|have been designated)[^.]{0,90}?overseas'), flat):
        for n in split_names(re.sub(r'\([^)]*\)', '', m.group(1))): overseas.add(n.lower())
    return list(names.values()), overseas


BLOCK = re.compile(I(r'(?:schemes?|funds?)\s+(?:co-?)?managed\s+by\s*:?\s*') + r'(' + NAMES + r')')


def block_assignments(text, keys):
    """SEBI performance annexure: "Schemes managed by Mr. A, Mr. B & Mr. C" followed by the schemes they
    run, until the next such heading. Returns {scheme: [names]}."""
    flat = re.sub(r'\s+', ' ', text)
    heads = list(BLOCK.finditer(flat))
    out = defaultdict(list)
    for i, m in enumerate(heads):
        names = split_names(m.group(1))
        if not names: continue
        end = heads[i + 1].start() if i + 1 < len(heads) else len(flat)
        seg = ' ' + norm_key(flat[m.end():end]) + ' '
        for k, s in keys.items():
            if ' ' + k + ' ' in seg:
                for n in names:
                    if n not in out[s]: out[s].append(n)
    return out


SEG = re.compile(I(r'Fund\s*Managers?\s*:\s*') + r'(' + NAMES + r')')


def segment_assignments(text, keys):
    """Performance tables that print "Fund Manager : A & B (...) <Scheme name> Period Returns ...":
    the names belong to the scheme named right after them (within ~250 chars)."""
    flat = re.sub(r'\s+', ' ', text)
    out = defaultdict(list)
    for m in SEG.finditer(flat):
        names = split_names(m.group(1))
        if not names: continue
        seg = ' ' + norm_key(flat[m.end():m.end() + 250]) + ' '
        best = None
        for k, s in keys.items():
            i = seg.find(' ' + k + ' ')
            if i >= 0 and (best is None or i < best[0] or (i == best[0] and len(k) > best[1])):
                best = (i, len(k), s)
        if best:
            for n in names:
                if n not in out[best[2]]: out[best[2]].append(n)
    return out


def scheme_keys(amc, schemes):
    """normalised name variants -> scheme name (full name and name without the AMC brand prefix)."""
    brand = norm_key(amc.replace('Mutual Fund', '').replace('MUTUAL FUND', ''))
    keys = {}
    for s in schemes:
        k = norm_key(re.sub(r'\(.*?\)', '', s))
        keys[k] = s
        first = brand.split(' ')[0]
        if k.startswith(first + ' '):
            short = k[len(first) + 1:]
            for w in brand.split(' ')[1:]:
                if short.startswith(w + ' '): short = short[len(w) + 1:]
            if len(short.split()) >= 2: keys.setdefault(short, s)
    return keys


def match_scheme(text, keys):
    """Scheme named near the top of the page; else the scheme named most often on the page (2+ times)."""
    body = ' ' + norm_key(re.sub(r'\s+', ' ', text)) + ' '
    head = body[:1500]
    # snapshot / comparison pages list many schemes side by side: names there can't be tied to one scheme
    if len({s for k, s in keys.items() if ' ' + k + ' ' in body[:600]}) >= 3: return None
    best = None
    for k, s in keys.items():
        i = head.find(' ' + k + ' ')
        # earliest mention wins (the page's own title); at the same spot the longer name wins
        if i >= 0 and (best is None or i < best[1] or (i == best[1] and len(k) > len(best[0]))):
            best = (k, i, s)
    if best: return best[2]
    counts = []
    for k, s in keys.items():
        n = body.count(' ' + k + ' ')
        if n >= 2: counts.append((n, len(k), s))
    return max(counts)[2] if counts else None


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    dry = '--dry' in sys.argv
    mode = 'layout' if '--layout' in sys.argv else 'plain'   # layout: for factsheets laid out in columns
    segments = '--segments' in sys.argv   # for factsheets whose scheme pages can't be told apart
    amc, as_of, pdfs = args[0], args[1], args[2:]
    data = json.load(open(os.path.join(ROOT, 'docs', 'data.json'), encoding='utf-8'))
    schemes = [s['name'] for s in data['schemes'] if s['amc'] == amc and s['status'] == 'active'
               and not s['sub'].startswith('ETFs')]
    keys = scheme_keys(amc, schemes)
    STOP.update(w.lower() for w in re.findall(r'[A-Za-z]+', amc))   # brand words are never a name ("Invesco India")
    found, overseas, blocks = defaultdict(OrderedDict), defaultdict(set), defaultdict(OrderedDict)
    pages_of = defaultdict(list)
    for pdf in pdfs:
        for page in pypdf.PdfReader(pdf).pages:
            t = page.extract_text(extraction_mode=mode) or ''
            if segments:   # trust only "Fund Manager : names <scheme>" pairs
                for s, names in segment_assignments(t, keys).items():
                    for n in names: found[s].setdefault(n.lower(), n)
                continue
            for s, names in block_assignments(t, keys).items():
                for n in names: blocks[s].setdefault(n.lower(), n)
            s = match_scheme(t, keys)
            if not s: continue
            names, ovs = page_names(t)
            overseas[s] |= ovs
            if names: pages_of[s].append(names)
    # A scheme often matches several pages (its own page, snapshot tables, performance annexures). Its own
    # page names the fewest people, so use the smallest list (plus any other list of the same size).
    for s, lists in pages_of.items():
        k = min(len(l) for l in lists)
        for l in lists:
            if len(l) == k:
                for n in l: found[s].setdefault(n.lower(), n)
    for s, names in blocks.items():   # annexure blocks fill in schemes whose own page gave no names
        if not found.get(s): found[s] = names
    for s in found:   # drop people who only look after the scheme's overseas investments
        for k in list(found[s]):
            if k in overseas[s]: del found[s][k]
    rows = []
    if os.path.exists(CSV):
        with open(CSV, encoding='utf-8') as f:
            rows = [r for r in csv.DictReader(f) if r['amc'] != amc]
    # 6+ names almost always means the page mixed several schemes together: better blank than wrong
    # (--max N raises the limit for AMCs where one team really does run every scheme, e.g. PPFAS)
    cap = next((int(a.split('=')[1]) for a in sys.argv if a.startswith('--max=')), 5)
    crowded_out = sorted(s for s, v in found.items() if len(v) > cap)
    got = {s: ', '.join(v.values()) for s, v in found.items() if 0 < len(v) <= cap}
    for s, m in sorted(got.items()):
        rows.append(dict(amc=amc, scheme=s, managers=m, source=f'{amc} factsheet', as_of=as_of))
    if not dry:
        with open(CSV, 'w', encoding='utf-8', newline='') as f:
            w = csv.DictWriter(f, fieldnames=['amc', 'scheme', 'managers', 'source', 'as_of'])
            w.writeheader(); w.writerows(rows)
    print(f'{amc}: {len(got)}/{len(schemes)} schemes with managers' + (' (dry run)' if dry else ''))
    if crowded_out: print('  left blank (too many names to trust): ' + '; '.join(crowded_out))
    verbose = os.environ.get('VERBOSE') == '1'
    for s in sorted(schemes):
        m = got.get(s, '')
        crowded = m.count(',') >= 5
        if verbose or not m or crowded:
            print(f"  {'OK ' if m else '-- '}{'[check] ' if crowded else ''}{s} :: {m}")
    if not verbose and got:
        sample = sorted(got.items())[:3]
        print('  sample: ' + ' | '.join(f'{s} -> {m}' for s, m in sample))


if __name__ == '__main__':
    main()
