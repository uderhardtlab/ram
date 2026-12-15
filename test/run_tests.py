#!/usr/bin/env python3
"""Browser tests for app/index.html against test/desktop_mock.js.

The tests replace the Claude desktop interface with a mock. They check the page
logic and the rendering. They do not start the real `claude` and `agy` tools.

Requirements:  pip install playwright   and a Chrome or Chromium browser
Run:           python3 test/run_tests.py
Options:       RAM_TEST_CHANNEL=chromium  selects the Playwright browser channel (default: chrome)
"""
import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
URL = (ROOT / "app" / "index.html").as_uri()
MOCK = (ROOT / "test" / "desktop_mock.js").read_text()
SETTINGS = "~/.config/ram/settings.json"
failures = []


def check(name, cond, detail=""):
    print(("ok    " if cond else "FAIL  ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        failures.append(name)


class Session:
    """One page with the mock. `pre` is JavaScript that sets the mock variables."""

    def __init__(self, browser, pre="", mock=True):
        self.errors = []
        self.page = browser.new_page(viewport={"width": 1280, "height": 900})
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        if mock:
            self.page.add_init_script(pre + MOCK)
        self.page.goto(URL)
        self.page.wait_for_timeout(1000)

    def ask(self, question="Test question?", rounds="0", wait="#followup"):
        self.page.fill("#question", question)
        self.page.select_option("#rounds", rounds)
        self.page.click("#start")
        self.page.wait_for_selector(wait, timeout=30000)
        self.page.wait_for_timeout(400)

    def js(self, expr):
        return self.page.evaluate(expr)

    def texts(self, selector):
        return self.page.eval_on_selector_all(selector, "o => o.map(x => x.textContent)")

    def transcript(self):
        return self.js("Object.entries(window.__files).find(x => x[0].endsWith('.md'))[1]")


def test_gates(b):
    s = Session(b, mock=False)
    check("no desktop interface: page shows the install hint", "installed app" in s.page.inner_text("#stage"))
    check("no desktop interface: start is disabled", s.page.is_disabled("#start"))
    s = Session(b, "window.__mode='install';")
    check("install offer: button is present", "Install RAM as an app" in s.page.inner_text("#stage"))
    s = Session(b, "window.__perm='prompt';")
    check("permission gate: start is disabled before the grant", s.page.is_disabled("#start"))
    s.page.click("#stage .btn")
    s.page.wait_for_timeout(800)
    check("permission gate: start is enabled after the grant", not s.page.is_disabled("#start"), str(s.errors))


def test_basic_run(b):
    s = Session(b)
    check("icon is set", (s.js("window.__icon") or "").startswith("data:image/png"))
    check("Gemini list comes from agy models", "gemini-4-argon-high" in s.page.eval_on_selector_all("#geminiModel option", "o => o.map(x => x.value)"))
    check("inherited CLAUDE and ANTHROPIC variables are removed", s.js("window.__unset") == ["CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "CLAUDECODE"], str(s.js("window.__unset")))
    s.page.select_option("#claudeModel", "opus")
    s.page.select_option("#geminiModel", "gemini-4-argon-high")
    s.ask(rounds="1")
    calls = s.js("window.__calls")
    claude = next(c for c in calls if "claude" in c[1] and "-p" in c)
    agy = next(c for c in calls if "agy" in c[1] and "-p" in c)
    check("Claude call has model, JSON output and tool list", all(x in claude for x in ("--model", "opus", "json", "--allowedTools")), str(claude))
    check("Gemini call has the model", "gemini-4-argon-high" in agy, str(agy))
    check("phases: first answers, one round, joint answer", s.texts(".phase h2") == ["Blind first answers", "Round 1: critique and revision", "Joint answer"], str(s.texts(".phase h2")))
    check("verdict labels are shown", any("objections remain" in t for t in s.texts(".chip")))
    check("joint answer is split into sections", s.page.locator(".joint .sec").count() == 3)
    check("transcript file is written", "# Result" in s.transcript())
    check("no page errors in the basic run", not s.errors, str(s.errors))


def test_follow_up(b):
    s = Session(b)
    s.ask("First question?")
    s.page.click("#followup .btn")
    check("empty follow-up is refused", "Enter a question" in s.page.inner_text("#followup .fnote"))
    s.page.fill("#fq", "Second question?")
    s.page.click("#followup .btn")
    s.page.wait_for_selector("#followup", timeout=30000)
    with_history = [p for p in s.js("window.__prompts") if "Earlier discussion" in p]
    check("follow-up prompts carry the earlier question and joint answer", bool(with_history) and "First question?" in with_history[0] and "The value is 1 [1]." in with_history[0])
    check("both joint answers stay on the page", s.page.locator(".joint").count() == 2)
    files = s.js("Object.keys(window.__files).filter(x => x.endsWith('.md'))")
    check("one transcript file holds the thread", len(files) == 1 and "# Follow-up question 1" in s.transcript())


def test_markdown(b):
    first = ("Intro\n\n1. One [1].\n\n   * sub a\n   * sub b\n\n2. Two.\n\n"
             "* **Value of C\\*.** Text with C\\* and my\\_file and 5 \\$.\n\n"
             "Inline $M_w / M_n$, cost $5 to $10, code `$x$`.\n\n4. four\n5. five\n\n"
             "| A | B |\n|---|---|\n| 1 | 2 |")
    s = Session(b, "window.__first=" + json.dumps(first) + ";")
    s.ask()
    body = ".turn.Claude .body"
    html = s.page.inner_html(body)
    check("nested list stays in one numbered list", html.count("<ol") == 2 and "<ul><li>sub a</li><li>sub b</li></ul></li><li>Two." in html, html[:200])
    check("list start number is kept", '<ol start="4">' in html)
    check("escaped asterisk renders in bold text", "<strong>Value of C*.</strong>" in html)
    check("escaped underscore and dollar render as text", "my_file" in html and "5 $" in s.page.inner_text(body))
    check("citation number is marked", '<span class="cite">[1]</span>' in html)
    check("inline math is rendered, amounts and code are not", s.page.locator(body + " mjx-container").count() == 1 and "$5 to $10" in s.page.inner_text(body) and s.page.inner_text(body + " code") == "$x$")
    check("table is rendered", s.page.locator(body + " table").count() == 1)


def test_sources_and_defaults(b):
    s = Session(b)
    s.page.check("#academic")
    s.page.check("#strict")
    s.page.click(".addtool >> nth=0")
    s.page.click("#save")
    s.page.wait_for_timeout(300)
    saved = json.loads(s.js(f"window.__files['{SETTINGS}']"))
    check("defaults file holds the options and the tool list", saved["academic"] and saved["strict"] and "mcp__claude_ai_PubMed" in saved["tools"], str(saved))
    s.ask()
    first = s.js("window.__prompts")[0]
    check("source rules are in the prompts", "peer-reviewed" in first and "Citation policy (strict)" in first)
    preset = {SETTINGS: json.dumps({"claudeModel": "opus", "geminiModel": "gemini-9-x", "rounds": 3, "synthesizer": "gemini", "academic": True, "verify": True, "tools": ["WebSearch"]})}
    s = Session(b, "window.__preset=" + json.dumps(preset) + ";")
    got = s.js("[claudeModel.value, geminiCustom.value, rounds.value, synth.value, academic.checked, verify.checked, tools.value]")
    check("defaults load at start, with an unknown model as custom name", got == ["opus", "gemini-9-x", "3", "gemini", True, True, "WebSearch"], str(got))


def test_refused_tools(b):
    s = Session(b, "window.__deny=1;")
    s.ask()
    check("refused tools are reported", "mcp__claude_ai_PubMed__search_articles" in s.page.inner_text(".turn.Claude .denied"))
    s.page.click(".turn.Claude .denied .addtool >> nth=0")
    check("button adds the connector rule", "mcp__claude_ai_PubMed" in s.page.input_value("#tools"))
    s = Session(b, "window.__plain=1;")
    s.ask()
    check("plain text output of Claude Code still works", "First answer by claude" in s.page.inner_text(".turn.Claude .body"))


def test_references(b):
    joint = ("## Joint answer\nClaim [4][5].\n\n## Open disagreements\nNone\n\n## Confidence\nMedium.\n\n## References\n"
             "4. A. doi:10.3389/fimmu.2015.00261\n5. B. doi:10.1002/art.1780100407\n6. C. doi:10.9999/fake.123")
    pre = "window.__joint=" + json.dumps(joint) + ";"
    s = Session(b, pre)
    s.page.fill("#tools", "WebSearch, mcp__plugin_paperpile_paperpile")
    s.ask()
    rows = [t for t in s.page.eval_on_selector_all(".refs li", "o => o.map(x => x.innerText.replace(/\\n/g, ' '))")]
    check("DOI list shows the state of each DOI", len(rows) == 3 and rows[2].startswith("not found") and "Add to Paperpile" not in rows[2], str(rows))
    s.page.click(".refactions .btn >> nth=0")
    s.page.wait_for_timeout(900)
    check("Paperpile step reports the result", "1 of 2 added" in s.page.inner_text(".libnote"), s.page.inner_text(".libnote"))
    check("Paperpile call permits only the Paperpile connector", s.js("window.__ppArgs")[-1] == "mcp__plugin_paperpile_paperpile")
    s.page.click(".refactions .btn >> nth=1")
    s.page.wait_for_timeout(900)
    check("BibTeX file is written", s.js("Object.keys(window.__files).some(x => x.endsWith('.bib'))"))
    s = Session(b, pre)
    s.ask()
    s.page.click(".refs .addtool >> nth=0")
    check("without a Paperpile rule, RAM says so", "No Paperpile connector" in s.page.inner_text(".libnote"))
    s = Session(b, pre + "window.__noTool=1;")
    s.page.fill("#tools", "mcp__plugin_paperpile_paperpile")
    s.ask()
    s.page.click(".refactions .btn >> nth=0")
    s.page.wait_for_timeout(900)
    check("connector without an add tool is reported", "no tool that adds" in s.page.inner_text(".libnote"))


def test_verify(b):
    s = Session(b)
    s.page.check("#verify")
    s.ask()
    check("verify flow has draft, audit and final answer", s.texts(".phase h2") == ["Blind first answers", "Draft of the joint answer", "Audit: each claim against its source", "Joint answer, after the audit"], str(s.texts(".phase h2")))
    check("audit tables are rendered", s.page.locator(".phase >> nth=2").locator("table").count() == 2)
    check("final answer has the section Not verified", "sec-not-verified has-items" in " ".join(s.page.eval_on_selector_all(".joint .sec", "o => o.map(x => x.className)")))
    prompts = s.js("window.__prompts")
    check("verification rule is in the prompts", "Verification (required)" in prompts[0])
    check("final prompt holds both audits", any("# Audit by Gemini" in p and "not checked" in p for p in prompts))
    check("transcript holds draft and audit", "Draft of the joint answer" in s.transcript() and "## Audit" in s.transcript())
    check("no page errors in the verify flow", not s.errors, str(s.errors))


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get("RAM_TEST_CHANNEL", "chrome"))
        for test in (test_gates, test_basic_run, test_follow_up, test_markdown, test_sources_and_defaults,
                     test_refused_tools, test_references, test_verify):
            print(f"\n{test.__name__}")
            try:
                test(browser)
            except Exception as e:  # noqa: BLE001 - one broken test must not hide the others
                check(f"{test.__name__} ran to the end", False, str(e)[:300])
        browser.close()
    print(f"\n{len(failures)} failed" if failures else "\nall checks passed")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
