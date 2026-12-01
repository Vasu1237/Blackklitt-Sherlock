"use strict";
// Blacklitt Sherlock UI. Plain JS, no build step. Every view reads the local, read-only API.

const state = { analysisRun: "latest", parameterRun: "latest", overview: null, paramSummary: null, engine: null };
const $ = (sel, root = document) => root.querySelector(sel);
const view = () => $("#view");
const enc = encodeURIComponent;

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
function fmtNum(v, digits) {
  if (v === null || v === undefined || v === "") return "–";
  if (typeof v !== "number") return esc(v);
  const d = digits ?? (Math.abs(v) < 1 && v !== 0 ? 4 : 2);
  return v.toLocaleString("en-IN", { maximumFractionDigits: d });
}
const pct = (v) => (typeof v === "number" ? `${(v * 100).toFixed(1)}%` : "–");
const human = (s) => String(s ?? "").replace(/_/g, " ");
function pill(text, kind = "plain") { return `<span class="pill ${kind}">${esc(text)}</span>`; }
function statusPill(status) {
  const kind = { found: "good", review_required: "warn", ambiguous: "warn", not_disclosed: "plain", not_applicable: "plain",
    pending: "warn", supported: "good", unsupported: "bad" }[status] || "plain";
  return pill(human(status), kind);
}
const MODE = { derived: ["derived", "accent"], direct_extraction: ["direct", "info"], not_applicable: ["n/a calc", "plain"],
  legacy_formula: ["formula", "plain"], none: ["—", "plain"] };
const modePill = (m) => pill(...(MODE[m] || [m, "plain"]));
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
async function paramSummary() {
  if (state.paramSummary?.run_id === state.parameterRun) return state.paramSummary;
  state.paramSummary = await api(`/api/parameters/${enc(state.parameterRun)}/summary`);
  return state.paramSummary;
}
async function engineSummary() {
  if (state.engine?.run_id === state.parameterRun) return state.engine;
  state.engine = await api(`/api/parameters/${enc(state.parameterRun)}/engine`);
  return state.engine;
}

// ---------- drawer ----------
let drawerReturn = null;
function openDrawer(title, html) {
  if (!$("#drawer").classList.contains("open")) drawerReturn = document.activeElement;
  $("#drawer-title").textContent = title;
  $("#drawer-body").innerHTML = html;
  $("#drawer").classList.add("open");
  $("#drawer").setAttribute("aria-hidden", "false");
  $("#drawer-close").focus({ preventScroll: true });
}
function closeDrawer() {
  if (!$("#drawer").classList.contains("open")) return;
  $("#drawer").classList.remove("open");
  $("#drawer").setAttribute("aria-hidden", "true");
  if (drawerReturn && document.contains(drawerReturn)) drawerReturn.focus({ preventScroll: true });
}

async function showPage(symbol, period, page, highlight) {
  openDrawer(`${symbol} · ${period} · p${page}`, `<p class="muted">Loading page…</p>`);
  try {
    const data = await api(`/api/analysis/${enc(state.analysisRun)}/page/${enc(symbol)}/${enc(period)}/${enc(page)}`);
    let text = esc(data.text || "(no text on this page)");
    if (highlight) {
      const probe = esc(String(highlight).trim().split(/\s+/).slice(0, 8).join(" "));
      if (probe.length > 12 && text.includes(probe)) text = text.replace(probe, `<mark>${probe}</mark>`);
    }
    const nav = `<div class="toolbar">
      ${page > 1 ? `<button class="btn" data-page="${page - 1}">← p${page - 1}</button>` : ""}
      <span class="muted mono">${page} / ${data.page_count}</span>
      ${page < data.page_count ? `<button class="btn" data-page="${page + 1}">p${page + 1} →</button>` : ""}</div>`;
    $("#drawer-body").innerHTML = `${nav}<div class="pagetext">${text}</div>`;
    $("#drawer-body").querySelectorAll("[data-page]").forEach((b) =>
      b.addEventListener("click", () => showPage(symbol, period, Number(b.dataset.page))));
  } catch (err) {
    $("#drawer-body").innerHTML = `${errorBox(err)}<p class="muted">Page text comes from the analysis run's page ledger.
      Evidence from other document types (results, presentations) is not in that ledger; open the source file instead.</p>`;
  }
}

const citeLink = (page, symbol, period, label, hl = "") =>
  `<a href="#" class="cite" data-cite="${esc(page)}" data-sym="${esc(symbol)}" data-per="${esc(period)}" data-hl="${esc(hl)}">${esc(label ?? `p${page}`)}</a>`;
function evidenceHtml(items, symbol, period) {
  if (!items || !items.length) return `<p class="muted">No cited evidence on this card.</p>`;
  return items.map((e) => `<div class="evidence">
      <div class="meta">${pill(e.document_type || "document")} ${citeLink(e.page, symbol, period, `page ${e.page} ↗`, (e.excerpt || "").slice(0, 160))}
        <span class="mono file" title="${esc(e.source_file)}">${esc((e.source_file || "").split(/[\\/]/).pop())}</span></div>
      <div class="excerpt">${esc(e.excerpt)}</div></div>`).join("");
}
function wireCitations(root) {
  root.querySelectorAll("[data-cite]").forEach((a) => a.addEventListener("click", (ev) => {
    ev.preventDefault();
    showPage(a.dataset.sym, a.dataset.per, Number(a.dataset.cite), a.dataset.hl);
  }));
}

// ---------- expression trees (V6.1 expression_tree_v1) ----------
// `facts` maps input_id -> resolved input fact (from a card), or label (from a definition).
// `facts` is null when drawing a definition (no values yet): leaves then show the input's period.
function treeHtml(node, facts = {}, labels = {}, periods = {}) {
  if (!node || typeof node !== "object") return `<li><span class="leaf">${esc(node)}</span></li>`;
  if (node.input !== undefined) {
    const label = labels[node.input] || human(node.input);
    if (facts === null) {
      return `<li><span class="leaf spec"><em>${esc(label)}</em><small>${esc(human(periods[node.input] || "input"))}</small></span></li>`;
    }
    const f = facts[node.input];
    const val = f ? `<b>${fmtNum(f.normalized_value_inr_crore)}</b><small>INR cr</small>` : `<small class="missing-input">not resolved</small>`;
    return `<li><span class="leaf ${f ? "" : "unresolved"}"><em>${esc(label)}</em>${val}</span></li>`;
  }
  if (node.constant !== undefined || node.value !== undefined) {
    return `<li><span class="leaf const"><em>constant</em><b>${fmtNum(node.constant ?? node.value)}</b></span></li>`;
  }
  const op = node.operation || node.op || "?";
  const args = node.arguments || node.args || [];
  return `<li><span class="op">${esc(human(op))}</span>${args.length ? `<ul>${args.map((a) => treeHtml(a, facts, labels, periods)).join("")}</ul>` : ""}</li>`;
}
function expressionBlock(expression, facts, labels, footer, periods = {}) {
  if (!expression) return "";
  const parts = expression.components
    ? expression.components.map((c) => `<p class="mono muted">${esc(c.name)}</p><div class="tree"><ul>${treeHtml(c.expression, facts, labels, periods)}</ul></div>`).join("")
    : `<div class="tree"><ul>${treeHtml(expression, facts, labels, periods)}</ul></div>`;
  return `<div class="tree-wrap">${parts}${footer ? `<p class="tree-foot mono">${footer}</p>` : ""}</div>`;
}

