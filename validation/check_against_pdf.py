#!/usr/bin/env python3
"""
Independent check of cleaned output against the PDF page geometry.

For every cleaned value the check confirms the full combination
(row label, period, value):

  * row label  – a text line on the table's pages starts with the row label;
  * value      – that line holds the same number;
  * period     – the number sits horizontally under a column heading that names
                 the same period as the cleaned column.

Word positions come from pdfplumber, not from Camelot's cell detection.
Pages read by several configured tables are checked once.

Usage:
    python validation/check_against_pdf.py PDF CLEAN_DIR --qlfs-configs pipeline/configs.py
    python validation/check_against_pdf.py PDF CLEAN_DIR --series series.qfs
"""
import argparse, importlib, importlib.util, os, re, sys
from collections import defaultdict
import pandas as pd
import pdfplumber

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
ap = argparse.ArgumentParser()
ap.add_argument("pdf"); ap.add_argument("clean_dir")
ap.add_argument("--qlfs-configs"); ap.add_argument("--series")
ap.add_argument("--pipeline-dir", default=None)
a = ap.parse_args()
if a.pipeline_dir:
    sys.path.insert(0, a.pipeline_dir)
from src.cleaner import parse_periods, _standardise_numeric, _detect_decimal_mark   # vocabulary only

if a.qlfs_configs:
    spec = importlib.util.spec_from_file_location("cfg", a.qlfs_configs)
    cfg = importlib.util.module_from_spec(spec); spec.loader.exec_module(cfg)
    tables = {k: c["pages"] for k, c in cfg.get_configs_for_pdf(os.path.basename(a.pdf)).items()}
    freq = "auto"
    corrections = dict(getattr(cfg, "LABEL_CORRECTIONS", {}))
    decimal_mark = "auto"
else:
    mod = importlib.import_module(a.series)
    tables = dict(mod.TABLES)
    freq = getattr(mod, "PROFILE", {}).get("period_frequency", "auto")
    corrections = dict(getattr(mod, "PROFILE", {}).get("label_corrections", {}))
    decimal_mark = getattr(mod, "PROFILE", {}).get("decimal_mark", "auto")

NUM = re.compile(r"^\(?-?\d[\d,]*(\.\d+)?\)?$|^\.\.$")
# words that join two periods in a comparison heading ("Aug 2025 vs. Jul 2025")
CONNECTOR = re.compile(r"(?i)^(vs\.?|versus|and|to|between|change|difference)$")
CONNECTOR_IN = re.compile(r"(?i)\b(vs\.?|versus|between|change|difference)\b")
PERIOD_TOKEN = re.compile(r"(?i)^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z\-]*\.?$|^(19|20)\d{2}\d?$|^(19|20)\d{2}/\d{2,4}\d?$|^q[1-4]$")


def pages(spec):
    out = []
    for part in spec.split(","):
        x, _, y = part.partition("-"); out += range(int(x), int(y or x) + 1)
    return out


def lines_of(words, tol=3.0):
    """Group words into printed lines (tops within `tol` points)."""
    lines = []
    for w in sorted(words, key=lambda w: w["top"]):
        if lines and w["top"] - lines[-1][0]["top"] <= tol:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(l, key=lambda w: w["x0"]) for l in lines]


def merge_numbers(line):
    """'20' '429' with a narrow gap -> one number 20429 at the joined x-range."""
    out = []
    for w in line:
        if (out and NUM.match(w["text"]) and NUM.match(out[-1]["text"])
                and w["x0"] - out[-1]["x1"] < 4.5 and re.fullmatch(r"\d{3}([,.]\d+)?", w["text"])):
            out[-1] = {**out[-1], "text": out[-1]["text"] + w["text"], "x1": w["x1"]}
        else:
            out.append(dict(w))
    return out


MARK = {"m": None}          # decimal mark of the page being read


def to_num(t):
    if t == "..":
        return None
    v = _standardise_numeric(t, MARK["m"])
    return None if v is None else float(v)


