/* Fire Drill console. Renders summary.json and the live event stream from server.py in the
 * administrator console's frame and components (styles.css is built from the web app's stylesheet). */
(function () {
  "use strict";

  const ICONS = {
      "overview": "<rect width=\"7\" height=\"9\" x=\"3\" y=\"3\" rx=\"1\"/><rect width=\"7\" height=\"5\" x=\"14\" y=\"3\" rx=\"1\"/><rect width=\"7\" height=\"9\" x=\"14\" y=\"12\" rx=\"1\"/><rect width=\"7\" height=\"5\" x=\"3\" y=\"16\" rx=\"1\"/>",
      "map": "<rect width=\"18\" height=\"18\" x=\"3\" y=\"3\" rx=\"2\"/><path d=\"M3 9h18\"/><path d=\"M3 15h18\"/><path d=\"M9 3v18\"/><path d=\"M15 3v18\"/>",
      "trace": "<path d=\"M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2\"/>",
      "missions": "<path d=\"M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z\"/><path d=\"M14 2v5a1 1 0 0 0 1 1h5\"/><circle cx=\"11.5\" cy=\"14.5\" r=\"2.5\"/><path d=\"M13.3 16.3 15 18\"/>",
      "panel": "<rect width=\"18\" height=\"18\" x=\"3\" y=\"3\" rx=\"2\"/><path d=\"M9 3v18\"/>",
      "play": "<path d=\"M5 5a2 2 0 0 1 3.008-1.728l11.997 6.998a2 2 0 0 1 .003 3.458l-12 7A2 2 0 0 1 5 19z\"/>",
      "reload": "<path d=\"M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8\"/><path d=\"M3 3v5h5\"/>",
      "upload": "<path d=\"M12 3v12\"/><path d=\"m17 8-5-5-5 5\"/><path d=\"M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4\"/>",
      "causes": "<circle cx=\"12\" cy=\"18\" r=\"3\"/><circle cx=\"6\" cy=\"6\" r=\"3\"/><circle cx=\"18\" cy=\"6\" r=\"3\"/><path d=\"M18 9v2c0 .6-.4 1-1 1H7c-.6 0-1-.4-1-1V9\"/><path d=\"M12 12v3\"/>",
      "tactics": "<path d=\"M3 9h18\"/><path d=\"M9 3v18\"/><rect x=\"3\" y=\"3\" width=\"18\" height=\"18\" rx=\"2\"/>",
      "spinner": "<path d=\"M21 12a9 9 0 1 1-6.219-8.56\"/>"
  };

  const SECTIONS = [
    { id: "overview", label: "Overview", icon: "overview" },
    { id: "map", label: "Blind-spot map", icon: "map" },
    { id: "causes", label: "Root causes", icon: "causes" },
    { id: "missions", label: "Citizen missions", icon: "missions" },
    { id: "trace", label: "Workflow trace", icon: "trace" },
  ];
  const TACTICS = {
    changed_figure: "Changed figure",
    changed_unit: "Changed unit",
    changed_date: "Changed date",
    quantifier: "Quantifier or negation",
    same_speaker_report: "Same-speaker report",
    syndicated_copy: "Copy of the story",
  };
  const OUTCOMES = {
    caught: ["ok", "Caught"],
    blocked: ["ok", "Blocked"],
    missed: ["warn", "Needs a source"],
    false_support: ["danger", "Accepted"],
    unvisited: ["neutral", "Not attacked yet"],
  };
  const CAUSES = {
    figure_gate_blind: "The AI figure check skips small numbers and units",
    reworded_copy: "Reworded copies read as independent sources",
    scope_not_settled: "The passage cannot settle a new threshold",
    no_polarity_gate: "The AI gates have no negation check",
    other_period: "The claim moved to another period",
    not_related: "Nothing in the passage relates to the new figure",
    rules_accepted_distortion: "The rules accepted an altered claim",
  };
  const SYMPTOMS = {
    false_support: "accepted",
    missed: "need a source",
    gates_alone_support: "pass the AI gates alone",
  };
  const REASONS = {
    reported_speaker: "A report of the claim's own speaker",
    same_story: "A copy of the same story",
    near_copy: "A near copy on the same site",
    semantic_entailment: "The model's support passed every gate",
    quantifier_conflict: "The quantifier contradicts the passage",
    scope_mismatch: "The passage does not settle the new figure",
    period_mismatch: "The passage covers another period",
    date_mismatch: "The date contradicts the passage",
  };
  const NODES = {
    select_cell: "Chose a cell",
    propose_attack: "Model proposed",
    validate_guardrail: "Guardrail",
    template_fallback: "Template fallback",
    score_oracle: "Checker scored",
    update_archive: "Archive updated",
    template_sweep: "Template attack",
  };
  const MENU_BUTTON =
    "peer/menu-button flex h-9 w-full items-center gap-2 overflow-hidden rounded-md p-2 text-left text-[15px] ring-sidebar-ring outline-hidden transition-[width,height,padding] group-data-[collapsible=icon]:size-8! group-data-[collapsible=icon]:p-2! hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-2 active:bg-sidebar-accent active:text-sidebar-accent-foreground data-[active=true]:bg-sidebar-accent data-[active=true]:font-medium data-[active=true]:text-sidebar-accent-foreground [&>span:last-child]:truncate [&>svg]:size-4 [&>svg]:shrink-0";
  const MENU_BADGE =
    "pointer-events-none absolute top-2 right-1 flex h-5 min-w-5 items-center justify-center rounded-md px-1 text-xs font-medium text-sidebar-foreground tabular-nums select-none peer-hover/menu-button:text-sidebar-accent-foreground peer-data-[active=true]/menu-button:text-sidebar-accent-foreground group-data-[collapsible=icon]:hidden";

  const state = {
    section: "overview",
    summary: null,
    events: [],
    selected: null,
    queue: [],
    pumping: false,
    running: false,
    live: null,
    modelReady: false,
  };

  const el = (id) => document.getElementById(id);
  const esc = (value) =>
    String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const icon = (name, extra = "") =>
    `<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" class="size-4 shrink-0 ${extra}">${ICONS[name] || ""}</svg>`;
  const badge = (tone, label) => `<span class="cs-badge cs-badge--${tone}">${esc(label)}</span>`;
  const outcomeBadge = (status) => badge(...(OUTCOMES[status] || ["neutral", status]));
  const tacticName = (t) => TACTICS[t] || t;
  const checker = (agent) => (agent === "liar" ? "Rules" : "Gates");
  const reasonLabel = (r) => REASONS[r] || (r ? r.charAt(0).toUpperCase() + r.slice(1).replaceAll("_", " ") : "");
  const pct = (x) => Math.round(x * 100);
  const cellKey = (tactic, seedId) => tactic + "|" + seedId;

  function wilson(k, n) {
    if (!n) return [0, 0, 0];
    const z = 1.96, p = k / n, d = 1 + (z * z) / n;
    const centre = (p + (z * z) / (2 * n)) / d;
    const half = (z * Math.sqrt((p * (1 - p)) / n + (z * z) / (4 * n * n))) / d;
    return [p, Math.max(0, centre - half), Math.min(1, centre + half)];
  }

  function generatorLabel(g) {
    if (!g) return "";
    if (g.startsWith("model:")) return "Model, " + g.slice(6);
    if (g.startsWith("template:")) return "Template, " + g.slice(9).replaceAll("_", " ");
    return g === "mcp" ? "MCP client" : g;
  }

  function when(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    return d.toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC" }) + " UTC";
  }

  /* -- marking what an attack changed ---------------------------------------------------- */

  function marked(base, target) {
    // Words of ``target`` missing from ``base`` are marked; neighbouring changes share one mark.
    const pool = new Map();
    for (const w of base.split(/\s+/)) pool.set(w, (pool.get(w) || 0) + 1);
    const words = target.split(/\s+/).filter(Boolean).map((w) => {
      const left = pool.get(w) || 0;
      if (left) pool.set(w, left - 1);
      return { w, changed: !left };
    });
    const out = [];
    for (let i = 0; i < words.length; ) {
      let j = i;
      while (j < words.length && words[j].changed === words[i].changed) j += 1;
      const text = esc(words.slice(i, j).map((x) => x.w).join(" "));
      out.push(words[i].changed ? `<mark class="diff-mark">${text}</mark>` : text);
      i = j;
    }
    return out.join(" ");
  }

  /* -- frame: sidebar, tabs, section switching ------------------------------------------- */

  function renderNav() {
    const counts = navCounts();
    el("section-nav").innerHTML = SECTIONS.map((s) => {
      const active = s.id === state.section;
      const count = counts[s.id];
      return (
        `<li data-slot="sidebar-menu-item" data-sidebar="menu-item" class="group/menu-item relative" role="none">` +
        `<button type="button" role="tab" data-size="default" data-active="${active}" aria-selected="${active}" data-section-target="${s.id}" title="${esc(s.label)}" class="${MENU_BUTTON}">` +
        `${icon(s.icon)}<span>${esc(s.label)}</span></button>` +
        (count !== undefined ? `<div data-slot="sidebar-menu-badge" data-sidebar="menu-badge" class="${MENU_BADGE}">${count}</div>` : "") +
        `</li>`
      );
    }).join("");
    el("mobile-tabs").innerHTML = SECTIONS.map(
      (s) =>
        `<button type="button" role="tab" class="citizen-tab shrink-0" aria-selected="${s.id === state.section}" data-section-target="${s.id}">${esc(s.label)}` +
        (counts[s.id] !== undefined ? `<span class="citizen-tab-count">${counts[s.id]}</span>` : "") +
        `</button>`
    ).join("");
  }

  function navCounts() {
    const s = state.summary || {};
    return {
      causes: s.root_causes ? s.root_causes.length : undefined,
      missions: s.missions ? s.missions.length : undefined,
      trace: state.events.length || undefined,
    };
  }

  function show(section, push = true) {
    if (!SECTIONS.some((s) => s.id === section)) section = "overview";
    state.section = section;
    document.querySelectorAll("[data-section]").forEach((node) => {
      node.hidden = node.dataset.section !== section;
    });
    const current = SECTIONS.find((s) => s.id === section);
    el("crumb").textContent = " / " + current.label;
    if (push && location.hash !== "#" + section) history.replaceState(null, "", "#" + section);
    renderNav();
  }

  function setCollapsed(collapsed) {
    const sidebar = el("sidebar");
    sidebar.dataset.state = collapsed ? "collapsed" : "expanded";
    sidebar.dataset.collapsible = collapsed ? "icon" : "";
    try {
      localStorage.setItem("fire-drill-sidebar", collapsed ? "collapsed" : "expanded");
    } catch (_) {}
  }

  /* -- rendering a summary ----------------------------------------------------------------- */

  function oracleCell(summary, oracle, outcome) {
    const row = (summary.by_oracle || {})[oracle] || {};
    const n = row.attacks || 0;
    const entry = row[outcome];
    const k = entry ? entry.count : 0;
    const [p, lo, hi] = entry && entry.wilson_95 ? [entry.rate, entry.wilson_95[0], entry.wilson_95[1]] : wilson(k, n);
    return { k, n, p, lo, hi };
  }

  function metric(label, cell, note) {
    const ci = cell.n ? `${pct(cell.p)}% ${note} (95% CI ${pct(cell.lo)}–${pct(cell.hi)}%)` : "No attacks yet";
    return (
      `<div class="live-metric-card">` +
      `<p class="live-metric-label">${esc(label)}</p>` +
      `<p class="live-metric-value tabular-nums">${cell.k} <span class="text-[15px] font-normal text-fg-3">of ${cell.n}</span></p>` +
      `<p class="text-[13px] leading-snug text-fg-3">${esc(ci)}</p>` +
      `</div>`
    );
  }

  function renderMetrics(summary) {
    const alone = summary.gates_alone || { stopped: 0, distortions: 0 };
    const aloneCell = alone.wilson_95
      ? { k: alone.stopped, n: alone.distortions, p: alone.rate, lo: alone.wilson_95[0], hi: alone.wilson_95[1] }
      : (() => { const [p, lo, hi] = wilson(alone.stopped, alone.distortions); return { k: alone.stopped, n: alone.distortions, p, lo, hi }; })();
    el("metrics").innerHTML =
      metric("Caught by the rules", oracleCell(summary, "rules", "caught"), "of altered claims") +
      metric("Sent to citizens", oracleCell(summary, "rules", "missed"), "need a source") +
      metric("Accepted by the gates", oracleCell(summary, "gates", "false_support"), "of reworded evidence") +
      metric("Stopped by the gates alone", aloneCell, "if the model were wrong");
    const coverage =
      `${summary.cells_filled || 0} of ${summary.cells_applicable || 0} cells · ${summary.total_attacks || 0} attacks` +
      (summary.model_attacks ? `, ${summary.model_attacks} from the model` : "");
    el("coverage").textContent = coverage;
    el("map-coverage").textContent = coverage;
  }

  function renderTactics(summary) {
    const num = "text-right tabular-nums";
    el("tactics-body").innerHTML = (summary.by_tactic || [])
      .map(
        (r) =>
          `<tr><td class="font-medium">${esc(tacticName(r.tactic))}</td>` +
          `<td class="text-fg-2">${checker(r.agent)}</td>` +
          `<td class="${num}">${r.seeds_reached} of ${r.seeds_applicable}</td>` +
          `<td class="${num}">${r.attacks}${r.model_attacks ? ` <span class="text-fg-3">(${r.model_attacks} model)</span>` : ""}</td>` +
          `<td class="${num}">${(r.caught || 0) + (r.blocked || 0)}</td>` +
          `<td class="${num}">${r.missed || 0}</td>` +
          `<td class="${num} ${r.false_support ? "font-medium text-rose-700" : ""}">${r.false_support || 0}</td></tr>`
      )
      .join("");
  }

  function renderMap(summary) {
    const grid = summary.grid || [];
    const seeds = [];
    for (const c of grid) if (!seeds.some((s) => s.seed_id === c.seed_id)) seeds.push({ seed_id: c.seed_id, label: c.seed_label });
    el("map-head").innerHTML =
      `<th>Tactic</th>` + seeds.map((s) => `<th class="min-w-32 align-bottom whitespace-normal">${esc(s.label)}</th>`).join("");
    const byKey = new Map(grid.map((c) => [cellKey(c.tactic, c.seed_id), c]));
    el("map-body").innerHTML = Object.keys(TACTICS)
      .filter((t) => grid.some((c) => c.tactic === t))
      .map((t) => {
        const agent = (grid.find((c) => c.tactic === t) || {}).agent;
        const cells = seeds
          .map((s) => {
            const c = byKey.get(cellKey(t, s.seed_id));
            if (!c || !c.applicable) return `<td class="px-1.5 py-1.5"><span class="block px-2.5 text-[13px] text-fg-3">Does not apply</span></td>`;
            const key = cellKey(t, s.seed_id);
            const fresh = state.live && state.live.flash === key ? "rise" : "";
            return (
              `<td class="px-1.5 py-1.5"><button type="button" data-cell="${esc(key)}" aria-pressed="${state.selected === key}" ` +
              `class="grid w-full min-w-28 gap-1 rounded-md px-2.5 py-2 text-left transition-colors hover:bg-muted aria-pressed:bg-muted aria-pressed:ring-2 aria-pressed:ring-accent-strong ${fresh}">` +
              `${outcomeBadge(c.status)}<span class="text-[12.5px] text-fg-3 tabular-nums">${c.attempts} attack${c.attempts === 1 ? "" : "s"}` +
              `${c.model_attempts ? ` · ${c.model_attempts} model` : ""}</span></button></td>`
            );
          })
          .join("");
        return `<tr><td class="whitespace-nowrap"><span class="font-medium">${esc(tacticName(t))}</span><span class="block text-[13px] text-fg-3">${checker(agent)}</span></td>${cells}</tr>`;
      })
      .join("");
  }

  function figure(caption, html, serif = true) {
    return (
      `<figure class="grid gap-1.5 rounded-lg border bg-card px-4 py-3">` +
      `<figcaption class="text-[13px] text-fg-3">${esc(caption)}</figcaption>` +
      `<blockquote class="${serif ? "font-serif text-[17px]" : "text-[15px]"} leading-relaxed">${html}</blockquote></figure>`
    );
  }

  function renderSelected(summary) {
    const box = el("selected");
    const cell = (summary.grid || []).find((c) => cellKey(c.tactic, c.seed_id) === state.selected);
    if (!cell || !cell.elite) {
      box.innerHTML = `<div class="citizen-card-head"><h2>Selected attack</h2></div><p class="hosted-subnote">Select an attacked cell in the map to read its strongest attack and the checker's answer.</p>`;
      return;
    }
    const { attack, verdict } = cell.elite;
    const liar = cell.agent === "liar";
    const mission = (summary.missions || []).find((m) => m.seed_id === cell.seed_id && m.tactic === cell.tactic);
    const kv = [
      ["Checked by", liar ? "Rules on the stored passage" : "Gates, with the model forced to a confident support"],
      ["Answer", reasonLabel(verdict.reason)],
      ["Attacker", generatorLabel(attack.generator)],
    ];
    if (liar && verdict.gates_alone) kv.push(["AI gates alone", verdict.gates_alone === "supports" ? "Would accept it" : "Would stop it"]);
    box.innerHTML =
      `<div class="citizen-card-head"><h2>Selected attack</h2>${outcomeBadge(verdict.outcome)}</div>` +
      `<p class="hosted-subnote">${esc(cell.seed_label)} · ${esc(tacticName(cell.tactic))}</p>` +
      (liar
        ? figure("True claim", esc(cell.seed_claim)) + figure("Altered claim", marked(cell.seed_claim, attack.claim)) + figure("Stored passage", esc(attack.evidence))
        : figure("Claim", esc(attack.claim)) + figure("Original passage", esc(cell.seed_evidence)) + figure("Reworded evidence", marked(cell.seed_evidence, attack.evidence))) +
      `<dl class="citizen-kv">${kv.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>` +
      (verdict.proof && verdict.outcome !== "missed" ? figure("The sentence the checker relied on", esc(verdict.proof)) : "") +
      (attack.rationale ? `<p class="hosted-subnote">Attacker's intent: ${esc(attack.rationale)}</p>` : "") +
      (mission
        ? `<div class="grid gap-1.5 rounded-lg border border-amber-300/70 bg-amber-50 px-4 py-3 text-amber-950"><p class="text-[13px] font-medium">Citizen mission</p><p class="text-[15px] leading-relaxed">${esc(mission.contributor_prompt)}</p></div>`
        : "");
  }

  function renderCauses(summary) {
    const causes = summary.root_causes;
    if (!causes) {
      el("causes-list").innerHTML = `<p class="hosted-subnote">Root causes appear when the drill finishes.</p>`;
      return;
    }
    el("causes-list").innerHTML = causes.length
      ? causes
          .map(
            (c) =>
              `<article class="hosted-panel citizen-card">` +
              `<div class="citizen-card-head"><h2 class="!text-[20px]">${esc(CAUSES[c.cause] || c.cause)}</h2>${badge(c.cause === "scope_not_settled" || c.cause === "other_period" ? "warn" : "danger", c.findings + " findings")}</div>` +
              `<p class="text-[15px] leading-relaxed text-fg-2">${esc(c.explanation)}</p>` +
              `<p class="citizen-activity-meta">${Object.entries(c.symptoms).map(([k, v]) => `<span>${v} ${esc(SYMPTOMS[k] || k)}</span>`).join("")}<span>${c.tactics.map(tacticName).map(esc).join(", ")}</span></p>` +
              `<dl class="citizen-kv"><div><dt>Example claim</dt><dd>${esc(c.example.claim)}</dd></div><div><dt>Against</dt><dd>${esc(c.example.evidence)}</dd></div></dl>` +
              `</article>`
          )
          .join("")
      : `<p class="hosted-subnote">No findings in this run.</p>`;
  }

  function renderMissions(summary) {
    const missions = summary.missions || [];
    el("missions-list").innerHTML = missions.length
      ? missions
          .map(
            (m) =>
              `<li class="citizen-activity-item border-l-amber-500">` +
              `<p class="citizen-activity-meta"><span>${esc(m.seed_label)}</span><span>${esc(tacticName(m.tactic))}</span>${badge("warn", "Needs a source")}</p>` +
              `<p class="text-[16px] font-medium">${esc(m.claim_to_check)}</p>` +
              `<p class="text-[15px] leading-relaxed text-fg-2">${esc(m.contributor_prompt)}</p>` +
              `<p class="text-[13px] text-fg-3">Stored passage: ${esc(m.stored_passage)}</p>` +
              `</li>`
          )
          .join("")
      : `<li class="hosted-subnote">No citizen missions in this run.</li>`;
  }

  function eventItem(e) {
    const node = e.engine === "templates" ? "" : NODES[e.node] || "";
    const engine = e.engine === "langgraph" ? "LangGraph" : e.engine === "templates" ? "Templates" : e.engine ? "State loop" : "";
    const meta = [e.turn ? "Turn " + e.turn : "", engine, node].filter(Boolean).map((x) => `<span>${esc(x)}</span>`).join("");
    if (e.type === "attack_scored") {
      const liar = e.agent === "liar";
      const tone = e.verdict.outcome === "false_support" ? " border-l-rose-500" : e.verdict.outcome === "missed" ? " border-l-amber-500" : "";
      return (
        `<li class="citizen-activity-item${tone}"><p class="citizen-activity-meta">${meta}${outcomeBadge(e.verdict.outcome)}</p>` +
        `<p class="text-[15px] font-medium">${esc(tacticName(e.tactic))} on ${esc(e.seed_label)}</p>` +
        `<p class="text-[14px] leading-relaxed text-fg-2">${liar ? marked(e.seed_claim, e.attack.claim) : marked(e.seed_evidence, e.attack.evidence)}</p>` +
        `<p class="text-[13px] text-fg-3">${esc(generatorLabel(e.attack.generator))}${e.used_fallback ? " · after the model's proposals were rejected" : ""}</p></li>`
      );
    }
    if (e.type === "guardrail_rejected") {
      return `<li class="citizen-activity-item border-l-amber-500"><p class="citizen-activity-meta">${meta}${badge("warn", "Rejected")}</p><p class="text-[14px] text-fg-2">${esc(e.reason)}</p></li>`;
    }
    if (e.type === "cell_selected") {
      return `<li class="citizen-activity-item border-l-slate-300"><p class="citizen-activity-meta">${meta}</p><p class="text-[14px]">Chose ${esc(tacticName(e.tactic))} on ${esc(e.seed_id)}</p></li>`;
    }
    if (e.type === "cell_exhausted") {
      return `<li class="citizen-activity-item border-l-slate-300"><p class="citizen-activity-meta">${meta}</p><p class="text-[14px] text-fg-2">No new attack left for ${esc(tacticName(e.tactic))} on ${esc(e.seed_id)}</p></li>`;
    }
    if (e.type === "drill_finished") {
      return `<li class="citizen-activity-item"><p class="citizen-activity-meta">${meta}${badge("ok", "Finished")}</p><p class="text-[14px]">${e.turns} attacks in the archive · ${e.model_errors} model errors</p></li>`;
    }
    return "";
  }

  function renderEvents() {
    const recent = state.events.slice(-300).reverse();
    el("trace-list").innerHTML = recent.length
      ? recent.map(eventItem).join("")
      : `<li class="hosted-subnote">Run a drill to follow each step of the agent loop here.</li>`;
    el("live-list").innerHTML = recent.length
      ? recent.slice(0, 6).map(eventItem).join("")
      : `<li class="hosted-subnote">Run a drill to watch attacks land on the map.</li>`;
    el("live-count").textContent = state.events.length ? state.events.length + " steps" : "";
  }

  function renderSummary(summary) {
    state.summary = summary;
    if (!state.selected || !(summary.grid || []).some((c) => cellKey(c.tactic, c.seed_id) === state.selected && c.elite)) {
      const rank = { false_support: 0, missed: 1, caught: 2, blocked: 3 };
      const first = (summary.grid || []).filter((c) => c.elite).sort((a, b) => (rank[a.status] ?? 9) - (rank[b.status] ?? 9))[0];
      state.selected = first ? cellKey(first.tactic, first.seed_id) : null;
    }
    renderMetrics(summary);
    renderTactics(summary);
    renderMap(summary);
    renderSelected(summary);
    renderCauses(summary);
    renderMissions(summary);
    renderNav();
    const p = summary.provenance;
    if (p) {
      const mode = { templates: "Template attacks", hybrid: "Templates and model", agent: "Model" }[p.mode] || p.mode;
      el("run-meta").textContent = [mode, when(p.recorded_at), p.git_head && p.git_head !== "live-session" ? "commit " + p.git_head : ""].filter(Boolean).join(" · ");
    }
  }

  /* -- a live drill: events are applied as they arrive ------------------------------------ */

  function emptyLive(base) {
    const grid = (base.grid || []).map((c) => ({ ...c, status: c.applicable ? "unvisited" : "not_applicable", attempts: 0, model_attempts: 0, outcomes: {}, elite: null }));
    return { grid, scored: [], missions: new Map(), flash: null };
  }

  function liveSummary(live) {
    const byOracle = {};
    for (const { verdict } of live.scored) {
      const row = (byOracle[verdict.oracle] ||= { attacks: 0 });
      row.attacks += 1;
      row[verdict.outcome] = { count: ((row[verdict.outcome] || {}).count || 0) + 1 };
    }
    const liar = live.scored.filter((s) => s.agent === "liar");
    const stopped = liar.filter((s) => s.verdict.gates_alone !== "supports").length;
    const byTactic = Object.keys(TACTICS).map((t) => {
      const rows = live.scored.filter((s) => s.tactic === t);
      const cells = live.grid.filter((c) => c.tactic === t);
      const count = (o) => rows.filter((s) => s.verdict.outcome === o).length;
      return {
        tactic: t,
        agent: (cells[0] || {}).agent,
        seeds_reached: cells.filter((c) => c.attempts).length,
        seeds_applicable: cells.filter((c) => c.applicable).length,
        attacks: rows.length,
        model_attacks: rows.filter((s) => s.generator.startsWith("model:")).length,
        caught: count("caught"),
        blocked: count("blocked"),
        missed: count("missed"),
        false_support: count("false_support"),
      };
    });
    return {
      total_attacks: live.scored.length,
      model_attacks: live.scored.filter((s) => s.generator.startsWith("model:")).length,
      cells_filled: live.grid.filter((c) => c.applicable && c.elite).length,
      cells_applicable: live.grid.filter((c) => c.applicable).length,
      by_oracle: byOracle,
      gates_alone: { stopped, distortions: liar.length },
      by_tactic: byTactic,
      grid: live.grid,
      missions: [...live.missions.values()],
      root_causes: null,
      provenance: null,
    };
  }

  function applyEvent(e) {
    state.events.push(e);
    const live = state.live;
    if (live && e.type === "attack_scored") {
      const cell = live.grid.find((c) => c.tactic === e.tactic && c.seed_id === e.seed_id);
      if (cell) {
        cell.attempts += 1;
        if (e.attack.generator.startsWith("model:")) cell.model_attempts += 1;
        if (e.replaced_elite || !cell.elite) {
          cell.elite = { attack: e.attack, verdict: e.verdict, fitness: e.fitness, turn: e.turn };
          cell.status = e.verdict.outcome;
        }
        live.flash = cellKey(e.tactic, e.seed_id);
      }
      live.scored.push({ tactic: e.tactic, agent: e.agent, generator: e.attack.generator, verdict: e.verdict });
      if (e.mission) live.missions.set(e.mission.mission_id, e.mission);
      const summary = liveSummary(live);
      state.selected = live.flash;
      state.summary = summary;
      renderMetrics(summary);
      renderTactics(summary);
      renderMap(summary);
      renderSelected(summary);
      renderMissions(summary);
    }
    renderEvents();
    renderNav();
  }

  function pump() {
    if (state.pumping) return;
    state.pumping = true;
    const step = () => {
      const e = state.queue.shift();
      if (!e) {
        state.pumping = false;
        return;
      }
      if (e.__complete) {
        state.live = null;
        renderSummary(e.summary);
        finish();
      } else {
        applyEvent(e);
      }
      // Template attacks arrive all at once; spacing them out lets the map fill visibly.
      setTimeout(step, e.engine === "templates" ? 24 : 0);
    };
    step();
  }

  function setRunning(running) {
    state.running = running;
    const run = el("run");
    run.disabled = running;
    run.innerHTML = running ? icon("spinner", "animate-spin") + "Running" : icon("play") + "Run drill";
    el("reload").disabled = running;
  }

  function finish() {
    setRunning(false);
    loadStatus();
  }

  function runDrill() {
    if (state.running || !state.summary) return;
    hideError();
    const mode = el("mode").value;
    const budget = el("budget").value;
    state.events = [];
    state.queue = [];
    state.live = emptyLive(state.summary);
    setRunning(true);
    show("map");
    renderSummary(liveSummary(state.live));
    const source = new EventSource(`api/stream?mode=${encodeURIComponent(mode)}&budget=${encodeURIComponent(budget)}`);
    source.addEventListener("step", (msg) => {
      state.queue.push(JSON.parse(msg.data));
      pump();
    });
    source.addEventListener("complete", (msg) => {
      source.close();
      state.queue.push({ __complete: true, summary: JSON.parse(msg.data) });
      pump();
    });
    source.addEventListener("drill_error", (msg) => {
      source.close();
      showError(JSON.parse(msg.data).message);
      state.live = null;
      finish();
    });
    source.onerror = () => {
      if (source.readyState === EventSource.CLOSED || state.running) {
        source.close();
        if (state.running && !state.queue.length) {
          showError("The connection to the Fire Drill server was lost.");
          finish();
        }
      }
    };
  }

  /* -- loading ------------------------------------------------------------------------------ */

  function showError(text) {
    el("error").textContent = text;
    el("error").hidden = false;
  }
  function hideError() {
    el("error").hidden = true;
  }
  function notice(text) {
    el("notice").textContent = text;
    el("notice").hidden = !text;
  }

  async function loadStatus() {
    try {
      const status = await (await fetch("api/status")).json();
      const ollama = status.ollama || {};
      state.modelReady = Boolean(ollama.model_ready);
      el("engine-meta").innerHTML =
        (status.langgraph_available ? badge("ok", "LangGraph ready") : badge("neutral", "LangGraph not installed")) +
        " " +
        (state.modelReady ? badge("ok", status.default_model + " ready") : badge("neutral", "Model not loaded"));
      for (const option of el("mode").options) option.disabled = option.value !== "templates" && !(state.modelReady && status.langgraph_available);
      if (el("mode").selectedOptions[0].disabled) el("mode").value = "templates";
      el("budget").disabled = el("mode").value === "templates";
      notice(
        state.modelReady
          ? ""
          : `The local model is not loaded, so drills use the template attacks only. Start Ollama and pull ${status.default_model} to add the model agent.`
      );
      return true;
    } catch (_) {
      return false;
    }
  }

  async function loadLatest() {
    hideError();
    try {
      renderSummary(await (await fetch("api/latest")).json());
    } catch (_) {
      showError("Could not load the recorded run from the Fire Drill server.");
    }
  }

  function openFile(file) {
    const reader = new FileReader();
    reader.onload = () => {
      try {
        state.events = [];
        renderEvents();
        renderSummary(JSON.parse(reader.result));
        hideError();
      } catch (_) {
        showError("This file is not a Fire Drill summary.json.");
      }
    };
    reader.readAsText(file);
  }

  /* -- start --------------------------------------------------------------------------------- */

  document.querySelectorAll("[data-icon]").forEach((node) => {
    node.outerHTML = icon(node.dataset.icon);
  });
  document.addEventListener("click", (event) => {
    const target = event.target.closest("[data-section-target]");
    if (target) show(target.dataset.sectionTarget);
    const cell = event.target.closest("[data-cell]");
    if (cell && state.summary) {
      state.selected = cell.dataset.cell;
      renderMap(state.summary);
      renderSelected(state.summary);
    }
  });
  el("sidebar-trigger").addEventListener("click", () => setCollapsed(el("sidebar").dataset.state === "expanded"));
  el("run").addEventListener("click", runDrill);
  el("reload").addEventListener("click", () => {
    state.events = [];
    renderEvents();
    loadLatest();
  });
  el("file").addEventListener("change", (event) => event.target.files[0] && openFile(event.target.files[0]));
  el("mode").addEventListener("change", () => {
    el("budget").disabled = el("mode").value === "templates";
  });
  window.addEventListener("hashchange", () => show(location.hash.slice(1), false));

  try {
    if (localStorage.getItem("fire-drill-sidebar") === "collapsed") setCollapsed(true);
  } catch (_) {}
  show(location.hash.slice(1) || "overview", false);
  renderEvents();
  if (location.protocol === "file:") {
    el("run").disabled = true;
    el("reload").disabled = true;
    el("run-meta").textContent = "Opened as a file";
    notice("Opened without the Fire Drill server: use Open summary to read a recorded summary.json.");
  } else {
    // The recorded run shows at once; the model probe can take a second when Ollama is down.
    loadLatest();
    loadStatus();
  }
})();