function calculationHtml(c) {
  const calc = c.provenance?.calculation;
  const diag = c.provenance?.calculation_diagnostic;
  const sym = c.company.symbol, per = c.period.financial_year;
  let html = "";
  if (calc) {
    const facts = Object.fromEntries((calc.input_facts || []).map((f) => [f.input_id, f]));
    html += `<h3>Calculated locally · ${esc(calc.engine || "")}</h3>
      ${expressionBlock(calc.expression, facts, {}, `× scale ${esc(calc.scale_factor ?? 1)} → ${esc(calc.output_unit || "")}`)}
      <div class="table-wrap compact"><table><thead><tr><th>Input</th><th class="num">Reported</th><th class="num">INR crore</th><th>Source</th></tr></thead><tbody>
      ${(calc.input_facts || []).map((f) => `<tr><td class="mono">${esc(f.input_id)}</td>
        <td class="num">${fmtNum(f.reported_value)} <span class="muted">${esc(f.reported_unit || "")}</span></td>
        <td class="num">${fmtNum(f.normalized_value_inr_crore)}</td>
        <td>${f.source_page ? citeLink(f.source_page, sym, per) : "–"} <span class="muted mono" title="fact id">#${esc(String(f.fact_id || "").slice(0, 6))}</span></td></tr>`).join("")}
      </tbody></table></div>`;
  }
  if (diag) {
    const list = (ids) => ids?.length ? ids.map((i) => `<code>${esc(i)}</code>`).join(" ") : "–";
    html += `<h3>Engine diagnostic · kept local</h3>
      <div class="diag"><div class="diag-reason mono">${esc(diag.reason)}</div>
        <dl class="kv"><dt>Missing</dt><dd>${list(diag.missing_input_ids)}</dd>
        <dt>Ambiguous</dt><dd>${list(diag.ambiguous_input_ids)}</dd>
        ${(diag.guards || []).length ? `<dt>Guards</dt><dd>${diag.guards.map((g) => `<div>${esc(g)}</div>`).join("")}</dd>` : ""}</dl>
        <p class="muted">No value was guessed. Diagnostics like this are never sent to the model.</p></div>`;
  }
  return html;
}

function valueHtml(v) {
  const n = v.normalized_value;
  if (n && typeof n === "object") {
    return `<div class="multi">${Object.entries(n).map(([k, x]) => `<span><em>${esc(human(k))}</em><b>${fmtNum(x)}</b></span>`).join("")}</div>`;
  }
  const shown = v.normalized_code ?? n ?? v.raw_value;
  return `<strong class="big-value">${typeof shown === "number" ? fmtNum(shown) : esc(shown ?? "–")}</strong>
    ${v.unit ? `<span class="muted">${esc(human(v.unit))}</span>` : ""}`;
}

async function showCard(cardId) {
  openDrawer("Observation card", `<p class="muted">Loading…</p>`);
  try {
    const c = await api(`/api/parameters/${enc(state.parameterRun)}/card/${enc(cardId)}`);
    const v = c.value || {}, q = c.quality || {};
    $("#drawer-title").textContent = `${c.company.symbol} · ${c.period.financial_year} · ${c.period.scope}`;
    $("#drawer-body").innerHTML = `
      <h2>${esc(c.parameter.name)}</h2>
      <p class="pills">${statusPill(c.status)} ${pill(q.extraction_method || "")} ${q.requires_review ? pill("needs review", "warn") : ""}</p>
      <div class="value-box">${valueHtml(v)}</div>
      ${v.explanation ? `<p class="muted">${esc(v.explanation)}</p>` : ""}
      ${calculationHtml(c)}
      <dl class="kv">
        <dt>Company</dt><dd>${esc(c.company.name)} · ${esc(human(c.company.subsector || c.company.sector))}</dd>
        <dt>Confidence</dt><dd class="mono">${fmtNum(q.confidence, 2)}</dd>
        ${(q.review_reasons || []).length ? `<dt>Reasons</dt><dd>${q.review_reasons.map((r) => pill(r, "warn")).join(" ")}</dd>` : ""}
        <dt>Definition</dt><dd><a href="#" id="card-def" class="mono">${esc(c.parameter.id)} v${esc(c.parameter.definition_version)}</a></dd>
        <dt>Run</dt><dd class="mono">${esc(c.provenance?.analysis_run_id)}</dd>
      </dl>
      <h3>Evidence · ${(c.evidence || []).length}</h3>${evidenceHtml(c.evidence, c.company.symbol, c.period.financial_year)}`;
    wireCitations($("#drawer-body"));
    $("#card-def").addEventListener("click", (ev) => { ev.preventDefault(); showDefinition(c.parameter.id); });
  } catch (err) { $("#drawer-body").innerHTML = errorBox(err); }
}

async function showDefinition(pid) {
  openDrawer("Parameter definition", `<p class="muted">Loading…</p>`);
  try {
    const d = await api(`/api/parameters/${enc(state.parameterRun)}/definition/${enc(pid)}`);
    const cs = d.calculation_spec || d.source_spec?.calculation_spec || {};
    const labels = Object.fromEntries((cs.inputs || []).map((i) => [i.input_id, i.label]));
    const periods = Object.fromEntries((cs.inputs || []).map((i) => [i.input_id, i.period]));
    const methods = d.acceptable_methods || [];
    $("#drawer-title").textContent = `${d.parameter_id} · v${d.version?.definition_version ?? ""}`;
    $("#drawer-body").innerHTML = `<h2>${esc(d.name)}</h2>
      <p class="pills">${modePill(cs.mode || "none")} ${pill(d.category || "")} ${pill(d.value_spec?.data_type || "")} ${pill(d.version?.status || "", d.version?.status === "draft" ? "warn" : "good")}</p>
      <p>${esc(d.description || "")}</p>
      ${cs.mode === "derived" ? `<h3>Expression · ${esc(cs.engine || "")}</h3>
        ${expressionBlock(cs.expression, null, labels, `× scale ${esc(cs.scale_factor ?? 1)} → ${esc(cs.output_unit || "")} · missing input → ${esc(cs.missing_input_status || "")}`, periods)}
        <div class="table-wrap compact"><table><thead><tr><th>Input</th><th>Period</th><th>Scope</th></tr></thead><tbody>
        ${(cs.inputs || []).map((i) => `<tr><td>${esc(i.label)}<br><span class="muted mono">${esc(i.input_id)}</span></td><td class="mono">${esc(i.period || "")}</td><td class="mono">${esc(human(i.scope || ""))}</td></tr>`).join("")}
        </tbody></table></div>
        ${(cs.guards || []).length ? `<p class="muted">Guards: ${cs.guards.map(esc).join(" · ")}</p>` : ""}` : ""}
      ${cs.mode === "direct_extraction" ? `<h3>Direct extraction · ${esc(cs.engine || "")}</h3>
        <dl class="kv"><dt>Field</dt><dd class="mono">${esc(cs.source_field)}</dd><dt>Search</dt><dd>${(cs.source_search_terms || []).map((t) => `<code>${esc(t)}</code>`).join(" ")}</dd>
        <dt>Instruction</dt><dd>${esc(cs.extraction_instruction || "")}</dd></dl>` : ""}
      ${cs.mode === "not_applicable" ? `<p class="muted">No calculation: ${esc(cs.reason || "the definition follows its normal extraction path.")}</p>` : ""}
      ${d.source_spec?.extraction_question ? `<h3>Evidence question</h3><p>${esc(d.source_spec.extraction_question)}</p>` : ""}
      ${(d.value_spec?.allowed_values || []).length ? `<h3>Allowed values</h3><div class="table-wrap compact"><table><tbody>
        ${d.value_spec.allowed_values.map((a) => `<tr><td class="mono">${esc(a.code)}</td><td>${esc(a.label)}<br><span class="muted">${esc(a.definition || "")}</span></td></tr>`).join("")}</tbody></table></div>` : ""}
      ${methods.length ? `<h3>Accepted methods · ${methods.length}</h3>
        <p class="note-chip">Listed in the registry with their standing; no code checks a company against them yet.</p>
        ${methods.map((m) => `<div class="method"><div class="method-head"><b>${esc(m.method_name)}</b><span class="mono muted">${esc(m.method_id)}</span></div>
          <p>${esc(m.description || "")}</p><p class="muted">${esc(m.status || "")}</p></div>`).join("")}
        ${d.acceptable_methods_note ? `<p class="muted">${esc(d.acceptable_methods_note)}</p>` : ""}` : ""}
      <details><summary class="mono">Raw JSON</summary><pre class="pagetext">${esc(JSON.stringify(d, null, 2))}</pre></details>`;
  } catch (err) { $("#drawer-body").innerHTML = errorBox(err); }
}

// ---------- run selectors ----------
async function loadRuns() {
  state.overview = await api("/api/overview");
  for (const [kind, id] of [["analysis", "#analysis-run"], ["parameter", "#parameter-run"]]) {
    const runs = state.overview.stores[kind]?.runs || [];
    const sel = $(id);
    sel.innerHTML = runs.length
      ? runs.map((r) => `<option value="${esc(r.run_id)}">${esc(r.run_id)}${r.latest ? " · latest" : ""}</option>`).join("")
      : `<option value="latest">none yet</option>`;
    const current = kind === "analysis" ? state.analysisRun : state.parameterRun;
    const pick = runs.find((r) => r.run_id === current) || runs.find((r) => r.latest) || runs[0];
    if (pick) sel.value = pick.run_id;
    if (kind === "analysis") state.analysisRun = pick ? pick.run_id : "latest";
    else state.parameterRun = pick ? pick.run_id : "latest";
  }
  const reg = state.overview.stores.parameter?.latest?.headline?.registry_id;
  $("#status-registry").textContent = reg ? reg : "no parameter run";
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
      .map(([k, v]) => `<dt>${esc(human(k))}</dt><dd>${esc(v)}</dd>`).join("");
    return `<div class="stat"><div class="k">${title}</div><div class="v">${st.runs.length} run${st.runs.length === 1 ? "" : "s"}</div>
      <dl><dt>latest</dt><dd class="mono">${esc(st.latest.run_id)}</dd>${rows}</dl></div>`;
  };
  const lineCount = Math.round(Math.min(120, Math.max(36, window.innerWidth / 11)));
  view().innerHTML = `<section class="hero">${wavesSvg(lineCount)}
      <span class="tag">Peer accounting review · V6.1</span>
      <h1>Read the footnote. Compare the peers.</h1>
      <p class="sub">Every accounting choice set beside its sub-group and its own past. Every figure calculated locally and traced to the page it came from.</p>
      <div class="actions">
        <a class="btn light" href="#/leads"><span>Open leads</span><span>→</span></a>
        <a class="btn ghost" href="#/engine"><span>See the engine</span><span>→</span></a>
        <button class="btn ghost" id="hero-k"><span>Jump to…</span><span class="kbd">⌘K</span></button>
      </div></section>
    <div id="ov-pipeline"></div>
    <div class="section-head"><h2>Pipeline stores</h2><span class="muted">Switch runs in the bar above.</span></div>
    <div class="stats">
      ${block("collection", "Collection", "blacklitt-data collect --companies-file input/company_names.txt")}
      ${block("analysis", "Analysis", "blacklitt-data analyze --run latest --no-docling")}
      ${block("parameter", "Parameters", "blacklitt-data parameterize --parameters auto_parameters_v6_1.json --sector Auto --include-drafts")}
    </div>`;
  $("#hero-k").addEventListener("click", openPalette);
  if (!s.parameter.latest) return;
  try {
    const [sum, eng] = await Promise.all([paramSummary(), engineSummary()]);
    const c = sum.summary.counts || {};
    const a = s.analysis.latest?.headline || {};
    const col = s.collection.latest?.headline || {};
    const fp = eng.financial_processing || {};
    const stages = [
      ["Collect", col.annual_reports, "annual reports", "#/companies"],
      ["Read & check", a.ready, `of ${a.annual_reports_analyzed ?? "–"} ready`, "#/companies"],
      ["Normalise", fp.facts_normalised_to_inr_crore ?? c.financial_facts, "facts in INR crore", "#/engine"],
      ["Card", c.observation_cards, `${eng.calculated} calculated locally`, "#/engine"],
      ["Compare", (c.peer_comparisons || 0) + (c.time_comparisons || 0) + (c.norm_comparisons || 0), "time · peer · norm", "#/peers"],
      ["Review", c.review_queue, "for an analyst", "#/review"],
    ];
    $("#ov-pipeline").innerHTML = `<div class="section-head"><h2>This run</h2><span class="mono muted">${esc(sum.run_id)} · ${sum.companies.length} companies · ${esc(sum.periods[0] || "")}–${esc(sum.periods.at(-1) || "")}</span></div>
      <ol class="pipeline">${stages.map(([name, n, note, href], i) => `<li><a href="${href}">
        <span class="step mono">${String(i + 1).padStart(2, "0")}</span><span class="stage">${name}</span>
        <span class="n">${fmtNum(n ?? null, 0)}</span><span class="note">${esc(note)}</span></a></li>`).join("")}</ol>`;
  } catch (err) { $("#ov-pipeline").innerHTML = errorBox(err); }
}

async function engineView() {
  setNav("engine");
  view().innerHTML = `<p class="muted">Loading…</p>`;
  let e;
  try { e = await engineSummary(); }
  catch (err) { view().innerHTML = `<h1>Engine</h1>${errorBox(err)}`; return; }
  const modes = [["derived", "Derived", "Calculated locally from an expression tree over standardised statement rows."],
    ["not_applicable", "Not applicable", "No calculation; the definition follows its normal extraction path."],
    ["direct_extraction", "Direct extraction", "One named disclosure field, read with its own search terms."]];
  const RECORDED = {
    calculation_inputs_missing: "Required input unavailable", calculation_input_ambiguous: "Input mapping ambiguous",
    calculation_not_comparable: "Bad denominator or incompatible inputs", calculation_not_possible: "Expression could not be evaluated",
    value_extraction_required: "A number must be read from the text", derived_metric_calculation_required: "Formula needs inputs not on the statements",
    no_direct_evidence: "No evidence located", no_dropdown_value_matched: "Evidence found, no allowed value matched",
    multiple_dropdown_values_match: "Evidence fits more than one allowed value", confidence_below_minimum: "Below the confidence threshold",
  };
  const fp = e.financial_processing || {};
  const ai = e.ai_review || {};
  const sc = e.status_counts || {};
  const total = e.cards || 1;
  const bar = ["found", "review_required", "not_disclosed", "not_applicable"].filter((k) => sc[k])
    .map((k) => `<span class="seg ${k}" style="flex:${sc[k]}" title="${human(k)} ${sc[k]}"></span>`).join("");
  view().innerHTML = `<h1>Engine</h1>
    <p class="lede">What the V6.1 calculation engine did in run <span class="mono">${esc(e.run_id)}</span>, registry <span class="mono">${esc(e.registry_id || "")} ${esc(e.registry_version || "")}</span>. Arithmetic is local; a model never calculates and never sees a processing diagnostic.</p>
    <div class="section-head"><h2>Calculation modes</h2><span class="muted">${e.definitions} definitions in this run</span></div>
    <div class="modes">${modes.map(([k, label, text]) => `<div class="mode ${k}"><div class="mode-n">${e.modes[k] || 0}</div>
      <div><div class="mode-label">${label}</div><p>${text}</p></div></div>`).join("")}</div>
    <div class="section-head"><h2>Outcomes</h2><span class="muted">${fmtNum(e.cards, 0)} observation cards</span></div>
    <div class="statusbar-chart">${bar}</div>
    <div class="legend">${Object.entries(sc).map(([k, n]) => `<span><i class="sw ${k}"></i>${human(k)} <b class="mono">${fmtNum(n, 0)}</b> · ${(n / total * 100).toFixed(0)}%</span>`).join("")}</div>
    <div class="grid-2">
      <div><h3>What the engine recorded</h3>
        <div class="table-wrap"><table><thead><tr><th>Situation</th><th>Recorded as</th><th class="num">Cards</th></tr></thead><tbody>
        <tr><td>Every input resolved</td><td>${pill("calculated value", "good")}</td><td class="num">${fmtNum(e.calculated, 0)}</td></tr>
        ${e.reasons.map((r) => `<tr class="${r.example_card ? "clickable" : ""}" data-card="${esc(r.example_card || "")}"><td>${esc(RECORDED[r.reason] || human(r.reason))}<br><span class="mono muted">${esc(r.reason)}</span></td>
          <td>${statusPill(r.status)}</td><td class="num">${fmtNum(r.cards, 0)}</td></tr>`).join("")}
        </tbody></table></div>
        <p class="muted">Click a row to open an example card.</p></div>
      <div><h3>Most often missing inputs</h3>
        ${e.top_missing_inputs.length ? `<div class="bars">${e.top_missing_inputs.map((m) => `<div class="bar-row"><span class="mono">${esc(m.input_id)}</span>
          <span class="bar"><i style="width:${(m.cards / e.top_missing_inputs[0].cards * 100).toFixed(1)}%"></i></span><b class="mono">${m.cards}</b></div>`).join("")}</div>
          <p class="muted">Inputs found only in narrative notes, or not broken out on the face of the statements, are recorded as missing instead of guessed.</p>`
          : `<p class="muted">No calculation was blocked by a missing input.</p>`}
        <h3>Guards on every input</h3>
        <ul class="checks"><li>Same company, same financial year, same scope</li><li>Every input uniquely matched and in INR crore</li>
          <li>Zero or negative denominator → not comparable</li><li>A missing input is never replaced or estimated</li></ul></div>
    </div>
    <div class="stats tight">
      <div class="stat"><div class="k">Facts normalised</div><div class="v">${fmtNum(fp.facts_normalised_to_inr_crore ?? null, 0)}</div><p>to INR crore; raw value and unit kept</p></div>
      <div class="stat"><div class="k">Scope assumed consolidated</div><div class="v">${fmtNum(fp.facts_with_assumed_consolidated_scope ?? null, 0)}</div><p>unlabelled scope, flagged as assumed</p></div>
      <div class="stat"><div class="k">Accepted methods listed</div><div class="v">${e.methods_listed}<small>/${e.definitions}</small></div><p>set up in the registry; not yet checked automatically</p></div>
      <div class="stat"><div class="k">Model second read</div><div class="v">${ai.enabled ? fmtNum(ai.cards_submitted ?? ai.calls, 0) : "off"}</div>
        <p>${ai.enabled ? `below ${esc(ai.confidence_threshold)} confidence · ${ai.received || 0} received · ${ai.deferred || 0} deferred` : "cited cards below 0.72 go to Gemini in batches of 25 when enabled"}</p></div>
    </div>`;
  view().querySelectorAll("tr[data-card]").forEach((tr) => tr.dataset.card && tr.addEventListener("click", () => showCard(tr.dataset.card)));
}

async function leadsView() {
  setNav("leads");
  view().innerHTML = `<h1>Leads</h1><p class="lede">Where the outputs say to look first: practice changes, minority practices among peers,
    values outside a configured norm, and deterministic red flags. Companies are ordered by combined weight. These are questions, not findings.</p>
    <div class="toolbar"><select id="lead-kind" aria-label="Lead kind"><option value="">All kinds</option><option value="peer_deviation">peer deviation</option><option value="practice_change">practice change</option>
      <option value="outside_norm">outside norm</option><option value="red_flag">red flag</option></select>
      <input type="search" id="lead-q" placeholder="Filter company or parameter" aria-label="Filter leads"></div><div id="lead-body"><p class="muted">Loading…</p></div>`;
  let leads;
  try { leads = await api(`/api/parameters/${enc(state.parameterRun)}/leads`); }
  catch (err) { $("#lead-body").innerHTML = errorBox(err); return; }
  const kinds = { peer_deviation: "accent", practice_change: "warn", outside_norm: "accent", red_flag: "bad" };
  const render = () => {
    const k = $("#lead-kind").value, q = $("#lead-q").value.toLowerCase();
    const rows = leads.filter((l) => (!k || l.kind === k) && (!q || `${l.symbol} ${l.company_name} ${l.parameter}`.toLowerCase().includes(q)));
    $("#lead-body").innerHTML = rows.length ? `<p class="muted mono">${rows.length} leads · ${new Set(rows.map((r) => r.symbol)).size} companies</p>
      <div class="table-wrap"><table><thead><tr><th class="num">Score</th><th>Company</th>
      <th>Kind</th><th>Parameter</th><th>Year</th><th>Detail</th></tr></thead><tbody>${rows.slice(0, 400).map((l) => `<tr>
        <td class="num score">${l.company_score}</td>
        <td><strong>${esc(l.symbol)}</strong><br><span class="muted">${esc(l.company_name || "")}</span></td>
        <td>${pill(human(l.kind), kinds[l.kind])}</td>
        <td>${l.parameter_id ? `<a href="#/peers/${enc(l.parameter_id)}">${esc(l.parameter || l.parameter_id)}</a>` : esc(l.parameter)}</td>
        <td class="mono">${l.kind === "red_flag" ? `<a href="#/company/${enc(l.symbol)}/${enc(l.period)}">${esc(l.period)}</a>` : esc(l.period)}</td>
        <td class="detail">${esc(l.detail)}</td></tr>`).join("")}</tbody></table></div>`
      : empty(leads.length ? "No leads match the filter." : "No leads in this run.");
  };
  $("#lead-kind").addEventListener("change", render);
  $("#lead-q").addEventListener("input", render);
  render();
}

async function peersView(parameterId) {
  setNav("peers");
  let sum;
  try { sum = await paramSummary(); }
  catch (err) {
    view().innerHTML = `<h1>Peer map</h1>${err.status === 404 ? empty("No parameter run yet.",
      "blacklitt-data parameterize --parameters auto_parameters_v6_1.json --analysis-run latest --sector Auto --include-drafts") : errorBox(err)}`;
    return;
  }
  const params = sum.parameters.filter((p) => p.cards > 0);
  const selected = parameterId || params.find((p) => p.peer && p.status_counts.found)?.parameter_id || params[0]?.parameter_id;
  view().innerHTML = `<h1>Peer map</h1><p class="lede">One parameter at a time: what each company reports, year by year, against the companies in its own sub-group. Only common-basis values are compared.</p>
    <div class="layout-2"><div class="plist-wrap"><div class="plist-tools"><input type="search" id="p-q" placeholder="Search ${params.length} parameters" aria-label="Search parameters">
      <label class="mono"><input type="checkbox" id="p-found" checked> with values</label></div>
      <div class="plist" id="p-list"></div></div><div id="matrix"></div></div>`;
  const list = () => {
    const q = $("#p-q").value.toLowerCase(), onlyFound = $("#p-found").checked;
    $("#p-list").innerHTML = params.filter((p) => (!q || `${p.name} ${p.parameter_id} ${p.category}`.toLowerCase().includes(q)) && (!onlyFound || p.status_counts.found || p.parameter_id === selected))
      .map((p) => `<button data-pid="${esc(p.parameter_id)}" class="${p.parameter_id === selected ? "active" : ""}"><span class="pname">${esc(p.name)}</span>
        <small>${modePill(p.mode)} ${esc(human(p.category || ""))} · ${p.status_counts.found || 0}/${p.cards}</small></button>`).join("") || `<p class="muted pad">No match.</p>`;
    $("#p-list").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { location.hash = `#/peers/${enc(b.dataset.pid)}`; }));
    $("#p-list .active")?.scrollIntoView({ block: "nearest" });
  };
  $("#p-q").addEventListener("input", list);
  $("#p-found").addEventListener("change", list);
  list();
  if (!selected) { $("#matrix").innerHTML = empty("This run has no observation cards."); return; }
  $("#matrix").innerHTML = `<p class="muted">Loading…</p>`;
  try {
    const m = await api(`/api/parameters/${enc(state.parameterRun)}/matrix/${enc(selected)}`);
    const meta = params.find((p) => p.parameter_id === selected) || {};
    const labels = Object.fromEntries((m.allowed_values || []).map((a) => [a.code, a.label]));
    const cell = (c) => {
      if (!c) return `<td class="cell missing">–</td>`;
      const shown = c.code ? (labels[c.code] || c.code) : (c.value !== null ? fmtNum(c.value) : human(c.status));
      const cls = ["cell", ...c.markers, c.status !== "found" ? "missing" : ""].join(" ");
      return `<td class="${cls}" data-card="${esc(c.card_id)}" title="${esc(c.markers.join(", ") || human(c.status))}">${esc(shown)}
        <span class="sub">${c.requires_review ? "review · " : ""}${c.evidence_count} cite${c.evidence_count === 1 ? "" : "s"}</span></td>`;
    };
    const stat = (p, group) => {
      const s = (m.stats[p] || {})[group] || {};
      if (s.median !== undefined) return `md ${fmtNum(s.median)}`;
      const top = Object.entries(s.codes || {}).sort((a, b) => b[1] - a[1])[0];
      return top ? `${esc(labels[top[0]] || top[0])} ${top[1]}/${s.reporting}` : "";
    };
    const groupOf = (r) => r.subsector || r.sector;
    const body = (m.subgroups || []).map((group) => {
      const members = m.rows.filter((r) => groupOf(r) === group);
      if (!members.length) return "";
      return `<tr class="group"><th colspan="2">${esc(human(group))} <span class="muted">· ${members.length} · peer norm</span></th>
        ${m.periods.map((p) => `<th class="norm">${stat(p, group)}</th>`).join("")}</tr>
        ${members.map((r) => `<tr><td><strong>${esc(r.symbol)}</strong><br><span class="muted">${esc(r.name)}</span></td>
          <td>${r.flags.length ? r.flags.map((f) => pill(f, f === "changed" ? "warn" : "accent")).join(" ") : `<span class="muted">–</span>`}</td>
          ${m.periods.map((p) => cell(r.cells[p])).join("")}</tr>`).join("")}`;
    }).join("");
    $("#matrix").innerHTML = `<div class="param-head"><div><p class="pills">${modePill(meta.mode)} ${pill(human(m.parameter.category || ""))} ${pill(m.data_type || "")}</p>
      <h2>${esc(m.parameter.name)}</h2><p class="muted">${esc(m.parameter.description || "")}</p></div>
      <button class="btn" id="def-link"><span>Definition</span><span>↗</span></button></div>
      <div class="legend"><span><i class="dev"></i>Departs from sub-group peers</span>
        <span><i class="chg"></i>Changed from prior year</span><span>– no card</span></div>
      ${m.rows.length ? `<div class="table-wrap"><table class="matrix"><thead><tr><th>Company</th><th>Signals</th>
        ${m.periods.map((p) => `<th>${esc(p)}</th>`).join("")}</tr></thead>
        <tbody>${body}</tbody></table></div>`
        : empty("No cards for this parameter.")}`;
    $("#matrix").querySelectorAll("[data-card]").forEach((td) => td.addEventListener("click", () => showCard(td.dataset.card)));
    $("#def-link").addEventListener("click", () => showDefinition(selected));
  } catch (err) { $("#matrix").innerHTML = errorBox(err); }
}

