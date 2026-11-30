"use strict";
// Blacklitt Sherlock UI. Plain JS, no build step. Every view reads the local API.

const state = { analysisRun: "latest", parameterRun: "latest", overview: null, paramSummary: null };
const $ = (sel, root = document) => root.querySelector(sel);
const view = () => $("#view");

// ---------- helpers ----------
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
async function api(path, options) {
  const res = await fetch(path, options);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(body.error || res.statusText), { status: res.status });
  return body;
}
const enc = encodeURIComponent;
function fmtNum(v, digits = 2) {
  if (v === null || v === undefined || v === "") return "–";
  if (typeof v !== "number") return esc(v);
  return v.toLocaleString("en-IN", { maximumFractionDigits: digits, minimumFractionDigits: Math.abs(v) >= 100 ? 0 : 0 });
}
function pct(v) { return typeof v === "number" ? `${(v * 100).toFixed(1)}%` : "–"; }
function pill(text, kind = "plain") { return `<span class="pill ${kind}">${esc(text)}</span>`; }
function statusPill(status) {
  const kind = { found: "good", review_required: "warn", ambiguous: "warn", not_disclosed: "plain", not_applicable: "plain",
    pending: "warn", supported: "good", unsupported: "bad" }[status] || "plain";
  return pill(String(status).replace(/_/g, " "), kind);
}
function bool(v, yes = "pass", no = "fail") {
  if (v === null || v === undefined) return pill("n/a");
  return v ? pill(yes, "good") : pill(no, "bad");
}
function empty(message, hint) {
  return `<div class="empty">${esc(message)}${hint ? `<br><code>${esc(hint)}</code>` : ""}</div>`;
}
function errorBox(err) {
  if (err.status === 404) return empty(err.message);
  return `<div class="panel error">Error: ${esc(err.message)}</div>`;
}
function setNav(name) {
  document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === name));
}

// ---------- drawer ----------
function openDrawer(title, html) {
  $("#drawer-title").textContent = title;
  $("#drawer-body").innerHTML = html;
  $("#drawer").classList.add("open");
  $("#drawer").setAttribute("aria-hidden", "false");
}
function closeDrawer() { $("#drawer").classList.remove("open"); $("#drawer").setAttribute("aria-hidden", "true"); }

async function showPage(symbol, period, page, highlight) {
  openDrawer(`${symbol} ${period} · page ${page}`, `<p class="muted">Loading page…</p>`);
  try {
    const data = await api(`/api/analysis/${enc(state.analysisRun)}/page/${enc(symbol)}/${enc(period)}/${enc(page)}`);
    let text = esc(data.text || "(no text on this page)");
    if (highlight) {
      const probe = esc(String(highlight).trim().split(/\s+/).slice(0, 8).join(" "));
      if (probe.length > 12 && text.includes(probe)) text = text.replace(probe, `<mark>${probe}</mark>`);
    }
    const nav = `<div class="toolbar">
      ${page > 1 ? `<button class="btn" data-page="${page - 1}">← Page ${page - 1}</button>` : ""}
      <span class="muted">of ${data.page_count}</span>
      ${page < data.page_count ? `<button class="btn" data-page="${page + 1}">Page ${page + 1} →</button>` : ""}</div>`;
    $("#drawer-body").innerHTML = `${nav}<div class="pagetext">${text}</div>`;
    $("#drawer-body").querySelectorAll("[data-page]").forEach((b) =>
      b.addEventListener("click", () => showPage(symbol, period, Number(b.dataset.page))));
  } catch (err) {
    $("#drawer-body").innerHTML = `${errorBox(err)}<p class="muted">Page text comes from the analysis run's page ledger.
      Evidence from other document types (results, presentations) is not in that ledger; open the source file instead.</p>`;
  }
}

function evidenceHtml(items, symbol, period) {
  if (!items || !items.length) return `<p class="muted">No cited evidence on this card.</p>`;
  return items.map((e) => `<div class="evidence">
      <div class="meta">${pill(e.document_type || "document")} <span>page ${esc(e.page)}</span>
        <a href="#" data-cite="${esc(e.page)}" data-sym="${esc(symbol)}" data-per="${esc(period)}" data-hl="${esc((e.excerpt || "").slice(0, 160))}">open page</a>
        <span class="mono" title="${esc(e.source_file)}">${esc((e.source_file || "").split(/[\\/]/).pop())}</span></div>
      <div class="excerpt">${esc(e.excerpt)}</div></div>`).join("");
}
function wireCitations(root) {
  root.querySelectorAll("[data-cite]").forEach((a) => a.addEventListener("click", (ev) => {
    ev.preventDefault();
    showPage(a.dataset.sym, a.dataset.per, Number(a.dataset.cite), a.dataset.hl);
  }));
}

