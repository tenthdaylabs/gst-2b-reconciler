"""Measure the matching on the generated month, where the right answer is known.

    gst2b evaluate [--out reports]

Writes a dated Markdown report and a JSON file with every number.
"""
from __future__ import annotations

import json
import time
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from . import books as B
from . import reader_2b
from .match import MATCHED, MISMATCH, ONLY_2B, ONLY_BOOKS, PROBABLE, reconcile
from .normalize import money
from .samples.generate import FAULTS, generate

LAYOUTS = {"tally": "Tally-like Excel", "busy": "Busy-like CSV", "plain": "plain Excel, merged headers, lakh commas"}


def attach_truth(books_docs, twob_docs, truth: dict) -> None:
    bo, so = truth["books_order"], truth["twob_order"]
    if len(bo) != len(books_docs) or len(so) != len(twob_docs):
        raise RuntimeError("truth and files have different row counts")
    for d, t in zip(books_docs, bo):
        assert d.number.strip() == str(t["number"]).strip(), (d.number, t["number"])
        d.truth, d.fault = t["truth"], t["fault"]
    for d, t in zip(twob_docs, so):
        assert d.number == t["number"], (d.number, t["number"])
        d.truth, d.fault = t["truth"], t["fault"]


def score_run(res, truth: dict) -> dict:
    records = truth["records"]
    proposed = [(p.books.truth == p.twob.truth, p) for p in res.pairs]
    true_pairs = sum(1 for r in records.values() if r["in_books"] and r["in_2b"])
    correct = sum(1 for ok, _ in proposed if ok)
    matched = [(ok, p) for ok, p in proposed if p.bucket == MATCHED]
    # where did each truth record end up?
    where: dict[str, str] = {}
    paired_right: dict[str, bool] = {}
    for ok, p in proposed:
        for d in (p.books, p.twob):
            where.setdefault(d.truth, p.bucket)
        if ok:
            paired_right[p.books.truth] = True
        else:
            where[p.books.truth] = "wrong pair"
            where[p.twob.truth] = "wrong pair"
    for d, _ in res.only_books:
        where.setdefault(d.truth, ONLY_BOOKS)
    for d, _ in res.only_2b:
        if where.get(d.truth) == ONLY_BOOKS and records[d.truth]["in_books"] and records[d.truth]["in_2b"]:
            where[d.truth] = "not paired"
        else:
            where.setdefault(d.truth, ONLY_2B)
    for t, r in records.items():
        if r["in_books"] and r["in_2b"] and t not in paired_right and where.get(t) in (ONLY_BOOKS, ONLY_2B):
            where[t] = "not paired"
    by_b, by_s, wrong_with = {}, {}, {}
    for p in res.pairs:
        by_b[p.books.truth], by_s[p.twob.truth] = p.books, p.twob
        if p.books.truth != p.twob.truth:
            wrong_with[p.books.truth] = ("2B", p.twob.number, p.bucket)
            wrong_with[p.twob.truth] = ("books", p.books.number, p.bucket)
    for d, _ in res.only_books:
        by_b[d.truth] = d
    for d, _ in res.only_2b:
        by_s[d.truth] = d
    per_fault = defaultdict(lambda: {"n": 0, "caught": 0, "landed": Counter()})
    misses = []
    for t, r in records.items():
        f = per_fault[r["fault"]]
        f["n"] += 1
        got = where.get(t, "?")
        f["landed"][got] += 1
        ok = got == r["expected"] and (r["expected"] in (ONLY_BOOKS, ONLY_2B) or paired_right.get(t, False))
        if ok:
            f["caught"] += 1
        else:
            misses.append({"truth": t, "fault": r["fault"], "expected": r["expected"], "got": got,
                           "books": brief(by_b.get(t)), "twob": brief(by_s.get(t)), "note": note(t, got, wrong_with)})
    review = len([p for p in res.pairs if p.bucket in (PROBABLE, MISMATCH)])
    return {
        "pairs_proposed": len(proposed), "pairs_correct": correct, "true_pairs": true_pairs,
        "precision": round(correct / len(proposed), 4) if proposed else 0.0,
        "recall": round(correct / true_pairs, 4) if true_pairs else 0.0,
        "matched_pairs": len(matched), "matched_wrong": sum(1 for ok, _ in matched if not ok),
        "rows_for_review": review,
        "buckets": {b: (len(res.bucket(b)) if b not in (ONLY_BOOKS, ONLY_2B) else
                        len(res.only_books) if b == ONLY_BOOKS else len(res.only_2b))
                    for b in (MATCHED, PROBABLE, MISMATCH, ONLY_BOOKS, ONLY_2B)},
        "per_fault": {k: {"n": v["n"], "caught": v["caught"], "landed": dict(v["landed"])} for k, v in per_fault.items()},
        "misses": misses,
    }


def brief(d):
    if d is None:
        return None
    return {"number": d.number, "date": d.date.strftime("%d-%m-%Y") if d.date else "", "taxable": d.taxable, "tax": d.tax,
            "gstin": d.gstin}


