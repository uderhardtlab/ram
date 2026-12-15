"""Build app/index.html, the RAM artifact page.

Inputs:  legacy/ram_app.py   (markup and base CSS of the page, in its PAGE string)
         src/artifact_script.js (the page script)
Output:  app/index.html

Run from any folder:  python3 src/build_artifact.py
"""
import json, re, importlib.util
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("ram_app", ROOT / "legacy" / "ram_app.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
page = m.PAGE
head, rest = page.split("<script>", 1)
body_html = head
# remove the Quit button (the window close button ends the app)
q = '\n    <button class="btn ghost small" id="quit" type="button">Quit RAM</button>'
assert q in body_html; body_html = body_html.replace(q, "")
svg = body_html[body_html.index("<svg class=\"mark\""):body_html.index("</svg>")+6]
inner = svg[svg.index("<defs>"):svg.index("</svg>")]
icon_svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">'
            '<rect x="14" y="14" width="228" height="228" rx="52" fill="#F2F4F7"/>'
            '<svg x="30" y="74" width="196" height="107" viewBox="34 0 92 50">' + inner + '</svg></svg>')
body_html = body_html.replace("</style>", """.gate{background:var(--sheet);border:1px solid var(--line);border-radius:6px;padding:20px 22px;max-width:62ch}
.gate p{margin:0 0 14px;font-family:var(--read);font-size:1.05rem}
.outcome button{height:34px;padding:0 14px;border-radius:4px;border:1px solid var(--ink);background:transparent;cursor:pointer;font-size:.88rem}
</style>
<script type="application/json" id="claude-artifacts-manifest">{"permissions": ["full-access"]}</script>""")
opts = '''    <fieldset class="rules">
      <legend>Sources</legend>
      <label><input type="checkbox" id="academic"> Academic publications only</label>
      <label><input type="checkbox" id="strict"> Strict citations: each claim with a reference</label>
      <label><input type="checkbox" id="verify"> Verify everything: each source opened and checked, plus an audit step (slow)</label>
    </fieldset>
    <div class="tools">
      <label for="tools">Tools that Claude may use</label>
      <input id="tools" value="WebSearch, WebFetch" spellcheck="false" autocomplete="off">
      <div id="connectors"></div>
      <small>Claude Code refuses each tool that is not in this list. The buttons add the connectors of your Claude Code. Leave the field empty for no tools.</small>
    </div>

    <div class="actions">'''
x = '''    <div class="actions">'''
assert body_html.count(x) == 1; body_html = body_html.replace(x, opts)
x = '''      <span id="notice" role="status"></span>'''
assert body_html.count(x) == 1
body_html = body_html.replace(x, x + '''
      <span class="grow"></span>
      <span id="saved" role="status"></span>
      <button class="btn ghost small" id="save" type="button">Save as default</button>''')
