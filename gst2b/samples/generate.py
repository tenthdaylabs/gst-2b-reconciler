"""Make an invented company's month: a GSTR-2B (JSON and Excel, in the portal's structure) and the same purchases
in three purchase register layouts, with labelled faults. Ground truth is written next to them.

Everything here is invented: the company, the suppliers, their GSTINs (valid check characters, made-up PANs),
the invoices and the amounts.

    python -m gst2b.samples.generate --out sample-data
"""
from __future__ import annotations

import argparse
import csv
import re
import json
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from ..gstin import CHARS, check_char

COMPANY = "Banyan Grove Foods Pvt Ltd (sample)"
OUR_STATE = "36"
PERIOD = "112026"            # November 2026
FY, FY_LONG = "26-27", "2026-27"
MONTH_START = date(2026, 11, 1)
SAMPLE_GSTIN = "36AAGCB4821K1ZM"   # the invented company's GSTIN (valid check character, made-up PAN)
NOV = {"period": "112026", "label": "November 2026", "short": "Nov 2026", "tax_period": "November", "filed": "11-12-2026",
       "gendt": "14-12-2026", "range": "1-Nov-2026 to 30-Nov-2026", "tag": "Nov'26"}
DEC = {"period": "122026", "label": "December 2026", "short": "Dec 2026", "tax_period": "December", "filed": "11-01-2027",
       "gendt": "14-01-2027", "range": "1-Dec-2026 to 31-Dec-2026", "tag": "Dec'26"}

# fault -> (count of truth records, expected bucket, words)
FAULTS = {
    "clean": (330, "Matched", "same in both"),
    "format": (60, "Matched", "number written with other separators or case (INV/0012 vs inv-0012)"),
    "year": (25, "Probable", "financial year left out of the number in books"),
    "zeros": (20, "Probable", "leading zeros left out in books"),
    "prefix": (20, "Probable", "letters in front of the number left out in books"),
    "tail": (15, "Probable", "only the last digits of the number typed in books"),
    "twin": (10, "Matched", "two invoices, same supplier, same amount and date, numbers one apart"),
    "tail_clash": (3, "Probable", "two invoices, same supplier, amount and date, books has only the last 2 digits and they are the same"),
    "date_off": (20, "Probable", "date in books off by 1 to 4 days"),
    "rounding": (20, "Probable", "taxable value or tax off by up to Rs 1"),
    "tax_head": (10, "Mismatch", "IGST in books, CGST+SGST in 2B (or the other way), same total"),
    "value": (10, "Mismatch", "taxable value differs by 8 to 30 percent"),
    "date_far": (8, "Mismatch", "books date is the date goods arrived, 12 to 25 days after the invoice"),
    "gstin_typo": (8, "Mismatch", "one character of the supplier GSTIN typed wrong in books"),
    "typo_digit": (8, "Probable", "two digits of the number swapped in books, amounts the same"),
    "late_filing": (15, "Only in books", "supplier has not filed it yet, so it is not in this 2B"),
    "not_booked": (12, "Only in 2B", "in 2B but not yet entered in books"),
    "credit_note": (15, "Matched", "credit note from a supplier"),
    "debit_note": (6, "Matched", "debit note from a supplier"),
    "amendment": (6, "Probable", "supplier amended the invoice number (B2BA); books has the original number"),
    "hard": (4, "Mismatch", "number typed wrong AND taxable value wrong: the same invoice, hard to see"),
}

FIRST = ["Sri Lakshmi", "Venkata", "Godavari", "Deccan", "Charminar", "Krishna", "Nizam", "Golconda", "Kakatiya",
         "Manjeera", "Musi", "Banjara", "Lumbini", "Saraswati", "Tirumala", "Annapurna", "Vasavi", "Sai Ram", "Ganga",
         "Nandi", "Kaveri", "Indus", "Sahyadri", "Malabar", "Coromandel", "Konkan", "Vindhya", "Narmada", "Tapti",
         "Satpura", "Aravalli", "Nilgiri", "Palani", "Bhima", "Pennar", "Tungabhadra", "Sabari", "Pranahita",
         "Indravati", "Purna"]
