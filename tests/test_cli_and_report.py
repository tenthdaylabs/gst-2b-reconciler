import json
from pathlib import Path

import openpyxl

from gst2b.cli import main
from gst2b.evaluate import evaluate
from gst2b.report import file_sha


def test_demo_runs_and_totals_tie_out(tmp_path, capsys):
    assert main(["demo", "--dir", str(tmp_path / "d"), "--no-open"]) == 0
    out = capsys.readouterr().out
    assert "Totals tie out" in out and "SAMPLE DATA" in out
    wb = openpyxl.load_workbook(next((tmp_path / "d" / "out").glob("*_draft.xlsx")))
    assert wb.sheetnames == ["Summary", "Matched", "Probable", "Mismatch", "Only in books", "Only in 2B", "Supplier follow-up"]
    text = " ".join(str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value)
    assert "eligible" not in text.lower()
    assert "sends nothing" in text


def test_run_does_not_change_inputs_and_saves_mapping(tmp_path, sample):
    before = {p: file_sha(p) for p in [sample["gstr2b_json"], sample["books"]["busy"]]}
    rc = main(["run", "--gstr2b", sample["gstr2b_json"], "--books", sample["books"]["busy"], "--client", str(tmp_path / "acme"), "--yes"])
    assert rc == 0
    assert {p: file_sha(p) for p in before} == before
    y = (tmp_path / "acme" / "gst2b.yaml").read_text()
    assert "Party Bill No" in y and "tolerances:" in y
    # second month: one command, mapping read from the file
    assert main(["run", "--gstr2b", sample["gstr2b_json"], "--books", sample["books"]["busy"], "--client", str(tmp_path / "acme")]) == 0
    audit = json.loads(next((tmp_path / "acme" / "out").glob("*_audit.json")).read_text())
    assert audit["summary"]["ties_out"] and audit["meta"]["inputs_sha256"]


def test_init_with_books_writes_commented_yaml(tmp_path, sample, capsys):
    assert main(["init", str(tmp_path / "c"), "--books", sample["books"]["plain"]]) == 0
    y = (tmp_path / "c" / "gst2b.yaml").read_text()
    assert "Invoice | No." in y and "# supplier GSTIN" in y
    assert (tmp_path / "c" / "inbox").is_dir()


def test_bad_register_gives_exit_2_and_a_message(tmp_path, sample, capsys):
    p = tmp_path / "r.csv"
    p.write_text("Party,Amount\nA,1\n")
    assert main(["run", "--gstr2b", sample["gstr2b_json"], "--books", str(p), "--yes"]) == 2
    assert "header row" in capsys.readouterr().err


def test_watch_once(tmp_path, sample):
    import shutil
    c = tmp_path / "c"
    main(["init", str(c), "--books", sample["books"]["tally"]])
    shutil.copy(sample["gstr2b_json"], c / "inbox")
    shutil.copy(sample["books"]["tally"], c / "inbox")
    assert main(["watch", str(c), "--once"]) == 0
    assert list((c / "out").glob("*_draft.xlsx"))


def test_carry_forward_closes_last_months_items(tmp_path, sample):
    main(["run", "--gstr2b", sample["gstr2b_json"], "--books", sample["books"]["tally"], "--out", str(tmp_path / "m1"), "--yes"])
    prev = next((tmp_path / "m1").glob("*_draft.xlsx"))
    assert main(["run", "--gstr2b", sample["gstr2b_json"], "--books", sample["books"]["tally"], "--out", str(tmp_path / "m2"),
                 "--yes", "--carry", str(prev)]) == 0
    audit = json.loads(next((tmp_path / "m2").glob("*_audit.json")).read_text())
    assert audit["meta"]["carry_file"] == prev.name


def test_evaluation_numbers(tmp_path):
    rep = evaluate(tmp_path, quiet=True)
    h = rep["headline"]
    assert h["matched_wrong"] == 0
    assert h["precision"] >= 0.99 and h["recall"] >= 0.98
    assert rep["runs"]["tally+json"]["per_fault"]["hard"]["caught"] == 0   # the known miss stays visible
    assert Path(rep["files"][0]).exists()
