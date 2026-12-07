"""The whole monthly job in a local web page: clients, column mapping, new month, review, final workbook, history.

    gst2b app [--data FOLDER] [--port 8765]

Everything is stored under the data folder (default: gst2b-data in your home folder):

    clients/<client>/gst2b.yaml                  the same settings file the command line uses
    clients/<client>/register_sample.<ext>       the register the columns were set from
    clients/<client>/months/<MMYYYY>/inputs/     copies of the files used for that month
    clients/<client>/months/<MMYYYY>/            draft and final workbooks, audit log, decisions, month.json
    uploads/                                     files dropped in the page, before they are used

The server listens on 127.0.0.1 only, makes no outside calls, and sends nothing anywhere.
"""
from __future__ import annotations

import json
import mimetypes
import re
import secrets
import shutil
import threading
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

import yaml

from . import __version__
from . import books as B
from . import client as C
from . import gstin as G
from . import reader_2b
from .match import PROBABLE
from .model import InputError
from .report import period_words
from .review import Session

STATIC = Path(__file__).parent / "static"
MAX_UPLOAD = 60 * 1024 * 1024
SAMPLE_SLUG = "sample-company"
SAMPLE_NAME = "Sample company (invented)"


def default_data_dir() -> Path:
    return Path.home() / "gst2b-data"


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:48] or "client"


def period_key(p: str) -> tuple[int, int]:
    try:
        return int(p[2:]), int(p[:2])
    except (ValueError, IndexError):
        return (0, 0)


def safe_name(name: str) -> str:
    name = Path(name.replace("\\", "/")).name
    name = re.sub(r"[^A-Za-z0-9._ ()-]+", "_", name).strip(" .")
    return name or "file"


class AppError(Exception):
    """A message for the person, shown on the page as it is."""

    def __init__(self, msg: str, code: int = 400, **extra):
        super().__init__(msg)
        self.code, self.extra = code, extra