LAST = ["Packaging", "Agro Traders", "Spices", "Cold Chain", "Logistics", "Oils", "Grains", "Containers", "Labels",
        "Dairy Supplies", "Chemicals", "Machinery Spares", "Transport", "Flour Mills", "Paper Products", "Plastics",
        "Electricals", "Fresh Produce", "Pulses", "Engineering"]
STATES = ["36", "36", "36", "36", "36", "36", "27", "29", "33", "24", "07"]
STYLES = ["{p}/{n:04d}/{fy}", "{p}-{n}", "{n}", "{p}{n:05d}", "{fyl}/{n:04d}", "GST/{fy}/{n:04d}", "{p}/{n}",
          "{p}/{fy}/{n:03d}"]


@dataclass
class Supplier:
    gstin: str
    name: str
    state: str
    style: str
    prefix: str
    next_no: int


@dataclass
class Rec:
    truth: str
    fault: str
    expected: str
    sup: Supplier
    doc_type: str            # INV / CRN / DBN
    number: str              # as in 2B
    dt: date
    taxable: float
    rate: int
    igst: float = 0.0
    cgst: float = 0.0
    sgst: float = 0.0
    in_2b: bool = True
    in_books: bool = True
    books: dict = field(default_factory=dict)   # overrides for the books side
    original_number: str = ""                    # amendment


def make_gstin(rng: random.Random, state: str, entity_kind: str = "C") -> str:
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    pan = "".join(rng.choice(letters) for _ in range(3)) + entity_kind + rng.choice(letters) + \
        "".join(rng.choice("0123456789") for _ in range(4)) + rng.choice(letters)
    first14 = state + pan + rng.choice("123") + "Z"
    return first14 + check_char(first14)


def fmt_number(sup: Supplier, n: int) -> str:
    return sup.style.format(p=sup.prefix, n=n, fy=FY, fyl=FY_LONG)


def _tax(rec: Rec):
    if rec.sup.state == OUR_STATE:
        half = round(rec.taxable * rec.rate / 200, 2)
        rec.cgst = rec.sgst = half
        rec.igst = 0.0
    else:
        rec.igst = round(rec.taxable * rec.rate / 100, 2)
        rec.cgst = rec.sgst = 0.0


def build(seed: int = 7) -> tuple[str, list[Supplier], list[Rec]]:
    rng = random.Random(seed)
    our = "36" + "AAGCB" + "4821" + "K" + "1Z"
    our = our + check_char(our)
    names = rng.sample([f"{a} {b}" for a in FIRST for b in LAST], 40)
    sups = []
    for i, nm in enumerate(names):
        style = STYLES[i % len(STYLES)]
        prefix = "".join(w[0] for w in nm.split()[:3]).upper().replace(" ", "")
        if len(prefix) < 2:
            prefix += "X"
        sups.append(Supplier(make_gstin(rng, rng.choice(STATES), rng.choice("CCCFP")), nm, "", style, prefix,
                             rng.randint(11, 900)))
        sups[-1].state = sups[-1].gstin[:2]
    recs: list[Rec] = []
    k = 0

    def new(fault: str, sup: Supplier | None = None, doc_type: str = "INV") -> Rec:
        nonlocal k
        k += 1
        sup = sup or rng.choice(sups)
        n = sup.next_no
        sup.next_no += rng.randint(1, 9)
        taxable = round(rng.choice([rng.uniform(1500, 25000), rng.uniform(25000, 150000), rng.uniform(150000, 900000)]), 0)
        if rng.random() < 0.4:
            taxable += round(rng.random(), 2)
        number = fmt_number(sup, n)
        if doc_type == "CRN":
            number = "CN-" + str(n)
        elif doc_type == "DBN":
            number = "DN-" + str(n)
        rec = Rec(f"T{k:04d}", fault, FAULTS[fault][1], sup, doc_type, number,
                  MONTH_START + timedelta(days=rng.randint(0, 28)), round(taxable, 2), rng.choice([5, 12, 18, 18, 18, 28]))
        _tax(rec)
        recs.append(rec)
        return rec

    def has(sup: Supplier, part: str) -> bool:
        return part in sup.style

    pick = {
        "year": lambda s: "{fy}" in s.style or "{fyl}" in s.style,
        "zeros": lambda s: ":0" in s.style,
        "prefix": lambda s: "{p}" in s.style or "GST/" in s.style,
        "tail": lambda s: True,
    }
    for fault, (count, _, _) in FAULTS.items():
        for _ in range(count):
            if fault in pick:
                pool = [s for s in sups if pick[fault](s)]
                r = new(fault, rng.choice(pool))
            elif fault == "twin":
                r = new(fault)
                r2 = new(fault, r.sup)
                r2.taxable, r2.rate, r2.dt = r.taxable, r.rate, r.dt
                _tax(r2)
                # both written with other separators in books, so the tool must use the number to tell them apart
                for x in (r, r2):
                    x.books["number"] = x.number.replace("/", "-").lower()
                continue
            elif fault == "tail_clash":
                pool = [s for s in sups if "{n}" in s.style or "{n:0" in s.style]
                r = new(fault, rng.choice(pool))
                r2 = new(fault, r.sup)
                n1 = int(re.findall(r"\d+", r.number.replace(FY_LONG, "").replace(FY, ""))[-1])
                n2 = n1 + 100
                r2.number = fmt_number(r.sup, n2)
                r.sup.next_no = max(r.sup.next_no, n2 + 1)
                r2.taxable, r2.rate, r2.dt = r.taxable, r.rate, r.dt
                _tax(r2)
                for x, n in ((r, n1), (r2, n2)):
                    x.books["number"] = f"{n % 100:02d}"
                continue
            elif fault == "credit_note":
                r = new(fault, doc_type="CRN")
            elif fault == "debit_note":
                r = new(fault, doc_type="DBN")
            elif fault == "tax_head":
                r = new(fault)
            else:
                r = new(fault)
            apply_fault(rng, r)
    return our, sups, recs