async function showCard(cardId) {
  openDrawer("Observation card", `<p class="muted">Loading…</p>`);
  try {
    const c = await api(`/api/parameters/${enc(state.parameterRun)}/card/${enc(cardId)}`);
    const v = c.value || {};
    const q = c.quality || {};
    $("#drawer-title").textContent = `${c.company.symbol} · ${c.period.financial_year}`;
    $("#drawer-body").innerHTML = `
      <h2>${esc(c.parameter.name)}</h2>
      <p>${statusPill(c.status)} ${pill(c.period.scope)} ${pill(q.extraction_method || "")}
        ${q.requires_review ? pill("needs review", "warn") : ""}</p>
      <dl class="kv">
        <dt>Company</dt><dd>${esc(c.company.name)} (${esc(c.company.subsector || c.company.sector)})</dd>
        <dt>Value</dt><dd><strong>${esc(v.normalized_code ?? (v.normalized_value ?? v.reported_value ?? "–"))}</strong>
          ${v.unit ? `<span class="muted">${esc(v.unit)}</span>` : ""}</dd>
        ${v.raw_value != null ? `<dt>Raw</dt><dd>${esc(typeof v.raw_value === "object" ? JSON.stringify(v.raw_value) : v.raw_value)}</dd>` : ""}
        ${v.explanation ? `<dt>Explanation</dt><dd>${esc(v.explanation)}</dd>` : ""}
        <dt>Confidence</dt><dd>${fmtNum(q.confidence, 2)}</dd>
        ${(q.review_reasons || []).length ? `<dt>Review</dt><dd>${q.review_reasons.map((r) => pill(r, "warn")).join(" ")}</dd>` : ""}
        <dt>Definition</dt><dd class="mono">${esc(c.parameter.id)} v${esc(c.parameter.definition_version)}</dd>
        <dt>Run</dt><dd class="mono">${esc(c.provenance?.analysis_run_id)}</dd>
      </dl>
      <h3>Evidence (${(c.evidence || []).length})</h3>${evidenceHtml(c.evidence, c.company.symbol, c.period.financial_year)}`;
    wireCitations($("#drawer-body"));
  } catch (err) { $("#drawer-body").innerHTML = errorBox(err); }
}

// ---------- run selectors ----------
async function loadRuns() {
  state.overview = await api("/api/overview");
  for (const [kind, id] of [["analysis", "#analysis-run"], ["parameter", "#parameter-run"]]) {
    const runs = state.overview.stores[kind]?.runs || [];
    const sel = $(id);
    sel.innerHTML = runs.length
      ? runs.map((r) => `<option value="${esc(r.run_id)}">${esc(r.run_id)}${r.latest ? " (latest)" : ""}</option>`).join("")
      : `<option value="latest">none yet</option>`;
    const current = kind === "analysis" ? state.analysisRun : state.parameterRun;
    const pick = runs.find((r) => r.run_id === current) || runs.find((r) => r.latest) || runs[0];
    if (pick) sel.value = pick.run_id;
    if (kind === "analysis") state.analysisRun = pick ? pick.run_id : "latest";
    else state.parameterRun = pick ? pick.run_id : "latest";
  }
}

// ---------- views ----------
// Fine vertical lines bent by a few overlapping waves; drawn once per visit, no animation.
function wavesSvg(lines = 120, w = 1200, h = 420) {
  const paths = [];
  for (let i = 0; i <= lines; i++) {
    const x0 = (i / lines) * w;
    let d = "";
    for (let y = -10; y <= h + 10; y += 12) {
      const t = y / h;
      const bend = 38 * Math.sin(x0 / 140 + t * 5.2) * Math.sin(t * Math.PI)
        + 22 * Math.sin(x0 / 61 - t * 3.1) + 14 * Math.cos(x0 / 230 + t * 7.4);
      d += `${y === -10 ? "M" : "L"}${(x0 + bend).toFixed(1)} ${y}`;
    }
    paths.push(`<path d="${d}"/>`);
  }
  return `<svg class="waves" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">${paths.join("")}</svg>`;
}

