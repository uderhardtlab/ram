const PROMPTS = __PROMPTS__;
const CLAUDE_MODELS = __CLAUDE_MODELS__;
const ICON_SVG = __ICON_SVG__;
const TIMEOUT_MS = 900000;
const RULES_VERIFY = `Verification (required):
- Before you put a claim with a citation in your answer, open its source with a search or fetch tool in this session. Confirm that the source states the claim. A database record with the abstract counts only for a claim that the abstract states.
- Check each number, each unit, and each named method against the text of the source.
- Check each reference: authors, year, journal, and DOI or PMID must agree with the record that you opened.
- Do not cite from memory. A claim that you did not verify in this session must not be in the main text.
- Put each claim that matters but that you could not verify in a last section "## Not verified", with the reason: no tool, no access, or source not found.
- If you have no working search tool, say so in your first line.`;
const P_AUDIT = `You are {me}. Audit the draft joint answer below. {other} audits it independently.
Open each cited source with a search or fetch tool now. Do not use your memory as evidence.
For each claim, check: (1) the publication exists, (2) authors, year, journal and DOI or PMID are correct, (3) the source states the claim, with the same numbers and units.
If you cannot open a source, the verdict is "not checked". Do not give "confirmed" without the opened source.

# Question
{question}

# Draft joint answer
{draft}

# Task
Reply with exactly these sections:

## Audit table
A Markdown table with one row for each factual claim. Columns: Claim | Citation | Verdict | Evidence.
Verdict is one of: confirmed, wrong, not supported, not checked.
Evidence states what the source says and where, or why you could not check.

## Corrections
Each change that the final answer needs. Write "None" if there are none.`;
const P_FINAL = `You are {me}. Write the final joint answer from the draft and the two independent audits below.
Rules:
- Keep a claim in the main text only if at least one audit gives "confirmed" and no audit gives "wrong" or "not supported".
- Correct each error that an audit found. Use the value that the source states.
- Move each claim that has only "not checked" verdicts to the section "Not verified", with the reason.
- Remove each claim with a "wrong" or "not supported" verdict that you cannot correct from the audit evidence.
- Remove each reference that no remaining claim uses. Do not add a claim or a reference that is not in the draft or in an audit.

# Question
{question}

# Draft joint answer
{draft}

# Audit by Claude
{auditC}

# Audit by Gemini
{auditG}

# Task
Reply with exactly these sections:

## Joint answer
The verified answer.

## Not verified
Each claim that no audit could check, with the reason. Write "None" if there are none.

## Open disagreements
Each unresolved point, with the position of each model. Include each point where the two audits give different verdicts. Write "None" if there are none.

## Confidence
Low, medium, or high, with one sentence of justification.`;
const OUT_DIR = "~/Documents/RAM transcripts";
const WIN = { width: 1240, height: 900, minWidth: 720, minHeight: 560 };

