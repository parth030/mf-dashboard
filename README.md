# Indian Mutual Funds — AMC Dashboard

An interactive dashboard of every Indian mutual fund AMC and scheme, built from AMFI's public data
and refreshed automatically every evening.

- **Covers:** all AMCs in AMFI's daily NAV file. New AMCs, new schemes and NFOs show up on their own.
- **Excludes:** index funds and Fund of Funds. ETFs are kept.
- **Per scheme:** asset class → sub-category, plans (Direct/Regular), options (Growth/IDCW), NAV, returns
  (1M, 6M, 1Y, 3Y CAGR, 5Y CAGR), fund age (from the launch date) and fund managers.
- **Each scheme appears once:** Direct/Regular plans and Growth/IDCW options are merged.

## How it updates

`.github/workflows/update.yml` runs `pipeline/build_data.py` at 11:15 PM IST, after AMFI publishes the
day's NAVs, and retries at 7:00 AM IST. The script writes `docs/data.json`, and GitHub Pages serves `docs/`.
You can also trigger a refresh by hand from **Actions → Daily NAV update → Run workflow**.

Data sources (all from AMFI):
- Latest NAVs: `amfiindia.com/spages/NAVAll.txt`
- Scheme master (launch dates, NFOs): `portal.amfiindia.com/DownloadSchemeData_Po.aspx?mf=0`
- NAV history (for returns): `portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx`

## Fund managers

AMFI doesn't publish fund manager names, so they are taken from each AMC's monthly factsheet and stored
in `data/fund_managers.csv`. To refresh HDFC's names, download the latest factsheet PDF and run:

```
pip install pypdf
python pipeline/managers_hdfc.py "HDFC MF Factsheet.pdf" 2026-11-30
```

## Run locally

```
python pipeline/build_data.py
python -m http.server 8765 --directory docs
```

Then open http://localhost:8765. The build script only needs the Python standard library.

*For reference only. This is not investment advice.*