async function overviewView() {
  setNav("overview");
  await loadRuns();
  const s = state.overview.stores;
  const block = (kind, title, cmd) => {
    const st = s[kind];
    if (!st.latest) return `<div class="stat"><div class="k">${title}</div><div class="v">–</div>
      <p>No runs in <span class="mono">${esc(st.path)}</span></p><code>${esc(cmd)}</code></div>`;
    const rows = Object.entries(st.latest.headline).filter(([, v]) => v !== null && v !== undefined)
      .map(([k, v]) => `<dt>${esc(k.replace(/_/g, " "))}</dt><dd>${esc(v)}</dd>`).join("");
    return `<div class="stat"><div class="k">${title}</div><div class="v">${st.runs.length} run${st.runs.length === 1 ? "" : "s"}</div>
      <dl><dt>latest</dt><dd class="mono">${esc(st.latest.run_id)}</dd>${rows}</dl></div>`;
  };
  const lineCount = Math.round(Math.min(120, Math.max(36, window.innerWidth / 11)));
  view().innerHTML = `<section class="hero">${wavesSvg(lineCount)}
      <span class="tag">Peer accounting review</span>
      <h1>Read the footnote. Compare the peers.</h1>
      <p class="sub">Every accounting choice, set beside its sub-group and its own past — and every figure traced to the page it came from.</p>
      <div class="actions">
        <a class="btn light" href="#/leads"><span>Open leads</span><span>→</span></a>
        <a class="btn ghost" href="#/peers"><span>Peer map</span><span>→</span></a>
      </div></section>
    <div id="ov-extra"></div>
    <div class="section-head"><h2>Pipeline stores</h2><span class="muted">Switch runs in the bar above.</span></div>
    <div class="stats">
      ${block("collection", "Collection", "blacklitt-data collect --companies-file input/company_names.txt")}
      ${block("analysis", "Analysis", "blacklitt-data analyze --run latest --no-docling")}
      ${block("parameter", "Parameters", "blacklitt-data parameterize --parameters auto_parameters.json --sector Auto")}
    </div>`;
  if (s.parameter.latest) {
    try {
      const sum = await api(`/api/parameters/${enc(state.parameterRun)}/summary`);
      state.paramSummary = sum;
      const c = sum.summary.counts || {};
      $("#ov-extra").innerHTML = `<div class="section-head"><h2>This run</h2><span class="mono muted">${esc(sum.run_id)}</span></div>
        <div class="stats">
          <div class="stat"><div class="k">Companies</div><div class="v">${sum.companies.length}</div><p>${esc(sum.periods[0] || "")} – ${esc(sum.periods[sum.periods.length - 1] || "")}</p></div>
          <div class="stat"><div class="k">Observation cards</div><div class="v">${fmtNum(c.observation_cards)}</div><p>${fmtNum(c.parameter_definitions)} parameters</p></div>
          <div class="stat"><div class="k">Awaiting review</div><div class="v">${fmtNum(c.review_queue)}</div><p><a href="#/review">Open the queue →</a></p></div>
          <div class="stat"><div class="k">Comparisons</div><div class="v">${fmtNum((c.peer_comparisons || 0) + (c.time_comparisons || 0) + (c.norm_comparisons || 0))}</div><p>peer ${fmtNum(c.peer_comparisons)} · time ${fmtNum(c.time_comparisons)} · norm ${fmtNum(c.norm_comparisons)}</p></div>
        </div>`;
    } catch (err) { $("#ov-extra").innerHTML = errorBox(err); }
  }
}

async function leadsView() {
  setNav("leads");
  view().innerHTML = `<h1>Leads</h1><p class="lede">Where the outputs say to look first: practice changes, minority practices among peers,
    values outside a configured norm, and deterministic red flags. Companies are ordered by combined weight. These are questions, not findings.</p>
    <div class="toolbar"><select id="lead-kind"><option value="">All kinds</option><option>peer_deviation</option><option>practice_change</option>
      <option>outside_norm</option><option>red_flag</option></select>
      <input type="search" id="lead-q" placeholder="Filter company or parameter"></div><div id="lead-body"><p class="muted">Loading…</p></div>`;
  let leads;
  try { leads = await api(`/api/parameters/${enc(state.parameterRun)}/leads`); }
  catch (err) { $("#lead-body").innerHTML = errorBox(err); return; }
  const kinds = { peer_deviation: "info", practice_change: "warn", outside_norm: "info", red_flag: "bad" };
  const render = () => {
    const k = $("#lead-kind").value, q = $("#lead-q").value.toLowerCase();
    const rows = leads.filter((l) => (!k || l.kind === k) && (!q || `${l.symbol} ${l.company_name} ${l.parameter}`.toLowerCase().includes(q)));
    $("#lead-body").innerHTML = rows.length ? `<div class="table-wrap"><table><thead><tr><th class="num">Score</th><th>Company</th>
      <th>Kind</th><th>Parameter</th><th>Year</th><th>Detail</th></tr></thead><tbody>${rows.map((l) => `<tr>
        <td class="num score">${l.company_score}</td>
        <td><strong>${esc(l.symbol)}</strong><br><span class="muted">${esc(l.company_name || "")}</span></td>
        <td>${pill(l.kind.replace(/_/g, " "), kinds[l.kind])}</td>
        <td>${l.parameter_id ? `<a href="#/peers/${enc(l.parameter_id)}">${esc(l.parameter || l.parameter_id)}</a>` : esc(l.parameter)}</td>
        <td>${l.kind === "red_flag" ? `<a href="#/company/${enc(l.symbol)}/${enc(l.period)}">${esc(l.period)}</a>` : esc(l.period)}</td>
        <td>${esc(l.detail)}</td></tr>`).join("")}</tbody></table></div>`
      : empty(leads.length ? "No leads match the filter." : "No leads in this run.");
  };
  $("#lead-kind").addEventListener("change", render);
  $("#lead-q").addEventListener("input", render);
  render();
}

