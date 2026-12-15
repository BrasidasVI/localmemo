"use strict";

const $ = (sel, el = document) => el.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (n) => (n == null ? "—" : Number(n).toLocaleString());
const api = async (path, opts) => {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText);
  return r.json();
};

const DOC_NAMES = { caa2021: "US Appropriations Act 2021", corporations_act: "Corporations Act (Aus)", far: "Federal Acquisition Reg." };
const READER_NAMES = { sonnet: "Claude Sonnet", savant: "Savant", opus: "Claude Opus" };
let currentDoc = null;

/* ------------------------------------------------------------ references */

// Bracketed references in memos and answers, e.g. [EE:212], [s 254SA], [16.505], [A:736(a)].
const BRACKET_REF = /\[((?:[A-Z]{1,3}:L?\d+[A-Za-z0-9.\-]*|s{1,2} \d+[A-Z]{0,4}|\d{1,2}\.\d{3,4}(?:-\d+)?)[^\]]{0,40})\]/g;
// Unbracketed section numbers in answers, per document.
const BARE_REF = {
  corporations_act: /\b(ss? )(\d{2,4}[A-Z]{0,4})(?=[\s(,.;:)])/g,
  far: /(?<![\d.])(\d{1,2}\.\d{3,4}(?:-\d{1,4})?)(?=[\s(,.;:)])/g,
};

function refKey(inner) {
  const m = inner.match(/^([A-Z]{1,3}:L?\d+[A-Za-z0-9.\-]*?|s{1,2} \d+[A-Z]{0,4}|\d{1,2}\.\d{3,4}(?:-\d+)?)(?=$|[\s(,;])/);
  if (!m) return inner;
  return m[1].replace(/^ss /, "s ");
}

function linkRefs(html) {
  if (!currentDoc) return html;
  // Work only outside tags.
  return html.split(/(<[^>]+>)/).map((part) => {
    if (part.startsWith("<")) return part;
    let out = part.replace(BRACKET_REF, (all, inner) =>
      `<button class="ref" data-key="${esc(refKey(inner))}">${inner}</button>`);
    const bare = BARE_REF[currentDoc];
    if (bare) {
      out = out.split(/(<button[^>]*>[^<]*<\/button>)/).map((seg) => seg.startsWith("<button") ? seg :
        seg.replace(bare, (all, a, b) => currentDoc === "far"
          ? `<button class="ref" data-key="${a}">${a}</button>`
          : `${a}<button class="ref" data-key="s ${b}">${b}</button>`)).join("");
    }
    return out;
  }).join("");
}

/* ------------------------------------------------------------ markdown (small, safe subset) */

function inline(s) {
  return esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
}

function markdown(src) {
  const lines = String(src || "").replace(/\r/g, "").split("\n");
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    let m;
    if ((m = line.match(/^(#{1,6})\s+(.*)$/))) {
      const n = Math.min(m[1].length + 1, 4);
      out.push(`<h${n}>${inline(m[2])}</h${n}>`); i++; continue;
    }
    if (/^\s*\|.*\|\s*$/.test(line) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const head = cells(line); i += 2;
      const rows = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) rows.push(cells(lines[i++]));
      out.push(`<table><thead><tr>${head.map((c) => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>` +
        rows.map((r) => `<tr>${r.map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`).join("") + "</tbody></table>");
      continue;
    }
    if (/^\s*>/.test(line)) {
      const buf = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
      out.push(`<blockquote>${buf.map(inline).join("<br>")}</blockquote>`); continue;
    }
    if (/^\s*([-*]|\d+[.)])\s+/.test(line)) {
      const ordered = /^\s*\d+[.)]/.test(line);
      const items = [];
      while (i < lines.length && (/^\s*([-*]|\d+[.)])\s+/.test(lines[i]) || (/^\s{2,}\S/.test(lines[i]) && items.length))) {
        const l = lines[i++];
        if (/^\s*([-*]|\d+[.)])\s+/.test(l)) {
          const depth = l.match(/^\s*/)[0].length >= 2 ? 1 : 0;
          items.push({ depth, text: l.replace(/^\s*([-*]|\d+[.)])\s+/, "") });
        } else items[items.length - 1].text += " " + l.trim();
      }
      const tag = ordered ? "ol" : "ul";
      let html = `<${tag}>`, open = 0;
      for (const it of items) {
        if (it.depth > open) { html += "<ul>"; open = 1; }
        else if (it.depth < open) { html += "</ul>"; open = 0; }
        html += `<li>${inline(it.text)}</li>`;
      }
      if (open) html += "</ul>";
      out.push(html + `</${tag}>`); continue;
    }
    const buf = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|\s*>|\s*([-*]|\d+[.)])\s+|\s*\|.*\|\s*$)/.test(lines[i])) buf.push(lines[i++]);
    if (!buf.length) { buf.push(lines[i++]); }
    out.push(`<p>${buf.map(inline).join("<br>")}</p>`);
  }
  return linkRefs(out.join("\n"));
}

