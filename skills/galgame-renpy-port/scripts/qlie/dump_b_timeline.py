#!/usr/bin/env python3
"""Dump a QLiE ABMP `.b` animation timeline (outer motion + every nested container).

The `.b` -> Ren'Py pipeline used to read only frame[0] of each layer, which
throws away the whole storyboard. This tool prints every keyframe with the
fields that actually drive the picture (time / command / slot / x / y /
display size / alpha / blend / state), plus the QLiE `gui_text` block of each
nested container (`*GUITimeLineParam`, `*GUIPreviewParam`, ...).

Usage:
    python tools/dump_b_timeline.py <file.b> [--json out.json]
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import inspect_abmp  # noqa: E402

FIELDS = (
    "time_ms",
    "command",
    "render_type",
    "slot_name",
    "x",
    "y",
    "display_width",
    "display_height",
    "alpha_1",
    "blend",
    "transition_duration_ms",
    "state_0",
)


def dump_playback(playback: dict, indent: str) -> None:
    root = playback.get("root_fields") or {}
    print(
        f"{indent}root: {root.get('width')}x{root.get('height')} "
        f"duration={root.get('duration_ms')} flags={root.get('flags')}"
    )
    gui = playback.get("gui_text") or ""
    if gui.strip():
        for line in gui.replace("\r", "").split("\n"):
            if line.strip():
                print(f"{indent}gui: {line.strip()}")
    slots = playback.get("resource_slots") or []
    print(f"{indent}slots: {[(s.get('index'), s.get('name')) for s in slots]}")
    for mi, motion in enumerate(playback.get("motions") or []):
        print(f"{indent}motion[{mi}] {motion.get('name')}")
        for li, layer in enumerate(motion.get("layers") or []):
            frames = layer.get("frames") or []
            print(f"{indent}  layer[{li}] name={layer.get('name')!r} field2={layer.get('field2')}")
            for frame in frames:
                parts = []
                for key in FIELDS:
                    value = frame.get(key)
                    if key == "alpha_1" and value == 255:
                        continue
                    if key in ("display_width", "display_height") and value == 100:
                        continue
                    if key in ("x", "y") and value == 0:
                        continue
                    if key == "blend" and value == 0:
                        continue
                    if key == "transition_duration_ms" and value == 0:
                        continue
                    if key == "state_0" and value == "default":
                        continue
                    if value is None:
                        continue
                    parts.append(f"{key}={value}")
                print(f"{indent}    t={frame.get('time_ms'):>6}  " + "  ".join(parts))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("b_file", type=pathlib.Path)
    ap.add_argument("--json", type=pathlib.Path)
    args = ap.parse_args()

    parsed = inspect_abmp.inspect_raw_b(args.b_file)
    playback = parsed.get("playback_export") or {}
    print(f"=== {args.b_file}")
    dump_playback(playback, "  ")

    for entry in parsed.get("nested_abmp_exports") or []:
        print(
            f"\n=== nested slot[{entry.get('slot_index')}] {entry.get('slot_name')!r}"
        )
        dump_playback(entry.get("playback") or {}, "  ")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(parsed, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(f"\nwrote {args.json}")


if __name__ == "__main__":
    main()