async function peersView(parameterId) {
  setNav("peers");
  let sum;
  try { sum = state.paramSummary?.run_id === state.parameterRun ? state.paramSummary
    : (state.paramSummary = await api(`/api/parameters/${enc(state.parameterRun)}/summary`)); }
  catch (err) {
    view().innerHTML = `<h1>Peer map</h1>${err.status === 404 ? empty("No parameter run yet.",
      "blacklitt-data parameterize --parameters auto_parameters.json --analysis-run latest --sector Auto") : errorBox(err)}`;
    return;
  }
  const params = sum.parameters.filter((p) => p.cards > 0);
  const selected = parameterId || params.find((p) => p.peer)?.parameter_id || params[0]?.parameter_id;
  view().innerHTML = `<h1>Peer map</h1><p class="lede">One parameter at a time: what each company reports, year by year, against the companies in its own sub-group.</p>
    <div class="layout-2"><div class="plist-wrap"><input type="search" id="p-q" placeholder="Search ${params.length} parameters">
      <div class="plist" id="p-list"></div></div><div id="matrix"></div></div>`;
  const list = () => {
    const q = $("#p-q").value.toLowerCase();
    $("#p-list").innerHTML = params.filter((p) => !q || `${p.name} ${p.parameter_id} ${p.category}`.toLowerCase().includes(q))
      .map((p) => `<button data-pid="${esc(p.parameter_id)}" class="${p.parameter_id === selected ? "active" : ""}">${esc(p.name)}
        <small>${esc(p.category || "")} · ${p.status_counts.found || 0}/${p.cards} found</small></button>`).join("") || `<p class="muted">No match.</p>`;
    $("#p-list").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { location.hash = `#/peers/${enc(b.dataset.pid)}`; }));
  };
  $("#p-q").addEventListener("input", list);
  list();
  if (!selected) { $("#matrix").innerHTML = empty("This run has no observation cards."); return; }
  $("#matrix").innerHTML = `<p class="muted">Loading…</p>`;
  try {
    const m = await api(`/api/parameters/${enc(state.parameterRun)}/matrix/${enc(selected)}`);
    const labels = Object.fromEntries((m.allowed_values || []).map((a) => [a.code, a.label]));
    const cell = (c) => {
      if (!c) return `<td class="cell missing">–</td>`;
      const shown = c.code ? (labels[c.code] || c.code) : (c.value !== null ? fmtNum(c.value) : c.status.replace(/_/g, " "));
      const cls = ["cell", ...c.markers, c.status !== "found" ? "missing" : ""].join(" ");
      const tags = c.markers.map((x) => ({ minority: "minority", outlier: "outlier", changed: "changed" }[x])).join(", ");
      return `<td class="${cls}" data-card="${esc(c.card_id)}" title="${esc(tags || c.status)}">${esc(shown)}
        <span class="sub">${c.requires_review ? "review · " : ""}${c.evidence_count} cite${c.evidence_count === 1 ? "" : "s"}</span></td>`;
    };
    const stat = (p, group) => {
      const s = (m.stats[p] || {})[group] || {};
      if (s.median !== undefined) return `median ${fmtNum(s.median)}`;
      const top = Object.entries(s.codes || {}).sort((a, b) => b[1] - a[1])[0];
      return top ? `${esc(labels[top[0]] || top[0])} ${top[1]}/${s.reporting}` : "";
    };
    const groupOf = (r) => r.subsector || r.sector;
    const body = (m.subgroups || []).map((group) => {
      const members = m.rows.filter((r) => groupOf(r) === group);
      if (!members.length) return "";
      return `<tr class="group"><th colspan="2">${esc(group.replace(/_/g, " "))} <span class="muted">(${members.length}) · peer norm</span></th>
        ${m.periods.map((p) => `<th class="muted" style="font-weight:400">${stat(p, group)}</th>`).join("")}</tr>
        ${members.map((r) => `<tr><td><strong>${esc(r.symbol)}</strong><br><span class="muted">${esc(r.name)}</span></td>
          <td>${r.flags.length ? r.flags.map((f) => pill(f, f === "changed" ? "warn" : "info")).join(" ") : `<span class="muted">–</span>`}</td>
          ${m.periods.map((p) => cell(r.cells[p])).join("")}</tr>`).join("")}`;
    }).join("");
    $("#matrix").innerHTML = `<div class="param-head"><div><h2>${esc(m.parameter.name)}</h2><p class="muted">${esc(m.parameter.description || "")}</p>
      <p>${pill(m.parameter.category || "")} ${pill(m.data_type || "")}</p></div>
      <a class="btn" href="#" id="def-link"><span>Definition</span><span>↗</span></a></div>
      <div class="legend"><span><i class="dev"></i>Departs from sub-group peers</span>
        <span><i class="chg"></i>Changed from prior year</span><span>– no card</span></div>
      ${m.rows.length ? `<div class="table-wrap"><table class="matrix"><thead><tr><th>Company</th><th>Signals</th>
        ${m.periods.map((p) => `<th>${esc(p)}</th>`).join("")}</tr></thead>
        <tbody>${body}</tbody></table></div>`
        : empty("No cards for this parameter.")}`;
    $("#matrix").querySelectorAll("[data-card]").forEach((td) => td.addEventListener("click", () => showCard(td.dataset.card)));
    $("#def-link").addEventListener("click", async (ev) => {
      ev.preventDefault();
      const d = await api(`/api/parameters/${enc(state.parameterRun)}/definition/${enc(selected)}`);
      openDrawer("Parameter definition", `<pre class="pagetext">${esc(JSON.stringify(d, null, 2))}</pre>`);
    });
  } catch (err) { $("#matrix").innerHTML = errorBox(err); }
}

