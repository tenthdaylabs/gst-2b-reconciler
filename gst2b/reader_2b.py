"""Read GSTR-2B as downloaded from the GST portal: the JSON file or the Excel file.

What each field means and where the layout was learned is written down in docs/FORMATS.md.
The reader refuses a layout it does not recognise and says what it saw. It never guesses.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .model import CRN, DBN, INV, Doc, InputError
from .normalize import amount, parse_date

SECTIONS_READ = ("b2b", "b2ba", "cdnr", "cdnra")
SECTIONS_NOT_READ = ("isd", "isda", "impg", "impgsez", "ecom", "ecoma")


@dataclass
class TwoB:
    gstin: str = ""
    period: str = ""          # MMYYYY as the portal writes it
    generated: str = ""
    docs: list[Doc] = field(default_factory=list)
    skipped: dict = field(default_factory=dict)   # section -> count of documents not reconciled in 0.1
    rejected: int = 0                             # documents rejected on IMS (docRejdata), counted only
    files: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def read(paths: list[str | Path]) -> TwoB:
    out = TwoB()
    for p in paths:
        p = Path(p)
        if not p.exists():
            raise InputError(f"GSTR-2B file not found: {p}")
        suffix = p.suffix.lower()
        if suffix == ".json":
            part = read_json(p)
        elif suffix in (".xlsx", ".xlsm"):
            part = read_excel(p)
        elif suffix == ".zip":
            raise InputError(f"{p.name} is a zip file. Unzip it first and pass the .json (or .xlsx) inside.")
        elif suffix == ".xls":
            raise InputError(f"{p.name} is an old .xls file. Open it in Excel and save it as .xlsx, then run again.")
        else:
            raise InputError(f"{p.name}: expected the GSTR-2B .json or .xlsx from the GST portal.")
        _merge(out, part, p)
    n = len(out.docs)
    for i, d in enumerate(out.docs, 1):
        d.id = f"2B-{i:04d}" if n < 10000 else f"2B-{i:05d}"
    return out


def _merge(out: TwoB, part: TwoB, p: Path):
    if out.gstin and part.gstin and out.gstin != part.gstin:
        raise InputError(f"{p.name} is for GSTIN {part.gstin}, the other 2B file is for {out.gstin}. Use one GSTIN per run.")
    if out.period and part.period and out.period != part.period:
        raise InputError(f"{p.name} is for period {part.period}, the other 2B file is for {out.period}. Use one period per run.")
    out.gstin = out.gstin or part.gstin
    out.period = out.period or part.period
    out.generated = out.generated or part.generated
    out.docs.extend(part.docs)
    for k, v in part.skipped.items():
        out.skipped[k] = out.skipped.get(k, 0) + v
    out.rejected += part.rejected
    out.files.append(p.name)
    out.warnings.extend(part.warnings)


# ---------------------------------------------------------------- JSON

def read_json(p: Path) -> TwoB:
    try:
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise InputError(f"{p.name} is not valid JSON ({e.msg} at line {e.lineno}). Download it again from the portal.") from None
    if not isinstance(raw, dict):
        raise InputError(f"{p.name}: expected a JSON object at the top, found {type(raw).__name__}.")
    body = raw.get("data") if isinstance(raw.get("data"), dict) else raw
    if "docdata" not in body:
        seen = ", ".join(sorted(body.keys())[:20]) or "nothing"
        hint = ""
        if "b2b" in body and "fp" in body:
            hint = " This looks like a GSTR-2A file (it has 'fp' and 'b2b' at the top). This tool reads GSTR-2B."
        raise InputError(f"{p.name}: could not find 'docdata', the part of a GSTR-2B JSON that lists the documents. "
                         f"Top-level keys seen: {seen}.{hint}")
    out = TwoB(gstin=str(body.get("gstin", "")), period=str(body.get("rtnprd", "")), generated=str(body.get("gendt", "")))
    docdata = body["docdata"] or {}
    if not isinstance(docdata, dict):
        raise InputError(f"{p.name}: 'docdata' should be an object of sections (b2b, cdnr, ...), found {type(docdata).__name__}.")
    for section, suppliers in docdata.items():
        if section not in SECTIONS_READ:
            count = _count_docs(suppliers)
            if count:
                out.skipped[section] = out.skipped.get(section, 0) + count
            continue
        if not isinstance(suppliers, list):
            raise InputError(f"{p.name}: section '{section}' should be a list of suppliers, found {type(suppliers).__name__}.")
        for si, sup in enumerate(suppliers):
            ctin = sup.get("ctin")
            if not ctin:
                raise InputError(f"{p.name}: supplier {si + 1} in '{section}' has no 'ctin' (supplier GSTIN). "
                                 f"Keys seen: {', '.join(sorted(sup.keys()))}.")
            docs_key = "nt" if section.startswith("cdnr") else "inv"
            docs = sup.get(docs_key)
            if docs is None:
                raise InputError(f"{p.name}: supplier {ctin} in '{section}' has no '{docs_key}' list. "
                                 f"Keys seen: {', '.join(sorted(sup.keys()))}.")
            for di, d in enumerate(docs):
                out.docs.append(_json_doc(p, section, sup, d, si, di))
    rej = body.get("docRejdata") or {}
    if isinstance(rej, dict):
        out.rejected = sum(_count_docs(v) for v in rej.values())
    return out


def _count_docs(suppliers) -> int:
    if not isinstance(suppliers, list):
        return 0
    n = 0
    for s in suppliers:
        if isinstance(s, dict):
            inner = [v for k, v in s.items() if k in ("inv", "nt", "doclist", "boe", "docs") and isinstance(v, list)]
            n += sum(len(v) for v in inner) if inner else 1
    return n


def _json_doc(p: Path, section: str, sup: dict, d: dict, si: int, di: int) -> Doc:
    where = f"{p.name} {section} supplier {si + 1} document {di + 1}"
    is_note = section.startswith("cdnr")
    number = d.get("ntnum") if is_note else d.get("inum")
    if not number:
        key = "ntnum" if is_note else "inum"
        raise InputError(f"{where}: no '{key}' (document number). Keys seen: {', '.join(sorted(d.keys()))}.")
    try:
        dt = parse_date(d.get("dt"))
    except ValueError:
        raise InputError(f"{where}: date 'dt' is {d.get('dt')!r}; expected DD-MM-YYYY.") from None
    heads = {}
    items = d.get("items") or []
    for h in ("txval", "igst", "cgst", "sgst", "cess"):
        v = d.get(h)
        if v is None and items:
            v = sum(float(it.get(h) or 0) for it in items)
        heads[h] = float(v or 0)
    if d.get("txval") is None and not items:
        hint = (" Line items under 'itms' / 'itm_det' are how GSTR-1 and GSTR-2A files are laid out; a GSTR-2B from the "
                "portal has 'txval' on the document or 'items'.") if "itms" in d else ""
        raise InputError(f"{where}: no taxable value ('txval') on the document and no 'items'. "
                         f"Keys seen: {', '.join(sorted(d.keys()))}.{hint}")
    if is_note:
        typ = str(d.get("typ", "")).upper()
        if typ not in ("C", "D"):
            raise InputError(f"{where}: note type 'typ' is {d.get('typ')!r}; expected C (credit) or D (debit).")
        doc_type = CRN if typ == "C" else DBN
    else:
        doc_type = INV
    original_number, original_date = "", None
    if section.endswith("a"):
        original_number = str(d.get("ontnum") if is_note else d.get("oinum") or "")
        try:
            original_date = parse_date(d.get("ontdt") if is_note else d.get("oidt"))
        except ValueError:
            original_date = None
    return Doc(
        side="2b", id="", gstin=str(sup.get("ctin", "")).upper(), number=str(number), date=dt,
        taxable=round(heads["txval"], 2), igst=round(heads["igst"], 2), cgst=round(heads["cgst"], 2),
        sgst=round(heads["sgst"], 2), cess=round(heads["cess"], 2),
        value=float(d["val"]) if d.get("val") is not None else None, doc_type=doc_type,
        supplier=str(sup.get("trdnm", "")), section=section, original_number=original_number, original_date=original_date,
        itc_availability=str(d.get("itcavl", "")), itc_reason=str(d.get("rsn", "") or ""), reverse_charge=str(d.get("rev", "")),
        supplier_period=str(sup.get("supprd", "")), supplier_filed=str(sup.get("supfildt", "")), source=where,
        truth=str(d.get("_truth", "")), fault=str(d.get("_fault", "")),
    )


# ---------------------------------------------------------------- Excel

# Sheet name -> (section, is_note, has "original details" columns in front)
EXCEL_SHEETS = {
    "B2B": ("b2b", False),
    "B2BA": ("b2ba", False),
    "B2B-CDNR": ("cdnr", True),
    "B2B-CDNRA": ("cdnra", True),
}
OTHER_DOC_SHEETS = ("ECO", "ECOA", "ISD", "ISDA", "IMPG", "IMPGA", "IMPGSEZ", "IMPGSEZA")


def _norm(s) -> str:
    s = str(s or "").replace("₹", "").replace("\n", " ")
    return re.sub(r"[^a-z0-9%/|]+", " ", s.lower()).strip()


def header_labels(ws, top: int, bottom: int) -> dict[int, str]:
    """Combine a header block of rows top..bottom into one label per column, filling merged cells."""
    grid: dict[tuple[int, int], str] = {}
    for r in range(top, bottom + 1):
        for c in range(1, ws.max_column + 1):
            v = ws.cell(r, c).value
            if v not in (None, ""):
                grid[(r, c)] = str(v).strip()
    for rng in ws.merged_cells.ranges:
        v = grid.get((rng.min_row, rng.min_col))
        if v is None:
            continue
        for r in range(max(rng.min_row, top), min(rng.max_row, bottom) + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                grid.setdefault((r, c), v)
    labels = {}
    for c in range(1, ws.max_column + 1):
        parts = []
        for r in range(top, bottom + 1):
            v = grid.get((r, c))
            if v and (not parts or parts[-1] != v):
                parts.append(v)
        if parts:
            labels[c] = " | ".join(parts)
    return labels


def _find_header(ws, first_label: str, max_rows: int = 15) -> int | None:
    for r in range(1, min(ws.max_row, max_rows) + 1):
        for c in range(1, min(ws.max_column, 6) + 1):
            if _norm(ws.cell(r, c).value) == _norm(first_label):
                return r
    return None


# label patterns (normalised) the reader needs, per kind of sheet
_INV_FIELDS = {
    "gstin": ["gstin of supplier"],
    "supplier": ["trade/legal name"],
    "number": ["invoice details | invoice number"],
    "type": ["invoice details | invoice type"],
    "date": ["invoice details | invoice date"],
    "value": ["invoice details | invoice value"],
    "taxable": ["taxable value"],
    "igst": ["tax amount | integrated tax"],
    "cgst": ["tax amount | central tax"],
    "sgst": ["tax amount | state/ut tax"],
    "cess": ["tax amount | cess"],
}
_NOTE_FIELDS = {
    "gstin": ["gstin of supplier"],
    "supplier": ["trade/legal name"],
    "number": ["credit note/debit note details | note number"],
    "type": ["credit note/debit note details | note type"],
    "date": ["credit note/debit note details | note date"],
    "value": ["credit note/debit note details | note value"],
    "taxable": ["taxable value"],
    "igst": ["tax amount | integrated tax"],
    "cgst": ["tax amount | central tax"],
    "sgst": ["tax amount | state/ut tax"],
    "cess": ["tax amount | cess"],
}
_OPTIONAL = {
    "period": ["gstr 1/iff/gstr 5 period", "gstr 1/iff period"],
    "filed": ["gstr 1/iff/gstr 5 filing date", "gstr 1/iff filing date"],
    "itc": ["itc availability"],
    "reason": ["reason"],
    "rev": ["supply attract reverse charge"],
    "orig_number": ["original details | invoice number", "original details | note number"],
    "orig_date": ["original details | invoice date", "original details | note date"],
}


def _pick(labels: dict[int, str], patterns: list[str], skip_original: bool) -> int | None:
    for pat in patterns:
        for c, lab in labels.items():
            n = _norm(lab)
            if skip_original and n.startswith("original details"):
                continue
            n2 = n.replace("revised details | ", "")
            pat = _norm(pat)
            if n2 == pat or n2.startswith(pat):
                return c
    return None


def read_excel(p: Path) -> TwoB:
    import openpyxl

    try:
        wb = openpyxl.load_workbook(p, data_only=True)
    except Exception as e:  # noqa: BLE001
        raise InputError(f"{p.name}: could not open as Excel ({e.__class__.__name__}). Is it the 2B Excel from the portal?") from None
    names = {n.strip().upper(): n for n in wb.sheetnames}
    if "B2B" not in names and "B2B-CDNR" not in names:
        raise InputError(f"{p.name}: this does not look like a GSTR-2B Excel download. Expected sheets named 'B2B' and "
                         f"'B2B-CDNR'. Sheets seen: {', '.join(wb.sheetnames)}.")
    out = TwoB()
    if "READ ME" in names:
        out.gstin, out.period = _read_me(wb[names["READ ME"]])
    for sheet, (section, is_note) in EXCEL_SHEETS.items():
        if sheet not in names:
            continue
        ws = wb[names[sheet]]
        amended = section.endswith("a")
        top = _find_header(ws, "Original Details") if amended else _find_header(ws, "GSTIN of supplier")
        if top is None:
            if ws.max_row <= 1:
                continue
            raise InputError(f"{p.name} sheet {sheet}: could not find the header row "
                             f"('{'Original Details' if amended else 'GSTIN of supplier'}' in the first 15 rows). "
                             f"First cells seen: {_first_cells(ws)}.")
        bottom = top + (2 if amended else 1)
        labels = header_labels(ws, top, bottom)
        fields = _NOTE_FIELDS if is_note else _INV_FIELDS
        cols, missing = {}, []
        for k, pats in fields.items():
            c = _pick(labels, pats, skip_original=amended)
            if c is None:
                missing.append(pats[0])
            cols[k] = c
        if missing:
            seen = "; ".join(f"{_col(c)}: {lab}" for c, lab in labels.items())
            raise InputError(f"{p.name} sheet {sheet}: could not find column(s) {', '.join(repr(m) for m in missing)}. "
                             f"Header seen: {seen}.")
        for k, pats in _OPTIONAL.items():
            if k.startswith("orig") and not amended:
                continue
            cols[k] = _pick(labels, pats, skip_original=not k.startswith("orig"))
        for r in range(bottom + 1, ws.max_row + 1):
            row = {k: (ws.cell(r, c).value if c else None) for k, c in cols.items()}
            if not row["gstin"] and not row["number"]:
                continue
            out.docs.append(_excel_doc(p, sheet, section, is_note, r, row))
    for sheet in OTHER_DOC_SHEETS:
        if sheet in names:
            n = _data_rows(wb[names[sheet]])
            if n:
                out.skipped[sheet.lower()] = out.skipped.get(sheet.lower(), 0) + n
    rej = [n for n in wb.sheetnames if "rejected" in n.lower() and n.strip().upper() != "ITC REJECTED"]
    for n in rej:
        out.rejected += _data_rows(wb[n])
    return out


def _data_rows(ws) -> int:
    """Rows with data under a sheet's header block (6 rows, or 7 when row 5 says 'Original Details')."""
    bottom = 7 if _norm(ws.cell(5, 1).value) == "original details" else 6
    return sum(1 for r in range(bottom + 1, ws.max_row + 1)
               if any(ws.cell(r, c).value not in (None, "") for c in range(1, 4)))