/* ------------------------------------------------------------ source drawer */

async function openSource(key) {
  const drawer = $("#drawer");
  drawer.hidden = false;
  $("#srcTitle").textContent = key;
  $("#srcWhere").textContent = "Loading…";
  $("#srcText").textContent = "";
  try {
    const s = await api(`/api/source/${currentDoc}/${encodeURIComponent(key)}`);
    $("#srcTitle").textContent = `${s.key} ${s.label && !s.label.startsWith(s.key) ? "— " + s.label.slice(0, 90) : ""}`;
    $("#srcWhere").textContent = s.where || DOC_NAMES[currentDoc];
    $("#srcText").textContent = s.text + (s.truncated ? "\n\n…" : "");
  } catch (e) {
    $("#srcWhere").textContent = "";
    $("#srcText").textContent = `Could not find ${key} in the document.`;
  }
}
document.addEventListener("click", (e) => {
  const b = e.target.closest(".ref");
  if (b) { e.preventDefault(); openSource(b.dataset.key); }
});
$("#drawerClose").onclick = () => { $("#drawer").hidden = true; };
document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("#drawer").hidden = true; });

/* ------------------------------------------------------------ replay list */

let RUNS = [];
async function loadList() {
  RUNS = await api("/api/runs");
  renderList();
}

function renderList() {
  const f = $("#filter").value.trim().toLowerCase();
  const groups = { live: [], fresh: [], original: [] };
  for (const run of RUNS) for (const it of run.items) {
    if (f && !it.question.toLowerCase().includes(f) && !it.id.toLowerCase().includes(f)) continue;
    (groups[it.set] || groups.original).push(it);
  }
  const titles = { live: "Your questions", fresh: "Savant's fresh questions", original: "Cross-model questions" };
  const stamp = (run) => run.slice(0, 15).replace(/(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d).*/, "$3/$2 $4:$5 UTC");
  let html = "";
  for (const g of ["live", "fresh", "original"]) {
    if (!groups[g].length) continue;
    html += `<div class="group">${titles[g]}</div>`;
    for (const it of groups[g]) {
      html += `<button class="item" data-run="${esc(it.run)}" data-model="${esc(it.model)}" data-id="${esc(it.id)}">
        <span class="q">${esc(it.question)}</span>
        <span class="meta"><span class="tag">${esc(DOC_NAMES[it.doc] || it.doc)}</span>
        ${it.readers.map((r) => `<span class="tag reader">${esc(READER_NAMES[r] || r)}</span>`).join("")}
        <span class="tag">${esc(it.model.replace("_", ":"))} · ${stamp(it.run)}</span></span></button>`;
    }
  }
  $("#list").innerHTML = html || `<p class="muted" style="padding:14px">No research yet.</p>`;
}
$("#filter").addEventListener("input", renderList);
$("#list").addEventListener("click", (e) => {
  const b = e.target.closest(".item");
  if (!b) return;
  document.querySelectorAll(".item[aria-current]").forEach((x) => x.removeAttribute("aria-current"));
  b.setAttribute("aria-current", "true");
  showItem(b.dataset.run, b.dataset.model, b.dataset.id);
});

/* ------------------------------------------------------------ item detail */