const $ = id => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const SETTINGS_DIR = "~/.config/ram", SETTINGS_FILE = SETTINGS_DIR + "/settings.json";
const RULES_ACADEMIC = `Sources: use only peer-reviewed academic publications. A preprint is permitted only if you label it "preprint". Do not use websites, news, blogs, vendor pages, or encyclopedias as sources. If no academic publication supports a point, say so.`;
const RULES_STRICT = `Citation policy (strict):
- Put a citation directly after each factual claim, as [1], [2].
- End your reply with a section "## References": a numbered list with authors, year, title, journal, and DOI or PMID. If the task gives fixed sections, put "## References" after them and before any final verdict line.
- Cite a publication only if you found it with a search tool in this session, or if you are certain that it exists and that it supports the claim.
- Never invent or guess a reference, a DOI, or a PMID. An absent citation is better than a wrong citation.
- Mark each claim that has no verified source with [no source].
- When you read the answer of the other model, check its citations. Report each citation that you cannot verify or that does not support its claim.`;
const fmt = (tpl, v) => tpl.replace(/\{(\w+)\}/g, (m, k) => k in v ? v[k] : m);
const ANSI = /\x1b\[[0-9;?]*[A-Za-z]/g;
const VERDICT = /^\s*OBJECTIONS:\s*(NONE|REMAIN)\s*$/gim;
const MODEL_OK = /^[\w.\[\]()][\w.\-\[\]():\/ ]{0,79}$/;

/* ---------- small Markdown renderer (escapes all HTML first) ---------- */
function esc(s){ return s.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;"); }
function inline(s){
  s = s.replace(/\\([\\`*_{}\[\]()#+\-.!|~<>$&])/g, (m, c) => `\u0001${c.charCodeAt(0)}\u0002`);
  return esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*\w])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>")
    .replace(/\[(\d{1,3}(?:\s*[,–-]\s*\d{1,3})*)\]/g, '<span class="cite">[$1]</span>')
    .replace(/\[no source\]/gi, '<span class="nosource">no source</span>')
    .replace(/\u0001(\d+)\u0002/g, (m, n) => esc(String.fromCharCode(+n)));
}
/* Math: take TeX out before the Markdown step, put it back for MathJax after it. */
function protectMath(src, bank){
  const put = (tex, display) => { bank.push({ tex, display }); return `@@M${bank.length - 1}@@`; };
  return src.split(/(```[\s\S]*?```|`[^`\n]+`)/).map((part, i) => i % 2 ? part : part
    .replace(/\$\$([\s\S]+?)\$\$/g, (m, t) => put(t, true))
    .replace(/\\\[([\s\S]+?)\\\]/g, (m, t) => put(t, true))
    .replace(/\\\(([\s\S]+?)\\\)/g, (m, t) => put(t, false))
    .replace(/(^|[^\\$\w])\$(?=\S)([^$\n]*?[^\s\\$])\$(?![\d$])/g, (m, pre, t) => pre + put(t, false))
  ).join("");
}
function md(src){
  const bank = [];
  return mdCore(protectMath(src, bank)).replace(/@@M(\d+)@@/g, (m, i) => {
    const b = bank[+i]; if (!b) return m;
    return b.display ? `<span class="math">\\[${esc(b.tex)}\\]</span>` : `<span class="math">\\(${esc(b.tex)}\\)</span>`;
  });
}
/* Group the joint answer into one block per "## " section, so each block can have its own style. */
function sectionize(body){
  const nodes = [...body.childNodes]; let sec = null;
  for (const n of nodes){
    if (n.nodeName === "H4" || !sec){
      sec = document.createElement("section");
      const name = n.nodeName === "H4" ? n.textContent.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") : "joint-answer";
      sec.className = "sec sec-" + name;
      body.insertBefore(sec, n);
    }
    sec.append(n);
  }
  const open = body.querySelector(".sec-open-disagreements");
  if (open && !/^(open disagreements)?\s*none\.?\s*$/i.test(open.textContent.trim())) open.classList.add("has-items");
  const nv = body.querySelector(".sec-not-verified");
  if (nv && !/^(not verified)?\s*none\.?\s*$/i.test(nv.textContent.trim())) nv.classList.add("has-items");
}
const mathQueue = [];
function typeset(node){
  if (window.MathJax && window.MathJax.typesetPromise) window.MathJax.typesetPromise([node]).catch(() => {});
  else mathQueue.push(node);
}
window.__ramMathReady = () => { while (mathQueue.length) typeset(mathQueue.shift()); };
/* Lists: nested levels by indentation, blank lines between items, and the start number of the source. */
const ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
function parseList(L, i){
  const m0 = L[i].match(ITEM), ind = m0[1].length, ol = /\d/.test(m0[2]), tag = ol ? "ol" : "ul";
  const first = parseInt(m0[2], 10);
  let html = ol && first !== 1 ? `<ol start="${first}">` : `<${tag}>`, open = false;
  while (i < L.length){
    const s = L[i], m = s.match(ITEM);
    if (m){
      const d = m[1].length;
      if (d > ind + 1){ if (!open){ html += "<li>"; open = true; } const [h, j] = parseList(L, i); html += h; i = j; continue; }
      if (d < ind || /\d/.test(m[2]) !== ol) break;
      if (open) html += "</li>";
      html += "<li>" + inline(m[3]); open = true; i++; continue;
    }
    if (!s.trim()){
      let j = i; while (j < L.length && !L[j].trim()) j++;
      if (j >= L.length) break;
      const n = L[j].match(ITEM), dn = L[j].match(/^\s*/)[0].length;
      const goesOn = n ? (n[1].length > ind + 1 || (n[1].length >= ind && /\d/.test(n[2]) === ol)) : dn > ind;
      if (!goesOn) break;
      if (!n && open) html += "<br>";
      i = j; continue;
    }
    if (/^\s*```/.test(s) || /^#{1,6}\s/.test(s) || /^\s*\|.*\|\s*$/.test(s)) break;
    html += " " + inline(s.trim()); i++;
  }
  return [html + (open ? "</li>" : "") + `</${tag}>`, i];
}
function mdCore(src){
  const L = src.replace(/\r/g,"").split("\n"); let out = "", i = 0;
  const isUl = s => /^\s*[-*+]\s+/.test(s), isOl = s => /^\s*\d+[.)]\s+/.test(s);
  const isRow = s => /^\s*\|.*\|\s*$/.test(s), isSep = s => /^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(s) && s.includes("-");
  const cells = s => s.trim().replace(/^\||\|$/g,"").split("|").map(c => inline(c.trim()));
  while (i < L.length){
    const s = L[i];
    if (/^\s*```/.test(s)){ let b = []; i++; while (i < L.length && !/^\s*```/.test(L[i])) b.push(L[i++]); i++; out += "<pre><code>"+esc(b.join("\n"))+"</code></pre>"; continue; }
    const h = s.match(/^(#{1,6})\s+(.*)$/);
    if (h){ const n = Math.min(5, h[1].length + 2); out += `<h${n}>${inline(h[2])}</h${n}>`; i++; continue; }
    if (isRow(s) && i+1 < L.length && isSep(L[i+1])){
      out += "<table><thead><tr>"+cells(s).map(c=>`<th>${c}</th>`).join("")+"</tr></thead><tbody>"; i += 2;
      while (i < L.length && isRow(L[i])) out += "<tr>"+cells(L[i++]).map(c=>`<td>${c}</td>`).join("")+"</tr>";
      out += "</tbody></table>"; continue;
    }
    if (isUl(s) || isOl(s)){ const [h, j] = parseList(L, i); out += h; i = j; continue; }
    if (!s.trim()){ i++; continue; }
    let p = [];
    while (i < L.length && L[i].trim() && !/^\s*```/.test(L[i]) && !/^#{1,6}\s/.test(L[i]) && !isUl(L[i]) && !isOl(L[i]) && !(isRow(L[i]) && i+1 < L.length && isSep(L[i+1]))) p.push(L[i++]);
    out += "<p>"+inline(p.join(" "))+"</p>";
  }
  return out;
}

/* ---------- desktop bridge: run the two command-line tools ---------- */
let desktop = null, ready = false, stopFlag = false, running = false;
const ENV = { claude: "claude", agy: "agy", path: null, cwd: undefined, unset: [] };
const live = new Set();

function run(program, args, opts = {}){
  return new Promise((resolve, reject) => {
    // Remove the Claude desktop app's own CLAUDE*/ANTHROPIC* variables, so the tools run as they do in the Terminal.
    const pre = [...ENV.unset.flatMap(n => ["-u", n]), ...(ENV.path ? ["PATH=" + ENV.path] : [])];
    const [cmd, argv] = pre.length ? ["/usr/bin/env", [...pre, program, ...args]] : [program, args];
    let out = "", err = "", settled = false, timedOut = false, exitCode = null;
    const child = desktop.childProcess.spawn(cmd, argv, ENV.cwd ? { cwd: ENV.cwd } : {});
    live.add(child);
    const timer = setTimeout(() => { timedOut = true; child.kill("SIGKILL").catch(() => {}); }, opts.timeout || TIMEOUT_MS);
    const done = (fn, v) => { if (settled) return; settled = true; clearTimeout(timer); live.delete(child); fn(v); };
    child.stdout.on("data", c => { out += c; if (opts.onData) opts.onData(c); });
    child.stderr.on("data", c => { err += c; });
    child.on("error", e => done(reject, e));
    child.on("exit", code => { exitCode = code; setTimeout(() => done(resolve, { code: exitCode, out, err, timedOut }), 250); });
    child.on("close", code => done(resolve, { code: code ?? exitCode, out, err, timedOut }));
    if (opts.stdin != null) child.stdin.write(opts.stdin).then(() => child.stdin.end()).catch(() => {});
    else child.stdin.end().catch(() => {});
  });
}
function stopAll(){ stopFlag = true; for (const c of live) c.kill("SIGKILL").catch(() => {}); }

async function prepare(){
  // An app does not read the shell profile. Ask the login shell once for the tool paths.
  const platform = await desktop.os.platform().catch(() => "");
  if (platform !== "win32"){
    try {
      const r = await desktop.childProcess.exec(
        `echo __ENV__; /usr/bin/env; echo __END__; /bin/zsh -lic 'echo __RAM__; command -v claude; echo __S__; command -v agy; echo __S__; echo "$PATH"'`, { timeout: 20000 });
      const inherited = (r.stdout.split("__ENV__")[1] || "").split("__END__")[0];
      ENV.unset = [...new Set([...inherited.matchAll(/^((?:CLAUDE|ANTHROPIC)[A-Z0-9_]*)=/gm)].map(m => m[1]))];
      const parts = (r.stdout.split("__RAM__")[1] || "").split("__S__").map(s => s.replace(ANSI, "").trim().split("\n").pop().trim());
      if (parts.length === 3){
        if (parts[0].startsWith("/")) ENV.claude = parts[0];
        if (parts[1].startsWith("/")) ENV.agy = parts[1];
        if (parts[2].includes("/")) ENV.path = parts[2];
      }
    } catch (e) { /* fall back to the plain command names */ }
  }
  try {
    const tmp = await desktop.os.tmpdir();
    ENV.cwd = tmp.replace(/[\/\\]$/, "") + "/ram_work";
    await desktop.fs.mkdir(ENV.cwd, { recursive: true });
  } catch (e) { ENV.cwd = undefined; }
  await loadDefaults();
  ready = true;
  $("start").disabled = false; $("save").disabled = false;
  loadConnectors();
  await loadGeminiModels();
}

/* ---------- model pickers ---------- */
let defaults = {};
function fill(select, items, custom){
  const before = pick(select, custom);
  select.innerHTML = "";
  for (const m of items) select.add(new Option(m.label, m.value));
  select.add(new Option("Other model name", "__custom__"));
  select.onchange = () => { custom.hidden = select.value !== "__custom__"; };
  setModel(select, custom, before);
}
function setModel(select, custom, value){
  if (typeof value !== "string") value = "";
  if ([...select.options].some(o => o.value === value && value !== "__custom__")) select.value = value;
  else { select.value = "__custom__"; custom.value = value; }
  custom.hidden = select.value !== "__custom__";
}
function applyDefaults(){
  const d = defaults;
  if ("claudeModel" in d) setModel($("claudeModel"), $("claudeCustom"), d.claudeModel);
  if ("geminiModel" in d) setModel($("geminiModel"), $("geminiCustom"), d.geminiModel);
  if (["0","1","2","3","4"].includes(String(d.rounds))) $("rounds").value = String(d.rounds);
  if (d.synthesizer === "claude" || d.synthesizer === "gemini") $("synth").value = d.synthesizer;
  $("academic").checked = d.academic === true; $("strict").checked = d.strict === true; $("verify").checked = d.verify === true;
  $("tools").value = Array.isArray(d.tools) ? d.tools.filter(t => typeof t === "string").join(", ") : DEFAULT_TOOLS;
}
async function loadDefaults(){
  try { const d = JSON.parse(await desktop.fs.readFile(SETTINGS_FILE, "utf8")); defaults = d && typeof d === "object" ? d : {}; }
  catch (e) { defaults = {}; }
  applyDefaults();
}
function current(){
  return {
    claudeModel: pick($("claudeModel"), $("claudeCustom")), geminiModel: pick($("geminiModel"), $("geminiCustom")),
    rounds: +$("rounds").value, synthesizer: $("synth").value,
    academic: $("academic").checked, strict: $("strict").checked, verify: $("verify").checked,
    tools: parseTools($("tools").value),
  };
}
async function saveDefaults(){
  const note = $("saved");
  try {
    await desktop.fs.mkdir(SETTINGS_DIR, { recursive: true });
    defaults = current();
    await desktop.fs.writeFile(SETTINGS_FILE, JSON.stringify(defaults, null, 2), "utf8");
    note.textContent = "Saved as default";
  } catch (e) { note.textContent = "Not saved: " + String(e.message || e); }
  setTimeout(() => { note.textContent = ""; }, 4000);
}
function pick(select, custom){ return select.value === "__custom__" ? custom.value.trim() : select.value; }

async function loadGeminiModels(){
  const models = [], seen = new Set(); let problem = "";
  try {
    const r = await run(ENV.agy, ["models"], { timeout: 30000 });
    for (const raw of r.out.replace(ANSI, "").split("\n")){
      const line = raw.trim().replace(/^[*>\-•\s]+/, "").trim();
      if (!line || line.endsWith(":") || line.length > 80) continue;
      const m = line.match(/\b[a-z][a-z0-9.]*(?:-[a-z0-9.]+)+\b/);
      const value = m ? m[0] : line;
      if (seen.has(value) || !MODEL_OK.test(value)) continue;
      seen.add(value); models.push({ value, label: line });
    }
    if (!models.length) problem = "empty";
  } catch (e) { problem = String(e.message || e); }
  models.sort((a, b) => (a.label.toLowerCase().includes("gemini") ? 0 : 1) - (b.label.toLowerCase().includes("gemini") ? 0 : 1));
  fill($("geminiModel"), [{ value: "", label: "Antigravity default" }, ...models], $("geminiCustom"));
  $("geminiHint").textContent = problem
    ? "The model list is not available. Run agy models in the Terminal and enter a name."
    : "The list comes from agy models. Select a Gemini model.";
}

/* ---------- discussion view ---------- */
const stage = $("stage"); let turns = {}, phases = {}, ticker = null;

function turnCard(who, cls){
  const card = el("article", cls + " " + who);
  const head = el("header"); head.append(el("span","who",who), el("span","model"), el("span","state"));
  const body = el("div","body raw");
  card.append(head, body);
  return {card, body, model: head.children[1], state: head.children[2], t0: 0, live: false, text: ""};
}
function onPhase(ev){
  const sec = el("section","phase"); const head = el("header");
  head.append(el("h2",null,ev.title)); if (ev.note) head.append(el("span","note",ev.note));
  sec.append(head);
  if (ev.kind === "joint"){
    const t = turnCard(ev.solo, "joint"); t.card.prepend(el("div","bar"));
    turns[ev.phase+"/"+ev.solo] = t; sec.append(t.card);
    const r = turnCard(ev.reviewer, "turn review"); r.card.hidden = true;
    turns[ev.reviewPhase+"/"+ev.reviewer] = r; sec.append(r.card);
  } else if (ev.kind === "solo"){
    const t = turnCard(ev.solo, "turn"); turns[ev.phase+"/"+ev.solo] = t; sec.append(t.card);
  } else {
    const lanes = el("div","lanes");
    for (const who of ["Claude","Gemini"]){ const t = turnCard(who,"turn"); t.state.textContent = "waiting"; turns[ev.phase+"/"+who] = t; lanes.append(t.card); }
    sec.append(lanes);
  }
  phases[ev.phase] = sec; stage.append(sec);
  sec.scrollIntoView({behavior: matchMedia("(prefers-reduced-motion:reduce)").matches ? "auto" : "smooth", block:"start"});
}
function tick(){
  for (const t of Object.values(turns)) if (t.live) t.state.textContent = "writing, " + Math.round((Date.now()-t.t0)/1000) + " s";
}
function handle(ev){
  const t = turns[ev.phase+"/"+ev.who];
  if (ev.type === "phase") onPhase(ev);
  else if (ev.type === "start" && t){ t.card.hidden = false; t.model.textContent = ev.model; t.t0 = Date.now(); t.live = true; t.state.classList.add("live"); tick(); }
  else if (ev.type === "delta" && t){ t.text += ev.text; t.body.textContent = t.text; }
  else if (ev.type === "done" && t){
    t.live = false; t.state.classList.remove("live"); t.state.textContent = ev.secs + " s";
    t.body.classList.remove("raw"); t.body.innerHTML = md(ev.text.replace(VERDICT, "").trim());
    if (/-joint$/.test(ev.phase)) sectionize(t.body);
    typeset(t.body);
  }
  else if (ev.type === "denied" && t){
    const box = el("div", "denied");
    box.append(el("p", null, "Claude Code refused these tools in this reply:"));
    for (const tool of ev.tools.slice(0, 12)){
      const row = el("div", "row"); row.append(el("code", null, tool));
      const rule = tool.startsWith("mcp__") && tool.lastIndexOf("__") > 5 ? tool.slice(0, tool.lastIndexOf("__")) : null;
      if (rule){
        const b = el("button", "addtool", "Permit this connector"); b.type = "button";
        b.onclick = () => {
          const cur = parseTools($("tools").value);
          if (!cur.includes(rule)) $("tools").value = [...cur, rule].join(", ");
          b.textContent = "Added. Press Save as default to keep it."; b.disabled = true;
        };
        row.append(b);
      }
      box.append(row);
    }
    t.card.append(box);
  }
  else if (ev.type === "verdict"){
    const head = phases[ev.phase].querySelector("header");
    for (const who of ["Claude","Gemini"]){
      const none = ev[who] === "NONE";
      head.append(el("span","chip " + (none ? "ok" : "open"), who + (none ? ": no objections" : ": objections remain")));
    }
  }
  else if (ev.type === "refs"){
    const box = el("div", "refs"); box.append(el("h3", null, "References of the joint answer"));
    if (!ev.items.length) box.append(el("p", null, "The joint answer contains no DOI. RAM could not check the references."));
    else {
      const bad = ev.items.filter(r => r.state === "not found").length;
      box.append(el("p", null, `${ev.items.length} DOI found in the text, ${bad} not registered.`));
      const ul = el("ul"), rows = [];
      for (const r of ev.items){
        const li = el("li"), lib = el("span", "lib");
        li.append(el("span", "chip " + (r.state === "exists" ? "ok" : "open"), r.state), el("span", "doi", r.doi), lib);
        if (r.state !== "not found"){
          const one = el("button", "addtool", "Add to Paperpile"); one.type = "button";
          one.onclick = () => addToPaperpile([{ doi: r.doi, lib, btn: one }], note);
          li.append(one); rows.push({ doi: r.doi, lib, btn: one });
        }
        ul.append(li);
      }
      box.append(ul);
      const bar = el("div", "refactions"), note = el("span", "libnote");
      note.setAttribute("role", "status");
      if (rows.length){
        const all = el("button", "btn small", "Add all to Paperpile"); all.type = "button";
        all.onclick = () => addToPaperpile(rows.filter(x => !x.btn.disabled), note);
        const bib = el("button", "btn ghost small", "Save all as BibTeX file"); bib.type = "button";
        bib.onclick = () => saveBibtex(rows.map(x => x.doi), note);
        bar.append(all, bib);
      }
      bar.append(note); box.append(bar);
    }
    box.append(el("p", "small", "The check confirms only that a DOI exists. It does not confirm that the publication supports the claim. References without a DOI are not in this list."));
    phases[ev.phase].append(box);
  }
  else if (ev.type === "result"){
    const box = el("div","outcome");
    box.append(el("span","chip " + (ev.converged ? "ok":"open"), ev.converged ? "The models agreed before the round limit" : "The round limit ended the discussion"));
    box.append(el("span","chip " + (ev.approved ? "ok":"open"), ev.reviewer + (ev.approved ? " approved the joint answer" : " objects to the joint answer")));
    const copy = el("button", null, "Copy transcript"); copy.type = "button";
    copy.onclick = () => navigator.clipboard.writeText(ev.transcript).then(() => { copy.textContent = "Copied"; }, () => { copy.textContent = "Copy did not work"; });
    box.append(copy);
    if (ev.path){
      const show = el("button", null, "Show transcript file"); show.type = "button";
      show.onclick = () => desktop.shell.showItemInFolder(ev.path).catch(() => {});
      box.append(show, el("span","path","Saved as " + ev.path));
    } else box.append(el("span","path","The transcript file was not saved: " + ev.saveError));
    phases[ev.phase].append(box);
  }
  else if (ev.type === "error"){
    for (const t of Object.values(turns)) if (t.live || t.state.textContent === "waiting"){ t.live = false; t.state.classList.remove("live"); t.state.textContent = "no reply"; }
    stage.append(el("div","error",ev.message));
  }
}
function busy(on){
  running = on; $("start").disabled = on || !ready; $("stop").hidden = !on; document.body.classList.toggle("running", on);
  clearInterval(ticker); if (on) ticker = setInterval(tick, 1000);
}

/* ---------- the discussion protocol ---------- */
class Stopped extends Error {}

/* Paperpile: Claude Code adds the DOIs through the Paperpile connector. The BibTeX file is the route without a connector. */
let libBusy = false;
async function addToPaperpile(rows, note){
  if (libBusy || running || !rows.length) return;
  const rules = parseTools($("tools").value).filter(t => /paperpile/i.test(t) && TOOL_OK.test(t));
  if (!rules.length){ note.textContent = "No Paperpile connector is in the field \"Tools that Claude may use\". Add it there, or save a BibTeX file."; return; }
  libBusy = true; note.textContent = "Claude adds the references to Paperpile.";
  for (const r of rows){ r.btn.disabled = true; r.lib.textContent = "in progress"; }
  const prompt = `Add the publications with these DOIs to my Paperpile library. Use only the Paperpile tools.
Rules: Do not add a publication that is already in the library. Do not change and do not delete an existing entry. Do not add other publications.

DOIs:
${rows.map(r => r.doi).join("\n")}

Reply with exactly one line for each DOI, in this form:
<doi> | ADDED
<doi> | ALREADY
<doi> | FAILED: <short reason>
If the Paperpile tools cannot add a publication to the library, reply with the single line NO_ADD_TOOL.`;
  let text = "", problem = "";
  try {
    const r = await run(ENV.claude, ["-p", "--output-format", "json", "--allowedTools", rules.join(",")], { stdin: prompt, timeout: 300000 });
    text = r.out.replace(ANSI, "").trim();
    try { const j = JSON.parse(text); if (j && j.type === "result"){ if (j.is_error) problem = String(j.result || "error"); text = String(j.result || ""); } } catch (e) {}
    if (r.timedOut) problem = "no reply within 300 s";
    else if (r.code !== 0 && !text) problem = r.err.replace(ANSI, "").trim().slice(-300) || "exit code " + r.code;
  } catch (e) { problem = String(e.message || e); }
  const noTool = /NO_ADD_TOOL/.test(text);
  let added = 0;
  for (const r of rows){
    const line = text.split("\n").find(l => l.toLowerCase().includes(r.doi.toLowerCase())) || "";
    const m = line.match(/\|\s*(ADDED|ALREADY|FAILED)(?::\s*(.*))?/i), st = m ? m[1].toUpperCase() : "";
    if (st === "ADDED"){ r.lib.textContent = "added to Paperpile"; added++; }
    else if (st === "ALREADY"){ r.lib.textContent = "already in Paperpile"; }
    else { r.lib.textContent = noTool ? "" : "not added" + (m && m[2] ? ": " + m[2].slice(0, 80) : ""); r.btn.disabled = false; }
  }
  note.textContent = problem ? "Paperpile step failed: " + problem.slice(0, 200)
    : noTool ? "The Paperpile connector has no tool that adds a publication. Use the BibTeX file and import it in Paperpile."
    : `${added} of ${rows.length} added to Paperpile.`;
  libBusy = false;
}
async function saveBibtex(dois, note){
  if (libBusy) return;
  libBusy = true; note.textContent = "RAM gets the reference data from doi.org.";
  const curl = ENV.path ? "/usr/bin/curl" : "curl", entries = [], missing = [];
  for (let i = 0; i < dois.length; i += 5){
    await Promise.all(dois.slice(i, i + 5).map(async doi => {
      try {
        const r = await run(curl, ["-s", "-L", "--max-time", "20", "-H", "Accept: application/x-bibtex; charset=utf-8", "https://doi.org/" + encodeURI(doi)], { timeout: 25000 });
        const t = r.out.trim();
        if (t.startsWith("@")) entries.push(t); else missing.push(doi);
      } catch (e) { missing.push(doi); }
    }));
  }
  try {
    if (!entries.length) throw new Error("doi.org gave no reference data");
    await desktop.fs.mkdir(OUT_DIR, { recursive: true });
    const path = `${OUT_DIR}/ram_references_${stamp()}.bib`;
    await desktop.fs.writeFile(path, entries.join("\n\n") + "\n", "utf8");
    note.textContent = `Saved ${entries.length} of ${dois.length} references as ${path}.` + (missing.length ? ` No data for: ${missing.join(", ")}.` : "");
    desktop.shell.showItemInFolder(path).catch(() => {});
  } catch (e) { note.textContent = "BibTeX file not saved: " + String(e.message || e); }
  libBusy = false;
}
let claudeTools = [];
const DEFAULT_TOOLS = "WebSearch, WebFetch";
const TOOL_OK = /^[A-Za-z][\w.\-*]*$/;
const parseTools = text => text.split(",").map(t => t.trim()).filter(Boolean);

async function loadConnectors(){
  // `claude mcp list` prints one line per connector: "<name>: <address> - Connected"
  const box = $("connectors");
  try {
    const r = await run(ENV.claude, ["mcp", "list"], { timeout: 60000 });
    const names = [];
    for (const raw of r.out.replace(ANSI, "").split("\n")){
      const m = raw.match(/^\s*(.+?):\s+\S.*\s-\s.*Connected/i);
      if (m && !/not connected|failed/i.test(raw)) names.push(m[1].trim());
    }
    box.textContent = "";
    for (const name of names.slice(0, 24)){
      const rule = "mcp__" + name.replace(/[^A-Za-z0-9_-]/g, "_");
      const b = el("button", "addtool", "Add " + name); b.type = "button";
      b.onclick = () => { const cur = parseTools($("tools").value); if (!cur.includes(rule)) $("tools").value = [...cur, rule].join(", "); };
      box.append(b);
    }
  } catch (e) { box.textContent = ""; }
}

async function checkDois(text){
  const found = (text.match(/\b10\.\d{4,9}\/[^\s"<>\]},;]+/g) || []).map(d => d.replace(/[.)*_]+$/, ""));
  const dois = [...new Set(found)].slice(0, 30), items = [];
  const curl = ENV.path ? "/usr/bin/curl" : "curl";
  for (let i = 0; i < dois.length; i += 5){
    items.push(...await Promise.all(dois.slice(i, i + 5).map(async doi => {
      try {
        const r = await run(curl, ["-s", "-o", "/dev/null", "-w", "%{http_code}", "--max-time", "15", "https://doi.org/api/handles/" + encodeURI(doi)], { timeout: 20000 });
        const code = r.out.trim();
        return { doi, state: code === "200" ? "exists" : code === "404" ? "not found" : "not checked" };
      } catch (e) { return { doi, state: "not checked" }; }
    })));
    if (stopFlag) throw new Stopped();
  }
  return items;
}

async function callModel(who, phase, model, prompt){
  handle({ type: "start", phase, who, model: model || "default" });
  const t0 = Date.now(), flag = model ? ["--model", model] : [];
  // In print mode Claude Code refuses each tool that is not listed here: no person can confirm it.
  if (who === "Claude" && claudeTools.length) flag.push("--allowedTools", claudeTools.join(","));
  const onData = text => handle({ type: "delta", phase, who, text });
  let r;
  try {
    r = who === "Claude"
      ? await run(ENV.claude, ["-p", "--output-format", "json", ...flag], { stdin: prompt })
      : await run(ENV.agy, ["-p", prompt, ...flag], { onData });
  } catch (e) {
    if (stopFlag) throw new Stopped();
    const msg = String(e.message || e);
    if (msg.startsWith("ENOENT")) throw new Error(`${who}: the command ${who === "Claude" ? "claude" : "agy"} was not found. Install it, then open RAM again.`);
    throw new Error(`${who}: ${msg}`);
  }
  if (stopFlag) throw new Stopped();
  if (r.timedOut) throw new Error(`${who} gave no complete reply within ${TIMEOUT_MS / 1000} s.`);
  let out = r.out.replace(ANSI, "").trim(), denied = [];
  if (who === "Claude"){
    // The JSON result of Claude Code names each tool that it refused. Plain text is the fallback.
    try {
      const j = JSON.parse(out);
      if (j && j.type === "result"){
        denied = [...new Set((j.permission_denials || []).map(d => d && d.tool_name).filter(t => typeof t === "string"))];
        if (j.is_error) throw new Error(`Claude failed: ${String(j.result || j.subtype || "unknown error").slice(-1500)}`);
        out = String(j.result || "").trim();
      }
    } catch (e) { if (!(e instanceof SyntaxError)) throw e; }
  }
  if (denied.length) handle({ type: "denied", phase, who, tools: denied });
  if (r.code !== 0 || !out){
    const detail = r.err.replace(ANSI, "").trim().slice(-1500) || out.slice(-1500) || "no output";
    throw new Error(`${who} failed (exit code ${r.code}): ${detail}`);
  }
  handle({ type: "done", phase, who, text: out, secs: ((Date.now() - t0) / 1000).toFixed(1) });
  return out;
}
async function both(phase, models, pc, pg){
  const res = await Promise.allSettled([callModel("Claude", phase, models.Claude, pc), callModel("Gemini", phase, models.Gemini, pg)]);
  const bad = res.find(r => r.status === "rejected");
  if (bad){ for (const c of live) c.kill("SIGKILL").catch(() => {}); throw (res.find(r => r.reason instanceof Stopped) || bad).reason; }
  return res.map(r => r.value);
}
function revisedPart(reply){
  const m = reply.match(/^##\s*Revised answer\s*$([\s\S]*)/im);
  return (m ? m[1] : reply).replace(VERDICT, "").trim();
}
function verdict(reply){
  const hits = [...reply.matchAll(VERDICT)];
  return hits.length ? hits[hits.length - 1][1].toUpperCase() : "REMAIN";
}
function stamp(){ const d = new Date(), p = n => String(n).padStart(2, "0"); return `${d.getFullYear()}${p(d.getMonth()+1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`; }

/* A thread is one first question plus its follow-up questions. Each CLI call has no memory,
   so each prompt carries the earlier questions and joint answers. */
let thread = null;
function historyBlock(){
  if (!thread.turns.length) return "";
  const items = thread.turns.map((t, i) => `<earlier_question number="${i + 1}">\n${t.question}\n</earlier_question>\n<joint_answer number="${i + 1}">\n${t.joint}\n</joint_answer>`).join("\n\n");
  return `\n# Earlier discussion\nThe question below is a follow-up question. You and the other model wrote these joint answers before. Use them as context. If one of them contains an error, say so and correct it.\n\n${items}\n`;
}

async function discuss(q){
  const turnNo = thread.turns.length + 1, pid = x => `t${turnNo}-${x}`;
  if (turnNo > 1){
    const head = el("div", "followq"); head.append(el("span", null, "Follow-up question " + (turnNo - 1)), el("p", null, q.question));
    stage.append(head);
  }
  const context = historyBlock() + (q.context ? `\n# Background material\n${q.context}\n` : "");
  const ruleList = [q.academic ? RULES_ACADEMIC : "", q.strict || q.verify ? RULES_STRICT : "", q.verify ? RULES_VERIFY : ""].filter(Boolean);
  const rules = ruleList.length ? "\n\n# Rules for sources\n" + ruleList.join("\n\n") : "";
  const reviewRule = ruleList.length ? "\n\nAlso object if the joint answer breaks one of these rules:\n" + ruleList.join("\n\n") : "";
  claudeTools = q.tools;
  const models = { Claude: q.claudeModel, Gemini: q.geminiModel }, question = q.question;
  const log = [turnNo > 1 ? `\n---\n\n# Follow-up question ${turnNo - 1}\n\n**Question:** ${question}\n` : `# RAM transcript\n\nReason Against the Machines\n\n**Question:** ${question}\n\n**Models:** Claude = ${models.Claude || "default"}, Gemini = ${models.Gemini || "default"}\n\n**Sources:** ${q.academic ? "academic publications only" : "no limit"}. **Citations:** ${q.strict || q.verify ? "strict" : "not required"}. **Verification:** ${q.verify ? "each source checked, with audit step" : "off"}. **Claude tools:** ${q.tools.join(", ") || "none"}.\n`];
  const record = (title, c, g) => log.push(`\n---\n## ${title}\n\n### Claude\n${c}\n\n### Gemini\n${g}\n`);
  try {
    handle({ type: "phase", phase: pid("r0"), title: "Blind first answers", note: "Neither model sees the other answer." });
    const first = fmt(PROMPTS.P_FIRST, { question, context }) + rules;
    let [ansC, ansG] = await both(pid("r0"), models, first, first);
    record("Blind first answers", ansC, ansG);

    let converged = false;
    for (let n = 1; n <= q.rounds; n++){
      handle({ type: "phase", phase: pid("r" + n), title: `Round ${n}: critique and revision`, note: "Each model reads the other answer, then revises its own." });
      const pc = fmt(PROMPTS.P_REVISE, { me: "Claude", other: "Gemini", question, context, mine: ansC, theirs: ansG }) + rules;
      const pg = fmt(PROMPTS.P_REVISE, { me: "Gemini", other: "Claude", question, context, mine: ansG, theirs: ansC }) + rules;
      const [repC, repG] = await both(pid("r" + n), models, pc, pg);
      record(`Round ${n}: critique and revision`, repC, repG);
      ansC = revisedPart(repC); ansG = revisedPart(repG);
      const vc = verdict(repC), vg = verdict(repG);
      handle({ type: "verdict", phase: pid("r" + n), Claude: vc, Gemini: vg });
      if (vc === "NONE" && vg === "NONE"){ converged = true; break; }
    }

    const [syn, rev] = q.synthesizer === "claude" ? ["Claude", "Gemini"] : ["Gemini", "Claude"];
    const [mine, theirs] = syn === "Claude" ? [ansC, ansG] : [ansG, ansC];
    let joint;
    if (q.verify){
      handle({ type: "phase", kind: "solo", phase: pid("draft"), title: "Draft of the joint answer", note: "Both models audit this draft in the next step.", solo: syn });
      const draft = await callModel(syn, pid("draft"), models[syn], fmt(PROMPTS.P_SYNTH, { me: syn, other: rev, question, context, mine, theirs }) + rules);
      handle({ type: "phase", phase: pid("audit"), title: "Audit: each claim against its source", note: "Each model opens the cited sources and gives a verdict for each claim." });
      const [auditC, auditG] = await both(pid("audit"), models,
        fmt(P_AUDIT, { me: "Claude", other: "Gemini", question, draft }), fmt(P_AUDIT, { me: "Gemini", other: "Claude", question, draft }));
      log.push(`\n---\n## Draft of the joint answer (${syn})\n\n${draft}\n\n---\n## Audit\n\n### Claude\n${auditC}\n\n### Gemini\n${auditG}\n`);
      handle({ type: "phase", kind: "joint", phase: pid("joint"), reviewPhase: pid("review"), title: "Joint answer, after the audit", solo: syn, reviewer: rev });
      joint = await callModel(syn, pid("joint"), models[syn], fmt(P_FINAL, { me: syn, question, draft, auditC, auditG }) + "\n\n# Rules for sources\n" + RULES_STRICT);
    } else {
      handle({ type: "phase", kind: "joint", phase: pid("joint"), reviewPhase: pid("review"), title: "Joint answer", solo: syn, reviewer: rev });
      joint = await callModel(syn, pid("joint"), models[syn], fmt(PROMPTS.P_SYNTH, { me: syn, other: rev, question, context, mine, theirs }) + rules);
    }
    const review = await callModel(rev, pid("review"), models[rev], fmt(PROMPTS.P_REVIEW, { me: rev, other: syn, question, mine: theirs, joint }) + reviewRule);
    const approved = review.trim().toUpperCase().startsWith("APPROVED");

    log.push(`\n---\n# Result\n\n${joint}\n\n## Status\n- Converged before the round limit: ${converged ? "yes" : "no"}\n- Joint answer written by: ${syn}\n- ${rev} review: ${approved ? "APPROVED" : "OBJECTIONS"}\n`);
    if (!approved) log.push(`\n## Objections of ${rev} to the joint answer\n${review}\n`);
    const refs = await checkDois(joint);
    if (q.strict || refs.length){
      handle({ type: "refs", phase: pid("joint"), items: refs });
      log.push(`\n## DOI check of the joint answer\n${refs.length ? refs.map(r => `- ${r.doi}: ${r.state}`).join("\n") : "The joint answer contains no DOI."}\n\nThe check confirms only that a DOI exists.\n`);
    }
    thread.parts.push(log.join("\n"));
    const transcript = thread.parts.join("\n");
    let path = thread.path || `${OUT_DIR}/ram_${stamp()}.md`, saveError = "";
    try {
      await desktop.fs.mkdir(OUT_DIR, { recursive: true });
      await desktop.fs.writeFile(path, transcript, "utf8");   // one file per thread, rewritten after each question
      thread.path = path;
    } catch (e) { path = null; saveError = String(e.message || e); }
    handle({ type: "result", phase: pid("joint"), converged, approved, reviewer: rev, transcript, path, saveError });
    thread.turns.push({ question, joint });
  } catch (e) {
    handle({ type: "error", message: e instanceof Stopped ? "Stopped. No joint answer was written." : String(e.message || e) });
  } finally { busy(false); if (thread.turns.length) showFollowUp(); }
}

function validate(q){
  if (!q.question) return "Enter a question.";
  const badTool = q.tools.find(t => !TOOL_OK.test(t));
  if (badTool) return "Tool name not accepted: " + badTool;
  for (const m of [q.claudeModel, q.geminiModel]) if (m && !MODEL_OK.test(m)) return "Model name not accepted: " + m;
  return "";
}
function showFollowUp(){
  const old = $("followup"); if (old) old.remove();
  const form = el("form", "followup"); form.id = "followup";
  const label = el("label", null, "Follow-up question"); label.htmlFor = "fq";
  const ta = el("textarea"); ta.id = "fq"; ta.placeholder = "Ask about the answer above. Both models get the earlier questions and joint answers.";
  const row = el("div", "actions"), go = el("button", "btn", "Ask follow-up"), note = el("span", "fnote");
  go.type = "submit"; note.setAttribute("role", "status");
  row.append(go, note, el("span", "grow"), el("span", "hint", "Uses the models and options that are set above."));
  form.append(label, ta, row);
  form.addEventListener("submit", e => {
    e.preventDefault();
    if (!ready || running) return;
    const q = { question: ta.value.trim(), context: thread.context, ...current() };
    const problem = validate(q);
    if (problem){ note.textContent = problem; return; }
    form.remove(); stopFlag = false; busy(true);
    discuss(q);
  });
  ta.addEventListener("keydown", e => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") form.requestSubmit(); });
  stage.append(form);
}

/* ---------- start-up ---------- */
async function drawIcon(){
  const img = new Image();
  img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(ICON_SVG);
  await img.decode();
  const c = document.createElement("canvas"); c.width = c.height = 256;
  c.getContext("2d").drawImage(img, 0, 0, 256, 256);
  return c.toDataURL("image/png");
}
function gate(text, label, action){
  stage.innerHTML = "";
  const box = el("div", "gate"); box.append(el("p", null, text));
  if (label){ const b = el("button", "btn", label); b.type = "button"; b.onclick = () => action(b); box.append(b); }
  stage.append(box);
}
const EMPTY = "The discussion appears here. Claude writes in the left column and Gemini in the right column. The joint answer follows below both.";

async function grant(){
  let state = await desktop.permissions.state("full-access").catch(() => "unavailable");
  if (state === "prompt") state = (await desktop.permissions.request(["full-access"]).catch(() => ({})))["full-access"] || "denied";
  if (state === "granted"){ stage.innerHTML = ""; stage.append(el("p", "empty", EMPTY)); await prepare(); return; }
  if (state === "denied") gate("RAM has no permission to run commands. RAM needs it to call claude and agy.", "Open permissions", () => desktop.permissions.manage().then(grant, () => {}));
  else gate("This window cannot give RAM the permission to run commands. Close RAM and open it again.");
}

async function boot(){
  fill($("claudeModel"), CLAUDE_MODELS, $("claudeCustom"));
  fill($("geminiModel"), [{ value: "", label: "Antigravity default" }], $("geminiCustom"));
  $("start").disabled = true; $("save").disabled = true;
  try { desktop = await (window.claude && window.claude.use ? window.claude.use("desktop") : null); } catch (e) { desktop = null; }

  if (!desktop || !desktop.childProcess){
    const state = desktop && desktop.install ? await desktop.install.state().catch(() => "unavailable") : "unavailable";
    const offer = s => {
      if (s === "opened" || s === "cancelled") return;
      if (s === "installed" && desktop.install.open) gate("RAM is installed on this computer. It runs in its own window.", "Open RAM", () => desktop.install.open().then(offer, () => {}));
      else if (s === "available") gate("RAM runs claude and agy on your computer. For that, install it as an app.", "Install RAM as an app", () => desktop.install.request().then(offer, () => {}));
      else gate("RAM works only as an installed app. Open this page in the Claude desktop app and select Install as app from the page menu.");
    };
    offer(state);
    return;
  }

  drawIcon().then(png => desktop.app.dock.setIcon(png)).catch(() => {});
  desktop.window.getOptions()
    .then(o => JSON.stringify(o.applied) === JSON.stringify(WIN) ? null : desktop.window.setOptions(WIN))
    .catch(() => {});

  const state = await desktop.permissions.state("full-access").catch(() => "unavailable");
  if (state === "granted") await prepare();
  else gate("RAM calls the commands claude and agy on this computer. Allow this once.", "Allow RAM to run commands", grant);
}

$("form").addEventListener("submit", e => {
  e.preventDefault(); $("notice").textContent = "";
  if (!ready || running) return;
  const q = { question: $("question").value.trim(), context: $("context").value.trim(), ...current() };
  const problem = validate(q);
  if (problem){ $("notice").textContent = problem; return; }
  thread = { turns: [], parts: [], path: null, context: q.context };
  stage.innerHTML = ""; turns = {}; phases = {}; stopFlag = false; busy(true);
  discuss(q);
});
$("stop").addEventListener("click", stopAll);
$("save").addEventListener("click", saveDefaults);
$("question").addEventListener("keydown", e => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") $("form").requestSubmit(); });
boot();
