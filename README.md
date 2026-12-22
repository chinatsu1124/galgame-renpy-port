# galgame-renpy-port

English | [简体中文](README.zh-CN.md)

An [Agent Skill](https://agentskills.io) that guides AI coding agents (Claude Code and others) through porting galgames / visual novels from their original engine to a native Ren'Py project, and packaging it for desktop, mobile and the web.

It distills full ports of fifteen titles across seven engines: YU-RIS (one title, 198 chapters and multi-track H-scene voice), QLiE (six titles in one series), Entis GLS / Cotopha (one title), KiriKiri Z (three titles, including four-language KAGEX and KAGEnvironment Steam FullHD builds), Leaf LFScript (one title), Artemis (one title) and KaGuYa ADV (two titles, Pure×Holic / Mama×Holic, including MAP branching routes and affection systems).

> The skill body (`SKILL.md`, references, templates) is written in Chinese. The description includes English keywords, so it triggers on English requests as well, and agents can read it either way.

## Contents (`skills/galgame-renpy-port/`)

- `SKILL.md`: the overall workflow, hard rules, and which reference to read at each stage.
- `references/`: format and semantics notes for each engine, how to identify an unknown engine, asset conversion, generator + runtime design, recreating the original UI, verification, packaging and the web build (including the RenPyWeb memory model), and a list of Ren'Py pitfalls.
- `templates/`: templates for an engine-semantics doc and a progress overview, plus a `progressive_download.txt` for web builds.
- `scripts/`: general-purpose tools for unpacking, decoding, off-screen smoke tests (with real exit codes), web-build patches, image prediction for runtime-driven scripts (`renpy_predict/`), an acceptance crawler + release gate (`renpy_accept/`), and a pre-delivery self-check (`selfcheck/`). See [scripts/README.md](skills/galgame-renpy-port/scripts/README.md).

## Install

```bash
npx skills add chinatsu1124/galgame-renpy-port
```

This uses the [skills](https://github.com/vercel-labs/skills) CLI, which supports Claude Code, Codex, Cursor and others. You can also copy `skills/galgame-renpy-port/` into `~/.claude/skills/` by hand.
After installing, the skill loads automatically when a conversation mentions porting a visual novel, QLiE / KiriKiri / Entis / KaGuYa, or Ren'Py porting problems.

## Getting started after installing

**1. Start the conversation.** Open your agent in an empty working folder and paste something like this (fill in the angle brackets):

```text
Use the galgame-renpy-port skill. I want to port <title> to Ren'Py 8.5.
The original game is installed at <path>; the engine is <engine name, or "unknown">.
I own this copy and have the rights holder's permission to port and distribute it.
Work in this folder. Start with stage 0: ask me what you need to decide (which edition's text and
assets, languages, R18 handling, fonts, whether you may run the original exe for comparison
screenshots). Keep a progress file up to date. Before you tell me anything is done, run
scripts/selfcheck/selfcheck.py on the project, walk through references/acceptance.md, and list
plainly what you did not verify.
```

**2. The stages you will go through** (details in `SKILL.md`):

| Stage | What happens |
|---|---|
| 0. Kick-off | Permission, which edition to use, languages, R18, fonts, whether the original can be run |
| 1. Engine | Identify the engine, unpack, restore file names, decompile system scripts, write the engine-semantics doc |
| 2. Assets | Collect and count all UI, CG, sprite, text and voice assets |
| 3. UI shell | Title, text box, save/load, settings, gallery, built from the original images and coordinates |
| 4. Story | Generate the scripts, place CGs and sprites, check key compositions first |
| 5. Audio | Voice, BGM, sound effects, system voices |
| 6. Features | Settings, auto mode, read-text colour, every way out of every screen, gallery rules |
| 7. Verify | Self-check, lint, smoke tests, crawl, save/load round trips, side-by-side with the original |
| 8. Package | Desktop, web, Android |

**3. What only you can do**

- Own the game and get permission; choose the edition, languages and R18 handling.
- Answer the agent's questions, and pick between the screenshot options it shows for look-and-feel choices (fonts, spacing, redesigned screens).
- Play the port side by side with the original. The agent can run checks, but it cannot tell whether a screen looks or feels right; the self-check report ends with the list of things to confirm by playing.
- Keep signing keys and other secrets outside the project folder, and decide when and where to publish.

**4. Run the self-check before you hand anything over** (Python 3.8+, standard library only, Windows / Linux / macOS, no network, never modifies the project):

```bash
python3 <skill dir>/scripts/selfcheck/selfcheck.py <project dir>
python3 <skill dir>/scripts/selfcheck/selfcheck.py <project dir> --sdk <Ren'Py SDK dir> --lint --smoke
```

`<skill dir>` is where the skill was installed, e.g. `~/.claude/skills/galgame-renpy-port`. It recognises Ren'Py 8.5 / 8.6 projects (full static checks; with `--sdk`, optionally Ren'Py lint and a smoke test that launches the game in a temporary copy and checks that it reaches the title screen), TyranoScript web projects (lighter checks: layout, `projectID`, save mode, size, external URLs and requests, suspicious entry points, file-name case), and older Ren'Py projects (it only tells you to upgrade to 8.5 first). It writes `selfcheck.md` (for people) and `selfcheck.json` (pass / fail / not checked per item, failures with file, line and a one-line fix) to `./selfcheck-<project>/`. Exit code: 0 all passed, 1 something failed, 2 usage error, 3 old Ren'Py. If you plan to submit the game to a hosting platform, run it before submitting; passing it does not replace the platform's own review.

## Before you use it

- Use it only for titles you own and for which you have the rights holder's permission to port and distribute.
- This repository contains no game assets, scripts, decryption keys or executables. Please don't submit any of those in issues or PRs.
- Only unpack and decompile data you legally hold on your own machine. Laws on reverse engineering differ by jurisdiction, and you are responsible for your own use.

## License

Code and docs: MIT (see [LICENSE](LICENSE)). Some unpacking scripts are ported from third-party projects; see [THIRD_PARTY.md](THIRD_PARTY.md).