def apply_fault(rng: random.Random, r: Rec) -> None:
    import re
    f, num = r.fault, r.number
    if f == "format":
        alt = num.replace("/", "-") if "/" in num else num.replace("-", "/") if "-" in num else num.lower() + " "
        r.books["number"] = alt.lower() if any(c.isalpha() for c in alt) and rng.random() < 0.5 else alt
        if r.books["number"].strip() == num:
            r.books["number"] = " " + num.lower().replace("/", " / ")
    elif f == "year":
        r.books["number"] = re.sub(r"[/-]?(GST/)?(20)?26-27[/-]?", lambda m: "GST/" if m.group(1) else "", num, count=1).strip("/-")
        if r.books["number"] == num or not r.books["number"]:
            r.books["number"] = num.replace("/" + FY, "")
    elif f == "zeros":
        r.books["number"] = re.sub(r"(?<!\d)0+(\d)", r"\1", num)
        if r.books["number"] == num:   # no zeros to drop: books has extra ones instead
            m = list(re.finditer(r"\d+", num))[-1]
            r.books["number"] = num[: m.start()] + "00" + num[m.start():]
    elif f == "prefix":
        r.books["number"] = re.sub(r"^[A-Z]+[/-]?", "", num)
    elif f == "tail":
        digits = re.findall(r"\d+", num.replace(FY_LONG, "").replace(FY, ""))[-1].lstrip("0")
        r.books["number"] = digits[-2:] if len(digits) >= 3 else digits
        if len(r.books["number"]) < 2:
            r.books["number"] = digits
    elif f == "date_off":
        r.books["dt"] = r.dt + timedelta(days=rng.choice([-4, -3, -2, -1, 1, 2, 3, 4]))
    elif f == "rounding":
        which = rng.choice(["taxable", "tax"])
        delta = rng.choice([-1.0, 1.0, -0.99, 0.75])
        if which == "taxable":
            r.books["taxable"] = round(r.taxable + delta, 2)
        else:
            r.books["tax_delta"] = delta
    elif f == "tax_head":
        r.books["swap_heads"] = True
    elif f == "value":
        r.books["taxable"] = round(r.taxable * rng.choice([0.7, 0.8, 0.92, 1.1, 1.25, 1.3]), 2)
        r.books["retax"] = True
    elif f == "date_far":
        r.books["dt"] = r.dt + timedelta(days=rng.randint(12, 25))
    elif f == "gstin_typo":
        g = r.sup.gstin
        for _ in range(50):
            pos = rng.randint(7, 10)   # a digit of the PAN
            ch = rng.choice("0123456789".replace(g[pos], ""))
            bad = g[:pos] + ch + g[pos + 1:]
            if check_char(bad[:14]) != bad[14]:
                r.books["gstin"] = bad
                break
    elif f == "typo_digit":
        m = list(re.finditer(r"\d{3,}", num))
        if m:
            s = m[-1]
            d = list(s.group())
            i = len(d) - 2
            if d[i] == d[i + 1]:
                d[i] = str((int(d[i]) + 1) % 10)
            else:
                d[i], d[i + 1] = d[i + 1], d[i]
            r.books["number"] = num[: s.start()] + "".join(d) + num[s.end():]
        else:
            r.books["number"] = num + "1"
    elif f == "late_filing":
        r.in_2b = False
    elif f == "not_booked":
        r.in_books = False
    elif f == "amendment":
        r.original_number = num
        r.number = num[:-1] + str((int(num[-1]) + 3) % 10) if num[-1].isdigit() else num + "A"
        r.books["number"] = r.original_number
    elif f == "hard":
        r.books["number"] = "R" + str(rng.randint(70000, 99999))
        r.books["taxable"] = round(r.taxable * 1.5, 2)
        r.books["retax"] = True


