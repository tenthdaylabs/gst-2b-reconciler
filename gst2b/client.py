"""A client folder: one YAML file with the column mapping and the tolerances, plus inbox/ and out/ folders."""
from __future__ import annotations

from pathlib import Path

import yaml

from .books import FIELD_WORDS, Mapping
from .match import DEFAULT_TOLERANCES
from .model import InputError

FILE = "gst2b.yaml"

TEMPLATE = """\
# GSTR-2B reconciler: settings for one client. Plain text; edit it in any editor.
# Made by gst2b on {today}. Keep one folder per client (per GSTIN).

client: {name_yaml}
gstin: {gstin_yaml}             # the client's own GSTIN; the 2B must be for this GSTIN

# Where the purchase register columns are. Write the column heading exactly as it appears in your export
# (for a two-row merged heading, write both parts joined with ' | ', for example "Invoice | No.").
# The app's Columns page, or 'gst2b init <this folder> --books <your export>', fills this in from the file and shows you what it found.
books:
  sheet: {sheet}              # sheet name in the Excel file; null = the sheet that looks like a register
  date_order: day-first       # day-first (05/11/2026 = 5 November) or month-first
  columns:
{columns}
  # Words in the document type column that mean a credit note or a debit note from the supplier.
  # Note: some software records a purchase return as a "Debit Note" raised by you. That matches the supplier's
  # CREDIT note in 2B. If that is how your books work, put "debit" under credit_note_words instead.
  credit_note_words: ["credit"]
  debit_note_words: ["debit"]
  skip_document_types: []     # e.g. ["journal", "payment"] to leave such rows out
  negative_amount_means_credit_note: true

# How close is close enough. Amounts in rupees.
tolerances:
  exact_amount: {exact_amount}      # a difference this small counts as equal (Matched)
  amount: {amount}           # up to this the pair is Probable (a person decides); above it, Mismatch
  amount_percent: {amount_percent}      # also allow this % of the taxable value (0 = off)
  date_days: {date_days}            # a date off by up to this many days is Probable; more is Mismatch
  min_score: {min_score}         # pairs scoring below this are not suggested at all
"""

FIELD_ORDER = ["gstin", "number", "date", "taxable", "igst", "cgst", "sgst", "cess", "value", "doc_type", "supplier"]


def _y(v) -> str:
    return yaml.safe_dump(v, default_flow_style=True, allow_unicode=True).strip().removesuffix("...").strip() if v else "null"


def render(name: str, mapping: Mapping | None, tolerances: dict | None = None, today: str = "", gstin: str = "") -> str:
    t = {**DEFAULT_TOLERANCES, **(tolerances or {})}
    lines = []
    cols = mapping.columns if mapping else {}
    for f in FIELD_ORDER:
        v = cols.get(f)
        req = " (needed)" if f in ("gstin", "number", "date", "taxable") else ""
        val = _y(v)
        lines.append(f"    {f + ':':<10} {val:<32} # {FIELD_WORDS[f]}{req}")
    sheet = yaml.safe_dump(mapping.sheet, default_flow_style=True).strip().removesuffix("...").strip() if mapping and mapping.sheet else "null"
    out = TEMPLATE.format(today=today, name=name, name_yaml=_y(name), gstin_yaml=_y(gstin), sheet=sheet,
                          columns="\n".join(lines), **t)
    if mapping:
        out = out.replace("  date_order: day-first ", f"  date_order: {mapping.date_order} ")
        out = out.replace('credit_note_words: ["credit"]', f"credit_note_words: {_y(mapping.credit_words)}")
        out = out.replace('debit_note_words: ["debit"]', f"debit_note_words: {_y(mapping.debit_words)}")
        out = out.replace("skip_document_types: []", f"skip_document_types: {_y(mapping.skip_words) if mapping.skip_words else '[]'}")
    return out


def load(folder: str | Path) -> tuple[dict, Mapping | None, dict]:
    folder = Path(folder)
    f = folder / FILE
    if not f.exists():
        raise InputError(f"No {FILE} in {folder}. Run 'gst2b init {folder}' first.")
    try:
        data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise InputError(f"{f} is not valid YAML: {e}") from None
    books = data.get("books") or {}
    cols = {k: v for k, v in (books.get("columns") or {}).items() if v}
    mapping = Mapping.from_dict({**books, "columns": cols}) if cols else None
    tol = {**DEFAULT_TOLERANCES, **(data.get("tolerances") or {})}
    for k, v in tol.items():
        if not isinstance(v, (int, float)) or v < 0:
            raise InputError(f"{f}: tolerance '{k}' must be a number of 0 or more, found {v!r}.")
    return data, mapping, tol


def save_mapping(folder: str | Path, mapping: Mapping, tolerances: dict | None, today: str, name: str | None = None,
                 gstin: str | None = None) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / FILE
    if (name is None or gstin is None) and f.exists():
        try:
            old = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            old = {}
        name = name if name is not None else old.get("client")
        gstin = gstin if gstin is not None else old.get("gstin")
    f.write_text(render(name or folder.name, mapping, tolerances, today, gstin or ""), encoding="utf-8")
    return f