async function companiesView() {
  setNav("companies");
  view().innerHTML = `<h1>Companies</h1><p class="lede">Every analysed annual report and whether it passed the readiness gates.</p>
    <div class="toolbar"><input type="search" id="c-q" placeholder="Filter symbol" aria-label="Filter companies"><label class="muted"><input type="checkbox" id="c-flags"> only with red flags</label></div>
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
    $("#c-body").innerHTML = `<p class="muted mono">${data.ready}/${data.analyzed} reports ready · ingestion ${esc(data.ingestion_run)}</p>
      <div class="table-wrap"><table><thead><tr><th>Company</th><th>Year</th><th>Ready</th><th>Statements</th><th>Citations</th>
      <th>Accounting checks</th><th class="num">Facts</th><th class="num">Citation cover</th><th class="num">Red flags</th></tr></thead><tbody>
      ${rows.map((r) => `<tr class="clickable" data-go="#/company/${enc(r.symbol)}/${enc(r.period)}">
        <td><strong>${esc(r.symbol)}</strong></td><td class="mono">${esc(r.period)}</td><td>${bool(r.ready, "ready", "blocked")}</td>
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
      ${(f.evidence || []).map((e) => `<div class="muted">${esc(e.line_item)}: ${fmtNum(e.value)}${e.page ? ` · ${citeLink(e.page, symbol, period, `page ${e.page}`)}` : ""}</div>`).join("")}
      </div>`).join("")}</div>` : ""}
    <div class="panel" id="obs"><h2>Observation cards</h2><p class="muted">Loading…</p></div>
    <div class="panel"><h2>Financial statements</h2>
      <div class="toolbar"><select id="stmt" aria-label="Statement">${statements.map((s) => `<option value="${esc(s)}">${esc(human(s.replace("|", " · ")))}</option>`).join("")}</select>
      <input type="search" id="fact-q" placeholder="Filter line items" aria-label="Filter line items"></div><div id="facts"></div></div>
    ${d.comparisons.length ? `<div class="panel"><h2>Year-on-year text changes</h2><div class="toolbar">${d.comparisons.map((c) =>
      `<button class="btn" data-cmp="${esc(c)}">${esc(c.replace("_to_", " → "))}</button>`).join("")}</div><div id="cmp"></div></div>` : ""}`;
  wireCitations(view());
  const renderFacts = () => {
    const [scope, statement] = ($("#stmt").value || "|").split("|");
    const q = $("#fact-q").value.toLowerCase();
    const rows = d.facts.filter((f) => (f.scope || "standalone") === scope && f.statement === statement && (!q || String(f.line_item).toLowerCase().includes(q)));
    $("#facts").innerHTML = rows.length ? `<div class="table-wrap"><table><thead><tr><th>Line item</th><th class="num">Current</th><th class="num">Comparative</th><th>Page</th></tr></thead>
      <tbody>${rows.map((f) => `<tr><td>${esc(f.line_item)}</td><td class="num">${fmtNum(f.value_1)}</td><td class="num">${fmtNum(f.value_2)}</td>
      <td>${f.page ? citeLink(f.page, symbol, period) : "–"}</td></tr>`).join("")}</tbody></table></div>`
      : empty("No extracted rows.");
    wireCitations($("#facts"));
  };
  if (statements.length) { $("#stmt").addEventListener("change", renderFacts); $("#fact-q").addEventListener("input", renderFacts); renderFacts(); }
  else $("#facts").innerHTML = empty("No statement rows were extracted for this report.");
  view().querySelectorAll("[data-cmp]").forEach((b) => b.addEventListener("click", async () => {
    $("#cmp").innerHTML = `<p class="muted">Loading…</p>`;
    try {
      const c = await api(`/api/analysis/${enc(state.analysisRun)}/paragraphs/${enc(symbol)}/${enc(b.dataset.cmp)}`);
      $("#cmp").innerHTML = `<p class="muted mono">${c.changed.length} changed · ${c.added.length} added · ${c.removed.length} removed · ${c.unchanged} unchanged</p>
        ${c.changed.map((x) => `<div class="diff diff-old">${esc(x.old_text)}</div><div class="diff diff-new">${esc(x.new_text)}</div><p class="muted mono">similarity ${fmtNum(x.similarity)}</p>`).join("")}
        ${c.added.map((x) => `<div class="diff diff-new">+ ${esc(x)}</div>`).join("")}
        ${c.removed.map((x) => `<div class="diff diff-old">− ${esc(x)}</div>`).join("")}`;
    } catch (err) { $("#cmp").innerHTML = errorBox(err); }
  }));
  try {
    const cards = await api(`/api/parameters/${enc(state.parameterRun)}/observations?symbol=${enc(symbol)}&period=${enc(period)}`);
    const order = { found: 0, review_required: 1, ambiguous: 1, not_disclosed: 2, not_applicable: 3 };
    const shown = (c) => {
      const n = c.value.normalized_value;
      if (n && typeof n === "object") return "multi-measure";
      return c.value.normalized_code ?? (typeof n === "number" ? fmtNum(n) : "–");
    };
    $("#obs").innerHTML = `<h2>Observation cards · ${cards.length}</h2>` + (cards.length ? `<div class="table-wrap"><table><thead><tr>
      <th>Parameter</th><th>Status</th><th>Value</th><th>Method</th><th class="num">Confidence</th><th class="num">Cites</th></tr></thead><tbody>
      ${cards.sort((a, b) => (order[a.status] ?? 9) - (order[b.status] ?? 9) || a.parameter.name.localeCompare(b.parameter.name)).map((c) => `<tr class="clickable" data-card="${esc(c.card_id)}">
        <td>${esc(c.parameter.name)} <span class="muted mono">${esc(c.period.scope)}</span></td><td>${statusPill(c.status)}</td>
        <td class="mono">${esc(shown(c))}</td><td>${c.provenance?.calculation ? pill("calculated", "accent") : c.provenance?.calculation_diagnostic ? pill("diagnostic") : `<span class="muted mono">${esc(human(c.quality.extraction_method))}</span>`}</td>
        <td class="num">${fmtNum(c.quality.confidence, 2)}</td><td class="num">${c.evidence.length}</td></tr>`).join("")}</tbody></table></div>`
      : `<p class="muted">The selected parameter run has no cards for this company-year.</p>`);
    $("#obs").querySelectorAll("[data-card]").forEach((tr) => tr.addEventListener("click", () => showCard(tr.dataset.card)));
  } catch (err) { $("#obs").innerHTML = `<h2>Observation cards</h2>${errorBox(err)}`; }
}

