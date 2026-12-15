#!/usr/bin/env python3
"""ram_app.py - local web interface for a Claude / Gemini discussion.

Start:   python ram_app.py
Then:    the browser opens http://127.0.0.1:8765

The server listens on 127.0.0.1 only. It calls Claude Code (`claude`) and the
Antigravity CLI (`agy`) with the logins that are stored on this computer.
Requirements: Python >= 3.9. No third-party packages. No API keys.

Command templates (--claude-cmd, --gemini-cmd)
  With "{prompt}" : the prompt replaces the placeholder as one argument.
  Without         : the prompt goes to stdin.
The selected model is appended as:  --model <name>
"""
from __future__ import annotations

import argparse
import codecs
import datetime as dt
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

PLACEHOLDER = "{prompt}"
TOKEN = secrets.token_urlsafe(24)
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
MODEL_RE = re.compile(r"^[\w.\[\]()][\w.\-\[\]():/ ]{0,79}$")
SLUG_RE = re.compile(r"\b[a-z][a-z0-9.]*(?:-[a-z0-9.]+)+\b")
VERDICT_RE = re.compile(r"^\s*OBJECTIONS:\s*(NONE|REMAIN)\s*$", re.I | re.M)

CLAUDE_MODELS = [
    {"value": "", "label": "Claude Code default"},
    {"value": "fable", "label": "Fable (most capable, slow)"},
    {"value": "opus", "label": "Opus (complex reasoning)"},
    {"value": "sonnet", "label": "Sonnet (balanced)"},
    {"value": "haiku", "label": "Haiku (fast)"},
]

P_FIRST = """You are one of two independent experts. Answer the question below.
Give your reasoning. State your uncertainty explicitly. Be concise.

# Question
{question}
{context}"""

P_REVISE = """You are {me}. You discuss a question with {other}, a different AI model.
The goal is the correct answer, not agreement. Do not accept a claim without a reason.
Do not defend your earlier answer if {other} is right.

# Question
{question}
{context}
# Your current answer
{mine}

# Current answer of {other}
{theirs}

# Task
Reply with exactly these sections:

## Critique
Errors, weak reasoning, and missing points in the answer of {other}.

## Concessions
Points where {other} is right and your answer was wrong or incomplete.

## Revised answer
Your complete, self-contained revised answer.

Then end with one final line, exactly one of:
OBJECTIONS: NONE     (the two answers now agree on all points that matter)
OBJECTIONS: REMAIN   (at least one disagreement that matters remains)"""

P_SYNTH = """You are {me}. You discussed a question with {other}. Write the joint answer.

# Question
{question}
{context}
# Your final answer
{mine}

# Final answer of {other}
{theirs}

# Task
Reply with exactly these sections:

## Joint answer
One complete answer. Include only claims that both final answers support.

## Open disagreements
Each unresolved point, with the position of each model. Write "None" if there are none.

## Confidence
Low, medium, or high, with one sentence of justification."""

P_REVIEW = """You are {me}. {other} wrote the joint answer below after your discussion.
Check that it represents your final answer correctly and contains no new errors.

# Question
{question}

# Your final answer
{mine}

# Joint answer written by {other}
{joint}

# Task
If you accept the joint answer, reply with the single line: APPROVED
Otherwise list each objection as a bullet. Do not rewrite the answer."""


class Stopped(Exception):
    pass


class Run:
    """State of the current discussion: an append-only event list plus the live processes."""

    def __init__(self) -> None:
        self.events: list[dict] = []
        self.cond = threading.Condition()
        self.procs: set[subprocess.Popen] = set()
        self.running = False
        self.stop_flag = False
        self.transcript = ""

    def emit(self, **ev) -> None:
        with self.cond:
            self.events.append(ev)
            self.cond.notify_all()

    def stop(self) -> None:
        self.stop_flag = True
        for p in list(self.procs):
            try:
                p.kill()
            except OSError:
                pass


RUN = Run()
CFG: dict = {}


def resolve(cmd: str) -> list[str]:
    parts = shlex.split(cmd)
    exe = shutil.which(parts[0])
    if exe is None:
        raise RuntimeError(f"'{parts[0]}' is not installed or not on PATH.")
    return [exe, *parts[1:]]


