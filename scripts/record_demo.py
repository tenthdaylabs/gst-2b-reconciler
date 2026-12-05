"""Record the demo clips with Playwright at a 1000 x 1400 viewport.

    python scripts/record_demo.py --out recordings

Generates the sample month, runs the reconciliation and the evaluation for real, starts the review page,
and drives it at a human pace with a visible pointer. Writes for each clip an h264 mp4 at 30 fps plus PNG
stills, the real terminal output of `gst2b demo` and `gst2b evaluate`, PNG pictures of the finished
workbook's Summary and Mismatch sheets (drawn from the workbook cells), and facts.json with every number.

Needs: pip install -e .[dev], python -m playwright install chromium, ffmpeg.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gst2b.cli import do_run  # noqa: E402
from gst2b.evaluate import evaluate  # noqa: E402
from gst2b.review import Session, serve  # noqa: E402
from gst2b.samples.generate import generate  # noqa: E402

W, H, FPS = 1000, 1400, 30

POINTER = """
(() => {
  const add = () => {
    if (document.getElementById('__ptr')) return;
    const d = document.createElement('div'); d.id = '__ptr';
    d.style.cssText = 'position:fixed;left:0;top:0;width:22px;height:22px;z-index:99999;pointer-events:none;transform:translate(-3px,-2px);transition:transform .08s';
    d.innerHTML = '<svg width="22" height="22" viewBox="0 0 22 22"><path d="M2 1 L2 18 L7 13.5 L10.5 21 L13.5 19.6 L10 12.3 L17 12.3 Z" fill="#14213D" stroke="#FBFCFD" stroke-width="1.6"/></svg>';
    document.body.appendChild(d);
    document.addEventListener('mousemove', e => { d.style.left = e.clientX + 'px'; d.style.top = e.clientY + 'px'; }, true);
    document.addEventListener('mousedown', () => d.style.transform = 'translate(-3px,-2px) scale(.82)', true);
    document.addEventListener('mouseup', () => d.style.transform = 'translate(-3px,-2px)', true);
  };
  if (document.body) add(); else document.addEventListener('DOMContentLoaded', add);
})();
"""


class Recorder:
    """Collects CDP screencast frames and writes a constant 30 fps h264 file."""

    def __init__(self, page, cdp):
        self.page, self.cdp, self.frames = page, cdp, []
        cdp.on("Page.screencastFrame", self._on)

    def _on(self, ev):
        self.frames.append((ev["metadata"]["timestamp"], ev["data"]))
        asyncio.ensure_future(self.cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]}))

    async def start(self):
        self.frames = []
        self.t0 = time.time()
        await self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": W, "maxHeight": H,
                                                     "everyNthFrame": 1})

    async def stop(self, out: Path) -> float:
        await self.page.wait_for_timeout(300)
        await self.cdp.send("Page.stopScreencast")
        self.t1 = time.time()
        frames = sorted(self.frames)
        if not frames:
            raise SystemExit("No frames captured.")
        ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg",
                               "-i", "-", "-vf", f"scale={W}:{H}:flags=lanczos,format=yuv420p", "-c:v", "libx264",
                               "-preset", "medium", "-crf", "18", "-r", str(FPS), "-movflags", "+faststart", str(out)],
                              stdin=subprocess.PIPE)
        n = int((self.t1 - self.t0) * FPS)
        k, cur = 0, base64.b64decode(frames[0][1])
        for i in range(n):
            t = self.t0 + i / FPS
            while k + 1 < len(frames) and frames[k + 1][0] <= t:
                k += 1
                cur = None
            if cur is None:
                cur = base64.b64decode(frames[k][1])
            ff.stdin.write(cur)
        ff.stdin.close()
        if ff.wait() != 0:
            raise SystemExit("ffmpeg failed")
        return round(n / FPS, 1)


class Human:
    def __init__(self, page):
        self.p = page

    async def wait(self, ms):
        await self.p.wait_for_timeout(ms)

    async def move(self, x, y, ms=600):
        await self.p.mouse.move(x, y, steps=max(8, int(ms / 16)))

    async def to(self, sel, ms=650, dx=0.5, dy=0.5):
        loc = self.p.locator(sel).first
        await loc.scroll_into_view_if_needed()
        box = await loc.bounding_box()
        await self.move(box["x"] + box["width"] * dx, box["y"] + box["height"] * dy, ms)
        return loc

    async def click(self, sel, ms=650, after=450):
        loc = await self.to(sel, ms)
        await self.wait(150)
        await loc.click(delay=90)
        await self.wait(after)

    async def scroll_to(self, sel, offset=120, ms=1100):
        y = await self.p.evaluate(f"(() => {{ const e = document.querySelector({json.dumps(sel)}); "
                                  f"return e.getBoundingClientRect().top + window.scrollY - {offset}; }})()")
        start = await self.p.evaluate("window.scrollY")
        steps = max(10, int(ms / 30))
        for i in range(1, steps + 1):
            t = i / steps
            e = t * t * (3 - 2 * t)
            await self.p.evaluate(f"window.scrollTo(0, {start + (y - start) * e})")
            await self.p.wait_for_timeout(30)


def pick_cards(state: dict) -> dict:
    """The hard probable matches shown in clip 2, chosen from the real run by their reasons."""
    pr = state["buckets"]["Probable"]
    def first(pred):
        return next((p for p in pr if pred(p)), None)
    return {
        "number": first(lambda p: p["kind"] == "number" and "prefix" not in " ".join(p["reasons"]) and "/" in p["twob"]["number"]
                        and "last digits" not in " ".join(p["reasons"]) and "fits just as well" not in " ".join(p["reasons"])),
        "date": first(lambda p: p["kind"] == "date" and "by 2 days" in p["reasons"][0]),
        "rounding": first(lambda p: p["kind"] == "rounding" and "1.00" in " ".join(p["reasons"])),
        "rival": first(lambda p: "fits just as well" in " ".join(p["reasons"])),
    }


def cid(p) -> str:
    return "#p-" + p["key"].replace("|", "-")


async def record(out: Path, base: str, session: Session, facts: dict):
    from playwright.async_api import async_playwright

    stills = out / "stills"
    stills.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        ctx = await browser.new_context(viewport={"width": W, "height": H}, device_scale_factor=1)
        await ctx.add_init_script(POINTER)
        page = await ctx.new_page()
        cdp = await ctx.new_cdp_session(page)
        rec, hu = Recorder(page, cdp), Human(page)

        async def still(name):
            await page.screenshot(path=str(stills / f"{name}.png"))

        # ------------------------------------------------ clip 1: the run's summary and buckets
        await page.goto(base)
        await page.wait_for_selector("#summary")
        await page.evaluate("document.fonts.ready")
        await hu.move(500, 260, 10)
        await rec.start()
        await hu.wait(1500)
        for row in range(1, 6):
            await hu.to(f".sum tbody tr:nth-child({row}) td:first-child", 500)
            await hu.wait(650)
        await hu.to(".sum tr.total td:nth-child(3)", 600)
        await hu.wait(900)
        await hu.to(".sum tr.total td:nth-child(5)", 600)
        await hu.wait(900)
        await hu.to("#tie", 700, dx=0.3)
        await hu.wait(1800)
        await still("01a_summary")
        await hu.to(".taxline div:nth-child(3)", 700)
        await hu.wait(1400)
        for t in ("Mismatch", "Only in books", "Only in 2B"):
            await hu.click(f'.tab[data-tab="{t}"]', after=500)
            await hu.scroll_to("#tabs", 40, 900)
            await hu.wait(1700)
            if t == "Mismatch":
                await still("01b_mismatch")
        await hu.click('.tab[data-tab="Probable"]', after=600)
        await hu.wait(1200)
        await still("01c_probable_list")
        facts["clips"]["01_run"] = {"seconds": await rec.stop(out / "01_run.mp4")}

        # ------------------------------------------------ clip 2: a person reviews hard probable matches
        await page.goto(base)
        await page.wait_for_selector("#summary")
        await page.evaluate("document.fonts.ready")
        await hu.scroll_to("#tabs", 30, 10)
        cards = facts["review_cards"]
        await hu.move(500, 300, 10)
        await rec.start()
        await hu.wait(1200)
        decided = []

        async def review(kind_chip, card, decision, name):
            if kind_chip:
                await hu.click(f'[data-kind="{kind_chip}"]', after=500)
            sel = cid(card)
            await hu.scroll_to(sel, 150, 1000)
            await hu.wait(600)
            for lab in ("number", "date", "taxable"):
                pass
            diffs = page.locator(f"{sel} .v.diff")
            n = await diffs.count()
            for i in range(min(n, 4)):
                box = await diffs.nth(i).bounding_box()
                await hu.move(box["x"] + 40, box["y"] + box["height"] / 2, 450)
                await hu.wait(500)
            await hu.to(f"{sel} .why li", 600, dx=0.25)
            await hu.wait(2600)
            await still(f"02_{name}_before")
            btn = "[data-yes]" if decision == "accepted" else "[data-no]"
            await hu.click(f"{sel} {btn}", after=900)
            await still(f"02_{name}_after")
            decided.append({"card": name, "key": card["key"], "decision": decision, "reasons": card["reasons"],
                            "books": card["books"]["number"], "twob": card["twob"]["number"]})
            await hu.wait(900)

        await review("number", cards["number"], "accepted", "a_number")
        await review("date", cards["date"], "accepted", "b_date")
        await review("rounding", cards["rounding"], "accepted", "c_rounding")
        if cards.get("rival"):
            await review("number", cards["rival"], "rejected", "d_rival")
        await hu.click("#finish", after=1500)
        await page.wait_for_selector("#done")
        await hu.to("#done", 700, dx=0.3)
        await hu.wait(2200)
        await still("02e_final_written")
        facts["clips"]["02_probable"] = {"seconds": await rec.stop(out / "02_probable.mp4"), "decisions": decided}

        # ------------------------------------------------ clip 3: the evaluation result
        await page.goto(base + "#eval")
        await page.wait_for_selector("#stats")
        await page.evaluate("document.fonts.ready")
        await hu.move(500, 300, 10)
        await rec.start()
        await hu.wait(1500)
        for i in range(1, 5):
            await hu.to(f"#stats .stat:nth-child({i})", 600)
            await hu.wait(1300)
        await still("03a_stats")
        await hu.scroll_to(".faults", 60, 1400)
        await hu.wait(1500)
        await hu.scroll_to(".faults tbody tr:nth-child(8)", 300, 1200)
        await hu.to(".faults tbody tr:nth-child(8) .fbar", 600)
        await hu.wait(2000)
        await still("03b_faults")
        await hu.scroll_to("#wrong", 30, 1400)
        await hu.wait(800)
        await hu.to(".miss h3", 600, dx=0.2)
        await hu.wait(2500)
        misses = page.locator(".miss")
        if await misses.count() > 2:
            await hu.scroll_to(".miss:nth-of-type(3)", 200, 900)
            await hu.to(".miss:nth-of-type(3) h3", 600, dx=0.2)
            await hu.wait(2500)
        await still("03c_wrong")
        facts["clips"]["03_result"] = {"seconds": await rec.stop(out / "03_result.mp4")}
        await browser.close()


def render_sheet(xlsx: Path, sheet: str, png: Path, max_rows: int = 40, max_cols: int | None = None, width: int = 1000,
                 only_cols: list[str] | None = None):
    """Draw a sheet from its cells (values, fills, bold, widths) as a spreadsheet-like picture."""
    import html

    import openpyxl
    from openpyxl.utils import get_column_letter
    from playwright.sync_api import sync_playwright

    wb = openpyxl.load_workbook(xlsx)
    ws = wb[sheet]
    ncols = min(ws.max_column, max_cols or ws.max_column)
    nrows = min(ws.max_row, max_rows)
    if only_cols:   # pick columns by their heading in row 1; the real column letters are kept
        heads = {ws.cell(1, c).value: c for c in range(1, ws.max_column + 1)}
        colnums = [heads[h] for h in only_cols]
    else:
        colnums = list(range(1, ncols + 1))
    cols = [(ws.column_dimensions[get_column_letter(c)].width or 9) for c in colnums]
    px = [int(w * 7.2) + 10 for w in cols]
    rows = []
    for r in range(1, nrows + 1):
        cells = []
        for c in colnums:
            cell = ws.cell(r, c)
            v = cell.value
            if isinstance(v, float) or isinstance(v, int):
                from gst2b.normalize import money
                txt = money(v) if (cell.number_format or "").startswith("#,##") else str(v)
                align = "right"
            else:
                txt = "" if v is None else str(v)
                align = "left"
            st = [f"text-align:{align}"]
            fill = cell.fill.fgColor.rgb if cell.fill and cell.fill.fill_type == "solid" else None
            if isinstance(fill, str) and len(fill) >= 6 and fill not in ("00000000",):
                st.append(f"background:#{fill[-6:]}")
            if cell.font and cell.font.bold:
                st.append("font-weight:700")
            if cell.font and cell.font.color is not None and isinstance(cell.font.color.rgb, str) and len(cell.font.color.rgb) >= 6:
                st.append(f"color:#{cell.font.color.rgb[-6:]}")
            if cell.font and cell.font.size and cell.font.size > 12:
                st.append(f"font-size:{cell.font.size + 2}px")
            wrap = ("white-space:pre-wrap;" if cell.alignment and cell.alignment.wrap_text else
                    "white-space:nowrap;overflow:visible;" if align == "left" and c + 1 <= ws.max_column
                    and ws.cell(r, c + 1).value in (None, "") else "white-space:nowrap;")
            cells.append(f'<td style="{";".join(st)};{wrap}">{html.escape(txt)}</td>')
        rows.append(f"<tr><th>{r}</th>{''.join(cells)}</tr>")
    head = "".join(f'<th style="width:{w}px">{get_column_letter(c)}</th>' for c, w in zip(colnums, px))
    total_w = sum(px) + 40
    page_html = f"""<!doctype html><html><head><meta charset="utf-8"><style>
    body{{margin:0;background:#fff;font-family:Calibri,Carlito,Arial,sans-serif;font-size:13px;color:#14213D}}
    .tabbar{{background:#EDF1F4;padding:6px 10px;font-size:12px;border-bottom:1px solid #CBD3DC}}
    .tabbar b{{background:#fff;padding:3px 10px;border:1px solid #CBD3DC;border-bottom:0;margin-right:4px}}
    .tabbar span{{padding:3px 10px;color:#566178}}
    table{{border-collapse:collapse;table-layout:fixed;width:{total_w}px}}
    td,th{{border:1px solid #DDE3E9;padding:3px 5px;overflow:hidden;text-overflow:ellipsis;vertical-align:top;max-height:60px}}
    thead th,tbody th{{background:#EDF1F4;color:#566178;font-weight:400;font-size:11px;text-align:center}}
    tbody th{{width:34px}}
    </style></head><body><div class="tabbar">{''.join(f'<b>{html.escape(n)}</b>' if n == sheet else f'<span>{html.escape(n)}</span>' for n in wb.sheetnames)}</div>
    <table><thead><tr><th style="width:34px"></th>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></body></html>"""
    tmp = png.with_suffix(".html")
    tmp.write_text(page_html, encoding="utf-8")
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": max(width, min(total_w + 20, 2600)), "height": 800}, device_scale_factor=1)
        pg.goto(tmp.resolve().as_uri())
        pg.screenshot(path=str(png), full_page=True)
        b.close()
    tmp.unlink()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="recordings")
    ap.add_argument("--port", type=int, default=8777)
    a = ap.parse_args()
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    work = out / "work"
    # the real terminal output of the two commands
    for name, args in (("terminal_demo.txt", ["demo", "--dir", str(work / "demo"), "--no-open"]),
                       ("terminal_evaluate.txt", ["evaluate", "--out", str(work / "reports")])):
        p = subprocess.run([sys.executable, "-m", "gst2b", *args], cwd=ROOT, capture_output=True, text=True)
        (out / name).write_text(f"$ gst2b {' '.join(args)}\n" + p.stdout + p.stderr, encoding="utf-8")
        if p.returncode != 0:
            raise SystemExit(f"gst2b {args[0]} failed:\n{p.stderr}")
    rep = json.loads(next((work / "reports").glob("*-evaluation.json")).read_text(encoding="utf-8"))
    g = {"gstr2b_json": str(work / "demo" / "data" / "GSTR2B_112026_sample.json"),
         "books": str(work / "demo" / "data" / "purchase_register_tally_like.xlsx")}
    r = do_run([g["gstr2b_json"]], g["books"], str(work / "demo" / "client"), str(work / "rec-out"), None, True, sample=True, quiet=True)
    session = Session(r["result"], r["meta"], r["out"], r["base"], rep)
    srv, url = serve(session, a.port, False, block=False)
    state = session.state()
    S = state["summary"]
    facts = {"recorded_at": datetime.now().isoformat(timespec="seconds"), "viewport": [W, H], "fps": FPS,
             "data": "generated sample data: invented company (Banyan Grove Foods Pvt Ltd, sample) and 40 invented suppliers",
             "gstin": state["meta"]["gstin"], "period": state["meta"]["period_words"],
             "run": {"seconds": round(r["seconds"], 2), "books_rows": S["books_total"]["count"], "twob_docs": S["2b_total"]["count"],
                     "buckets": {k: {"books": v["books"]["count"], "2b": v["2b"]["count"], "books_tax": v["books"]["tax"],
                                     "2b_tax": v["2b"]["tax"]} for k, v in S["buckets"].items()},
                     "books_tax": S["books_total"]["tax"], "2b_tax": S["2b_total"]["tax"],
                     "difference": round(S["books_total"]["tax"] - S["2b_total"]["tax"], 2), "ties_out": S["ties_out"]},
             "evaluation": {"date": rep["date"], "headline": rep["headline"],
                            "per_fault": {k: {"caught": v["caught"], "n": v["n"], "expected": rep["faults"][k]["expected"]}
                                          for k, v in rep["runs"]["tally+json"]["per_fault"].items()},
                            "layouts": {k: {kk: v[kk] for kk in ("precision", "recall", "matched_wrong", "rows_for_review", "seconds")}
                                        for k, v in rep["runs"].items()},
                            "misses": rep["runs"]["tally+json"]["misses"]},
             "review_cards": pick_cards(state), "clips": {}}
    try:
        asyncio.run(record(out, url, session, facts))
    finally:
        srv.shutdown()
        srv.server_close()
    final = Path(session.final_path)
    facts["final_workbook"] = final.name
    render_sheet(final, "Summary", out / "stills" / "04a_workbook_summary.png", max_rows=30, max_cols=8, width=1000)
    render_sheet(final, "Mismatch", out / "stills" / "04b_workbook_mismatch_full.png", max_rows=37)
    render_sheet(final, "Mismatch", out / "stills" / "04b_workbook_mismatch.png", max_rows=37, width=1000,
                 only_cols=["Kind", "Supplier", "Books: number", "2B: number", "Books: taxable", "2B: taxable",
                            "Differences in words"])
    for k in list(facts["review_cards"]):
        c = facts["review_cards"][k]
        if c:
            facts["review_cards"][k] = {"books": c["books"]["number"], "twob": c["twob"]["number"], "reasons": c["reasons"],
                                        "supplier": c["twob"]["supplier"]}
    (out / "facts.json").write_text(json.dumps(facts, indent=1, default=str), encoding="utf-8")
    print(json.dumps(facts["clips"], indent=1))


if __name__ == "__main__":
    main()
