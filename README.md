# PDF Table Pipeline

A configurable pipeline that turns tables published in PDF reports into
load-ready CSV files, and checks every extracted value against the PDF.
It was built and tested on Statistics South Africa (Stats SA) publications,
with the **Quarterly Labour Force Survey (QLFS, P0211)** as the main use case.

> **Associated paper:** "Beyond the Spreadsheet: A Configurable Pipeline for
> Validated Extraction from Ruled PDF Tables", submitted to *Array* (Elsevier).

---

## How it works

The pipeline has four stages:

| Stage | File | What it does |
|---|---|---|
| 1. Extract | `pipeline/src/extractor.py` | Reads ruled tables from the PDF with Camelot (lattice mode, stream mode as a fallback) |
| 2. Clean | `pipeline/src/cleaner.py` | Reads the time period of each column, keeps the value columns and the grouping of row labels, all from the table's own headings. A table with no time period is reported, not guessed |
| 3. Transform | `pipeline/src/transformer.py` | Reshapes QLFS tables into one long schema |
| 4. Validate | `pipeline/src/validator.py` | Checks the transformed output |

The extraction and cleaning code is shared by every publication. Only a short
configuration changes from one publication to another.

---

## Repository structure

```
pdf-etl-pipeline/
├── pipeline/
│   ├── src/                 # the four stages (see above)
│   ├── configs.py           # QLFS table pages and settings, per edition
│   ├── series/              # settings for other publications
│   │   ├── qfs.py           #   Quarterly Financial Statistics (P0044)
│   │   ├── cpi.py           #   Consumer Price Index (P0141)
│   │   └── botswana_qmts.py #   Statistics Botswana labour force module (outside test)
│   ├── main.py              # runs all four stages for QLFS editions
│   ├── check_series.py      # extract + clean a new publication, print a report
│   ├── tests/               # automated tests for the cleaner
│   └── data/input/          # put QLFS PDFs here
├── validation/
│   ├── check_against_pdf.py       # checks every cleaned value against the PDF
│   ├── compare_pdf_vs_isibalo.py  # compares pipeline totals with microdata estimates
│   └── reports/                   # pre-generated reports
├── microdata/               # weighted estimates from QLFS microdata (for validation)
├── app/app.py               # browser application (Streamlit)
└── data/lookups/            # lookup tables (Stats SA metadata)
```

---

## Installation

Python 3.9 or higher.

```bash
git clone https://github.com/kbaruni/pdf-etl-pipeline.git
cd pdf-etl-pipeline

python -m venv venv
source venv/bin/activate        # Linux/Mac
venv\Scripts\activate           # Windows

pip install -r requirements.txt
```