async function reviewView() {
  setNav("review");
  view().innerHTML = `<h1>Review queue</h1><p class="lede">Cards the pipeline could not settle on its own. Decisions are saved to
    <span class="mono">ui_store/review_decisions.jsonl</span>; the pipeline outputs are never changed.</p>
    <div class="toolbar"><select id="r-status" aria-label="Decision status"><option value="pending">Pending</option><option value="">All</option>
      <option value="supported">Supported</option><option value="ambiguous">Ambiguous</option><option value="unsupported">Unsupported</option></select>
      <select id="r-reason" aria-label="Reason"><option value="">All reasons</option></select>
      <input type="search" id="r-q" placeholder="Filter company or parameter" aria-label="Filter review items"></div><div id="r-body"><p class="muted">Loading…</p></div>`;
  let items;
  const load = async () => { items = await api(`/api/parameters/${enc(state.parameterRun)}/review`); };
  try { await load(); } catch (err) { $("#r-body").innerHTML = errorBox(err); return; }
  const reasons = [...new Set(items.flatMap((i) => i.review_reasons || []))].sort();
  $("#r-reason").innerHTML += reasons.map((r) => `<option value="${esc(r)}">${esc(human(r))}</option>`).join("");
  const render = () => {
    const st = $("#r-status").value, rs = $("#r-reason").value, q = $("#r-q").value.toLowerCase();
    const rows = items.filter((i) => (!st || i.ui_status === st) && (!rs || (i.review_reasons || []).includes(rs)) && (!q || `${i.symbol} ${i.parameter_id}`.toLowerCase().includes(q)));
    const counts = items.reduce((a, i) => ((a[i.ui_status] = (a[i.ui_status] || 0) + 1), a), {});
    $("#r-body").innerHTML = `<p class="muted mono">${Object.entries(counts).map(([k, v]) => `${esc(k)} ${v}`).join(" · ") || "Empty queue"} · showing ${Math.min(rows.length, 300)} of ${rows.length}</p>` +
      (rows.length ? `<div class="table-wrap"><table><thead><tr><th>Company</th><th>Year</th><th>Parameter</th><th>Why</th><th>Suggested</th><th>Status</th></tr></thead><tbody>
        ${rows.slice(0, 300).map((i) => `<tr class="clickable" data-q="${esc(i.queue_id)}"><td><strong>${esc(i.symbol)}</strong></td><td class="mono">${esc(i.period)}</td>
          <td>${esc(human(i.parameter_id))}</td><td>${(i.review_reasons || []).slice(0, 2).map((r) => pill(human(r), "warn")).join(" ")}</td>
          <td class="mono">${esc(i.suggested_code || "–")}</td><td>${statusPill(i.ui_status)}</td></tr>`).join("")}</tbody></table></div>` : empty("Nothing here."));
    $("#r-body").querySelectorAll("[data-q]").forEach((tr) => tr.addEventListener("click", () => reviewItem(items.find((i) => i.queue_id === tr.dataset.q), async () => { await load(); render(); })));
  };
  ["#r-status", "#r-reason"].forEach((s) => $(s).addEventListener("change", render));
  $("#r-q").addEventListener("input", render);
  render();
}

