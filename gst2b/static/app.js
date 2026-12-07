// GSTR-2B reconciler app. Plain JavaScript, no build step. Talks only to the server on this computer.
"use strict";
const BUCKETS = ["Matched", "Probable", "Mismatch", "Only in books", "Only in 2B"];
const KIND_WORDS = {number: "number written differently", date: "date differs", rounding: "rounding difference",
  amendment: "amendment in 2B", value: "value", "tax head": "tax head", GSTIN: "GSTIN"};
const FIELD_ORDER = ["gstin", "number", "date", "taxable", "igst", "cgst", "sgst", "cess", "value", "doc_type", "supplier"];
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
let DATA = "";
let M = null, tab = "Probable", kind = "all", busy = false;   // month page state

function money(v) {
  if (v === null || v === undefined || v === "") return "";
  const neg = v < 0; v = Math.abs(Math.round(v * 100) / 100);
  let [w, f] = v.toFixed(2).split(".");
  if (w.length > 3) { let head = w.slice(0, -3), tail = w.slice(-3), parts = [];
    while (head.length > 2) { parts.unshift(head.slice(-2)); head = head.slice(0, -2); }
    if (head) parts.unshift(head); w = parts.concat([tail]).join(","); }
  return (neg ? "-" : "") + w + "." + f;
}
function pw(p) { const m = ["January","February","March","April","May","June","July","August","September","October","November","December"];
  return p && p.length === 6 ? `${m[+p.slice(0, 2) - 1]} ${p.slice(2)}` : p; }

async function api(path, body) {
  const opt = body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json", "X-Gst2b": "1"}, body: JSON.stringify(body)};
  const r = await fetch("/api/" + path, opt);
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || "Something went wrong.");
  return j;
}
async function upload(file) {
  const r = await fetch("/api/upload", {method: "POST", headers: {"X-Gst2b": "1", "X-Filename": encodeURIComponent(file.name)}, body: file});
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || "Upload failed.");
  return j;
}
function sample(on) { $("#sampleband").hidden = !on; }
function err(e) { return `<div class="msg bad" role="alert">${esc(e.message || e)}</div>`; }
function setMain(html) { $("#app").innerHTML = html; $("#actions").hidden = true; window.scrollTo(0, 0); }

// A drop zone: drop or choose files; each file is copied to the local server and handed to onFiles.
function dropzone(el, {multiple = false, accept = "", label, onFiles}) {
  el.classList.add("drop");
  el.innerHTML = `<button class="btn ghost small" type="button">Choose file${multiple ? "s" : ""}</button>
    <p>${esc(label)}</p><input type="file" ${multiple ? "multiple" : ""} accept="${esc(accept)}">`;
  const input = $("input", el);
  $("button", el).onclick = () => input.click();
  const go = async (files) => {
    if (!files.length) return;
    $("p", el).innerHTML = `<span class="spin"></span> Reading ${esc([...files].map((f) => f.name).join(", "))}`;
    try {
      const ups = [];
      for (const f of files) ups.push(await upload(f));
      $("p", el).innerHTML = `<span class="got">${esc(ups.map((u) => u.name).join(", "))}</span>`;
      await onFiles(ups);
    } catch (e) { $("p", el).innerHTML = esc(e.message); }
  };
  input.onchange = () => go([...input.files]);
  el.ondragover = (e) => { e.preventDefault(); el.classList.add("over"); };
  el.ondragleave = () => el.classList.remove("over");
  el.ondrop = (e) => { e.preventDefault(); el.classList.remove("over"); go([...e.dataTransfer.files]); };
}

// ------------------------------------------------------------------ router
async function route() {
  const h = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  sample(false);
  try {
    if (!h.length) return await home();
    if (h[0] === "new") return newClient();
    if (h[0] === "c" && h.length === 2) return await clientPage(h[1]);
    if (h[0] === "c" && h[2] === "columns") return await columnsPage(h[1]);
    if (h[0] === "c" && h[2] === "new") return await newMonth(h[1]);
    if (h[0] === "c" && h[2] === "m") return await monthPage(h[1], h[3]);
    location.hash = "#/";
  } catch (e) { setMain(err(e) + `<p><a href="#/">Back to clients</a></p>`); }
}
window.addEventListener("hashchange", route);

