"""
Tests for src/cleaner.py.  Run from the pipeline folder:

    python -m pytest tests

The tables here are small hand-made examples of layouts and number styles
used by different publishers. They need no PDF and no Camelot.
"""
import pandas as pd
import pytest

from src.cleaner import clean_table, parse_periods, _standardise_numeric


def names(text, **kw):
    return [p.name for p in parse_periods(text, **kw)]


# ── Periods ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, expected", [
    # quarters
    ("Jan-Mar 2025", ["Q1_2025"]),
    ("Oct–Dec 2024", ["Q4_2024"]),
    ("Jan-Mar 25", ["Q1_2025"]),
    ("Q1 2025", ["Q1_2025"]),
    ("Q1/2025", ["Q1_2025"]),
    ("Q1-2025", ["Q1_2025"]),
    ("2025 Q1", ["Q1_2025"]),
    ("2025:Q1", ["Q1_2025"]),
    ("2025Q1", ["Q1_2025"]),
    ("1st quarter 2025", ["Q1_2025"]),
    ("first quarter of 2025", ["Q1_2025"]),
    ("March quarter 2025", ["Q1_2025"]),
    # half-years
    ("Jan-Jun 2025", ["H1_2025"]),
    ("Jul-Dec 2025", ["H2_2025"]),
    ("H1 2025", ["H1_2025"]),
    ("2025 H2", ["H2_2025"]),
    ("first half 2025", ["H1_2025"]),
    # months
    ("June 2025", ["M06_2025"]),
    ("Mar-25", ["M03_2025"]),
    ("Aug 2025 vs Jul 2025", ["M08_2025", "M07_2025"]),
    # years
    ("2025", ["Y2025"]),
    ("Jan-Dec 2025", ["Y2025"]),
    ("2024/25", ["FY2024_25"]),
    ("2025-26", ["FY2025_26"]),
    ("FY2025", ["FY2025"]),
    ("FY25", ["FY2025"]),
    # footnote digits after a year are ignored
    ("Jan-Mar 20251", ["Q1_2025"]),
])
def test_period_styles(text, expected):
    assert names(text) == expected


@pytest.mark.parametrize("text", [
    "Dec-Feb 2025",      # season, not a calendar quarter
    "Apr-Mar 2025",      # fiscal year written as a month range
    "Feb-Apr 2025",      # rolling three months
    "2019-2024",         # a span of years, not a fiscal year
    "Thousand",
    "% change",
])
def test_not_a_period_is_not_guessed(text):
    assert names(text) == []


def test_quarter_frequency_reads_month_as_quarter_ended():
    assert names("June 2025", frequency="quarter") == ["Q2_2025"]


def test_fiscal_quarter_needs_year_start():
    assert names("Q1 2025/26") == []                      # not guessed
    assert names("Q1 2025/26", fy_start=4) == ["Q2_2025"]  # April start
    assert names("Q4 2025/26", fy_start=4) == ["Q1_2026"]
    assert names("Q1 2025/26", fy_start=7) == ["Q3_2025"]  # July start
    assert names("2025/26 Q3", fy_start=4) == ["Q4_2025"]


# ── Numbers ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("val, mark, expected", [
    ("1 234", ",", "1234"),          # space thousands (Stats SA)
    ("67,0", ",", "67.0"),           # decimal comma (Stats SA)
    ("-41,8", ",", "-41.8"),
    ("1,234", ".", "1234"),          # comma thousands
    ("1,234,567", ".", "1234567"),
    ("1,234", None, None),           # unclear: not guessed
    ("1,234,567", None, "1234567"),  # clear even without a setting
    ("12,5", None, "12.5"),
    ("(123)", ",", "-123"),          # negative in brackets
    ("(1 234,5)", ",", "-1234.5"),
    ("123.4p", ".", "123.4"),        # provisional mark removed
    ("123r", ".", "123"),
    ("12*", ".", "12"),
    ("..", ",", None),
    ("x", ",", None),
    ("(a)", ",", None),
])
def test_numbers(val, mark, expected):
    assert _standardise_numeric(val, mark) == expected


