"""Read a purchase register exported from any accounting software (Excel or CSV).

The columns are found by rules (header words), shown to the person, and saved per client as YAML, so the next
month runs with one command. If a needed column is not found, the reader stops and lists what it saw.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path

from .model import CRN, DBN, INV, Doc, InputError
from .normalize import amount, parse_date

# Field -> header words, best first. Compared after lower-casing and removing punctuation.
SYNONYMS: dict[str, list[str]] = {
    "gstin": ["supplier gstin", "party gstin", "gstin of supplier", "gstin/uin", "gstin uin", "gstin", "gst no",
              "gst number", "gstin no", "supplier gst no", "party gst no"],
    "number": ["supplier invoice no", "supplier invoice number", "supplier inv no", "supplier bill no", "party bill no",
               "party invoice no", "bill no", "invoice no", "invoice number", "inv no", "bill number", "ref no",
               "invoice | no", "invoice | number", "bill | no", "reference no"],
    "date": ["supplier invoice date", "supplier inv date", "supplier bill date", "party bill date", "party invoice date",
             "bill date", "invoice date", "inv date", "invoice | date", "bill | date", "date"],
    "taxable": ["taxable value", "taxable amount", "taxable amt", "assessable value", "taxable", "value"],
    "igst": ["input igst", "igst amount", "igst amt", "igst", "integrated tax", "tax | igst"],
    "cgst": ["input cgst", "cgst amount", "cgst amt", "cgst", "central tax", "tax | cgst"],
    "sgst": ["input sgst", "sgst amount", "sgst amt", "sgst/utgst", "sgst", "utgst", "state tax", "state/ut tax", "tax | sgst"],
    "cess": ["input cess", "cess amount", "cess amt", "cess", "tax | cess"],
    "value": ["invoice value", "gross total", "bill amount", "bill amt", "invoice amount", "total amount", "invoice | value",
              "bill | amount", "total"],
    "doc_type": ["voucher type", "vch type", "document type", "doc type", "type"],
    "supplier": ["supplier name", "party name", "name of supplier", "particulars", "party", "supplier | name", "trade name",
                 "supplier", "name"],
}
REQUIRED = ("gstin", "number", "date", "taxable")
TAX_FIELDS = ("igst", "cgst", "sgst")
FIELD_WORDS = {
    "gstin": "supplier GSTIN", "number": "supplier's invoice number", "date": "supplier's invoice date",
    "taxable": "taxable value", "igst": "IGST", "cgst": "CGST", "sgst": "SGST/UTGST", "cess": "cess",
    "value": "invoice value", "doc_type": "document type", "supplier": "supplier name",
}
_TOTAL_ROW = re.compile(r"^\s*(grand\s+)?total\b|^\s*sub\s*total\b|^\s*opening|^\s*closing", re.I)


def norm(s) -> str:
    s = str(s or "").replace("₹", "").replace("\n", " ").lower()
    s = re.sub(r"\((rs|inr)\.?\)|\brs\.?\b|\binr\b", " ", s)
    s = re.sub(r"[^a-z0-9/|]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


@dataclass
class Table:
    """A sheet as rows of cell values, with the header found."""
    name: str
    rows: list[list]
    header_top: int = 0       # 0-based row index of the first header row
    header_bottom: int = 0
    labels: dict[int, str] = field(default_factory=dict)


@dataclass
class Mapping:
    columns: dict[str, str]           # field -> header label as seen in the file
    sheet: str | None = None
    date_order: str = "day-first"
    credit_words: list[str] = field(default_factory=lambda: ["credit"])
    debit_words: list[str] = field(default_factory=lambda: ["debit"])
    skip_words: list[str] = field(default_factory=list)   # document types to leave out, e.g. "journal"
    negative_is_credit_note: bool = True

    def to_dict(self) -> dict:
        return {"sheet": self.sheet, "date_order": self.date_order, "columns": dict(self.columns),
                "credit_note_words": self.credit_words, "debit_note_words": self.debit_words,
                "skip_document_types": self.skip_words, "negative_amount_means_credit_note": self.negative_is_credit_note}

    @classmethod
    def from_dict(cls, d: dict) -> "Mapping":
        if not isinstance(d, dict) or not isinstance(d.get("columns"), dict):
            raise InputError("The mapping file has no 'columns' section. Run 'gst2b init' to make a fresh one.")
        cols = {k: str(v) for k, v in d["columns"].items() if v not in (None, "")}
        unknown = [k for k in cols if k not in SYNONYMS]
        if unknown:
            raise InputError(f"The mapping file names unknown field(s): {', '.join(unknown)}. "
                             f"Known fields: {', '.join(SYNONYMS)}.")
        return cls(columns=cols, sheet=d.get("sheet"), date_order=d.get("date_order", "day-first"),
                   credit_words=list(d.get("credit_note_words") or ["credit"]),
                   debit_words=list(d.get("debit_note_words") or ["debit"]),
                   skip_words=list(d.get("skip_document_types") or []),
                   negative_is_credit_note=bool(d.get("negative_amount_means_credit_note", True)))


# ---------------------------------------------------------------- loading

def load_tables(path: Path) -> list[Table]:
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm"):
        import openpyxl
        try:
            wb = openpyxl.load_workbook(path, data_only=True)
        except Exception as e:  # noqa: BLE001
            raise InputError(f"{path.name}: could not open as Excel ({e.__class__.__name__}).") from None
        tables = []
        for ws in wb.worksheets:
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            t = Table(ws.title, rows)
            # fill merged cells so a group header covers every column under it
            for rng in ws.merged_cells.ranges:
                v = ws.cell(rng.min_row, rng.min_col).value
                for r in range(rng.min_row, rng.max_row + 1):
                    for c in range(rng.min_col, rng.max_col + 1):
                        if r - 1 < len(rows) and c - 1 < len(rows[r - 1]) and rows[r - 1][c - 1] in (None, ""):
                            rows[r - 1][c - 1] = v
            t.merged = [(m.min_row - 1, m.max_row - 1, m.min_col - 1, m.max_col - 1) for m in ws.merged_cells.ranges]
            tables.append(t)
        return tables
    if suffix in (".csv", ".txt"):
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        rows = [list(r) for r in csv.reader(io.StringIO(text), dialect)]
        t = Table(path.stem, rows)
        t.merged = []
        return [t]
    if suffix == ".xls":
        raise InputError(f"{path.name} is an old .xls file. Open it in Excel and save it as .xlsx (or export CSV), then run again.")
    raise InputError(f"{path.name}: expected a purchase register as .xlsx or .csv.")


def _cell_text(v) -> str:
    return "" if v is None else str(v).strip()


def _row_label_score(row: list) -> int:
    score = 0
    for v in row:
        n = norm(v)
        if not n or len(n) > 40:
            continue
        if any(n == s or n.endswith(" " + s) for syns in SYNONYMS.values() for s in syns if "|" not in s):
            score += 1
    return score


def find_header(t: Table, max_scan: int = 30) -> None:
    """Pick the header row (most cells that look like column names). Joins a group row above it if merged."""
    best, best_i = 0, -1
    for i, row in enumerate(t.rows[:max_scan]):
        s = _row_label_score(row)
        if s > best:
            best, best_i = s, i
    if best < 3:
        preview = []
        for i, row in enumerate(t.rows[:8]):
            cells = [c for c in (_cell_text(v) for v in row) if c]
            if cells:
                preview.append(f"row {i + 1}: {' | '.join(cells[:10])}")
        raise InputError(f"Could not find a header row in sheet '{t.name}' (a row with names like GSTIN, Invoice No, "
                         f"Date, Taxable Value). First rows seen: " + ("; ".join(preview) or "the sheet is empty") + ".")
    top = best_i
    # A row above that is part of a merged group header (e.g. 'Invoice' over No / Date / Value)
    if best_i > 0:
        above = t.rows[best_i - 1]
        merged_above = any(m[0] <= best_i - 1 <= m[1] and m[3] > m[2] for m in getattr(t, "merged", []))
        if merged_above and sum(1 for v in above if _cell_text(v)) >= 2:
            top = best_i - 1
    t.header_top, t.header_bottom = top, best_i
    width = max(len(r) for r in t.rows[top:best_i + 1])
    labels = {}
    for c in range(width):
        parts = []
        for r in range(top, best_i + 1):
            v = _cell_text(t.rows[r][c]) if c < len(t.rows[r]) else ""
            if v and (not parts or parts[-1] != v):
                parts.append(v)
        if parts:
            labels[c] = " | ".join(parts)
    t.labels = labels


def detect(t: Table) -> tuple[dict[str, str], list[str]]:
    """Field -> header label, and the fields not found."""
    if not t.labels:
        find_header(t)
    taken: set[int] = set()
    found: dict[str, str] = {}
    order = ["gstin", "number", "date", "taxable", "igst", "cgst", "sgst", "cess", "doc_type", "value", "supplier"]
    for f in order:
        best = None
        for rank, syn in enumerate(SYNONYMS[f]):
            for c, lab in t.labels.items():
                if c in taken:
                    continue
                full, last = norm(lab), norm(lab.split("|")[-1])
                if full == norm(syn) or (last == norm(syn) and "|" not in syn):
                    best = (rank, c)
                    break
            if best:
                break
        if best:
            taken.add(best[1])
            found[f] = t.labels[best[1]]
    missing = [f for f in REQUIRED if f not in found]
    if not any(f in found for f in TAX_FIELDS):
        missing.append("igst/cgst/sgst")
    return found, missing


def describe_labels(t: Table) -> str:
    from openpyxl.utils import get_column_letter
    return "; ".join(f"{get_column_letter(c + 1)}: {lab}" for c, lab in t.labels.items())


def pick_table(tables: list[Table], sheet: str | None) -> Table:
    if sheet:
        for t in tables:
            if t.name == sheet:
                return t
        raise InputError(f"Sheet '{sheet}' named in the mapping is not in the file. Sheets seen: {', '.join(t.name for t in tables)}.")
    best, best_score = None, -1
    for t in tables:
        s = max((_row_label_score(r) for r in t.rows[:30]), default=0)
        if s > best_score:
            best, best_score = t, s
    return best


def suggest_mapping(path: Path) -> tuple[Mapping, list[str], Table]:
    tables = load_tables(path)
    t = pick_table(tables, None)
    find_header(t)
    cols, missing = detect(t)
    return Mapping(columns=cols, sheet=t.name if len(tables) > 1 else None), missing, t


# ---------------------------------------------------------------- reading

@dataclass
class Books:
    docs: list[Doc]
    mapping: Mapping
    file: str
    sheet: str
    skipped_rows: list[str] = field(default_factory=list)   # reason per row left out, shown in the summary


def read(path: str | Path, mapping: Mapping | None = None) -> Books:
    path = Path(path)
    if not path.exists():
        raise InputError(f"Purchase register not found: {path}")
    tables = load_tables(path)
    if mapping is None:
        mapping, missing, t = suggest_mapping(path)
        if missing:
            raise InputError(missing_message(path, t, mapping.columns, missing))
    t = pick_table(tables, mapping.sheet)
    find_header(t)
    by_label = {norm(lab): c for c, lab in t.labels.items()}
    by_last = {}
    for c, lab in t.labels.items():
        by_last.setdefault(norm(lab.split("|")[-1]), c)
    cols: dict[str, int] = {}
    not_found = []
    for f, label in mapping.columns.items():
        c = by_label.get(norm(label), by_last.get(norm(label)))
        if c is None:
            not_found.append(f"{FIELD_WORDS.get(f, f)} ('{label}')")
        else:
            cols[f] = c
    if not_found:
        raise InputError(f"{path.name}: the saved mapping expects column(s) {', '.join(not_found)}, but the file does not "
                         f"have them. Header seen: {describe_labels(t)}. If the export layout changed, run "
                         f"'gst2b init <client> --books {path.name}' again.")
    missing = [f for f in REQUIRED if f not in cols]
    if missing or not any(f in cols for f in TAX_FIELDS):
        raise InputError(missing_message(path, t, mapping.columns, missing or ["igst/cgst/sgst"]))
    month_first = mapping.date_order == "month-first"
    docs, skipped = [], []
    for i in range(t.header_bottom + 1, len(t.rows)):
        row = t.rows[i]
        get = lambda f: row[cols[f]] if f in cols and cols[f] < len(row) else None  # noqa: E731
        texts = [_cell_text(v) for v in row]
        if not any(texts):
            continue
        if any(_TOTAL_ROW.match(x) for x in texts[:4] if x):
            continue
        gst, num = _cell_text(get("gstin")), _cell_text(get("number"))
        if num.endswith(".0") and isinstance(get("number"), float):
            num = num[:-2]
        if not gst and not num:
            continue
        where = f"{path.name} row {i + 1}"
        dtype_text = norm(get("doc_type")) if "doc_type" in cols else ""
        if dtype_text and any(w.lower() in dtype_text for w in mapping.skip_words):
            skipped.append(f"{where}: document type '{get('doc_type')}' is set to be left out")
            continue
        if not gst:
            skipped.append(f"{where}: no GSTIN (unregistered supplier or import), not in 2B")
            continue
        if not num:
            raise InputError(f"{where}: GSTIN {gst} has no invoice number in column '{mapping.columns['number']}'.")
        try:
            dt = parse_date(get("date"), month_first=month_first)
        except ValueError:
            raise InputError(f"{where}: '{get('date')}' in column '{mapping.columns['date']}' is not a date.") from None
        vals = {}
        for f in ("taxable", "igst", "cgst", "sgst", "cess", "value"):
            try:
                vals[f] = amount(get(f)) if f in cols else None
            except ValueError:
                raise InputError(f"{where}: '{get(f)}' in column '{mapping.columns[f]}' is not an amount.") from None
        doc_type = INV
        if dtype_text:
            if any(w.lower() in dtype_text for w in mapping.credit_words):
                doc_type = CRN
            elif any(w.lower() in dtype_text for w in mapping.debit_words):
                doc_type = DBN
        negative = (vals["taxable"] or 0) < 0 or any((vals[h] or 0) < 0 for h in ("igst", "cgst", "sgst"))
        if negative and doc_type == INV and mapping.negative_is_credit_note:
            doc_type = CRN
        docs.append(Doc(
            side="books", id="", gstin=re.sub(r"\s", "", gst).upper(), number=num, date=dt,
            taxable=abs(vals["taxable"] or 0.0), igst=abs(vals["igst"] or 0.0), cgst=abs(vals["cgst"] or 0.0),
            sgst=abs(vals["sgst"] or 0.0), cess=abs(vals["cess"] or 0.0),
            value=abs(vals["value"]) if vals["value"] is not None else None, doc_type=doc_type,
            supplier=_cell_text(get("supplier")), source=where,
        ))
    if not docs:
        raise InputError(f"{path.name}: found the header ({describe_labels(t)}) but no rows with a GSTIN and an invoice number under it.")
    for k, d in enumerate(docs, 1):
        d.id = f"B-{k:04d}" if len(docs) < 10000 else f"B-{k:05d}"
    return Books(docs=docs, mapping=mapping, file=path.name, sheet=t.name, skipped_rows=skipped)


def missing_message(path: Path, t: Table, found: dict, missing: list[str]) -> str:
    words = [FIELD_WORDS.get(m, m) for m in missing]
    got = ", ".join(f"{FIELD_WORDS[k]} = '{v}'" for k, v in found.items()) or "nothing"
    return (f"{path.name}: could not find column(s) for {', '.join(words)}. Header seen (sheet '{t.name}', row "
            f"{t.header_bottom + 1}): {describe_labels(t)}. Found so far: {got}. Write the right column names in the "
            f"client's mapping.yaml (run 'gst2b init <client> --books {path.name}' to make one).")


def preview(path: str | Path, mapping: Mapping | None = None, rows: int = 5) -> dict:
    """What the mapping screen shows: the headings found, the field each one is used for, a few rows, and whether the
    whole file reads with that mapping. Never raises for a file problem; the message goes in 'error'."""
    path = Path(path)
    out: dict = {"file": path.name, "labels": [], "mapping": {}, "missing": [], "sample": [], "rows_read": 0,
                 "left_out": [], "error": "", "sheet": None, "sheets": [], "header_row": None, "fields": [
                     {"field": f, "words": FIELD_WORDS[f], "needed": f in REQUIRED} for f in
                     ["gstin", "number", "date", "taxable", "igst", "cgst", "sgst", "cess", "value", "doc_type", "supplier"]]}
    try:
        tables = load_tables(path)
        out["sheets"] = [t.name for t in tables]
        t = pick_table(tables, mapping.sheet if mapping else None)
        find_header(t)
    except InputError as e:
        out["error"] = str(e)
        return out
    out["sheet"] = t.name if len(tables) > 1 else None
    out["header_row"] = t.header_bottom + 1
    # the generated sample registers carry "(sample)" in their title rows; used only to show the sample label
    out["is_sample"] = any("(sample)" in _cell_text(v).lower() for r in t.rows[:t.header_top] for v in r) or \
        any("(sample)" in _cell_text(v).lower() for r in t.rows[:3] for v in r)
    cols = sorted(t.labels)
    out["labels"] = [t.labels[c] for c in cols]
    detected, missing = detect(t)
    use = dict(mapping.columns) if mapping else detected
    out["mapping"] = use
    out["detected"] = detected
    miss = [f for f in REQUIRED if f not in use]
    if not any(f in use for f in TAX_FIELDS):
        miss.append("igst/cgst/sgst")
    out["missing"] = miss
    for i in range(t.header_bottom + 1, min(len(t.rows), t.header_bottom + 1 + 40)):
        row = t.rows[i]
        vals = [_cell_text(row[c]) if c < len(row) else "" for c in cols]
        if any(vals):
            out["sample"].append([str(v.date()) if hasattr(v, "date") and not isinstance(v, str) else v for v in
                                  ([row[c] if c < len(row) else "" for c in cols])])
            out["sample"][-1] = [_show(v) for v in out["sample"][-1]]
        if len(out["sample"]) >= rows:
            break
    if not miss:
        try:
            m = mapping or Mapping(columns=use, sheet=out["sheet"])
            bk = read(path, m)
            out["rows_read"] = len(bk.docs)
            out["left_out"] = bk.skipped_rows
            out["credit_notes"] = sum(1 for d in bk.docs if d.doc_type == CRN)
            out["debit_notes"] = sum(1 for d in bk.docs if d.doc_type == DBN)
        except InputError as e:
            out["error"] = str(e)
    return out


def _show(v) -> str:
    from datetime import date, datetime
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%d-%m-%Y")
    if isinstance(v, date):
        return v.strftime("%d-%m-%Y")
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()