// ------------------------------------------------------------------ home
async function home() {
  const r = await api("clients");
  DATA = r.data;
  $("#foot").textContent = `Your data folder: ${r.data}. Everything is stored there, on this computer.`;
  let html = `<div class="rowh"><h1>Clients</h1>
    <button class="btn ghost" id="trysample">Try the sample month</button>
    <a class="btn" href="#/new">+ New client</a></div>`;
  if (!r.clients.length) {
    html += `<div class="empty" id="emptystate"><h2>No clients yet</h2>
      <p>Each client is one GSTIN. To add the first one you need:</p>
      <ol><li>the client's name and GSTIN,</li><li>one purchase register exported from their accounting software (Excel or CSV).</li></ol>
      <p>Then each month: the GSTR-2B file from the GST portal (the .json, or the Excel) and that month's purchase register.</p>
      <p>Not ready yet? <b>Try the sample month</b> runs the whole job on an invented company so you can see what you get.</p>
      <a class="btn" href="#/new">+ New client</a></div>`;
  } else {
    html += `<div class="clients" id="clients">` + r.clients.map((c) => {
      const last = c.months.length ? c.months[c.months.length - 1] : null;
      return `<article class="client" data-slug="${esc(c.slug)}">
        <div class="rowh" style="margin:0"><h2>${esc(c.name)}</h2>${c.sample ? '<span class="tagsample">Sample data</span>' : ""}</div>
        <span class="g">GSTIN ${esc(c.gstin)}</span>
        ${c.error ? `<div class="msg bad">${esc(c.error)}</div>` : ""}
        <div class="chips">${c.months.length ? c.months.map((m) => `<a class="mchip ${m.to_review ? "open" : ""}" href="#/c/${esc(c.slug)}/m/${m.period}">${esc(m.period_words)}${m.to_review ? " &middot; " + m.to_review + " to review" : " &middot; all reviewed"}</a>`).join("")
          : '<span class="hint" style="color:var(--mute);font-size:13px">No months done yet</span>'}</div>
        <div class="rev">${c.to_review ? `<b>${c.to_review}</b> probable matches still to review` : (last ? "Nothing left to review" : "")}</div>
        <div class="btns"><a class="btn small" href="#/c/${esc(c.slug)}/new">New month</a><a class="btn ghost small" href="#/c/${esc(c.slug)}">Open</a></div>
      </article>`;
    }).join("") + `</div>`;
  }
  setMain(html);
  sample(r.clients.some((c) => c.sample));
  $("#trysample").onclick = async (e) => {
    e.target.disabled = true; e.target.innerHTML = '<span class="spin"></span> Making the sample month';
    try { const s = await api("sample", {}); location.hash = `#/c/${s.slug}/m/${s.period}`; }
    catch (x) { $("#app").insertAdjacentHTML("afterbegin", err(x)); e.target.disabled = false; e.target.textContent = "Try the sample month"; }
  };
}

