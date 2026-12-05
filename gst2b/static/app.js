// GSTR-2B reconciler review page. Plain JavaScript, no build step, talks only to 127.0.0.1.
const BUCKETS = ["Matched", "Probable", "Mismatch", "Only in books", "Only in 2B"];
const KIND_WORDS = {number: "number written differently", date: "date differs", rounding: "rounding difference",
  amendment: "amendment in 2B", value: "value", "tax head": "tax head", GSTIN: "GSTIN"};
let S = null, tab = "Probable", kind = "all", busy = false;
const $ = (s) => document.querySelector(s);
const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));

function money(v) {
  if (v === null || v === undefined || v === "") return "";
  const neg = v < 0; v = Math.abs(Math.round(v * 100) / 100);
  let [w, f] = v.toFixed(2).split(".");
  if (w.length > 3) { let head = w.slice(0, -3), tail = w.slice(-3), parts = [];
    while (head.length > 2) { parts.unshift(head.slice(-2)); head = head.slice(0, -2); }
    if (head) parts.unshift(head); w = parts.concat([tail]).join(","); }
  return (neg ? "-" : "") + w + "." + f;
}

async function load() {
  const r = await fetch("/api/state"); S = await r.json();
  $("#sampleband").hidden = !S.meta.sample;
  $("#nav-eval").hidden = !S.has_eval;
  route();
}

function route() {
  const ev = location.hash === "#eval";
  $("#nav-review").classList.toggle("on", !ev);
  $("#nav-eval").classList.toggle("on", ev);
  $("#actions").hidden = ev;
  if (ev) return renderEval();
  render();
}
window.addEventListener("hashchange", route);

function summaryCard() {
  const s = S.summary, b = s.buckets, tb = s.books_total, t2 = s["2b_total"];
  const rows = BUCKETS.map((k) => `<tr><td><span class="bk"><i class="dot ${k.replace(/ /g, "-")}"></i>${k}</span></td>
    <td>${b[k].books.count}</td><td>${money(b[k].books.tax)}</td><td>${b[k]["2b"].count}</td><td>${money(b[k]["2b"].tax)}</td></tr>`).join("");
  return `<section class="card" id="summary">
    <h2>Summary</h2>
    <table class="sum"><thead><tr><th>Bucket</th><th>Books documents</th><th>Books tax</th><th>2B documents</th><th>2B tax</th></tr></thead>
    <tbody>${rows}<tr class="total"><td>Total</td><td>${tb.count}</td><td>${money(tb.tax)}</td><td>${t2.count}</td><td>${money(t2.tax)}</td></tr></tbody></table>
    ${s.ties_out ? `<div class="tie" id="tie"><span class="ok">&#10003;</span><span><b>Totals tie out.</b> Every document from both files is in exactly one bucket, and the buckets add up to the file totals.</span></div>`
      : `<div class="tie bad"><b>Totals do not tie out.</b> Please report this.</div>`}
    <div class="taxline"><div><span>Tax in books</span><b>${money(tb.tax)}</b></div><div><span>Tax in 2B</span><b>${money(t2.tax)}</b></div>
      <div><span>Books minus 2B</span><b>${money(tb.tax - t2.tax)}</b></div></div>
  </section>`;
}

function counts() {
  const b = S.summary.buckets;
  return BUCKETS.map((k) => {
    const n = k === "Only in 2B" ? b[k]["2b"].count : b[k].books.count;
    return `<button class="tab ${k === tab ? "on" : ""}" data-tab="${k}"><i class="dot ${k.replace(/ /g, "-")}"></i>${k}<b>${n}</b></button>`;
  }).join("");
}

function render() {
  const m = S.meta;
  const files = `${esc((m.twob_files || []).join(", "))} against ${esc(m.books_file)}`;
  let html = `<h1>GSTR-2B ${esc(m.period_words)} <span style="font-weight:600;color:var(--mute)">GSTIN ${esc(m.gstin)}</span></h1>
    <p class="sub">${files}. The tool says matched or not matched. It does not decide whether credit can be claimed, and it files nothing.</p>`;
  if (S.final_path) html += `<div class="done" id="done"><b>Final workbook written.</b> <code>${esc(S.final_path)}</code></div>`;
  html += summaryCard();
  html += `<div class="tabs" id="tabs">${counts()}</div><div id="bucket"></div>`;
  $("#app").innerHTML = html;
  document.querySelectorAll(".tab").forEach((b) => b.onclick = () => { tab = b.dataset.tab; kind = "all"; render(); });
  renderBucket();
  updateState();
}

function sideRows(p) {
  const f = [["GSTIN", "gstin"], ["Number", "number"], ["Date", "date"], ["Taxable", "taxable", 1], ["IGST", "igst", 1], ["CGST", "cgst", 1],
    ["SGST", "sgst", 1], ["Total tax", "tax", 1]];
  let h = `<div class="colh"></div><div class="colh">In your books</div><div class="colh">In GSTR-2B</div>`;
  for (const [lab, k, isMoney] of f) {
    const d = p.differs.includes(k) ? " diff" : "";
    const bv = isMoney ? money(p.books[k]) : p.books[k], sv = isMoney ? money(p.twob[k]) : p.twob[k];
    h += `<div class="lab">${lab}</div><div class="v${d}">${esc(bv)}</div><div class="v${d}">${esc(sv)}</div>`;
  }
  return h;
}

function pairCard(p, decide) {
  const st = p.decision || "";
  let act = "";
  if (decide) {
    act = st ? `<span class="decided">${st === "accepted" ? '<span class="tick">&#10003;</span> Ticked: same document' : '<span class="x">&#10005;</span> Rejected: not the same'}</span>
      <button class="link" data-undo="${esc(p.key)}">Undo</button>`
      : `<button class="btn small" data-yes="${esc(p.key)}">&#10003; Tick: same document</button>
         <button class="btn ghost small" data-no="${esc(p.key)}">&#10005; Reject: not the same</button>`;
  }
  return `<article class="pair ${st}" id="p-${esc(p.key.replace("|", "-"))}">
    <div class="ph"><span class="who">${esc(p.twob.supplier || p.books.supplier)}</span><span class="g">${esc(p.twob.gstin)}</span>
      ${p.kind ? `<span class="kindtag k-${p.kind.replace(/ /g, "-")}">${esc(KIND_WORDS[p.kind] || p.kind)}</span>` : ""}
      <span class="score">${esc(p.books.type)} &middot; score ${p.score.toFixed(2)}</span></div>
    <div class="sides">${sideRows(p)}</div>
    <div class="why"><b>Differences in words</b><ul>${p.reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul></div>
    ${act ? `<div class="pa">${act}</div>` : ""}
  </article>`;
}

