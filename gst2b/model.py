"""One document (invoice, credit note or debit note) from either side."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

INV, CRN, DBN = "INV", "CRN", "DBN"
DOC_TYPE_WORDS = {INV: "Invoice", CRN: "Credit note", DBN: "Debit note"}
HEADS = ("igst", "cgst", "sgst", "cess")


class InputError(Exception):
    """A file the tool could not read. The message says what it saw and what to do."""


@dataclass
class Doc:
    side: str                 # "books" or "2b"
    id: str                   # B-0001 / 2B-0001, stable inside one run
    gstin: str
    number: str
    date: date | None
    taxable: float
    igst: float = 0.0
    cgst: float = 0.0
    sgst: float = 0.0
    cess: float = 0.0
    value: float | None = None
    doc_type: str = INV
    supplier: str = ""
    section: str = ""         # 2B: b2b, b2ba, cdnr, cdnra. Books: "" (or "carried")
    original_number: str = ""  # 2B amendments: the number before the amendment
    original_date: date | None = None
    itc_availability: str = ""  # copied from 2B as it is (Y, N, T); never judged by this tool
    itc_reason: str = ""
    reverse_charge: str = ""
    supplier_period: str = ""   # 2B: supplier's GSTR-1/IFF period (MMYYYY)
    supplier_filed: str = ""    # 2B: supplier's filing date as given
    source: str = ""            # where it came from: file, sheet and row
    truth: str = ""             # only in generated data: ground truth key
    fault: str = ""             # only in generated data: the fault planted
    extra: dict = field(default_factory=dict)

    @property
    def tax(self) -> float:
        return round(self.igst + self.cgst + self.sgst + self.cess, 2)

    @property
    def sign(self) -> int:
        """Credit notes reduce tax; invoices and debit notes add to it."""
        return -1 if self.doc_type == CRN else 1

    def as_row(self) -> dict:
        return {
            "id": self.id, "gstin": self.gstin, "supplier": self.supplier, "type": DOC_TYPE_WORDS[self.doc_type],
            "number": self.number, "date": self.date.strftime("%d-%m-%Y") if self.date else "",
            "taxable": self.taxable, "igst": self.igst, "cgst": self.cgst, "sgst": self.sgst, "cess": self.cess,
            "tax": self.tax, "value": self.value, "section": self.section, "source": self.source,
        }
