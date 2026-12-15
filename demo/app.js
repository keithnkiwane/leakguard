/* LeakGuard static demo. Reads data/demo.json (exported by scripts/export_demo.py). Read-only: no approvals. */
"use strict";
let D = null;
const LEAK_TYPES = ["unbilled_usage", "interconnect_bypass", "misrating", "prepaid_mismatch", "float_mismatch", "commission_abuse"];
const REPO = "https://github.com/keithnkiwane/leakguard";

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const usd = (x) => "$" + Number(x).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const pct = (x) => (x === null || x === undefined ? "n/a" : (100 * x).toFixed(1) + "%");
const label = (s) => String(s).replace(/_/g, " ");
const $ = (sel) => document.querySelector(sel);
const num = (x) => Number(x).toLocaleString("en-US");

function route() {
  const [view, arg] = location.hash.replace(/^#/, "").split("/");
  return { view: ["overview", "findings", "evidence", "evaluation"].includes(view) ? view : "overview", arg };
}

/* ---------- charts (plain SVG) ---------- */
function hbar(obj, color, left = 150) {
  const entries = Object.entries(obj);
  const max = Math.max(...entries.map((e) => e[1]), 1);
  const rowH = 30, width = 560;
  const rows = entries.map(([k, v], i) => {
    const w = (width - left - 90) * v / max, y = i * rowH;
    return '<text x="' + (left - 8) + '" y="' + (y + 19) + '" text-anchor="end">' + esc(label(k)) + '</text>' +
      '<rect x="' + left + '" y="' + (y + 6) + '" width="' + w.toFixed(1) + '" height="18" fill="' + color + '"></rect>' +
      '<text x="' + (left + w + 6).toFixed(1) + '" y="' + (y + 19) + '">' + num(Math.round(v)) + '</text>';
  }).join("");
  return '<svg viewBox="0 0 ' + width + ' ' + entries.length * rowH + '" width="100%" role="img">' + rows + '</svg>';
}

function groupedBars(cats, series) {
  const W = 720, H = 300, left = 40, bottom = 70, top = 10;
  const pw = W - left - 10, ph = H - top - bottom, gw = pw / cats.length, bw = (gw - 20) / series.length;
  let out = "";
  for (let p = 0; p <= 1.0001; p += 0.25) {
    const y = top + ph * (1 - p);
    out += '<line x1="' + left + '" y1="' + y + '" x2="' + (W - 10) + '" y2="' + y + '" stroke="#e1e5ea"></line><text x="' + (left - 6) + '" y="' + (y + 4) + '" text-anchor="end">' + Math.round(p * 100) + '%</text>';
  }
  cats.forEach((c, i) => {
    series.forEach((s, j) => {
      const v = s.values[i] || 0, h = ph * v, x = left + i * gw + 10 + j * bw;
      out += '<rect x="' + x.toFixed(1) + '" y="' + (top + ph - h).toFixed(1) + '" width="' + (bw - 3).toFixed(1) + '" height="' + h.toFixed(1) + '" fill="' + s.color + '"><title>' + esc(s.name) + ' ' + esc(c) + ': ' + pct(v) + '</title></rect>';
    });
    const tx = left + i * gw + gw / 2;
    out += '<text transform="translate(' + tx + ',' + (top + ph + 14) + ') rotate(-25)" text-anchor="end">' + esc(label(c)) + '</text>';
  });
  series.forEach((s, j) => {
    out += '<rect x="' + (left + j * 130) + '" y="' + (H - 14) + '" width="11" height="11" fill="' + s.color + '"></rect><text x="' + (left + j * 130 + 16) + '" y="' + (H - 4) + '">' + esc(s.name) + '</text>';
  });
  return '<svg viewBox="0 0 ' + W + ' ' + H + '" width="100%" role="img">' + out + '</svg>';
}

function table(rows, cols) {
  if (!rows.length) return '<p class="muted">No rows.</p>';
  const head = cols.map((c) => '<th class="' + (c.num ? "num" : "") + '">' + esc(c.label) + '</th>').join("");
  const body = rows.map((r) => "<tr>" + cols.map((c) => '<td class="' + (c.num ? "num" : "") + '">' + (c.fmt ? c.fmt(r[c.key], r) : esc(r[c.key])) + '</td>').join("") + "</tr>").join("");
  return '<div class="table-wrap"><table><thead><tr>' + head + '</tr></thead><tbody>' + body + '</tbody></table></div>';
}

/* ---------- views ---------- */
function overview() {
  const m = D.metrics;
  const status = Object.entries(m.tickets_by_status).map(([s, n]) => '<tr><td><span class="pill ' + esc(s) + '">' + esc(s) + '</span></td><td class="num">' + num(n) + '</td></tr>').join("");
  return '<h1>Money at risk</h1>' +
  '<div class="cards">' +
    '<div class="card"><div class="label">Estimated money at risk</div><div class="value">' + usd(m.money_at_risk_usd) + '</div></div>' +
    '<div class="card"><div class="label">Findings</div><div class="value">' + num(m.findings_total) + '</div></div>' +
    '<div class="card"><div class="label">Recovered to date (approved/sent)</div><div class="value">' + usd(m.recovered_to_date_usd) + '</div></div>' +
    '<div class="card"><div class="label">Pending recovery (draft tickets)</div><div class="value">' + usd(m.pending_recovery_usd) + '</div></div>' +
  '</div>' +
  '<div class="grid2">' +
    '<div><h2>Money at risk by leak type (USD)</h2>' + hbar(m.money_at_risk_by_leak_type, "#1f4e79") + '</div>' +
    '<div><h2>Findings by priority</h2>' + hbar(m.findings_by_priority, "#b5651d", 40) +
      '<h2>Tickets by status</h2><table><thead><tr><th>status</th><th class="num">tickets</th></tr></thead><tbody>' + status + '</tbody></table></div>' +
  '</div>' +
  '<p class="muted">Priority bands by estimated loss: P1 &gt;= 100 USD, P2 &gt;= 25, P3 &gt;= 5, else P4. Recovered to date includes approvals made by "Demo Reviewer" on synthetic tickets in the local app, only to populate the page.</p>';
}

const fstate = { leak: "all", prio: "all", status: "all", sort: "loss_desc" };
function findings() {
  const opts = (vals, cur) => vals.map((v) => '<option value="' + esc(v) + '"' + (v === cur ? " selected" : "") + '>' + esc(label(v)) + '</option>').join("");
  return '<h1>Top findings</h1>' +
  '<div class="filters">' +
    '<label>Leak type<select id="f-leak">' + opts(["all", ...LEAK_TYPES], fstate.leak) + '</select></label>' +
    '<label>Priority<select id="f-prio">' + opts(["all", "P1", "P2", "P3", "P4"], fstate.prio) + '</select></label>' +
    '<label>Status<select id="f-status">' + opts(["all", "draft", "approved", "rejected", "sent", "no_ticket"], fstate.status) + '</select></label>' +
    '<label>Sort<select id="f-sort">' + opts(["loss_desc", "loss_asc", "confidence_desc"], fstate.sort) + '</select></label>' +
  '</div>' +
  '<p id="f-count" class="muted"></p><div id="f-table"></div>' +
  '<p class="muted">The demo holds the top ' + D.top_findings.length + ' findings by estimated loss. Rows marked "detail" open the evidence view.</p>';
}
function drawFindings() {
  let rows = D.top_findings.filter((r) => (fstate.leak === "all" || r.leak_type === fstate.leak) && (fstate.prio === "all" || r.priority === fstate.prio) && (fstate.status === "all" || r.status === fstate.status));
  const key = { loss_desc: "estimated_loss_usd", loss_asc: "estimated_loss_usd", confidence_desc: "confidence" }[fstate.sort];
  rows = rows.slice().sort((a, b) => (fstate.sort === "loss_asc" ? a[key] - b[key] : b[key] - a[key]));
  $("#f-count").textContent = rows.length + " of the top " + D.top_findings.length + " findings match (" + num(D.metrics.findings_total) + " findings in total).";
  const body = rows.map((r) => {
    const has = !!D.details[r.id];
    return '<tr class="' + (has ? "clickable" : "") + '"' + (has ? ' data-id="' + esc(r.id) + '"' : "") + '><td>' + esc(r.id) + (has ? ' <span class="pill">detail</span>' : "") + '</td><td>' + esc(r.leak_type) + '</td><td>' + esc(r.priority) + '</td>' +
      '<td><span class="pill ' + esc(r.status) + '">' + esc(r.status) + '</span></td><td class="num">' + Number(r.estimated_loss_usd).toFixed(2) + '</td><td class="num">' + Number(r.confidence).toFixed(2) + '</td>' +
      '<td class="num">' + num(r.n_affected) + '</td><td>' + esc(r.title) + '</td></tr>';
  }).join("");
  $("#f-table").innerHTML = '<div class="table-wrap"><table><thead><tr><th>id</th><th>leak type</th><th>priority</th><th>status</th><th class="num">loss (USD)</th><th class="num">confidence</th><th class="num">affected</th><th>title</th></tr></thead><tbody>' + body + '</tbody></table></div>';
  document.querySelectorAll("#f-table tr[data-id]").forEach((tr) => tr.addEventListener("click", () => { location.hash = "evidence/" + tr.dataset.id; }));
}
function bindFindings() {
  for (const [id, k] of [["f-leak", "leak"], ["f-prio", "prio"], ["f-status", "status"], ["f-sort", "sort"]]) {
    $("#" + id).addEventListener("change", (e) => { fstate[k] = e.target.value; drawFindings(); });
  }
  drawFindings();
}

function kv(obj) {
  return '<dl class="kv">' + Object.entries(obj).map(([k, v]) => '<dt>' + esc(label(k)) + '</dt><dd>' + esc(typeof v === "object" ? JSON.stringify(v) : v) + '</dd>').join("") + '</dl>';
}
function rowsTable(rows) {
  if (!rows || !rows.length) return '<p class="muted">No rows.</p>';
  return table(rows, Object.keys(rows[0]).map((k) => ({ key: k, label: k, fmt: (v) => esc(v === null ? "" : v) })));
}
function evidence(arg) {
  const ids = Object.keys(D.details);
  const id = D.details[arg] ? arg : ids[0];
  const d = D.details[id], f = d.finding, ev = d.evidence, t = d.ticket;
  const pick = ids.map((x) => '<option value="' + esc(x) + '"' + (x === id ? " selected" : "") + '>' + esc(x) + ' - ' + esc(label(D.details[x].finding.leak_type)) + '</option>').join("");
  let html = '<h1>Evidence and ticket</h1>' +
  '<div class="detail-pick"><label>Representative finding <select id="d-pick">' + pick + '</select></label>' +
    '<span class="muted">' + ids.length + ' findings exported, one or two per leak type.</span></div>' +
  '<div class="cards">' +
    '<div class="card"><div class="label">Estimated loss</div><div class="value">' + usd(f.estimated_loss_usd) + '</div></div>' +
    '<div class="card"><div class="label">Priority</div><div class="value">' + esc(f.priority) + '</div></div>' +
    '<div class="card"><div class="label">Confidence</div><div class="value">' + Number(f.confidence).toFixed(2) + '</div></div>' +
    '<div class="card"><div class="label">Ticket status</div><div class="value">' + esc(f.status) + '</div></div>' +
  '</div>' +
  '<p class="muted">' + esc(f.leak_type) + ' | ' + num(f.n_affected) + ' affected records | sample ids: ' + esc(d.affected_ids_sample.slice(0, 5).join(", ")) + '</p>' +
  '<div class="grid2">' +
    '<div><h2>Detector evidence</h2>' + kv(ev.summary) + '<h2>Detector SQL</h2>' + ev.queries.map((q) => '<pre>' + esc(q) + '</pre>').join("") + '</div>' +
    '<div><h2>Source rows (whitelisted columns)</h2><p class="muted">table: ' + esc(ev.source_table) + '</p>' + rowsTable(ev.source_rows) +
      (ev.bank_rows && ev.bank_rows.length ? '<h2>Matching bank ledger rows</h2>' + rowsTable(ev.bank_rows) : "") + '</div>' +
  '</div>';
  if (!t) return html + '<p class="note">No ticket drafted for this finding.</p>';
  html += '<h2>' + esc(t.title) + '</h2>' +
    '<p><strong>Owner:</strong> ' + esc(t.owner_team) + '<br><strong>Root cause:</strong> ' + esc(t.root_cause) + '</p>' +
    '<strong>Recommended steps</strong><ol class="steps">' + t.steps.map((s) => '<li>' + esc(s) + '</li>').join("") + '</ol>' +
    '<p class="muted">Estimated recovery ' + usd(t.estimated_recovery_usd) + ' (' + esc(t.recovery_basis) + '). Drafted by ' + esc(t.provider) + '/' + esc(t.model) + '.</p>';
  if (t.status !== "draft") html += '<p><span class="pill ' + esc(t.status) + '">' + esc(t.status) + '</span> by ' + esc(t.decided_by) + ' at ' + esc(t.decided_ts) + '. Note: ' + esc(t.decision_note || "-") + '</p>';
  html += '<h2>Human decision</h2>' +
    '<div class="note">Approvals are disabled in this read-only demo. In the real app, only a <strong>named human</strong> can approve or reject a ticket (machine names are refused), a ticket can be decided once, and every decision is recorded in the append-only, hash-chained audit log.</div>' +
    '<div class="filters"><label>Approver name<input disabled placeholder="disabled in demo"></label><label>Note<input disabled placeholder="disabled in demo"></label></div>' +
    '<div class="actions"><button class="primary" disabled>Approve</button><button disabled>Reject</button></div>';
  return html;
}
function bindEvidence() {
  $("#d-pick").addEventListener("change", (e) => { location.hash = "evidence/" + e.target.value; });
}

let evalDs = null;
function evaluation() {
  const names = Object.keys(D.evals);
  if (!evalDs || !names.includes(evalDs)) evalDs = names.includes("holdout") ? "holdout" : names[0];
  const nice = { default: "default", hard_dev: "hard (dev set)", holdout: "holdout (scored once, after detector freeze)" };
  const radios = names.map((n) => '<label><input type="radio" name="ds" value="' + esc(n) + '"' + (n === evalDs ? " checked" : "") + '> ' + esc(nice[n] || n) + '</label>').join("");
  return '<h1>Evaluation against ground truth</h1><div class="radio">' + radios + '</div><div id="eval-body"></div>' +
    '<p class="muted">Record-level metrics; definitions and the dev/holdout method are in evals/README.md in the <a href="' + REPO + '">repository</a>.</p>';
}
function drawEval() {
  const r = D.evals[evalDs];
  const rows = [];
  for (const lt of LEAK_TYPES) for (const [sys, name] of [["baseline", "naive baseline"], ["leakguard", "LeakGuard"]]) {
    const x = r[sys].by_leak_type[lt];
    rows.push({ lt, name, p: pct(x.precision), rc: pct(x.recall), fpr: (100 * x.fpr).toFixed(3) + "%", c: pct(x.caught_loss_pct) });
  }
  $("#eval-body").innerHTML = '<div class="cards" style="grid-template-columns:repeat(3,1fr)">' +
      '<div class="card"><div class="label">True loss in this dataset</div><div class="value">' + usd(r.total_true_loss_usd) + '</div></div>' +
      '<div class="card"><div class="label">Caught: naive baseline</div><div class="value">' + pct(r.baseline.caught_loss_pct) + '</div></div>' +
      '<div class="card"><div class="label">Caught: LeakGuard</div><div class="value">' + pct(r.leakguard.caught_loss_pct) + '</div></div></div>' +
    '<h2>Baseline vs LeakGuard</h2>' + table(rows, [{ key: "lt", label: "leak type" }, { key: "name", label: "system" }, { key: "p", label: "precision" }, { key: "rc", label: "recall" }, { key: "fpr", label: "false-positive rate" }, { key: "c", label: "caught loss" }]) +
    '<h2>Recall by leak type</h2>' + groupedBars(LEAK_TYPES, [
      { name: "baseline", color: "#b0b7c3", values: LEAK_TYPES.map((lt) => r.baseline.by_leak_type[lt].recall) },
      { name: "LeakGuard", color: "#1f4e79", values: LEAK_TYPES.map((lt) => r.leakguard.by_leak_type[lt].recall) }]);
}
function bindEval() {
  document.querySelectorAll('input[name="ds"]').forEach((el) => el.addEventListener("change", (e) => { evalDs = e.target.value; drawEval(); }));
  drawEval();
}

function render() {
  const { view, arg } = route();
  document.querySelectorAll(".side a[data-view]").forEach((a) => a.classList.toggle("active", a.dataset.view === view));
  const main = $("#main");
  if (view === "overview") main.innerHTML = overview();
  if (view === "findings") { main.innerHTML = findings(); bindFindings(); }
  if (view === "evidence") { main.innerHTML = evidence(arg); bindEvidence(); }
  if (view === "evaluation") { main.innerHTML = evaluation(); bindEval(); }
  window.scrollTo(0, 0);
}

fetch("data/demo.json").then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }).then((d) => {
  D = d; render(); window.addEventListener("hashchange", render);
}).catch((e) => { $("#main").innerHTML = "<p>Could not load demo data (" + esc(e.message) + ").</p>"; });