function reviewItem(item, onSaved) {
  const options = (item.allowed_values || []).map((a) => `<option value="${esc(a.code)}" ${a.code === (item.decision?.code || item.suggested_code) ? "selected" : ""}>${esc(a.label)} (${esc(a.code)})</option>`).join("");
  let reviewer = "";
  try { reviewer = localStorage.getItem("reviewer") || ""; } catch (_) { /* storage may be blocked */ }
  openDrawer(`${item.symbol} · ${item.period}`, `
    <h2>${esc(human(item.parameter_id))}</h2><p><strong>${esc(item.question)}</strong></p>
    <p class="pills">${(item.review_reasons || []).map((r) => pill(human(r), "warn")).join(" ")}</p>
    ${item.decision ? `<p>Last decision: ${statusPill(item.decision.decision)} ${item.decision.code ? `<span class="mono">${esc(item.decision.code)}</span>` : ""}
      <span class="muted">${esc(item.decision.decided_at)}${item.decision.reviewer ? ` by ${esc(item.decision.reviewer)}` : ""}</span></p>` : ""}
    <h3>Evidence</h3>${evidenceHtml(item.evidence, item.symbol, item.period)}
    <h3>Decision</h3>
    ${options ? `<p><label>Value <select id="rv-code"><option value="">(keep suggested)</option>${options}</select></label></p>` : ""}
    <p><textarea id="rv-note" rows="3" style="width:100%" placeholder="Note: what the cited page shows">${esc(item.decision?.note || "")}</textarea></p>
    <p><input type="text" id="rv-who" placeholder="Reviewer initials" value="${esc(reviewer)}" aria-label="Reviewer initials"></p>
    <div class="toolbar"><button class="btn good" data-d="supported">Supported</button><button class="btn warn" data-d="ambiguous">Ambiguous</button>
      <button class="btn bad" data-d="unsupported">Unsupported</button><span id="rv-msg" class="muted" role="status"></span></div>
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

// ---------- command palette (⌘K / Ctrl+K / "/") ----------
const VIEWS = [["Overview", "#/"], ["Engine", "#/engine"], ["Leads", "#/leads"], ["Peer map", "#/peers"], ["Companies", "#/companies"], ["Review queue", "#/review"]];
let paletteItems = [], paletteIndex = 0;
async function openPalette() {
  const dlg = $("#palette");
  if (dlg.open) return;
  const items = VIEWS.map(([label, href]) => ({ kind: "view", label, href }));
  try {
    const sum = await paramSummary();
    sum.companies.forEach((c) => items.push({ kind: "company", label: `${c.symbol} · ${c.name}`, href: `#/company/${enc(c.symbol)}/${enc(sum.periods.at(-1))}`, hint: human(c.subsector) }));
    sum.parameters.forEach((p) => items.push({ kind: "parameter", label: p.name, href: `#/peers/${enc(p.parameter_id)}`, hint: p.parameter_id }));
  } catch (_) { /* no parameter run: views only */ }
  paletteItems = items;
  $("#palette-q").value = "";
  renderPalette();
  dlg.showModal();
  $("#palette-q").focus();
}
function renderPalette() {
  const q = $("#palette-q").value.toLowerCase().trim();
  const matches = paletteItems.filter((i) => !q || `${i.label} ${i.hint || ""} ${i.kind}`.toLowerCase().includes(q)).slice(0, 40);
  paletteIndex = Math.min(paletteIndex, Math.max(matches.length - 1, 0));
  $("#palette-list").innerHTML = matches.map((i, k) => `<li role="option" aria-selected="${k === paletteIndex}" data-href="${esc(i.href)}" class="${k === paletteIndex ? "active" : ""}">
    <span class="kind mono">${esc(i.kind)}</span><span class="label">${esc(i.label)}</span>${i.hint ? `<span class="hint mono">${esc(i.hint)}</span>` : ""}</li>`).join("")
    || `<li class="none muted">No match</li>`;
  $("#palette-list").querySelectorAll("[data-href]").forEach((li) => li.addEventListener("click", () => goPalette(li.dataset.href)));
  $("#palette-list .active")?.scrollIntoView({ block: "nearest" });
}
function goPalette(href) { $("#palette").close(); location.hash = href; }

