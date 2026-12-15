<p align="center">
  <img src="assets/logo.svg" width="260" alt="Animated logo: two rams hit their heads together">
</p>

# RAM: Reason Against the Machines

RAM is a desktop app in which two AI models discuss one question and write a joint answer.
One model is Claude (through Claude Code). The other model is Gemini (through the Antigravity CLI).

RAM is a Claude artifact. You install it as an app from the Claude desktop app.
It uses the logins of the two command-line tools on your computer. It needs no API key.

## Protocol

1. **Blind first answers.** Each model answers alone. Neither model sees the other answer.
2. **Critique and revision.** Each model reads the other answer, lists errors, and revises its own answer. This step repeats up to the selected number of rounds.
3. **Stop rule.** The rounds end when both models report no remaining objections.
4. **Joint answer.** One model writes the joint answer. It lists the open disagreements and a confidence level.
5. **Review.** The other model approves the joint answer or lists its objections.

With the option "Verify everything", two stages come before the final answer:

- **Draft.** One model writes a draft of the joint answer.
- **Audit.** Both models open each cited source and give a verdict for each claim: confirmed, wrong, not supported, or not checked.

The final answer keeps only confirmed claims. Claims that no model could check go to a section "Not verified".

## Functions

| Function | Description |
|---|---|
| Model selection | Claude model aliases, and the Gemini models that `agy models` lists |
| Saved defaults | Models, rounds, and options, stored in `~/.config/ram/settings.json` |
| Academic publications only | The models may use only peer-reviewed publications as sources |
| Strict citations | Each claim needs a citation and each reply ends with a reference list |
| Verify everything | Each source is opened and checked, with an audit step |
| Tools for Claude | The list of tools and connectors that Claude Code may use without a confirmation |
| Follow-up questions | Each follow-up gets the earlier questions and joint answers as context |
| DOI check | RAM asks doi.org whether each DOI of the joint answer is registered |
| Add to Paperpile | Claude Code adds the DOIs through a Paperpile connector, if the connector has an add tool |
| BibTeX export | RAM gets the reference data from doi.org and writes a `.bib` file |
| Math | TeX formulas are rendered with MathJax |
| Transcripts | One Markdown file for each thread, in `~/Documents/RAM transcripts/` |

## Requirements

- macOS. Windows and Linux are not tested.
- The Claude desktop app, with a plan that permits desktop apps from artifacts.
- [Claude Code](https://code.claude.com), logged in. The command is `claude`.
- The Antigravity CLI, logged in. The command is `agy`.

## Install

RAM is not a downloadable binary. You publish the page as an artifact in your own Claude account.

1. Get this repository.
2. In the Claude desktop app, ask Claude to publish the folder `app/` as an artifact with the title "RAM", and to declare the capability `desktop` for it.
3. Open the artifact and select "Install as app".
4. Open RAM and allow it to run commands. RAM needs this permission to start `claude` and `agy`.

The permission is full access to the computer. Read `src/artifact_script.js` before you allow it.
Claude asks for the permission again after each new published version.

## Repository layout

| Path | Content |
|---|---|
| `app/index.html` | The built artifact page. Publish this folder. |
| `app/mathjax-tex-svg.js` | MathJax 3.2.2, unchanged |
| `src/artifact_script.js` | The page script: protocol, CLI calls, rendering |
| `src/build_artifact.py` | Builds `app/index.html` from the script and the page markup |
| `assets/logo.svg` | The animated logo of this page |
| `test/desktop_mock.js` | A mock of the Claude desktop interface for browser tests |
| `legacy/` | Earlier versions that run without the Claude desktop app |

Build the page after a change:

```
python3 src/build_artifact.py
```

The page markup and the base CSS are in the `PAGE` string of `legacy/ram_app.py`. The build script reads them from there.

## Legacy versions

| File | Description |
|---|---|
| `legacy/duet.py` | Command-line version. `python3 duet.py "Your question"` |
| `legacy/ram_app.py` | Local web server version. `python3 ram_app.py` |
| `legacy/install_ram_mac.sh` | Builds a macOS app bundle that starts `ram_app.py` |

The legacy versions have the basic protocol only. They have no source options, no follow-up questions, and no reference functions.

## Limits

- **Test status.** The app was developed against a mock of the desktop interface. Several paths were not tested with the real tools. These include the parser for `agy models`, the parser for `claude mcp list`, and the Paperpile step.
- **Source rules are instructions.** A model can still invent a reference or cite a publication that does not support the claim.
- **The DOI check confirms existence only.** It does not confirm that the publication supports the claim.
- **Tool access of Gemini.** It is not known whether `agy -p` can use a search tool without a confirmation. Without a search tool, the Gemini audit gives "not checked".
- **Quota.** Each run uses the quota of both subscriptions. A run with 2 rounds makes 4 calls for each model, plus the joint answer and the review.
- **Billing.** RAM removes inherited `CLAUDE*` and `ANTHROPIC*` environment variables before it starts the tools. Check the usage page of your plan after the first run.

Read each cited publication yourself before you use a claim in your own work.

## Contributors

| Contributor | Role |
|---|---|
| [redven](https://github.com/redven), Uderhardt Lab | Main contributor. Concept, requirements, design decisions, and tests with the real tools. |
| Claude (Anthropic), an AI model | Co-contributor. Code and documentation, written under the direction of the main contributor. |

## Licenses

- This repository has no license file for the RAM code yet.
- MathJax is under the Apache License 2.0. See `THIRD_PARTY_LICENSES/MathJax-LICENSE.txt`.
- The name is a reference to the band Rage Against the Machine. RAM has no connection to the band.