def note(t, got, wrong_with) -> str:
    if got == "wrong pair" and t in wrong_with:
        side, num, bucket = wrong_with[t]
        return (f"Paired with {side} number {num} instead (put in {bucket}, so a person sees it before it counts). "
                f"Both invoices have the same supplier, amount and date, and the books only have the last digits.")
    if got == "not paired":
        return ("Number and value both differ, so the pair scored below the line. It shows up once in Only in books and "
                "once in Only in 2B, not as one Mismatch.")
    if got == "Only in books" or got == "Only in 2B":
        return "Not paired with its partner on the other side."
    return ""


def evaluate(out_dir: str | Path = "reports", data_dir: str | Path | None = None, seed: int = 7, quiet: bool = False) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    data_dir = Path(data_dir or out_dir / "eval-data")
    g = generate(data_dir, seed)
    truth = json.loads(Path(g["truth"]).read_text(encoding="utf-8"))
    runs = {}
    for twob_kind in ("json", "xlsx"):
        for layout, path in g["books"].items():
            if twob_kind == "xlsx" and layout != "tally":
                continue
            t0 = time.perf_counter()
            twob = reader_2b.read([g[f"gstr2b_{twob_kind}"]])
            bk = B.read(path)
            res = reconcile(bk.docs, twob.docs)
            secs = time.perf_counter() - t0
            attach_truth(bk.docs, twob.docs, truth)
            s = score_run(res, truth)
            s["seconds"] = round(secs, 2)
            s["books_rows"], s["twob_docs"] = len(bk.docs), len(twob.docs)
            runs[f"{layout}+{twob_kind}"] = s
            if not quiet:
                print(f"  {LAYOUTS[layout]:<42} 2B {twob_kind:<4}  precision {s['precision']:.3f}  recall {s['recall']:.3f}  "
                      f"review {s['rows_for_review']}  {s['seconds']:.2f} s")
    main = runs["tally+json"]
    report = {"date": date.today().isoformat(), "seed": seed, "data": "generated (invented company, see gst2b/samples/generate.py)",
              "faults": truth["faults"], "runs": runs, "headline": {k: main[k] for k in (
                  "precision", "recall", "pairs_proposed", "pairs_correct", "true_pairs", "matched_pairs", "matched_wrong",
                  "rows_for_review", "seconds", "books_rows", "twob_docs")}}
    stamp = report["date"]
    (out_dir / f"{stamp}-evaluation.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    (out_dir / f"{stamp}-evaluation.md").write_text(markdown(report, data_dir, truth), encoding="utf-8")
    report["files"] = [str(out_dir / f"{stamp}-evaluation.md"), str(out_dir / f"{stamp}-evaluation.json")]
    return report


def markdown(rep: dict, data_dir: Path, truth: dict) -> str:
    h = rep["headline"]
    L = [f"# Evaluation, {rep['date']}", "",
         "Generated data: an invented company, 40 invented suppliers, one month. The right answer is known because the",
         f"generator wrote it (seed {rep['seed']}). Not a real company's data.", "",
         "## Headline (Tally-like register, 2B JSON)", "",
         f"- Pairs proposed: {h['pairs_proposed']}, correct: {h['pairs_correct']}, true pairs in the data: {h['true_pairs']}",
         f"- Precision {h['precision']:.3f}, recall {h['recall']:.3f}",
         f"- Put straight into Matched: {h['matched_pairs']}, of which wrong: {h['matched_wrong']}",
         f"- Rows left for a person (Probable + Mismatch): {h['rows_for_review']}",
         f"- Time for {h['books_rows']} books rows against {h['twob_docs']} 2B documents (read both files, match): {h['seconds']} s",
         "", "## Every layout", "", "| Register | 2B file | Precision | Recall | Matched wrong | For review | Seconds |",
         "|---|---|---|---|---|---|---|"]
    for k, s in rep["runs"].items():
        layout, kind = k.split("+")
        L.append(f"| {LAYOUTS[layout]} | {kind} | {s['precision']:.3f} | {s['recall']:.3f} | {s['matched_wrong']} | "
                 f"{s['rows_for_review']} | {s['seconds']} |")
    L += ["", "## Each planted fault (Tally-like register, 2B JSON)", "", "| Fault | What it is | Expected | Caught | Where the misses went |",
          "|---|---|---|---|---|"]
    main = rep["runs"]["tally+json"]
    for f, meta in rep["faults"].items():
        pf = main["per_fault"].get(f, {"n": 0, "caught": 0, "landed": {}})
        other = {k: v for k, v in pf["landed"].items() if k != meta["expected"]}
        L.append(f"| {f} | {meta['words']} | {meta['expected']} | {pf['caught']} of {pf['n']} | "
                 f"{', '.join(f'{k}: {v}' for k, v in other.items()) or '-'} |")
    L += ["", "## What it gets wrong", ""]
    if not main["misses"]:
        L.append("Nothing on this data set. That says more about the data set than about real books.")
    for m in main["misses"]:
        L.append(f"- {m['truth']} ({m['fault']}): expected {m['expected']}, got {m['got']}")
    L += ["", "Reproduce: `gst2b evaluate` (same seed, same numbers; the seconds depend on the machine).", ""]
    return "\n".join(L)