async function companiesView() {
  setNav("companies");
  view().innerHTML = `<h1>Companies</h1><p class="lede">Every analysed annual report and whether it passed the readiness gates.</p>
    <div class="toolbar"><input type="search" id="c-q" placeholder="Filter symbol"><label class="muted"><input type="checkbox" id="c-flags"> only with red flags</label></div>
    <div id="c-body"><p class="muted">Loading…</p></div>`;
  let data;
  try { data = await api(`/api/analysis/${enc(state.analysisRun)}/companies`); }
  catch (err) {
    $("#c-body").innerHTML = err.status === 404 ? empty("No analysis run yet.", "blacklitt-data analyze --run latest --no-docling") : errorBox(err);
    return;
  }
  const render = () => {
    const q = $("#c-q").value.toLowerCase(), onlyFlags = $("#c-flags").checked;
    const rows = data.rows.filter((r) => (!q || r.symbol.toLowerCase().includes(q)) && (!onlyFlags || r.red_flags));
    $("#c-body").innerHTML = `<p class="muted">${data.ready} of ${data.analyzed} reports ready · ingestion run <span class="mono">${esc(data.ingestion_run)}</span></p>
      <div class="table-wrap"><table><thead><tr><th>Company</th><th>Year</th><th>Ready</th><th>Statements</th><th>Citations</th>
      <th>Accounting checks</th><th class="num">Facts</th><th class="num">Citation cover</th><th class="num">Red flags</th></tr></thead><tbody>
      ${rows.map((r) => `<tr class="clickable" data-go="#/company/${enc(r.symbol)}/${enc(r.period)}">
        <td><strong>${esc(r.symbol)}</strong></td><td>${esc(r.period)}</td><td>${bool(r.ready, "ready", "blocked")}</td>
        <td>${bool(r.gates.statements_extracted)}</td><td>${bool(r.gates.citations_complete)}</td><td>${bool(r.gates.accounting_invariants)}</td>
        <td class="num">${fmtNum(r.metrics.facts_extracted)}</td><td class="num">${pct(r.metrics.citation_coverage)}</td>
        <td class="num">${r.red_flags ? pill(r.red_flags, r.high_flags ? "bad" : "warn") : "0"}</td></tr>`).join("")}</tbody></table></div>`;
    $("#c-body").querySelectorAll("[data-go]").forEach((tr) => tr.addEventListener("click", () => { location.hash = tr.dataset.go; }));
  };
  $("#c-q").addEventListener("input", render);
  $("#c-flags").addEventListener("change", render);
  render();
}

