# =========================================================
# src/cleaner.py  —  Stage 2: Cleaning (series-independent)
# =========================================================
"""
Turns a raw table extracted by Camelot into a tidy wide table:

    label | section | segment | <period columns ...>

The cleaner works out the layout from the table itself:

  * header rows      — any row whose cells contain period text
                       (e.g. "Jan-Mar 2025", "June 2025", "Q1 2025",
                       "2024/25", or two or more bare years)
  * period columns   — columns whose header text names exactly one period;
                       change / difference / % columns are dropped
  * column labels    — read from each column's own header, so their order
                       in the PDF does not matter
  * repeated headers — a new header row part-way down the frame (next page,
                       or a second table on the same page) starts a new
                       segment with its own column mapping (`segment` column)
  * section headings — label-only rows ("Women", "Income items") are kept
                       and also recorded in the `section` column

Anything specific to one publication goes in that series' PROFILE dict
(see DEFAULT_PROFILE). All keys are optional; a new series normally needs
none or only a few of them. Adding a series should never require editing
this file — only when a genuinely new table pattern appears.
"""
import re
import logging
from dataclasses import dataclass

import pandas as pd

logger = logging.getLogger(__name__)

# ── Per-series settings (all optional) ────────────────────────────────────
DEFAULT_PROFILE = {
    # "auto": quarter ranges -> quarters, single months -> months,
    #         years -> years.  "quarter": also read single months as the
    #         quarter they end (e.g. "June 2025" in a "Quarter ended" table).
    "period_frequency": "auto",
    # Columns whose header contains any of these words are never period columns
    "exclude_column_words": ["change", "difference", "growth", "%", "per cent",
                             "percent", "contribution", "share of"],
    # Regex patterns (case-insensitive) on the row label; matching rows are dropped
    "drop_row_patterns": [],
    # Exact labels to drop (e.g. totals already available elsewhere)
    "drop_labels": [],
    # Text substitutions applied to every cell: {"bad text": "good text"}
    "label_corrections": {},
    # Decimal mark: "auto" works it out per table from its numbers
    # ("67,0" -> decimal comma; "1,234,567" or "1,234.5" -> thousands comma).
    # If a table gives no clue, values like "1,234" are left empty and
    # reported. Set "," or "." when a publisher's convention is known.
    "decimal_mark": "auto",
    # Month the publisher's fiscal year starts (e.g. 4 for April). Needed to
    # read fiscal quarters such as "Q1 2025/26"; without it such columns are
    # skipped and reported, not guessed as calendar quarters.
    "fiscal_year_start_month": None,
}

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun",
     "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_YEAR = r"((?:19|20)\d{2})\d{0,2}(?!\d)"          # trailing digits = footnote marks

_YY = r"'?(\d{2})(?!\d)"                            # two-digit year: "Mar-25", "Q1 '25"
_FY = r"((?:19|20)\d{2})\s*([/-])\s*(\d{2}|(?:19|20)\d{2})(?!\d)"   # 2025/26, 2025-26
_NTH = r"([1-4]|first|second|third|fourth)(?:st|nd|rd|th)?\s+quarter\s+(?:of\s+)?"
_PATTERNS = [
    # fiscal quarters first: "Q1 2025/26" must not be read as calendar Q1 2025
    ("fiscal_q",      re.compile(r"\bq([1-4])\s*(?:of\s+)?" + _FY)),
    ("fiscal_q",      re.compile(r"\b" + _NTH + _FY)),
    ("fy_q",          re.compile(r"\b" + _FY + r"\s*q([1-4])\b")),
    ("month_range",   re.compile(_MON + r"\s*-\s*" + _MON + r"\s*" + _YEAR)),
    ("month_range",   re.compile(_MON + r"\s*-\s*" + _MON + r"\s*[-\s]\s*" + _YY)),
    ("q_year",        re.compile(r"\bq([1-4])\s*[/:_'-]?\s*" + _YEAR)),
    ("q_year",        re.compile(r"\bq([1-4])\s*[/:_'-]\s*" + _YY)),
    ("year_q",        re.compile(r"\b" + _YEAR + r"\s*[/:_-]?\s*q([1-4])\b")),
    ("nth_quarter",   re.compile(r"\b" + _NTH + _YEAR)),
    ("month_quarter", re.compile(r"\b" + _MON + r"\s+quarter\s+(?:of\s+)?" + _YEAR)),
    ("half_year",     re.compile(r"\bh([12])\s*[/:_-]?\s*" + _YEAR)),
    ("year_half",     re.compile(r"\b" + _YEAR + r"\s*[/:_-]?\s*h([12])\b")),
    ("half_year",     re.compile(r"\b(1st|2nd|first|second)\s+half\s+(?:of\s+)?" + _YEAR)),
    ("fiscal",        re.compile(r"\b" + _FY)),
    ("fy_named",      re.compile(r"\bfy\s*" + _YEAR)),
    ("fy_named",      re.compile(r"\bfy\s*" + _YY)),
    ("month_year",    re.compile(r"\b" + _MON + r"\s*" + _YEAR)),
    ("month_year",    re.compile(r"\b" + _MON + r"\s*[-'\s]\s*" + _YY)),
]
_ORD = {"1": 1, "2": 2, "3": 3, "4": 4, "first": 1, "second": 2, "third": 3, "fourth": 4,
        "1st": 1, "2nd": 2}