// ------------------------------------------------------------------ column mapping (shared)
// Renders the mapping table for a preview from the server. Calls onChange(columns) when a dropdown changes.
function mappingTable(pv, cols, detected) {
  const opts = (sel) => `<option value="">(not in this file)</option>` + pv.labels.map((l) => `<option ${l === sel ? "selected" : ""}>${esc(l)}</option>`).join("");
  const sampleFor = (label) => { const i = pv.labels.indexOf(label); if (i < 0) return ""; return pv.sample.slice(0, 3).map((r) => esc(r[i] || "-")).join("<br>"); };
  return `<table class="maptable" id="maptable"><thead><tr><th>Needed for matching</th><th>Column in your file</th><th>First rows of that column</th></tr></thead><tbody>` +
    pv.fields.map((f) => {
      const sel = cols[f.field] || "";
      const changed = detected && (detected[f.field] || "") !== sel;
      const miss = f.needed && !sel;
      return `<tr class="${changed ? "changed" : ""} ${miss ? "miss" : ""}" data-field="${f.field}"><td class="fw">${esc(f.words)}${f.needed ? "" : " <small>if you have it</small>"}${miss ? " <small>needed</small>" : ""}</td>
        <td><select class="map" data-field="${f.field}" aria-label="${esc(f.words)}">${opts(sel)}</select>${changed ? ' <small style="color:var(--green);font-weight:700">changed by you</small>' : ""}</td>
        <td class="sv">${sel ? sampleFor(sel) : ""}</td></tr>`;
    }).join("") + `</tbody></table>`;
}
function readResult(pv) {
  if (pv.error) return `<div class="msg bad" id="readres"><b>Not readable yet.</b> ${esc(pv.error)}</div>`;
  if (pv.missing && pv.missing.length) return `<div class="msg bad" id="readres"><b>Choose a column for every needed field.</b></div>`;
  const notes = [];
  if (pv.credit_notes) notes.push(`${pv.credit_notes} credit notes`);
  if (pv.debit_notes) notes.push(`${pv.debit_notes} debit notes`);
  return `<div class="msg ok" id="readres"><b>${pv.rows_read} rows read</b> with these columns${notes.length ? " (" + notes.join(", ") + ")" : ""}.
    ${pv.left_out.length ? `${pv.left_out.length} rows left out: ${esc(pv.left_out.slice(0, 3).join("; "))}${pv.left_out.length > 3 ? " ..." : ""}` : ""}</div>`;
}
// A mapping editor inside `el`. Returns a getter for the current choices.
function mappingEditor(el, token, pv0) {
  let cols = {...pv0.mapping}, detected = {...(pv0.detected || pv0.mapping)}, pv = pv0;
  const draw = () => {
    el.innerHTML = `<p class="sub">Found the headings in row ${pv.header_row}${pv.sheet ? ` of sheet "${esc(pv.sheet)}"` : ""}. Check each line. If a field is wrong, pick the right column.
      Nothing is guessed silently: what you see here is what will be used.</p>` + mappingTable(pv, cols, detected) + readResult(pv);
    $$("select.map", el).forEach((s) => s.onchange = async () => {
      cols[s.dataset.field] = s.value; if (!s.value) delete cols[s.dataset.field];
      const r = await api("preview-register", {token, columns: cols, sheet: pv0.sheet});
      pv = {...r.preview, fields: pv0.fields, labels: pv0.labels, sample: pv0.sample, header_row: pv0.header_row, sheet: pv0.sheet};
      draw();
    });
  };
  draw();
  return () => ({columns: cols, sheet: pv0.sheet});
}

// ------------------------------------------------------------------ new client
function newClient() {
  setMain(`<p class="crumbs"><a href="#/">Clients</a></p><h1>New client</h1>
    <p class="sub">One client is one GSTIN. You set the register columns once; every month after that uses them.</p>
    <div class="form"><div class="f"><label for="cname">Client name</label><input id="cname" autocomplete="off" placeholder="As you want to see it in the list"></div>
    <div class="f"><label for="cgstin">Client's GSTIN</label><input id="cgstin" autocomplete="off" maxlength="15" placeholder="15 characters"><span class="hint" id="ghint">The 2B you load later must be for this GSTIN.</span></div></div>
    <h2 style="margin-top:18px">Purchase register</h2>
    <p class="sub">Any export from the client's accounting software, as Excel (.xlsx) or CSV. One month is enough.</p>
    <div id="regdrop"></div><div id="mapping"></div><div id="saveerr"></div>
    <p><button class="btn" id="save" disabled>Save client</button></p>`);
  let token = null, getMap = null;
  const g = $("#cgstin");
  g.oninput = async () => {
    const v = g.value.trim();
    if (v.length < 15) { $("#ghint").className = "hint"; $("#ghint").textContent = "The 2B you load later must be for this GSTIN."; return; }
    const r = await api("check-gstin", {gstin: v});
    if (r.sample) sample(true);
    $("#ghint").className = "hint " + (r.problem ? "bad" : "ok");
    $("#ghint").textContent = r.problem ? r.problem : "GSTIN check character is right.";
  };
  dropzone($("#regdrop"), {accept: ".xlsx,.xlsm,.csv,.txt", label: "or drop the purchase register here", onFiles: async (ups) => {
    token = ups[0].token;
    const r = await api("preview-register", {token});
    if (r.preview.is_sample) sample(true);
    if (!r.preview.labels.length) { $("#mapping").innerHTML = err(r.preview.error || "No headings found."); return; }
    getMap = mappingEditor($("#mapping"), token, r.preview);
    $("#save").disabled = false;
  }});
  $("#save").onclick = async () => {
    $("#saveerr").innerHTML = "";
    try {
      const r = await api("clients", {name: $("#cname").value, gstin: g.value, token, mapping: getMap()});
      location.hash = `#/c/${r.slug}`;
    } catch (e) { $("#saveerr").innerHTML = err(e); }
  };
}

