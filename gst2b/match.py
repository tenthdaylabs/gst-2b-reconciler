"""Match books documents to 2B documents.

1. Only documents of the same kind (invoice, credit note, debit note) and the same supplier GSTIN are compared.
2. Each possible pair gets a score from the invoice number, the date and the amounts.
3. Pairs are chosen one-to-one with the Hungarian method (scipy linear_sum_assignment), so two invoices from the
   same supplier for the same amount cannot both claim the same 2B line.
4. A second pass looks for books documents whose GSTIN is not in 2B (or fails its check character) and finds a 2B
   document with a GSTIN one or two characters away, or the same PAN, with the same number and amounts.
5. Every chosen pair is put in a bucket with its differences written in words.

Deterministic: same files and settings, same result.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from . import gstin as G
from .model import DOC_TYPE_WORDS, Doc
from .normalize import NUMBER_WORDS, money, number_similarity

MATCHED, PROBABLE, MISMATCH, ONLY_BOOKS, ONLY_2B = "Matched", "Probable", "Mismatch", "Only in books", "Only in 2B"
BUCKETS = (MATCHED, PROBABLE, MISMATCH, ONLY_BOOKS, ONLY_2B)

DEFAULT_TOLERANCES = {
    "exact_amount": 0.50,     # rupees: a difference this small counts as equal
    "amount": 10.00,          # rupees: up to this the pair is Probable; above it, Mismatch (value)
    "amount_percent": 0.0,    # optional: also allow this % of the taxable value (0 = off)
    "date_days": 5,           # days: a date off by up to this is Probable; more is Mismatch (date)
    "min_score": 0.55,        # pairs scoring below this are not proposed at all
}


@dataclass
class Pair:
    books: Doc
    twob: Doc
    score: float
    parts: dict
    bucket: str = ""
    reasons: list[str] = field(default_factory=list)
    kind: str = ""            # Mismatch: value, tax head, date, GSTIN; Probable: number, date, rounding, amendment
    decision: str = ""        # set by a person in review: accepted / rejected


@dataclass
class Result:
    pairs: list[Pair]
    only_books: list[tuple[Doc, str]]
    only_2b: list[tuple[Doc, str]]
    tolerances: dict
    audit: list[dict]

    def bucket(self, name: str) -> list[Pair]:
        return [p for p in self.pairs if p.bucket == name]


def _amount_tol(t: dict, base: float) -> float:
    return max(t["amount"], abs(base) * t.get("amount_percent", 0) / 100)


def score_pair(b: Doc, s: Doc, t: dict) -> tuple[float, dict]:
    n_score, n_kind = number_similarity(b.number, s.number)
    if s.original_number:
        o_score, o_kind = number_similarity(b.number, s.original_number)
        if o_score > n_score:
            n_score, n_kind = o_score, o_kind + "-original"
    days = abs((b.date - s.date).days) if b.date and s.date else 999
    if s.original_date and b.date:
        days = min(days, abs((b.date - s.original_date).days))
    d_score = 1.0 if days == 0 else 0.85 if days <= 3 else 0.6 if days <= t["date_days"] * 2 else 0.3 if days <= 45 else 0.0
    taxable_diff = abs(b.taxable - s.taxable)
    tax_diff = abs(b.tax - s.tax)
    tol = _amount_tol(t, b.taxable)
    worst = max(taxable_diff, tax_diff)
    if worst <= t["exact_amount"]:
        a_score = 1.0
    elif worst <= tol:
        a_score = 0.85
    else:
        rel = worst / max(abs(b.taxable), abs(s.taxable), 1.0)
        a_score = max(0.0, 0.6 - rel * 3)
    score = round(0.5 * n_score + 0.15 * d_score + 0.35 * a_score, 4)
    parts = {"number": n_score, "number_kind": n_kind, "days": days, "date": d_score, "taxable_diff": round(taxable_diff, 2),
             "tax_diff": round(tax_diff, 2), "amount": round(a_score, 3)}
    return score, parts


def allowed(parts: dict, score: float, t: dict) -> bool:
    if score < t["min_score"]:
        return False
    if parts["number"] >= 0.6:
        return True
    # numbers unrelated: only when the amounts agree to the rupee and the dates are close
    return parts["amount"] == 1.0 and parts["days"] <= 2


def _assign(books: list[Doc], twob: list[Doc], t: dict, audit: list, stage: str) -> list[Pair]:
    from scipy.optimize import linear_sum_assignment
    import numpy as np

    if not books or not twob:
        return []
    big = 1e6
    cost = np.full((len(books), len(twob)), big)
    cache = {}
    for i, b in enumerate(books):
        for j, s in enumerate(twob):
            sc, parts = score_pair(b, s, t)
            if allowed(parts, sc, t):
                cost[i, j] = 1.0 - sc
                cache[(i, j)] = (sc, parts)
    if not cache:
        return []
    rows, cols = linear_sum_assignment(cost)
    out = []
    for i, j in zip(rows, cols):
        if cost[i, j] >= big:
            continue
        sc, parts = cache[(i, j)]
        rivals = sorted(((1 - cost[i, k], k) for k in range(len(twob)) if k != j and cost[i, k] < big), reverse=True)
        rivals = [r[0] for r in rivals] and rivals
        parts = dict(parts)
        if rivals and rivals[0][0] >= sc - 0.02:
            parts["rival"] = {"id": twob[rivals[0][1]].id, "number": twob[rivals[0][1]].number, "score": round(rivals[0][0], 4)}
        rivals = [r[0] for r in rivals]
        p = Pair(books[i], twob[j], sc, parts)
        out.append(p)
        audit.append({"event": "paired", "stage": stage, "books": books[i].id, "2b": twob[j].id, "score": sc, "parts": parts,
                      "other_candidates": len(rivals), "next_best_score": round(rivals[0], 4) if rivals else None})
    return out


def reconcile(books: list[Doc], twob: list[Doc], tolerances: dict | None = None) -> Result:
    t = {**DEFAULT_TOLERANCES, **(tolerances or {})}
    audit: list[dict] = [{"event": "settings", "tolerances": t}]
    group_b, group_s = defaultdict(list), defaultdict(list)
    for d in books:
        group_b[(G.clean(d.gstin), d.doc_type)].append(d)
    for d in twob:
        group_s[(G.clean(d.gstin), d.doc_type)].append(d)
    pairs: list[Pair] = []
    for key in sorted(set(group_b) & set(group_s)):
        pairs += _assign(group_b[key], group_s[key], t, audit, "same GSTIN")
    used_b = {p.books.id for p in pairs}
    used_s = {p.twob.id for p in pairs}
    # second pass: GSTIN typed wrong, or supplier filed under another GSTIN of the same PAN
    gst_2b = {G.clean(d.gstin) for d in twob}
    left_b = [d for d in books if d.id not in used_b]
    left_s = [d for d in twob if d.id not in used_s]
    cross = []
    by_type_s = defaultdict(list)
    for s in left_s:
        by_type_s[s.doc_type].append(s)
    for b in left_b:
        g = G.clean(b.gstin)
        if g in gst_2b and G.is_valid(g):
            continue
        near = [s for s in by_type_s[b.doc_type]
                if G.distance(g, s.gstin) <= 2 or (G.pan(g) and G.pan(g) == G.pan(s.gstin))]
        if near:
            cross.append((b, near))
    if cross:
        cand_s = sorted({s.id: s for _, near in cross for s in near}.values(), key=lambda d: d.id)
        strict = {**t, "min_score": max(t["min_score"], 0.8)}
        cross_pairs = _assign([b for b, _ in cross], cand_s, strict, audit, "nearby GSTIN")
        for p in cross_pairs:
            if G.distance(p.books.gstin, p.twob.gstin) <= 2 or G.pan(p.books.gstin) == G.pan(p.twob.gstin):
                if p.parts["number"] >= 0.85:
                    p.parts["gstin_differs"] = True
                    pairs.append(p)
    for p in pairs:
        classify(p, t)
    used_b = {p.books.id for p in pairs}
    used_s = {p.twob.id for p in pairs}
    only_b = [(d, _only_books_reason(d, gst_2b)) for d in books if d.id not in used_b]
    only_s = [(d, _only_2b_reason(d)) for d in twob if d.id not in used_s]
    for d, why in only_b:
        audit.append({"event": "not paired", "books": d.id, "reason": why})
    for d, why in only_s:
        audit.append({"event": "not paired", "2b": d.id, "reason": why})
    for p in pairs:
        audit.append({"event": "bucket", "books": p.books.id, "2b": p.twob.id, "bucket": p.bucket, "kind": p.kind,
                      "reasons": p.reasons})
    pairs.sort(key=lambda p: (BUCKETS.index(p.bucket), p.books.gstin, p.books.id))
    return Result(pairs, only_b, only_s, t, audit)


def _only_books_reason(d: Doc, gst_2b: set) -> str:
    g = G.clean(d.gstin)
    why = G.problem(g)
    if why:
        return f"{why}; no 2B document from a similar GSTIN with this number and amount"
    if g not in gst_2b:
        return "no document from this supplier GSTIN in this 2B (supplier may not have filed yet, or filed late)"
    return "supplier is in 2B, but no 2B document with a similar number, date and amount"


def _only_2b_reason(d: Doc) -> str:
    if d.section.endswith("a"):
        return f"amendment ({d.section.upper()}) in 2B, original number {d.original_number or '-'}; no books document like it"
    return "in 2B but not found in books (not booked yet, booked in another month, or booked under another GSTIN)"


def _heads_text(d: Doc) -> str:
    parts = [f"{h.upper()} {money(getattr(d, h))}" for h in ("igst", "cgst", "sgst", "cess") if getattr(d, h)]
    return ", ".join(parts) or "no tax"


def classify(p: Pair, t: dict) -> None:
    b, s, parts = p.books, p.twob, p.parts
    reasons = []
    tol = _amount_tol(t, b.taxable)
    ex = t["exact_amount"]
    kind_n = parts["number_kind"]
    original = kind_n.endswith("-original")
    base_kind = kind_n.replace("-original", "")
    if parts.get("gstin_differs"):
        p.bucket, p.kind = MISMATCH, "GSTIN"
        why = G.problem(b.gstin)
        p.reasons = [f"GSTIN differs: books {b.gstin}, 2B {s.gstin}" + (f" ({why})" if why else
                     " (same PAN, another registration)" if G.pan(b.gstin) == G.pan(s.gstin) else "")]
        return
    swapped = (b.igst > ex) != (s.igst > ex) and abs(b.tax - s.tax) <= tol and (b.cgst + b.sgst > ex or s.cgst + s.sgst > ex)
    if swapped:
        p.bucket, p.kind = MISMATCH, "tax head"
        p.reasons = [f"Tax head differs: books has {_heads_text(b)}, 2B has {_heads_text(s)}; total tax "
                     f"{money(b.tax)} vs {money(s.tax)}. Usually the place of supply was entered differently."]
        return
    diffs = []
    if parts["taxable_diff"] > ex:
        diffs.append(("taxable", f"Taxable value differs by Rs {money(parts['taxable_diff'])} (books {money(b.taxable)}, 2B {money(s.taxable)})"))
    for h in ("igst", "cgst", "sgst", "cess"):
        dv = abs(getattr(b, h) - getattr(s, h))
        if dv > ex:
            diffs.append((h, f"{h.upper()} differs by Rs {money(dv)} (books {money(getattr(b, h))}, 2B {money(getattr(s, h))})"))
    big = [x for x in diffs if (x[0] == "taxable" and parts["taxable_diff"] > tol) or
           (x[0] != "taxable" and abs(getattr(b, x[0]) - getattr(s, x[0])) > tol)]
    if big:
        p.bucket, p.kind = MISMATCH, "value"
        p.reasons = [d for _, d in diffs]
        if base_kind != "same" and base_kind != "format":
            p.reasons.append(f"Number: {NUMBER_WORDS[base_kind]} (books '{b.number}', 2B '{s.number}')")
        return
    days = parts["days"]
    if days > t["date_days"]:
        p.bucket, p.kind = MISMATCH, "date"
        p.reasons = [f"Date differs by {days} days (books {_d(b)}, 2B {_d(s)})"]
        return
    if base_kind not in ("same", "format"):
        reasons.append(f"Invoice number written differently: books '{b.number}', 2B '{s.number}' "
                       f"({NUMBER_WORDS.get(base_kind, base_kind)}{', compared with the original number in the amendment' if original else ''})")
    if days:
        reasons.append(f"Date differs by {days} day{'s' if days != 1 else ''} (books {_d(b)}, 2B {_d(s)})")
    reasons += [d for _, d in diffs]
    if s.section.endswith("a"):
        reasons.append(f"2B lists this as an amendment ({s.section.upper()}): original number "
                       f"'{s.original_number}' dated {s.original_date.strftime('%d-%m-%Y') if s.original_date else '-'}")
    if parts.get("rival"):
        r = parts["rival"]
        reasons.append(f"Another 2B document from this supplier fits just as well ({r['number']}); check the number on the paper invoice")
    if reasons:
        p.bucket = PROBABLE
        p.kind = ("amendment" if s.section.endswith("a") else "number" if base_kind not in ("same", "format")
                  else "date" if days else "rounding")
        p.reasons = reasons
    else:
        p.bucket, p.kind = MATCHED, ""
        p.reasons = ["Number, date and amounts agree" + (" (number written with different separators or case)" if base_kind == "format" else "")]


def _d(d: Doc) -> str:
    return d.date.strftime("%d-%m-%Y") if d.date else "-"


def apply_decisions(res: Result, decisions: dict[str, str]) -> Result:
    """decisions: 'books_id|2b_id' -> 'accepted' or 'rejected'. Rejected pairs go back to the two 'only' lists."""
    pairs, only_b, only_s = [], list(res.only_books), list(res.only_2b)
    for p in res.pairs:
        key = f"{p.books.id}|{p.twob.id}"
        dec = decisions.get(key, "")
        p.decision = dec
        if p.bucket == PROBABLE and dec == "rejected":
            only_b.append((p.books, f"a person rejected the suggested pair with {p.twob.id} ({p.twob.number})"))
            only_s.append((p.twob, f"a person rejected the suggested pair with {p.books.id} ({p.books.number})"))
            continue
        pairs.append(p)
    return Result(pairs, only_b, only_s, res.tolerances, res.audit)


def doc_type_word(d: Doc) -> str:
    return DOC_TYPE_WORDS[d.doc_type]