async function companyView(symbol, period) {
  setNav("companies");
  view().innerHTML = `<p class="muted">Loading…</p>`;
  let d;
  try { d = await api(`/api/analysis/${enc(state.analysisRun)}/company/${enc(symbol)}/${enc(period)}`); }
  catch (err) { view().innerHTML = errorBox(err); return; }
  const sc = d.scorecard || {}, m = sc.metrics || {}, g = sc.gates || {};
  const statements = [...new Set(d.facts.map((f) => `${f.scope || "standalone"}|${f.statement}`))];
  view().innerHTML = `<a class="back" href="#/companies">← Companies</a>
    <h1>${esc(symbol)} <span class="muted">${esc(period)}</span></h1>
    <div class="years">${d.periods.map((p) => p === period ? pill(p, "solid") : `<a class="pill" href="#/company/${enc(symbol)}/${enc(p)}">${esc(p)}</a>`).join("")}</div>
    <div class="stats">
      <div class="stat"><div class="k">Readiness</div><div class="v${sc.ready_for_agent_analysis ? "" : " error"}">${sc.ready_for_agent_analysis ? "Ready" : "Blocked"}</div>
        <dl><dt>statements</dt><dd>${bool(g.statements_extracted)}</dd><dt>citations</dt><dd>${bool(g.citations_complete)}</dd><dt>accounting</dt><dd>${bool(g.accounting_invariants)}</dd></dl></div>
      <div class="stat"><div class="k">Extraction</div><div class="v">${fmtNum(m.facts_extracted)} facts</div>
        <dl><dt>statement types</dt><dd>${fmtNum(m.statement_types_found)}</dd><dt>citation cover</dt><dd>${pct(m.citation_coverage)}</dd>
        <dt>invariants</dt><dd>${m.invariant_pass_rate == null ? "–" : pct(m.invariant_pass_rate)}</dd><dt>pages</dt><dd>${esc(d.document?.pages ?? "–")}</dd></dl></div>
      <div class="stat"><div class="k">Red flags</div><div class="v">${d.red_flags.length}</div><p class="muted">Deterministic checks on the cited figures.</p></div>
    </div>
    ${d.red_flags.length ? `<div class="panel"><h2>Red flags</h2>${d.red_flags.map((f) => `<div class="evidence">
      <div class="meta">${pill(f.severity, f.severity === "high" ? "bad" : "warn")} <span class="mono">${esc(f.rule_id)}</span></div>
      <strong>${esc(f.title)}</strong><div>${esc(f.detail)}</div>
      ${(f.evidence || []).map((e) => `<div class="muted">${esc(e.line_item)}: ${fmtNum(e.value)}${e.page ? ` · <a href="#" data-cite="${esc(e.page)}" data-sym="${esc(symbol)}" data-per="${esc(period)}">page ${esc(e.page)}</a>` : ""}</div>`).join("")}
      </div>`).join("")}</div>` : ""}
    <div class="panel" id="obs"><h2>Observation cards</h2><p class="muted">Loading…</p></div>
    <div class="panel"><h2>Financial statements</h2>
      <div class="toolbar"><select id="stmt">${statements.map((s) => `<option value="${esc(s)}">${esc(s.replace("|", " · ").replace(/_/g, " "))}</option>`).join("")}</select>
      <input type="search" id="fact-q" placeholder="Filter line items"></div><div id="facts"></div></div>
    ${d.comparisons.length ? `<div class="panel"><h2>Year-on-year text changes</h2><div class="toolbar">${d.comparisons.map((c) =>
      `<button class="btn" data-cmp="${esc(c)}">${esc(c.replace("_to_", " → "))}</button>`).join("")}</div><div id="cmp"></div></div>` : ""}`;
  wireCitations(view());
  const renderFacts = () => {
    const [scope, statement] = ($("#stmt").value || "|").split("|");
    const q = $("#fact-q").value.toLowerCase();
    const rows = d.facts.filter((f) => (f.scope || "standalone") === scope && f.statement === statement && (!q || String(f.line_item).toLowerCase().includes(q)));
    $("#facts").innerHTML = rows.length ? `<div class="table-wrap"><table><thead><tr><th>Line item</th><th class="num">Current</th><th class="num">Comparative</th><th>Page</th></tr></thead>
      <tbody>${rows.map((f) => `<tr><td>${esc(f.line_item)}</td><td class="num">${fmtNum(f.value_1)}</td><td class="num">${fmtNum(f.value_2)}</td>
      <td>${f.page ? `<a href="#" data-cite="${esc(f.page)}" data-sym="${esc(symbol)}" data-per="${esc(period)}">p${esc(f.page)}</a>` : "–"}</td></tr>`).join("")}</tbody></table></div>`
      : empty("No extracted rows.");
    wireCitations($("#facts"));
  };
  if (statements.length) { $("#stmt").addEventListener("change", renderFacts); $("#fact-q").addEventListener("input", renderFacts); renderFacts(); }
  else $("#facts").innerHTML = empty("No statement rows were extracted for this report.");
  view().querySelectorAll("[data-cmp]").forEach((b) => b.addEventListener("click", async () => {
    $("#cmp").innerHTML = `<p class="muted">Loading…</p>`;
    try {
      const c = await api(`/api/analysis/${enc(state.analysisRun)}/paragraphs/${enc(symbol)}/${enc(b.dataset.cmp)}`);
      $("#cmp").innerHTML = `<p class="muted">${c.changed.length} changed · ${c.added.length} added · ${c.removed.length} removed · ${c.unchanged} unchanged</p>
        ${c.changed.map((x) => `<div class="diff diff-old">${esc(x.old_text)}</div><div class="diff diff-new">${esc(x.new_text)}</div><p class="muted">similarity ${fmtNum(x.similarity)}</p>`).join("")}
        ${c.added.map((x) => `<div class="diff diff-new">+ ${esc(x)}</div>`).join("")}
        ${c.removed.map((x) => `<div class="diff diff-old">− ${esc(x)}</div>`).join("")}`;
    } catch (err) { $("#cmp").innerHTML = errorBox(err); }
  }));
  try {
    const cards = await api(`/api/parameters/${enc(state.parameterRun)}/observations?symbol=${enc(symbol)}&period=${enc(period)}`);
    $("#obs").innerHTML = `<h2>Observation cards (${cards.length})</h2>` + (cards.length ? `<div class="table-wrap"><table><thead><tr>
      <th>Parameter</th><th>Status</th><th>Value</th><th class="num">Confidence</th><th class="num">Cites</th></tr></thead><tbody>
      ${cards.sort((a, b) => a.status.localeCompare(b.status) || a.parameter.name.localeCompare(b.parameter.name)).map((c) => `<tr class="clickable" data-card="${esc(c.card_id)}">
        <td>${esc(c.parameter.name)} <span class="muted">${esc(c.period.scope)}</span></td><td>${statusPill(c.status)}</td>
        <td>${esc(c.value.normalized_code ?? c.value.normalized_value ?? c.value.reported_value ?? "–")}</td>
        <td class="num">${fmtNum(c.quality.confidence)}</td><td class="num">${c.evidence.length}</td></tr>`).join("")}</tbody></table></div>`
      : `<p class="muted">The selected parameter run has no cards for this company-year.</p>`);
    $("#obs").querySelectorAll("[data-card]").forEach((tr) => tr.addEventListener("click", () => showCard(tr.dataset.card)));
  } catch (err) { $("#obs").innerHTML = `<h2>Observation cards</h2>${errorBox(err)}`; }
}

