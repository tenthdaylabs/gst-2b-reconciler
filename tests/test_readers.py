import json
from pathlib import Path

import openpyxl
import pytest

from gst2b import books as B
from gst2b import reader_2b
from gst2b.model import CRN, DBN, InputError


def test_2b_json_reads_every_section(sample):
    t = reader_2b.read([sample["gstr2b_json"]])
    assert t.gstin.startswith("36") and t.period == "112026"
    assert len(t.docs) == sample["twob_docs"]
    secs = {d.section for d in t.docs}
    assert secs == {"b2b", "b2ba", "cdnr"}
    assert any(d.doc_type == CRN for d in t.docs) and any(d.doc_type == DBN for d in t.docs)
    amend = [d for d in t.docs if d.section == "b2ba"]
    assert amend and all(d.original_number for d in amend)


def test_2b_excel_gives_the_same_documents_as_json(sample):
    j = reader_2b.read([sample["gstr2b_json"]])
    x = reader_2b.read([sample["gstr2b_xlsx"]])
    assert x.gstin == j.gstin and x.period == j.period
    key = lambda d: (d.gstin, d.number, d.doc_type, d.date, d.taxable, d.igst, d.cgst, d.sgst, d.section)  # noqa: E731
    assert sorted(map(key, x.docs)) == sorted(map(key, j.docs))


def test_2b_json_without_data_wrapper(tmp_path, sample):
    raw = json.loads(Path(sample["gstr2b_json"]).read_text())
    p = tmp_path / "bare.json"
    p.write_text(json.dumps(raw["data"]))
    assert len(reader_2b.read([p]).docs) == sample["twob_docs"]


def test_2b_split_files_are_joined(tmp_path, sample):
    raw = json.loads(Path(sample["gstr2b_json"]).read_text())
    b2b = raw["data"]["docdata"]["b2b"]
    a, b = json.loads(json.dumps(raw)), json.loads(json.dumps(raw))
    a["data"]["docdata"] = {"b2b": b2b[:10]}
    b["data"]["docdata"] = {"b2b": b2b[10:]}
    (tmp_path / "1.json").write_text(json.dumps(a))
    (tmp_path / "2.json").write_text(json.dumps(b))
    t = reader_2b.read([tmp_path / "1.json", tmp_path / "2.json"])
    assert len(t.docs) == sum(len(s["inv"]) for s in b2b)


def test_2b_json_unknown_layout_fails_loudly(tmp_path):
    p = tmp_path / "x.json"
    p.write_text(json.dumps({"gstin": "x", "fp": "112026", "b2b": []}))
    with pytest.raises(InputError) as e:
        reader_2b.read([p])
    assert "docdata" in str(e.value) and "GSTR-2A" in str(e.value)


def test_2b_json_missing_number_names_the_keys(tmp_path, sample):
    raw = json.loads(Path(sample["gstr2b_json"]).read_text())
    del raw["data"]["docdata"]["b2b"][0]["inv"][0]["inum"]
    p = tmp_path / "x.json"
    p.write_text(json.dumps(raw))
    with pytest.raises(InputError) as e:
        reader_2b.read([p])
    assert "'inum'" in str(e.value) and "Keys seen" in str(e.value)


def test_2b_excel_with_a_renamed_column_fails_loudly(tmp_path, sample):
    wb = openpyxl.load_workbook(sample["gstr2b_xlsx"])
    wb["B2B"]["I5"] = "Value before tax"
    p = tmp_path / "x.xlsx"
    wb.save(p)
    with pytest.raises(InputError) as e:
        reader_2b.read([p])
    assert "taxable value" in str(e.value) and "Header seen" in str(e.value)


def test_2b_excel_that_is_not_2b(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.title = "Sheet1"
    p = tmp_path / "x.xlsx"
    wb.save(p)
    with pytest.raises(InputError) as e:
        reader_2b.read([p])
    assert "Sheets seen: Sheet1" in str(e.value)


@pytest.mark.parametrize("layout", ["tally", "busy", "plain"])
def test_register_layouts_are_detected(sample, layout):
    m, missing, t = B.suggest_mapping(Path(sample["books"][layout]))
    assert not missing
    bk = B.read(sample["books"][layout])
    assert len(bk.docs) == sample["books_rows"]
    assert all(d.taxable >= 0 for d in bk.docs)


def test_plain_layout_negative_amounts_become_credit_notes(sample):
    bk = B.read(sample["books"]["plain"])
    assert sum(1 for d in bk.docs if d.doc_type == CRN) == 15


def test_register_without_needed_columns_says_what_it_saw(tmp_path):
    p = tmp_path / "r.csv"
    p.write_text("Party,Bill No,Bill Date,Amount\nA,1,01-11-2026,100\n")
    with pytest.raises(InputError) as e:
        B.read(p)
    msg = str(e.value)
    assert "Could not find a header row" in msg or "could not find column" in msg


def test_register_missing_gstin_column(tmp_path):
    p = tmp_path / "r.csv"
    p.write_text("Party Name,Bill No,Bill Date,Taxable Amt,IGST Amt\nA,1,01-11-2026,100,18\n")
    with pytest.raises(InputError) as e:
        B.read(p)
    assert "supplier GSTIN" in str(e.value) and "Header seen" in str(e.value)


def test_saved_mapping_that_no_longer_fits(tmp_path, sample):
    m = B.Mapping(columns={"gstin": "GSTIN", "number": "Invoice Ref", "date": "Party Bill Date", "taxable": "Taxable Amt",
                           "igst": "IGST Amt"})
    with pytest.raises(InputError) as e:
        B.read(sample["books"]["busy"], m)
    assert "Invoice Ref" in str(e.value)


def test_old_xls_is_refused_with_advice(tmp_path):
    p = tmp_path / "r.xls"
    p.write_bytes(b"\xd0\xcf")
    with pytest.raises(InputError) as e:
        B.read(p)
    assert ".xlsx" in str(e.value)


def test_rows_without_gstin_are_left_out_and_listed(tmp_path):
    p = tmp_path / "r.csv"
    p.write_text("GSTIN,Party Bill No,Party Bill Date,Taxable Amt,IGST Amt\n"
                 "27AAPFU0939F1ZV,A1,01-11-2026,100,18\n,CASH-1,02-11-2026,50,9\nGrand Total,,,150,27\n")
    bk = B.read(p)
    assert len(bk.docs) == 1 and len(bk.skipped_rows) == 1


def test_2b_with_gstr1_style_line_items_is_refused_with_a_hint(tmp_path):
    p = tmp_path / "x.json"
    p.write_text(json.dumps({"data": {"gstin": "27AAPFU0939F1ZV", "rtnprd": "112026", "docdata": {"b2b": [
        {"ctin": "29AAGCB7383J1Z4", "inv": [{"inum": "A1", "dt": "01-11-2026", "itms": [{"itm_det": {"txval": 1}}]}]}]}}}))
    with pytest.raises(InputError) as e:
        reader_2b.read([p])
    assert "itm_det" in str(e.value) and "GSTR-2A" in str(e.value)
