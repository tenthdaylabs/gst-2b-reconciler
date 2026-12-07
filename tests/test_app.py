"""The browser app's server routes, end to end over HTTP, on a temporary data folder."""
import json
import urllib.error
import urllib.request
from pathlib import Path

import openpyxl
import pytest

from gst2b import client as C
from gst2b.app import Store, serve
from gst2b.cli import main
from gst2b.samples.generate import SAMPLE_GSTIN, generate, generate_december


class App:
    def __init__(self, url):
        self.url = url

    def req(self, path, body=None, raw=None, headers=None, method=None):
        h = {"X-Gst2b": "1", **(headers or {})}
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        if body is not None:
            h["Content-Type"] = "application/json"
        r = urllib.request.Request(self.url + path, data=data, headers=h, method=method or ("POST" if data is not None else "GET"))
        try:
            with urllib.request.urlopen(r, timeout=60) as resp:
                b = resp.read()
                return resp.status, (json.loads(b) if resp.headers.get_content_type() == "application/json" else b)
        except urllib.error.HTTPError as e:
            b = e.read()
            try:
                return e.code, json.loads(b)
            except ValueError:
                return e.code, b

    def upload(self, path):
        p = Path(path)
        code, r = self.req("api/upload", raw=p.read_bytes(), headers={"X-Filename": p.name})
        assert code == 200, r
        return r["token"]


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    d = tmp_path_factory.mktemp("files")
    nov, dec = generate(d), generate_december(d)
    return {"nov": nov, "dec": dec}


@pytest.fixture()
def app(tmp_path):
    store = Store(tmp_path / "data")
    srv, url = serve(store, 0, False, block=False)
    yield App(url), store
    srv.shutdown()
    srv.server_close()


def make_client(a, files, layout="tally", name="Banyan Grove Foods (sample)"):
    tok = a.upload(files["nov"]["books"][layout])
    code, pv = a.req("api/preview-register", {"token": tok})
    cols = dict(pv["preview"]["mapping"])
    if layout == "plain":
        cols["doc_type"] = "Remarks"
    code, r = a.req("api/clients", {"name": name, "gstin": SAMPLE_GSTIN, "token": tok, "mapping": {"columns": cols}})
    assert code == 200, r
    return r["slug"]


def run_month(a, slug, twob, books, carry=True):
    t, b = a.upload(twob), a.upload(books)
    code, chk = a.req(f"api/clients/{slug}/check", {"twob": [t], "register": b})
    assert code == 200 and chk["ok"], chk
    code, r = a.req(f"api/clients/{slug}/months", {"twob": [t], "register": b, "carry": carry})
    assert code == 200, r
    return r["period"], chk


def test_home_is_empty_and_serves_the_page(app):
    a, store = app
    code, r = a.req("api/clients")
    assert code == 200 and r["clients"] == [] and r["data"] == str(store.root)
    code, page = a.req("")
    assert code == 200 and b"GSTR-2B reconciler" in page
    code, js = a.req("static/app.js")
    assert code == 200 and b"Try the sample month" in js