_BARE_YEAR = re.compile(r"^\s*" + _YEAR + r"\s*$")


@dataclass(frozen=True, order=True)
class Period:
    year: int
    sub: int          # quarter (1-4), month (1-12) or 0 for years
    freq: str         # "Q", "M", "H", "Y", "FY" (2024/25) or "FYN" (FY2025)

    @property
    def name(self) -> str:
        if self.freq == "Q":
            return f"Q{self.sub}_{self.year}"
        if self.freq == "M":
            return f"M{self.sub:02d}_{self.year}"
        if self.freq == "H":
            return f"H{self.sub}_{self.year}"
        if self.freq == "FY":
            return f"FY{self.year}_{(self.year + 1) % 100:02d}"
        if self.freq == "FYN":                 # named as published; no conversion
            return f"FY{self.year}"
        return f"Y{self.year}"

    @property
    def quarter(self) -> int:
        if self.freq == "Q":
            return self.sub
        if self.freq == "M":
            return (self.sub - 1) // 3 + 1
        return 0


# ── Text helpers ──────────────────────────────────────────────────────────

def _norm(text: str) -> str:
    t = str(text).lower().replace("–", "-").replace("—", "-")
    t = re.sub(r"\s+", " ", t)
    return re.sub(r"\s*-\s*", "-", t).strip()


def _clean_cell(val) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    s = str(val).replace("\n", " ").replace("\r", " ")
    return re.sub(r" {2,}", " ", s).strip()


def _apply_corrections(text: str, corrections: dict) -> str:
    for bad, good in corrections.items():
        if bad in text:
            text = text.replace(bad, good)
    return text


_AMBIGUOUS_COMMA = re.compile(r"^-?\d{1,3},\d{3}$")
# "(123)" = negative 123 (accounting style)
_BRACKETS = re.compile(r"^\(\s*([\d.,\s\u00a0]*\d)\s*\)$")
# A value followed by a mark: "123.4p" (provisional), "123r" (revised),
# "45.6e" (estimate), "12*", "7†". The number is kept; the mark is counted.
_MARK = re.compile(r"^(-?[\d.,\s\u00a0]*\d)\s*([a-zA-Z]|\*{1,3}|[†‡§#])$")


def _split_marks(val: str):
    """(number text, is_negative_in_brackets, had_mark)."""
    v = str(val).strip()
    m = _BRACKETS.match(v)
    if m:
        return "-" + m.group(1), True, False
    m = _MARK.match(v)
    if m:
        return m.group(1), False, True
    return v, False, False


def _standardise_numeric(val: str, decimal_mark: str = ","):
    """Number as a plain string ("1234", "12.5"), or None if not a number.

    decimal_mark "," : "12,5" -> 12.5   (spaces separate thousands)
    decimal_mark "." : "1,234" -> 1234  (commas separate thousands)
    decimal_mark None: a value like "1,234" cannot be read safely -> None
    """
    v = str(val).strip()
    if v in ("..", "–", "—", "", "-", "x", "X", "*"):
        return None
    v = _split_marks(v)[0]
    v = v.replace(" ", "").replace("\u00a0", "")
    if "," in v:
        if decimal_mark == ".":
            v = v.replace(",", "")
        elif decimal_mark == "," and v.count(",") == 1 and "." not in v:
            v = v.replace(",", ".")
        elif decimal_mark is None and not _AMBIGUOUS_COMMA.match(v):
            # still readable: "12,5" (decimal) or "1,234,567" / "1,234.5" (thousands)
            parts = v.split(",")
            if len(parts) == 2 and len(parts[1]) != 3 and "." not in v:
                v = parts[0] + "." + parts[1]
            else:
                v = v.replace(",", "")
        else:
            return None
    try:
        float(v)
        return v
    except ValueError:
        return None


