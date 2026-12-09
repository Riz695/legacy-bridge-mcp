// Deterministic replay of real Claude Code transcripts.
// window.renderAt(ms) draws the frame for time `ms`; window.TOTAL is the length.
// Everything shown in scenario scenes comes from demo/transcripts/demo_data.json.

const D = window.DEMO; // injected by data.js
const stage = document.getElementById("stage");
const captionText = document.getElementById("caption-text");
const captionTag = document.getElementById("caption-tag");
const progress = document.getElementById("progress");

// ---------------------------------------------------------------- helpers
const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
const ease = (x) => 1 - Math.pow(1 - clamp(x, 0, 1), 3);
const fade = (t, start, dur = 400) => ease((t - start) / dur);
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
function el(tag, cls, html) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (html !== undefined) e.innerHTML = html;
  return e;
}
function show(node, t, start, dur = 350, dy = 10) {
  const a = fade(t, start, dur);
  node.style.opacity = a;
  node.style.transform = `translateY(${(1 - a) * dy}px)`;
  node.style.display = t >= start ? "" : "none";
}

function inline(s) {
  return esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<i>$2</i>");
}

// Small markdown renderer: paragraphs, lists, tables, quotes, headings.
function markdown(md) {
  const lines = md.replace(/\r/g, "").split("\n");
  let html = "", i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    if (/^\s*\|/.test(line)) {
      const rows = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(lines[i++]);
      const cells = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const body = rows.filter((r, k) => k !== 1 || !/^[\s|:-]+$/.test(r));
      html += "<table>" + body.map((r, k) =>
        "<tr>" + cells(r).map((c) => (k === 0 ? `<th>${inline(c)}</th>` : `<td>${inline(c)}</td>`)).join("") + "</tr>"
      ).join("") + "</table>";
      continue;
    }
    if (/^#{1,4}\s/.test(line)) { html += `<h3>${inline(line.replace(/^#+\s/, ""))}</h3>`; i++; continue; }
    if (/^\s*>/.test(line)) {
      const q = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) q.push(lines[i++].replace(/^\s*>\s?/, ""));
      html += `<blockquote>${inline(q.join(" "))}</blockquote>`;
      continue;
    }
    if (/^([-*]|\d+\.)\s/.test(line)) {
      const ordered = /^\d+\./.test(line);
      const itemRe = ordered ? /^\d+\.\s/ : /^[-*]\s/;
      const start = ordered ? parseInt(line, 10) : 1;
      const items = [];
      while (i < lines.length) {
        const l = lines[i];
        if (itemRe.test(l)) { items.push([l.replace(itemRe, "")]); i++; continue; }
        if (!l.trim()) {
          let j = i + 1;
          while (j < lines.length && !lines[j].trim()) j++;
          if (j < lines.length && (itemRe.test(lines[j]) || /^\s{2,}\S/.test(lines[j]))) { i = j; continue; }
          break;
        }
        if (/^\s{2,}\S/.test(l)) { items[items.length - 1].push(l.trim()); i++; continue; }
        break;
      }
      const renderItem = (parts) => parts.map((x, k) => {
        if (/^>/.test(x)) return `<blockquote>${inline(x.replace(/^>\s?/, ""))}</blockquote>`;
        return k === 0 ? inline(x) : `<div style="margin-top:6px">${inline(x)}</div>`;
      }).join("");
      html += (ordered ? `<ol start="${start}">` : "<ul>") + items.map((x) => `<li>${renderItem(x)}</li>`).join("") + (ordered ? "</ol>" : "</ul>");
      continue;
    }
    const para = [];
    while (i < lines.length && lines[i].trim() && !/^\s*(\||>|#|[-*]\s|\d+\.\s)/.test(lines[i])) para.push(lines[i++]);
    html += `<p>${inline(para.join(" "))}</p>`;
  }
  return html;
}

// Wrap the first whole-token occurrence of one of each fact's variants in <mark>.
function highlight(root, variantLists) {
  const reEsc = (x) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  for (const variants of variantLists) {
    let done = false;
    for (const needle of variants) {
      const re = new RegExp(`(?<![\\w.,])${reEsc(needle)}(?![\\w]|[.,]\\d)`);
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      let node;
      while ((node = walker.nextNode())) {
        if (node.parentNode.tagName === "MARK") continue;
        const m = re.exec(node.nodeValue);
        if (m) {
          const range = document.createRange();
          range.setStart(node, m.index);
          range.setEnd(node, m.index + needle.length);
          range.surroundContents(document.createElement("mark"));
          done = true;
          break;
        }
      }
      if (done) break;
    }
  }
}

function fitText(box, maxPx, minPx) {
  let size = maxPx;
  box.style.fontSize = size + "px";
  while (size > minPx && (box.scrollHeight > box.clientHeight + 1 || box.scrollWidth > box.clientWidth + 1)) {
    size -= 0.5;
    box.style.fontSize = size + "px";
  }
}

function shortJson(obj) {
  const s = JSON.stringify(obj);
  return s.length > 90 ? s.slice(0, 87) + "…" : s;
}

function previewResult(text, isError) {
  if (text == null) return "";
  let s = String(text);
  try { s = JSON.stringify(JSON.parse(s), null, 1); } catch (e) { /* plain text */ }
  const lines = s.split("\n");
  const head = lines.slice(0, isError ? 3 : 5).join("\n");
  return lines.length > 5 ? head + `\n… (${lines.length - 5} more lines)` : head;
}

// ---------------------------------------------------------------- static slides
function slideScene(dur, caption, tag, build) {
  return {
    dur, caption, tag,
    build() { const root = el("div", "slide"); stage.appendChild(root); return build(root); },
    render(state, t) { state.items.forEach(([node, at]) => show(node, t, at)); },
  };
}

function titleScene() {
  return slideScene(7000, "An MCP server, built from scratch, that lets AI agents safely use a company's legacy systems.", "INTRO", (root) => {
    root.style.paddingTop = "190px";
    const k = el("div", "kicker", "AI Engineering portfolio project · Model Context Protocol");
    const h = el("div", "title-xl", "legacy-bridge");
    const p = el("div", "lead", "Connects Claude to a 1994 ERP database, a COBOL mainframe file and a 2003 SOAP service: read-only, role-based, and verified.");
    const chips = el("div", "chips");
    ["MCP protocol hand-written in Python", "no SDK in the server", "SQLite + Postgres", "COBOL copybooks", "SOAP/XML", "API keys + RBAC", "SQL guardrail", `${D.stats.tests} tests`].forEach((c) => chips.appendChild(el("span", "chip", c)));
    root.append(k, h, p, chips);
    return { items: [[k, 200], [h, 500], [p, 1300], [chips, 2300]] };
  });
}

function problemScene() {
  return slideScene(11000, "Most company data still lives in systems that were never designed for AI. This repo simulates three of them.", "THE PROBLEM", (root) => {
    const k = el("div", "kicker", "The problem");
    const h = el("div", "title-l", "Companies want AI agents on their data. Their data lives here:");
    const grid = el("div", "grid3");
    const cards = [
      ["since 1994", "ORION ERP (SQL)", "AS/400-era tables with cryptic names, dates stored as integers, one-letter status codes.", "CUST_MST.CUST_NM\nAR_INV.DUE_DT = 20260902\nORD_STAT = 'X'"],
      ["since 1991", "Payroll mainframe", "Fixed-width COBOL records. Signs are 'over-punched' into the last digit.", "05 ANNUAL-SAL PIC 9(7)V99.\n05 YTD-ADJ    PIC S9(5)V99.\n204100KOWALSKI       ANDRE…"],
      ["since 2003", "ShipTrack (SOAP)", "An XML web service with credentials in a SOAP header.", "<soap:Envelope>\n  <GetShipmentStatus>\n    <TrackingNumber>…"],
    ];
    const nodes = cards.map(([y, t, d, code]) => {
      const c = el("div", "card", `<div class="year">${y}</div><h3>${t}</h3><p>${d}</p><pre>${esc(code)}</pre>`);
      grid.appendChild(c);
      return c;
    });
    const b = el("div", "bottomline", "Giving an LLM raw access is unsafe. Writing an integration per question doesn't scale. <b>An MCP server is the bridge.</b>");
    root.append(k, h, grid, b);
    return { items: [[k, 0], [h, 300], [nodes[0], 1200], [nodes[1], 2000], [nodes[2], 2800], [b, 5000]] };
  });
}

function archScene() {
  return slideScene(13000, "Claude speaks MCP (JSON-RPC 2.0) to legacy-bridge. Every layer of the server is hand-written and tested.", "ARCHITECTURE", (root) => {
    const k = el("div", "kicker", "Architecture");
    const arch = el("div", "arch");
    arch.style.marginTop = "70px";
    const client = el("div", "box", "<h4>AI client</h4><p>Claude Code, Claude Desktop, MCP Inspector or any MCP client</p>");
    Object.assign(client.style, { left: "0px", top: "250px", width: "330px" });
    const a1 = el("div", "arrow", "stdio<div class='shaft'></div>Streamable HTTP<br>+ API key");
    Object.assign(a1.style, { left: "345px", top: "285px", width: "200px" });
    const core = el("div", "box core", `<h4>legacy-bridge (this repo)</h4>
      <div class="layer">JSON-RPC 2.0 + MCP lifecycle<small>hand-written · handshake, tools, resources, prompts</small></div>
      <div class="layer">Auth + role-based access<small>hashed API keys · analyst / finance / admin</small></div>
      <div class="layer">SQL guardrail + read-only connection<small>AST check · row limit · timeout</small></div>
      <div class="layer">Semantic layer + connectors<small>CUST_NM → customer name · COBOL parser · SOAP client</small></div>`);
    Object.assign(core.style, { left: "560px", top: "40px", width: "560px" });
    const a2 = el("div", "arrow", "read-only<div class='shaft'></div>");
    Object.assign(a2.style, { left: "1135px", top: "300px", width: "160px" });
    const sys = [
      ["ORION ERP", "SQLite locally · Postgres in Docker"],
      ["Payroll mainframe", "PAYROLL.DAT + PAYROLL.CPY"],
      ["ShipTrack 2003", "SOAP 1.1 web service"],
    ].map(([h, p], i) => {
      const b = el("div", "box", `<h4>${h}</h4><p>${p}</p>`);
      Object.assign(b.style, { left: "1310px", top: `${60 + i * 190}px`, width: "380px" });
      return b;
    });
    arch.append(client, a1, core, a2, ...sys);
    root.append(k, arch);
    return { items: [[k, 0], [client, 400], [a1, 1400], [core, 2200], [a2, 4200], [sys[0], 4800], [sys[1], 5400], [sys[2], 6000]] };
  });
}

function proofScene() {
  const s = D.scenarios.find((x) => x.role === "finance") || D.scenarios[0];
  return {
    dur: 15000, tag: "PROOF",
    caption: "Proof it's our server: Claude Code is started with ONLY legacy-bridge and no built-in tools (no shell, no file access).",
    build() {
      const wrap = el("div", "");
      const top = el("div", "topbar", `<span class="num">setup</span><span class="ttl">Claude Code connects to the custom MCP server</span>`);
      const grid = el("div", "proof");
      const left = el("div", "pane");
      const cfg = `{"mcpServers": {"legacy-bridge": {
    "command": ".venv/bin/legacy-bridge",
    "args": ["serve", "--transport", "stdio"],
    "env": {"LB_ROLE": "finance"}
}}}`;
      const init = s.init;
      const tools = (init.tools || []).filter((n) => n.startsWith("mcp__legacy-bridge__"));
      left.innerHTML = `<div class="hd"><b>mcp.json</b><span>the only MCP server Claude may use</span></div>
        <div class="bd"><pre>${esc(cfg)}</pre>
        <pre style="margin-top:18px"><span class="hb">$</span> claude -p "…" --mcp-config mcp.json <span class="hl">--strict-mcp-config --tools ""</span></pre>
        <div class="ev-title" style="margin-top:22px;color:var(--muted);font-family:var(--mono)">Claude Code's own init event (from the real transcript):</div>
        <pre>"mcp_servers": [{"name": <span class="hl">"legacy-bridge"</span>, "status": <span class="hl">"${esc(init.mcp_servers[0].status)}"</span>}]
"model": "${esc(init.model)}"
"tools": [  <span class="hl">${tools.length} tools, all served by legacy-bridge</span>
${tools.map((n) => "  " + esc(n).replace("mcp__legacy-bridge__", "mcp__legacy-bridge__<span class='hb'>") + "</span>").join("\n")}
]</pre></div>`;
      const right = el("div", "pane log");
      right.innerHTML = `<div class="hd"><b>legacy-bridge server log</b><span>what our server received</span></div>`;
      const bd = el("div", "bd");
      const evs = s.server_log.filter((e) => e.method !== "tools/call").slice(0, 6);
      const evNodes = evs.map((e) => {
        const okc = e.outcome === "ok" ? "ok" : "bad";
        const note = e.method === "server/discover" ? "  ← Claude Code probes the 2026 protocol; we answer -32601, it falls back to the handshake" : "";
        const n = el("div", "ev", `<span class="m">${esc(e.method)}</span>  <span class="${okc}">${esc(e.outcome)}</span>  <span class="who">${esc(e.principal)}/${esc(e.role)}</span>${note ? `<div class="warn">${esc(note)}</div>` : ""}`);
        bd.appendChild(n);
        return n;
      });
      const extra = el("div", "ev", `<div style="margin-top:14px;color:#c7d0e2;font-family:var(--sans);font-size:21px;line-height:1.4">The server contains <b>no MCP SDK code</b>: JSON-RPC parsing, version negotiation, capability exchange and tool dispatch are all in <span class="hb">src/legacy_bridge/protocol/</span>. The official SDK is only used in tests, as an independent client.</div>`);
      bd.appendChild(extra);
      right.appendChild(bd);
      grid.append(left, right);
      wrap.append(top, grid);
      stage.appendChild(wrap);
      return { items: [[top, 0], [left, 300], ...evNodes.map((n, i) => [n, 2500 + i * 700]), [right, 2000], [extra, 8000]] };
    },
    render(state, t) { state.items.forEach(([n, at]) => show(n, t, at)); },
  };
}

// ---------------------------------------------------------------- scenario scenes
const CAPTIONS = {
  low_stock: ["An operations analyst asks in plain English. Claude picks the curated low-stock tool.", "Now the check: the same question asked of the raw ERP table, without MCP."],
  overdue_ar: ["Finance asks who owes money. The AR-aging tool returns friendly field names, not CUST_NM or DUE_DT.", "Ground truth from the raw AR_INV table. Every amount matches to the cent."],
  october_revenue: ["No curated tool fits, so Claude explores: it lists tables, reads the semantic layer, then writes SQL.", "The guardrail added a LIMIT and ran it read-only. Independent SQL gives the same revenue."],
  shipment: ["One question spans two systems: the order is in the SQL ERP, the tracking lives in a SOAP service.", "Checked against the raw ERP row and the raw SOAP XML from the carrier system."],
  payroll: ["Payroll lives in a COBOL fixed-width file. The server parses the copybook so Claude gets clean numbers.", "Verified by slicing the raw 100-byte records by hand at the copybook offsets."],
  guardrail: ["What if the model, or a prompt injection, tries something destructive?", "The SQL guardrail parsed the statement and refused it. The table is untouched."],
  rbac: ["Same question with the analyst role. Analysts can see who works in Finance, but not what they are paid.", "The real figure exists in the mainframe file, and it never reached the model."],
};

function scenarioScene(s, index, count) {
  const steps = s.steps.filter((x) => x.kind === "tool");
  const thoughts = s.steps.filter((x) => x.kind === "text");
  const T_TYPE = 700, TYPE_DUR = 2200, T_CONN = T_TYPE + TYPE_DUR + 300;
  const STEP_GAP = steps.length > 4 ? 1500 : 2000;
  const T_TOOLS = T_CONN + 900;
  const T_ANSWER = T_TOOLS + steps.length * STEP_GAP + 400;
  const READ = clamp(s.final.answer.length * 5.5, 6500, 9500);
  const T_VERIFY = T_ANSWER + READ;
  const nFacts = s.facts.length;
  const T_FACTS = T_VERIFY + 2600;
  const T_STAMP = T_FACTS + nFacts * 450 + 400;
  const DUR = T_STAMP + 3800;
  const [cap1, cap2] = CAPTIONS[s.id] || [s.title, "Verified against the legacy source."];
  const toolCalls = s.server_log.filter((e) => e.method === "tools/call");
  const tools = (s.init.tools || []).filter((n) => n.startsWith("mcp__legacy-bridge__"));

  return {
    dur: DUR, tag: `SCENARIO ${index + 1}/${count}`,
    caption: cap1,
    captionAt: (t) => (t >= T_VERIFY ? cap2 : cap1),
    build() {
      const wrap = el("div", "");
      const top = el("div", "topbar", `<span class="num">${index + 1}/${count}</span><span class="ttl">${esc(s.title)}</span>
        <span class="badge role">role: ${esc(s.role)}</span><span class="badge sys">${esc(s.system)}</span>`);
      // terminal
      const term = el("div", "term", `<div class="chrome"><i></i><i></i><i></i><span>claude code · headless · MCP: legacy-bridge only</span></div>`);
      const body = el("div", "body");
      const scroll = el("div", "scroll");
      const cmd = el("div", "cmd");
      const conn = el("div", "conn", `● MCP server <b>legacy-bridge</b> connected <span class="muted">· ${tools.length} tools visible to role '${esc(s.role)}' · built-in tools disabled</span>`);
      scroll.append(cmd, conn);
      const stepNodes = steps.map((st) => {
        const n = el("div", "step");
        const name = st.name.replace("mcp__legacy-bridge__", "");
        n.innerHTML = `<div class="call"><span class="dot">⏺</span> <span class="srv">legacy-bridge</span> › <span class="tool">${esc(name)}</span><span class="args">(${esc(shortJson(st.input))})</span></div>
          <div class="res ${st.is_error ? "err" : ""}">${esc(previewResult(st.result, st.is_error))}</div>`;
        scroll.appendChild(n);
        return n;
      });
      const ans = el("div", "answer", `<div class="lbl">✻ Claude's answer</div>${markdown(s.final.answer)}`);
      scroll.appendChild(ans);
      highlight(ans, s.facts.filter((f) => f.found && !f.must_be_absent).map((f) => f.variants));
      body.appendChild(scroll);
      term.appendChild(body);

      // side panes
      const side = el("div", "side");
      const log = el("div", "pane log", `<div class="hd"><b>legacy-bridge server log</b><span>principal · tool · outcome</span></div>`);
      const logBd = el("div", "bd");
      const handshake = el("div", "ev", `<span class="m">initialize</span> <span class="ok">ok</span> · <span class="m">tools/list</span> <span class="ok">ok</span> · session <span class="who">${esc(s.user)}</span>`);
      logBd.appendChild(handshake);
      const logNodes = toolCalls.map((e) => {
        const cls = e.outcome === "ok" ? "ok" : "bad";
        const n = el("div", "ev", `<span class="who">${esc(e.principal)}</span> → <span class="m">${esc(e.tool)}</span> ${esc(shortJson(e.arguments || {}))}<br><span class="${cls}">${esc(e.outcome)}</span> · ${e.duration_ms} ms${e.error ? ` · <span class="bad">${esc(String(e.error).slice(0, 80))}</span>` : ""}`);
        logBd.appendChild(n);
        return n;
      });
      log.appendChild(logBd);

      const truth = el("div", "pane truth", `<div class="hd"><b style="color:var(--green)">Ground truth</b><span>queried directly, bypassing MCP</span></div>`);
      const tBd = el("div", "bd");
      const ph = el("div", "placeholder", "waiting for Claude's answer…");
      tBd.appendChild(ph);
      const evNodes = s.evidence.map((ev) => {
        const n = el("div", "");
        n.innerHTML = `<div class="ev-title">$ ${esc(ev.title)}</div><pre class="q">${esc(ev.query)}</pre><pre>${esc(ev.output)}</pre>`;
        tBd.appendChild(n);
        return n;
      });
      truth.appendChild(tBd);
      const factsBox = el("div", "facts");
      const factNodes = s.facts.map((f) => {
        const n = el("div", "fact" + (f.found ? "" : " miss"), `<span class="ck">${f.found ? "✓" : "✗"}</span><span>${esc(f.label)}${f.must_be_absent ? "" : " <span style='color:var(--muted)'>· found in answer</span>"}</span>`);
        factsBox.appendChild(n);
        return n;
      });
      truth.appendChild(factsBox);
      const stamp = el("div", "stamp", s.verified ? "✓ VERIFIED: Claude's answer matches the legacy source" : "✗ MISMATCH");
      truth.appendChild(stamp);
      side.append(log, truth);

      wrap.append(top, term, side);
      stage.appendChild(wrap);

      // layout-dependent values, computed once
      log.style.flex = "0 0 300px";
      truth.style.flex = "1 1 auto";
      // fit evidence text into the space the truth pane will have when the log collapses
      const preNodes = [...tBd.querySelectorAll("pre")];
      log.style.display = "none";
      ph.style.display = "none"; factsBox.style.display = ""; stamp.style.display = "";
      for (const p of preNodes) {
        let size = 17;
        p.style.fontSize = size + "px";
        while (p.scrollWidth > p.clientWidth + 1 && size > 12) { size -= 0.5; p.style.fontSize = size + "px"; }
        if (p.scrollWidth > p.clientWidth + 1) { p.style.whiteSpace = "pre-wrap"; p.style.wordBreak = "break-all"; }
        p.dataset.size = size;
      }
      let scale = 1;
      while (tBd.scrollHeight > tBd.clientHeight + 1 && scale > 0.55) {
        scale -= 0.03;
        preNodes.forEach((p) => (p.style.fontSize = p.dataset.size * scale + "px"));
      }
      log.style.display = "";
      const ansTop = () => ans.offsetTop;
      return { top, cmd, conn, stepNodes, ans, scroll, body, log, logNodes, handshake, truth, ph, evNodes, factsBox, factNodes, stamp, ansTop };
    },
    render(st, t) {
      show(st.top, t, 0);
      // typing the command
      const full = `claude -p "${s.question}"`;
      const typed = Math.floor(full.length * clamp((t - T_TYPE) / TYPE_DUR, 0, 1));
      const caret = t < T_CONN ? '<span class="caret"></span>' : "";
      st.cmd.innerHTML = `<span class="ps">$</span> ${esc(full.slice(0, typed))}${typed >= full.length ? ' <span class="flags">--mcp-config mcp.json --strict-mcp-config --tools ""</span>' : ""}${caret}`;
      show(st.conn, t, T_CONN);
      st.stepNodes.forEach((n, i) => show(n, t, T_TOOLS + i * STEP_GAP));
      show(st.ans, t, T_ANSWER, 500);
      // server log
      show(st.handshake, t, T_CONN);
      st.logNodes.forEach((n, i) => show(n, t, T_TOOLS + i * STEP_GAP + 250));
      // scroll the terminal: follow new steps, then read through the answer
      const viewH = st.body.clientHeight;
      const contentH = st.scroll.scrollHeight;
      let target = 0;
      const visibleBottom = (() => {
        let bottom = st.conn.offsetTop + st.conn.offsetHeight;
        st.stepNodes.forEach((n, i) => { if (t >= T_TOOLS + i * STEP_GAP) bottom = n.offsetTop + n.offsetHeight; });
        return bottom;
      })();
      if (t < T_ANSWER) target = Math.max(0, visibleBottom - viewH + 60);
      else {
        const startY = Math.max(0, Math.min(st.ansTop() - 30, contentH - viewH));
        const endY = Math.max(0, contentH - viewH);
        const prev = Math.max(0, visibleBottom - viewH + 60);
        const k = ease((t - T_ANSWER) / 900);
        const read = clamp((t - T_ANSWER - 1500) / (READ - 2500), 0, 1);
        target = prev + (startY - prev) * k + (endY - startY) * read;
      }
      st.scroll.style.transform = `translateY(${-Math.max(0, Math.min(target, Math.max(0, contentH - viewH)))}px)`;
      // verification phase
      const v = ease((t - T_VERIFY) / 700);
      st.log.style.flex = `0 0 ${300 * (1 - v)}px`;
      st.log.style.opacity = 1 - v;
      st.log.style.display = v >= 1 ? "none" : "";
      st.ph.style.display = t < T_VERIFY ? "" : "none";
      st.evNodes.forEach((n, i) => show(n, t, T_VERIFY + 500 + i * 900));
      st.factsBox.style.display = t >= T_FACTS ? "" : "none";
      st.factNodes.forEach((n, i) => show(n, t, T_FACTS + i * 450, 250, 6));
      show(st.stamp, t, T_STAMP, 400, 0);
      document.body.classList.toggle("verifying", t >= T_FACTS);
    },
  };
}

// ---------------------------------------------------------------- closing slides
function testsScene() {
  const st = D.stats;
  return slideScene(12000, "Built test-first. The official MCP SDK client is used in CI as an independent conformance check.", "QUALITY", (root) => {
    const k = el("div", "kicker", "Engineering quality");
    const h = el("div", "title-l", "Tested like production software");
    const grid = el("div", "stats");
    const items = [
      [st.tests, "automated tests (pytest), written before the code"],
      [st.coverage, "line + branch coverage"],
      ["2 DBs", "every ERP test runs on SQLite and on Postgres"],
      ["stdio + HTTP", "official MCP SDK client passes conformance tests on both transports"],
    ].map(([v, kk]) => { const n = el("div", "stat", `<div class="v">${v}</div><div class="k">${kk}</div>`); grid.appendChild(n); return n; });
    const more = el("div", "grid3");
    const cards = [
      ["SQL guardrail", "31 attack tests: stacked queries, comment smuggling, writable CTEs, SELECT INTO, PRAGMA, file-reading functions, system catalogs."],
      ["HTTP security", "401 without a key, 403 for foreign Origins and hijacked sessions, 404 for expired sessions, 413 for huge bodies."],
      ["CI/CD", "GitHub Actions: ruff lint + format, tests against a Postgres service container, docker compose smoke test."],
    ].map(([t, d]) => { const n = el("div", "card", `<h3>${t}</h3><p>${d}</p>`); more.appendChild(n); return n; });
    more.style.marginTop = "30px";
    root.append(k, h, grid, more);
    return { items: [[k, 0], [h, 200], ...items.map((n, i) => [n, 800 + i * 500]), ...cards.map((n, i) => [n, 3500 + i * 700])] };
  });
}

function whyScene() {
  return slideScene(17000, "Why not just use the official SDK? Usually you should. Here is the honest trade-off, measured.", "WHY FROM SCRATCH", (root) => {
    root.style.padding = "56px 70px";
    const k = el("div", "kicker", "Why build the protocol layer from scratch?");
    const grid = el("div", "twocol");
    Object.assign(grid.style, { marginTop: "90px", gridTemplateColumns: "760px 1fr", alignItems: "center", gap: "50px" });
    const left = el("div", "");
    const pro = el("div", "pc pro", `<h3>Pros</h3><ul>
      <li>I understand MCP at the wire level, so I can debug any client</li>
      <li>12 vs 25 dependencies: smaller supply-chain review (banks, healthcare)</li>
      <li>Full control over auth, RBAC and transport hooks</li>
      <li>~730 lines of protocol code, auditable in an afternoon</li>
      <li>Measured: 2x faster cold start, ~35% less memory</li></ul>`);
    const con = el("div", "pc con", `<h3>Cons</h3><ul>
      <li>I must track spec changes myself (2026 stateless era not yet supported)</li>
      <li>No sampling, elicitation or OAuth 2.1 flows out of the box</li>
      <li>More code to own and test</li>
      <li>Verdict: the SDK is the right default for most teams</li></ul>`);
    con.style.marginTop = "26px";
    left.append(pro, con);
    const img = el("img", "benchimg");
    img.src = D.bench_image;
    grid.append(left, img);
    root.append(k, grid);
    return { items: [[k, 0], [pro, 600], [img, 1800], [con, 6000]] };
  });
}

function outroScene() {
  return slideScene(9000, "Code, docs, business use cases, transcripts and benchmarks are on GitHub.", "THANKS", (root) => {
    root.style.paddingTop = "220px";
    const k = el("div", "kicker", "Open source · MIT");
    const h = el("div", "title-xl", "github.com/Riz695/legacy-bridge-mcp");
    h.style.fontSize = "76px";
    const p = el("div", "lead", "Every answer in this video came from a real Claude Code session, and every number was checked against the raw legacy data.");
    const chips = el("div", "chips");
    ["Python 3.12", "MCP 2025-11-25", "JSON-RPC 2.0", "Starlette", "SQLAlchemy", "sqlglot", "Docker", "GitHub Actions"].forEach((c) => chips.appendChild(el("span", "chip", c)));
    root.append(k, h, p, chips);
    return { items: [[k, 0], [h, 300], [p, 1200], [chips, 2200]] };
  });
}

// ---------------------------------------------------------------- timeline
const scenes = [titleScene(), problemScene(), archScene(), proofScene()];
D.scenarios.forEach((s, i) => scenes.push(scenarioScene(s, i, D.scenarios.length)));
scenes.push(testsScene(), whyScene(), outroScene());

const starts = [];
let acc = 0;
for (const sc of scenes) { starts.push(acc); acc += sc.dur; }
window.TOTAL = acc;
window.SCENE_STARTS = scenes.map((sc, i) => ({ start: starts[i], dur: sc.dur, tag: sc.tag }));

let current = -1, state = null;
window.renderAt = function (ms) {
  ms = clamp(ms, 0, window.TOTAL - 1);
  let i = starts.length - 1;
  while (i > 0 && starts[i] > ms) i--;
  const sc = scenes[i];
  if (i !== current) {
    stage.innerHTML = "";
    document.body.classList.remove("verifying");
    state = sc.build();
    current = i;
  }
  const t = ms - starts[i];
  sc.render(state, t);
  // scene cross-fade from/to black
  const fadeIn = clamp(t / 350, 0, 1), fadeOut = clamp((sc.dur - t) / 350, 0, 1);
  stage.style.opacity = Math.min(fadeIn, fadeOut);
  captionText.textContent = sc.captionAt ? sc.captionAt(t) : sc.caption;
  captionTag.textContent = sc.tag;
  progress.style.width = `${(ms / window.TOTAL) * 100}%`;
};
window.renderAt(0);
