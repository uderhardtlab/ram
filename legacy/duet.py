#!/usr/bin/env python3
"""duet.py - Claude and Gemini discuss a question and write a joint answer.

Protocol
  1. Blind first answer   (parallel; no model sees the other answer)
  2. Critique + revision  (parallel; repeated up to --rounds times)
  3. Stop rule            (both models report "OBJECTIONS: NONE")
  4. Synthesis            (one model writes the joint answer)
  5. Review               (the other model approves or lists objections)

Requirements: Python >= 3.9, Claude Code (`claude`) and Antigravity CLI (`agy`),
both logged in. No API keys. No third-party packages.

Command templates (--claude-cmd, --gemini-cmd)
  With "{prompt}" : the prompt replaces the placeholder as one argument.
  Without         : the prompt goes to stdin.

Usage
  python duet.py "Your question"
  python duet.py -f question.md --rounds 3 --context paper_notes.txt
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PLACEHOLDER = "{prompt}"
DEFAULT_CMD = {
    "claude": "claude -p",            # prompt on stdin
    "gemini": "agy -p {prompt}",      # prompt as argument (documented form)
}
# Legacy Gemini CLI (API key or enterprise login only):
#   --gemini-cmd "gemini -p 'Follow the instructions in the piped input.'"

VERDICT_RE = re.compile(r"^\s*OBJECTIONS:\s*(NONE|REMAIN)\s*$", re.I | re.M)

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


def resolve(cmd: str) -> list[str]:
    """Split a command string and resolve the executable (handles .cmd shims on Windows)."""
    parts = shlex.split(cmd)
    exe = shutil.which(parts[0])
    if exe is None:
        sys.exit(f"Executable not found on PATH: {parts[0]}")
    return [exe, *parts[1:]]


class Model:
    def __init__(self, name: str, cmd: list[str], timeout: int, cwd: str):
        self.name, self.cmd, self.timeout, self.cwd = name, cmd, timeout, cwd

    def ask(self, prompt: str) -> str:
        if PLACEHOLDER in self.cmd:
            cmd = [prompt if a == PLACEHOLDER else a for a in self.cmd]
            io = {"stdin": subprocess.DEVNULL}
            if sys.platform == "win32" and len(prompt) > 30000:
                raise RuntimeError(f"{self.name}: prompt exceeds the Windows argument limit")
        else:
            cmd, io = self.cmd, {"input": prompt}
        try:
            r = subprocess.run(
                cmd, **io, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                encoding="utf-8", errors="replace", timeout=self.timeout, cwd=self.cwd,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"{self.name}: no reply after {self.timeout} s")
        out = r.stdout.strip()
        if r.returncode != 0 or not out:
            raise RuntimeError(
                f"{self.name}: exit code {r.returncode}\n{r.stderr.strip()[-2000:]}"
            )
        return out


def both(a: Model, b: Model, pa: str, pb: str) -> tuple[str, str]:
    """Run the two calls in parallel."""
    with ThreadPoolExecutor(max_workers=2) as ex:
        fa, fb = ex.submit(a.ask, pa), ex.submit(b.ask, pb)
        return fa.result(), fb.result()


def revised_part(reply: str) -> str:
    """Extract the 'Revised answer' section. Fall back to the full reply."""
    m = re.search(r"^##\s*Revised answer\s*$(.*)", reply, re.I | re.M | re.S)
    text = m.group(1) if m else reply
    return VERDICT_RE.sub("", text).strip()


def verdict(reply: str) -> str:
    hits = VERDICT_RE.findall(reply)
    return hits[-1].upper() if hits else "REMAIN"  # missing verdict counts as disagreement


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("question", nargs="?", help="question text")
    ap.add_argument("-f", "--file", help="read the question from a text file")
    ap.add_argument("-c", "--context", action="append", default=[],
                    help="text file with background material (repeatable)")
    ap.add_argument("-r", "--rounds", type=int, default=2,
                    help="maximum number of critique rounds (default 2)")
    ap.add_argument("-s", "--synthesizer", choices=["claude", "gemini"], default="claude")
    ap.add_argument("-o", "--out", help="transcript path (default duet_<timestamp>.md)")
    ap.add_argument("--timeout", type=int, default=600, help="seconds per call")
    ap.add_argument("--claude-cmd", default=DEFAULT_CMD["claude"])
    ap.add_argument("--gemini-cmd", default=DEFAULT_CMD["gemini"])
    args = ap.parse_args()

    if args.file:
        question = Path(args.file).read_text(encoding="utf-8").strip()
    elif args.question:
        question = args.question.strip()
    else:
        ap.error("give a question or --file")

    context = ""
    for p in args.context:
        context += f"\n# Background: {Path(p).name}\n{Path(p).read_text(encoding='utf-8')}\n"

    # An empty working directory keeps project files and memory files out of the calls.
    workdir = tempfile.mkdtemp(prefix="duet_")
    claude = Model("Claude", resolve(args.claude_cmd), args.timeout, workdir)
    gemini = Model("Gemini", resolve(args.gemini_cmd), args.timeout, workdir)

    log = [f"# Duet transcript\n\n**Question:** {question}\n"]

    def record(title: str, c: str, g: str) -> None:
        log.append(f"\n---\n## {title}\n\n### Claude\n{c}\n\n### Gemini\n{g}\n")

    def say(msg: str) -> None:
        print(msg, file=sys.stderr, flush=True)

    say("Round 0: blind first answers")
    first = P_FIRST.format(question=question, context=context)
    ans_c, ans_g = both(claude, gemini, first, first)
    record("Round 0: blind first answers", ans_c, ans_g)

    converged = False
    for n in range(1, args.rounds + 1):
        say(f"Round {n}: critique and revision")
        pc = P_REVISE.format(me="Claude", other="Gemini", question=question,
                             context=context, mine=ans_c, theirs=ans_g)
        pg = P_REVISE.format(me="Gemini", other="Claude", question=question,
                             context=context, mine=ans_g, theirs=ans_c)
        rep_c, rep_g = both(claude, gemini, pc, pg)
        record(f"Round {n}: critique and revision", rep_c, rep_g)
        ans_c, ans_g = revised_part(rep_c), revised_part(rep_g)
        vc, vg = verdict(rep_c), verdict(rep_g)
        say(f"  verdicts: Claude={vc}, Gemini={vg}")
        if vc == vg == "NONE":
            converged = True
            break

    say(f"Synthesis by {args.synthesizer}")
    if args.synthesizer == "claude":
        syn, rev, mine, theirs = claude, gemini, ans_c, ans_g
    else:
        syn, rev, mine, theirs = gemini, claude, ans_g, ans_c
    joint = syn.ask(P_SYNTH.format(me=syn.name, other=rev.name, question=question,
                                   context=context, mine=mine, theirs=theirs))
    say(f"Review by {rev.name}")
    review = rev.ask(P_REVIEW.format(me=rev.name, other=syn.name, question=question,
                                     mine=theirs, joint=joint))
    approved = review.strip().upper().startswith("APPROVED")

    status = (
        f"- Converged before the round limit: {'yes' if converged else 'no'}\n"
        f"- Joint answer written by: {syn.name}\n"
        f"- {rev.name} review: {'APPROVED' if approved else 'OBJECTIONS (see below)'}\n"
    )
    result = f"{joint}\n\n## Status\n{status}"
    if not approved:
        result += f"\n## Objections of {rev.name} to the joint answer\n{review}\n"

    log.append(f"\n---\n# Result\n\n{result}")
    out = Path(args.out or f"duet_{dt.datetime.now():%Y%m%d_%H%M%S}.md")
    out.write_text("\n".join(log), encoding="utf-8")

    print(result)
    say(f"\nFull transcript: {out.resolve()}")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        sys.exit(f"ERROR: {e}")
