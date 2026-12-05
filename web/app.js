"use strict";
// Single-page UI for the AI Bug Triage Platform. All text is inserted with textContent
// (never innerHTML) so ticket content can't inject markup.

const app = document.getElementById("app");
let me = null;
let model = null;

// ---------- tiny helpers ----------------------------------------------------------------------
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key === "class") el.className = value;
    // Set styles through the CSSOM: the Content-Security-Policy blocks style="" attributes.
    else if (key === "style") el.style.cssText = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    method: options.method || "GET",
    headers: options.body ? { "Content-Type": "application/json" } : {},
    body: options.body ? JSON.stringify(options.body) : undefined,
    credentials: "same-origin",
  });
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && path !== "/api/login") { me = null; renderLogin(); throw new Error(data.error); }
  if (!response.ok) throw new Error(data.error || "Request failed.");
  return data;
}

function toast(message) {
  const el = document.getElementById("toast");
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => el.classList.remove("show"), 2600);
}

const can = (permission) => me && me.permissions.includes(permission);
const sev = (value) => value ? h("span", { class: `badge sev-${value}` }, value) : h("span", { class: "sub" }, "—");
const status = (value) => h("span", { class: `badge st-${value}` }, value);
const pct = (value) => value === null || value === undefined ? "—" : `${Math.round(value * 100)}%`;
const when = (ts) => new Date(ts * 1000).toLocaleString();

function confidence(value) {
  return h("span", { class: "conf" },
    h("span", { class: `bar ${value < 0.6 ? "low" : ""}` }, h("span", { style: `width:${Math.round(value * 100)}%` })),
    `${Math.round(value * 100)}% confident`);
}

function words(list) {
  return list && list.length ? h("span", { class: "words" }, list.map((w) => h("span", {}, w))) : h("span", { class: "sub" }, "none");
}

function busy(button, work) {
  return async (event) => {
    event && event.preventDefault();
    button.disabled = true;
    try { await work(); } catch (error) { if (error.message) toast(error.message); } finally { button.disabled = false; }
  };
}

// ---------- shell -----------------------------------------------------------------------------
const VIEWS = [
  { id: "report", label: "Report a bug", permission: "submit" },
  { id: "mine", label: "My reports", permission: "submit", hideFor: "view_all" },
  { id: "queue", label: "Triage queue", permission: "view_all" },
  { id: "dashboard", label: "Dashboard", permission: "metrics" },
  { id: "model", label: "AI model", permission: "review" },
];

function renderShell() {
  document.querySelector(".topbar").hidden = false;
  document.getElementById("who").textContent = `${me.display_name} · ${me.role}`;
  const nav = document.getElementById("nav");
  nav.replaceChildren(...VIEWS.filter((v) => can(v.permission) && !(v.hideFor && can(v.hideFor)))
    .map((v) => h("a", { href: `#/${v.id}`, "data-view": v.id }, v.label)));
}