class Store:
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        (self.root / "clients").mkdir(parents=True, exist_ok=True)
        (self.root / "uploads").mkdir(parents=True, exist_ok=True)
        self.sessions: dict[tuple[str, str], Session] = {}
        self.lock = threading.RLock()

    # ------------------------------------------------------------ uploads
    def save_upload(self, filename: str, data: bytes) -> dict:
        if not data:
            raise AppError("The file is empty.")
        token = secrets.token_hex(8)
        d = self.root / "uploads" / token
        d.mkdir(parents=True)
        p = d / safe_name(filename)
        p.write_bytes(data)
        return {"token": token, "name": p.name, "size": len(data)}

    def upload_path(self, token: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{16}", token or ""):
            raise AppError("Unknown file. Please drop it again.")
        d = self.root / "uploads" / token
        files = [p for p in d.iterdir()] if d.is_dir() else []
        if not files:
            raise AppError("That file is no longer here. Please drop it again.")
        return files[0]

    # ------------------------------------------------------------ clients
    def client_dir(self, slug: str) -> Path:
        if not re.fullmatch(r"[a-z0-9-]{1,48}", slug or ""):
            raise AppError("Unknown client.", 404)
        d = self.root / "clients" / slug
        if not (d / C.FILE).exists():
            raise AppError("Unknown client.", 404)
        return d

    def client_info(self, slug: str) -> dict:
        d = self.client_dir(slug)
        data, mapping, tol = C.load(d)
        months = [self.month_info(slug, m.name) for m in sorted((d / "months").glob("*"), key=lambda p: period_key(p.name))
                  if (m / "month.json").exists()] if (d / "months").exists() else []
        sample_reg = next(iter(sorted(d.glob("register_sample.*"))), None)
        return {"slug": slug, "name": data.get("client") or slug, "gstin": data.get("gstin") or "",
                "sample": (data.get("gstin") or "") == _sample_gstin(), "mapping": mapping.to_dict() if mapping else None,
                "tolerances": tol, "months": months, "to_review": sum(m["to_review"] for m in months),
                "register_sample": sample_reg.name if sample_reg else "", "folder": str(d)}

    def clients(self) -> list[dict]:
        out = []
        for d in sorted((self.root / "clients").iterdir()):
            if (d / C.FILE).exists():
                try:
                    out.append(self.client_info(d.name))
                except (InputError, AppError) as e:
                    out.append({"slug": d.name, "name": d.name, "error": str(e), "months": [], "to_review": 0})
        out.sort(key=lambda c: (c.get("sample", False), c["name"].lower()))
        return out

    def create_client(self, name: str, gstin: str, token: str, mapping: dict, sample_ok: bool = False) -> dict:
        name = (name or "").strip()
        if not name:
            raise AppError("Please type the client's name.")
        g = G.clean(gstin)
        why = G.problem(g)
        if why:
            raise AppError(f"GSTIN {g or '(empty)'}: {why}. Please check it against the registration certificate.")
        for c in self.clients():
            if c.get("gstin") == g:
                raise AppError(f"There is already a client with GSTIN {g}: {c['name']}. Open it from the client list.")
        slug = base = slugify(name)
        n = 2
        while (self.root / "clients" / slug).exists():
            slug = f"{base}-{n}"
            n += 1
        reg = self.upload_path(token)
        m = self._mapping_from(mapping)
        bk = self._check_register(reg, m)
        d = self.root / "clients" / slug
        d.mkdir(parents=True)
        (d / "months").mkdir()
        shutil.copy2(reg, d / f"register_sample{reg.suffix.lower()}")
        C.save_mapping(d, m, None, date.today().isoformat(), name=name, gstin=g)
        return {"slug": slug, "rows_read": len(bk.docs)}

    def save_columns(self, slug: str, token: str | None, mapping: dict) -> dict:
        d = self.client_dir(slug)
        reg = self.upload_path(token) if token else next(iter(sorted(d.glob("register_sample.*"))), None)
        if reg is None:
            raise AppError("Drop a purchase register first, so the columns can be checked.")
        m = self._mapping_from(mapping)
        bk = self._check_register(reg, m)
        _, _, tol = C.load(d)
        if token:
            for old in d.glob("register_sample.*"):
                old.unlink()
            shutil.copy2(reg, d / f"register_sample{reg.suffix.lower()}")
        C.save_mapping(d, m, tol, date.today().isoformat())
        return {"slug": slug, "rows_read": len(bk.docs)}

    @staticmethod
    def _mapping_from(d: dict) -> B.Mapping:
        if not isinstance(d, dict):
            raise AppError("No column choices were sent.")
        cols = {k: v for k, v in (d.get("columns") or {}).items() if v}
        missing = [B.FIELD_WORDS[f] for f in B.REQUIRED if f not in cols]
        if not any(f in cols for f in B.TAX_FIELDS):
            missing.append("at least one of IGST, CGST, SGST")
        if missing:
            raise AppError("Please choose a column for: " + ", ".join(missing) + ".")
        used = [v for v in cols.values()]
        dup = sorted({v for v in used if used.count(v) > 1})
        if dup:
            raise AppError("The same column is chosen for two fields: " + ", ".join(dup) + ". Each column can be used once.")
        try:
            return B.Mapping.from_dict({"columns": cols, "sheet": d.get("sheet"), "date_order": d.get("date_order") or "day-first"})
        except InputError as e:
            raise AppError(str(e)) from None

    @staticmethod
    def _check_register(path: Path, m: B.Mapping):
        try:
            return B.read(path, m)
        except InputError as e:
            raise AppError(f"The register could not be read with these columns. {e}") from None

    # ------------------------------------------------------------ months
    def months_dir(self, slug: str) -> Path:
        d = self.client_dir(slug) / "months"
        d.mkdir(exist_ok=True)
        return d

    def month_dir(self, slug: str, period: str) -> Path:
        if not re.fullmatch(r"\d{6}", period or ""):
            raise AppError("Unknown month.", 404)
        d = self.months_dir(slug) / period
        if not (d / "month.json").exists():
            raise AppError("Unknown month.", 404)
        return d

    def month_info(self, slug: str, period: str) -> dict:
        d = self.root / "clients" / slug / "months" / period
        info = json.loads((d / "month.json").read_text(encoding="utf-8"))
        dec_file = d / f"{info['base']}_decisions.json"
        decided = 0
        if dec_file.exists():
            try:
                decided = len(json.loads(dec_file.read_text(encoding="utf-8")).get("decisions", {}))
            except ValueError:
                decided = 0
        info["decided"] = decided
        info["to_review"] = max(0, info["probable"] - decided)
        info["files"] = sorted(p.name for p in d.iterdir() if p.is_file() and p.suffix in (".xlsx", ".json") and
                               p.name != "month.json")
        info["finals"] = sorted((p.name for p in d.glob(f"{info['base']}_final_*.xlsx")), reverse=True)
        info["period_words"] = period_words(period)
        return info

    def previous_month(self, slug: str, period: str) -> dict | None:
        before = [m for m in self.client_info(slug)["months"] if period_key(m["period"]) < period_key(period)]
        return before[-1] if before else None

    def carry_source(self, slug: str, period: str) -> tuple[dict | None, Path | None, list[dict]]:
        prev = self.previous_month(slug, period)
        if not prev:
            return None, None, []
        d = self.root / "clients" / slug / "months" / prev["period"]
        wb = d / prev["finals"][0] if prev["finals"] else d / f"{prev['base']}_draft.xlsx"
        if not wb.exists():
            return prev, None, []
        from .cli import read_carry
        try:
            docs = read_carry(wb, 1)
        except InputError:
            return prev, None, []
        return prev, wb, [{"number": x.number, "supplier": x.supplier, "gstin": x.gstin, "date": x.date.strftime("%d-%m-%Y")
                           if x.date else "", "taxable": x.taxable, "tax": x.tax} for x in docs]

    def check_month(self, slug: str, twob_tokens: list[str], register_token: str | None) -> dict:
        info = self.client_info(slug)
        out: dict = {"twob": None, "register": None, "carry": None, "problems": [], "notes": []}
        if not twob_tokens:
            out["problems"].append("Drop the GSTR-2B file for the month (the .json from the portal, or its Excel).")
        else:
            paths = [self.upload_path(t) for t in twob_tokens]
            try:
                t = reader_2b.read(paths)
            except InputError as e:
                out["problems"].append(f"The GSTR-2B file was not understood. {e}")
                t = None
            if t:
                secs: dict = {}
                for doc in t.docs:
                    secs[doc.section.upper()] = secs.get(doc.section.upper(), 0) + 1
                out["twob"] = {"gstin": t.gstin, "period": t.period, "period_words": period_words(t.period),
                               "documents": len(t.docs), "sections": secs, "skipped": t.skipped, "rejected": t.rejected,
                               "files": t.files, "gstin_ok": t.gstin == info["gstin"]}
                if not t.gstin:
                    out["problems"].append("The GSTR-2B file does not say which GSTIN it is for.")
                elif t.gstin != info["gstin"]:
                    out["problems"].append(f"This GSTR-2B is for GSTIN {t.gstin}, but {info['name']} has GSTIN "
                                           f"{info['gstin']}. Check that you picked this client's file.")
                if not re.fullmatch(r"\d{6}", t.period or ""):
                    out["problems"].append("The GSTR-2B file does not say which month it is for (rtnprd).")
                else:
                    if any(m["period"] == t.period for m in info["months"]):
                        out["notes"].append(f"{period_words(t.period)} is already done for this client. Running again "
                                            f"keeps the earlier run in a folder next to it and starts the month fresh.")
                        out["twob"]["already_done"] = True
                    prev, wb, docs = self.carry_source(slug, t.period)
                    if prev:
                        out["carry"] = {"from": prev["period"], "from_words": period_words(prev["period"]),
                                        "workbook": wb.name if wb else "", "documents": docs,
                                        "tax": round(sum(x["tax"] for x in docs), 2)}
                if not t.docs:
                    out["notes"].append("This 2B has no B2B invoices or credit/debit notes to match. Every row of the "
                                        "register will be Only in books.")
                if t.skipped:
                    out["notes"].append("Counted but not matched in this version: " +
                                        ", ".join(f"{k.upper()} {v}" for k, v in sorted(t.skipped.items())) + ".")
        if not register_token:
            out["problems"].append("Drop the purchase register for the same month.")
        elif info["mapping"] is None:
            out["problems"].append("This client has no columns set yet. Open Columns first.")
        else:
            path = self.upload_path(register_token)
            m = B.Mapping.from_dict(info["mapping"])
            try:
                bk = B.read(path, m)
                dates = [x.date for x in bk.docs if x.date]
                out["register"] = {"file": path.name, "rows": len(bk.docs), "left_out": bk.skipped_rows,
                                   "first_date": min(dates).strftime("%d-%m-%Y") if dates else "",
                                   "last_date": max(dates).strftime("%d-%m-%Y") if dates else ""}
            except InputError as e:
                out["problems"].append(f"The purchase register could not be read with this client's columns. {e}")
                out["register_error"] = True
        out["ok"] = not out["problems"]
        return out

    def run_month(self, slug: str, twob_tokens: list[str], register_token: str, use_carry: bool = True) -> dict:
        from .cli import do_run

        with self.lock:
            chk = self.check_month(slug, twob_tokens, register_token)
            if not chk["ok"]:
                raise AppError(" ".join(chk["problems"]))
            period = chk["twob"]["period"]
            cdir = self.client_dir(slug)
            md = self.months_dir(slug) / period
            if md.exists():
                md.rename(md.with_name(f"{period}-replaced-{datetime.now():%Y%m%d-%H%M%S}"))
                self.sessions.pop((slug, period), None)
            inputs = md / "inputs"
            inputs.mkdir(parents=True)
            twob_paths = []
            for t in twob_tokens:
                src = self.upload_path(t)
                dst = inputs / src.name
                shutil.copy2(src, dst)
                twob_paths.append(str(dst))
            reg_src = self.upload_path(register_token)
            reg = inputs / ("register_" + reg_src.name)
            shutil.copy2(reg_src, reg)
            carry = None
            if use_carry and chk["carry"] and chk["carry"]["workbook"]:
                prev = self.months_dir(slug) / chk["carry"]["from"] / chk["carry"]["workbook"]
                carry = inputs / f"carried_from_{chk['carry']['from']}.xlsx"
                shutil.copy2(prev, carry)
            info = self.client_info(slug)
            try:
                r = do_run(twob_paths, str(reg), str(cdir), str(md), str(carry) if carry else None, True,
                           sample=info["sample"], quiet=True)
            except InputError as e:
                raise AppError(str(e)) from None
            S = r["summary"]
            month = {"period": period, "base": r["base"], "run_at": r["meta"]["run_at"], "seconds": round(r["seconds"], 2),
                     "probable": len(r["result"].bucket(PROBABLE)), "carried": sum(1 for d in r["result"].pairs if
                                                                                    d.books.section == "carried") +
                     sum(1 for d, _ in r["result"].only_books if d.section == "carried"),
                     "carry_used": bool(carry), "carried_from": chk["carry"]["from"] if carry else "",
                     "counts": {k: {"books": v["books"]["count"], "2b": v["2b"]["count"]} for k, v in S["buckets"].items()},
                     "books_tax": S["books_total"]["tax"], "twob_tax": S["2b_total"]["tax"], "ties_out": S["ties_out"],
                     "twob_files": [Path(p).name for p in twob_paths], "register_file": reg.name}
            (md / "month.json").write_text(json.dumps(month, indent=1), encoding="utf-8")
            return {"slug": slug, "period": period}

    def session(self, slug: str, period: str) -> Session:
        from .cli import do_run

        with self.lock:
            key = (slug, period)
            if key in self.sessions:
                return self.sessions[key]
            md = self.month_dir(slug, period)
            info = json.loads((md / "month.json").read_text(encoding="utf-8"))
            spec = json.loads((md / f"{info['base']}_run.json").read_text(encoding="utf-8"))
            r = do_run(spec["gstr2b"], spec["books"], spec.get("client"), str(md), spec.get("carry"), True,
                       sample=spec.get("sample", False), quiet=True, write=False)
            s = Session(r["result"], r["meta"], md, r["base"])
            finals = sorted(md.glob(f"{r['base']}_final_*.xlsx"))
            if finals:
                s.final_path = finals[-1]
            self.sessions[key] = s
            return s

    def month_state(self, slug: str, period: str) -> dict:
        s = self.session(slug, period)
        st = s.state()
        st["client"] = {k: v for k, v in self.client_info(slug).items() if k in ("slug", "name", "gstin", "sample")}
        st["month"] = self.month_info(slug, period)
        st["final_name"] = Path(st["final_path"]).name if st["final_path"] else ""
        return st

    def file_path(self, slug: str, period: str, name: str) -> Path:
        md = self.month_dir(slug, period)
        p = md / name
        if name != safe_name(name) or not p.is_file() or p.parent != md:
            raise AppError("File not found.", 404)
        return p

    # ------------------------------------------------------------ sample
    def sample_files(self) -> dict:
        from .samples.generate import generate, generate_december

        d = self.root / "sample-files"
        if not (d / "GSTR2B_122026_sample.json").exists():
            generate(d)
            generate_december(d)
        return {"folder": str(d), "files": sorted(p.name for p in d.iterdir() if p.is_file() and p.name != "truth.json")}

    def try_sample(self) -> dict:
        with self.lock:
            files = self.sample_files()
            d = Path(files["folder"])
            for c in self.clients():
                if c.get("sample"):
                    return {"slug": c["slug"], "period": c["months"][-1]["period"] if c["months"] else "", "files": files}
            tok = self.save_upload("purchase_register_tally_like.xlsx", (d / "purchase_register_tally_like.xlsx").read_bytes())
            m, missing, _ = B.suggest_mapping(d / "purchase_register_tally_like.xlsx")
            slug = self.create_client(SAMPLE_NAME, _sample_gstin(), tok["token"], m.to_dict())["slug"]
            t2 = self.save_upload("GSTR2B_112026_sample.json", (d / "GSTR2B_112026_sample.json").read_bytes())
            r2 = self.save_upload("purchase_register_tally_like.xlsx", (d / "purchase_register_tally_like.xlsx").read_bytes())
            res = self.run_month(slug, [t2["token"]], r2["token"])
            return {**res, "files": files}


def _sample_gstin() -> str:
    from .samples.generate import SAMPLE_GSTIN
    return SAMPLE_GSTIN


# ---------------------------------------------------------------- HTTP

LOCAL_HOSTS = {"127.0.0.1", "localhost"}


def make_handler(store: Store, allow_any_host: bool = False):
    class H(BaseHTTPRequestHandler):
        server_version = f"gst2b/{__version__}"

        def log_message(self, *a):
            pass

        def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, default=str).encode(), "application/json")

        def _host_ok(self) -> bool:
            if allow_any_host:
                return True
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            return host in LOCAL_HOSTS

        def _route(self, method: str):
            if not self._host_ok():
                return self._send(403, b"This page only answers on 127.0.0.1.", "text/plain")
            u = urlparse(self.path)
            parts = [unquote(p) for p in u.path.strip("/").split("/") if p]
            try:
                if method == "GET":
                    return self._get(u, parts)
                # a header a plain web form or another site cannot send without our permission
                if self.headers.get("X-Gst2b") != "1":
                    return self._json({"error": "Refused: request did not come from this page."}, 403)
                return self._post(u, parts)
            except AppError as e:
                return self._json({"error": str(e), **e.extra}, e.code)
            except InputError as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:  # noqa: BLE001  a bug: say so plainly instead of dropping the connection
                import traceback
                traceback.print_exc()
                return self._json({"error": f"Something went wrong inside the tool ({e.__class__.__name__}: {e}). "
                                            "Please report it with the file layout (no real data)."}, 500)

        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

        def _body_json(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1024 * 1024:
                raise AppError("Request too large.")
            try:
                return json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                raise AppError("Bad request.") from None

        def _get(self, u, parts):
            if not parts or parts == ["index.html"]:
                return self._send(200, (STATIC / "app.html").read_bytes(), "text/html; charset=utf-8")
            if parts[0] == "static" and len(parts) >= 2:
                f = (STATIC / "/".join(parts[1:])).resolve()
                if STATIC.resolve() in f.parents and f.is_file():
                    ctype = "font/woff2" if f.suffix == ".woff2" else (mimetypes.guess_type(f.name)[0] or "application/octet-stream")
                    if ctype.startswith("text/") or ctype in ("application/javascript",):
                        ctype += "; charset=utf-8"
                    return self._send(200, f.read_bytes(), ctype)
                return self._send(404, b"not found", "text/plain")
            if parts[0] == "files" and len(parts) == 4:
                p = store.file_path(parts[1], parts[2], parts[3])
                ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
                return self._send(200, p.read_bytes(), ctype,
                                  {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(p.name)}"})
            if parts[0] != "api":
                return self._send(404, b"not found", "text/plain")
            a = parts[1:]
            if a == ["info"]:
                return self._json({"version": __version__, "data": str(store.root)})
            if a == ["clients"]:
                return self._json({"clients": store.clients(), "data": str(store.root)})
            if len(a) == 2 and a[0] == "clients":
                return self._json(store.client_info(a[1]))
            if len(a) == 3 and a[0] == "clients" and a[2] == "columns":
                d = store.client_dir(a[1])
                info = store.client_info(a[1])
                reg = d / info["register_sample"] if info["register_sample"] else None
                if not reg:
                    return self._json({"preview": None})
                m = B.Mapping.from_dict(info["mapping"]) if info["mapping"] else None
                return self._json({"preview": B.preview(reg, m)})
            if len(a) == 4 and a[0] == "clients" and a[2] == "months":
                return self._json(store.month_state(a[1], a[3]))
            return self._json({"error": "not found"}, 404)

        def _post(self, u, parts):
            a = parts[1:] if parts and parts[0] == "api" else None
            if a is None:
                return self._json({"error": "not found"}, 404)
            if a == ["upload"]:
                n = int(self.headers.get("Content-Length") or 0)
                if n > MAX_UPLOAD:
                    raise AppError(f"That file is larger than {MAX_UPLOAD // (1024 * 1024)} MB.")
                name = unquote(self.headers.get("X-Filename") or "file")
                return self._json(store.save_upload(name, self.rfile.read(n)))
            body = self._body_json()
            if a == ["preview-register"]:
                path = store.upload_path(body.get("token", ""))
                m = None
                if body.get("columns"):
                    try:
                        m = Store._mapping_from({"columns": body["columns"], "sheet": body.get("sheet"),
                                                 "date_order": body.get("date_order")})
                    except AppError as e:
                        pv = B.preview(path, None)
                        pv["mapping"] = {k: v for k, v in body["columns"].items() if v}
                        pv["error"] = str(e)
                        pv["rows_read"] = 0
                        return self._json({"preview": pv})
                return self._json({"preview": B.preview(path, m)})
            if a == ["check-gstin"]:
                g = G.clean(body.get("gstin"))
                return self._json({"gstin": g, "problem": G.problem(g), "sample": g == _sample_gstin()})
            if a == ["clients"]:
                return self._json(store.create_client(body.get("name", ""), body.get("gstin", ""), body.get("token", ""),
                                                      body.get("mapping") or {}))
            if a == ["sample"]:
                return self._json(store.try_sample())
            if len(a) == 3 and a[0] == "clients" and a[2] == "columns":
                return self._json(store.save_columns(a[1], body.get("token"), body.get("mapping") or {}))
            if len(a) == 3 and a[0] == "clients" and a[2] == "check":
                return self._json(store.check_month(a[1], body.get("twob") or [], body.get("register")))
            if len(a) == 3 and a[0] == "clients" and a[2] == "months":
                return self._json(store.run_month(a[1], body.get("twob") or [], body.get("register") or "",
                                                  bool(body.get("carry", True))))
            if len(a) == 5 and a[0] == "clients" and a[2] == "months" and a[4] in ("decide", "finish"):
                s = store.session(a[1], a[3])
                try:
                    if a[4] == "decide":
                        return self._json(s.decide(str(body.get("key", "")), str(body.get("decision", ""))))
                    r = s.finish()
                    return self._json({**r, "workbook_name": Path(r["workbook"]).name, "audit_name": Path(r["audit"]).name})
                except ValueError as e:
                    raise AppError(str(e)) from None
            return self._json({"error": "not found"}, 404)

    return H


def serve(store: Store, port: int = 8765, open_browser: bool = True, block: bool = True, host: str = "127.0.0.1"):
    srv = ThreadingHTTPServer((host, port), make_handler(store, allow_any_host=host != "127.0.0.1"))
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    if not block:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv, url
    print(f"GSTR-2B reconciler is running at {url}")
    print(f"Your data folder: {store.root}")
    print("Keep this window open while you work. Ctrl+C (or close the window) to stop.")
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
