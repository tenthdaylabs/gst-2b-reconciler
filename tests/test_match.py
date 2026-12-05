from datetime import date

from gst2b.match import MATCHED, MISMATCH, PROBABLE, apply_decisions, reconcile
from gst2b.model import CRN, Doc

G1 = "27AAPFU0939F1ZV"
G2 = "29AAGCB7383J1Z4"


def doc(side, i, number, taxable=1000.0, igst=180.0, cgst=0.0, sgst=0.0, d=date(2026, 11, 5), g=G1, **kw):
    return Doc(side=side, id=f"{side}-{i}", gstin=g, number=number, date=d, taxable=taxable, igst=igst, cgst=cgst, sgst=sgst, **kw)


def one(b, s, **tol):
    r = reconcile([b], [s], tol or None)
    return r.pairs[0] if r.pairs else None


def test_clean_and_format_are_matched():
    assert one(doc("b", 1, "INV/0012"), doc("s", 1, "INV/0012")).bucket == MATCHED
    assert one(doc("b", 1, "inv-0012"), doc("s", 1, "INV/0012")).bucket == MATCHED


def test_number_written_differently_is_probable_with_words():
    p = one(doc("b", 1, "12"), doc("s", 1, "INV/0012/26-27"))
    assert p.bucket == PROBABLE and p.kind == "number"
    assert "written differently" in p.reasons[0]


def test_date_two_days_off_is_probable():
    p = one(doc("b", 1, "A-7", d=date(2026, 11, 3)), doc("s", 1, "A-7"))
    assert p.bucket == PROBABLE and "2 days" in p.reasons[0]


def test_rounding_is_probable_big_difference_is_mismatch():
    assert one(doc("b", 1, "A-7", taxable=1001), doc("s", 1, "A-7")).bucket == PROBABLE
    p = one(doc("b", 1, "A-7", taxable=1500, igst=270), doc("s", 1, "A-7"))
    assert p.bucket == MISMATCH and p.kind == "value"


def test_tax_head_swap():
    p = one(doc("b", 1, "A-7", igst=180), doc("s", 1, "A-7", igst=0, cgst=90, sgst=90))
    assert p.bucket == MISMATCH and p.kind == "tax head"


def test_far_date_is_mismatch():
    p = one(doc("b", 1, "A-7", d=date(2026, 11, 25)), doc("s", 1, "A-7"))
    assert p.bucket == MISMATCH and p.kind == "date"


def test_gstin_typo_found_in_second_pass():
    bad = G1[:8] + ("1" if G1[8] != "1" else "2") + G1[9:]
    r = reconcile([doc("b", 1, "A-7", g=bad)], [doc("s", 1, "A-7")])
    assert r.pairs and r.pairs[0].bucket == MISMATCH and r.pairs[0].kind == "GSTIN"


def test_other_supplier_is_never_paired():
    r = reconcile([doc("b", 1, "A-7", g=G2)], [doc("s", 1, "A-7")])
    assert not r.pairs and len(r.only_books) == 1 and len(r.only_2b) == 1


def test_credit_note_never_pairs_with_invoice():
    r = reconcile([doc("b", 1, "A-7", doc_type=CRN)], [doc("s", 1, "A-7")])
    assert not r.pairs


def test_one_to_one_twins():
    """Same supplier, same amount and date: the number decides, and no 2B line is used twice."""
    b = [doc("b", 1, "inv-101"), doc("b", 2, "inv-102")]
    s = [doc("s", 2, "INV/102"), doc("s", 1, "INV/101")]
    r = reconcile(b, s)
    got = {p.books.number: p.twob.number for p in r.pairs}
    assert got == {"inv-101": "INV/101", "inv-102": "INV/102"}
    assert all(p.bucket == MATCHED for p in r.pairs)


def test_greedy_would_fail_hungarian_does_not():
    # b1 fits s1 a bit better than s2, but b2 only fits s1. One-to-one assignment must give b2 -> s1.
    b = [doc("b", 1, "INV/1234"), doc("b", 2, "INV/1234", taxable=5000, igst=900)]
    s = [doc("s", 1, "INV/1234", taxable=5000, igst=900), doc("s", 2, "INV-1234")]
    r = reconcile(b, s)
    got = {p.books.id: p.twob.id for p in r.pairs}
    assert got == {"b-1": "s-2", "b-2": "s-1"}


def test_amendment_pairs_through_original_number():
    s = doc("s", 1, "A-9", section="b2ba", original_number="A-7", original_date=date(2026, 11, 5))
    p = one(doc("b", 1, "A-7"), s)
    assert p.bucket == PROBABLE and any("amendment" in r for r in p.reasons)


def test_rejected_probable_goes_back_to_both_lists():
    r = reconcile([doc("b", 1, "12")], [doc("s", 1, "INV/0012/26-27")])
    key = f"{r.pairs[0].books.id}|{r.pairs[0].twob.id}"
    f = apply_decisions(r, {key: "rejected"})
    assert not f.pairs and len(f.only_books) == 1 and len(f.only_2b) == 1


def test_never_says_eligible():
    r = reconcile([doc("b", 1, "12"), doc("b", 2, "Z")], [doc("s", 1, "INV/0012/26-27")])
    text = " ".join(" ".join(p.reasons) for p in r.pairs) + " ".join(w for _, w in r.only_books + r.only_2b)
    assert "eligible" not in text.lower()


def test_deterministic():
    b = [doc("b", i, f"X-{i}", taxable=1000 + i) for i in range(30)]
    s = [doc("s", i, f"X/{i:03d}", taxable=1000 + i) for i in range(30)]
    a1 = [(p.books.id, p.twob.id, p.bucket) for p in reconcile(b, s).pairs]
    a2 = [(p.books.id, p.twob.id, p.bucket) for p in reconcile(b, s).pairs]
    assert a1 == a2


def test_ticked_probable_counts_as_matched_in_summary():
    from gst2b.report import summary
    r = reconcile([doc("b", 1, "12")], [doc("s", 1, "INV/0012/26-27")])
    assert summary(r)["buckets"][PROBABLE]["books"]["count"] == 1
    r.pairs[0].decision = "accepted"
    s = summary(r)
    assert s["buckets"][MATCHED]["books"]["count"] == 1 and s["buckets"][PROBABLE]["books"]["count"] == 0 and s["ties_out"]