function route() {
  if (!me) return;
  const [view, arg] = location.hash.replace(/^#\/?/, "").split("?")[0].split("/");
  const fallback = can("view_all") ? "queue" : "report";
  document.querySelectorAll("nav a").forEach((a) => a.classList.toggle("active", a.dataset.view === (view || fallback)));
  const views = { report: renderReport, mine: renderMine, queue: renderQueue, ticket: renderTicket,
                  dashboard: renderDashboard, model: renderModel };
  (views[view] || views[fallback])(arg);
  window.scrollTo(0, 0);
}

// ---------- login -----------------------------------------------------------------------------
function renderLogin() {
  document.querySelector(".topbar").hidden = true;
  const user = h("input", { id: "user", autocomplete: "username", required: true });
  const pass = h("input", { id: "pass", type: "password", autocomplete: "current-password", required: true });
  const error = h("p", { class: "error", role: "alert" });
  const submit = h("button", { type: "submit" }, "Sign in");
  const fill = (name) => () => { user.value = name; pass.value = "demo1234"; };
  const form = h("form", { class: "card login" },
    h("h1", {}, "AI Bug Triage Platform"),
    h("p", { class: "lead" }, "Sign in to report bugs or review AI triage recommendations."),
    h("label", { for: "user" }, "Username"), user,
    h("label", { for: "pass" }, "Password"), pass,
    error, submit,
    h("div", { class: "demo" }, h("strong", {}, "Demo accounts "), "(password demo1234): ",
      h("div", { class: "row", style: "margin-top:.4rem" },
        ["reporter", "triager", "manager"].map((name) => h("button", { type: "button", class: "secondary", onclick: fill(name) }, name)))));
  form.addEventListener("submit", busy(submit, async () => {
    error.textContent = "";
    try {
      await api("/api/login", { method: "POST", body: { username: user.value, password: pass.value } });
      await start();
    } catch (e) { error.textContent = e.message; }
  }));
  app.replaceChildren(form);
  user.focus();
}

// ---------- recommendation panel (shared) ------------------------------------------------------
function recommendationPanel(ai, title = "AI triage recommendation") {
  const logs = ai.log_analysis;
  return h("div", { class: "rec" },
    h("h2", {}, title),
    ai.attention && ai.attention.length
      ? h("div", { class: "callout" }, h("strong", {}, "Needs careful review: "), ai.attention.join(", "))
      : null,
    h("dl", {},
      h("dt", {}, "Category"), h("dd", {}, h("strong", {}, ai.category), " ", confidence(ai.category_confidence),
        ai.category_alternatives && ai.category_alternatives.length
          ? h("div", { class: "sub" }, "Next best: ", ai.category_alternatives.map((a) => `${a.label} (${pct(a.p)})`).join(", "))
          : null),
      h("dt", {}, "Why"), h("dd", {}, words(ai.category_evidence)),
      h("dt", {}, "Severity"), h("dd", {}, sev(ai.severity), " ", confidence(ai.severity_confidence),
        ai.model_severity !== ai.severity ? h("div", { class: "sub" }, `Model said ${ai.model_severity}; raised by rule`) : null),
      h("dt", {}, "Severity cues"), h("dd", {}, words(ai.severity_evidence),
        (ai.severity_signals || []).map((s) => h("div", { class: "sub" }, `Rule: ${s}`))),
      h("dt", {}, "Assign to"), h("dd", {}, h("strong", {}, ai.team), h("div", { class: "sub" }, `Routing rule: ${ai.routing_rule}`)),
      h("dt", {}, "Summary"), h("dd", {}, ai.summary, ai.summary_source === "llm" ? h("div", { class: "sub" }, "Generated by LLM") : null),
      h("dt", {}, "Duplicate?"), h("dd", {}, ai.possible_duplicate
        ? h("span", {}, h("span", { class: "badge flag" }, `Likely duplicate of #${ai.possible_duplicate.id}`), " ",
            `${ai.possible_duplicate.title} (${pct(ai.possible_duplicate.similarity)} similar)`)
        : "No duplicate found"),
      ai.similar_tickets && ai.similar_tickets.length ? [h("dt", {}, "Related"), h("dd", {},
        ai.similar_tickets.map((t) => h("div", {}, h("a", { href: `#/ticket/${t.id}` }, `#${t.id}`), ` ${t.title} · ${pct(t.similarity)}`)))] : null,
      logs ? [h("dt", {}, "Log analysis"), h("dd", {},
        `${logs.lines} lines · ${logs.error_count} error(s)`,
        logs.exceptions.length ? h("div", {}, "Exceptions: ", words(logs.exceptions)) : null,
        logs.http_5xx.length ? h("div", {}, `HTTP errors: ${logs.http_5xx.join(", ")}`) : null,
        logs.first_seen ? h("div", { class: "sub" }, `From ${logs.first_seen} to ${logs.last_seen}`) : null,
        logs.top_error ? h("div", { class: "sub" }, `Top error: ${logs.top_error}`) : null)] : null));
}

// ---------- report a bug ----------------------------------------------------------------------
function renderReport() {
  const title = h("input", { id: "title", maxlength: 160, placeholder: "e.g. Users are logged out right after signing in", required: true });
  const description = h("textarea", { id: "description", rows: 6, maxlength: 4000, required: true,
    placeholder: "What happened, who is affected, how to reproduce it, and whether there is a workaround." });
  const logs = h("textarea", { id: "logs", class: "mono", rows: 5, maxlength: 20000,
    placeholder: "2026-12-01 10:15:02 ERROR AuthService - TokenExpiredException: ..." });
  const error = h("p", { class: "error", role: "alert" });
  const submit = h("button", { type: "submit" }, "Submit report");
  const result = h("div", { class: "card", hidden: true });
  const form = h("form", { class: "card" },
    h("h2", {}, "New bug report"),
    h("label", { for: "title" }, "Title"), title,
    h("label", { for: "description" }, "Description"), description,
    h("label", { for: "logs" }, "Logs ", h("span", { class: "hint" }, "(optional — paste stack traces or log lines)")), logs,
    error, h("div", { class: "row" }, submit));
  form.addEventListener("submit", busy(submit, async () => {
    error.textContent = "";
    try {
      const ticket = await api("/api/tickets", { method: "POST", body: { title: title.value, description: description.value, logs: logs.value } });
      result.hidden = false;
      result.replaceChildren(
        h("div", { class: "callout ok" }, `Report #${ticket.id} received. A triage engineer will review the suggestions below.`),
        recommendationPanel(ticket.ai, "Triage findings"),
        can("review") ? h("div", { class: "row end", style: "margin-top:1rem" }, h("a", { href: `#/ticket/${ticket.id}` }, "Open review →")) : null);
      form.reset();
    } catch (e) { error.textContent = e.message; }
  }));
  app.replaceChildren(
    h("h1", {}, "Report a bug"),
    h("p", { class: "lead" }, "The AI suggests a category, severity, owning team and summary, and checks for duplicates. A human always makes the final call."),
    h("div", { class: "grid two" }, form, result));
}

// ---------- reporter's own tickets --------------------------------------------------------------
async function renderMine() {
  app.replaceChildren(h("h1", {}, "My reports"), h("p", { class: "lead" }, "Triage findings and status for the bugs you reported."));
  const tickets = await api("/api/tickets");
  app.append(h("div", { class: "card" }, tickets.length ? h("table", {},
    h("thead", {}, h("tr", {}, ["#", "Title", "Suggested severity", "Team", "Status"].map((c) => h("th", {}, c)))),
    h("tbody", {}, tickets.map((t) => h("tr", {},
      h("td", {}, t.id), h("td", { class: "title" }, t.title, h("div", { class: "sub" }, t.ai.summary)),
      h("td", {}, sev(t.final_severity || t.ai.severity)), h("td", {}, t.final_team || t.ai.team), h("td", {}, status(t.status))))))
    : h("p", { class: "empty" }, "You have not reported any bugs yet.")));
}

// ---------- triage queue ------------------------------------------------------------------------
async function renderQueue() {
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  const filter = params.get("status") || "pending";
  const tickets = await api(`/api/tickets${filter === "all" ? "" : `?status=${filter}`}`);
  const importButton = (source, label) => {
    const button = h("button", { class: "secondary" }, label);
    button.addEventListener("click", busy(button, async () => {
      const result = await api("/api/import", { method: "POST", body: { source } });
      toast(`${result.created} new ticket(s) imported from ${source} (${result.mode} data), ${result.fetched - result.created} already known`);
      renderQueue();
    }));
    return button;
  };
  app.replaceChildren(
    h("div", { class: "row" }, h("div", {}, h("h1", {}, "Triage queue"),
      h("p", { class: "lead" }, "Every ticket arrives with AI suggestions. Review, correct, or merge duplicates.")),
      h("div", { class: "spacer" }),
      can("import") ? [importButton("jira", "Import from Jira"), importButton("github", "Import from GitHub")] : null),
    h("div", { class: "card" },
      h("div", { class: "filters", style: "margin-bottom:.75rem" }, ["pending", "approved", "corrected", "duplicate", "all"].map((s) =>
        h("button", { class: s === filter ? "on" : "", onclick: () => { location.hash = `#/queue?status=${s}`; } }, s))),
      tickets.length ? h("table", {},
        h("thead", {}, h("tr", {}, ["#", "Ticket", "Category", "Severity", "Team", "Flags", "Status"].map((c) => h("th", {}, c)))),
        h("tbody", {}, tickets.map((t) => h("tr", { class: "clickable", onclick: () => { location.hash = `#/ticket/${t.id}`; } },
          h("td", {}, t.id),
          h("td", { class: "title" }, t.title, h("div", { class: "sub" }, `${t.source}${t.external_ref ? " " + t.external_ref : ""} · ${t.reporter} · ${when(t.created_at)}`)),
          h("td", {}, t.final_category || t.ai.category, h("div", { class: "sub" }, pct(t.ai.category_confidence))),
          h("td", {}, sev(t.final_severity || t.ai.severity)),
          h("td", {}, t.final_team || t.ai.team),
          h("td", {}, t.ai.possible_duplicate ? h("span", { class: "badge flag" }, `dup of #${t.ai.possible_duplicate.id}`) : null,
            t.ai.log_analysis ? h("span", { class: "badge chip" }, "logs") : null,
            t.ai.category_confidence < 0.6 ? h("span", { class: "badge flag" }, "low conf.") : null),
          h("td", {}, status(t.status))))))
        : h("p", { class: "empty" }, filter === "pending" ? "Queue is empty. Import tickets or submit a report." : "No tickets with this status.")));
}

// ---------- ticket review -----------------------------------------------------------------------
async function renderTicket(id) {
  if (!model && can("review")) model = await api("/api/model");
  const t = await api(`/api/tickets/${id}`);
  const ai = t.ai;
  const left = h("div", { class: "card" },
    h("div", { class: "row" }, status(t.status), h("span", { class: "sub" }, `#${t.id} · ${t.source}${t.external_ref ? " " + t.external_ref : ""} · reported by ${t.reporter} · ${when(t.created_at)}`)),
    h("h1", { style: "margin-top:.5rem" }, t.title),
    h("h3", {}, "Description"), h("div", { class: "desc" }, t.description),
    t.logs ? [h("h3", {}, "Logs"), h("pre", {}, t.logs)] : null);
  const right = h("div", { class: "card" }, recommendationPanel(ai));
  if (can("review")) right.append(t.status === "pending" ? reviewForm(t) : decision(t));
  app.replaceChildren(h("p", {}, h("a", { href: "#/queue" }, "← Back to queue")), h("div", { class: "grid two" }, left, right));
}

function decision(t) {
  const box = h("div", {},
    h("h3", {}, "Human decision"),
    t.status === "duplicate"
      ? h("p", {}, "Closed as duplicate of ", h("a", { href: `#/ticket/${t.duplicate_of}` }, `#${t.duplicate_of}`))
      : h("p", {}, sev(t.final_severity), ` ${t.final_category} → ${t.final_team}`),
    h("p", { class: "sub" }, `By ${t.reviewer} on ${when(t.reviewed_at)}${t.review_note ? ` — “${t.review_note}”` : ""}`));
  if (t.status === "approved" || t.status === "corrected") {
    const button = h("button", { class: "secondary" }, "Preview Jira update");
    const out = h("div");
    button.addEventListener("click", busy(button, async () => {
      out.replaceChildren(h("pre", {}, JSON.stringify(await api(`/api/tickets/${t.id}/jira-payload`), null, 2)));
    }));
    box.append(button, out);
  }
  return box;
}

function reviewForm(t) {
  const ai = t.ai;
  const select = (options, value) => h("select", {}, options.map((o) => h("option", { value: o, selected: o === value }, o)));
  const category = select(model.categories, ai.category);
  const severity = select([...model.severities].reverse(), ai.severity);
  const team = h("input", { value: ai.team, list: "teams" });
  const teams = h("datalist", { id: "teams" }, [...new Set(Object.values(model.routing))].map((v) => h("option", { value: v })));
  category.addEventListener("change", () => { team.value = model.routing[category.value] || team.value; });
  const note = h("input", { placeholder: "Optional note for the team" });
  const candidates = ai.similar_tickets || [];
  const dupOf = h("input", { type: "number", min: 1, placeholder: "Original ticket #", value: ai.possible_duplicate ? ai.possible_duplicate.id : "" });
  const send = (action, extra = {}) => async () => {
    await api(`/api/tickets/${t.id}/review`, { method: "POST", body: { action, note: note.value, ...extra } });
    toast(action === "approve" ? "Approved and routed" : action === "correct" ? "Correction saved — the model will learn from it" : "Marked as duplicate");
    renderTicket(t.id);
  };
  const approve = h("button", { class: "good" }, `Approve: ${ai.severity} → ${ai.team}`);
  approve.addEventListener("click", busy(approve, send("approve")));
  const correct = h("button", {}, "Save correction");
  correct.addEventListener("click", busy(correct, () => send("correct", { category: category.value, severity: severity.value, team: team.value })()));
  const duplicate = h("button", { class: "secondary" }, "Close as duplicate");
  duplicate.addEventListener("click", busy(duplicate, () => send("duplicate", { duplicate_of: Number(dupOf.value) })()));
  return h("div", {},
    h("h3", {}, "Your decision"),
    h("label", {}, "Note"), note,
    h("div", { class: "row", style: "margin-top:.8rem" }, approve),
    h("h3", {}, "Or correct the AI"),
    h("div", { class: "grid", style: "grid-template-columns:1fr 1fr 1fr" },
      h("div", {}, h("label", {}, "Category"), category),
      h("div", {}, h("label", {}, "Severity"), severity),
      h("div", {}, h("label", {}, "Team"), team, teams)),
    h("div", { class: "row", style: "margin-top:.6rem" }, correct),
    h("h3", {}, "Or merge"),
    h("div", { class: "row" }, h("div", { style: "width:160px" }, dupOf), duplicate,
      candidates.length ? h("span", { class: "sub" }, "Similar: ", candidates.map((c) =>
        h("button", { type: "button", class: "secondary", style: "padding:.1rem .45rem;margin-left:.25rem",
          title: c.title, onclick: () => { dupOf.value = c.id; } }, `#${c.id} (${pct(c.similarity)})`))) : null));
}

// ---------- dashboard ---------------------------------------------------------------------------
function metricRow(label, value, base) {
  return h("div", { class: "metric" }, h("span", {}, label),
    h("div", { class: "track" }, h("div", { class: `fill ${base ? "base" : ""}`, style: `width:${Math.round(value * 100)}%` }),
      h("div", { class: "target", style: "left:90%", title: "90% target" })),
    h("span", { class: "num" }, pct(value)));
}

function hbars(counts, max) {
  const entries = Object.entries(counts);
  if (!entries.length) return h("p", { class: "sub" }, "No open tickets.");
  const top = max || Math.max(...entries.map(([, v]) => v), 1);
  return entries.map(([label, v]) => h("div", { class: "hbar" }, h("span", {}, label),
    h("div", { class: "track" }, h("div", { class: "fill", style: `width:${(v / top) * 100}%` })), h("span", { class: "num" }, v)));
}

async function renderDashboard() {
  const [m, audit] = await Promise.all([api("/api/metrics"), api("/api/audit")]);
  const run = m.model.metrics;
  const kpi = (value, label) => h("div", { class: "card kpi" }, h("div", { class: "value" }, value), h("div", { class: "label" }, label));
  app.replaceChildren(
    h("h1", {}, "Project dashboard"),
    h("p", { class: "lead" }, "Success measures from the project proposal: accuracy, duplicates, and time to triage."),
    h("div", { class: "grid kpis" },
      kpi(m.total, "tickets in the platform"),
      kpi(m.pending, "waiting for review"),
      kpi(pct(m.agreement.category), "reviewers agreed with AI category"),
      kpi(pct(m.agreement.severity), "agreed with AI severity"),
      kpi(m.duplicates_confirmed, `duplicates caught${m.duplicate_precision !== null ? ` · ${pct(m.duplicate_precision)} of AI flags confirmed` : ""}`),
      kpi(m.median_review_seconds === null ? "—" : m.median_review_seconds < 120 ? `${m.median_review_seconds} s`
        : `${Math.round(m.median_review_seconds / 60)} min`, "median time to triage (web reports)")),
    h("div", { class: "grid two", style: "margin-top:1rem" },
      h("div", { class: "card" },
        h("h2", {}, "Model accuracy on held-out tickets"),
        h("p", { class: "sub" }, `Trained on ${run.train_size}, tested on ${run.test_size} unseen tickets. Red line = 90% target.`),
        metricRow("Category", run.category_accuracy),
        metricRow("Severity (exact)", run.severity_accuracy),
        metricRow("Severity (±1 level)", run.severity_within_one),
        metricRow("Team routing", run.routing_accuracy),
        metricRow("Lab 8 keyword rules", run.baseline_category_accuracy, true),
        h("p", { class: "legend" }, "The grey bar is the previous increment's keyword approach on the same test set.")),
      h("div", { class: "card" },
        h("h2", {}, "Open queue"),
        h("h3", {}, "By severity"), hbars(m.open_by_severity),
        h("h3", {}, "By team"), hbars(m.open_by_team),
        h("h3", {}, "By source"), hbars(m.by_source))),
    h("div", { class: "card", style: "margin-top:1rem" },
      h("h2", {}, "Audit trail"),
      h("table", {}, h("tbody", {}, audit.map((a) => h("tr", {},
        h("td", { class: "sub" }, when(a.at)), h("td", {}, a.username), h("td", {}, a.action),
        h("td", {}, a.ticket_id ? h("a", { href: `#/ticket/${a.ticket_id}` }, `#${a.ticket_id}`) : "")))))));
}

// ---------- model -------------------------------------------------------------------------------
async function renderModel() {
  model = await api("/api/model");
  const runs = model.runs;
  const retrain = h("button", {}, "Retrain with reviewer feedback");
  retrain.addEventListener("click", busy(retrain, async () => {
    const r = await api("/api/model/retrain", { method: "POST", body: {} });
    toast(`Retrained on ${r.corpus_size} tickets (${r.human_reviewed_examples} from human reviews)`);
    renderModel();
  }));
  const inputs = {};
  const saveRules = h("button", { class: "secondary" }, "Save routing rules");
  saveRules.addEventListener("click", busy(saveRules, async () => {
    const rules = Object.fromEntries(Object.entries(inputs).map(([k, el]) => [k, el.value]));
    await api("/api/routing", { method: "PUT", body: { rules } });
    toast("Routing rules updated — new tickets use them immediately");
    renderModel();
  }));
  app.replaceChildren(
    h("div", { class: "row" }, h("div", {}, h("h1", {}, "AI model"),
      h("p", { class: "lead" }, `Naive Bayes classifiers + TF-IDF similarity, trained on ${model.training_size} labelled tickets. ` +
        (model.llm_enabled ? "LLM summaries are on." : "Summaries are extractive (set ANTHROPIC_API_KEY to enable LLM summaries)."))),
      h("div", { class: "spacer" }), can("retrain") ? retrain : null),
    h("div", { class: "grid two" },
      h("div", { class: "card" },
        h("h2", {}, "Training runs"),
        h("table", {},
          h("thead", {}, h("tr", {}, ["When", "By", "Tickets", "Category", "Severity", "Routing"].map((c) => h("th", {}, c)))),
          h("tbody", {}, runs.map((r) => h("tr", {}, h("td", { class: "sub" }, when(r.created_at)), h("td", {}, r.trained_by),
            h("td", {}, r.corpus_size), h("td", {}, pct(r.metrics.category_accuracy)), h("td", {}, pct(r.metrics.severity_accuracy)),
            h("td", {}, pct(r.metrics.routing_accuracy))))))),
      h("div", { class: "card" },
        h("h2", {}, "Routing rules"),
        h("p", { class: "sub" }, "Team leads own these. Category → team that receives the ticket."),
        Object.entries(model.routing).map(([category, team]) => {
          inputs[category] = h("input", { value: team, disabled: !can("routing") });
          return h("div", { class: "grid", style: "grid-template-columns:1fr 1fr; align-items:center; margin:.3rem 0" }, h("span", {}, category), inputs[category]);
        }),
        can("routing") ? h("div", { class: "row end", style: "margin-top:.6rem" }, saveRules) : null)),
    h("div", { class: "card", style: "margin-top:1rem" },
      h("h2", {}, "Reviewer corrections (training feedback)"),
      model.feedback.length ? h("table", {},
        h("thead", {}, h("tr", {}, ["Ticket", "Field", "AI said", "Human said", "By"].map((c) => h("th", {}, c)))),
        h("tbody", {}, model.feedback.map((f) => h("tr", {},
          h("td", {}, h("a", { href: `#/ticket/${f.ticket_id}` }, `#${f.ticket_id}`), " ", h("span", { class: "sub" }, f.title)),
          h("td", {}, f.field), h("td", {}, f.ai_value), h("td", {}, h("strong", {}, f.human_value)), h("td", {}, f.reviewer)))))
        : h("p", { class: "empty" }, "No corrections yet. When reviewers override the AI, the corrections appear here and are used at the next retrain.")));
}

// ---------- start -------------------------------------------------------------------------------
async function start() {
  try { me = await api("/api/me"); } catch { return renderLogin(); }
  model = null;
  renderShell();
  route();
}

window.addEventListener("hashchange", route);
document.getElementById("logout").addEventListener("click", async () => {
  await api("/api/logout", { method: "POST", body: {} }).catch(() => {});
  me = null;
  location.hash = "";
  renderLogin();
});
start();
