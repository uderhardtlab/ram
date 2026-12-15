# RAM: project notes for Claude Code

RAM (Reason Against the Machines) is a Claude artifact that installs as a desktop app.
Claude Code (`claude`) and the Antigravity CLI (`agy`) discuss one question and write a joint answer.
`README.md` describes the protocol and the functions for users. This file is for work on the code.

## Layout

| Path | Role |
|---|---|
| `src/artifact_script.js` | All page logic: CLI calls, protocol, rendering, settings, references |
| `legacy/ram_app.py` | Its `PAGE` string holds the page markup and the base CSS. It is also the old local-server version. |
| `src/build_artifact.py` | Builds `app/index.html`. It takes the markup from `PAGE`, patches it, adds CSS, and inlines the script. |
| `app/index.html` | Build output. Do not edit it by hand. |
| `app/mathjax-tex-svg.js` | MathJax 3.2.2, unchanged. The page loads it by relative path. |
| `assets/logo.svg` | Animated logo for the README |
| `test/desktop_mock.js` | Mock of `claude.use("desktop")` |
| `test/run_tests.py` | Browser tests against the mock |

## Commands

```
python3 src/build_artifact.py     # build app/index.html
python3 test/run_tests.py         # browser tests (needs playwright and Chrome)
```

Build before each test run. Commit `app/index.html` together with the source change.

## Publish

A change reaches the app only after the artifact is republished.

1. Build and run the tests.
2. Publish `app/index.html` to the existing RAM artifact of the repository owner. Keep `mathjax-tex-svg.js` unless it changed. The artifact address is not in this repository. Ask the owner for it.
3. The artifact must declare the capability `desktop`. The page lists the permission `full-access` in its manifest tag.
4. After each new version, the app asks the user for the full-access permission again. Tell the owner.

## How the page works

- `boot()` gets the desktop interface. Without it, the page shows an install offer. With it, the page checks the full-access permission, then calls `prepare()`.
- `prepare()` asks the login shell (`zsh -lic`) for the paths of `claude` and `agy` and for `PATH`. It reads the app environment and records each inherited `CLAUDE*` and `ANTHROPIC*` variable.
- `run()` starts a process with `/usr/bin/env -u <variable> ... PATH=... <program> <arguments>`. Arguments go as a list. No call builds a shell command from user text.
- Claude gets the prompt on stdin and returns JSON (`--output-format json`). The field `permission_denials` gives the refused tools.
- Gemini gets the prompt as one argument of `agy -p`.
- `discuss()` runs one question. `thread` holds the earlier questions and joint answers for follow-up questions. Each CLI call has no memory, so each prompt carries the history.
- `handle()` receives events and draws the page. Phase identifiers have the form `t<turn>-<name>`.
- `md()` renders Markdown. It escapes all HTML first, protects TeX math, and supports nested lists, tables, and backslash escapes.
- Settings are in `~/.config/ram/settings.json`. Transcripts and BibTeX files go to `~/Documents/RAM transcripts/`.

## Rules for changes

- **Full access.** The installed page can run each command and write each file. Do not add a command that deletes or overwrites user files without a button that states the action.
- **No shell strings from user text.** Pass arguments as a list. Validate model names with `MODEL_OK` and tool names with `TOOL_OK`.
- **Tool permissions.** Claude Code gets only the tools of the field "Tools that Claude may use". Do not add a permission bypass mode.
- **HTML safety.** Text from the models, from files, and from the tools is data. Use `textContent`, or escape it before it goes into an HTML string.
- **No external requests from the page.** The page loads only its own files. Network access goes through `curl` to doi.org.
- **Honest status text.** The interface states what it did not check. Keep the notes on the DOI check and on verification.
- **Privacy.** The repository is public. Do not commit names, e-mail addresses, home paths, tokens, artifact addresses, or text from real questions. Test data uses placeholders.

## Writing style

Interface text, prompts for the models, and documentation use plain technical English:
active voice, short sentences, one idea in each sentence, the same word for the same thing, no idioms, no em-dashes.
Model colours: Claude `#B3246E`, Gemini `#0B7D66`.

## Commits

- The repository owner is the commit author. Use the git identity of the owner's computer.
- Add the line `Co-Authored-By: Claude <noreply@anthropic.com>` when Claude wrote the change.
- Do not add a session link or other private links to a commit message or a pull request.
- Do not rewrite the history of `main` without a request from the owner.

## Not tested with the real tools

The app was developed against the mock. These paths need a test on a computer with `claude` and `agy`:

| Path | Risk |
|---|---|
| Parser for `agy models` in `loadGeminiModels()` | The real output format is unknown. |
| Parser for `claude mcp list` in `loadConnectors()` | The output format and the rule names can differ. Plugin connectors can have other internal names. |
| `permission_denials` in the JSON result of `claude -p` | The field name depends on the Claude Code version. |
| Paperpile step in `addToPaperpile()` | It is unknown whether the connector has a tool that adds a publication. |
| `agy -p` in a process without a terminal | A hang was reported for some versions. The page stops a call after 900 s. |
| Tool use of `agy -p` | It is unknown whether Gemini can search without a confirmation. |
| doi.org calls in `checkDois()` and `saveBibtex()` | Written from memory of the doi.org interface. |
| Audit and final prompts of "Verify everything" | The wording was not tuned on real model output. |
| Windows and Linux | Not tested. `prepare()` skips the shell query on Windows. |

## Known weak points

- The page markup is in a Python string of the legacy version. Move it to an HTML template in `src/`.
- `build_artifact.py` patches the markup with string replacements. A template removes the need for most of them.
- `artifact_script.js` is one file of about 800 lines. A split into modules needs a bundling step, because the artifact page must inline its script or load its own files.
- Neither model streams partial text to the page. Claude returns one JSON result. `agy -p` probably prints at the end.