def call(run: Run, who: str, phase: str, model: str, prompt: str) -> str:
    """Run one CLI call. Stream stdout to the event list. Return the full reply."""
    key = who.lower()
    cmd = resolve(CFG[f"{key}_cmd"])
    if model:
        cmd += ["--model", model]
    if PLACEHOLDER in cmd:
        if sys.platform == "win32" and len(prompt) > 30000:
            raise RuntimeError(f"{who}: the prompt exceeds the Windows argument limit.")
        cmd = [prompt if a == PLACEHOLDER else a for a in cmd]
        stdin_data = None
    else:
        stdin_data = prompt.encode("utf-8")

    run.emit(type="start", phase=phase, who=who, model=model or "default")
    t0 = time.time()
    proc = subprocess.Popen(
        cmd, cwd=CFG["workdir"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        stdin=subprocess.PIPE if stdin_data is not None else subprocess.DEVNULL,
    )
    run.procs.add(proc)
    timed_out = threading.Event()

    def on_timeout() -> None:
        timed_out.set()
        proc.kill()

    timer = threading.Timer(CFG["timeout"], on_timeout)
    timer.start()
    err_chunks: list[bytes] = []
    t_err = threading.Thread(target=lambda: err_chunks.append(proc.stderr.read()), daemon=True)
    t_err.start()
    if stdin_data is not None:
        def feed() -> None:
            try:
                proc.stdin.write(stdin_data)
                proc.stdin.close()
            except OSError:
                pass
        threading.Thread(target=feed, daemon=True).start()

    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    parts: list[str] = []
    fd = proc.stdout.fileno()
    while True:
        chunk = os.read(fd, 4096)
        if not chunk:
            break
        text = decoder.decode(chunk)
        if text:
            parts.append(text)
            run.emit(type="delta", phase=phase, who=who, text=text)
    proc.wait()
    timer.cancel()
    t_err.join(timeout=2)
    run.procs.discard(proc)

    if run.stop_flag:
        raise Stopped()
    if timed_out.is_set():
        raise RuntimeError(f"{who} gave no complete reply within {CFG['timeout']} s.")
    out = ANSI_RE.sub("", "".join(parts)).strip()
    if proc.returncode != 0 or not out:
        err = ANSI_RE.sub("", b"".join(err_chunks).decode("utf-8", "replace")).strip()
        detail = err[-1500:] or out[-1500:] or "no output"
        raise RuntimeError(f"{who} failed (exit code {proc.returncode}): {detail}")
    run.emit(type="done", phase=phase, who=who, text=out, secs=round(time.time() - t0, 1))
    return out


def both(run: Run, phase: str, models: dict, pc: str, pg: str) -> tuple[str, str]:
    res: dict = {}

    def work(who: str, prompt: str) -> None:
        try:
            res[who] = call(run, who, phase, models[who], prompt)
        except Exception as e:  # noqa: BLE001 - passed to the caller below
            res[who] = e

    ts = [threading.Thread(target=work, args=a) for a in (("Claude", pc), ("Gemini", pg))]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    for who in ("Claude", "Gemini"):
        if isinstance(res[who], Stopped):
            raise res[who]
    for who in ("Claude", "Gemini"):
        if isinstance(res[who], Exception):
            run.stop()  # do not leave the other call running
            raise res[who]
    return res["Claude"], res["Gemini"]


def revised_part(reply: str) -> str:
    m = re.search(r"^##\s*Revised answer\s*$(.*)", reply, re.I | re.M | re.S)
    return VERDICT_RE.sub("", m.group(1) if m else reply).strip()


def verdict(reply: str) -> str:
    hits = VERDICT_RE.findall(reply)
    return hits[-1].upper() if hits else "REMAIN"


def discuss(run: Run, q: dict) -> None:
    question, context = q["question"], q["context"]
    ctx = f"\n# Background material\n{context}\n" if context else ""
    models = {"Claude": q["claude_model"], "Gemini": q["gemini_model"]}
    log = [f"# RAM transcript\n\n**Question:** {question}\n\n"
           f"**Models:** Claude = {models['Claude'] or 'default'}, "
           f"Gemini = {models['Gemini'] or 'default'}\n"]

    def record(title: str, c: str, g: str) -> None:
        log.append(f"\n---\n## {title}\n\n### Claude\n{c}\n\n### Gemini\n{g}\n")

    try:
        run.emit(type="phase", phase="r0", title="Blind first answers",
                 note="Neither model sees the other answer.")
        first = P_FIRST.format(question=question, context=ctx)
        ans_c, ans_g = both(run, "r0", models, first, first)
        record("Blind first answers", ans_c, ans_g)

        converged = False
        for n in range(1, q["rounds"] + 1):
            run.emit(type="phase", phase=f"r{n}", title=f"Round {n}: critique and revision",
                     note="Each model reads the other answer, then revises its own.")
            pc = P_REVISE.format(me="Claude", other="Gemini", question=question,
                                 context=ctx, mine=ans_c, theirs=ans_g)
            pg = P_REVISE.format(me="Gemini", other="Claude", question=question,
                                 context=ctx, mine=ans_g, theirs=ans_c)
            rep_c, rep_g = both(run, f"r{n}", models, pc, pg)
            record(f"Round {n}: critique and revision", rep_c, rep_g)
            ans_c, ans_g = revised_part(rep_c), revised_part(rep_g)
            vc, vg = verdict(rep_c), verdict(rep_g)
            run.emit(type="verdict", phase=f"r{n}", Claude=vc, Gemini=vg)
            if vc == vg == "NONE":
                converged = True
                break

        syn, rev = ("Claude", "Gemini") if q["synthesizer"] == "claude" else ("Gemini", "Claude")
        mine, theirs = (ans_c, ans_g) if syn == "Claude" else (ans_g, ans_c)
        run.emit(type="phase", phase="joint", title="Joint answer", solo=syn, reviewer=rev)
        joint = call(run, syn, "joint", models[syn], P_SYNTH.format(
            me=syn, other=rev, question=question, context=ctx, mine=mine, theirs=theirs))
        review = call(run, rev, "review", models[rev], P_REVIEW.format(
            me=rev, other=syn, question=question, mine=theirs, joint=joint))
        approved = review.strip().upper().startswith("APPROVED")

        status = (f"- Converged before the round limit: {'yes' if converged else 'no'}\n"
                  f"- Joint answer written by: {syn}\n"
                  f"- {rev} review: {'APPROVED' if approved else 'OBJECTIONS'}\n")
        log.append(f"\n---\n# Result\n\n{joint}\n\n## Status\n{status}")
        if not approved:
            log.append(f"\n## Objections of {rev} to the joint answer\n{review}\n")
        run.transcript = "\n".join(log)
        path = Path(CFG["outdir"]) / f"ram_{dt.datetime.now():%Y%m%d_%H%M%S}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(run.transcript, encoding="utf-8")
        run.emit(type="result", converged=converged, approved=approved,
                 synthesizer=syn, reviewer=rev, review=review, path=str(path.resolve()))
    except Stopped:
        run.emit(type="error", message="Stopped. No joint answer was written.")
    except Exception as e:  # noqa: BLE001 - shown in the interface
        run.emit(type="error", message=str(e))
    finally:
        if not run.transcript:
            run.transcript = "\n".join(log)
        run.running = False
        run.emit(type="end")


def list_agy_models() -> dict:
    """Read `agy models`. The output format is not fixed, so the parser is tolerant."""
    try:
        cmd = resolve(CFG["gemini_cmd"])[:1] + ["models"]
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=30, stdin=subprocess.DEVNULL,
                           cwd=CFG["workdir"])
    except Exception as e:  # noqa: BLE001
        return {"models": [], "error": str(e)}
    models, seen = [], set()
    for raw in ANSI_RE.sub("", r.stdout).splitlines():
        line = raw.strip().lstrip("*>-• ").strip()
        if not line or line.endswith(":") or len(line) > 80:
            continue
        m = SLUG_RE.search(line)
        value = m.group(0) if m else line
        if value in seen or not MODEL_RE.match(value):
            continue
        seen.add(value)
        models.append({"value": value, "label": line})
    models.sort(key=lambda x: "gemini" not in x["label"].lower())
    err = "" if models else (r.stderr.strip()[-300:] or "The command printed no model names.")
    return {"models": models, "error": err}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a) -> None:  # keep the terminal quiet
        pass

    def _host_ok(self) -> bool:
        return self.headers.get("Host", "") in CFG["hosts"]

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj).encode(), "application/json")

    def do_GET(self) -> None:
        if not self._host_ok():
            return self._json({"error": "bad host"}, 403)
        url = urlparse(self.path)
        if url.path == "/":
            page = PAGE.replace("__TOKEN__", TOKEN)
            return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
        if url.path == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")
        if url.path == "/api/models":
            return self._json({"claude": CLAUDE_MODELS, "gemini": list_agy_models(),
                               "running": RUN.running})
        if url.path == "/api/transcript":
            body = RUN.transcript.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/markdown; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="ram_transcript.md"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if url.path == "/api/events":
            return self._events(int(parse_qs(url.query).get("from", ["0"])[0]))
        self._json({"error": "not found"}, 404)

    def _events(self, idx: int) -> None:
        run = RUN
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            while True:
                with run.cond:
                    if idx >= len(run.events):
                        run.cond.wait(timeout=15)
                    batch = run.events[idx:]
                if not batch:
                    self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
                    continue
                for ev in batch:
                    self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode())
                    idx += 1
                self.wfile.flush()
                if batch[-1]["type"] == "end":
                    break
        except (BrokenPipeError, ConnectionResetError):
            pass
        self.close_connection = True

    def do_POST(self) -> None:
        global RUN
        if not self._host_ok() or self.headers.get("X-Duet-Token") != TOKEN:
            return self._json({"error": "forbidden"}, 403)
        n = int(self.headers.get("Content-Length", "0"))
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._json({"error": "bad request"}, 400)
        if self.path == "/api/stop":
            RUN.stop()
            return self._json({"ok": True})
        if self.path == "/api/quit":
            RUN.stop()
            self._json({"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        if self.path != "/api/run":
            return self._json({"error": "not found"}, 404)
        if RUN.running:
            return self._json({"error": "A discussion is in progress. Stop it first."}, 409)
        q = {
            "question": str(data.get("question", "")).strip(),
            "context": str(data.get("context", "")).strip(),
            "claude_model": str(data.get("claude_model", "")).strip(),
            "gemini_model": str(data.get("gemini_model", "")).strip(),
            "rounds": max(0, min(5, int(data.get("rounds", 2)))),
            "synthesizer": "gemini" if data.get("synthesizer") == "gemini" else "claude",
        }
        if not q["question"]:
            return self._json({"error": "Enter a question."}, 400)
        for k in ("claude_model", "gemini_model"):
            if q[k] and not MODEL_RE.match(q[k]):
                return self._json({"error": f"Model name not accepted: {q[k]}"}, 400)
        RUN = Run()
        RUN.running = True
        threading.Thread(target=discuss, args=(RUN, q), daemon=True).start()
        self._json({"ok": True})


PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>RAM</title>
<style>
:root{
  --paper:#F2F4F7; --sheet:#FFFFFF; --ink:#17212B; --soft:#5A6775; --line:#D5DBE2;
  --claude:#B3246E; --claude-wash:#FBEEF4;
  --gemini:#0B7D66; --gemini-wash:#E9F6F2;
  --overlap:#1C2632; --warn:#9A5B00;
  --ui: "Avenir Next","Segoe UI Variable Text","Segoe UI",system-ui,sans-serif;
  --read: Charter,"Bitstream Charter","Sitka Text",Cambria,Georgia,serif;
}
*{box-sizing:border-box}
html{font-size:16px}
body{margin:0;background:var(--paper);color:var(--ink);font-family:var(--ui);line-height:1.45}
button,select,input,textarea{font:inherit;color:inherit}
:focus-visible{outline:3px solid #2B6CB0;outline-offset:2px}
.wrap{max-width:1240px;margin:0 auto;padding:28px 28px 80px}

/* masthead: the two-channel mark is the one loud element */
.mast{display:flex;align-items:center;gap:14px;margin-bottom:22px}
.mark{width:96px;height:52px;flex:none}
.mark{overflow:visible}
.mark use{mix-blend-mode:multiply}
/* while a discussion runs, the rams back up and collide */
@keyframes charge-l{0%,8%{transform:translateX(0)}14%{transform:translateX(-2px)}60%,78%{transform:translateX(-9px)}100%{transform:translateX(0)}}
@keyframes charge-r{0%,8%{transform:translateX(0)}14%{transform:translateX(2px)}60%,78%{transform:translateX(9px)}100%{transform:translateX(0)}}
@keyframes spark{0%,10%{opacity:1}22%,96%{opacity:0}100%{opacity:1}}
body.running .ram-l{animation:charge-l 1.25s cubic-bezier(.5,0,.9,.4) infinite}
body.running .ram-r{animation:charge-r 1.25s cubic-bezier(.5,0,.9,.4) infinite}
body.running .spark{animation:spark 1.25s linear infinite}
@media (prefers-reduced-motion:reduce){body.running .ram-l,body.running .ram-r,body.running .spark{animation:none}}
.mast h1{font-size:2rem;font-weight:700;letter-spacing:.04em;margin:0}
.mast p{margin:0 0 0 auto;color:var(--soft);font-size:.9rem;text-align:right;max-width:34ch}

/* question sheet */
.ask{background:var(--sheet);border:1px solid var(--line);border-radius:6px;padding:20px 22px 18px}
.ask label{display:block;font-size:.85rem;font-weight:600;margin-bottom:6px}
#question{width:100%;min-height:92px;resize:vertical;border:0;border-bottom:2px solid var(--ink);
  padding:4px 0 10px;font-family:var(--read);font-size:1.3rem;line-height:1.4;background:transparent}
#question:focus{outline:none;border-bottom-color:#2B6CB0}
#question::placeholder{color:#9AA5B1}
details.more{margin-top:10px}
details.more summary{cursor:pointer;color:var(--soft);font-size:.9rem;width:max-content}
#context{width:100%;min-height:90px;margin-top:8px;border:1px solid var(--line);border-radius:4px;
  padding:10px;font-size:.92rem;resize:vertical}
.setup{display:grid;grid-template-columns:1fr 1fr auto auto;gap:16px;margin-top:18px;align-items:start}
.field select,.field input{width:100%;height:40px;border:1px solid var(--line);border-radius:4px;
  padding:0 10px;background:var(--sheet)}
.field.c select{border-left:5px solid var(--claude)}
.field.g select{border-left:5px solid var(--gemini)}
.field input.custom{margin-top:6px}
.field small{display:block;color:var(--soft);font-size:.8rem;margin-top:4px;min-height:1.1em}
.actions{display:flex;align-items:center;gap:14px;margin-top:18px}
.btn{height:44px;padding:0 22px;border-radius:4px;border:1px solid var(--ink);background:var(--ink);
  color:#fff;font-weight:600;cursor:pointer}
.btn:disabled{opacity:.45;cursor:default}
.btn.ghost{background:transparent;color:var(--ink)}
.btn.small{height:34px;padding:0 14px;font-size:.88rem;font-weight:500;flex:none}
#notice{color:var(--warn);font-size:.92rem}

/* discussion */
#stage{margin-top:34px}
.empty{color:var(--soft);font-family:var(--read);font-size:1.05rem;max-width:60ch}
.phase{margin-top:30px}
.phase > header{display:flex;align-items:baseline;gap:14px;flex-wrap:wrap;margin-bottom:10px}
.phase h2{font-size:1.1rem;font-weight:600;margin:0}
.phase .note{color:var(--soft);font-size:.9rem}
.chip{font-size:.8rem;font-weight:600;padding:2px 9px;border-radius:99px;border:1px solid currentColor}
.chip.ok{color:var(--gemini)} .chip.open{color:var(--warn)}
.lanes{display:grid;grid-template-columns:1fr 1fr;gap:18px;align-items:start}
.turn{background:var(--sheet);border:1px solid var(--line);border-radius:6px;min-width:0}
.turn.Claude{border-top:4px solid var(--claude)}
.turn.Gemini{border-top:4px solid var(--gemini)}
.turn > header{display:flex;align-items:baseline;gap:10px;padding:10px 16px;border-bottom:1px solid var(--line)}
.turn.Claude > header{background:var(--claude-wash)}
.turn.Gemini > header{background:var(--gemini-wash)}
.who{font-weight:600}
.turn.Claude .who{color:var(--claude)} .turn.Gemini .who{color:var(--gemini)}
.model{color:var(--soft);font-size:.85rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.state{margin-left:auto;color:var(--soft);font-size:.85rem;font-variant-numeric:tabular-nums;white-space:nowrap}
.state.live::before{content:"";display:inline-block;width:8px;height:8px;border-radius:50%;
  background:currentColor;margin-right:7px;animation:pulse 1.2s ease-in-out infinite}
@keyframes pulse{50%{opacity:.25}}
@media (prefers-reduced-motion:reduce){.state.live::before{animation:none}}
.body{padding:14px 18px 16px;font-family:var(--read);font-size:1.02rem;line-height:1.6;overflow-wrap:anywhere}
.body.raw{white-space:pre-wrap;color:var(--soft)}
.body > :first-child{margin-top:0} .body > :last-child{margin-bottom:0}
.body h3,.body h4,.body h5{font-family:var(--ui);font-size:.95rem;font-weight:600;margin:1.2em 0 .35em}
.body p{margin:.6em 0;max-width:72ch}
.body ul,.body ol{padding-left:1.3em;margin:.5em 0}
.body li{margin:.25em 0}
.body code{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:.88em;background:#EEF1F4;padding:1px 4px;border-radius:3px}
.body pre{background:#EEF1F4;padding:12px;border-radius:4px;overflow:auto}
.body pre code{background:none;padding:0}
.body table{border-collapse:collapse;font-family:var(--ui);font-size:.9rem;margin:.8em 0;display:block;overflow:auto}
.body th,.body td{border:1px solid var(--line);padding:5px 9px;text-align:left;vertical-align:top}
.body th{background:#F4F6F8}

/* joint answer: where the two channels overlap */
.joint{background:var(--overlap);color:#EEF2F5;border-radius:6px;overflow:hidden}
.joint .bar{height:5px;background:linear-gradient(90deg,var(--claude) 0 50%,var(--gemini) 50% 100%)}
.joint > header{display:flex;align-items:baseline;gap:10px;padding:14px 24px 0}
.joint .who{color:#fff} .joint .model,.joint .state{color:#A9B4C0}
.joint .body{padding:10px 24px 22px;font-size:1.1rem}
.joint .body.raw{color:#A9B4C0}
.joint .body h3,.joint .body h4{color:#fff;font-size:1rem}
.joint .body code,.joint .body pre{background:#2B3745}
.joint .body th,.joint .body td{border-color:#3A4756} .joint .body th{background:#2B3745}
.review{margin-top:14px;background:var(--sheet);border:1px solid var(--line);border-radius:6px}
.outcome{margin-top:18px;display:flex;flex-wrap:wrap;gap:10px 22px;align-items:center;font-size:.92rem}
.outcome .path{color:var(--soft);overflow-wrap:anywhere}
.error{margin-top:24px;border:1px solid var(--warn);border-left-width:5px;border-radius:4px;
  background:#FFF8EA;padding:12px 16px;white-space:pre-wrap;font-size:.95rem}

@media (max-width:860px){
  .wrap{padding:18px 14px 60px}
  .setup{grid-template-columns:1fr 1fr}
  .lanes{grid-template-columns:1fr}
  .mast p{display:none}
}
</style>
</head>
<body>
<div class="wrap">
  <div class="mast">
    <svg class="mark" viewBox="34 0 92 50" role="img" aria-label="Two rams hit their heads together">
      <defs><g id="ram">
        <path d="M38 22 L64 12 Q78 10 80 21 L75 41 Q73 47 67 45 Q62 43 63 37 L62 31 Q55 43 41 46 Z"/>
        <path d="M73 15 C67 4 49 7 49 21 C49 33 64 35 66 25 C67 19 60 18 58.5 22.5" fill="none" stroke="#F2F4F7" stroke-width="9" stroke-linecap="round"/>
        <path d="M73 15 C67 4 49 7 49 21 C49 33 64 35 66 25 C67 19 60 18 58.5 22.5" fill="none" stroke="currentColor" stroke-width="4.6" stroke-linecap="round"/>
        <circle cx="72.5" cy="27" r="1.7" fill="#F2F4F7"/>
      </g></defs>
      <g class="ram-l"><use href="#ram" fill="#B3246E" color="#B3246E"/></g>
      <g class="ram-r"><use href="#ram" fill="#0B7D66" color="#0B7D66" transform="translate(160 0) scale(-1 1)"/></g>
      <path class="spark" d="M80 1 V7 M72 2 L75 7.5 M88 2 L85 7.5" stroke="#17212B" stroke-width="2.2" stroke-linecap="round" fill="none"/>
    </svg>
    <h1>RAM</h1>
    <p>Two models answer alone, criticise each other, then write one answer.</p>
    <button class="btn ghost small" id="quit" type="button">Quit RAM</button>
  </div>

  <form class="ask" id="form">
    <label for="question">Your question</label>
    <textarea id="question" placeholder="Ask one precise question." required></textarea>
    <details class="more">
      <summary>Add background material</summary>
      <textarea id="context" placeholder="Paste text that both models must read: notes, an abstract, data, code."></textarea>
    </details>

    <div class="setup">
      <div class="field c">
        <label for="claudeModel">Claude model</label>
        <select id="claudeModel"></select>
        <input class="custom" id="claudeCustom" placeholder="Model name for claude --model" hidden>
        <small></small>
      </div>
      <div class="field g">
        <label for="geminiModel">Gemini model</label>
        <select id="geminiModel"><option value="">Reading the model list</option></select>
        <input class="custom" id="geminiCustom" placeholder="Name from the command: agy models" hidden>
        <small id="geminiHint"></small>
      </div>
      <div class="field">
        <label for="rounds">Critique rounds</label>
        <select id="rounds"><option>0</option><option>1</option><option selected>2</option><option>3</option><option>4</option></select>
        <small></small>
      </div>
      <div class="field">
        <label for="synth">Joint answer by</label>
        <select id="synth"><option value="claude">Claude</option><option value="gemini">Gemini</option></select>
        <small></small>
      </div>
    </div>

    <div class="actions">
      <button class="btn" id="start" type="submit">Start discussion</button>
      <button class="btn ghost" id="stop" type="button" hidden>Stop</button>
      <span id="notice" role="status"></span>
    </div>
  </form>

  <main id="stage">
    <p class="empty">The discussion appears here. Claude writes in the left column and Gemini in the right column. The joint answer follows below both.</p>
  </main>
</div>

<script>
const TOKEN = "__TOKEN__";
const $ = id => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const store = { get(k){ try { return localStorage.getItem(k); } catch(e){ return null; } }, set(k,v){ try { localStorage.setItem(k,v); } catch(e){} } };

/* ---------- small Markdown renderer (escapes all HTML first) ---------- */
function esc(s){ return s.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;"); }
function inline(s){
  return esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*\w])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
}
function md(src){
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
    if (isUl(s) || isOl(s)){
      const ol = isOl(s), test = ol ? isOl : isUl, tag = ol ? "ol" : "ul"; out += `<${tag}>`;
      while (i < L.length && (test(L[i]) || (/^\s{2,}\S/.test(L[i]) && !isUl(L[i]) && !isOl(L[i])))){
        if (test(L[i])) out += "<li>"+inline(L[i].replace(/^\s*(?:[-*+]|\d+[.)])\s+/,""));
        else out += " "+inline(L[i].trim());
        i++;
        if (i >= L.length || test(L[i]) || !/^\s{2,}\S/.test(L[i])) out += "</li>";
      }
      out += `</${tag}>`; continue;
    }
    if (!s.trim()){ i++; continue; }
    let p = [];
    while (i < L.length && L[i].trim() && !/^\s*```/.test(L[i]) && !/^#{1,6}\s/.test(L[i]) && !isUl(L[i]) && !isOl(L[i]) && !(isRow(L[i]) && i+1 < L.length && isSep(L[i+1]))) p.push(L[i++]);
    out += "<p>"+inline(p.join(" "))+"</p>";
  }
  return out;
}

/* ---------- model pickers ---------- */
function fill(select, items, custom, key){
  select.innerHTML = "";
  for (const m of items) select.add(new Option(m.label, m.value));
  select.add(new Option("Other model name", "__custom__"));
  const saved = store.get(key);
  if (saved != null && [...select.options].some(o => o.value === saved)) select.value = saved;
  const sync = () => { custom.hidden = select.value !== "__custom__"; store.set(key, select.value); };
  select.onchange = sync; sync();
  custom.value = store.get(key+"_custom") || "";
  custom.oninput = () => store.set(key+"_custom", custom.value);
}
const pick = (select, custom) => select.value === "__custom__" ? custom.value.trim() : select.value;

async function loadModels(){
  let data;
  try { data = await (await fetch("/api/models")).json(); }
  catch(e){ $("notice").textContent = "The local server does not answer. Start ram_app.py again."; return; }
  fill($("claudeModel"), data.claude, $("claudeCustom"), "duet_claude");
  const g = [{value:"", label:"Antigravity default"}, ...data.gemini.models];
  fill($("geminiModel"), g, $("geminiCustom"), "duet_gemini");
  $("geminiHint").textContent = data.gemini.error
    ? "The model list is not available. Run agy models and enter a name."
    : "The list comes from agy models. Select a Gemini model.";
  if (data.running) follow();
}

/* ---------- discussion view ---------- */
const stage = $("stage"); let turns = {}, phases = {}, source = null, ticker = null;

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
  if (ev.phase === "joint"){
    const t = turnCard(ev.solo, "joint"); t.card.prepend(el("div","bar"));
    turns["joint/"+ev.solo] = t; sec.append(t.card);
    const r = turnCard(ev.reviewer, "turn review"); r.card.hidden = true;
    turns["review/"+ev.reviewer] = r; sec.append(r.card);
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
    const shown = ev.text.replace(/^\s*OBJECTIONS:\s*(NONE|REMAIN)\s*$/gim, "").trim();
    t.body.classList.remove("raw"); t.body.innerHTML = md(shown);
  }
  else if (ev.type === "verdict"){
    const head = phases[ev.phase].querySelector("header");
    for (const who of ["Claude","Gemini"]){
      const none = ev[who] === "NONE";
      head.append(el("span","chip " + (none ? "ok" : "open"), who + (none ? ": no objections" : ": objections remain")));
    }
  }
  else if (ev.type === "result"){
    const box = el("div","outcome");
    box.append(el("span","chip " + (ev.converged ? "ok":"open"), ev.converged ? "The models agreed before the round limit" : "The round limit ended the discussion"));
    box.append(el("span","chip " + (ev.approved ? "ok":"open"), ev.reviewer + (ev.approved ? " approved the joint answer" : " objects to the joint answer")));
    const a = el("a",null,"Download transcript"); a.href = "/api/transcript"; box.append(a);
    box.append(el("span","path","Saved as " + ev.path));
    phases.joint.append(box);
  }
  else if (ev.type === "error"){
    for (const t of Object.values(turns)) if (t.live || t.state.textContent === "waiting"){ t.live = false; t.state.classList.remove("live"); t.state.textContent = "no reply"; }
    stage.append(el("div","error",ev.message));
  }
  else if (ev.type === "end") finish();
}
function busy(on){
  $("start").disabled = on; $("stop").hidden = !on; document.body.classList.toggle("running", on);
  clearInterval(ticker); if (on) ticker = setInterval(tick, 1000);
}
function finish(){ if (source){ source.close(); source = null; } busy(false); }
function follow(){
  stage.innerHTML = ""; turns = {}; phases = {}; busy(true);
  source = new EventSource("/api/events?from=0");
  source.onmessage = m => handle(JSON.parse(m.data));
  source.onerror = () => { if (source && source.readyState === 2){ $("notice").textContent = "The connection to the local server ended."; finish(); } };
}
async function post(path, body){
  const r = await fetch(path, {method:"POST", headers:{"Content-Type":"application/json","X-Duet-Token":TOKEN}, body: JSON.stringify(body || {})});
  return [r.ok, await r.json()];
}
$("form").addEventListener("submit", async e => {
  e.preventDefault(); $("notice").textContent = "";
  const [ok, res] = await post("/api/run", {
    question: $("question").value, context: $("context").value,
    claude_model: pick($("claudeModel"), $("claudeCustom")),
    gemini_model: pick($("geminiModel"), $("geminiCustom")),
    rounds: +$("rounds").value, synthesizer: $("synth").value,
  }).catch(() => [false, {error: "The local server does not answer. Start ram_app.py again."}]);
  if (!ok){ $("notice").textContent = res.error; return; }
  follow();
});
$("stop").addEventListener("click", () => post("/api/stop"));
$("quit").addEventListener("click", async () => {
  await post("/api/quit").catch(() => {});
  if (source){ source.close(); source = null; }
  document.querySelector(".wrap").innerHTML = '<p class="empty">RAM is stopped. Close this window. Open RAM again to start it.</p>';
});
$("question").addEventListener("keydown", e => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") $("form").requestSubmit(); });
loadModels();
</script>
</body>
</html>
"""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--timeout", type=int, default=900, help="seconds per model call")
    ap.add_argument("--outdir", default="ram_transcripts", help="folder for transcripts")
    ap.add_argument("--claude-cmd", default="claude -p")
    ap.add_argument("--gemini-cmd", default="agy -p {prompt}")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    CFG.update(
        claude_cmd=args.claude_cmd, gemini_cmd=args.gemini_cmd, timeout=args.timeout,
        outdir=args.outdir, workdir=tempfile.mkdtemp(prefix="ram_"),
        hosts={f"127.0.0.1:{args.port}", f"localhost:{args.port}"},
    )
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError:
        sys.exit(f"Port {args.port} is in use. Start with: python ram_app.py --port 8766")
    server.daemon_threads = True
    url = f"http://127.0.0.1:{args.port}"
    print(f"RAM runs at {url}\nPress Ctrl+C to stop.")
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        RUN.stop()
    print("\nStopped.")


if __name__ == "__main__":
    main()