async function reviewView() {
  setNav("review");
  view().innerHTML = `<h1>Review queue</h1><p class="lede">Cards the pipeline could not settle on its own. Decisions are saved to
    <span class="mono">ui_store/review_decisions.jsonl</span>; the pipeline outputs are never changed.</p>
    <div class="toolbar"><select id="r-status"><option value="pending">Pending</option><option value="">All</option>
      <option value="supported">Supported</option><option value="ambiguous">Ambiguous</option><option value="unsupported">Unsupported</option></select>
      <input type="search" id="r-q" placeholder="Filter company or parameter"></div><div id="r-body"><p class="muted">Loading…</p></div>`;
  let items;
  const load = async () => { items = await api(`/api/parameters/${enc(state.parameterRun)}/review`); };
  try { await load(); } catch (err) { $("#r-body").innerHTML = errorBox(err); return; }
  const render = () => {
    const st = $("#r-status").value, q = $("#r-q").value.toLowerCase();
    const rows = items.filter((i) => (!st || i.ui_status === st) && (!q || `${i.symbol} ${i.parameter_id}`.toLowerCase().includes(q)));
    const counts = items.reduce((a, i) => ((a[i.ui_status] = (a[i.ui_status] || 0) + 1), a), {});
    $("#r-body").innerHTML = `<p class="muted">${Object.entries(counts).map(([k, v]) => `${esc(k)} ${v}`).join(" · ") || "Empty queue"}</p>` +
      (rows.length ? `<div class="table-wrap"><table><thead><tr><th>Company</th><th>Year</th><th>Parameter</th><th>Why</th><th>Suggested</th><th>Status</th></tr></thead><tbody>
        ${rows.slice(0, 500).map((i) => `<tr class="clickable" data-q="${esc(i.queue_id)}"><td><strong>${esc(i.symbol)}</strong></td><td>${esc(i.period)}</td>
          <td>${esc(i.parameter_id)}</td><td>${(i.review_reasons || []).slice(0, 2).map((r) => pill(r, "warn")).join(" ")}</td>
          <td>${esc(i.suggested_code || "–")}</td><td>${statusPill(i.ui_status)}</td></tr>`).join("")}</tbody></table></div>
        ${rows.length > 500 ? `<p class="muted">Showing 500 of ${rows.length}. Narrow the filter.</p>` : ""}` : empty("Nothing here."));
    $("#r-body").querySelectorAll("[data-q]").forEach((tr) => tr.addEventListener("click", () => reviewItem(items.find((i) => i.queue_id === tr.dataset.q), async () => { await load(); render(); })));
  };
  $("#r-status").addEventListener("change", render);
  $("#r-q").addEventListener("input", render);
  render();
}