Camelot also needs Ghostscript installed on the computer
(see the [Camelot installation guide](https://camelot-py.readthedocs.io/en/master/user/install-deps.html)).

---

## Usage

### QLFS: command line

Put the QLFS PDFs in `pipeline/data/input/` with their Stats SA file names
(e.g. `P02111stQuarter2025.pdf`), then:

```bash
cd pipeline
python main.py                                  # all PDFs in data/input/
python main.py --pdf P02111stQuarter2025.pdf    # one edition
```

Results are written to `pipeline/outputs/<edition>/` (`raw`, `clean`,
`transformed`, `validation`), with combined files in `pipeline/outputs/`.

Configured editions: Q1 2024 to Q4 2025 (46 tables each; 50 for the Q3 and
Q4 2025 editions, which were restructured by Stats SA).

### QLFS: browser application

```bash
cd app
streamlit run app.py
```

Open `http://localhost:8501`, upload a QLFS PDF and download the CSV files.

### Other publications

Extraction and cleaning only. For example, for the Quarterly Financial Statistics:

```bash
cd pipeline
python check_series.py series.qfs path/to/P0044June2025.pdf --out qfs_clean/
```

This prints a cleaning report for each table (periods found, columns dropped,
rows dropped, values left empty and why).

---

## Validation

**Check every value against the PDF.** Confirms each cleaned
(row label, period, value) using the positions of the words on the PDF page
(pdfplumber), independent of Camelot:

```bash
python validation/check_against_pdf.py pipeline/data/input/P02111stQuarter2025.pdf \
       pipeline/outputs/P02111stQuarter2025/clean --qlfs-configs pipeline/configs.py

python validation/check_against_pdf.py path/to/P0044June2025.pdf qfs_clean/ --series series.qfs
```

Headings printed sideways, and periods that appear only in a table's title,
cannot be confirmed by this check; such values are listed as unconfirmed.

**Compare with microdata.** Compares national QLFS totals from the pipeline
with weighted estimates from the QLFS microdata (Q1 2025):

```bash
python validation/compare_pdf_vs_isibalo.py
```

The microdata file (`QLFS202501.csv`, about 167 MB) is not included because of
its size and licence. Download it from the
[Stats SA iSIbalo Data Portal](https://isibaloweb.statssa.gov.za) and place it
in `microdata/data/`. Pre-computed estimates are in `microdata/sample_output/`.

---

## Tests

The cleaner has automated tests built from small example tables in the
layouts and number styles of different publishers (no PDF needed):

```bash
cd pipeline
python -m pytest
```

---

## Settings for a new publication

The cleaner reads periods, value columns and row labels from each table's own
headings. Anything specific to one publisher goes in that publication's
`PROFILE` (see `DEFAULT_PROFILE` in `pipeline/src/cleaner.py`); all keys are
optional:

| Key | Use |
|---|---|
| `period_frequency` | `"quarter"` if a single month means "quarter ended" |
| `decimal_mark` | `","` or `"."`; default `"auto"` works it out per table and reports unclear values such as `1,234` |
| `fiscal_year_start_month` | e.g. `4` for April, needed to read fiscal quarters such as `Q1 2025/26` |
| `exclude_column_words` | headings that are never value columns (change, %, ...) |
| `drop_row_patterns`, `drop_labels` | rows to leave out |
| `label_corrections` | wording fixes, e.g. `{"Black/African": "Black African"}` |

To add a publication: create `pipeline/series/<name>.py` with `PROFILE` and
`TABLES` (table name → PDF pages), run `check_series.py`, then
`check_against_pdf.py` on the output.

### Periods the cleaner reads

Quarters (`Jan-Mar 2025`, `Q1 2025`, `2025Q1`, `1st quarter 2025`,
`March quarter 2025`, a year written above `Q1 Q2 Q3 Q4`), months
(`June 2025`, `Mar-25`), half-years (`H1 2025`, `Jan-Jun 2025`), years
(`2025`), fiscal years (`2024/25`, `2025-26`, `FY2025`) and fiscal quarters
(`Q1 2025/26`, with `fiscal_year_start_month`).

### Known limits

- Tables must be in a digital (not scanned) PDF and have ruling lines.
- A table whose time period appears only in its title (for example
  "by Age Group and Sex, Q1 2024") is reported, not cleaned.
- Row labels grouped only by indentation come out without their group.
- Tables with time periods down the rows (instead of across the columns) are
  reported, not cleaned.

---

## Data sources

| Source | Description | Access |
|---|---|---|
| QLFS (P0211) | Quarterly Labour Force Survey reports | [statssa.gov.za](https://www.statssa.gov.za) |
| QFS (P0044) | Quarterly Financial Statistics | [statssa.gov.za](https://www.statssa.gov.za) |
| CPI (P0141) | Consumer Price Index | [statssa.gov.za](https://www.statssa.gov.za) |
| QLFS microdata | Unit record CSV | [iSIbalo Data Portal](https://isibaloweb.statssa.gov.za) |
| QMTS Labour Force Module, Q1 2024 | Statistics Botswana (outside test) | [statsbots.org.bw](https://statsbots.org.bw/sites/default/files/Quarterly%20Multi%20-Topic%20Survey%20Labour%20Force%20Module%20Quarter%201%202024.pdf) |

---

## Output schema (QLFS, transformed)

```
table_key | province_id | district_id | municipality_id | indicator | measure | quarter | year | value
```

---

## Licence

MIT License. See [LICENSE](LICENSE).

---

## Citation

If you use this software, please cite the associated paper:

```
[Citation details will be added upon publication]
```

---

## Author

Kedimotse Baruni — National Data Policy Observatory