// ------------------------------------------------------------------ client page
async function clientPage(slug) {
  const c = await api(`clients/${slug}`);
  sample(c.sample);
  const rows = c.months.slice().reverse().map((m) => {
    const k = m.counts;
    const link = (n, label, cls = "") => `<a class="${cls}" href="/files/${esc(slug)}/${m.period}/${encodeURIComponent(n)}">${label}</a>`;
    return `<tr><td><a href="#/c/${esc(slug)}/m/${m.period}">${esc(m.period_words)}</a>${m.carry_used ? `<br><small>${m.carried} carried from ${esc(pw(m.carried_from))}</small>` : ""}</td>
      <td>${esc(m.run_at.replace("T", " "))}</td><td class="num">${k.Matched.books}</td><td class="num">${k.Probable.books}</td><td class="num">${k.Mismatch.books}</td>
      <td class="num">${k["Only in books"].books}</td><td class="num">${k["Only in 2B"]["2b"]}</td><td class="num"><b>${m.to_review}</b></td>
      <td>${m.finals.length ? link(m.finals[0], "Final workbook") + "<br>" : ""}${link(m.base + "_draft.xlsx", "Draft")} &middot; ${link(m.base + "_audit.json", "Audit log")}${m.decided ? " &middot; " + link(m.base + "_decisions.json", "Decisions") : ""}</td></tr>`;
  }).join("");
  setMain(`<p class="crumbs"><a href="#/">Clients</a></p>
    <div class="rowh"><h1>${esc(c.name)} <span style="font-weight:600;color:var(--mute);font-size:18px">GSTIN ${esc(c.gstin)}</span></h1>
    <a class="btn ghost" href="#/c/${esc(slug)}/columns">Columns</a><a class="btn" href="#/c/${esc(slug)}/new">New month</a></div>
    <h2>Months</h2>
    ${c.months.length ? `<table class="hist" id="hist"><thead><tr><th>Month</th><th>Run on</th><th class="num">Matched</th><th class="num">Probable</th><th class="num">Mismatch</th><th class="num">Only in books</th><th class="num">Only in 2B</th><th class="num">To review</th><th>Files</th></tr></thead><tbody>${rows}</tbody></table>`
      : `<div class="empty"><h2>No months yet</h2><p>Click <b>New month</b> and drop this month's GSTR-2B file and purchase register.</p></div>`}
    <p class="sub" style="margin-top:14px">Stored in ${esc(c.folder)}. The settings file there (gst2b.yaml) is the same one the command line uses.</p>`);
}

// ------------------------------------------------------------------ columns page
async function columnsPage(slug) {
  const [c, cur] = await Promise.all([api(`clients/${slug}`), api(`clients/${slug}/columns`)]);
  sample(c.sample);
  setMain(`<p class="crumbs"><a href="#/">Clients</a> / <a href="#/c/${esc(slug)}">${esc(c.name)}</a></p><h1>Columns of the purchase register</h1>
    <p class="sub">Use this when the export layout changes. Drop a new export to set the columns from it, or correct them on the file used last time (${esc(c.register_sample || "none")}).</p>
    <div id="regdrop"></div><div id="mapping"></div><div id="saveerr"></div><p><button class="btn" id="save">Save columns</button></p>`);
  let token = null, getMap = null;
  if (cur.preview) getMap = mappingEditor($("#mapping"), null, cur.preview);
  else $("#save").disabled = true;
  // corrections on the stored file are checked on save; a new file gets a live preview
  dropzone($("#regdrop"), {accept: ".xlsx,.xlsm,.csv,.txt", label: "or drop a new export here", onFiles: async (ups) => {
    token = ups[0].token;
    const r = await api("preview-register", {token});
    getMap = mappingEditor($("#mapping"), token, r.preview);
    $("#save").disabled = false;
  }});
  $("#save").onclick = async () => {
    try { await api(`clients/${slug}/columns`, {token, mapping: getMap()}); location.hash = `#/c/${slug}`; }
    catch (e) { $("#saveerr").innerHTML = err(e); }
  };
}