# ── Whole tables ───────────────────────────────────────────────────────────

def table(rows):
    return pd.DataFrame(rows)


def test_columns_read_from_own_headings_not_position():
    t = table([["", "Jan-Mar 2025", "Oct-Dec 2024", "Jan-Mar 2024", "Q-on-Q change"],
               ["Employed", "17 000", "16 900", "16 700", "100"]])
    c, cur, q, y = clean_table(t)
    assert list(c.columns[3:]) == ["Q1_2024", "Q4_2024", "Q1_2025"]   # ordered by date
    assert c.loc[0, "Q1_2025"] == "17000" and c.loc[0, "Q1_2024"] == "16700"
    assert (cur, q, y) == ("Q1_2025", 1, 2025)
    assert "Q-on-Q change" in c.attrs["report"]["dropped_columns"]


def test_table_without_period_is_reported_not_guessed():
    t = table([["", "Men", "Women"], ["Employed", "9 000", "8 000"]])
    c, cur, q, y = clean_table(t)
    assert c.empty and cur == ""


def test_comma_thousands_detected_per_table():
    t = table([["", "2023", "2024"], ["Sales", "1,234,567", "1,300,000"], ["Costs", "7,812", "8,001"]])
    c, *_ = clean_table(t)
    assert c.attrs["report"]["decimal_mark"] == "."
    assert c.loc[1, "Y2024"] == "8001"


def test_unclear_comma_values_left_empty_and_counted():
    t = table([["", "2023", "2024"], ["Sales", "1,234", "1,300"]])
    c, *_ = clean_table(t)
    assert pd.isna(c.loc[0, "Y2023"])
    assert c.attrs["report"]["unreadable_numbers"] == 2
    c, *_ = clean_table(t, profile={"decimal_mark": "."})
    assert c.loc[0, "Y2023"] == "1234"


def test_year_written_once_above_quarters():
    t = table([["", "2024", "", "2025", ""],
               ["", "Q3", "Q4", "Q1", "Q2"],
               ["GDP", "1,234.5", "1,250.0", "1,260.2", "1,270.9"]])
    c, cur, *_ = clean_table(t)
    assert list(c.columns[3:]) == ["Q3_2024", "Q4_2024", "Q1_2025", "Q2_2025"]
    assert c.loc[0, "Q4_2024"] == "1250.0" and cur == "Q2_2025"


def test_fiscal_quarter_table():
    t = table([["", "Q1 2025/26", "Q2 2025/26"], ["Revenue", "100,5", "120,1"]])
    c, *_ = clean_table(t)
    assert c.empty                                            # not guessed
    c, *_ = clean_table(t, profile={"fiscal_year_start_month": 4})
    assert list(c.columns[3:]) == ["Q2_2025", "Q3_2025"]


def test_section_headings_and_nested_labels():
    t = table([["", "", "Jan-Mar 2025"],
               ["Women", "", ""],
               ["Employed", "", "8 000"],
               ["Formal", "Industry", "5 000"],
               ["", "Agriculture", "300"]])
    c, *_ = clean_table(t)
    rows = c.set_index("label")
    assert rows.loc["Employed", "section"] == "Women"
    assert rows.loc["Agriculture", "section"] == "Formal"
    assert rows.loc["Agriculture", "Q1_2025"] == "300"


def test_merged_rows_left_empty():
    t = table([["", "Jan-Mar 2025"], ["Employed", "5 851\n349"], ["Unemployed", "8 000"]])
    c, *_ = clean_table(t)
    assert pd.isna(c.loc[0, "Q1_2025"])
    assert c.attrs["report"]["ambiguous_cells"] == 1