# ---------------------------------------------------------------- the two sides

def books_row(r: Rec) -> dict:
    b = r.books
    taxable = b.get("taxable", r.taxable)
    igst, cgst, sgst = r.igst, r.cgst, r.sgst
    if b.get("retax"):
        if igst:
            igst = round(taxable * r.rate / 100, 2)
        else:
            cgst = sgst = round(taxable * r.rate / 200, 2)
    if b.get("swap_heads"):
        if igst:
            cgst = sgst = round(igst / 2, 2)
            igst = 0.0
        else:
            igst, cgst, sgst = round(cgst + sgst, 2), 0.0, 0.0
    if b.get("tax_delta"):
        if igst:
            igst = round(igst + b["tax_delta"], 2)
        else:
            cgst = round(cgst + b["tax_delta"], 2)
    return {"truth": r.truth, "fault": r.fault, "gstin": b.get("gstin", r.sup.gstin), "supplier": r.sup.name,
            "number": b.get("number", r.number), "dt": b.get("dt", r.dt), "taxable": taxable, "igst": igst,
            "cgst": cgst, "sgst": sgst, "doc_type": r.doc_type, "value": round(taxable + igst + cgst + sgst, 2)}


def twob_json(our: str, recs: list[Rec], m: dict = NOV) -> tuple[dict, list[dict]]:
    """The 2B in the portal's JSON structure, and the truth list in reading order."""
    sections = {"b2b": {}, "b2ba": {}, "cdnr": {}}
    for r in recs:
        if not r.in_2b:
            continue
        sec = "cdnr" if r.doc_type in ("CRN", "DBN") else "b2ba" if r.original_number else "b2b"
        sections[sec].setdefault(r.sup.gstin, []).append(r)
    docdata, order = {}, []
    sup_by = {}
    for sec, by_sup in sections.items():
        lst = []
        for g in sorted(by_sup):
            rs = sorted(by_sup[g], key=lambda x: (x.dt, x.number))
            sup = rs[0].sup
            sup_by[g] = sup
            docs = []
            for r in rs:
                d = {}
                if sec == "b2ba":
                    d.update({"oinum": r.original_number, "oidt": r.dt.strftime("%d-%m-%Y")})
                if sec == "cdnr":
                    d.update({"ntnum": r.number, "typ": "C" if r.doc_type == "CRN" else "D", "suptyp": "R"})
                else:
                    d.update({"inum": r.number, "typ": "R"})
                tax = round(r.igst + r.cgst + r.sgst, 2)
                d.update({"dt": r.dt.strftime("%d-%m-%Y"), "val": round(r.taxable + tax, 2), "pos": OUR_STATE,
                          "rev": "N", "itcavl": "Y", "rsn": "", "diffprcnt": 1, "txval": r.taxable,
                          "igst": r.igst, "cgst": r.cgst, "sgst": r.sgst, "cess": 0,
                          "items": [{"num": 1, "rt": r.rate, "txval": r.taxable, "igst": r.igst, "cgst": r.cgst,
                                     "sgst": r.sgst, "cess": 0}]})
                if sec != "b2ba":
                    d.update({"srctyp": "", "irn": "", "irngendate": ""})
                docs.append(d)
                order.append({"truth": r.truth, "fault": r.fault, "gstin": g, "number": r.number, "section": sec})
            lst.append({"ctin": g, "trdnm": sup.name.upper(), "supfildt": m["filed"], "supprd": m["period"],
                        ("nt" if sec == "cdnr" else "inv"): docs})
        docdata[sec] = lst
    totals = {h: round(sum(getattr(r, h) for r in recs if r.in_2b and r.doc_type != "CRN") -
                       sum(getattr(r, h) for r in recs if r.in_2b and r.doc_type == "CRN"), 2) for h in ("igst", "cgst", "sgst")}
    data = {"data": {"gstin": our, "rtnprd": m["period"], "version": "1.0", "gendt": m["gendt"],
                     "itcsumm": {"itcavl": {"nonrevsup": {**totals, "cess": 0}}},
                     "docdata": docdata}}
    return data, order