def test_requests_from_elsewhere_are_refused(app):
    a, _ = app
    code, _ = a.req("api/clients", headers={"Host": "evil.example"})
    assert code == 403
    r = urllib.request.Request(a.url + "api/sample", data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(r, timeout=10)
    assert e.value.code == 403


def test_mapping_preview_finds_columns_and_shows_rows(app, files):
    a, _ = app
    tok = a.upload(files["nov"]["books"]["plain"])
    code, r = a.req("api/preview-register", {"token": tok})
    pv = r["preview"]
    assert pv["mapping"]["number"] == "Invoice | No." and pv["missing"] == [] and pv["rows_read"] == 626
    assert len(pv["sample"]) == 5 and "Remarks" in pv["labels"] and pv["sample"]
    assert pv["debit_notes"] == 0
    # one field corrected: the Remarks column says "debit note"
    code, r = a.req("api/preview-register", {"token": tok, "columns": {**pv["mapping"], "doc_type": "Remarks"}})
    assert r["preview"]["debit_notes"] == 6 and r["preview"]["mapping"]["doc_type"] == "Remarks"


def test_mapping_preview_says_what_is_missing(app, tmp_path):
    a, _ = app
    p = tmp_path / "reg.csv"
    p.write_text("Party Name,Bill No,Bill Date,Taxable Amt,IGST Amt\nA,1,01-11-2026,100,18\n")
    code, r = a.req("api/preview-register", {"token": a.upload(p)})
    assert r["preview"]["missing"] == ["gstin"]
    code, r = a.req("api/clients", {"name": "X", "gstin": "27AAPFU0939F1ZV", "token": a.upload(p),
                                    "mapping": {"columns": r["preview"]["mapping"]}})
    assert code == 400 and "supplier GSTIN" in r["error"]


def test_new_client_checks_gstin_and_writes_the_cli_settings_file(app, files):
    a, store = app
    tok = a.upload(files["nov"]["books"]["busy"])
    code, pv = a.req("api/preview-register", {"token": tok})
    cols = pv["preview"]["mapping"]
    code, r = a.req("api/clients", {"name": "Acme", "gstin": "27AAPFU0939F1ZW", "token": tok, "mapping": {"columns": cols}})
    assert code == 400 and "check character" in r["error"]
    code, r = a.req("api/check-gstin", {"gstin": "27aapfu0939f1zv"})
    assert r["problem"] == "" and r["gstin"] == "27AAPFU0939F1ZV"
    code, r = a.req("api/clients", {"name": "Acme", "gstin": SAMPLE_GSTIN, "token": tok,
                                    "mapping": {"columns": {**cols, "taxable": cols["gstin"]}}})
    assert code == 400 and "same column" in r["error"]
    code, r = a.req("api/clients", {"name": "Acme", "gstin": SAMPLE_GSTIN, "token": tok, "mapping": {"columns": cols}})
    assert code == 200
    d = store.root / "clients" / r["slug"]
    data, mapping, tol = C.load(d)
    assert data["client"] == "Acme" and data["gstin"] == SAMPLE_GSTIN and mapping.columns == cols
    code, r2 = a.req("api/clients", {"name": "Acme again", "gstin": SAMPLE_GSTIN, "token": tok, "mapping": {"columns": cols}})
    assert code == 400 and "already a client" in r2["error"]
    # the command line uses the same file
    assert main(["run", "--client", str(d), "--gstr2b", files["nov"]["gstr2b_json"], "--books", files["nov"]["books"]["busy"]]) == 0


def test_month_checks_explain_wrong_files(app, files, tmp_path):
    a, _ = app
    slug = make_client(a, files)
    reg = a.upload(files["nov"]["books"]["tally"])
    # a register in place of the 2B
    code, r = a.req(f"api/clients/{slug}/check", {"twob": [a.upload(files["nov"]["books"]["tally"])], "register": reg})
    assert not r["ok"] and "not understood" in r["problems"][0] and "B2B" in r["problems"][0]
    # a 2B for another GSTIN
    raw = json.loads(Path(files["nov"]["gstr2b_json"]).read_text())
    raw["data"]["gstin"] = "27AAPFU0939F1ZV"
    other = tmp_path / "other.json"
    other.write_text(json.dumps(raw))
    code, r = a.req(f"api/clients/{slug}/check", {"twob": [a.upload(other)], "register": reg})
    assert not r["ok"] and "27AAPFU0939F1ZV" in r["problems"][0] and r["twob"]["period"] == "112026"
    # a register in another layout than the saved columns
    code, r = a.req(f"api/clients/{slug}/check", {"twob": [a.upload(files["nov"]["gstr2b_json"])],
                                                  "register": a.upload(files["nov"]["books"]["busy"])})
    assert not r["ok"] and r["register_error"] and "Header seen" in r["problems"][0]
    code, r = a.req(f"api/clients/{slug}/months", {"twob": [], "register": reg})
    assert code == 400


def test_month_run_summary_equals_workbook_and_review_writes_final(app, files):
    a, store = app
    slug = make_client(a, files)
    period, chk = run_month(a, slug, files["nov"]["gstr2b_json"], files["nov"]["books"]["tally"])
    assert period == "112026" and chk["carry"] is None and chk["twob"]["gstin_ok"]
    code, st = a.req(f"api/clients/{slug}/months/{period}")
    S = st["summary"]
    assert S["ties_out"] and S["books_total"]["count"] == 626 and S["2b_total"]["count"] == 623
    md = store.root / "clients" / slug / "months" / period
    wb = openpyxl.load_workbook(md / f"{st['month']['base']}_draft.xlsx")
    ws = wb["Summary"]
    rows = {ws.cell(r, 1).value: [ws.cell(r, c).value for c in range(2, 8)] for r in range(1, ws.max_row + 1)}
    for b, v in S["buckets"].items():
        assert rows[b] == [v["books"]["count"], v["books"]["taxable"], v["books"]["tax"], v["2b"]["count"], v["2b"]["taxable"], v["2b"]["tax"]]
    fu = wb["Supplier follow-up"]
    assert [fu.cell(r, 6).value for r in range(2, fu.max_row + 1)] == [f["note"] for f in st["followups"]]
    pr = st["buckets"]["Probable"]
    a.req(f"api/clients/{slug}/months/{period}/decide", {"key": pr[0]["key"], "decision": "accepted"})
    a.req(f"api/clients/{slug}/months/{period}/decide", {"key": pr[1]["key"], "decision": "rejected"})
    code, r = a.req(f"api/clients/{slug}/months/{period}/decide", {"key": "nope", "decision": "accepted"})
    assert code == 400
    code, st2 = a.req(f"api/clients/{slug}/months/{period}")
    assert st2["summary"]["buckets"]["Matched"]["books"]["count"] == S["buckets"]["Matched"]["books"]["count"] + 1
    code, done = a.req(f"api/clients/{slug}/months/{period}/finish", {})
    assert done["accepted"] == 1 and done["rejected"] == 1
    code, body = a.req(f"files/{slug}/{period}/{done['workbook_name']}")
    assert code == 200 and body[:2] == b"PK"
    fwb = openpyxl.load_workbook(md / done["workbook_name"])
    rows = {fwb["Summary"].cell(r, 1).value: fwb["Summary"].cell(r, 2).value for r in range(1, 30)}
    assert rows["Matched"] == st2["summary"]["buckets"]["Matched"]["books"]["count"]
    code, _ = a.req(f"files/{slug}/{period}/..%2Fmonth.json")
    assert code == 404
    # history
    code, c = a.req(f"api/clients/{slug}")
    m = c["months"][0]
    assert m["decided"] == 2 and m["to_review"] == len(pr) - 2 and m["finals"] == [done["workbook_name"]]
    # reopened from disk after a restart: same state, decisions kept
    store.sessions.clear()
    code, st3 = a.req(f"api/clients/{slug}/months/{period}")
    assert st3["summary"] == st2["summary"] and st3["final_name"] == done["workbook_name"]


def test_carry_forward_from_last_month(app, files):
    a, store = app
    slug = make_client(a, files)
    run_month(a, slug, files["nov"]["gstr2b_json"], files["nov"]["books"]["tally"])
    period, chk = run_month(a, slug, files["dec"]["gstr2b_json"], files["dec"]["books"]["tally"])
    assert period == "122026" and chk["carry"]["from"] == "112026" and len(chk["carry"]["documents"]) == 19
    code, st = a.req(f"api/clients/{slug}/months/{period}")
    carried_matched = [p for p in st["buckets"]["Matched"] if p["books"]["carried"]]
    assert len(carried_matched) == 15                    # the late filers show up in December's 2B
    assert all(x["doc"]["carried"] for x in st["buckets"]["Only in books"] if x["doc"]["number"].startswith("R"))
    assert st["month"]["carry_used"] and st["month"]["carried"] == 19
    assert (store.root / "clients" / slug / "months" / period / "inputs" / "carried_from_112026.xlsx").exists()


def test_carry_forward_can_be_switched_off_and_a_month_rerun(app, files):
    a, store = app
    slug = make_client(a, files)
    run_month(a, slug, files["nov"]["gstr2b_json"], files["nov"]["books"]["tally"])
    period, _ = run_month(a, slug, files["dec"]["gstr2b_json"], files["dec"]["books"]["tally"], carry=False)
    code, st = a.req(f"api/clients/{slug}/months/{period}")
    assert not st["month"]["carry_used"] and st["summary"]["books_total"]["count"] == 160
    period, chk = run_month(a, slug, files["dec"]["gstr2b_json"], files["dec"]["books"]["tally"])
    assert chk["twob"].get("already_done")
    kept = [p.name for p in (store.root / "clients" / slug / "months").iterdir()]
    assert any(n.startswith("122026-replaced-") for n in kept)


def test_try_the_sample_month(app):
    a, _ = app
    code, r = a.req("api/sample", {})
    assert code == 200 and r["period"] == "112026"
    code, c = a.req("api/clients")
    assert c["clients"][0]["sample"] and c["clients"][0]["months"][0]["probable"] == 140
    code, r2 = a.req("api/sample", {})
    assert r2["slug"] == r["slug"]                       # opens the same one, does not make a second


def test_columns_page_saves_a_corrected_mapping(app, files):
    a, store = app
    slug = make_client(a, files, layout="busy")
    code, cur = a.req(f"api/clients/{slug}/columns")
    assert cur["preview"]["rows_read"] == 626
    tok = a.upload(files["nov"]["books"]["plain"])
    code, pv = a.req("api/preview-register", {"token": tok})
    code, r = a.req(f"api/clients/{slug}/columns", {"token": tok, "mapping": {"columns": {**pv["preview"]["mapping"], "doc_type": "Remarks"}}})
    assert code == 200
    data, mapping, _ = C.load(store.root / "clients" / slug)
    assert mapping.columns["doc_type"] == "Remarks" and data["client"] == "Banyan Grove Foods (sample)"