// ------------------------------------------------------------------ new month
async function newMonth(slug) {
  const c = await api(`clients/${slug}`);
  sample(c.sample);
  setMain(`<p class="crumbs"><a href="#/">Clients</a> / <a href="#/c/${esc(slug)}">${esc(c.name)}</a></p><h1>New month for ${esc(c.name)}</h1>
    <p class="sub">GSTIN ${esc(c.gstin)}. Your files are copied into this client's folder. The originals are not changed.</p>
    <h2>1. GSTR-2B from the GST portal</h2><div id="d2b"></div>
    <h2>2. Purchase register for the same month</h2><div id="dreg"></div>
    <div id="checks"></div>`);
  let twob = [], reg = null;
  const check = async () => {
    if (!twob.length && !reg) return;
    $("#checks").innerHTML = '<p class="reading"><span class="spin"></span> Checking the files</p>';
    const r = await api(`clients/${slug}/check`, {twob, register: reg});
    let h = `<h2>3. Checks</h2><div class="checks" id="checkboxes">`;
    if (r.twob) h += `<div class="check"><h3>GSTR-2B</h3><div class="big">${esc(r.twob.period_words)}</div>
      <div>GSTIN ${esc(r.twob.gstin)} ${r.twob.gstin_ok ? '<span class="ok1">&#10003; same as the client</span>' : "<b>not this client's GSTIN</b>"}</div>
      <div>${r.twob.documents} documents to match: ${Object.entries(r.twob.sections).map(([k, v]) => `${esc(k)} ${v}`).join(", ")}</div></div>`;
    if (r.register) h += `<div class="check"><h3>Purchase register</h3><div class="big">${r.register.rows} rows</div>
      <div>Invoice dates ${esc(r.register.first_date)} to ${esc(r.register.last_date)}</div>
      <div>${r.register.left_out.length ? `${r.register.left_out.length} rows left out (no GSTIN or set to skip)` : "No rows left out"}</div></div>`;
    h += `</div>`;
    h += r.problems.map((p) => `<div class="msg bad" role="alert">${esc(p)}${r.register_error && p.includes("register") ? ` <a style="color:var(--mint)" href="#/c/${esc(slug)}/columns">Fix the columns</a>` : ""}</div>`).join("");
    h += r.notes.map((n) => `<div class="msg note">${esc(n)}</div>`).join("");
    if (r.carry) {
      const docs = r.carry.documents;
      h += `<div class="carry" id="carry"><label class="sw"><input type="checkbox" class="switch" id="carrysw" ${docs.length ? "checked" : "disabled"}>
        Bring in ${docs.length} documents still "Only in books" from ${esc(r.carry.from_words)} (tax ${money(r.carry.tax)})</label>
        <p class="sub" style="margin:6px 0 0">Suppliers often file late. These are matched again this month and marked <span class="carried">carried</span>. From ${esc(r.carry.workbook)}.</p>
        <ul>${docs.slice(0, 30).map((d) => `<li>${esc(d.supplier)}: ${esc(d.number)} dated ${esc(d.date)}, tax ${money(d.tax)}</li>`).join("")}${docs.length > 30 ? `<li>and ${docs.length - 30} more</li>` : ""}</ul></div>`;
    } else if (r.twob) h += `<div class="msg note">No earlier month for this client, so nothing is carried forward.</div>`;
    h += `<p><button class="btn big" id="run" ${r.ok ? "" : "disabled"}>Match ${r.twob ? esc(r.twob.period_words) : ""}</button></p><div id="runerr"></div>`;
    $("#checks").innerHTML = h;
    if (r.ok) $("#run").onclick = async (e) => {
      e.target.disabled = true; e.target.innerHTML = '<span class="spin"></span> Matching';
      try {
        const sw = $("#carrysw");
        const res = await api(`clients/${slug}/months`, {twob, register: reg, carry: sw ? sw.checked : false});
        location.hash = `#/c/${slug}/m/${res.period}`;
      } catch (x) { $("#runerr").innerHTML = err(x); e.target.disabled = false; e.target.textContent = "Match"; }
    };
  };
  dropzone($("#d2b"), {multiple: true, accept: ".json,.xlsx,.zip", label: "or drop the GSTR-2B .json (or the 2B Excel) here. A big 2B in several .json files: drop them all.",
    onFiles: async (ups) => { twob = ups.map((u) => u.token); await check(); }});
  dropzone($("#dreg"), {accept: ".xlsx,.xlsm,.csv,.txt", label: "or drop the purchase register here",
    onFiles: async (ups) => { reg = ups[0].token; await check(); }});
}