def write_twob_excel(path: Path, our: str, data: dict, m: dict = NOV) -> None:
    """The same 2B in the layout of the portal's Excel download (sheet names and two-row headers)."""
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Read me"
    ws["A1"] = "Goods and Services Tax  - GSTR-2B"
    for r, (k, v) in enumerate([("Financial Year", FY_LONG.replace("-", "-")), ("Tax Period", m["tax_period"]),
                                ("GSTIN", our), ("Legal Name", COMPANY.upper()), ("Trade Name (if any)", COMPANY.upper())], 4):
        ws.cell(r, 1, k)
        ws.cell(r, 3, v)
    inv_top = ["GSTIN of supplier", "Trade/Legal name", "Invoice Details", None, None, None, "Place of supply",
               "Supply Attract Reverse Charge", "Taxable Value (₹)", "Tax Amount", None, None, None,
               "GSTR-1/IFF/GSTR-5 Period", "GSTR-1/IFF/GSTR-5 Filing Date", "ITC Availability", "Reason",
               "Applicable % of Tax Rate", "Source", "IRN", "IRN Date"]
    inv_sub = [None, None, "Invoice number", "Invoice type", "Invoice Date", "Invoice Value(₹)", None, None, None,
               "Integrated Tax(₹)", "Central Tax(₹)", "State/UT Tax(₹)", "Cess(₹)"]
    note_top = ["GSTIN of supplier", "Trade/Legal name", "Credit note/Debit note details", None, None, None, None,
                "Place of supply", "Supply Attract Reverse Charge", "Taxable Value (₹)", "Tax Amount", None, None, None,
                "Whether ITC to be reduced (Taxpayer's Input)", "Amount declared by taxpayer for ITC reduction", None, None,
                None, "Remarks", "GSTR-1/IFF/GSTR-5 Period", "GSTR-1/IFF/GSTR-5 Filing Date", "ITC Availability",
                "Reason", "Applicable % of Tax Rate", "Source", "IRN", "IRN Date"]
    note_sub = [None, None, "Note number", "Note type", "Note Supply type", "Note date", "Note Value (₹)", None, None,
                None, "Integrated Tax(₹)", "Central Tax(₹)", "State/UT Tax(₹)", "Cess(₹)", None, "Integrated Tax(₹)",
                "Central Tax(₹)", "State/UT Tax(₹)", "Cess(₹)"]
    dd = data["data"]["docdata"]

    def head(ws, top, sub, r0, title):
        ws.cell(1, 1, "Goods and Services Tax  - GSTR-2B")
        ws.cell(r0 - 1, 1, title)
        for c, v in enumerate(top, 1):
            if v:
                ws.cell(r0, c, v)
        for c, v in enumerate(sub, 1):
            if v:
                ws.cell(r0 + 1, c, v)
        # merge single headers down, group headers across
        c = 1
        while c <= len(top):
            v = top[c - 1]
            if v is None:
                c += 1
                continue
            span = 1
            while c + span <= len(top) and top[c + span - 1] is None:
                span += 1
            if span > 1:
                ws.merge_cells(start_row=r0, start_column=c, end_row=r0, end_column=c + span - 1)
            elif c - 1 >= len(sub) or sub[c - 1] is None:
                ws.merge_cells(start_row=r0, start_column=c, end_row=r0 + 1, end_column=c)
            c += span

    def state(code):
        return {"36": "Telangana"}.get(code, code)

    def period(p):
        return {"112026": "Nov'26", "122026": "Dec'26"}.get(p, p)

    def ddmm(s):
        return s.replace("-", "/")

    ws = wb.create_sheet("B2B")
    head(ws, inv_top, inv_sub, 5, "Taxable inward supplies received from registered persons")
    r = 7
    for sup in dd.get("b2b", []):
        for d in sup["inv"]:
            ws.append([sup["ctin"], sup["trdnm"], d["inum"], "Regular", ddmm(d["dt"]), d["val"], state(d["pos"]), "No",
                       d["txval"], d["igst"], d["cgst"], d["sgst"], d["cess"], period(sup["supprd"]), ddmm(sup["supfildt"]),
                       "Yes", "", "100%", "", "", ""])
            r += 1
    ws = wb.create_sheet("B2BA")
    top = ["Invoice number", "Invoice Date"] + inv_top[:13] + [None] * 0
    ws.cell(5, 1, "Original Details")
    ws.cell(5, 3, "Revised Details")
    ws.merge_cells("A5:B5")
    ws.merge_cells("C5:U5")
    ws.cell(4, 1, "Amendments to previously filed invoices by supplier")
    a_top = ["Invoice number", "Invoice Date", "GSTIN of supplier", "Trade/Legal name", "Invoice Details", None, None, None,
             "Place of supply", "Supply Attract Reverse Charge", "Taxable Value (₹)", "Tax Amount", None, None, None,
             "GSTR-1/IFF/GSTR-5 Period", "GSTR-1/IFF/GSTR-5 Filing Date", "ITC Availability", "Reason",
             "Applicable % of Tax Rate"]
    a_sub = [None, None, None, None, "Invoice number", "Invoice type", "Invoice Date", "Invoice Value(₹)", None, None, None,
             "Integrated Tax(₹)", "Central Tax(₹)", "State/UT Tax(₹)", "Cess(₹)"]
    for c, v in enumerate(a_top, 1):
        if v:
            ws.cell(6, c, v)
    for c, v in enumerate(a_sub, 1):
        if v:
            ws.cell(7, c, v)
    ws.merge_cells("E6:H6")
    ws.merge_cells("L6:O6")
    for c in (1, 2, 3, 4, 9, 10, 11, 16, 17, 18, 19, 20):
        ws.merge_cells(start_row=6, start_column=c, end_row=7, end_column=c)
    del top
    for sup in dd.get("b2ba", []):
        for d in sup["inv"]:
            ws.append([d["oinum"], ddmm(d["oidt"]), sup["ctin"], sup["trdnm"], d["inum"], "Regular", ddmm(d["dt"]), d["val"],
                       state(d["pos"]), "No", d["txval"], d["igst"], d["cgst"], d["sgst"], d["cess"], period(sup["supprd"]),
                       ddmm(sup["supfildt"]), "Yes", "", "100%"])
    ws = wb.create_sheet("B2B-CDNR")
    head(ws, note_top, note_sub, 5, "Debit/Credit notes (Original)")
    for sup in dd.get("cdnr", []):
        for d in sup["nt"]:
            ws.append([sup["ctin"], sup["trdnm"], d["ntnum"], "Credit Note" if d["typ"] == "C" else "Debit Note", "Regular",
                       ddmm(d["dt"]), d["val"], state(d["pos"]), "No", d["txval"], d["igst"], d["cgst"], d["sgst"], d["cess"],
                       None, None, None, None, None, None, period(sup["supprd"]), ddmm(sup["supfildt"]), "Yes", "", "100%",
                       "", "", ""])
    ws = wb.create_sheet("B2B-CDNRA")
    ws.cell(1, 1, "Goods and Services Tax  - GSTR-2B")
    wb.save(path)


