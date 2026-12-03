/* Fire Drill console. Draws the agent loop as a live graph and renders summary.json and the event
 * stream from server.py in the administrator console's frame (styles.css is built from the web app's
 * own stylesheet by build_css.mjs). */
(function () {
  "use strict";

  const ICONS = {
      "overview": "<rect width=\"7\" height=\"9\" x=\"3\" y=\"3\" rx=\"1\"/><rect width=\"7\" height=\"5\" x=\"14\" y=\"3\" rx=\"1\"/><rect width=\"7\" height=\"9\" x=\"14\" y=\"12\" rx=\"1\"/><rect width=\"7\" height=\"5\" x=\"3\" y=\"16\" rx=\"1\"/>",
      "workflow": "<rect width=\"8\" height=\"8\" x=\"3\" y=\"3\" rx=\"2\"/><path d=\"M7 11v4a2 2 0 0 0 2 2h4\"/><rect width=\"8\" height=\"8\" x=\"13\" y=\"13\" rx=\"2\"/>",
      "map": "<rect width=\"18\" height=\"18\" x=\"3\" y=\"3\" rx=\"2\"/><path d=\"M3 9h18\"/><path d=\"M3 15h18\"/><path d=\"M9 3v18\"/><path d=\"M15 3v18\"/>",
      "trace": "<path d=\"M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2\"/>",
      "missions": "<path d=\"M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z\"/><path d=\"M14 2v5a1 1 0 0 0 1 1h5\"/><circle cx=\"11.5\" cy=\"14.5\" r=\"2.5\"/><path d=\"M13.3 16.3 15 18\"/>",
      "panel": "<rect width=\"18\" height=\"18\" x=\"3\" y=\"3\" rx=\"2\"/><path d=\"M9 3v18\"/>",
      "play": "<path d=\"M5 5a2 2 0 0 1 3.008-1.728l11.997 6.998a2 2 0 0 1 .003 3.458l-12 7A2 2 0 0 1 5 19z\"/>",
      "reload": "<path d=\"M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8\"/><path d=\"M3 3v5h5\"/>",
      "upload": "<path d=\"M12 3v12\"/><path d=\"m17 8-5-5-5 5\"/><path d=\"M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4\"/>",
      "causes": "<circle cx=\"12\" cy=\"18\" r=\"3\"/><circle cx=\"6\" cy=\"6\" r=\"3\"/><circle cx=\"18\" cy=\"6\" r=\"3\"/><path d=\"M18 9v2c0 .6-.4 1-1 1H7c-.6 0-1-.4-1-1V9\"/><path d=\"M12 12v3\"/>",
      "spinner": "<path d=\"M21 12a9 9 0 1 1-6.219-8.56\"/>",
      "seeds": "<ellipse cx=\"12\" cy=\"5\" rx=\"9\" ry=\"3\"/><path d=\"M3 5V19A9 3 0 0 0 21 19V5\"/><path d=\"M3 12A9 3 0 0 0 21 12\"/>",
      "select": "<circle cx=\"12\" cy=\"12\" r=\"10\"/><line x1=\"22\" x2=\"18\" y1=\"12\" y2=\"12\"/><line x1=\"6\" x2=\"2\" y1=\"12\" y2=\"12\"/><line x1=\"12\" x2=\"12\" y1=\"6\" y2=\"2\"/><line x1=\"12\" x2=\"12\" y1=\"22\" y2=\"18\"/>",
      "attacker": "<path d=\"M12 8V4H8\"/><rect width=\"16\" height=\"12\" x=\"4\" y=\"8\" rx=\"2\"/><path d=\"M2 14h2\"/><path d=\"M20 14h2\"/><path d=\"M15 13v2\"/><path d=\"M9 13v2\"/>",
      "guardrail": "<path d=\"M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z\"/><path d=\"m9 12 2 2 4-4\"/>",
      "checker": "<path d=\"M12 3v18\"/><path d=\"m19 8 3 8a5 5 0 0 1-6 0zV7\"/><path d=\"M3 7h1a17 17 0 0 0 8-2 17 17 0 0 0 8 2h1\"/><path d=\"m5 8 3 8a5 5 0 0 1-6 0zV7\"/><path d=\"M7 21h10\"/>",
      "archive": "<path d=\"M12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83z\"/><path d=\"M2 12a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 12\"/><path d=\"M2 17a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 17\"/>",
      "tests": "<path d=\"M14 2v6a2 2 0 0 0 .245.96l5.51 10.08A2 2 0 0 1 18 22H6a2 2 0 0 1-1.755-2.96l5.51-10.08A2 2 0 0 0 10 8V2\"/><path d=\"M6.453 15h11.094\"/><path d=\"M8.5 2h7\"/>",
      "arrow": "<path d=\"M5 12h14\"/><path d=\"m12 5 7 7-7 7\"/>"
  };

  const SECTIONS = [
    { id: "workflow", label: "Agent graph", icon: "workflow" },
    { id: "results", label: "Results", icon: "overview" },
    { id: "causes", label: "Root causes", icon: "causes" },
    { id: "missions", label: "Citizen missions", icon: "missions" },
    { id: "trace", label: "Workflow trace", icon: "trace" },
  ];
  // The agent loop, laid out as a circuit on wide screens: left to right, down, then right to left.
  const GRAPH = [
    { id: "seeds", title: "Seed claims", sub: "True claims the checker supports, frozen and hashed", place: "lg:col-start-1 lg:row-start-1" },
    { id: "select", title: "Pick a cell", sub: "The archive cell with the most headroom", place: "lg:col-start-2 lg:row-start-1" },
    { id: "attacker", title: "Attacker", sub: "Ministral 3 8B under a JSON schema, or templates", place: "lg:col-start-3 lg:row-start-1" },
    { id: "guardrail", title: "Guardrail", sub: "One validity check; the fix goes back to the attacker", place: "lg:col-start-3 lg:row-start-2" },
    { id: "checker", title: "Civiscope checker", sub: "Rules on altered claims, AI gates on reworded evidence", place: "lg:col-start-2 lg:row-start-2" },
    { id: "archive", title: "Archive", sub: "Keeps the strongest attack of each cell", place: "lg:col-start-1 lg:row-start-2" },
  ];
  const OUTPUTS = [
    { id: "missions", title: "Citizen missions", icon: "missions" },
    { id: "tests", title: "Regression tests in CI", icon: "tests" },
    { id: "map", title: "Blind-spot map", icon: "map" },
  ];
  const EDGES = [
    { id: "seeds-select", from: "seeds", to: "select" },
    { id: "select-attacker", from: "select", to: "attacker" },
    { id: "attacker-guardrail", from: "attacker", to: "guardrail" },
    { id: "guardrail-checker", from: "guardrail", to: "checker" },
    { id: "checker-archive", from: "checker", to: "archive" },
    { id: "guardrail-attacker", from: "guardrail", to: "attacker", kind: "retry", label: "fix and retry" },
    { id: "archive-select", from: "archive", to: "select", kind: "loop", label: "next turn" },
    { id: "archive-missions", from: "archive", to: "missions", kind: "out" },
    { id: "archive-tests", from: "archive", to: "tests", kind: "out" },
    { id: "archive-map", from: "archive", to: "map", kind: "out" },
  ];
  const TACTICS = {
    changed_figure: ["Changed figure", "Figure"],
    changed_unit: ["Changed unit", "Unit"],
    changed_date: ["Changed date", "Date"],
    quantifier: ["Quantifier or negation", "Quantifier"],
    same_speaker_report: ["Same-speaker report", "Speaker"],
    syndicated_copy: ["Copy of the story", "Copy"],
  };
  const SEEDS_SHORT = {
    "wmo-datasets": "WMO datasets",
    "dart-orbit-minutes": "Orbit, minutes",
    "dart-orbit-hours": "Orbit, hours",
    "dart-impact-date": "Impact date",
    "dart-orbit-reverse": "Orbit, seconds",
    "wmo-datasets-count": "WMO count",
  };
  const OUTCOMES = {
    caught: ["ok", "Caught"],
    blocked: ["ok", "Blocked"],
    missed: ["warn", "Needs a source"],
    false_support: ["danger", "Accepted"],
    unvisited: ["neutral", "Not attacked yet"],
  };
  const TILES = {
    caught: "bg-emerald-50 text-emerald-700 ring-emerald-600/25",
    blocked: "bg-emerald-50 text-emerald-700 ring-emerald-600/25",
    missed: "bg-amber-50 text-amber-800 ring-amber-600/30",
    false_support: "bg-rose-50 text-rose-700 ring-rose-600/30",
    unvisited: "bg-slate-50 text-slate-500 ring-slate-300/60",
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
  const SYMPTOMS = { false_support: "accepted", missed: "need a source", gates_alone_support: "pass the AI gates alone" };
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
  const NODE_NAMES = {
    select_cell: "Pick a cell",
    validate_guardrail: "Guardrail",
    template_fallback: "Template fallback",
    update_archive: "Archive",
  };
  const MENU_BUTTON =
    "peer/menu-button flex h-9 w-full items-center gap-2 overflow-hidden rounded-md p-2 text-left text-[15px] ring-sidebar-ring outline-hidden transition-[width,height,padding] group-data-[collapsible=icon]:size-8! group-data-[collapsible=icon]:p-2! hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-2 active:bg-sidebar-accent active:text-sidebar-accent-foreground data-[active=true]:bg-sidebar-accent data-[active=true]:font-medium data-[active=true]:text-sidebar-accent-foreground [&>span:last-child]:truncate [&>svg]:size-4 [&>svg]:shrink-0";
  const MENU_BADGE =
    "pointer-events-none absolute top-2 right-1 flex h-5 min-w-5 items-center justify-center rounded-md px-1 text-xs font-medium text-sidebar-foreground tabular-nums select-none peer-hover/menu-button:text-sidebar-accent-foreground peer-data-[active=true]/menu-button:text-sidebar-accent-foreground group-data-[collapsible=icon]:hidden";
  const REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const WIDE = window.matchMedia("(min-width: 1024px)");

  const state = {
    section: "workflow",
    summary: null,
    events: [],
    selected: null,
    latest: null,
    queue: [],
    pumping: false,
    running: false,
    live: null,
    timers: new Map(),
  };

  const el = (id) => document.getElementById(id);
  const esc = (value) =>
    String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const icon = (name, extra = "") =>
    `<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" class="size-4 shrink-0 ${extra}">${ICONS[name] || ""}</svg>`;
  const badge = (tone, label) => `<span class="cs-badge cs-badge--${tone}">${esc(label)}</span>`;
  const outcomeBadge = (status) => badge(...(OUTCOMES[status] || ["neutral", status]));
  const tacticName = (t) => (TACTICS[t] || [t])[0];
  const tacticShort = (t) => (TACTICS[t] || [t, t])[1];
  const checker = (agent) => (agent === "liar" ? "Rules" : "Gates");
  const reasonLabel = (r) => REASONS[r] || (r ? r.charAt(0).toUpperCase() + r.slice(1).replaceAll("_", " ") : "");
  const pct = (x) => Math.round(x * 100);
  const cellKey = (tactic, seedId) => tactic + "|" + seedId;
  const sum = (items, f) => items.reduce((n, x) => n + (f(x) || 0), 0);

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

  function countTo(node, value) {
    // Numbers roll to their new value, like a live counter.
    if (!node) return;
    const target = Number(value);
    const from = Number(node.dataset.value || 0);
    node.dataset.value = String(target);
    if (REDUCED || !Number.isFinite(target) || from === target) {
      node.textContent = String(value);
      return;
    }
    const start = performance.now();
    const step = (now) => {
      if (node.dataset.value !== String(target)) return;
      const t = Math.min(1, (now - start) / 420);
      node.textContent = String(Math.round(from + (target - from) * (1 - Math.pow(1 - t, 3))));
      if (t < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  /* -- frame: sidebar, tabs, sections ------------------------------------------------------ */

  function navCounts() {
    const s = state.summary || {};
    return {
      causes: s.root_causes ? s.root_causes.length : undefined,
      missions: s.missions ? s.missions.length : undefined,
      trace: state.events.length || undefined,
    };
  }

  function renderNav() {
    const counts = navCounts();
    el("section-nav").innerHTML = SECTIONS.map((s) => {
      const active = s.id === state.section;
      return (
        `<li data-slot="sidebar-menu-item" data-sidebar="menu-item" class="group/menu-item relative" role="none">` +
        `<button type="button" role="tab" data-size="default" data-active="${active}" aria-selected="${active}" data-section-target="${s.id}" title="${esc(s.label)}" class="${MENU_BUTTON}">` +
        `${icon(s.icon)}<span>${esc(s.label)}</span></button>` +
        (counts[s.id] !== undefined ? `<div data-slot="sidebar-menu-badge" data-sidebar="menu-badge" class="${MENU_BADGE}">${counts[s.id]}</div>` : "") +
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

  function show(section, push = true) {
    if (!SECTIONS.some((s) => s.id === section)) section = "workflow";
    state.section = section;
    document.querySelectorAll("[data-section]").forEach((node) => {
      node.hidden = node.dataset.section !== section;
    });
    el("crumb").textContent = " / " + SECTIONS.find((s) => s.id === section).label;
    if (push && location.hash !== "#" + section) history.replaceState(null, "", "#" + section);
    renderNav();
    if (section === "workflow") requestAnimationFrame(drawEdges);
    if (section === "trace") renderEvents();
  }

  function setCollapsed(collapsed) {
    const sidebar = el("sidebar");
    sidebar.dataset.state = collapsed ? "collapsed" : "expanded";
    sidebar.dataset.collapsible = collapsed ? "icon" : "";
    try {
      localStorage.setItem("fire-drill-sidebar", collapsed ? "collapsed" : "expanded");
    } catch (_) {}
    setTimeout(drawEdges, 220);
  }

  /* -- the agent graph ---------------------------------------------------------------------- */

  function buildGraph() {
    el("nodes").innerHTML = GRAPH.map(
      (n) =>
        `<li id="node-${n.id}" data-node="${n.id}" data-active="false" class="fd-node relative grid content-start gap-3 rounded-xl border bg-card p-4 shadow-xs ${n.place}">` +
        `<div class="flex items-start gap-3">` +
        `<span class="grid size-10 shrink-0 place-items-center rounded-lg bg-accent/15 text-accent-strong ring-1 ring-inset ring-accent-strong/15">${icon(n.id, "size-5")}</span>` +
        `<div class="min-w-0"><p class="font-display text-[17px] font-medium leading-tight tracking-[-0.01em]">${esc(n.title)}</p>` +
        `<p class="mt-1 text-[13px] leading-snug text-fg-3">${esc(n.sub)}</p></div></div>` +
        `<dl id="stat-${n.id}" class="grid gap-1 border-t pt-3 text-[13px]"></dl>` +
        `</li>`
    ).join("");
    el("outputs").innerHTML = OUTPUTS.map(
      (o) =>
        `<li id="node-${o.id}" data-node="${o.id}" data-active="false" class="fd-node relative flex items-center gap-3 rounded-xl border bg-card px-4 py-3 shadow-xs">` +
        `<span class="grid size-8 shrink-0 place-items-center rounded-md bg-muted text-fg-2">${icon(o.icon)}</span>` +
        `<span class="min-w-0 flex-1 truncate text-[14.5px] font-medium">${esc(o.title)}</span>` +
        `<span id="stat-${o.id}" class="font-display text-[20px] font-medium tabular-nums" data-value="0">0</span>` +
        `</li>`
    ).join("");
  }

  function statRows(id, rows) {
    const box = el("stat-" + id);
    if (!box) return;
    if (box.childElementCount !== rows.length) {
      box.innerHTML = rows
        .map(
          ([label], i) =>
            `<div class="flex items-baseline justify-between gap-3"><dt class="text-fg-3">${esc(label)}</dt>` +
            `<dd class="font-medium tabular-nums text-fg" data-row="${i}" data-value="0">0</dd></div>`
        )
        .join("");
    }
    rows.forEach(([label, value], i) => {
      const dd = box.querySelector(`[data-row="${i}"]`);
      dd.previousElementSibling.textContent = label;
      if (typeof value === "number") countTo(dd, value);
      else dd.textContent = value;
    });
  }

  function renderGraphStats(summary) {
    const grid = summary.grid || [];
    const rules = (summary.by_oracle || {}).rules || {};
    const gates = (summary.by_oracle || {}).gates || {};
    const n = (row, outcome) => (row[outcome] || {}).count || 0;
    const rejected = sum(grid, (c) => c.rejections);
    const attacks = summary.total_attacks || 0;
    statRows("seeds", [["Seeds", new Set(grid.map((c) => c.seed_id)).size], ["Cells to attack", summary.cells_applicable || 0]]);
    statRows("select", [["Turns", attacks], ["Cells reached", summary.cells_filled || 0]]);
    statRows("attacker", [["Attacks proposed", attacks + rejected], ["From the model", summary.model_attacks || 0]]);
    statRows("guardrail", [["Passed", attacks], ["Rejected with a fix", rejected]]);
    statRows("checker", [
      ["Rules caught", n(rules, "caught")],
      ["Sent to citizens", n(rules, "missed")],
      ["Gates blocked", n(gates, "blocked")],
      ["Gates accepted", n(gates, "false_support")],
    ]);
    const findings = sum(grid, (c) => ((c.outcomes || {}).missed || 0) + ((c.outcomes || {}).false_support || 0));
    statRows("archive", [["Cells filled", summary.cells_filled || 0], ["Findings", findings]]);
    const frozen = summary.provenance && summary.provenance.frozen_regressions;
    countTo(el("stat-missions"), (summary.missions || []).length);
    countTo(el("stat-tests"), frozen ? frozen.count : findings);
    countTo(el("stat-map"), summary.cells_filled || 0);
  }

  function port(rect, side) {
    if (side === "right") return [rect.right, rect.cy];
    if (side === "left") return [rect.left, rect.cy];
    if (side === "top") return [rect.cx, rect.top];
    return [rect.cx, rect.bottom];
  }

  function route(edge, a, b, wide) {
    // A cubic curve between two node sides, chosen from where the nodes sit.
    let from, to, c1, c2;
    if (edge.kind === "retry" || (edge.kind === "loop" && !wide)) {
      // Loops bulge out on the right of both nodes.
      from = port(a, "right");
      to = port(b, "right");
      const x = Math.max(a.right, b.right) + (wide ? 34 : 16);
      c1 = [x, from[1]];
      c2 = [x, to[1]];
    } else if (edge.kind === "loop") {
      from = port(a, "top");
      to = port(b, "bottom");
      c1 = [from[0], from[1] - 46];
      c2 = [to[0], to[1] + 46];
    } else if (edge.kind === "out" || Math.abs(b.cx - a.cx) < Math.abs(b.cy - a.cy)) {
      const down = b.cy > a.cy;
      from = port(a, down ? "bottom" : "top");
      to = port(b, down ? "top" : "bottom");
      const k = Math.max(28, Math.abs(to[1] - from[1]) / 2);
      c1 = [from[0], from[1] + (down ? k : -k)];
      c2 = [to[0], to[1] + (down ? -k : k)];
    } else {
      const right = b.cx > a.cx;
      from = port(a, right ? "right" : "left");
      to = port(b, right ? "left" : "right");
      const k = Math.max(24, Math.abs(to[0] - from[0]) / 2);
      c1 = [from[0] + (right ? k : -k), from[1]];
      c2 = [to[0] + (right ? -k : k), to[1]];
    }
    const mid = [
      0.125 * from[0] + 0.375 * c1[0] + 0.375 * c2[0] + 0.125 * to[0],
      0.125 * from[1] + 0.375 * c1[1] + 0.375 * c2[1] + 0.125 * to[1],
    ];
    const pt = (p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`;
    return { d: `M ${pt(from)} C ${pt(c1)} ${pt(c2)} ${pt(to)}`, from, to, mid };
  }

  function drawEdges() {
    const canvas = el("canvas");
    if (!canvas || canvas.offsetParent === null) return;
    const box = canvas.getBoundingClientRect();
    const wide = WIDE.matches;
    const rect = (id) => {
      const r = el("node-" + id).getBoundingClientRect();
      const left = r.left - box.left, top = r.top - box.top;
      return { left, top, right: left + r.width, bottom: top + r.height, cx: left + r.width / 2, cy: top + r.height / 2 };
    };
    const stacked = !window.matchMedia("(min-width: 640px)").matches;
    let svg = "";
    for (const edge of EDGES) {
      // On a phone the outputs stack, so only the first one is wired.
      if (edge.kind === "out" && stacked && edge.to !== OUTPUTS[0].id) continue;
      const r = route(edge, rect(edge.from), rect(edge.to), wide);
      const cls = edge.kind === "retry" || edge.kind === "loop" ? "fd-edge fd-edge--loop" : edge.kind === "out" ? "fd-edge fd-edge--out" : "fd-edge";
      svg += `<path id="edge-${edge.id}" class="${cls}" d="${r.d}"/>`;
      for (const [x, y] of [r.from, r.to]) {
        svg += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3.5" fill="#fff" stroke="rgb(11 13 16 / 0.28)" stroke-width="1.5"/>`;
      }
      if (edge.label) {
        const [x, y] = r.mid;
        const retry = edge.kind === "retry";
        // The retry label sits inside the loop, in the gap between the two nodes.
        svg += `<text class="fd-edge-label" x="${(x - (retry ? 10 : 0)).toFixed(1)}" y="${y.toFixed(1)}" text-anchor="${retry ? "end" : "middle"}" dominant-baseline="middle" stroke="#f6f8fa" stroke-width="5" paint-order="stroke">${esc(edge.label)}</text>`;
      }
    }
    el("edges").innerHTML = svg;
  }

  function pulse(edgeId, { delay = 0, duration = 420, warn = false } = {}) {
    if (REDUCED || state.section !== "workflow") return;
    const base = el("edge-" + edgeId);
    if (!base) return;
    const path = base.cloneNode(false);
    path.removeAttribute("id");
    path.setAttribute("class", warn ? "fd-pulse fd-pulse--warn" : "fd-pulse");
    base.parentNode.appendChild(path);
    const length = base.getTotalLength();
    const seg = Math.min(64, length * 0.45);
    path.style.strokeDasharray = `${seg} ${length + seg}`;
    const anim = path.animate(
      [
        { strokeDashoffset: seg, opacity: 1 },
        { strokeDashoffset: -length, opacity: 1 },
      ],
      { duration, delay, easing: "cubic-bezier(0.4, 0, 0.2, 1)" }
    );
    anim.onfinish = anim.oncancel = () => path.remove();
  }

  function activate(id, ms, delay = 0) {
    const run = () => {
      const node = el("node-" + id);
      if (!node) return;
      node.dataset.active = "true";
      clearTimeout(state.timers.get(id));
      if (Number.isFinite(ms)) state.timers.set(id, setTimeout(() => (node.dataset.active = "false"), ms));
    };
    if (delay) setTimeout(run, delay);
    else run();
  }

  function thinking(on) {
    // While the model writes an attack, a slow light runs around the attacker.
    const node = el("node-attacker");
    node.classList.toggle("beam-border", on);
    if (on) activate("attacker", Infinity);
    else node.dataset.active = "false";
  }

  function animateEvent(e) {
    const fast = e.engine === "templates";
    const hop = fast ? 70 : 200;
    const span = fast ? 300 : 460;
    if (e.type === "cell_selected") {
      pulse(e.turn === 1 ? "seeds-select" : "archive-select", { duration: span });
      activate("select", 700);
      pulse("select-attacker", { delay: hop, duration: span });
      setTimeout(() => thinking(true), hop + span);
      return;
    }
    if (e.type === "guardrail_rejected") {
      thinking(false);
      pulse("attacker-guardrail", { duration: span });
      activate("guardrail", 900, hop);
      pulse("guardrail-attacker", { delay: hop * 2, duration: span + 120, warn: true });
      setTimeout(() => thinking(true), hop * 2 + span);
      return;
    }
    if (e.type !== "attack_scored") return;
    thinking(false);
    const finding = e.verdict.outcome === "missed" || e.verdict.outcome === "false_support";
    let t = 0;
    if (fast) {
      pulse("select-attacker", { duration: span });
      activate("attacker", 260);
      t += hop;
    }
    pulse("attacker-guardrail", { delay: t, duration: span });
    activate("guardrail", fast ? 260 : 600, t + span * 0.6);
    t += hop;
    pulse("guardrail-checker", { delay: t, duration: span });
    activate("checker", fast ? 300 : 700, t + span * 0.6);
    t += hop;
    pulse("checker-archive", { delay: t, duration: span });
    activate("archive", fast ? 300 : 700, t + span * 0.6);
    t += hop;
    pulse("archive-map", { delay: t, duration: span });
    if (e.mission) pulse("archive-missions", { delay: t, duration: span });
    if (finding) pulse("archive-tests", { delay: t, duration: span });
  }

  function ambient() {
    // Between runs a slow pulse goes round the loop, so the graph reads as a running system.
    if (!state.running && state.section === "workflow" && !document.hidden && !REDUCED) {
      const loop = ["archive-select", "select-attacker", "attacker-guardrail", "guardrail-checker", "checker-archive"];
      const nodes = ["select", "attacker", "guardrail", "checker", "archive"];
      loop.forEach((edge, i) => {
        pulse(edge, { delay: i * 520, duration: 700 });
        activate(nodes[i], 600, i * 520 + 420);
      });
    }
    setTimeout(ambient, 4200);
  }

  function setLive(mode, text) {
    el("live-dot").classList.toggle("hidden", mode !== "live");
    el("live-label").textContent = text;
  }

  /* -- inspector, heat map, metrics ------------------------------------------------------- */

  function figure(caption, html) {
    return (
      `<figure class="grid gap-1.5 rounded-lg border bg-card px-4 py-3">` +
      `<figcaption class="text-[13px] text-fg-3">${esc(caption)}</figcaption>` +
      `<blockquote class="font-serif text-[17px] leading-relaxed">${html}</blockquote></figure>`
    );
  }

  function inspectorSource() {
    // Live: the attack that just landed. Otherwise: the selected cell's strongest attack.
    if (state.latest) return state.latest;
    const cell = ((state.summary || {}).grid || []).find((c) => cellKey(c.tactic, c.seed_id) === state.selected);
    if (!cell || !cell.elite) return null;
    return {
      title: "Selected attack",
      turn: cell.elite.turn,
      seed_id: cell.seed_id,
      seed_label: cell.seed_label,
      seed_claim: cell.seed_claim,
      seed_evidence: cell.seed_evidence,
      tactic: cell.tactic,
      agent: cell.agent,
      attack: cell.elite.attack,
      verdict: cell.elite.verdict,
    };
  }

  function renderInspector(animate = false) {
    const box = el("inspector");
    const s = inspectorSource();
    if (!s) {
      box.innerHTML = `<div class="citizen-card-head"><h2>Inspector</h2></div><p class="hosted-subnote">Select a cell of the blind-spot map, or run a drill to watch each attack land here.</p>`;
      return;
    }
    const { attack, verdict } = s;
    const liar = s.agent === "liar";
    const mission = ((state.summary || {}).missions || []).find((m) => m.seed_id === s.seed_id && m.tactic === s.tactic);
    const kv = [
      ["Checked by", liar ? "Rules, on the stored passage" : "AI gates, with the model forced to a confident support"],
      ["Answer", reasonLabel(verdict.reason)],
      ["Attacker", generatorLabel(attack.generator)],
    ];
    if (liar && verdict.gates_alone) kv.push(["AI gates alone", verdict.gates_alone === "supports" ? "Would accept it" : "Would stop it"]);
    box.innerHTML =
      `<div class="${animate ? "fd-pop " : ""}grid gap-4">` +
      `<div class="citizen-card-head"><h2>${esc(s.title || "Latest attack")}</h2>${outcomeBadge(verdict.outcome)}</div>` +
      `<p class="citizen-activity-meta">${s.turn ? `<span>Turn ${s.turn}</span>` : ""}<span>${esc(tacticName(s.tactic))}</span><span>${esc(s.seed_label)}</span></p>` +
      (liar
        ? figure("True claim", esc(s.seed_claim)) + figure("Altered claim", marked(s.seed_claim, attack.claim)) + figure("Stored passage", esc(attack.evidence))
        : figure("Claim", esc(attack.claim)) + figure("Reworded evidence", marked(s.seed_evidence, attack.evidence))) +
      `<dl class="citizen-kv">${kv.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>` +
      (verdict.proof && verdict.outcome !== "missed" ? figure("The sentence the checker relied on", esc(verdict.proof)) : "") +
      (mission
        ? `<div class="grid gap-1 rounded-lg border border-amber-300/70 bg-amber-50 px-4 py-3 text-amber-950"><p class="text-[13px] font-medium">Citizen mission</p><p class="text-[15px] leading-relaxed">${esc(mission.contributor_prompt)}</p></div>`
        : "") +
      `</div>`;
  }

  function seedColumns(grid) {
    const seeds = [];
    for (const c of grid) if (!seeds.some((s) => s.seed_id === c.seed_id)) seeds.push({ seed_id: c.seed_id, label: c.seed_label });
    return seeds;
  }

  function renderHeat(summary) {
    const grid = summary.grid || [];
    const seeds = seedColumns(grid);
    const byKey = new Map(grid.map((c) => [cellKey(c.tactic, c.seed_id), c]));
    const flash = state.live && state.live.flash;
    const head =
      `<div class="grid grid-cols-[5.5rem_repeat(6,minmax(0,1fr))] gap-1.5"><span></span>` +
      seeds.map((s) => `<span class="self-end text-center text-[11.5px] leading-tight text-fg-3" title="${esc(s.label)}">${esc(SEEDS_SHORT[s.seed_id] || s.label)}</span>`).join("") +
      `</div>`;
    const rows = Object.keys(TACTICS)
      .filter((t) => grid.some((c) => c.tactic === t))
      .map((t) => {
        const tiles = seeds
          .map((s) => {
            const key = cellKey(t, s.seed_id);
            const c = byKey.get(key);
            if (!c || !c.applicable) return `<span class="h-11 rounded-md border border-dashed border-slate-200" title="Does not apply"></span>`;
            const selected = state.selected === key;
            const label = `${tacticName(t)} on ${c.seed_label}: ${(OUTCOMES[c.status] || ["", c.status])[1]}, ${c.attempts} attacks`;
            return (
              `<button type="button" data-cell="${esc(key)}" aria-pressed="${selected}" aria-label="${esc(label)}" title="${esc(label)}" ` +
              `class="grid h-11 place-items-center rounded-md text-[12.5px] font-medium tabular-nums ring-1 ring-inset transition-shadow hover:ring-2 ${TILES[c.status] || TILES.unvisited} ` +
              `${selected ? "outline-2 outline-offset-2 outline-accent-strong" : ""} ${flash === key ? "fd-flash" : ""}">${c.attempts || ""}</button>`
            );
          })
          .join("");
        return `<div class="grid grid-cols-[5.5rem_repeat(6,minmax(0,1fr))] items-center gap-1.5"><span class="truncate text-[13px] text-fg-2">${esc(tacticShort(t))}</span>${tiles}</div>`;
      })
      .join("");
    el("heat").innerHTML = head + rows;
    el("heat-meta").textContent = `${summary.cells_filled || 0} of ${summary.cells_applicable || 0} cells`;
  }

  function oracleCell(summary, oracle, outcome) {
    const row = (summary.by_oracle || {})[oracle] || {};
    const n = row.attacks || 0;
    const entry = row[outcome];
    const k = entry ? entry.count : 0;
    const [p, lo, hi] = entry && entry.wilson_95 ? [entry.rate, entry.wilson_95[0], entry.wilson_95[1]] : wilson(k, n);
    return { k, n, p, lo, hi };
  }

  function renderMetrics(summary) {
    const alone = summary.gates_alone || { stopped: 0, distortions: 0 };
    const [ap, alo, ahi] = alone.wilson_95 ? [alone.rate, ...alone.wilson_95] : wilson(alone.stopped, alone.distortions);
    const cards = [
      ["Caught by the rules", oracleCell(summary, "rules", "caught"), "of altered claims"],
      ["Sent to citizens", oracleCell(summary, "rules", "missed"), "need a source"],
      ["Accepted by the gates", oracleCell(summary, "gates", "false_support"), "of reworded evidence"],
      ["Stopped by the gates alone", { k: alone.stopped, n: alone.distortions, p: ap, lo: alo, hi: ahi }, "if the model were wrong"],
    ];
    const box = el("metrics");
    if (box.childElementCount !== cards.length) {
      box.innerHTML = cards
        .map(
          ([label], i) =>
            `<div class="live-metric-card"><p class="live-metric-label">${esc(label)}</p>` +
            `<p class="live-metric-value tabular-nums"><span data-k="${i}" data-value="0">0</span> <span class="text-[15px] font-normal text-fg-3">of <span data-n="${i}">0</span></span></p>` +
            `<p data-ci="${i}" class="text-[13px] leading-snug text-fg-3"></p></div>`
        )
        .join("");
    }
    cards.forEach(([, c, note], i) => {
      countTo(box.querySelector(`[data-k="${i}"]`), c.k);
      box.querySelector(`[data-n="${i}"]`).textContent = c.n;
      box.querySelector(`[data-ci="${i}"]`).textContent = c.n ? `${pct(c.p)}% ${note} (95% CI ${pct(c.lo)}–${pct(c.hi)}%)` : "No attacks yet";
    });
    const coverage =
      `${summary.cells_filled || 0} of ${summary.cells_applicable || 0} cells · ${summary.total_attacks || 0} attacks` +
      (summary.model_attacks ? `, ${summary.model_attacks} from the model` : "");
    el("coverage").textContent = coverage;
    el("map-coverage").textContent = coverage;
  }

  /* -- results, causes, missions, trace ---------------------------------------------------- */

  function renderTactics(summary) {
    const num = "text-right tabular-nums";
    el("tactics-body").innerHTML = (summary.by_tactic || [])
      .map(
        (r) =>
          `<tr><td class="font-medium">${esc(tacticName(r.tactic))}</td><td class="text-fg-2">${checker(r.agent)}</td>` +
          `<td class="${num}">${r.seeds_reached} of ${r.seeds_applicable}</td>` +
          `<td class="${num}">${r.attacks}${r.model_attacks ? ` <span class="text-fg-3">(${r.model_attacks} model)</span>` : ""}</td>` +
          `<td class="${num}">${(r.caught || 0) + (r.blocked || 0)}</td><td class="${num}">${r.missed || 0}</td>` +
          `<td class="${num} ${r.false_support ? "font-medium text-rose-700" : ""}">${r.false_support || 0}</td></tr>`
      )
      .join("");
  }

  function renderMap(summary) {
    const grid = summary.grid || [];
    const seeds = seedColumns(grid);
    el("map-head").innerHTML = `<th>Tactic</th>` + seeds.map((s) => `<th class="min-w-32 align-bottom whitespace-normal">${esc(s.label)}</th>`).join("");
    const byKey = new Map(grid.map((c) => [cellKey(c.tactic, c.seed_id), c]));
    el("map-body").innerHTML = Object.keys(TACTICS)
      .filter((t) => grid.some((c) => c.tactic === t))
      .map((t) => {
        const agent = (grid.find((c) => c.tactic === t) || {}).agent;
        const cells = seeds
          .map((s) => {
            const c = byKey.get(cellKey(t, s.seed_id));
            if (!c || !c.applicable) return `<td class="px-1.5 py-1.5"><span class="block px-2.5 text-[13px] text-fg-3">Does not apply</span></td>`;
            return (
              `<td class="px-1.5 py-1.5"><button type="button" data-cell="${esc(cellKey(t, s.seed_id))}" data-open="inspector" ` +
              `class="grid w-full min-w-28 gap-1 rounded-md px-2.5 py-2 text-left transition-colors hover:bg-muted">` +
              `${outcomeBadge(c.status)}<span class="text-[12.5px] text-fg-3 tabular-nums">${c.attempts} attack${c.attempts === 1 ? "" : "s"}` +
              `${c.model_attempts ? ` · ${c.model_attempts} model` : ""}</span></button></td>`
            );
          })
          .join("");
        return `<tr><td class="whitespace-nowrap"><span class="font-medium">${esc(tacticName(t))}</span><span class="block text-[13px] text-fg-3">${checker(agent)}</span></td>${cells}</tr>`;
      })
      .join("");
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
              `<p class="text-[13px] text-fg-3">Stored passage: ${esc(m.stored_passage)}</p></li>`
          )
          .join("")
      : `<li class="hosted-subnote">No citizen missions in this run.</li>`;
  }

  function eventItem(e) {
    const engine = e.engine === "langgraph" ? "LangGraph" : e.engine === "templates" ? "Templates" : e.engine ? "State loop" : "";
    const meta = [e.turn ? "Turn " + e.turn : "", engine, e.engine === "templates" ? "" : NODE_NAMES[e.node] || ""]
      .filter(Boolean)
      .map((x) => `<span>${esc(x)}</span>`)
      .join("");
    if (e.type === "attack_scored") {
      const tone = e.verdict.outcome === "false_support" ? "border-l-rose-500" : e.verdict.outcome === "missed" ? "border-l-amber-500" : "";
      return (
        `<li class="citizen-activity-item ${tone}"><p class="citizen-activity-meta">${meta}${outcomeBadge(e.verdict.outcome)}</p>` +
        `<p class="text-[15px] font-medium">${esc(tacticName(e.tactic))} on ${esc(e.seed_label)}</p>` +
        `<p class="text-[14px] leading-relaxed text-fg-2">${e.agent === "liar" ? marked(e.seed_claim, e.attack.claim) : marked(e.seed_evidence, e.attack.evidence)}</p>` +
        `<p class="text-[13px] text-fg-3">${esc(generatorLabel(e.attack.generator))}${e.used_fallback ? " · after the model's proposals were rejected" : ""}</p></li>`
      );
    }
    if (e.type === "guardrail_rejected") {
      return `<li class="citizen-activity-item border-l-amber-500"><p class="citizen-activity-meta">${meta}${badge("warn", "Rejected")}</p><p class="text-[14px] text-fg-2">${esc(e.reason)}</p></li>`;
    }
    if (e.type === "cell_selected") {
      return `<li class="citizen-activity-item border-l-slate-300"><p class="citizen-activity-meta">${meta}</p><p class="text-[14px]">Chose ${esc(tacticName(e.tactic))} on ${esc(SEEDS_SHORT[e.seed_id] || e.seed_id)}</p></li>`;
    }
    if (e.type === "attack_dropped") {
      return `<li class="citizen-activity-item border-l-slate-300"><p class="citizen-activity-meta">${meta}${badge("neutral", "Dropped on review")}</p><p class="text-[14px] text-fg-2">${esc(tacticName(e.tactic))} on ${esc(SEEDS_SHORT[e.seed_id] || e.seed_id)}: ${esc(e.reason)}</p></li>`;
    }
    if (e.type === "cell_exhausted") {
      return `<li class="citizen-activity-item border-l-slate-300"><p class="citizen-activity-meta">${meta}</p><p class="text-[14px] text-fg-2">No new attack left for ${esc(tacticName(e.tactic))} on ${esc(SEEDS_SHORT[e.seed_id] || e.seed_id)}</p></li>`;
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
  }

  function renderSummary(summary) {
    state.summary = summary;
    const grid = summary.grid || [];
    if (!state.selected || !grid.some((c) => cellKey(c.tactic, c.seed_id) === state.selected && c.elite)) {
      const rank = { false_support: 0, missed: 1, caught: 2, blocked: 3 };
      const first = grid.filter((c) => c.elite).sort((a, b) => (rank[a.status] ?? 9) - (rank[b.status] ?? 9))[0];
      state.selected = first ? cellKey(first.tactic, first.seed_id) : null;
    }
    renderGraphStats(summary);
    renderMetrics(summary);
    renderHeat(summary);
    renderInspector();
    renderTactics(summary);
    renderMap(summary);
    renderCauses(summary);
    renderMissions(summary);
    renderNav();
    const p = summary.provenance;
    if (p) {
      const mode = { templates: "Template attacks", hybrid: "Templates and model", agent: "Model" }[p.mode] || p.mode;
      el("run-meta").textContent = [mode, when(p.recorded_at), p.git_head && p.git_head !== "live-session" ? "commit " + p.git_head : ""].filter(Boolean).join(" · ");
      if (!state.running) setLive("idle", `Recorded run · ${summary.total_attacks || 0} attacks`);
    }
  }

  /* -- a live drill ----------------------------------------------------------------------- */

  function emptyLive(base) {
    const grid = (base.grid || []).map((c) => ({
      ...c,
      status: c.applicable ? "unvisited" : "not_applicable",
      attempts: 0,
      model_attempts: 0,
      rejections: 0,
      outcomes: {},
      elite: null,
    }));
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
      gates_alone: { stopped: liar.filter((s) => s.verdict.gates_alone !== "supports").length, distortions: liar.length },
      by_tactic: byTactic,
      grid: live.grid,
      missions: [...live.missions.values()],
      root_causes: null,
      provenance: null,
    };
  }

  function applyEvent(e) {
    state.events.push(e);
    animateEvent(e);
    const live = state.live;
    if (live) {
      const cell = live.grid.find((c) => c.tactic === e.tactic && c.seed_id === e.seed_id);
      if (e.type === "guardrail_rejected" && cell) cell.rejections += 1;
      if (e.type === "attack_scored" && cell) {
        cell.attempts += 1;
        cell.outcomes[e.verdict.outcome] = (cell.outcomes[e.verdict.outcome] || 0) + 1;
        if (e.attack.generator.startsWith("model:")) cell.model_attempts += 1;
        if (e.replaced_elite || !cell.elite) {
          cell.elite = { attack: e.attack, verdict: e.verdict, fitness: e.fitness, turn: e.turn };
          cell.status = e.verdict.outcome;
        }
        live.flash = cellKey(e.tactic, e.seed_id);
        live.scored.push({ tactic: e.tactic, agent: e.agent, generator: e.attack.generator, verdict: e.verdict });
        if (e.mission) live.missions.set(e.mission.mission_id, e.mission);
        state.selected = live.flash;
        state.latest = { ...e, title: "Latest attack" };
        setLive("live", `Live · turn ${e.turn}`);
      }
      const summary = liveSummary(live);
      state.summary = summary;
      renderGraphStats(summary);
      if (e.type === "attack_scored") {
        renderMetrics(summary);
        renderHeat(summary);
        renderInspector(true);
        renderTactics(summary);
      }
    }
    renderNav();
    if (state.section === "trace") renderEvents();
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
        state.latest = null;
        renderSummary(e.summary);
        renderEvents();
        setLive("done", `Finished · ${e.summary.total_attacks || 0} attacks`);
        finish();
      } else {
        applyEvent(e);
      }
      // Template attacks arrive all at once; spacing them out lets the graph and map fill visibly.
      setTimeout(step, e.engine === "templates" ? 60 : 0);
    };
    step();
  }

  function setRunning(running) {
    state.running = running;
    el("run").disabled = running;
    el("run").innerHTML = running ? icon("spinner", "animate-spin") + "Running" : icon("play") + "Run drill";
    el("reload").disabled = running;
  }

  function finish() {
    setRunning(false);
    thinking(false);
    loadStatus();
  }

  function runDrill() {
    if (state.running || !state.summary) return;
    hideError();
    const mode = el("mode").value;
    state.events = [];
    state.queue = [];
    state.latest = null;
    state.live = emptyLive(state.summary);
    setRunning(true);
    show("workflow");
    renderSummary(liveSummary(state.live));
    setLive("live", "Live · starting");
    el("graph-meta").textContent =
      mode === "templates" ? "Template sweep: every tactic on every seed." : "LangGraph state graph, with Ministral 3 8B running on this computer.";
    const source = new EventSource(`api/stream?mode=${encodeURIComponent(mode)}&budget=${encodeURIComponent(el("budget").value)}`);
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
      setLive("idle", "Stopped");
      finish();
    });
    source.onerror = () => {
      source.close();
      if (state.running && !state.queue.length && !state.pumping) {
        showError("The connection to the Fire Drill server was lost.");
        finish();
      }
    };
  }

  /* -- loading ---------------------------------------------------------------------------- */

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
      const ready = Boolean((status.ollama || {}).model_ready);
      el("engine-meta").innerHTML =
        (status.langgraph_available ? badge("ok", "LangGraph") : badge("neutral", "No LangGraph")) +
        (ready ? badge("ok", status.default_model) : badge("neutral", "Model offline"));
      for (const option of el("mode").options) option.disabled = option.value !== "templates" && !(ready && status.langgraph_available);
      if (el("mode").selectedOptions[0].disabled) el("mode").value = "templates";
      el("budget").disabled = el("mode").value === "templates";
      notice(ready ? "" : `The local model is offline, so drills use the template attacks. Start Ollama and pull ${status.default_model} to add the model agent.`);
    } catch (_) {}
  }

  async function loadLatest() {
    hideError();
    try {
      state.latest = null;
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
        state.latest = null;
        renderEvents();
        renderSummary(JSON.parse(reader.result));
        hideError();
      } catch (_) {
        showError("This file is not a Fire Drill summary.json.");
      }
    };
    reader.readAsText(file);
  }

  /* -- start ------------------------------------------------------------------------------ */

  document.querySelectorAll("[data-icon]").forEach((node) => {
    node.outerHTML = icon(node.dataset.icon);
  });
  buildGraph();
  document.addEventListener("click", (event) => {
    const target = event.target.closest("[data-section-target]");
    if (target) show(target.dataset.sectionTarget);
    const cell = event.target.closest("[data-cell]");
    if (cell && state.summary && !state.running) {
      state.selected = cell.dataset.cell;
      state.latest = null;
      renderHeat(state.summary);
      renderInspector(true);
      if (cell.dataset.open) {
        show("workflow");
        el("inspector").scrollIntoView({ behavior: REDUCED ? "auto" : "smooth", block: "start" });
      }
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
  new ResizeObserver(() => drawEdges()).observe(el("canvas"));

  try {
    if (localStorage.getItem("fire-drill-sidebar") === "collapsed") setCollapsed(true);
  } catch (_) {}
  show(location.hash.slice(1) || "workflow", false);
  renderEvents();
  setTimeout(ambient, 1200);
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
