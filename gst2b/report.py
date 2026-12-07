"""Write the workbook and the audit log. Never touches the input files."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

from . import __version__
from .match import BUCKETS, MATCHED, MISMATCH, ONLY_2B, ONLY_BOOKS, PROBABLE, Result
from .model import HEADS, Doc
from .normalize import money

GREEN, DEEP, MINT, INK, PAPER, SHEET = "0B5D4B", "0A5142", "3DDC97", "14213D", "EDF1F4", "FBFCFD"
MINTWASH, INKWASH = "E3F8EE", "E6E9EF"

ITC_REASON_WORDS = {"P": "POS and supplier state are same but recipient state is different",
                    "C": "Return filed post annual cut-off"}


def file_sha(p: str | Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def period_words(period: str) -> str:
    try:
        return datetime.strptime(period, "%m%Y").strftime("%B %Y")
    except ValueError:
        return period or "unknown period"


def totals(docs: list[Doc]) -> dict:
    t = {"count": len(docs), "taxable": 0.0, **{h: 0.0 for h in HEADS}, "tax": 0.0}
    for d in docs:
        t["taxable"] += d.sign * d.taxable
        for h in HEADS:
            t[h] += d.sign * getattr(d, h)
        t["tax"] += d.sign * d.tax
    return {k: round(v, 2) if isinstance(v, float) else v for k, v in t.items()}


def effective(p) -> str:
    """A probable match a person ticked counts as Matched from then on."""
    return MATCHED if p.bucket == PROBABLE and p.decision == "accepted" else p.bucket


def summary(res: Result) -> dict:
    rows = {}
    for b in BUCKETS:
        if b == ONLY_BOOKS:
            bd, sd = [d for d, _ in res.only_books], []
        elif b == ONLY_2B:
            bd, sd = [], [d for d, _ in res.only_2b]
        else:
            ps = [p for p in res.pairs if effective(p) == b]
            bd, sd = [p.books for p in ps], [p.twob for p in ps]
        rows[b] = {"books": totals(bd), "2b": totals(sd)}
    all_b = [d for b in BUCKETS for d in ([p.books for p in res.bucket(b)] if b not in (ONLY_BOOKS, ONLY_2B) else [])]
    all_b += [d for d, _ in res.only_books]
    all_s = [p.twob for p in res.pairs] + [d for d, _ in res.only_2b]
    tb, ts = totals(all_b), totals(all_s)
    tie_b = round(sum(rows[b]["books"]["tax"] for b in BUCKETS), 2) == tb["tax"] and \
        sum(rows[b]["books"]["count"] for b in BUCKETS) == tb["count"]
    tie_s = round(sum(rows[b]["2b"]["tax"] for b in BUCKETS), 2) == ts["tax"] and \
        sum(rows[b]["2b"]["count"] for b in BUCKETS) == ts["count"]
    return {"buckets": rows, "books_total": tb, "2b_total": ts, "ties_out": bool(tie_b and tie_s),
            "probable_decided": sum(1 for p in res.bucket(PROBABLE) if p.decision),
            "probable_accepted": sum(1 for p in res.pairs if p.decision == "accepted")}


# ---------------------------------------------------------------- workbook

def write_workbook(path: str | Path, res: Result, meta: dict, final: bool = False) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    path = Path(path)
    wb = Workbook()
    head_fill = PatternFill("solid", fgColor=GREEN)
    head_font = Font(bold=True, color=SHEET)
    band = PatternFill("solid", fgColor=MINTWASH)
    grey = PatternFill("solid", fgColor=INKWASH)
    thin = Side(style="thin", color="CBD3DC")
    box = Border(bottom=thin)
    num_fmt = "#,##,##0.00"
    S = summary(res)

    def header(ws, row, cols, widths=None):
        for c, v in enumerate(cols, 1):
            cell = ws.cell(row, c, v)
            cell.fill, cell.font = head_fill, head_font
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.row_dimensions[row].height = 32
        if widths:
            for c, w in enumerate(widths, 1):
                ws.column_dimensions[get_column_letter(c)].width = w
        ws.freeze_panes = ws.cell(row + 1, 1)

    def money_cells(ws, row, first, last):
        for c in range(first, last + 1):
            ws.cell(row, c).number_format = num_fmt

    # Summary
    ws = wb.active
    ws.title = "Summary"
    ws.sheet_view.showGridLines = False
    ws["A1"] = "GSTR-2B reconciliation"
    ws["A1"].font = Font(bold=True, size=16, color=GREEN)
    info = [
        ("Your GSTIN", meta.get("gstin", "")), ("Return period", period_words(meta.get("period", ""))),
        ("GSTR-2B file(s)", ", ".join(meta.get("twob_files", []))), ("Purchase register", meta.get("books_file", "")),
        ("Run on", meta.get("run_at", "")), ("Status", "Final: probable matches reviewed by a person" if final else
                                              "Draft: probable matches not yet reviewed"),
        ("Tolerances", f"equal within Rs {res.tolerances['exact_amount']:.2f}; probable up to Rs {res.tolerances['amount']:.2f} "
                       f"and {res.tolerances['date_days']} days"),
    ]
    if meta.get("sample"):
        info.insert(0, ("Data", "SAMPLE DATA: invented company and suppliers"))
    for i, (k, v) in enumerate(info, 3):
        ws.cell(i, 1, k).font = Font(bold=True, color=INK)
        ws.cell(i, 2, v)
    r = 4 + len(info)
    cols = ["Bucket", "Books: documents", "Books: taxable value", "Books: tax", "2B: documents", "2B: taxable value", "2B: tax",
            "What it means"]
    meaning = {
        MATCHED: "Same document on both sides: number, date and amounts agree",
        PROBABLE: "Very likely the same document, written a little differently. A person ticks or rejects each one",
        MISMATCH: "Same document, but value, tax head, date or GSTIN differ. Check with the supplier",
        ONLY_BOOKS: "In your books, not found in this 2B",
        ONLY_2B: "In this 2B, not found in your books",
    }
    header(ws, r, cols, [24, 14, 20, 16, 14, 20, 16, 70])
    ws.freeze_panes = None
    for i, b in enumerate(BUCKETS, r + 1):
        x = S["buckets"][b]
        vals = [b, x["books"]["count"], x["books"]["taxable"], x["books"]["tax"], x["2b"]["count"], x["2b"]["taxable"],
                x["2b"]["tax"], meaning[b]]
        for c, v in enumerate(vals, 1):
            ws.cell(i, c, v).border = box
        money_cells(ws, i, 3, 4)
        money_cells(ws, i, 6, 7)
    tr = r + len(BUCKETS) + 1
    tb, ts = S["books_total"], S["2b_total"]
    for c, v in enumerate(["Total", tb["count"], tb["taxable"], tb["tax"], ts["count"], ts["taxable"], ts["tax"],
                           "Totals tie out: every document is in exactly one bucket" if S["ties_out"] else
                           "TOTALS DO NOT TIE OUT: please report this"], 1):
        cell = ws.cell(tr, c, v)
        cell.font = Font(bold=True)
        cell.fill = band
    money_cells(ws, tr, 3, 4)
    money_cells(ws, tr, 6, 7)
    r = tr + 2
    ws.cell(r, 1, "Input tax by head (credit notes subtracted)").font = Font(bold=True, color=GREEN, size=12)
    header(ws, r + 1, ["Head", "In books", "In 2B", "Difference (books minus 2B)"])
    ws.freeze_panes = None
    for i, h in enumerate(("igst", "cgst", "sgst", "cess", "tax"), r + 2):
        label = "Total tax" if h == "tax" else h.upper()
        for c, v in enumerate([label, tb[h], ts[h], round(tb[h] - ts[h], 2)], 1):
            ws.cell(i, c, v).border = box
        money_cells(ws, i, 2, 4)
    r = r + 8
    notes = [
        "This workbook says whether records agree (matched or not matched). It does not say whether input tax credit",
        "can be claimed, does not give tax advice, and nothing here was filed, accepted or rejected on the GST portal.",
    ]
    if meta.get("skipped"):
        notes.append("2B sections not reconciled in this version: " +
                     ", ".join(f"{k.upper()} {v}" for k, v in sorted(meta["skipped"].items())) + " document(s).")
    if meta.get("rejected"):
        notes.append(f"2B also lists {meta['rejected']} document(s) rejected on IMS; they are not reconciled here.")
    if meta.get("books_skipped"):
        notes.append(f"{len(meta['books_skipped'])} register row(s) left out (no GSTIN or set to be skipped); see the audit log.")
    for i, n in enumerate(notes, r):
        ws.cell(i, 1, n).font = Font(italic=True, color="566178")

    # Pair sheets
    pair_cols = ["Supplier GSTIN", "Supplier", "Type", "Books: number", "2B: number", "Books: date", "2B: date",
                 "Books: taxable", "2B: taxable", "Books: IGST", "2B: IGST", "Books: CGST", "2B: CGST", "Books: SGST",
                 "2B: SGST", "Books: cess", "2B: cess", "Score", "Differences in words", "Books row", "2B row",
                 "2B section", "ITC availability as shown in 2B"]
    widths = [18, 26, 11, 18, 18, 11, 11, 14, 14, 12, 12, 12, 12, 12, 12, 10, 10, 7, 70, 30, 34, 9, 18]

    def pair_row(p):
        b, s = p.books, p.twob
        itc = s.itc_availability
        itc = {"Y": "Yes", "N": "No", "T": "Temporary"}.get(itc, itc)
        if s.itc_reason:
            itc += f" ({ITC_REASON_WORDS.get(s.itc_reason, s.itc_reason)})"
        return [b.gstin if b.gstin == s.gstin else f"{b.gstin} / 2B {s.gstin}", s.supplier or b.supplier,
                {"INV": "Invoice", "CRN": "Credit note", "DBN": "Debit note"}[b.doc_type], b.number, s.number,
                _d(b), _d(s), b.taxable, s.taxable, b.igst, s.igst, b.cgst, s.cgst, b.sgst, s.sgst, b.cess, s.cess,
                p.score, "; ".join(p.reasons), b.source, s.source, s.section.upper(), itc]

    def pair_sheet(name, pairs, extra_cols=()):
        ws = wb.create_sheet(name)
        header(ws, 1, list(extra_cols) + pair_cols, [14] * len(extra_cols) + widths)
        for i, p in enumerate(pairs, 2):
            lead = []
            if "Decision" in extra_cols:
                lead.append({"accepted": "Ticked: same document", "rejected": "Rejected"}.get(p.decision, "Not reviewed yet"))
            if "Kind" in extra_cols:
                lead.append(p.kind)
            vals = lead + pair_row(p)
            for c, v in enumerate(vals, 1):
                cell = ws.cell(i, c, v)
                if i % 2 == 0:
                    cell.fill = grey
            off = len(extra_cols)
            money_cells(ws, i, off + 8, off + 17)
        ws.auto_filter.ref = ws.dimensions
        return ws

    matched = res.bucket(MATCHED) + [p for p in res.bucket(PROBABLE) if p.decision == "accepted"]
    ws = pair_sheet("Matched", matched, ("Decision",))
    pair_sheet("Probable", [p for p in res.bucket(PROBABLE) if p.decision != "accepted"], ("Decision", "Kind"))
    pair_sheet("Mismatch", res.bucket(MISMATCH), ("Kind",))

    single_cols = ["Supplier GSTIN", "Supplier", "Type", "Number", "Date", "Taxable", "IGST", "CGST", "SGST", "Cess", "Total tax",
                   "Why not paired", "Row in file", "2B section"]
    s_widths = [18, 28, 11, 20, 11, 14, 12, 12, 12, 10, 13, 70, 34, 9]

    def single_sheet(name, items):
        ws = wb.create_sheet(name)
        header(ws, 1, single_cols, s_widths)
        for i, (d, why) in enumerate(sorted(items, key=lambda x: (x[0].gstin, x[0].date or datetime.min.date(), x[0].number)), 2):
            vals = [d.gstin, d.supplier, {"INV": "Invoice", "CRN": "Credit note", "DBN": "Debit note"}[d.doc_type], d.number,
                    _d(d), d.taxable, d.igst, d.cgst, d.sgst, d.cess, d.tax, why, d.source, d.section.upper()]
            for c, v in enumerate(vals, 1):
                cell = ws.cell(i, c, v)
                if i % 2 == 0:
                    cell.fill = grey
            money_cells(ws, i, 6, 11)
        ws.auto_filter.ref = ws.dimensions

    single_sheet("Only in books", res.only_books)
    single_sheet("Only in 2B", res.only_2b)

    # Supplier follow-up: a draft note per supplier, for a person to copy. Never sent.
    ws = wb.create_sheet("Supplier follow-up")
    header(ws, 1, ["Supplier GSTIN", "Supplier", "Documents to check", "Tax involved (books)", "Documents",
                   "Draft note (copy it if you want to; this tool sends nothing)"], [18, 28, 10, 16, 60, 100])
    for i, f in enumerate(followups(res, meta), 2):
        vals = [f["gstin"], f["name"], f["count"], f["tax"], "; ".join(f["numbers"]), f["note"]]
        for c, v in enumerate(vals, 1):
            cell = ws.cell(i, c, v)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(i, 4).number_format = num_fmt
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def _d(d: Doc) -> str:
    return d.date.strftime("%d-%m-%Y") if d.date else ""


def followups(res: Result, meta: dict) -> list[dict]:
    """One draft note per supplier with documents to check. Used by the workbook and the app, so they agree.
    The tool never sends these."""
    follow: dict = {}
    for d, _ in res.only_books:
        follow.setdefault(d.gstin, {"name": d.supplier, "items": []})["items"].append(
            (d, "is in our books but not in our GSTR-2B"))
    for p in res.pairs:
        if effective(p) == MISMATCH:
            follow.setdefault(p.books.gstin, {"name": p.twob.supplier or p.books.supplier, "items": []})["items"].append(
                (p.books, "is in our GSTR-2B with different details: " + "; ".join(p.reasons)))
    period = period_words(meta.get("period", ""))
    out = []
    for g, f in sorted(follow.items(), key=lambda x: (-round(sum(d.tax for d, _ in x[1]["items"]), 2), x[0])):
        docs = f["items"]
        lst = "\n".join(f"- {d.number} dated {_d(d)}, taxable {money(d.taxable)}, tax {money(d.tax)}: {why}" for d, why in docs)
        note = (f"Dear {f['name'] or 'Sir/Madam'},\n\nWhile matching our purchases for {period} with our GSTR-2B, we found "
                f"{'this document' if len(docs) == 1 else 'these documents'} from you (GSTIN {g}):\n{lst}\n\nCould you please "
                f"check how {'it was' if len(docs) == 1 else 'they were'} reported in your GSTR-1/IFF (number, date, value, "
                f"tax head and our GSTIN), and let us know if a correction or a late filing is planned?\n\nThank you.")
        out.append({"gstin": g, "name": f["name"], "count": len(docs), "tax": round(sum(d.tax for d, _ in docs), 2),
                    "numbers": [d.number for d, _ in docs], "note": note})
    return out


def write_audit(path: str | Path, res: Result, meta: dict, decisions: dict | None = None) -> Path:
    path = Path(path)
    out = {"tool": "gst2b", "version": __version__, "meta": meta, "summary": summary(res), "decisions": decisions or {},
           "events": res.audit}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    return path