def period_columns(words):
    """Column headings that name a period: vertically stacked period tokens."""
    toks = sorted([dict(w) for w in words if PERIOD_TOKEN.match(w["text"]) or CONNECTOR.match(w["text"])],
                  key=lambda w: (round(w["top"]), w["x0"]))
    # join tokens printed side by side on one line ("Aug" "2025")
    joined = []
    for w in toks:
        j = joined[-1] if joined else None
        if j and abs(w["top"] - j["top"]) < 2 and 0 <= w["x0"] - j["x1"] < 6:
            j["text"] += " " + w["text"]; j["x1"] = w["x1"]; j["bottom"] = max(j["bottom"], w["bottom"])
        else:
            joined.append(w)
    toks = joined
    cols = []
    for w in sorted(toks, key=lambda w: w["top"]):
        cx = (w["x0"] + w["x1"]) / 2
        for c in cols:
            if abs(c["cx"] - cx) < 18 and 0 <= w["top"] - c["bottom"] < 16:
                c["text"] += " " + w["text"]; c["bottom"] = w["bottom"]
                c["x0"] = min(c["x0"], w["x0"]); c["x1"] = max(c["x1"], w["x1"]); break
        else:
            cols.append({"cx": cx, "text": w["text"], "top": w["top"], "bottom": w["bottom"],
                         "x0": w["x0"], "x1": w["x1"]})
    out = []
    for c in cols:
        ps = parse_periods(c["text"], freq)
        if len(ps) == 1 and not CONNECTOR_IN.search(c["text"]):
            out.append({**c, "period": ps[0].name})
    return out


def norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


pdf = pdfplumber.open(a.pdf)
page_cache = {}


def phrases_of(line, gap=6.0):
    """Words printed close together on one line form a phrase ("QMTS Q1 2024")."""
    out = []
    for w in line:
        if out and w["x0"] - out[-1]["x1"] < gap:
            out[-1] = {**out[-1], "text": out[-1]["text"] + " " + w["text"], "x1": w["x1"]}
        else:
            out.append(dict(w))
    return out


def reaches(line):
    """Each phrase of a header line with the horizontal range it heads:
    up to half-way to the next phrase on each side."""
    ph = phrases_of(line)
    out = []
    for i, p in enumerate(ph):
        lo = (ph[i - 1]["x1"] + p["x0"]) / 2 if i else -1e9
        hi = (p["x1"] + ph[i + 1]["x0"]) / 2 if i + 1 < len(ph) else 1e9
        out.append({**p, "lo": lo, "hi": hi})
    return out


def page_data(p):
    if p not in page_cache:
        ws = pdf.pages[p - 1].extract_words(x_tolerance=1.5)
        if decimal_mark == "auto":
            mark = _detect_decimal_mark([[""] + [w["text"] for w in ws]])
        else:
            mark = decimal_mark
        page_cache[p] = (lines_of(ws), period_columns(ws), mark)
    return page_cache[p]


def tokens(text):
    return [t for t in re.findall(r"[a-z]+", text.lower()) if len(t) > 1]


