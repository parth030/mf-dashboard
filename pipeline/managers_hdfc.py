"""Extract scheme -> fund manager(s) from an HDFC MF monthly factsheet PDF.

Usage: python pipeline/managers_hdfc.py FACTSHEET.pdf AS_OF(YYYY-MM-DD)
Merges rows for 'HDFC Mutual Fund' into data/fund_managers.csv (other AMCs untouched).
Each scheme page of the factsheet says "...performance of other schemes managed by <names>, please refer...".
"""
import csv, os, re, sys
import pypdf

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AMC = 'HDFC Mutual Fund'
CSV = os.path.join(ROOT, 'data', 'fund_managers.csv')


def tidy_names(s):
    s = re.sub(r'\s+', ' ', s)
    s = re.sub(r'\s*\([^)]*\)', '', s)                 # drop "(Gold/Silver Instruments)" style notes
    parts = re.split(r'\s*(?:&|,| and )\s*', s)
    out = []
    for p in parts:
        p = re.sub(r'^(Mr\.?|Ms\.?|Mrs\.?)\s+', '', p.strip()).strip(' .')
        if p and p not in out: out.append(p)
    return ', '.join(out)


def main(pdf, as_of):
    pages = [p.extract_text() or '' for p in pypdf.PdfReader(pdf).pages]
    found = {}
    for t in pages:
        flat = re.sub(r'\s+', ' ', t)
        m = re.search(r'schemes? managed by (.+?),? please refer', flat, re.I)
        if not m: continue
        # scheme title: first line starting with "HDFC" in the page header area
        title = None
        for line in t.splitlines()[:12]:
            line = line.strip()
            if re.match(r'^HDFC\b', line) and 'Mutual Fund' not in line and len(line) < 110:
                title = line
                break
        if title:
            found.setdefault(title, tidy_names(m.group(1)))
    rows = []
    if os.path.exists(CSV):
        with open(CSV, encoding='utf-8') as f:
            rows = [r for r in csv.DictReader(f) if r['amc'] != AMC]
    for scheme, mgrs in sorted(found.items()):
        rows.append(dict(amc=AMC, scheme=scheme, managers=mgrs, source='HDFC MF factsheet', as_of=as_of))
    os.makedirs(os.path.dirname(CSV), exist_ok=True)
    with open(CSV, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=['amc', 'scheme', 'managers', 'source', 'as_of'])
        w.writeheader(); w.writerows(rows)
    print(f'{len(found)} HDFC schemes with managers')
    for k, v in sorted(found.items()): print(f'  {k} -> {v}')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
