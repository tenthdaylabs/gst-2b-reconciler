import json
import urllib.request

from gst2b.cli import do_run
from gst2b.review import Session, serve


def call(url, data=None):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json"}, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def test_review_flow(tmp_path, sample):
    r = do_run([sample["gstr2b_json"]], sample["books"]["tally"], None, str(tmp_path), None, True, sample=True, quiet=True)
    s = Session(r["result"], r["meta"], r["out"], r["base"])
    srv, url = serve(s, 0, False, block=False)
    try:
        st = call(url + "api/state")
        assert st["summary"]["ties_out"]
        pr = st["buckets"]["Probable"]
        assert pr and all(p["reasons"] for p in pr)
        call(url + "api/decide", {"key": pr[0]["key"], "decision": "accepted"})
        call(url + "api/decide", {"key": pr[1]["key"], "decision": "rejected"})
        done = call(url + "api/finish", {})
        assert done["accepted"] == 1 and done["rejected"] == 1
        import openpyxl
        wb = openpyxl.load_workbook(done["workbook"])
        vals = [c.value for c in wb["Matched"]["A"]]
        assert "Ticked: same document" in vals
        assert "Final" in str(wb["Summary"]["B9"].value) or any("Final" in str(c.value) for c in wb["Summary"]["B"])
        assert (tmp_path / f"{r['base']}_decisions.json").exists()
    finally:
        srv.shutdown()
        srv.server_close()


def test_review_listens_on_localhost_only(tmp_path, sample):
    r = do_run([sample["gstr2b_json"]], sample["books"]["tally"], None, str(tmp_path), None, True, quiet=True)
    srv, url = serve(Session(r["result"], r["meta"], r["out"], r["base"]), 0, False, block=False)
    try:
        assert srv.server_address[0] == "127.0.0.1"
    finally:
        srv.shutdown()
        srv.server_close()