function renderBucket() {
  const items = S.buckets[tab] || [];
  const el = $("#bucket");
  if (!items.length) { el.innerHTML = `<p class="more">Nothing in this bucket.</p>`; return; }
  if (tab === "Probable" || tab === "Mismatch" || tab === "Matched") {
    const kinds = [...new Set(items.map((p) => p.kind).filter(Boolean))];
    let list = kind === "all" ? items : items.filter((p) => p.kind === kind);
    let h = "";
    if (tab === "Probable") {
      const done = items.filter((p) => p.decision).length;
      h += `<div class="progress"><span id="prog">Reviewed ${done} of ${items.length}</span><span class="bar"><i style="width:${(100 * done / items.length).toFixed(1)}%"></i></span></div>`;
    }
    if (kinds.length > 1) h += `<div class="kinds">Show: <button class="chip ${kind === "all" ? "on" : ""}" data-kind="all">all ${items.length}</button>` +
      kinds.map((k) => `<button class="chip ${kind === k ? "on" : ""}" data-kind="${esc(k)}">${esc(KIND_WORDS[k] || k)} ${items.filter((p) => p.kind === k).length}</button>`).join("") + `</div>`;
    const cap = 60;
    h += list.slice(0, cap).map((p) => pairCard(p, tab === "Probable")).join("");
    if (list.length > cap) h += `<p class="more">Showing ${cap} of ${list.length}. All of them are in the workbook.</p>`;
    el.innerHTML = h;
    el.querySelectorAll("[data-kind]").forEach((b) => b.onclick = () => { kind = b.dataset.kind; renderBucket(); });
    el.querySelectorAll("[data-yes]").forEach((b) => b.onclick = () => decide(b.dataset.yes, "accepted"));
    el.querySelectorAll("[data-no]").forEach((b) => b.onclick = () => decide(b.dataset.no, "rejected"));
    el.querySelectorAll("[data-undo]").forEach((b) => b.onclick = () => decide(b.dataset.undo, "undo"));
    return;
  }
  const cap = 200;
  el.innerHTML = `<table class="list"><thead><tr><th>Supplier</th><th>Number</th><th>Date</th><th class="num">Taxable</th><th class="num">Tax</th><th>Why not paired</th></tr></thead><tbody>` +
    items.slice(0, cap).map((x) => `<tr><td>${esc(x.doc.supplier)}<br><span class="g" style="font-size:12px;color:var(--mute)">${esc(x.doc.gstin)}</span></td>
      <td>${esc(x.doc.number)}</td><td>${esc(x.doc.date)}</td><td class="num">${money(x.doc.taxable)}</td><td class="num">${money(x.doc.tax)}</td><td class="r">${esc(x.why)}</td></tr>`).join("") +
    `</tbody></table>` + (items.length > cap ? `<p class="more">Showing ${cap} of ${items.length}.</p>` : "");
}

