"""Command line: gst2b demo | init | run | review | watch | evaluate | generate"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

from . import __version__
from . import books as B
from . import client as C
from . import reader_2b
from .match import BUCKETS, DEFAULT_TOLERANCES, PROBABLE, reconcile
from .model import Doc, InputError
from .normalize import amount, money, parse_date
from .report import file_sha, period_words, summary, write_audit, write_workbook


def say(msg: str = ""):
    print(msg, flush=True)


def show_mapping(mapping: B.Mapping, missing: list[str] | None = None, table: B.Table | None = None):
    say("Purchase register columns:")
    for f in C.FIELD_ORDER:
        v = mapping.columns.get(f)
        say(f"  {B.FIELD_WORDS[f]:<26} <- {v!r}" if v else f"  {B.FIELD_WORDS[f]:<26}    (not found)")
    if missing:
        say("Not found: " + ", ".join(B.FIELD_WORDS.get(m, m) for m in missing))


def open_file(p: Path):
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(p))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        elif os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
            subprocess.Popen(["xdg-open", str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:  # noqa: BLE001
        pass


def read_carry(path: Path, start: int) -> list[Doc]:
    """Rows from the 'Only in books' sheet of an earlier workbook made by this tool."""
    import openpyxl

    if not path.exists():
        raise InputError(f"Carry-forward file not found: {path}")
    wb = openpyxl.load_workbook(path, data_only=True)
    if "Only in books" not in wb.sheetnames:
        raise InputError(f"{path.name}: no 'Only in books' sheet. Pass a workbook made by gst2b for an earlier month.")
    ws = wb["Only in books"]
    head = [c.value for c in ws[1]]
    need = ["Supplier GSTIN", "Supplier", "Type", "Number", "Date", "Taxable", "IGST", "CGST", "SGST", "Cess"]
    miss = [n for n in need if n not in head]
    if miss:
        raise InputError(f"{path.name} sheet 'Only in books': missing column(s) {', '.join(miss)}. Header seen: {head}.")
    ix = {n: head.index(n) for n in need}
    out = []
    for r, row in enumerate(ws.iter_rows(min_row=2, values_only=True), 2):
        if not row[ix["Supplier GSTIN"]]:
            continue
        typ = {"Credit note": "CRN", "Debit note": "DBN"}.get(row[ix["Type"]], "INV")
        out.append(Doc(side="books", id=f"C-{start + len(out):04d}", gstin=str(row[ix["Supplier GSTIN"]]),
                       number=str(row[ix["Number"]]), date=parse_date(row[ix["Date"]]),
                       taxable=amount(row[ix["Taxable"]]) or 0.0, igst=amount(row[ix["IGST"]]) or 0.0,
                       cgst=amount(row[ix["CGST"]]) or 0.0, sgst=amount(row[ix["SGST"]]) or 0.0,
                       cess=amount(row[ix["Cess"]]) or 0.0, doc_type=typ, supplier=str(row[ix["Supplier"]] or ""),
                       section="carried", source=f"carried from {path.name} row {r}"))
    return out


def do_run(twob_paths: list[str], books_path: str, client_dir: str | None, out_dir: str | None, carry: str | None,
           assume_yes: bool, sample: bool = False, quiet: bool = False, write: bool = True) -> dict:
    t0 = time.perf_counter()
    mapping, tol = None, dict(DEFAULT_TOLERANCES)
    if client_dir and (Path(client_dir) / C.FILE).exists():
        _, mapping, tol = C.load(client_dir)
    if mapping is None:
        mapping, missing, table = B.suggest_mapping(Path(books_path))
        if not quiet:
            say(f"No saved column mapping{' for ' + client_dir if client_dir else ''}. Found these columns by their headings:")
            show_mapping(mapping, missing, table)
        if missing:
            raise InputError(B.missing_message(Path(books_path), table, mapping.columns, missing))
        if not assume_yes and sys.stdin.isatty():
            ans = input("Use this mapping? [Y/n] ").strip().lower()
            if ans not in ("", "y", "yes"):
                raise InputError("Stopped. Edit the column names in the client's gst2b.yaml (gst2b init <client>) and run again.")
        if client_dir:
            f = C.save_mapping(client_dir, mapping, tol, date.today().isoformat())
            if not quiet:
                say(f"Saved the mapping to {f}. Next month this client runs with one command.")
    twob = reader_2b.read(twob_paths)
    bk = B.read(books_path, mapping)
    docs = list(bk.docs)
    if carry:
        carried = read_carry(Path(carry), len(docs) + 1)
        docs += carried
    res = reconcile(docs, twob.docs, tol)
    secs = time.perf_counter() - t0
    out = Path(out_dir or (Path(client_dir) / "out" if client_dir else "gst2b-out"))
    out.mkdir(parents=True, exist_ok=True)
    base = f"reco_{twob.gstin or 'gstin'}_{twob.period or 'period'}"
    meta = {"gstin": twob.gstin, "period": twob.period, "twob_files": twob.files, "books_file": bk.file,
            "books_sheet": bk.sheet, "carry_file": Path(carry).name if carry else "", "run_at": datetime.now().isoformat(timespec="seconds"),
            "tool_version": __version__, "skipped": twob.skipped, "rejected": twob.rejected, "books_skipped": bk.skipped_rows,
            "sample": sample, "mapping": mapping.to_dict(),
            "inputs_sha256": {Path(p).name: file_sha(p) for p in [*twob_paths, books_path] + ([carry] if carry else [])}}
    wb, audit, run_file = out / f"{base}_draft.xlsx", out / f"{base}_audit.json", out / f"{base}_run.json"
    if not write:
        return {"result": res, "meta": meta, "workbook": wb, "audit": audit, "run_file": run_file, "out": out, "base": base,
                "seconds": secs, "summary": summary(res)}
    wb = write_workbook(wb, res, meta)
    audit = write_audit(audit, res, meta)
    run_file.write_text(json.dumps({"gstr2b": [str(Path(p).resolve()) for p in twob_paths], "books": str(Path(books_path).resolve()),
                                    "client": str(Path(client_dir).resolve()) if client_dir else None,
                                    "carry": str(Path(carry).resolve()) if carry else None, "out": str(out.resolve()),
                                    "sample": sample}, indent=1), encoding="utf-8")
    S = summary(res)
    if not quiet:
        print_summary(S, meta, secs)
        say(f"Workbook (draft):  {wb}")
        say(f"Audit log:         {audit}")
        n = len(res.bucket(PROBABLE))
        if n:
            say(f"{n} probable match(es) need a person: run 'gst2b review {run_file}' to tick or reject them.")
    return {"result": res, "meta": meta, "workbook": wb, "audit": audit, "run_file": run_file, "out": out, "base": base,
            "seconds": secs, "summary": S}


def print_summary(S: dict, meta: dict, secs: float):
    say()
    say(f"GSTR-2B {period_words(meta['period'])}, GSTIN {meta['gstin']}" + ("   [SAMPLE DATA]" if meta.get("sample") else ""))
    say(f"{'Bucket':<15}{'Books':>7}{'Books tax':>16}{'2B':>7}{'2B tax':>16}")
    for b in BUCKETS:
        x = S["buckets"][b]
        say(f"{b:<15}{x['books']['count']:>7}{money(x['books']['tax']):>16}{x['2b']['count']:>7}{money(x['2b']['tax']):>16}")
    tb, ts = S["books_total"], S["2b_total"]
    say(f"{'Total':<15}{tb['count']:>7}{money(tb['tax']):>16}{ts['count']:>7}{money(ts['tax']):>16}")
    say("Totals tie out: every document is in exactly one bucket." if S["ties_out"] else "TOTALS DO NOT TIE OUT. Please report this.")
    say(f"Tax in books minus tax in 2B: {money(tb['tax'] - ts['tax'])}")
    if meta.get("skipped"):
        say("Not reconciled in this version: " + ", ".join(f"{k.upper()} {v}" for k, v in sorted(meta["skipped"].items())))
    say(f"Done in {secs:.2f} s.")


def cmd_demo(a):
    from .samples.generate import generate

    d = Path(a.dir)
    say(f"Making sample data (an invented company, 40 invented suppliers) in {d}/data ...")
    g = generate(d / "data")
    say(f"  2B: {Path(g['gstr2b_json']).name} ({g['twob_docs']} documents); register: "
        f"{Path(g['books']['tally']).name} ({g['books_rows']} rows)")
    r = do_run([g["gstr2b_json"]], g["books"]["tally"], str(d / "client"), str(d / "out"), None, True, sample=True)
    if not a.no_open:
        open_file(r["workbook"])
    if a.review:
        return start_review(r, a.port, not a.no_open, _load_eval(a.eval_report), a.host)
    return 0


def _load_eval(path):
    if not path:
        return None
    return json.loads(Path(path).read_text(encoding="utf-8"))


def start_review(r: dict, port: int, open_browser: bool, eval_report: dict | None = None, host: str = "127.0.0.1"):
    from .review import Session, serve

    s = Session(r["result"], r["meta"], r["out"], r["base"], eval_report)
    serve(s, port, open_browser, host=host)
    return 0


def cmd_init(a):
    folder = Path(a.client)
    f = folder / C.FILE
    if f.exists() and not a.force and not a.books:
        say(f"{f} already exists. Use --books <file> to map a new export layout, or --force to start over.")
        return 1
    mapping = None
    if a.books:
        mapping, missing, table = B.suggest_mapping(Path(a.books))
        say(f"Read the headings of {Path(a.books).name} (sheet '{table.name}', row {table.header_bottom + 1}).")
        show_mapping(mapping, missing, table)
        if missing:
            say("Some needed columns were not found. They are left empty in the file: write the heading names in by hand.")
    tol = None
    if f.exists():
        try:
            _, _, tol = C.load(folder)
        except InputError:
            tol = None
    C.save_mapping(folder, mapping or B.Mapping(columns={}), tol, date.today().isoformat())
    (folder / "inbox").mkdir(exist_ok=True)
    (folder / "out").mkdir(exist_ok=True)
    say(f"Wrote {f}")
    say(f"Next: gst2b run --client {folder} --gstr2b <2B .json or .xlsx> --books <purchase register>")
    say(f"   or put both files in {folder / 'inbox'} and run: gst2b watch {folder}")
    return 0


def cmd_run(a):
    r = do_run(a.gstr2b, a.books, a.client, a.out, a.carry, a.yes)
    if a.open:
        open_file(r["workbook"])
    if a.review:
        return start_review(r, a.port, True, None, a.host)
    return 0


def cmd_review(a):
    spec = json.loads(Path(a.run_file).read_text(encoding="utf-8"))
    r = do_run(spec["gstr2b"], spec["books"], spec.get("client"), spec["out"], spec.get("carry"), True,
               sample=spec.get("sample", False), quiet=True)
    say(f"Loaded {len(r['result'].bucket(PROBABLE))} probable match(es) for review.")
    return start_review(r, a.port, not a.no_browser, _load_eval(a.eval_report), a.host)


def cmd_watch(a):
    folder = Path(a.client)
    inbox = folder / "inbox"
    if not (folder / C.FILE).exists():
        raise InputError(f"No {C.FILE} in {folder}. Run 'gst2b init {folder} --books <export>' first.")
    inbox.mkdir(exist_ok=True)
    seen_file = folder / "out" / ".watched.json"
    seen = json.loads(seen_file.read_text()) if seen_file.exists() else {}
    say(f"Watching {inbox} for a GSTR-2B file and a purchase register (read only). Ctrl+C to stop.")
    try:
        while True:
            files = [p for p in sorted(inbox.iterdir()) if p.is_file() and not p.name.startswith(("~", "."))]
            twob = [p for p in files if p.suffix.lower() == ".json" or (p.suffix.lower() == ".xlsx" and _looks_2b(p))]
            regs = [p for p in files if p not in twob and p.suffix.lower() in (".xlsx", ".csv")]
            if twob and regs:
                key = "|".join(f"{p.name}:{p.stat().st_mtime_ns}" for p in twob + regs[:1])
                if key not in seen:
                    say(f"[{datetime.now():%H:%M:%S}] New files: {', '.join(p.name for p in twob + regs[:1])}")
                    try:
                        r = do_run([str(p) for p in twob], str(regs[0]), str(folder), str(folder / "out"), None, True)
                        seen[key] = str(r["workbook"])
                    except InputError as e:
                        say(f"Could not run: {e}")
                        seen[key] = "error"
                    seen_file.parent.mkdir(exist_ok=True)
                    seen_file.write_text(json.dumps(seen, indent=1))
            if a.once:
                return 0
            time.sleep(a.interval)
    except KeyboardInterrupt:
        say("Stopped.")
    return 0


def _looks_2b(p: Path) -> bool:
    try:
        import openpyxl
        wb = openpyxl.load_workbook(p, read_only=True)
        return "B2B" in [n.upper() for n in wb.sheetnames]
    except Exception:  # noqa: BLE001
        return False


def cmd_evaluate(a):
    from .evaluate import evaluate

    say("Evaluating on generated data (invented company; the right answers are known) ...")
    rep = evaluate(a.out, seed=a.seed)
    h = rep["headline"]
    say()
    say(f"Pairs proposed {h['pairs_proposed']}, correct {h['pairs_correct']}, true pairs {h['true_pairs']}")
    say(f"Precision {h['precision']:.3f}   Recall {h['recall']:.3f}")
    say(f"Put straight into Matched: {h['matched_pairs']}, wrong among them: {h['matched_wrong']}")
    say(f"Rows left for a person (Probable + Mismatch): {h['rows_for_review']}")
    say(f"Seconds for {h['books_rows']} books rows vs {h['twob_docs']} 2B documents: {h['seconds']}")
    main = rep["runs"]["tally+json"]
    say()
    say(f"{'Fault':<13}{'Caught':>10}  Expected")
    for f, meta in rep["faults"].items():
        pf = main["per_fault"].get(f, {"n": 0, "caught": 0})
        say(f"{f:<13}{pf['caught']:>4} of {pf['n']:<3}  {meta['expected']}")
    say()
    say("What it gets wrong:")
    for m in main["misses"]:
        say(f"  {m['truth']} {m['fault']}: expected {m['expected']}, got {m['got']}")
    say()
    say("Report: " + ", ".join(rep["files"]))
    return 0


def cmd_app(a):
    from .app import Store, default_data_dir, serve

    store = Store(a.data or default_data_dir())
    serve(store, a.port, not a.no_browser, host=a.host)
    return 0


def cmd_generate(a):
    from .samples.generate import generate

    say(json.dumps(generate(a.out, a.seed), indent=1))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="gst2b", description="Match the purchase invoices in your books against GSTR-2B. "
                                 "Runs on your machine; sends nothing anywhere.")
    ap.add_argument("--version", action="version", version=f"gst2b {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("app", help="open the app in your browser: clients, months, review, workbook (start here)")
    p.add_argument("--data", help="folder for clients and months (default: gst2b-data in your home folder)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1, this computer only)")
    p.add_argument("--no-browser", action="store_true", help="do not open the browser")
    p.set_defaults(fn=cmd_app)

    p = sub.add_parser("demo", help="run everything on generated sample data, no setup")
    p.add_argument("--dir", default="gst2b-demo", help="folder for the sample data and the result (default gst2b-demo)")
    p.add_argument("--review", action="store_true", help="then open the review page")
    p.add_argument("--no-open", action="store_true", help="do not open the workbook or the browser")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--host", default="127.0.0.1", help="address for the review page (default 127.0.0.1, this computer only)")
    p.add_argument("--eval-report", help="an evaluation JSON to show on the 'Test result' page")
    p.set_defaults(fn=cmd_demo)

    p = sub.add_parser("init", help="make a client folder with a commented settings file")
    p.add_argument("client", help="folder for this client, e.g. clients/acme")
    p.add_argument("--books", help="a purchase register export: find its columns and save them")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_init)

    p = sub.add_parser("run", help="reconcile a 2B download against a purchase register")
    p.add_argument("--gstr2b", nargs="+", required=True, help="GSTR-2B .json (preferred) or .xlsx from the portal; "
                   "several files of one period are joined")
    p.add_argument("--books", required=True, help="purchase register, .xlsx or .csv")
    p.add_argument("--client", help="client folder (made by init); its mapping and tolerances are used")
    p.add_argument("--out", help="output folder (default: <client>/out or ./gst2b-out)")
    p.add_argument("--carry", help="last month's workbook from this tool: its 'Only in books' rows are matched again")
    p.add_argument("--yes", action="store_true", help="accept a detected column mapping without asking")
    p.add_argument("--review", action="store_true", help="open the review page when done")
    p.add_argument("--open", action="store_true", help="open the workbook when done")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--host", default="127.0.0.1", help="address for the review page (default 127.0.0.1, this computer only)")
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("review", help="review the probable matches of a run in the browser")
    p.add_argument("run_file", help="the *_run.json written by run or demo")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--host", default="127.0.0.1", help="address for the review page (default 127.0.0.1, this computer only)")
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--eval-report", help="an evaluation JSON to show on the 'Test result' page")
    p.set_defaults(fn=cmd_review)

    p = sub.add_parser("watch", help="run whenever a 2B file and a register appear in <client>/inbox")
    p.add_argument("client")
    p.add_argument("--interval", type=int, default=10, help="seconds between checks")
    p.add_argument("--once", action="store_true", help="check once and stop")
    p.set_defaults(fn=cmd_watch)

    p = sub.add_parser("evaluate", help="measure the matching on generated data with known answers")
    p.add_argument("--out", default="reports")
    p.add_argument("--seed", type=int, default=7)
    p.set_defaults(fn=cmd_evaluate)

    p = sub.add_parser("generate", help="write the generated sample months (November and December) to a folder")
    p.add_argument("--out", default="sample-data")
    p.add_argument("--seed", type=int, default=7)
    p.set_defaults(fn=cmd_generate)

    a = ap.parse_args(argv)
    try:
        return a.fn(a) or 0
    except InputError as e:
        print(f"\ngst2b: {e}", file=sys.stderr)
        return 2