// ---------- router ----------
async function route() {
  closeDrawer();
  const parts = location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
  try {
    if (!parts[0]) await overviewView();
    else if (parts[0] === "engine") await engineView();
    else if (parts[0] === "leads") await leadsView();
    else if (parts[0] === "peers") await peersView(parts[1]);
    else if (parts[0] === "companies") await companiesView();
    else if (parts[0] === "company") await companyView(parts[1], parts[2]);
    else if (parts[0] === "review") await reviewView();
    else view().innerHTML = empty("Page not found.");
  } catch (err) { view().innerHTML = errorBox(err); }
  view().focus({ preventScroll: true });
  window.scrollTo(0, 0);
}

$("#drawer-close").addEventListener("click", closeDrawer);
$("#palette-q").addEventListener("input", () => { paletteIndex = 0; renderPalette(); });
$("#palette-q").addEventListener("keydown", (ev) => {
  const n = $("#palette-list").querySelectorAll("[data-href]").length;
  if (ev.key === "ArrowDown") { ev.preventDefault(); paletteIndex = Math.min(paletteIndex + 1, n - 1); renderPalette(); }
  else if (ev.key === "ArrowUp") { ev.preventDefault(); paletteIndex = Math.max(paletteIndex - 1, 0); renderPalette(); }
  else if (ev.key === "Enter") { const a = $("#palette-list .active"); if (a) goPalette(a.dataset.href); }
});
$("#palette").addEventListener("click", (ev) => { if (ev.target === $("#palette")) $("#palette").close(); });
$("#kbar").addEventListener("click", openPalette);
let gPending = false;
document.addEventListener("keydown", (ev) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || "");
  if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === "k") { ev.preventDefault(); openPalette(); return; }
  if (ev.key === "Escape") { closeDrawer(); return; }
  if (typing || ev.metaKey || ev.ctrlKey || ev.altKey) return;
  if (ev.key === "/") { ev.preventDefault(); openPalette(); return; }
  if (ev.key === "g") { gPending = true; setTimeout(() => (gPending = false), 900); return; }
  if (gPending) {
    const go = { o: "#/", e: "#/engine", l: "#/leads", p: "#/peers", c: "#/companies", r: "#/review" }[ev.key];
    gPending = false;
    if (go) location.hash = go;
  }
});
$("#analysis-run").addEventListener("change", (ev) => { state.analysisRun = ev.target.value; route(); });
$("#parameter-run").addEventListener("change", (ev) => { state.parameterRun = ev.target.value; state.paramSummary = null; state.engine = null; route(); });
window.addEventListener("hashchange", route);
loadRuns().catch(() => {}).finally(route);