def test_profile_drops_rows_and_corrects_labels():
    t = table([["", "Jan-Mar 2025"], ["Black/African", "100"], ["Unemployment rate", "32,9"]])
    c, *_ = clean_table(t, profile={"drop_row_patterns": [r"rate"],
                                    "label_corrections": {"Black/African": "Black African"}})
    assert list(c["label"]) == ["Black African"]


# ── Layouts found in another publisher's tables (Statistics Botswana) ─────

def test_title_row_inside_table_is_not_a_column_heading():
    t = table([["", "Table 1.4a: Employed by Age and Sex, QMTS Q1 2024", "", ""],
               ["Age", "Male", "Female", "Total"],
               ["15-17", "1,830", "411", "2,240"]])
    c, *_ = clean_table(t, profile={"decimal_mark": "."})
    assert c.empty                                   # period only in the title: reported


def test_period_centred_over_sub_columns():
    # Camelot puts a spanning heading in the middle cell of its span
    t = table([["", "", "Q1 2024", "", "Q3 2023"],
               ["Category", "Male", "Female", "Total", "Total"],
               ["Central Government", "49,948", "80,476", "130,424", "129,344"]])
    c, *_ = clean_table(t, profile={"decimal_mark": "."})
    row = c.iloc[0]
    assert row["Male | Q1_2024"] == "49948"
    assert row["Female | Q1_2024"] == "80476"
    assert row["Total | Q1_2024"] == "130424"
    assert row["Q3_2023"] == "129344"


def test_percentage_group_dropped_counts_kept():
    t = table([["", "", "Counts", "", "", "Percentages (%)", ""],
               ["", "", "", "Q1 2024", "", "", ""],
               ["Strata", "Male", "Female", "Total", "Male", "Female", "Total"],
               ["Married", "90,669", "79,893", "170,561", "24.4", "20.9", "22.6"]])
    c, *_ = clean_table(t)
    assert c.loc[0, "Counts Male | Q1_2024"] == "90669"
    assert not any("Percent" in col for col in c.columns)


def test_heading_split_over_rows():
    t = table([["", "", "", "% Changes"],
               ["", "", "Totals", "(Q4 2022 TO"],
               ["", "Q4 2022", "Q3 2023", "Q1 2024)"],
               ["Population", "1,611,892", "1,673,626", "2.5"]])
    c, *_ = clean_table(t)
    assert list(c.columns[3:]) == ["Q4_2022", "Q3_2023"]     # the % change column is dropped


def test_period_row_part_way_down_reuses_columns():
    t = table([["", "", "Q1 2024", ""],
               ["Status", "Male", "Female", "Total"],
               ["Married", "90,669", "79,893", "170,561"],
               ["", "", "Q3 2023", ""],
               ["Married", "93,746", "76,834", "170,580"]])
    c, *_ = clean_table(t, profile={"decimal_mark": "."})
    q3 = c[c["segment"] == 2].iloc[0]
    assert q3["Male | Q3_2023"] == "93746" and q3["Total | Q3_2023"] == "170580"


def test_new_title_ends_previous_tables_columns():
    t = table([["", "Q4 2021", "Q1 2024"],
               ["Mining", "12,037", "9,918"],
               ["", "Table 1.8a: Employed by Strata & Sex - QMTS Q4, 2022", ""],
               ["Strata", "Male", "Female"],
               ["Cities and Towns", "98,498", "92,297"]])
    c, *_ = clean_table(t, profile={"decimal_mark": "."})
    assert "Cities and Towns" not in set(c["label"])         # not put under 1.7b's periods
    assert c.set_index("label").loc["Mining", "Q1_2024"] == "9918"


def test_point_decimal_tells_comma_is_thousands():
    t = table([["", "Q3 2023", "Q1 2024"], ["Employed", "788,616", "754,146"], ["Rate", "47.1", "45.7"]])
    c, *_ = clean_table(t)
    assert c.attrs["report"]["decimal_mark"] == "."
    assert c.loc[0, "Q1_2024"] == "754146"