def write_books(out: Path, rows: list[dict], m: dict = NOV, suffix: str = "") -> dict[str, Path]:
    import openpyxl
    from openpyxl.styles import Font

    paths = {}
    # 1. Tally-like: title lines, one header row, real Excel dates, Grand Total at the end
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Purchase Register"
    ws["A1"] = COMPANY
    ws["A2"] = "Hyderabad"
    ws["A4"] = "Purchase Register"
    ws["A5"] = m["range"]
    hdr = ["Date", "Particulars", "Voucher Type", "Voucher No.", "Supplier Invoice No.", "Supplier Invoice Date",
           "GSTIN/UIN", "Value", "Input IGST", "Input CGST", "Input SGST", "Gross Total"]
    ws.append([])
    ws.append(hdr)
    for c in range(1, len(hdr) + 1):
        ws.cell(7, c).font = Font(bold=True)
    for i, r in enumerate(rows, 1):
        vt = {"INV": "Purchase", "CRN": "Credit Note", "DBN": "Debit Note"}[r["doc_type"]]
        ws.append([r["dt"] + timedelta(days=1), r["supplier"], vt, i, r["number"], r["dt"], r["gstin"], r["taxable"],
                   r["igst"] or None, r["cgst"] or None, r["sgst"] or None, r["value"]])
        ws.cell(ws.max_row, 1).number_format = "d-mmm-yy"
        ws.cell(ws.max_row, 6).number_format = "d-mmm-yy"
    ws.append(["Grand Total", None, None, None, None, None, None, round(sum(r["taxable"] for r in rows), 2), None, None, None,
               round(sum(r["value"] for r in rows), 2)])
    paths["tally"] = out / f"purchase_register_tally_like{suffix}.xlsx"
    wb.save(paths["tally"])

    # 2. Busy-like: CSV, text dates dd-mm-yyyy, a Type column
    paths["busy"] = out / f"purchase_register_busy_like{suffix}.csv"
    with paths["busy"].open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Date", "Vch No.", "Type", "Party Name", "GSTIN", "Party Bill No", "Party Bill Date", "Taxable Amt",
                    "IGST Amt", "CGST Amt", "SGST Amt", "Cess Amt", "Bill Amount"])
        for i, r in enumerate(rows, 1):
            typ = {"INV": "Purchase", "CRN": "Credit Note", "DBN": "Debit Note"}[r["doc_type"]]
            w.writerow([(r["dt"] + timedelta(days=2)).strftime("%d-%m-%Y"), f"P/{i:04d}", typ, r["supplier"], r["gstin"],
                        r["number"], r["dt"].strftime("%d-%m-%Y"), f"{r['taxable']:.2f}", f"{r['igst']:.2f}",
                        f"{r['cgst']:.2f}", f"{r['sgst']:.2f}", "0.00", f"{r['value']:.2f}"])

    # 3. Plain Excel: merged two-row headers, amounts as text with lakh commas, credit notes as negative amounts
    from ..normalize import money
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = m["short"]
    ws["A1"] = f"{COMPANY} - purchases {m['label']}"
    ws.merge_cells("A1:J1")
    top = ["Supplier", None, "Invoice", None, None, "Taxable Value", "Tax", None, None, "Remarks"]
    sub = ["GSTIN", "Name", "No.", "Date", "Value", None, "IGST", "CGST", "SGST/UTGST", None]
    for c, v in enumerate(top, 1):
        if v:
            ws.cell(3, c, v).font = Font(bold=True)
    for c, v in enumerate(sub, 1):
        if v:
            ws.cell(4, c, v).font = Font(bold=True)
    ws.merge_cells("A3:B3")
    ws.merge_cells("C3:E3")
    ws.merge_cells("G3:I3")
    ws.merge_cells("F3:F4")
    ws.merge_cells("J3:J4")
    r0 = 5
    for i, r in enumerate(rows):
        sign = -1 if r["doc_type"] == "CRN" else 1
        vals = [r["gstin"], r["supplier"], r["number"], r["dt"].strftime("%d/%m/%Y"), money(sign * r["value"]),
                money(sign * r["taxable"]), money(sign * r["igst"]) if r["igst"] else "-",
                money(sign * r["cgst"]) if r["cgst"] else "-", money(sign * r["sgst"]) if r["sgst"] else "-",
                "debit note" if r["doc_type"] == "DBN" else ""]
        for c, v in enumerate(vals, 1):
            ws.cell(r0 + i, c, v)
    paths["plain"] = out / f"purchase_register_plain{suffix}.xlsx"
    wb.save(paths["plain"])
    return paths