def _col(c: int) -> str:
    from openpyxl.utils import get_column_letter
    return get_column_letter(c)


def _first_cells(ws) -> str:
    vals = []
    for r in range(1, min(ws.max_row, 8) + 1):
        v = ws.cell(r, 1).value
        if v not in (None, ""):
            vals.append(f"A{r}={str(v)[:40]!r}")
    return ", ".join(vals) or "empty"


_MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                        "september", "october", "november", "december"], 1)}


def _read_me(ws) -> tuple[str, str]:
    gstin, fy, month = "", "", ""
    for r in range(1, min(ws.max_row, 15) + 1):
        k = _norm(ws.cell(r, 1).value)
        v = next((ws.cell(r, c).value for c in range(2, 7) if ws.cell(r, c).value not in (None, "")), "")
        if k == "gstin":
            gstin = str(v).strip().upper()
        elif k == "financial year":
            fy = str(v).strip()
        elif k == "tax period":
            month = str(v).strip().lower()
    period = ""
    m = _MONTHS.get(month)
    fy_m = re.match(r"(\d{4})", fy)
    if m and fy_m:
        start = int(fy_m.group(1))
        period = f"{m:02d}{start if m >= 4 else start + 1}"
    return gstin, period


def _excel_doc(p: Path, sheet: str, section: str, is_note: bool, r: int, row: dict) -> Doc:
    where = f"{p.name} sheet {sheet} row {r}"
    try:
        dt = parse_date(row["date"])
    except ValueError:
        raise InputError(f"{where}: date {row['date']!r} is not a date (expected DD/MM/YYYY).") from None
    vals = {}
    for k in ("taxable", "igst", "cgst", "sgst", "cess", "value"):
        try:
            vals[k] = amount(row[k])
        except ValueError:
            raise InputError(f"{where}: {k} is {row[k]!r}, not an amount.") from None
    if is_note:
        t = _norm(row["type"])
        if t.startswith("credit") or t == "c":
            doc_type = CRN
        elif t.startswith("debit") or t == "d":
            doc_type = DBN
        else:
            raise InputError(f"{where}: note type {row['type']!r}; expected 'Credit Note' or 'Debit Note'.")
    else:
        doc_type = INV
    orig_date = None
    if row.get("orig_date"):
        try:
            orig_date = parse_date(row["orig_date"])
        except ValueError:
            orig_date = None
    itc = _norm(row.get("itc"))
    return Doc(
        side="2b", id="", gstin=str(row["gstin"] or "").strip().upper(), number=str(row["number"] or "").strip(), date=dt,
        taxable=vals["taxable"] or 0.0, igst=vals["igst"] or 0.0, cgst=vals["cgst"] or 0.0, sgst=vals["sgst"] or 0.0,
        cess=vals["cess"] or 0.0, value=vals["value"], doc_type=doc_type, supplier=str(row["supplier"] or "").strip(),
        section=section, original_number=str(row.get("orig_number") or "").strip(), original_date=orig_date,
        itc_availability={"yes": "Y", "no": "N", "temporary": "T"}.get(itc, str(row.get("itc") or "")),
        itc_reason=str(row.get("reason") or ""), reverse_charge={"yes": "Y", "no": "N"}.get(_norm(row.get("rev")), str(row.get("rev") or "")),
        supplier_period=str(row.get("period") or ""), supplier_filed=str(row.get("filed") or ""), source=where,
    )