body_html = body_html.replace("</style>", """.rules{border:0;padding:0;margin:18px 0 0;display:flex;flex-wrap:wrap;gap:8px 26px;align-items:center}
.rules legend{float:left;font-size:.85rem;font-weight:600;padding:0;margin-right:26px}
.rules label{display:flex;align-items:center;gap:8px;font-size:.92rem;font-weight:400;margin:0;cursor:pointer}
.rules input{width:17px;height:17px;accent-color:var(--ink)}
.tools{margin-top:16px}
.tools label{display:block;font-size:.85rem;font-weight:600;margin-bottom:6px}
.tools input{width:100%;height:40px;border:1px solid var(--line);border-left:5px solid var(--claude);border-radius:4px;padding:0 10px;background:var(--sheet)}
.tools small{display:block;color:var(--soft);font-size:.8rem;margin-top:6px}
#connectors{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
#connectors:empty{display:none}
.addtool{height:28px;padding:0 10px;border:1px solid var(--line);border-radius:99px;background:var(--sheet);font-size:.82rem;cursor:pointer}
.denied{border-top:1px solid var(--line);background:#FFF8EA;padding:10px 16px 12px;font-size:.86rem}
.denied p{margin:0 0 6px;color:var(--warn);font-weight:600}
.denied .row{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;margin:5px 0}
.denied code{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:.84rem;overflow-wrap:anywhere}
.followq{margin-top:44px;padding-top:26px;border-top:2px solid var(--ink)}
.followq span{font-size:.85rem;font-weight:600;color:var(--soft)}
.followq p{margin:4px 0 0;font-family:var(--read);font-size:1.3rem;line-height:1.4;max-width:70ch}
.followup{margin-top:30px;background:var(--sheet);border:1px solid var(--line);border-radius:6px;padding:18px 22px}
.followup label{display:block;font-size:.85rem;font-weight:600;margin-bottom:6px}
.followup textarea{width:100%;min-height:70px;resize:vertical;border:0;border-bottom:2px solid var(--ink);padding:4px 0 10px;font-family:var(--read);font-size:1.15rem;line-height:1.4;background:transparent}
.followup textarea:focus{outline:none;border-bottom-color:#2B6CB0}
.followup .fnote{color:var(--warn);font-size:.92rem}
.followup .hint{color:var(--soft);font-size:.85rem}
.refs li{flex-wrap:wrap}
.refs .lib{color:var(--soft);font-size:.84rem}
.refactions{display:flex;flex-wrap:wrap;gap:10px 12px;align-items:center;margin:12px 0 6px}
.libnote{font-size:.88rem;color:var(--soft);overflow-wrap:anywhere}
.addtool:disabled{opacity:.45;cursor:default}
.body table{overflow-wrap:normal}
.body th{white-space:nowrap}
.body td{overflow-wrap:break-word}
.grow{flex:1}
#saved{color:var(--soft);font-size:.88rem}
.refs{margin-top:14px;background:var(--sheet);border:1px solid var(--line);border-radius:6px;padding:14px 18px}
.refs h3{font-size:.95rem;margin:0 0 6px} .refs p{margin:.3em 0;font-size:.92rem} .refs p.small{color:var(--soft);font-size:.84rem}
.refs ul{list-style:none;padding:0;margin:8px 0} .refs li{display:flex;gap:10px;align-items:baseline;margin:5px 0;font-size:.9rem}
.refs .doi{overflow-wrap:anywhere}
</style>""", 1)
i0 = body_html.index("/* joint answer: where the two channels overlap */"); i1 = body_html.index(".review{margin-top")
body_html = body_html[:i0] + """/* joint answer: a calm reading sheet */
.joint{background:#FFFFFF;color:var(--ink);border:1px solid var(--line);border-radius:6px;overflow:hidden}
.joint .bar{height:5px;background:linear-gradient(90deg,var(--claude) 0 50%,var(--gemini) 50% 100%)}
.joint > header{display:flex;align-items:baseline;gap:10px;padding:14px 40px 12px;border-bottom:1px solid var(--line);background:#FAFBFC}
.joint.Claude .who{color:var(--claude)} .joint.Gemini .who{color:var(--gemini)}
.joint .who::before{content:"Written by ";color:var(--soft);font-weight:400}
.joint .body{padding:26px 40px 34px;font-size:1.09rem;line-height:1.72}
.joint .body.raw{color:var(--soft);font-size:1rem}
.joint .body p,.joint .body ul,.joint .body ol,.joint .body h3,.joint .body h4,.joint .body h5{max-width:70ch}
.joint .body p{margin:.85em 0}
.joint .body li{margin:.45em 0}
.joint .body h4{font-size:.82rem;font-weight:600;color:var(--soft);letter-spacing:.02em;margin:0 0 .5em}
.joint .body h5{font-size:1rem;margin:1.4em 0 .4em}
.joint .sec{margin:0}
.joint .sec + .sec{margin-top:26px;padding-top:22px;border-top:1px solid var(--line)}
.joint .sec-joint-answer > h4{display:none}
.joint .sec-not-verified.has-items,.joint .sec-open-disagreements.has-items{background:#FFF8EA;border:1px solid #EBD7A8;border-radius:6px;padding:16px 20px;max-width:calc(70ch + 42px)}
.joint .sec-not-verified.has-items > h4,.joint .sec-open-disagreements.has-items > h4{color:var(--warn)}
.joint .sec.has-items + .sec.has-items{border-top:1px solid #EBD7A8}
.joint .sec-confidence,.joint .sec-references{font-family:var(--ui);font-size:.92rem;line-height:1.55;color:#3C4854}
.joint .sec-references ol{padding-left:1.6em}
.joint .sec-references li{margin:.5em 0;overflow-wrap:anywhere}
.cite{font-family:var(--ui);font-size:.74em;color:var(--soft);vertical-align:.32em;white-space:nowrap;margin-left:1px}
.nosource{font-family:var(--ui);font-size:.78em;color:var(--warn);border:1px solid currentColor;border-radius:3px;padding:0 4px;white-space:nowrap}
@media (max-width:860px){.joint > header{padding:12px 18px}.joint .body{padding:18px 18px 24px}}
""" + body_html[i1:]
x = "<h1>RAM</h1>"; assert body_html.count(x) == 1
body_html = body_html.replace(x, '<div class="name"><h1>RAM</h1><span>Reason Against the Machines</span></div>')
body_html = body_html.replace("</style>", ".name{display:flex;flex-direction:column;line-height:1.1}\n.name span{font-size:.86rem;color:var(--soft);margin-top:3px;white-space:nowrap}\n</style>", 1)
prompts = {k: getattr(m, k) for k in ("P_FIRST","P_REVISE","P_SYNTH","P_REVIEW")}
js = (ROOT / "src" / "artifact_script.js").read_text()
js = js.replace("__PROMPTS__", json.dumps(prompts).replace("<","\\u003c")).replace("__CLAUDE_MODELS__", json.dumps(m.CLAUDE_MODELS)).replace("__ICON_SVG__", json.dumps(icon_svg).replace("<","\\u003c"))
MATH = """<script>
window.MathJax = {
  tex: { inlineMath: [["\\\\(", "\\\\)"]], displayMath: [["\\\\[", "\\\\]"]] },
  svg: { fontCache: "global" },
  startup: { typeset: false, ready: () => { MathJax.startup.defaultReady(); if (window.__ramMathReady) window.__ramMathReady(); } }
};
</script>
<script async src="mathjax-tex-svg.js"></script>
"""
body_html = body_html.replace("</style>", ".body mjx-container{max-width:100%;overflow-x:auto;overflow-y:hidden}\n</style>", 1)
out = body_html + MATH + '<script type="module">\n' + js + "\n</script>\n</body>\n</html>\n"
assert "__TOKEN__" not in out
(ROOT / "app" / "index.html").write_text(out)
print(len(out), "bytes")