def generate(out: str | Path, seed: int = 7) -> dict:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed + 1)
    our, sups, recs = build(seed)
    data, order_2b = twob_json(our, recs)
    (out / "GSTR2B_112026_sample.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    write_twob_excel(out / "GSTR2B_112026_sample.xlsx", our, data)
    rows = [books_row(r) for r in recs if r.in_books]
    rng.shuffle(rows)
    rows.sort(key=lambda r: r["dt"])
    paths = write_books(out, rows)
    truth = {
        "about": "Ground truth for the invented sample month. Not needed to run the tool.",
        "company_gstin": our, "period": PERIOD, "seed": seed,
        "faults": {k: {"count": v[0], "expected": v[1], "words": v[2]} for k, v in FAULTS.items()},
        "books_order": [{"truth": r["truth"], "fault": r["fault"], "gstin": r["gstin"], "number": r["number"]} for r in rows],
        "twob_order": order_2b,
        "records": {r.truth: {"fault": r.fault, "expected": r.expected, "in_books": r.in_books, "in_2b": r.in_2b}
                    for r in recs},
    }
    (out / "truth.json").write_text(json.dumps(truth, indent=1), encoding="utf-8")
    return {"dir": str(out), "gstr2b_json": str(out / "GSTR2B_112026_sample.json"),
            "gstr2b_xlsx": str(out / "GSTR2B_112026_sample.xlsx"), "books": {k: str(v) for k, v in paths.items()},
            "truth": str(out / "truth.json"), "books_rows": len(rows), "twob_docs": len(order_2b), "suppliers": len(sups)}


def generate_december(out: str | Path, seed: int = 7) -> dict:
    """The month after: suppliers who filed late now show their November invoices in December's 2B, and the
    company has new December purchases. Used to show last month's "Only in books" being carried forward."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    our, sups, recs = build(seed)
    late = [r for r in recs if r.fault == "late_filing"]
    for r in late:
        r.in_2b, r.in_books = True, False      # booked in November, filed by the supplier in December
    rng = random.Random(seed + 200)
    new = []
    for i in range(160):
        sup = rng.choice(sups)
        n = sup.next_no
        sup.next_no += rng.randint(1, 9)
        taxable = round(rng.choice([rng.uniform(1500, 25000), rng.uniform(25000, 150000), rng.uniform(150000, 900000)]), 0)
        r = Rec(f"D{i + 1:04d}", "clean", "Matched", sup, "INV", fmt_number(sup, n),
                date(2026, 12, 1) + timedelta(days=rng.randint(0, 29)), taxable, rng.choice([5, 12, 18, 18, 18, 28]))
        _tax(r)
        if i < 12:
            r.fault, r.expected = "late_filing", "Only in books"
            r.in_2b = False
        elif i < 22:
            r.fault, r.expected = "date_off", "Probable"
            r.books["dt"] = r.dt + timedelta(days=rng.choice([-2, -1, 1, 2]))
        new.append(r)
    data, _ = twob_json(our, late + new, DEC)
    (out / "GSTR2B_122026_sample.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    write_twob_excel(out / "GSTR2B_122026_sample.xlsx", our, data, DEC)
    rows = sorted((books_row(r) for r in new if r.in_books), key=lambda r: r["dt"])
    paths = write_books(out, rows, DEC, "_dec")
    return {"dir": str(out), "gstr2b_json": str(out / "GSTR2B_122026_sample.json"),
            "gstr2b_xlsx": str(out / "GSTR2B_122026_sample.xlsx"), "books": {k: str(v) for k, v in paths.items()},
            "books_rows": len(rows), "twob_docs": len(late) + sum(1 for r in new if r.in_2b), "late_from_november": len(late)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="sample-data")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args(argv)
    print(json.dumps({"november": generate(a.out, a.seed), "december": generate_december(a.out, a.seed)}, indent=1))


if __name__ == "__main__":
    main()