// ------------------------------------------------------------------ month page
function summaryCard() {
  const s = M.summary, b = s.buckets, tb = s.books_total, t2 = s["2b_total"];
  const rows = BUCKETS.map((k) => `<tr><td><span class="bk"><i class="dot ${k.replace(/ /g, "-")}"></i>${k}</span></td>
    <td>${b[k].books.count}</td><td>${money(b[k].books.tax)}</td><td>${b[k]["2b"].count}</td><td>${money(b[k]["2b"].tax)}</td></tr>`).join("");
  return `<section class="card" id="summary"><h2>Summary</h2>
    <table class="sum"><thead><tr><th>Bucket</th><th>Books documents</th><th>Books tax</th><th>2B documents</th><th>2B tax</th></tr></thead>
    <tbody>${rows}<tr class="total"><td>Total</td><td>${tb.count}</td><td>${money(tb.tax)}</td><td>${t2.count}</td><td>${money(t2.tax)}</td></tr></tbody></table>
    ${s.ties_out ? `<div class="tie" id="tie"><span class="ok">&#10003;</span><span><b>Totals tie out.</b> Every document from both files is in exactly one bucket. Ticked probable matches count as Matched. The workbook has these same numbers.</span></div>`
      : `<div class="tie bad"><b>Totals do not tie out.</b> Please report this.</div>`}
    <div class="taxline"><div><span>Tax in books</span><b>${money(tb.tax)}</b></div><div><span>Tax in 2B</span><b>${money(t2.tax)}</b></div>
      <div><span>Books minus 2B</span><b>${money(tb.tax - t2.tax)}</b></div></div></section>`;
}
function counts() {
  const b = M.summary.buckets;
  const n = (k) => k === "Probable" ? M.buckets.Probable.length : k === "Only in 2B" ? b[k]["2b"].count : b[k].books.count;
  return BUCKETS.map((k) => `<button class="tab ${k === tab ? "on" : ""}" data-tab="${k}"><i class="dot ${k.replace(/ /g, "-")}"></i>${k}<b>${n(k)}</b></button>`).join("") +
    `<button class="tab ${tab === "Follow-up" ? "on" : ""}" data-tab="Follow-up">Supplier follow-up<b>${M.followups.length}</b></button>`;
}
function sideRows(p) {
  const f = [["GSTIN", "gstin"], ["Number", "number"], ["Date", "date"], ["Taxable", "taxable", 1], ["IGST", "igst", 1], ["CGST", "cgst", 1], ["SGST", "sgst", 1], ["Total tax", "tax", 1]];
  let h = `<div class="colh"></div><div class="colh">In your books${p.books.carried ? ' <span class="carried">carried</span>' : ""}</div><div class="colh">In GSTR-2B</div>`;
  for (const [lab, k, isMoney] of f) {
    const d = p.differs.includes(k) ? " diff" : "";
    h += `<div class="lab">${lab}</div><div class="v${d}">${esc(isMoney ? money(p.books[k]) : p.books[k])}</div><div class="v${d}">${esc(isMoney ? money(p.twob[k]) : p.twob[k])}</div>`;
  }
  return h;
}
function pairCard(p, decide) {
  const st = p.decision || "";
  let act = "";
  if (decide) act = st ? `<span class="decided">${st === "accepted" ? '<span class="tick">&#10003;</span> Ticked: same document' : '<span class="x">&#10005;</span> Rejected: not the same'}</span> <button class="link" data-undo="${esc(p.key)}">Undo</button>`
    : `<button class="btn small" data-yes="${esc(p.key)}">&#10003; Tick: same document</button><button class="btn ghost small" data-no="${esc(p.key)}">&#10005; Reject: not the same</button>`;
  return `<article class="pair ${st}" id="p-${esc(p.key.replace("|", "-"))}">
    <div class="ph"><span class="who">${esc(p.twob.supplier || p.books.supplier)}</span><span class="g">${esc(p.twob.gstin)}</span>
      ${p.kind ? `<span class="kindtag k-${p.kind.replace(/ /g, "-")}">${esc(KIND_WORDS[p.kind] || p.kind)}</span>` : ""}
      <span class="score">${esc(p.books.type)} &middot; score ${p.score.toFixed(2)}</span></div>
    <div class="sides">${sideRows(p)}</div>
    <div class="why"><b>Differences in words</b><ul>${p.reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul></div>
    ${act ? `<div class="pa">${act}</div>` : ""}</article>`;
}
function renderBucket() {
  const el = $("#bucket");
  if (tab === "Follow-up") {
    el.innerHTML = `<p class="sub">One draft note per supplier, for the documents in Only in books and Mismatch. Copy one if you want to send it yourself. This tool sends nothing.</p>` +
      (M.followups.length ? M.followups.map((f, i) => `<article class="fu" id="fu-${i}"><div class="ph"><span class="who">${esc(f.name)}</span><span class="g">${esc(f.gstin)}</span>
        <span class="score">${f.count} document${f.count === 1 ? "" : "s"} &middot; tax ${money(f.tax)}</span>
        <button class="btn small" data-copy="${i}">Copy note</button></div><pre>${esc(f.note)}</pre></article>`).join("") : `<p class="more">No supplier needs a note this month.</p>`);
    $$("[data-copy]", el).forEach((b) => b.onclick = () => copyNote(b, M.followups[+b.dataset.copy].note));
    return;
  }
  const items = M.buckets[tab] || [];
  if (!items.length) { el.innerHTML = `<p class="more">Nothing in this bucket.</p>`; return; }
  if (tab === "Probable" || tab === "Mismatch" || tab === "Matched") {
    const kinds = [...new Set(items.map((p) => p.kind).filter(Boolean))];
    const carried = items.filter((p) => p.books.carried).length;
    let list = kind === "all" ? items : kind === "carried" ? items.filter((p) => p.books.carried) : items.filter((p) => p.kind === kind);
    let h = "";
    if (tab === "Probable") {
      const done = items.filter((p) => p.decision).length;
      h += `<div class="progress"><span id="prog">Reviewed ${done} of ${items.length}</span><span class="bar"><i style="width:${(100 * done / items.length).toFixed(1)}%"></i></span></div>`;
    }
    if (kinds.length > 1 || carried) h += `<div class="kinds">Show: <button class="chip ${kind === "all" ? "on" : ""}" data-kind="all">all ${items.length}</button>` +
      kinds.map((k) => `<button class="chip ${kind === k ? "on" : ""}" data-kind="${esc(k)}">${esc(KIND_WORDS[k] || k)} ${items.filter((p) => p.kind === k).length}</button>`).join("") +
      (carried ? `<button class="chip ${kind === "carried" ? "on" : ""}" data-kind="carried">carried from last month ${carried}</button>` : "") + `</div>`;
    const cap = 60;
    h += list.slice(0, cap).map((p) => pairCard(p, tab === "Probable")).join("");
    if (list.length > cap) h += `<p class="more">Showing ${cap} of ${list.length}. All of them are in the workbook.</p>`;
    el.innerHTML = h;
    $$("[data-kind]", el).forEach((b) => b.onclick = () => { kind = b.dataset.kind; renderBucket(); });
    $$("[data-yes]", el).forEach((b) => b.onclick = () => decide(b.dataset.yes, "accepted"));
    $$("[data-no]", el).forEach((b) => b.onclick = () => decide(b.dataset.no, "rejected"));
    $$("[data-undo]", el).forEach((b) => b.onclick = () => decide(b.dataset.undo, "undo"));
    return;
  }
  const cap = 300;
  el.innerHTML = `<table class="list"><thead><tr><th>Supplier</th><th>Number</th><th>Date</th><th class="num">Taxable</th><th class="num">Tax</th><th>Why not paired</th></tr></thead><tbody>` +
    items.slice(0, cap).map((x) => `<tr><td>${esc(x.doc.supplier)}<br><span style="font-size:12px;color:var(--mute)">${esc(x.doc.gstin)}</span></td>
      <td>${esc(x.doc.number)}${x.doc.carried ? '<span class="carried">carried</span>' : ""}</td><td>${esc(x.doc.date)}</td><td class="num">${money(x.doc.taxable)}</td><td class="num">${money(x.doc.tax)}</td><td style="color:var(--mute);font-size:12.5px">${esc(x.why)}</td></tr>`).join("") +
    `</tbody></table>` + (items.length > cap ? `<p class="more">Showing ${cap} of ${items.length}.</p>` : "");
}
async function copyNote(btn, text) {
  try { await navigator.clipboard.writeText(text); }
  catch (e) { const t = document.createElement("textarea"); t.value = text; document.body.appendChild(t); t.select(); document.execCommand("copy"); t.remove(); }
  btn.textContent = "Copied"; setTimeout(() => { btn.textContent = "Copy note"; }, 1800);
}
function filesBar() {
  const m = M.month, base = `/files/${esc(M.client.slug)}/${m.period}/`;
  return `<div class="files" id="files">${M.final_name ? `<a class="final" href="${base}${encodeURIComponent(M.final_name)}" download>&#8595; Final workbook</a>` : ""}
    <a href="${base}${encodeURIComponent(m.base + "_draft.xlsx")}" download>&#8595; Draft workbook</a>
    <a href="${base}${encodeURIComponent(m.base + "_audit.json")}" download>&#8595; Audit log</a>
    ${M.decided ? `<a href="${base}${encodeURIComponent(m.base + "_decisions.json")}" download>&#8595; Decisions</a>` : ""}</div>`;
}
async function monthPage(slug, period) {
  M = await api(`clients/${slug}/months/${period}`);
  tab = M.buckets.Probable.filter((p) => !p.decision).length ? "Probable" : "Matched"; kind = "all";
  renderMonth();
}
function renderMonth() {
  sample(M.client.sample);
  const m = M.month;
  let html = `<p class="crumbs"><a href="#/">Clients</a> / <a href="#/c/${esc(M.client.slug)}">${esc(M.client.name)}</a></p>
    <h1>GSTR-2B ${esc(M.meta.period_words)} <span style="font-weight:600;color:var(--mute)">GSTIN ${esc(M.meta.gstin)}</span></h1>
    <p class="sub">${esc((M.meta.twob_files || []).join(", "))} against ${esc(M.meta.books_file)}${m.carry_used ? `, plus ${m.carried} documents carried from ${esc(pw(m.carried_from))}` : ""}.
    The tool says matched or not matched. It does not decide whether credit can be claimed, and it files nothing.</p>`;
  if (M.final_name) html += `<div class="done" id="done"><b>Final workbook written:</b> ${esc(M.final_name)}</div>`;
  html += filesBar() + summaryCard() + `<div class="tabs" id="tabs">${counts()}</div><div id="bucket"></div>`;
  $("#app").innerHTML = html;
  $$(".tab").forEach((b) => b.onclick = () => { tab = b.dataset.tab; kind = "all"; renderMonth(); });
  renderBucket(); updateState();
  $("#actions").hidden = false;
}
async function decide(key, decision) {
  if (busy) return; busy = true;
  try {
    await api(`clients/${M.client.slug}/months/${M.month.period}/decide`, {key, decision});
    const y = window.scrollY, keepTab = tab, keepKind = kind;
    M = await api(`clients/${M.client.slug}/months/${M.month.period}`);
    tab = keepTab; kind = keepKind;
    $("#summary").outerHTML = summaryCard();
    $("#tabs").innerHTML = counts();
    $$(".tab").forEach((b) => b.onclick = () => { tab = b.dataset.tab; kind = "all"; renderMonth(); });
    renderBucket(); updateState(); window.scrollTo(0, y);
  } catch (e) { alert(e.message); } finally { busy = false; }
}
function updateState() {
  const pr = M.buckets.Probable || [];
  const done = pr.filter((p) => p.decision).length, yes = pr.filter((p) => p.decision === "accepted").length;
  $("#state").innerHTML = pr.length ? `<b>${done} of ${pr.length}</b> probable matches reviewed: ${yes} ticked, ${done - yes} rejected. Not reviewed ones stay in the Probable sheet.` : "No probable matches to review.";
}
$("#finish").onclick = async () => {
  const b = $("#finish"); b.disabled = true; b.innerHTML = '<span class="spin"></span> Writing';
  try {
    const r = await api(`clients/${M.client.slug}/months/${M.month.period}/finish`, {});
    M = await api(`clients/${M.client.slug}/months/${M.month.period}`);
    renderMonth();
    $("#state").innerHTML = `<b>Written.</b> ${r.accepted} ticked, ${r.rejected} rejected, ${r.not_reviewed} not reviewed. Download it above.`;
    window.scrollTo({top: 0, behavior: "smooth"});
  } catch (e) { alert(e.message); } finally { b.disabled = false; b.textContent = "Write final workbook"; }
};

route();