seen, stats, problems = set(), defaultdict(int), []
for key, spec in tables.items():
    if spec in seen:
        continue
    seen.add(spec)
    f = os.path.join(a.clean_dir, f"{key}_clean.csv")
    if not os.path.exists(f) or os.path.getsize(f) < 5:
        continue
    df = pd.read_csv(f)
    pcols = [c for c in df.columns if c not in ("label", "section", "segment")]
    stats["tables"] += 1
    cands = []                                   # (label_text, {period: [values]}) per line
    for p in pages(spec):
        lines, heads, MARK["m"] = page_data(p)
        header_lines = []                 # the heading block above, with phrase reaches
        last_data = False
        pending = ""                      # first part of a label wrapped over two lines
        for ln in lines:
            ln = merge_numbers(ln)
            text = [w for w in ln if not NUM.match(w["text"])]
            nums = [w for w in ln if NUM.match(w["text"])]
            y = ln[0]["top"]
            above_h = [h for h in heads if h["bottom"] < y]
            if above_h and nums:
                # numbers left of the period columns are labels (e.g. deciles "1".."10")
                left_edge = min(h["x0"] for h in above_h) - 15
                # a period heading centred over several columns starts further
                # right than its columns: use the leftmost column heading instead
                col_heads = [ph["x0"] for ph in header_lines[-1][1][1:]] if header_lines else []
                if col_heads:
                    left_edge = min(left_edge, min(col_heads) - 15)
                lab_nums = [w for w in nums if w["x1"] < left_edge]
                nums = [w for w in nums if w["x1"] >= left_edge]
                text = sorted(text + lab_nums, key=lambda w: w["x0"])
            # heading line: no numbers other than years / periods
            data_nums = [w for w in nums if not PERIOD_TOKEN.match(w["text"].strip("()"))]
            if not data_nums:
                rl = reaches(ln)
                if last_data and len(rl) >= 2:
                    header_lines = []         # a new heading block starts
                header_lines.append((y, rl))
            last_data = bool(data_nums)
            if not nums:
                pending = (pending + " " + " ".join(w["text"] for w in text)).strip()
                continue
            own = " ".join(w["text"] for w in text if w["x1"] < nums[0]["x0"])
            label = (pending + " " + own).strip() if pending else own
            pending = ""
            byp = defaultdict(list)
            for w in nums:
                cx = (w["x0"] + w["x1"]) / 2
                above = [h for h in heads if h["bottom"] < y]
                if above:
                    # nearest heading block above this line, then nearest column in it
                    top_block = max(h["bottom"] for h in above)
                    block = [h for h in above if top_block - h["bottom"] < 40]
                    h = min(block, key=lambda h: abs(h["cx"] - cx))
                    gaps = sorted(abs(b["cx"] - a_["cx"]) for a_ in block for b in block if b is not a_)
                    limit = (gaps[0] / 2 if gaps else 60) + 2
                    if abs(h["cx"] - cx) <= max(limit, 20):
                        byp[h["period"]].append(to_num(w["text"]))
            # positions of numbers, for columns named with sub-headings ("Male | Q1_2024")
            pos = [((w["x0"] + w["x1"]) / 2, to_num(w["text"])) for w in nums]
            cands.append((norm(label), byp, [to_num(w["text"]) for w in nums], pos,
                          [r for _, r in header_lines if _ < y]))
    for _, r in df.iterrows():
        vals = {c: (None if pd.isna(r[c]) else float(r[c])) for c in pcols}
        if all(v is None for v in vals.values()):
            continue
        stats["rows"] += 1
        # A label may have been renamed on purpose by the series' label
        # corrections (e.g. "Outside the Labour Force" -> "Not economically
        # active"); accept the printed name as well.
        labs = {norm(r["label"])} | {norm(r["label"]).replace(norm(good), norm(bad.replace("\n", " ")))
                                     for bad, good in corrections.items()
                                     if norm(good) and norm(good) in norm(r["label"])}
        lab = norm(r["label"])
        nonnull = {c: v for c, v in vals.items() if v is not None}
        stats["values"] += len(nonnull)
        best = None
        for L, byp, allnums, pos, hlines in cands:
            if not any((x[:12] and x[:12] in L) or (L and x.startswith(L[:12])) for x in labs) and L:
                continue
            ok = 0
            for c, v in nonnull.items():
                period = c.split(" | ")[-1]
                group = c.split(" | ")[0] if " | " in c else ""
                words = tokens(group)
                heads_w = {t for hl in hlines for ph in hl for t in tokens(ph["text"])}
                if words and all(t in heads_w for t in words):
                    # every sub-heading word, and the period, must head the number's position
                    def under(x, test):
                        return any(test(ph) and ph["lo"] <= x <= ph["hi"] for hl in hlines for ph in hl)
                    if any(x is not None and abs(x - v) < 1e-6
                           and all(under(cx, lambda ph, t=t: t in tokens(ph["text"])) for t in words)
                           and (under(cx, lambda ph: [q.name for q in parse_periods(ph["text"], freq)] == [period])
                                or any(abs(z - v) < 1e-6 for z in byp.get(period, []) if z is not None))
                           for cx, x in pos):
                        ok += 1
                elif any(x is not None and abs(x - v) < 1e-6 for x in byp.get(period, [])):
                    ok += 1
            if best is None or ok > best:
                best = ok
            if ok == len(nonnull):
                break
        if best == len(nonnull):
            stats["rows_ok"] += 1; stats["values_ok"] += len(nonnull)
        else:
            stats["values_ok"] += best or 0
            problems.append((key, r["label"], nonnull, best))

print(f"distinct tables checked: {stats['tables']}")
print(f"rows: {stats['rows']}  rows with every (label, period, value) confirmed: {stats['rows_ok']}")
print(f"values: {stats['values']}  confirmed: {stats['values_ok']}  unconfirmed: {stats['values'] - stats['values_ok']}")
for p in problems:
    print("UNCONFIRMED", p)
