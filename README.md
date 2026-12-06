# galgame-renpy-port

English | [简体中文](README.zh-CN.md)

An [Agent Skill](https://agentskills.io) that guides AI coding agents (Claude Code and others) through porting galgames / visual novels from their original engine to a native Ren'Py project, and packaging it for desktop, mobile and the web.

It distills full ports of thirteen titles across six engines: YU-RIS (one title, 198 chapters and multi-track H-scene voice), QLiE (six titles in one series), Entis GLS / Cotopha (one title), KiriKiri Z (three titles, including four-language KAGEX and KAGEnvironment Steam FullHD builds), Leaf LFScript (one title) and Artemis (one title).

> The skill body (`SKILL.md`, references, templates) is written in Chinese. The description includes English keywords, so it triggers on English requests as well, and agents can read it either way.

## Contents (`skills/galgame-renpy-port/`)

- `SKILL.md`: the overall workflow, hard rules, and which reference to read at each stage.
- `references/`: format and semantics notes for each engine, how to identify an unknown engine, asset conversion, generator + runtime design, recreating the original UI, verification, packaging and the web build (including the RenPyWeb memory model), and a list of Ren'Py pitfalls.
- `templates/`: templates for an engine-semantics doc and a progress overview, plus a `progressive_download.txt` for web builds.
- `scripts/`: general-purpose tools for unpacking, decoding, off-screen smoke tests (with real exit codes), web-build patches, image prediction for runtime-driven scripts (`renpy_predict/`), and an acceptance crawler + release gate (`renpy_accept/`). See [scripts/README.md](skills/galgame-renpy-port/scripts/README.md).

## Install

```bash
npx skills add chinatsu1124/galgame-renpy-port
```

This uses the [skills](https://github.com/vercel-labs/skills) CLI, which supports Claude Code, Codex, Cursor and others. You can also copy `skills/galgame-renpy-port/` into `~/.claude/skills/` by hand.
After installing, the skill loads automatically when a conversation mentions porting a visual novel, QLiE / KiriKiri / Entis, or Ren'Py porting problems.

## Before you use it

- Use it only for titles you own and for which you have the rights holder's permission to port and distribute.
- This repository contains no game assets, scripts, decryption keys or executables. Please don't submit any of those in issues or PRs.
- Only unpack and decompile data you legally hold on your own machine. Laws on reverse engineering differ by jurisdiction, and you are responsible for your own use.

## License

Code and docs: MIT (see [LICENSE](LICENSE)). Some unpacking scripts are ported from third-party projects; see [THIRD_PARTY.md](THIRD_PARTY.md).
