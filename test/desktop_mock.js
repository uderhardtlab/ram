// Test mock of the Claude desktop interface. All paths, tokens, and replies in this file are placeholders.
// A test sets these window variables before the page loads:
//   __mode    "full" (default), "install" (only the install offer), "none" (no desktop interface)
//   __perm    state of the full-access permission: "granted" (default) or "prompt"
//   __first   text of the blind first answers
//   __joint   text of the joint answer
//   __deny    truthy: Claude Code reports refused tools
//   __plain   truthy: Claude Code prints plain text, not JSON
//   __noTool  truthy: the Paperpile connector has no add tool
//   __preset  object {path: content} of files that exist at the start
// The mock records: __calls, __prompts, __files, __unset, __icon, __ppArgs.
(() => {
  const reply = (prog, args, stdin) => {
    const a = args.join(" ");
    if (a.includes("models")) return "Available models:\n* gemini-3.8-flash-high   Gemini 3.8 Flash (High)\n  gemini-4-argon-high   Gemini 4 Argon (High)\n  claude-opus-5.5   Claude Opus 5.5\n";
    if (a === "mcp list") return "Checking MCP server health...\n\nclaude.ai PubMed: https://pubmed.mcp.claude.com/mcp - ✓ Connected\nclaude.ai Consensus: https://mcp.consensus.app/mcp - ✓ Connected\nbroken: npx x - ✗ Failed to connect\n";
    if (prog.endsWith("curl") && a.includes("x-bibtex")) return a.includes("fimmu") ? "@article{Example_2015, title={Example title}, DOI={10.3389/fimmu.2015.00261}, year={2015} }" : "<html>not found</html>";
    if (prog.endsWith("curl")) return a.includes("fake") ? "404" : "200";
    if ((stdin || "").includes("to my Paperpile library")) { window.__ppArgs = args; return window.__noTool ? "NO_ADD_TOOL" : "Done.\n10.3389/fimmu.2015.00261 | ADDED\n10.1002/art.1780100407 | ALREADY"; }
    const p = stdin || args[args.indexOf("-p") + 1] || ""; window.__lastPrompt = p; (window.__prompts = window.__prompts || []).push(p);
    const who = prog.includes("agy") ? "gemini" : "claude";
    if (p.includes("from the draft and the two independent audits")) return "## Joint answer\nClaim A [5].\n\n## Not verified\n- Claim C: no access to the full text.\n\n## Open disagreements\nNone\n\n## Confidence\nMedium.\n\n## References\n5. Example. doi:10.3389/fimmu.2015.00261";
    if (p.includes("## Audit table")) return "## Audit table\n| Claim | Citation | Verdict | Evidence |\n|---|---|---|---|\n| Claim A | [5] | " + (who === "claude" ? "confirmed" : "not checked") + " | The abstract states claim A |\n| Claim B | [4] | not supported | The source gives no such value |\n\n## Corrections\n- Remove claim B.";
    if (p.includes("single line: APPROVED")) return "- The joint answer omits the limit definition.";
    if (p.includes("## Joint answer")) return window.__joint || "## Joint answer\nThe value is 1 [1].\n\n## Open disagreements\nNone\n\n## Confidence\nHigh.";
    if (p.includes("## Revised answer")) return "## Critique\n- No proof for `1/3 * 3`.\n\n## Concessions\nThe series argument is correct.\n\n## Revised answer\nThe value is 1.\n\nOBJECTIONS: " + (who === "claude" ? "NONE" : "REMAIN");
    if (window.__first) return window.__first;
    return "First answer by " + who + " [" + a.replace(p, "<prompt>") + "]. The value is 1.";
  };
  window.__calls = [];
  const spawn = (cmd, argv) => {
    let i = 0; while (cmd === "/usr/bin/env" && (argv[i] === "-u" || argv[i].startsWith("PATH="))) i += argv[i] === "-u" ? 2 : 1; window.__unset = argv.slice(0, i).filter(x => !x.startsWith("PATH=") && x !== "-u");
    const prog = cmd === "/usr/bin/env" ? argv[i] : cmd, args = cmd === "/usr/bin/env" ? argv.slice(i + 1) : argv;
    window.__calls.push([cmd, prog, ...args.map(x => x.length > 40 ? "<long>" : x)]);
    const L = { out: [], exit: [], close: [], error: [] }; let stdin = "";
    const go = () => setTimeout(() => { let t = reply(prog, args, stdin); if (args.includes("json") && !window.__plain) t = JSON.stringify({ type: "result", is_error: false, result: t, permission_denials: window.__deny ? [{ tool_name: "mcp__claude_ai_PubMed__search_articles" }, { tool_name: "mcp__claude_ai_PubMed__get_article_metadata" }, { tool_name: "Bash" }] : [] }); L.out.forEach(f => f(t.slice(0, 20))); setTimeout(() => { L.out.forEach(f => f(t.slice(20))); L.exit.forEach(f => f(0, null)); L.close.forEach(f => f(0, null)); }, 150); }, 100);
    return { pid: Promise.resolve(1), stdout: { on: (e, f) => L.out.push(f) }, stderr: { on() {} },
      stdin: { write: async d => { stdin += d; }, end: async () => { go(); } },
      on: (e, f) => L[e] && L[e].push(f), kill: async () => { L.close.forEach(f => f(null, "SIGKILL")); } };
  };
  const files = Object.assign({}, window.__preset || {});
  window.__files = files;
  const full = {
    install: { state: async () => "installed" },
    permissions: { state: async () => window.__perm || "granted", request: async () => { window.__perm = "granted"; return { "full-access": "granted" }; }, manage: async () => {} },
    window: { getOptions: async () => ({ applied: {} }), setOptions: async () => ({ applied: "now" }) },
    app: { dock: { setIcon: async png => { window.__icon = png.slice(0, 30) + " len=" + png.length; return { written: true }; } } },
    os: { platform: async () => "darwin", tmpdir: async () => "/tmp/x/" },
    fs: { readFile: async p => { if (p in files) return files[p]; throw new Error("ENOENT: no such file"); }, mkdir: async () => {}, writeFile: async (p, d) => { files[p] = d; } },
    shell: { showItemInFolder: async () => {} },
    childProcess: { spawn, exec: async () => ({ stdout: "__ENV__\nHOME=/Users/example\nCLAUDE_CODE_OAUTH_TOKEN=placeholder\nANTHROPIC_API_KEY=placeholder\nCLAUDECODE=1\nMY_CLAUDE=no\n__END__\nnoise\n__RAM__\n/Users/example/.local/bin/claude\n__S__\n/Users/example/.antigravity/bin/agy\n__S__\n/Users/example/.local/bin:/usr/bin:/bin\n", stderr: "", code: 0 }) },
  };
  const mode = window.__mode || "full";
  window.claude = { use: async name => name !== "desktop" ? null : mode === "full" ? full : mode === "install" ? { install: { state: async () => "available", request: async () => "installed" } } : null };
})();