def _detect_decimal_mark(rows: list):
    """Work out a table's decimal mark from its own numbers.
    Returns ",", "." or None (no clue, or conflicting clues)."""
    dec = thou = False
    for r in rows:
        for c in r[1:]:
            c = str(c).replace(" ", "").replace("\u00a0", "")
            if not re.fullmatch(r"\(?-?[\d.,]+\)?[a-zA-Z*†‡]?", c):
                continue                       # only number cells are clues (not titles)
            if re.search(r"\d,\d{3},\d{3}(?!\d)|\d,\d{3}\.\d", c):
                thou = True
            elif re.search(r"\d,(\d{1,2}|\d{4,})(?!\d)", c):
                dec = True
            elif re.fullmatch(r"\(?-?\d{1,3}\.\d{1,2}\)?[a-zA-Z*]?", c):
                thou = True                    # "15.5": point is the decimal mark
    if dec and not thou:
        return ","
    if thou and not dec:
        return "."
    return None


def _fiscal_to_calendar(fq: int, fy: int, start):
    """Fiscal quarter fq of the fiscal year starting in `fy` -> calendar Period.
    None if the start month is unknown or does not align with calendar quarters."""
    if not start or (start - 1) % 3:
        return None
    m0 = (start - 1) + 3 * (fq - 1)            # months after January of fy
    return Period(fy + m0 // 12, (m0 % 12) // 3 + 1, "Q")


def has_fiscal_quarter(text: str) -> bool:
    t = _norm(text)
    return any(k in ("fiscal_q", "fy_q") and pat.search(t) for k, pat in _PATTERNS)


def _year(txt: str) -> int:
    y = int(txt)
    return y if y >= 100 else (2000 + y if y < 70 else 1900 + y)


def parse_periods(text: str, frequency: str = "auto", fy_start=None) -> list:
    """All distinct periods named in a piece of header text.

    Never guesses: a fiscal quarter ("Q1 2025/26") is converted only when
    fy_start is known, and a month range that is not a calendar quarter,
    half-year or year (e.g. "Dec-Feb", "Apr-Mar") is not read as a period.
    """
    t = _norm(text)
    found, used = [], []
    for kind, pat in _PATTERNS:
        for m in pat.finditer(t):
            if any(s < m.end() and m.start() < e for s, e in used):
                continue                      # already covered by a richer match
            used.append((m.start(), m.end()))
            g = m.groups()
            p = None
            if kind in ("fiscal_q", "fy_q"):
                if kind == "fiscal_q":
                    fq, fy, sep, y2 = _ORD[g[0]], int(g[1]), g[2], g[3]
                else:
                    fy, sep, y2, fq = int(g[0]), g[1], g[2], int(g[3])
                if sep == "-" and _year(y2) % 100 != (fy + 1) % 100:
                    continue                  # "2019-2024" is a span, not a fiscal year
                p = _fiscal_to_calendar(fq, fy, fy_start)
            elif kind == "month_range":
                m1, m2, yr = MONTHS[g[0]], MONTHS[g[1]], _year(g[2])
                span = (m2 - m1) % 12 + 1
                if span == 3 and m1 in (1, 4, 7, 10):
                    p = Period(yr, (m1 - 1) // 3 + 1, "Q")
                elif span == 6 and m1 in (1, 7):
                    p = Period(yr, 1 if m1 == 1 else 2, "H")
                elif span == 12 and m1 == 1:
                    p = Period(yr, 0, "Y")
                # anything else (Dec-Feb, Apr-Mar, Feb-Apr) is not guessed
            elif kind == "q_year":
                p = Period(_year(g[1]), int(g[0]), "Q")
            elif kind == "year_q":
                p = Period(int(g[0]), int(g[1]), "Q")
            elif kind == "nth_quarter":
                p = Period(int(g[1]), _ORD[g[0]], "Q")
            elif kind == "month_quarter":       # "March quarter 2025" = quarter ending March
                p = Period(int(g[1]), (MONTHS[g[0]] - 1) // 3 + 1, "Q")
            elif kind == "half_year":
                p = Period(int(g[1]), _ORD[g[0]], "H")
            elif kind == "year_half":
                p = Period(int(g[0]), int(g[1]), "H")
            elif kind == "fiscal":
                if g[1] == "-" and _year(g[2]) % 100 != (int(g[0]) + 1) % 100:
                    continue
                p = Period(int(g[0]), 0, "FY")
            elif kind == "fy_named":
                p = Period(_year(g[0]), 0, "FYN")
            else:                              # month_year
                mon, yr = MONTHS[g[0]], _year(g[1])
                p = (Period(yr, (mon - 1) // 3 + 1, "Q") if frequency == "quarter"
                     else Period(yr, mon, "M"))
            if p is not None and p not in found:
                found.append(p)
    if not found:
        m = _BARE_YEAR.match(t)
        if m:
            found.append(Period(int(m.group(1)), 0, "Y"))
    return found


# ── Row classification ────────────────────────────────────────────────────

def _is_header_row(cells: list, frequency: str, fy_start=None) -> bool:
    """A row is a header row if it names periods instead of holding data."""
    named = sum(1 for c in cells[1:] if c and parse_periods(c, frequency, fy_start)
                and not _BARE_YEAR.match(_norm(c)))
    bare_years = sum(1 for c in cells[1:] if c and _BARE_YEAR.match(_norm(c)))
    return named >= 1 or (bare_years >= 2 and not cells[0])


def _looks_numeric(c) -> bool:
    """A number in either convention (used only to tell value rows from text)."""
    return (_standardise_numeric(c, ",") is not None
            or _standardise_numeric(c, ".") is not None)


_TITLE = re.compile(r"^(tables?|figure)\s+[a-z]*\s*\d", re.I)


def _is_title_row(cells: list) -> bool:
    """A table title caught inside the table ("Table 1.4a: ... Q1 2024").
    Its period belongs to the whole table, not to the column it sits in."""
    filled = [c for c in cells if c]
    return len(filled) == 1 and bool(_TITLE.match(filled[0]))


def _has_values(cells: list) -> bool:
    return any(_looks_numeric(c) for c in cells[1:] if c)


def _column_map(header_rows: list, profile: dict) -> dict:
    """{column index: column name} for the period columns of one header block."""
    freq = profile["period_frequency"]
    fys = profile["fiscal_year_start_month"]
    excl = [w.lower() for w in profile["exclude_column_words"]]
    n_cols = max(len(r) for r in header_rows)

    # Text of spanning group headings (e.g. "Turnover / Fixed assets" over two
    # columns), forward-filled across the empty cells they span.
    def ffill(row):
        out, last = [], ""
        for j in range(n_cols):
            c = row[j] if j < len(row) else ""
            if j == 0:
                out.append(c); continue
            last = c or last
            out.append(last)
        return out

    period_rows = [r for r in header_rows if _is_header_row(r, freq, fys)]

    def own_text(r, j):
        """Cell text that belongs to column j alone (not a heading spanning
        several columns, such as "Contribution (% point)" over two months)."""
        c = r[j] if j < len(r) else ""
        spans = c and j + 1 < len(r) and not r[j + 1]
        return "" if spans and r not in period_rows else c

    # A heading written once over several columns ("Q1 2024" over Male /
    # Female / Total) applies to each column it spans. Camelot puts such text
    # in the middle cell of the span, so an empty heading cell belongs to the
    # nearest heading in its row (a tie goes to the left one). Only cells with
    # their own sub-heading in a lower header row are filled, and a period never
    # spreads into columns that a lower row gives a period of its own.
    first_p = (min(i for i, r in enumerate(header_rows) if r in period_rows)
               if period_rows else len(header_rows))

    def centre_fill(i, r, blocked):
        out = list(r) + [""] * (n_cols - len(r))
        anchors = [j for j in range(1, n_cols) if out[j]]

        def spans(a, j):
            # can the heading in cell a span cell j? Its span [lo, hi] must be
            # centred on a (left of centre when even) and empty apart from a.
            for lo, hi in ((j, 2 * a - j), (j, 2 * a - j + 1)) if j < a else \
                          ((2 * a - j, j), (2 * a - j + 1, j)):
                if lo >= 1 and hi < n_cols and (lo + hi) // 2 == a and \
                        all(not out[k] for k in range(lo, hi + 1) if k != a):
                    return True
            return False

        for j in range(1, n_cols):
            if out[j] or not anchors:
                continue
            if not any(j < len(h) and h[j] for h in header_rows[i + 1:]):
                continue
            ok = [a for a in anchors if spans(a, j)]
            if not ok:
                continue
            a = min(ok, key=lambda a: (abs(a - j), a))
            txt = r[a]
            if j in blocked and parse_periods(txt, freq, fys):
                continue
            out[j] = txt
        return out

    filled, claimed = list(header_rows), set()
    for i in range(len(header_rows) - 1, -1, -1):
        r = header_rows[i]
        out = centre_fill(i, r, claimed if r in period_rows else set())
        if r in period_rows:
            claimed |= {j for j in range(1, n_cols)
                        if out[j] and len(parse_periods(out[j], freq, fys)) == 1}
        filled[i] = out
    group_rows = [filled[i] for i, r in enumerate(header_rows) if r not in period_rows]

    # Heading rows above the periods that split the columns into groups
    # ("Counts | Percentages (%) | % Within"): each group heading belongs to
    # the columns under it. A single heading over every column ("Contribution
    # (% point)") describes the whole table instead.
    splits = {i for i, r in enumerate(header_rows)
              if i < first_p and r not in period_rows
              and len({c for c in filled[i][1:] if c}) > 1}

    cols = {}
    for j in range(1, n_cols):
        text = " ".join(r[j] for r in filled if j < len(r) and r[j])
        # Below the first period row, a heading describes the columns under it
        # ("Percentages (%)" over Male / Female / Total), so it counts as their own.
        own = _norm(" ".join(filled[i][j] if (i > first_p or i in splits) else own_text(r, j)
                             for i, r in enumerate(header_rows)))
        periods = parse_periods(text, freq, fys)
        if len(periods) != 1 or any(w in own for w in excl):
            continue
        # sub-headings that share a row with a lower period ("Total | Male |
        # Female" next to "Q4 2022 | Q3 2023") also tell columns apart
        sub = [filled[i][j] for i, r in enumerate(header_rows)
               if i > first_p and r in period_rows and filled[i][j]
               and not parse_periods(filled[i][j], freq, fys)]
        group = " ".join([r[j] for r in group_rows if r[j]] + sub).strip()
        group = re.sub(r"(?<=[A-Za-z)*])\d{1,2}(?=\s|$)", "", group)   # footnote marks
        cols[j] = (periods[0], group)

    # Prefix the group heading only where it is needed to tell columns apart
    counts = {}
    for p, _ in cols.values():
        counts[p] = counts.get(p, 0) + 1
    return {j: (p, f"{g} | {p.name}" if counts[p] > 1 and g else p.name)
            for j, (p, g) in cols.items()}



def _split_merged_label_column(raw_rows: list, frequency: str) -> list:
    """Undo an extraction merge of the label column with the first value column.

    Sometimes Camelot misses the boundary between the label column and the
    first value column, so a cell holds "40 604\\nPopulation 15-64 yrs" and the
    label column's heading holds a period ("Jan-Mar 2023 Thousand"). When most
    data cells in column 0 look like that and its heading names one period,
    split the number into a new column 1 and keep the label in column 0.
    """
    if not raw_rows:
        return raw_rows
    pat = re.compile(r"^\s*(-?[\d\u00a0 ,]+|\.\.)\s*\n\s*(\S.*)$", re.S)
    data = [r for r in raw_rows if r and str(r[0]).strip()]
    hits = [r for r in data if pat.match(str(r[0]))]
    heads = [r for r in raw_rows if r and parse_periods(_clean_cell(r[0]), frequency)
             and not _BARE_YEAR.match(_norm(_clean_cell(r[0])))]
    if len(hits) < 3 or not heads:
        return raw_rows
    out = []
    for r in raw_rows:
        r = list(r)
        c0 = str(r[0]) if r else ""
        m = pat.match(c0)
        if r in heads:
            out.append(["", c0] + r[1:])
        elif m:
            out.append([m.group(2), m.group(1)] + r[1:])
        else:
            out.append([c0, ""] + r[1:])
    logger.info("  [CLEAN] Split label column merged with first value column (%d rows)", len(hits))
    return out

_SUB_PERIOD = re.compile(r"^(q[1-4]|h[12]|([1-4]|first|second|third|fourth)(st|nd|rd|th)?\s+quarter|"
                         + _MON + r")$")


def _merge_split_period_header(rows: list, frequency: str, fy_start=None) -> int:
    """Join a year row with the row below it when the year is written once
    above its quarters or months:

        |      2024       |      2025       |        |  Q3 2024 | Q4 2024 | Q1 2025 | Q2 2025 |
        | Q3  | Q4        | Q1    | Q2      |  --->  |          (year row emptied)            |

    Each year applies to its own column and the columns to its right, up to the
    next year. Returns the number of header rows joined."""
    joined = 0
    for i in range(len(rows) - 1):
        a, b = rows[i], rows[i + 1]
        a_cells = [c for c in a[1:] if c]
        b_cells = [c for c in b[1:] if c]
        if not a_cells or len(b_cells) < 2:
            continue
        if not all(_BARE_YEAR.match(_norm(c)) for c in a_cells):
            continue
        if not all(_SUB_PERIOD.match(_norm(c)) for c in b_cells):
            continue
        year, new_b = "", list(b)
        for j in range(1, len(b)):
            if j < len(a) and a[j]:
                year = _BARE_YEAR.match(_norm(a[j])).group(1)
            if b[j] and year:
                new_b[j] = f"{b[j]} {year}"
        rows[i + 1] = new_b
        rows[i] = [a[0]] + [""] * (len(a) - 1)
        joined += 1
    return joined


_UNFINISHED = re.compile(r"(\bto|\bvs\.?|\bversus|\band|\bbetween|[-–(])\s*$|\([^)]*$", re.I)


def _period_span(block: list, pcols: set) -> set:
    """Columns under the period headings of a header block: each period
    column plus the empty cells to its right that its heading spans."""
    span = set()
    for h in block:
        for j in pcols:
            if j < len(h) and h[j]:
                span.add(j)
                k = j + 1
                while k < len(h) and not h[k]:
                    span.add(k); k += 1
    return span


# ── Main entry point ──────────────────────────────────────────────────────

def clean_table(
    raw_df      : pd.DataFrame,
    corrections : dict = None,
    drop_labels : set  = None,
    profile     : dict = None,
) -> tuple:
    """
    Clean a raw extracted table.

    Returns (clean_df, current_col, quarter, year):
        clean_df    — label, section, segment and one column per period
        current_col — name of the latest period column, e.g. "Q1_2025"
        quarter, year — of the latest period (quarter 0 for annual data)
    A summary of what was found is in clean_df.attrs["report"].

    `corrections` and `drop_labels` are kept for backward compatibility;
    new code should pass them inside `profile`.
    """
    prof = {**DEFAULT_PROFILE, **(profile or {})}
    corr = {**prof["label_corrections"], **(corrections or {})}
    drops = set(prof["drop_labels"]) | set(drop_labels or ())
    report = {"rows_in": len(raw_df), "segments": 0, "periods": [],
              "dropped_columns": set(), "rows_dropped": {}, "sections": []}

    def _drop(reason):
        report["rows_dropped"][reason] = report["rows_dropped"].get(reason, 0) + 1

    empty = (pd.DataFrame(), "", 0, 0)
    if raw_df.empty:
        return empty

    raw_rows = _split_merged_label_column(
        [["" if (isinstance(c, float) and pd.isna(c)) else c for c in r]
         for r in raw_df.astype(object).values.tolist()],
        prof["period_frequency"])
    # A cell holding two numbers on separate lines means the extractor merged
    # two table rows. Joining them would give a wrong number, so such cells
    # are left empty and counted in the report.
    stacked = re.compile(r"\d\s*\n\s*-?\d")
    report["ambiguous_cells"] = 0
    for r in raw_rows:
        for j in range(1, len(r)):
            if isinstance(r[j], str) and stacked.search(r[j]):
                r[j] = ""
                report["ambiguous_cells"] += 1
    if report["ambiguous_cells"]:
        logger.warning("  [CLEAN] %d cells held two stacked numbers (merged rows) and were left empty",
                       report["ambiguous_cells"])
    rows = [[_apply_corrections(_clean_cell(c), corr) for c in r] for r in raw_rows]
    report["split_headers_joined"] = _merge_split_period_header(
        rows, prof["period_frequency"], prof["fiscal_year_start_month"])
    dmark = prof["decimal_mark"]
    if dmark == "auto":
        dmark = _detect_decimal_mark(rows)
    report["decimal_mark"] = dmark or "unclear"
    report["unreadable_numbers"] = 0
    report["bracket_negatives"] = 0
    report["marked_values"] = 0

    def _num(c):
        v = _standardise_numeric(c, dmark)
        if v is not None:
            _, neg, mark = _split_marks(c)
            report["bracket_negatives"] += neg
            report["marked_values"] += mark
        if v is None and dmark is None and _AMBIGUOUS_COMMA.match(
                str(c).replace(" ", "").replace("\u00a0", "")):
            report["unreadable_numbers"] += 1
        return v

    if not prof["fiscal_year_start_month"]:
        fq_cells = sum(1 for r in rows for c in r if c and has_fiscal_quarter(c))
        report["fiscal_quarters_skipped"] = fq_cells
        if fq_cells:
            logger.warning("  [CLEAN] %d header cells name fiscal quarters (e.g. 'Q1 2025/26'); "
                           "skipped - set fiscal_year_start_month in the profile", fq_cells)
    records, buffer, colmap, section, segment = [], [], None, None, 0
    block, in_header, block_pcols = [], False, set()
    parents = {}          # label hierarchy: column index -> latest label text
    # Label columns: columns holding text (letters) in data rows. A label column
    # may also contain number-like labels, e.g. expenditure deciles "1".."10".
    text_cols = {j for r in rows
                 if any(r) and not _is_header_row(r, prof["period_frequency"], prof["fiscal_year_start_month"]) and _has_values(r)
                 for j, c in enumerate(r) if re.search(r"[A-Za-z]", c)}

    def flush_sections():
        """Rows held back without values turned out to be section headings."""
        nonlocal section
        for r in buffer:
            if r[0] and not re.match(r"^table\s+\d", r[0], re.I):
                section = r[0]
                report["sections"].append(r[0])
                records.append({"label": r[0], "section": None, "segment": segment})
        buffer.clear()

    for r in rows:
        if not any(r):
            continue
        if _is_title_row(r):
            # a new table starts: the previous table's columns no longer apply
            report["title_rows"] = report.get("title_rows", 0) + 1
            flush_sections()
            colmap, block, block_pcols, in_header = None, [], set(), False
            buffer, section, parents = [], None, {}
            continue
        is_head = _is_header_row(r, prof["period_frequency"], prof["fiscal_year_start_month"])
        # columns headed by exactly one period (not "June 2025 vs. March 2025")
        pcols = {j for j, c in enumerate(r) if j and c
                 and len(parse_periods(c, prof["period_frequency"], prof["fiscal_year_start_month"])) == 1}
        # Straight after a period row (before any data), two kinds of rows belong
        # to the same header:
        #   * a second period row naming periods in other columns
        #     ("Q3 2023" one row lower than "Q1 2024");
        #   * a sub-heading row with text directly under a period heading
        #     ("Male | Female | Total" under "Q1 2024").
        # A heading cell left unfinished ("(Q4 2022 TO", "Aug 2025 vs.") is
        # continued by the row below it, so that row belongs to the same header.
        unfinished = in_header and is_head and any(
            j < len(h) and _UNFINISHED.search(h[j])
            for h in block[-1:] for j in pcols & block_pcols)
        joins = in_header and (
            unfinished or
            (is_head and pcols and block_pcols and not pcols & block_pcols) or
            (not is_head and not _has_values(r)
             and any(j < len(r) and r[j] for j in block_pcols)
             # it must tell apart the columns under the periods
             # (a unit row "Thousand | Thousand | Thousand" does not)
             and len({r[j] for j in _period_span(block, block_pcols) if j < len(r) and r[j]}) > 1))
        if joins:
            block.append(r)
            block_pcols |= pcols
            colmap = _column_map(block, prof)
            continue
        lone = [c for c in r if c]
        prev_lone = [h for h in block if h in block and len([c for c in h if c]) == 1
                     and _is_header_row(h, prof["period_frequency"], prof["fiscal_year_start_month"])]
        if is_head and len(lone) == 1 and prev_lone and not buffer and len(pcols) == 1:
            # A row holding only a period part-way down a table ("Q3 2023")
            # starts a second part with the same columns as the first part,
            # whose header also had a single period row: reuse that header.
            block = [r if h is prev_lone[0] else h for h in block]
            block_pcols = set(pcols)
            colmap = _column_map(block, prof)
            segment += 1
            report["segments"] = segment
            report["repeated_headers"] = report.get("repeated_headers", 0) + 1
            section, parents = None, {}
            in_header = True
            continue
        if is_head:
            # Rows held back since the last data row belong to this header
            # (titles, unit rows, spanning group headings).
            block = buffer + [r]
            block_pcols = set(pcols)
            colmap = _column_map(block, prof)
            segment += 1
            report["segments"] = segment
            report["dropped_columns"] |= {
                re.sub(r"\s+", " ", " ".join(h[j] for h in block if j < len(h)))[:40]
                for j in range(1, len(r)) if j not in colmap and r[j]}
            buffer, section, parents = [], None, {}
            in_header = True
            continue
        if not _has_values(r):
            buffer.append(r)              # header part or section heading: decide later
            continue
        in_header = False
        if colmap is None:
            buffer.clear(); _drop("values before any header row"); continue
        flush_sections()
        # Label columns = text cells left of the first period column. Nested
        # labels (group in column 0, item in column 1, ...) are read as a
        # hierarchy: the deepest text is the label, the levels above it the section.
        first_pc = min(colmap) if colmap else 1
        lead = [(j, r[j]) for j in range(first_pc)
                if j < len(r) and r[j] and (j in text_cols or j == 0)
                and (j in text_cols or not _looks_numeric(r[j]))]
        if not lead:
            _drop("no label"); continue
        for j, txt in lead:
            parents = {k: v for k, v in parents.items() if k < j}
            parents[j] = txt
        level, label = lead[-1]
        above = [parents[k] for k in sorted(parents) if k < level]
        rec = {"label": label, "section": " > ".join(above) if above else section,
               "segment": segment}
        for j, (p, name) in colmap.items():
            if j < len(r) and name not in rec:
                rec[name] = _num(r[j]) if r[j] else None
        records.append(rec)
    flush_sections()

    if not records or segment == 0:
        logger.warning("  [CLEAN] No period header found")
        return empty

    clean = pd.DataFrame(records)
    value_cols = [c for c in clean.columns if c not in ("label", "section", "segment")]

    # ── Row filters from the profile ─────────────────────────────────────
    keep = []
    for _, row in clean.iterrows():
        lab = str(row["label"]).strip()
        if lab in drops:
            _drop("drop_labels"); keep.append(False); continue
        if any(re.search(p, lab, re.I) for p in prof["drop_row_patterns"]):
            _drop("drop_row_patterns"); keep.append(False); continue
        keep.append(True)
    clean = clean[keep].reset_index(drop=True)

    # ── Order period columns chronologically; latest = current ───────────
    periods = {}
    for name in value_cols:
        m = re.search(r"(Q\d_\d{4}|M\d{2}_\d{4}|H\d_\d{4}|FY\d{4}_\d{2}|FY\d{4}|Y\d{4})$", name)
        periods[name] = _period_from_name(m.group(1)) if m else None
    ordered = sorted(value_cols, key=lambda c: (periods[c] is None, periods[c] or 0, c))
    clean = clean[["label", "section", "segment"] + ordered]

    known = [p for p in periods.values() if p is not None]
    if not known:
        logger.warning("  [CLEAN] Period columns found but none could be ordered")
        return empty
    latest = max(known)
    current_col = latest.name
    report["periods"] = [c for c in ordered]
    report["rows_out"] = len(clean)
    report["dropped_columns"] = sorted(report["dropped_columns"])
    clean.attrs["report"] = report

    if report["bracket_negatives"] or report["marked_values"]:
        logger.info("  [CLEAN] %d bracket negatives read as minus; %d values had a mark (p, r, *) removed",
                    report["bracket_negatives"], report["marked_values"])
    if report["unreadable_numbers"]:
        logger.warning("  [CLEAN] %d values like '1,234' left empty: decimal mark unclear "
                       "(set decimal_mark in the profile)", report["unreadable_numbers"])
    logger.info("  [CLEAN] %d rows, %d period cols, current=%s, segments=%d, dropped=%s",
                len(clean), len(ordered), current_col, report["segments"],
                report["rows_dropped"] or "none")
    return clean, current_col, latest.quarter, latest.year


def _period_from_name(name: str) -> Period:
    if name.startswith("FY"):
        return Period(int(name[2:6]), 0, "FY" if "_" in name else "FYN")
    if name.startswith("H"):
        return Period(int(name[3:]), int(name[1]), "H")
    if name.startswith("Y"):
        return Period(int(name[1:]), 0, "Y")
    if name.startswith("M"):
        return Period(int(name[4:]), int(name[1:3]), "M")
    return Period(int(name[3:]), int(name[1]), "Q")


def format_report(report: dict) -> str:
    """Human-readable cleaning report for checking a new series."""
    lines = [
        f"rows in/out      : {report.get('rows_in')} -> {report.get('rows_out')}",
        f"header segments  : {report.get('segments')}",
        f"period columns   : {', '.join(report.get('periods', []))}",
        f"dropped columns  : {'; '.join(report.get('dropped_columns', [])) or 'none'}",
        f"rows dropped     : {report.get('rows_dropped') or 'none'}",
        f"ambiguous cells  : {report.get('ambiguous_cells', 0)}",
        f"decimal mark     : {report.get('decimal_mark')}"
        f" ({report.get('unreadable_numbers', 0)} values left empty)",
        f"(123) negatives  : {report.get('bracket_negatives', 0)}",
        f"year-above rows  : {report.get('split_headers_joined', 0)} joined to the quarter/month row below",
        f"fiscal quarters  : {report.get('fiscal_quarters_skipped', 0)} header cells skipped "
        f"(set fiscal_year_start_month)",
        f"marked values    : {report.get('marked_values', 0)} (e.g. 123.4p; mark removed)",
        f"section headings : {len(report.get('sections', []))}",
        f"title rows       : {report.get('title_rows', 0)} skipped",
    ]
    return "\n".join(lines)