async function showItem(run, model, id, initialTab) {
  const d = await api(`/api/item/${run}/${model}/${id}`);
  currentDoc = d.doc;
  const readers = Object.keys(d.readers);
  const sentTotal = readers.reduce((a, r) => a + d.readers[r].rounds.reduce((x, y) => x + (y.prompt_chars || 0), 0), 0);
  const memoPct = d.doc_chars ? ((d.memo.length / d.doc_chars) * 100).toFixed(2) : null;
  const b = d.build || {}, u = d.units || {};
  $("#detail").innerHTML = `
    <div class="qcard">
      <p class="eyebrow">${esc(d.doc_title || DOC_NAMES[d.doc])}</p>
      <p class="qtext">${esc(d.question)}</p>
    </div>
    <div class="pipeline">
      <div class="step out"><h4>1 · Map</h4><div class="where">Savant, once per document</div>
        <div class="big">${d.doc_chars ? fmt(Math.round(d.doc_chars / 4)) : "—"}</div><div class="note">tokens of public law indexed</div></div>
      <div class="step local"><h4>2 · Read</h4><div class="where">Local model, on this computer</div>
        <div class="big">${fmt(u.units)}</div><div class="note">passages read in ${fmt(u.sections)} sections · ${fmt(b.calls)} calls · ${b.seconds ? Math.round(b.seconds) + " s" : "—"}</div></div>
      <div class="step local"><h4>3 · Verify &amp; write</h4><div class="where">Python, no model</div>
        <div class="big">${fmt(d.memo.length)}</div><div class="note">characters of memo, quotes checked word for word${memoPct ? ` (${memoPct}% of the document)` : ""}</div></div>
      <div class="step out"><h4>4 · Readers</h4><div class="where">See only the memo</div>
        <div class="big">${readers.map((r) => READER_NAMES[r] || r).join(", ") || "—"}</div><div class="note">${fmt(sentTotal)} characters sent in total</div></div>
    </div>
    <div class="tabs" role="tablist">
      ${readers.map((r, k) => `<button role="tab" data-tab="reader:${r}" aria-selected="${k === 0}">${esc(READER_NAMES[r] || r)}'s answer</button>`).join("")}
      <button role="tab" data-tab="memo" aria-selected="${readers.length === 0}">Research memo</button>
      <button role="tab" data-tab="sent" aria-selected="false">What left this computer</button>
    </div>
    <div class="pane" id="pane"></div>`;
  const tabs = $("#detail .tabs");
  const show = (tab) => {
    tabs.querySelectorAll("button").forEach((x) => x.setAttribute("aria-selected", String(x.dataset.tab === tab)));
    const pane = $("#pane");
    if (tab === "memo") pane.innerHTML = `<div class="md">${markdown(d.memo)}</div>`;
    else if (tab === "sent") pane.innerHTML = sentView(d);
    else pane.innerHTML = readerView(d, tab.split(":")[1]);
  };
  tabs.onclick = (e) => { const t = e.target.closest("button"); if (t) { show(t.dataset.tab); setHash(run, model, id, t.dataset.tab); } };
  const first = readers.length ? `reader:${readers[0]}` : "memo";
  const wanted = initialTab && tabs.querySelector(`[data-tab="${initialTab}"]`) ? initialTab : first;
  show(wanted);
  setHash(run, model, id, wanted);
  document.querySelectorAll(".item").forEach((x) => {
    if (x.dataset.run === run && x.dataset.id === id) x.setAttribute("aria-current", "true"); else x.removeAttribute("aria-current");
  });
  $("#detail").scrollTop = 0;
}

function readerView(d, reader) {
  const r = d.readers[reader];
  if (!r) return "";
  const rounds = r.rounds.length ? r.rounds : [{ round: 1, reply: r.markdown, requests: [] }];
  return rounds.map((x, k) => {
    const last = k === rounds.length - 1;
    const resolved = Object.fromEntries((x.resolved || []).map((v) => [v.request, v]));
    const reqs = (x.requests || []).map((q) => {
      const v = resolved[q] || {};
      const got = [...(v.resolved || []), ...(v.searched || []).map((s) => s + " (search)")];
      return `<li>${linkRefs(esc(q))}<span class="got">${got.length ? "Python returned: " + got.map((g) => `<button class="ref" data-key="${esc(g.split("~")[0].replace(/ \(search\)$/, ""))}">${esc(g.split("~")[0])}</button>`).join(" ") : "Nothing matched in the document"}</span></li>`;
    }).join("");
    return `<section class="round">
      <div class="round-head"><strong>Round ${x.round}${last ? " · answer" : " · asks for more"}</strong>
        <span class="sent">${x.prompt_chars ? fmt(x.prompt_chars) + " characters sent" : ""}</span></div>
      <div class="round-body">${reqs ? `<ul class="requests">${reqs}</ul>` : `<div class="md">${markdown(String(x.reply || "").replace(/^ANSWER\s*/, ""))}</div>`}</div>
    </section>`;
  }).join("");
}

function sentView(d) {
  const rows = [];
  for (const [r, v] of Object.entries(d.readers)) for (const x of v.rounds)
    rows.push(`<tr><td>${esc(READER_NAMES[r] || r)}</td><td>Round ${x.round}</td><td>${x.round === 1 ? "Instructions, question, memo" : "The same, plus the provisions it asked for"}</td><td class="num">${fmt(x.prompt_chars)}</td></tr>`);
  return `<div class="flow">
      <div class="box local"><h4>Stayed on this computer</h4><ul>
        <li>The whole document (${fmt(d.doc_chars)} characters)</li>
        <li>Everything the local model read and wrote (${fmt(d.units?.units)} passages)</li>
        <li>For private matters: names, amounts and other identifiers, and the table that restores them</li></ul></div>
      <div class="arrow" aria-hidden="true">→</div>
      <div class="box out"><h4>Sent to the readers</h4><ul>
        <li>The question and the research memo (${fmt(d.memo.length)} characters)</li>
        <li>Verbatim text of provisions a reader asked for</li>
        <li>The map was built once from the public document, not from client material</li></ul></div>
    </div>
    <table class="sent-table"><thead><tr><th>Reader</th><th>Round</th><th>What was sent</th><th>Characters</th></tr></thead>
    <tbody>${rows.join("") || `<tr><td colspan="4" class="muted">No reader rounds recorded.</td></tr>`}</tbody></table>`;
}

/* ------------------------------------------------------------ ask */

async function loadEnv() {
  const env = await api("/api/env");
  const local = env.local_models.includes("qwen3.5:4b");
  $("#status").innerHTML = `<span class="chip ${local ? "ok" : ""}">Local model ${local ? "ready" : "not running"}</span>
    <span class="chip ${env.claude_cli ? "ok" : ""}">Claude ${env.claude_cli ? "available" : "not set up"}</span>
    <span class="chip ${env.savant ? "ok" : ""}">Savant ${env.savant ? "key loaded" : "no key"}</span>`;
  $("#askDoc").innerHTML = env.docs.map((d) => `<option value="${d.id}">${esc(d.title)}</option>`).join("");
  const sav = document.querySelector('input[name=reader][value=savant]');
  sav.disabled = !env.savant;
  if (!env.savant) sav.parentElement.title = "Start the app with SUBQ_API_KEY set to use Savant.";
}

$("#askForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const readers = [...document.querySelectorAll("input[name=reader]:checked")].map((x) => x.value);
  const list = $("#events");
  list.innerHTML = "";
  $("#askGo").disabled = true;
  const started = Date.now();
  const add = (cls, text) => {
    const li = document.createElement("li");
    li.className = cls;
    li.innerHTML = `<span class="t">${Math.round((Date.now() - started) / 1000)}s</span>${esc(text)}`;
    list.appendChild(li);
    li.scrollIntoView({ block: "nearest" });
  };
  try {
    const { job } = await api("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ doc: $("#askDoc").value, question: $("#askQuestion").value, readers }) });
    const es = new EventSource(`/api/jobs/${job}/events`);
    es.onmessage = async (m) => {
      const ev = JSON.parse(m.data);
      if (ev.kind === "done") {
        es.close(); add("stage", "Finished. Opening the result…"); $("#askGo").disabled = false;
        await loadList(); setMode("replay"); showItem(ev.run, ev.model, ev.id);
      } else if (ev.kind === "error") { es.close(); add("error", ev.text); $("#askGo").disabled = false; }
      else add(ev.kind, ev.text);
    };
    es.onerror = () => { if (es.readyState === 2) $("#askGo").disabled = false; };
  } catch (err) { add("error", err.message); $("#askGo").disabled = false; }
});

/* ------------------------------------------------------------ modes */

function setMode(mode) {
  document.querySelectorAll(".modes button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.mode === mode)));
  $("#replay").hidden = mode !== "replay";
  $("#ask").hidden = mode !== "ask";
}
document.querySelector(".modes").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setMode(b.dataset.mode); });

function setHash(run, model, id, tab) {
  history.replaceState(null, "", `#item=${run}/${model}/${id}&tab=${tab}`);
}

loadEnv().catch(() => {});
loadList().then(() => {
  const m = location.hash.match(/item=([^/&]+)\/([^/&]+)\/([^&]+)(?:&tab=([^&]+))?(?:&src=([^&]+))?/);
  if (m) showItem(m[1], m[2], decodeURIComponent(m[3]), m[4] && decodeURIComponent(m[4]))
    .then(() => { if (m[5]) openSource(decodeURIComponent(m[5])); });
  if (location.hash === "#ask") setMode("ask");
}).catch((e) => { $("#list").innerHTML = `<p class="muted" style="padding:14px">${esc(e.message)}</p>`; });
