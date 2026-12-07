"""Record the demo clips of the app with Playwright, 1080 px wide.

    python scripts/record_demo.py --out recordings

Starts the app on an empty data folder, generates the sample months, and drives the real app at a calm pace with a
visible pointer: a new client from a register (one column corrected), November, the summary and the same numbers
in the workbook, a review of two probable matches, the supplier follow-up, December with last month's documents
carried forward, and the client list. Also records a terminal clip that replays the real output of a clean install
and of the app starting. Writes h264 mp4 files at 30 fps, full-size PNG stills of each screen, and facts.json with
every number shown and where it comes from.

Needs: pip install -e .[dev], python -m playwright install chromium, ffmpeg, pipx (for the install clip).
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import html as htmlmod
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gst2b.app import Store, serve  # noqa: E402
from gst2b.samples.generate import SAMPLE_GSTIN, generate, generate_december  # noqa: E402

W, H, FPS = 1080, 1400, 30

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


def render_sheet(xlsx: Path, sheet: str, png: Path, max_rows: int = 40, max_cols: int | None = None, width: int = 1000,
                 only_cols: list[str] | None = None, keep_html: bool = False, shoot: bool = True):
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
    if shoot:
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page(viewport={"width": max(width, min(total_w + 20, 2600)), "height": 800}, device_scale_factor=1)
            pg.goto(tmp.resolve().as_uri())
            pg.screenshot(path=str(png), full_page=True)
            b.close()
    if not keep_html:
        tmp.unlink()
    return tmp



def install_capture(work: Path) -> list[tuple[str, str]]:
    """Run a clean install from a git clone of the committed tree and start the app; keep the real output."""
    clone = work / "gst-2b-reconciler"
    if clone.exists():
        shutil.rmtree(clone)
    subprocess.run(["git", "clone", "-q", str(ROOT), str(clone)], check=True)
    home = work / "home"
    home.mkdir(exist_ok=True)
    env = {**os.environ, "PIPX_HOME": str(work / "pipx"), "PIPX_BIN_DIR": str(work / "bin"), "HOME": str(home)}
    steps = []
    p = subprocess.run(["pipx", "install", "./gst-2b-reconciler"], cwd=work, env=env, capture_output=True, text=True)
    steps.append(("pipx install ./gst-2b-reconciler", (p.stdout + p.stderr).strip()))
    exe = work / "bin" / "gst2b"
    proc = subprocess.Popen([str(exe), "app", "--no-browser", "--port", "8799"], cwd=home, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    lines = []
    t0 = time.time()
    while len(lines) < 3 and time.time() - t0 < 20:
        line = proc.stdout.readline()
        if line:
            lines.append(line.rstrip())
    proc.terminate()
    steps.append(("gst2b app", "\n".join(lines)))
    return steps


def terminal_html(steps: list[tuple[str, str]]) -> str:
    blocks = []
    for cmd, out in steps:
        blocks.append({"cmd": cmd, "out": out})
    return """<!doctype html><html><head><meta charset="utf-8"><style>
    body{margin:0;background:#14213D;color:#EDF1F4;font:22px/1.5 ui-monospace,Consolas,'DejaVu Sans Mono',monospace}
    .bar{background:#0A5142;color:#E3F8EE;font:15px Arial,sans-serif;padding:8px 16px}
    pre{margin:0;padding:22px 26px;white-space:pre-wrap;word-break:break-all}
    .p{color:#3DDC97}.c{color:#FBFCFD}.o{color:#CBD3DC}
    </style></head><body><div class="bar">Terminal</div><pre id="t"></pre><script>
    const steps=""" + json.dumps(blocks) + """;
    const t=document.getElementById('t');
    async function sleep(ms){return new Promise(r=>setTimeout(r,ms));}
    function add(cls,text){const s=document.createElement('span');s.className=cls;s.textContent=text;t.appendChild(s);return s;}
    (async()=>{await sleep(700);
      for(const st of steps){add('p','$ ');const c=add('c','');
        for(const ch of st.cmd){c.textContent+=ch;await sleep(55);} add('c','\\n'); await sleep(900);
        for(const line of st.out.split('\\n')){add('o',line+'\\n');await sleep(260);} add('o','\\n'); await sleep(1200);}
      window.done=true;})();
    </script></body></html>"""


async def record(out: Path, url: str, store: Store, files: dict, facts: dict, term_html: Path):
    from playwright.async_api import async_playwright

    stills = out / "stills"
    stills.mkdir(parents=True, exist_ok=True)
    nov, dec = files["nov"], files["dec"]
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        ctx = await browser.new_context(viewport={"width": W, "height": H}, device_scale_factor=1, bypass_csp=True)
        await ctx.add_init_script(POINTER)
        await ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=url.rstrip("/"))
        page = await ctx.new_page()
        cdp = await ctx.new_cdp_session(page)
        rec, hu = Recorder(page, cdp), Human(page)

        async def still(name, full=True):
            await page.screenshot(path=str(stills / f"{name}.png"), full_page=full)

        async def ready(sel):
            await page.wait_for_selector(sel)
            await page.evaluate("document.fonts.ready")

        async def api(path):
            return await page.evaluate(f"fetch('/api/{path}').then(r => r.json())")

        # ------------------------------------------------ 2: new client, one column corrected
        await page.goto(url + "#/new")
        await ready("#cname")
        await hu.move(540, 300, 10)
        await rec.start()
        await hu.wait(500)
        await hu.click("#cname", after=150)
        await page.keyboard.type("Banyan Grove Foods (sample)", delay=28)
        await hu.click("#cgstin", after=200)
        await page.keyboard.type(SAMPLE_GSTIN, delay=35)
        await hu.wait(500)
        await hu.to("#regdrop button", 500)
        await page.set_input_files("#regdrop input[type=file]", nov["books"]["plain"])
        await ready("#maptable")
        await hu.wait(500)
        await hu.scroll_to("#maptable", 140, 700)
        await hu.to('select.map[data-field="number"]', 450)
        await hu.wait(400)
        await hu.to('tr[data-field="doc_type"] select', 600)
        await hu.wait(400)
        await still("02a_columns_found")
        await page.select_option('select.map[data-field="doc_type"]', "Remarks")
        await page.wait_for_function("document.querySelector('#readres') && document.querySelector('#readres').textContent.includes('debit')")
        await hu.to("#readres", 600, dx=0.25)
        await hu.wait(1200)
        await still("02b_column_corrected")
        pv = await page.evaluate("document.querySelector('#readres').textContent")
        facts["screens"]["02_new_client"] = {"rows_read_text": pv.strip(), "corrected": {"document type": "Remarks"},
                                             "source": "the app's register preview of purchase_register_plain.xlsx"}
        await hu.click("#save", after=600)
        await ready("#app h1")
        await hu.wait(700)
        facts["clips"]["02_new_client"] = {"seconds": await rec.stop(out / "02_new_client.mp4")}
        slug = (await api("clients"))["clients"][0]["slug"]

        # ------------------------------------------------ 3: new month (November)
        await page.goto(url + f"#/c/{slug}/new")
        await ready("#d2b")
        await hu.move(540, 300, 10)
        await rec.start()
        await hu.wait(800)
        await hu.to("#d2b button", 600)
        await page.set_input_files("#d2b input[type=file]", nov["gstr2b_json"])
        await hu.wait(600)
        await hu.to("#dreg button", 600)
        await page.set_input_files("#dreg input[type=file]", nov["books"]["plain"])
        await ready("#checkboxes .check:nth-child(2)")
        await hu.scroll_to("#checks", 60, 900)
        await hu.to("#checkboxes .check:nth-child(1) .big", 600)
        await hu.wait(1300)
        await hu.to("#checkboxes .check:nth-child(2) .big", 600)
        await hu.wait(1200)
        await still("03a_month_checks")
        await hu.click("#run", after=300)
        await ready("#summary")
        await hu.wait(1200)
        facts["clips"]["03_new_month"] = {"seconds": await rec.stop(out / "03_new_month.mp4")}
        st = await api(f"clients/{slug}/months/112026")

        # ------------------------------------------------ 4: summary on screen, same numbers in the workbook
        md = store.root / "clients" / slug / "months" / "112026"
        draft = md / f"{st['month']['base']}_draft.xlsx"
        sheet_html = render_sheet(draft, "Summary", stills / "04b_workbook_summary.png", max_rows=26, max_cols=7, width=W,
                                  keep_html=True, shoot=False)
        await page.goto(url + f"#/c/{slug}/m/112026")
        await ready("#summary")
        await hu.move(540, 300, 10)
        await rec.start()
        await hu.wait(900)
        for row in (1, 2, 3):
            await hu.to(f".sum tbody tr:nth-child({row}) td:nth-child(3)", 500)
            await hu.wait(600)
        await hu.to(".sum tr.total td:nth-child(3)", 500)
        await hu.wait(800)
        await hu.to("#tie", 600, dx=0.3)
        await hu.wait(1300)
        await still("04a_result_summary")
        await page.goto(sheet_html.resolve().as_uri())
        await page.wait_for_timeout(300)
        await page.screenshot(path=str(stills / "04b_workbook_summary.png"), full_page=True)
        await hu.move(560, 330, 700)
        await hu.wait(1400)
        await hu.move(560, 420, 900)
        await hu.wait(1800)
        facts["clips"]["04_summary_and_workbook"] = {"seconds": await rec.stop(out / "04_summary_and_workbook.mp4")}
        facts["screens"]["04_summary"] = {"source": f"/api/clients/{slug}/months/112026 and {draft.name}, sheet Summary",
                                          "summary": st["summary"]}

        # ------------------------------------------------ 5: review two probable matches, write the final workbook
        pr = st["buckets"]["Probable"]
        num = next(p for p in pr if p["kind"] == "number" and "letters in front" in p["reasons"][0])
        dte = next(p for p in pr if p["kind"] == "date" and "by 2 days" in p["reasons"][0])
        await page.goto(url + f"#/c/{slug}/m/112026")
        await ready("#summary")
        await hu.scroll_to("#tabs", 20, 10)
        await hu.move(540, 300, 10)
        await rec.start()
        await hu.wait(400)
        decided = []
        for chip, card in (("number", num), ("date", dte)):
            await hu.click(f'[data-kind="{chip}"]', after=300)
            sel = "#p-" + card["key"].replace("|", "-")
            await hu.scroll_to(sel, 160, 400)
            diffs = page.locator(f"{sel} .v.diff")
            for i in range(0):
                box = await diffs.nth(i).bounding_box()
                await hu.move(box["x"] + 40, box["y"] + box["height"] / 2, 400)
                await hu.wait(350)
            await hu.to(f"{sel} .why li", 450, dx=0.25)
            await hu.wait(1000)
            await still(f"05_{chip}_before", full=False)
            await hu.click(f"{sel} [data-yes]", after=500)
            decided.append({"books": card["books"]["number"], "twob": card["twob"]["number"], "reasons": card["reasons"],
                            "decision": "ticked"})
        await hu.click("#finish", after=700)
        await ready("#done")
        await hu.to("#files a.final", 450)
        await hu.wait(1000)
        await still("05c_final_written")
        facts["clips"]["05_review_and_final"] = {"seconds": await rec.stop(out / "05_review_and_final.mp4"),
                                                 "decisions": decided}
        st = await api(f"clients/{slug}/months/112026")
        facts["screens"]["05_after_review"] = {"summary": st["summary"], "final_workbook": st["final_name"],
                                               "source": f"/api/clients/{slug}/months/112026 after the two ticks"}

        # ------------------------------------------------ 6: supplier follow-up with the copy button
        await page.goto(url + f"#/c/{slug}/m/112026")
        await ready("#summary")
        await hu.move(540, 300, 10)
        await rec.start()
        await hu.wait(700)
        await hu.click('.tab[data-tab="Follow-up"]', after=600)
        await hu.scroll_to("#bucket", 120, 800)
        await hu.to("#fu-0 pre", 700, dx=0.3)
        await hu.wait(1600)
        await hu.click('#fu-0 [data-copy]', after=900)
        await still("06_followup_copied", full=False)
        await hu.wait(1200)
        facts["clips"]["06_followup"] = {"seconds": await rec.stop(out / "06_followup.mp4")}
        facts["screens"]["06_followup"] = {"suppliers": len(st["followups"]), "first": {k: st["followups"][0][k] for k in
                                                                                        ("name", "gstin", "count", "tax")},
                                           "source": "same list as the Supplier follow-up sheet of the workbook"}

        # ------------------------------------------------ 7: December, last month's documents carried forward
        await page.goto(url + f"#/c/{slug}/new")
        await ready("#d2b")
        await hu.move(540, 300, 10)
        await rec.start()
        await hu.wait(600)
        await page.set_input_files("#d2b input[type=file]", dec["gstr2b_json"])
        await hu.wait(300)
        await page.set_input_files("#dreg input[type=file]", dec["books"]["plain"])
        await ready("#checkboxes .check:nth-child(2)")
        await ready("#carry")
        await hu.scroll_to("#carry", 120, 900)
        await hu.to("#carry .sw", 500, dx=0.4)
        await hu.wait(1200)
        await hu.to("#carry ul li:nth-child(2)", 450, dx=0.3)
        await hu.wait(600)
        await still("07a_carry_offered")
        await hu.click("#run", after=300)
        await ready("#summary")
        await hu.click('.tab[data-tab="Matched"]', after=500)
        await hu.click('[data-kind="carried"]', after=600)
        await hu.scroll_to("#bucket", 140, 700)
        await hu.to("#bucket .carried", 500)
        await hu.wait(1200)
        await still("07b_carried_matched", full=False)
        facts["clips"]["07_carry_forward"] = {"seconds": await rec.stop(out / "07_carry_forward.mp4")}
        st12 = await api(f"clients/{slug}/months/122026")
        facts["screens"]["07_december"] = {"carried_in": st12["month"]["carried"], "carried_matched": sum(
            1 for p in st12["buckets"]["Matched"] if p["books"]["carried"]), "summary": st12["summary"],
            "source": f"/api/clients/{slug}/months/122026"}

        # ------------------------------------------------ 1: start and the client list
        await page.goto("about:blank")
        await hu.move(540, 300, 10)
        await rec.start()
        await hu.wait(500)
        await page.goto(url)
        await ready(".client")
        await hu.wait(900)
        await hu.to(".client h2", 600)
        await hu.wait(900)
        await hu.to(".client .chips a:nth-child(1)", 600)
        await hu.wait(800)
        await hu.to(".client .rev", 600, dx=0.2)
        await hu.wait(1000)
        await hu.to("#trysample", 600)
        await hu.wait(800)
        await still("01_home_clients")
        facts["clips"]["01_home"] = {"seconds": await rec.stop(out / "01_home.mp4")}
        facts["screens"]["01_home"] = {"clients": (await api("clients"))["clients"],
                                       "source": "/api/clients after the two months"}
        await page.goto(url + f"#/c/{slug}")
        await ready("#hist")
        await still("01b_client_history")

        # ------------------------------------------------ 8: install command and the app starting (real output)
        await page.goto(term_html.resolve().as_uri())
        await hu.move(1000, 1300, 10)
        await rec.start()
        await page.wait_for_function("window.done === true", timeout=60000)
        await hu.wait(800)
        await still("08_install_terminal", full=False)
        facts["clips"]["08_install"] = {"seconds": await rec.stop(out / "08_install.mp4")}
        await browser.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="recordings")
    ap.add_argument("--port", type=int, default=8777)
    a = ap.parse_args()
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="gst2b-rec-"))
    files = {"nov": generate(work / "files"), "dec": generate_december(work / "files")}
    steps = install_capture(work)
    (out / "terminal_install.txt").write_text("\n".join(f"$ {c}\n{o}\n" for c, o in steps), encoding="utf-8")
    term = work / "terminal.html"
    term.write_text(terminal_html(steps), encoding="utf-8")
    store = Store(work / "data")
    srv, url = serve(store, a.port, False, block=False)
    facts = {"recorded_at": datetime.now().isoformat(timespec="seconds"), "viewport": [W, H], "fps": FPS,
             "data": "generated sample data: invented company Banyan Grove Foods Pvt Ltd (sample), 40 invented suppliers",
             "app_version": __import__("gst2b").__version__, "clips": {}, "screens": {}}
    try:
        asyncio.run(record(out, url, store, files, facts, term))
    finally:
        srv.shutdown()
        srv.server_close()
    (out / "facts.json").write_text(json.dumps(facts, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: v["seconds"] for k, v in facts["clips"].items()}, indent=1))


if __name__ == "__main__":
    main()
