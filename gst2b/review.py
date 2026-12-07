"""A small local web page to review the Probable matches. Listens on 127.0.0.1 only; nothing leaves the machine.

Only the Python standard library is used for the server.
"""
from __future__ import annotations

import json
import mimetypes
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .match import BUCKETS, MISMATCH, ONLY_2B, ONLY_BOOKS, PROBABLE, Result, apply_decisions
from .normalize import money
from .report import followups, period_words, summary, write_audit, write_workbook

STATIC = Path(__file__).parent / "static"


def _doc(d) -> dict:
    r = d.as_row()
    r["taxable_text"] = money(d.taxable)
    r["carried"] = d.section == "carried"
    for h in ("igst", "cgst", "sgst", "cess", "tax"):
        r[h + "_text"] = money(r[h])
    return r


def _differs(p) -> list[str]:
    b, s = p.books, p.twob
    out = []
    if b.gstin != s.gstin:
        out.append("gstin")
    if b.number.strip().upper() != s.number.strip().upper():
        out.append("number")
    if b.date != s.date:
        out.append("date")
    ex = 0.005
    for f in ("taxable", "igst", "cgst", "sgst", "cess"):
        if abs(getattr(b, f) - getattr(s, f)) > ex:
            out.append(f)
    if abs(b.tax - s.tax) > ex:
        out.append("tax")
    return out


class Session:
    def __init__(self, res: Result, meta: dict, out_dir: Path, base_name: str, eval_report: dict | None = None):
        self.res, self.meta, self.out_dir, self.base = res, meta, Path(out_dir), base_name
        self.decisions: dict[str, str] = {}
        self.eval_report = eval_report
        self.final_path: Path | None = None
        self.lock = threading.Lock()
        f = self.out_dir / f"{base_name}_decisions.json"
        if f.exists():
            try:
                self.decisions = json.loads(f.read_text(encoding="utf-8")).get("decisions", {})
            except (ValueError, OSError):
                self.decisions = {}

    def _save(self):
        f = self.out_dir / f"{self.base}_decisions.json"
        f.write_text(json.dumps({"decisions": self.decisions, "log": self.meta.get("decision_log", [])}, indent=1), encoding="utf-8")

    def state(self) -> dict:
        res = self.res
        for p in res.pairs:
            p.decision = self.decisions.get(f"{p.books.id}|{p.twob.id}", "")
        # totals as the final workbook will have them: ticked pairs count as Matched, rejected ones go back to the
        # two "only" lists. The Probable list below still shows every suggestion so a decision can be undone.
        final = apply_decisions(res, self.decisions)
        S = summary(final)
        pairs = {}
        for b in BUCKETS:
            if b in (ONLY_BOOKS, ONLY_2B):
                items = final.only_books if b == ONLY_BOOKS else final.only_2b
                pairs[b] = [{"doc": _doc(d), "why": why} for d, why in items]
            else:
                pairs[b] = [{"key": f"{p.books.id}|{p.twob.id}", "kind": p.kind, "score": p.score, "reasons": p.reasons,
                             "books": _doc(p.books), "twob": _doc(p.twob), "differs": _differs(p), "decision": p.decision,
                             "section": p.twob.section.upper(), "original_number": p.twob.original_number}
                            for p in res.bucket(b)]
        return {"meta": {**{k: v for k, v in self.meta.items() if k != "decision_log"},
                         "period_words": period_words(self.meta.get("period", ""))},
                "summary": S, "buckets": pairs, "final_path": str(self.final_path) if self.final_path else "",
                "has_eval": bool(self.eval_report), "followups": followups(final, self.meta),
                "decided": len(self.decisions)}

    def decide(self, key: str, decision: str) -> dict:
        with self.lock:
            valid = {f"{p.books.id}|{p.twob.id}" for p in self.res.bucket(PROBABLE)}
            if key not in valid:
                raise ValueError("unknown pair")
            if decision in ("accepted", "rejected"):
                self.decisions[key] = decision
            elif decision == "undo":
                self.decisions.pop(key, None)
            else:
                raise ValueError("decision must be accepted, rejected or undo")
            self.meta.setdefault("decision_log", []).append(
                {"pair": key, "decision": decision, "at": datetime.now().isoformat(timespec="seconds")})
            self._save()
        return {"ok": True}

    def finish(self) -> dict:
        with self.lock:
            final = apply_decisions(self.res, self.decisions)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            path = self.out_dir / f"{self.base}_final_{stamp}.xlsx"
            write_workbook(path, final, self.meta, final=True)
            audit = write_audit(self.out_dir / f"{self.base}_final_{stamp}_audit.json", final, self.meta, self.decisions)
            self.final_path = path
            open_left = sum(1 for p in final.bucket(PROBABLE) if not p.decision)
            return {"workbook": str(path), "audit": str(audit), "not_reviewed": open_left,
                    "accepted": sum(1 for v in self.decisions.values() if v == "accepted"),
                    "rejected": sum(1 for v in self.decisions.values() if v == "rejected")}


def make_handler(session: Session):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, default=str).encode(), "application/json")

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in ("/", "/index.html"):
                return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
            if path == "/api/state":
                return self._json(session.state())
            if path == "/api/eval":
                return self._json(session.eval_report or {})
            if path.startswith("/static/"):
                f = (STATIC / path[len("/static/"):]).resolve()
                if STATIC.resolve() in f.parents and f.is_file():
                    ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                    if f.suffix == ".woff2":
                        ctype = "font/woff2"
                    return self._send(200, f.read_bytes(), ctype)
            self._send(404, b"not found", "text/plain")

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self._json({"error": "bad JSON"}, 400)
            try:
                if self.path == "/api/decide":
                    return self._json(session.decide(str(body.get("key", "")), str(body.get("decision", ""))))
                if self.path == "/api/finish":
                    return self._json(session.finish())
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            self._json({"error": "not found"}, 404)

    return H


def serve(session: Session, port: int = 8765, open_browser: bool = True, block: bool = True, host: str = "127.0.0.1"):
    srv = ThreadingHTTPServer((host, port), make_handler(session))
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    if not block:
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        return srv, url
    print(f"Review page: {url}  (Ctrl+C to stop)")
    if open_browser:
        try:
            import webbrowser
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        srv.server_close()
    return srv, url