async function decide(key, decision) {
  if (busy) return; busy = true;
  try {
    const r = await fetch("/api/decide", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({key, decision})});
    if (!r.ok) throw new Error((await r.json()).error);
    const p = S.buckets.Probable.find((x) => x.key === key);
    p.decision = decision === "undo" ? "" : decision;
    const y = window.scrollY;
    const fresh = await (await fetch("/api/state")).json();
    S.summary = fresh.summary; S.buckets["Only in books"] = fresh.buckets["Only in books"]; S.buckets["Only in 2B"] = fresh.buckets["Only in 2B"];
    const sum = document.getElementById("summary");
    if (sum) sum.outerHTML = summaryCard();
    document.getElementById("tabs").innerHTML = counts();
    document.querySelectorAll(".tab").forEach((b) => b.onclick = () => { tab = b.dataset.tab; kind = "all"; render(); });
    renderBucket(); updateState(); window.scrollTo(0, y);
  } finally { busy = false; }
}

function updateState() {
  const pr = S.buckets.Probable || [];
  const done = pr.filter((p) => p.decision).length, yes = pr.filter((p) => p.decision === "accepted").length;
  $("#state").innerHTML = pr.length ? `<b>${done} of ${pr.length}</b> probable matches reviewed: ${yes} ticked, ${done - yes} rejected. Not reviewed stay in the Probable sheet.`
    : "No probable matches to review.";
}

$("#finish").onclick = async () => {
  const b = $("#finish"); b.disabled = true; b.innerHTML = '<span class="spin"></span> Writing';
  try {
    const r = await (await fetch("/api/finish", {method: "POST", body: "{}"})).json();
    S = await (await fetch("/api/state")).json();
    S.final_path = r.workbook;
    render();
    $("#state").innerHTML = `<b>Written.</b> ${r.accepted} ticked, ${r.rejected} rejected, ${r.not_reviewed} not reviewed. Audit log next to it.`;
    window.scrollTo({top: 0, behavior: "smooth"});
  } finally { b.disabled = false; b.textContent = "Write final workbook"; }
};

async function renderEval() {
  const R = await (await fetch("/api/eval")).json();
  if (!R.headline) { $("#app").innerHTML = `<p class="more">No test result loaded.</p>`; return; }
  const h = R.headline, main = R.runs["tally+json"];
  const pct = (x) => (x * 100).toFixed(1);
  let html = `<h1>Test result, ${esc(R.date)}</h1>
    <p class="sub">Generated data: an invented company, ${h.books_rows} rows in the books, ${h.twob_docs} documents in 2B. The right answer is known because the generator wrote it.</p>
    <div class="caveat">This is made-up data with faults I planted. Real books will have faults I did not think of. Treat these numbers as a floor for what it can do, not a promise.</div>
    <div class="stats" id="stats">
      <div class="stat"><div class="n">${pct(h.precision)}<small>%</small></div><div class="l">Precision: suggested pairs that are right (${h.pairs_correct} of ${h.pairs_proposed})</div></div>
      <div class="stat"><div class="n">${pct(h.recall)}<small>%</small></div><div class="l">Recall: true pairs it found (${h.pairs_correct} of ${h.true_pairs})</div></div>
      <div class="stat dark"><div class="n">${h.matched_wrong}</div><div class="l">Wrong pairs put straight into Matched (of ${h.matched_pairs})</div></div>
      <div class="stat"><div class="n">${h.seconds}<small> s</small></div><div class="l">Read both files and match. ${h.rows_for_review} rows left for a person</div></div>
    </div>
    <section class="card"><h2>Each planted fault</h2><table class="list faults"><thead><tr><th>Fault</th><th>Expected bucket</th><th>Caught</th></tr></thead><tbody>`;
  for (const [f, meta] of Object.entries(R.faults)) {
    const pf = main.per_fault[f] || {n: 0, caught: 0};
    const w = pf.n ? 100 * pf.caught / pf.n : 0;
    html += `<tr><td><b>${esc(f.replace(/_/g, " "))}</b><br><span style="color:var(--mute);font-size:12.5px">${esc(meta.words)}</span></td><td>${esc(meta.expected)}</td>
      <td><div class="fbar"><b>${pf.caught} of ${pf.n}</b><span class="bar"><i class="${w < 100 ? "part" : ""}" style="width:${w}%"></i></span></div></td></tr>`;
  }
  html += `</tbody></table></section><h2 style="margin-top:18px" id="wrong">What it gets wrong</h2>`;
  for (const m of main.misses) {
    const b = m.books || {}, s = m.twob || {};
    html += `<div class="miss"><h3>${esc(m.fault.replace(/_/g, " "))}: expected ${esc(m.expected)}, got ${esc(m.got)}</h3>
      <div class="mg"><div><span>In books</span>${esc(b.number || "-")} &middot; ${esc(b.date || "")} &middot; taxable ${money(b.taxable)}</div>
      <div><span>In 2B</span>${esc(s.number || "-")} &middot; ${esc(s.date || "")} &middot; taxable ${money(s.taxable)}</div></div>
      ${m.note ? `<p style="margin:8px 0 0">${esc(m.note)}</p>` : ""}</div>`;
  }
  $("#app").innerHTML = html;
}

load();