function reviewItem(item, onSaved) {
  const options = (item.allowed_values || []).map((a) => `<option value="${esc(a.code)}" ${a.code === (item.decision?.code || item.suggested_code) ? "selected" : ""}>${esc(a.label)} (${esc(a.code)})</option>`).join("");
  openDrawer(`${item.symbol} · ${item.period}`, `
    <h2>${esc(item.parameter_id)}</h2><p><strong>${esc(item.question)}</strong></p>
    <p>${(item.review_reasons || []).map((r) => pill(r, "warn")).join(" ")}</p>
    ${item.decision ? `<p>Last decision: ${statusPill(item.decision.decision)} ${item.decision.code ? `<span class="mono">${esc(item.decision.code)}</span>` : ""}
      <span class="muted">${esc(item.decision.decided_at)}${item.decision.reviewer ? ` by ${esc(item.decision.reviewer)}` : ""}</span></p>` : ""}
    <h3>Evidence</h3>${evidenceHtml(item.evidence, item.symbol, item.period)}
    <h3>Decision</h3>
    ${options ? `<p><label>Value <select id="rv-code"><option value="">(keep suggested)</option>${options}</select></label></p>` : ""}
    <p><textarea id="rv-note" rows="3" style="width:100%" placeholder="Note: what the cited page shows">${esc(item.decision?.note || "")}</textarea></p>
    <p><input type="text" id="rv-who" placeholder="Reviewer initials" value="${esc(localStorage.getItem("reviewer") || "")}"></p>
    <div class="toolbar"><button class="btn good" data-d="supported">Supported</button><button class="btn warn" data-d="ambiguous">Ambiguous</button>
      <button class="btn bad" data-d="unsupported">Unsupported</button><span id="rv-msg" class="muted"></span></div>
    <p class="muted"><a href="#" id="rv-card">Open the full card</a></p>`);
  wireCitations($("#drawer-body"));
  $("#rv-card").addEventListener("click", (ev) => { ev.preventDefault(); showCard(item.card_id); });
  $("#drawer-body").querySelectorAll("[data-d]").forEach((b) => b.addEventListener("click", async () => {
    const who = $("#rv-who").value.trim();
    try { localStorage.setItem("reviewer", who); } catch (_) { /* storage may be blocked */ }
    $("#drawer-body").querySelectorAll("[data-d]").forEach((x) => (x.disabled = true));
    try {
      await api(`/api/parameters/${enc(state.parameterRun)}/review/${enc(item.queue_id)}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ decision: b.dataset.d, code: $("#rv-code")?.value || null, note: $("#rv-note").value, reviewer: who }),
      });
      $("#rv-msg").textContent = "Saved.";
      await onSaved();
      setTimeout(closeDrawer, 400);
    } catch (err) {
      $("#rv-msg").textContent = `Not saved: ${err.message}`;
      $("#drawer-body").querySelectorAll("[data-d]").forEach((x) => (x.disabled = false));
    }
  }));
}

// ---------- router ----------
async function route() {
  closeDrawer();
  const parts = location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
  try {
    if (!parts[0]) await overviewView();
    else if (parts[0] === "leads") await leadsView();
    else if (parts[0] === "peers") await peersView(parts[1]);
    else if (parts[0] === "companies") await companiesView();
    else if (parts[0] === "company") await companyView(parts[1], parts[2]);
    else if (parts[0] === "review") await reviewView();
    else view().innerHTML = empty("Page not found.");
  } catch (err) { view().innerHTML = errorBox(err); }
  view().focus();
}

$("#drawer-close").addEventListener("click", closeDrawer);
document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") closeDrawer(); });
$("#analysis-run").addEventListener("change", (ev) => { state.analysisRun = ev.target.value; route(); });
$("#parameter-run").addEventListener("change", (ev) => { state.parameterRun = ev.target.value; state.paramSummary = null; route(); });
window.addEventListener("hashchange", route);
loadRuns().catch(() => {}).finally(route);
