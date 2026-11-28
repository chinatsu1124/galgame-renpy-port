#!/usr/bin/env python3
"""Read Entis Cotopha (.csx) image references without running the engine."""

import argparse
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import struct


U32 = struct.Struct("<I")
I32 = struct.Struct("<i")
F64 = struct.Struct("<d")
RECORD = struct.Struct("<8sII")
MAGIC = b"Entis\x1a\0\0"
HEADER_SIZE = 0x40
STRING_INDEX = 0x80000000

# Opcode order as found in one engine build's dispatch table; verify against your target exe.
OPS = (
    "declare", "drop", "push", "store", "function", "throw", "jump",
    "branch", "call", "return", "member", "index", "arithmetic", "unary", "compare",
)
REFS = {1: "local", 2: "object_scope", 3: "global", 4: "data"}
SCENARIO = re.compile(r"sc[0-9]+_[A-Z0-9_]+", re.IGNORECASE)
BACKGROUND = re.compile(r"B[0-9]{2}[a-z][a-z0-9_]*", re.IGNORECASE)
OPERATORS = {
    12: ("+", "-", "*", "/", "%", "&", "|", "^", "&&", "||"),
    13: ("+", "-", "~", "!"),
    14: ("!=", "==", "<", "<=", ">", ">="),
}
CALL_CATEGORIES = {
    "background": ("SetCgRGB",),
    "sprite": ("SetBustup", "BustupClear", "BustupLeave", "BustupMove", "Jump", "Down", "Shake"),
    "bgm": ("ScPlayBgm", "ScStopBgm", "ScPauseBgm", "ScRestartBgm", "PlayBgm", "StopBgm"),
    "se": ("ScPlaySe", "ScStopSe", "ScPlayEnvSe", "ScStopEnvSe"),
    "voice": ("ScPlayVoice", "PlayVoice", "ScWaitVoice", "WaitVoice"),
    "choice": ("AddSelect", "StartSelect", "ChkSelect"),
    "dialogue": ("Talk", "Mess"),
    "wait": ("Hitret", "HitretNewPage", "ScWait", "WaitScroll", "HitWait"),
    "transition": ("Transition", "BlackOut", "WhiteOut", "EyeCatchEnter", "Flush", "Update"),
    "scenario": ("ScenarioEnter", "Change"),
}
CALL_CATEGORY = {name: category for category, names in CALL_CATEGORIES.items() for name in names}


class FormatError(ValueError):
    """A field does not fit the observed Cotopha image format."""


class Reader:
    def __init__(self, data, start=0, end=None, section="file", base=0, strings=None):
        self.data = data
        self.start = start
        self.pos = start
        self.end = len(data) if end is None else end
        self.section = section
        self.base = base
        self.strings = strings if strings is not None else []

    def fail(self, message):
        raise FormatError(f"{self.section}+0x{self.pos:x}: {message}")

    def take(self, count):
        start = self.pos
        if count > self.end - start:
            self.fail(f"need {count} bytes, have {self.end - start}")
        self.pos += count
        return self.data[start:self.pos]

    def byte(self):
        if self.pos == self.end:
            self.fail("missing byte")
        self.pos += 1
        return self.data[self.pos - 1]

    def number(self, fmt):
        if fmt.size > self.end - self.pos:
            self.fail(f"missing {fmt.size}-byte field")
        value = fmt.unpack_from(self.data, self.pos)[0]
        self.pos += fmt.size
        return value

    def uint(self):
        return self.number(U32)

    def count(self, min_size):
        count = self.uint()
        if count > (self.end - self.pos) // min_size:
            self.fail(f"count {count} exceeds available records")
        return count

    def string(self, role, pool=None):
        offset = self.pos
        length = self.uint()
        if pool is not None and length == STRING_INDEX:
            index = self.uint()
            if index >= len(pool):
                self.fail(f"invalid conststr index {index}")
            value = pool[index]
        else:
            index = None
            raw = self.take(2 * length)
            try:
                value = raw.decode("utf-16le")
            except UnicodeDecodeError as exc:
                self.fail(f"invalid UTF-16LE at +0x{offset:x}: {exc}")
        entry = {"section": self.section, "offset": offset + self.base,
                 "role": role, "text": value}
        if index is not None:
            entry["conststr_index"] = index
        self.strings.append(entry)
        return value

    def finish(self):
        if self.pos != self.end:
            self.fail(f"{self.end - self.pos} unconsumed bytes")


def scalar(reader, tag, role, pool=None):
    if tag in (0, 6):
        return reader.string(role, pool)
    if tag == 4:
        return reader.number(I32)
    if tag == 5:
        value = reader.number(F64)
        return value if math.isfinite(value) else repr(value)
    if tag in (1, 2, 3):
        return None
    reader.fail(f"unknown immediate type 0x{tag:02x}")


def serialized_value(reader, role):
    tag = reader.uint()
    if tag == 2:
        value = [serialized_value(reader, role) for _ in range(reader.count(4))]
    else:
        value = scalar(reader, tag, role)
    return {"type": tag, "value": value}


@dataclass
class Image:
    code: bytes
    base: int
    functions: dict
    initializers: list
    globals: list
    data: list
    conststr: list
    strings: list
    metadata: dict


def parse_csx(raw):
    reader = Reader(raw)
    if reader.take(8) != MAGIC:
        reader.fail("missing Entis signature")
    version_word = reader.uint()
    reserved = reader.uint()
    image_type = reader.take(40).rstrip(b"\0")
    if image_type != b"Cotopha Image file":
        reader.fail(f"unsupported image type {image_type!r}")
    section_bytes = reader.uint()
    header_flags = reader.uint()
    reader.end = HEADER_SIZE + section_bytes
    if reader.end > len(raw):
        reader.fail("declared image extends past EOF")
    if any(raw[reader.end:]):
        reader.fail("nonzero data after declared image")

    sections = {}
    section_readers = {}
    strings = []
    while reader.pos < reader.end:
        header_offset = reader.pos
        raw_name, size, flags = RECORD.unpack(reader.take(RECORD.size))
        try:
            name = raw_name.rstrip(b" ").decode("ascii")
        except UnicodeDecodeError:
            reader.fail(f"invalid section name {raw_name!r}")
        if not name or name in sections:
            reader.fail(f"invalid or duplicate section {name!r}")
        payload = reader.pos
        section_readers[name] = Reader(
            reader.take(size), section=name, base=payload, strings=strings
        )
        sections[name] = {"header_offset": header_offset, "offset": payload,
                          "size": size, "flags": flags}

    required = {"image", "function", "global", "data", "conststr", "linkinf"}
    if missing := required.difference(sections):
        reader.fail(f"missing sections: {', '.join(sorted(missing))}")
    code = section_readers["image"].data
    base = sections["image"]["offset"]

    table = section_readers["function"]
    initializers = [table.uint() for _ in range(table.count(4))]
    function_flags = table.uint()
    functions = {}
    for _ in range(table.count(8)):
        offset = table.uint()
        name = table.string("function_name")
        if name in functions:
            table.fail(f"duplicate function {name!r}")
        functions[name] = offset
    table.finish()
    if any(offset >= len(code) for offset in (*initializers, *functions.values())):
        table.fail("function entry outside image")

    table = section_readers["global"]
    globals_ = []
    for _ in range(table.count(8)):
        name = table.string("global_name")
        globals_.append({"name": name, **serialized_value(table, "global_value")})
    table.finish()

    table = section_readers["data"]
    data = []
    for _ in range(table.count(8)):
        name = table.string("data_name")
        count_or_flags = table.uint()
        if count_or_flags & 0x80000000:
            data.append({"name": name, "flags": count_or_flags,
                         **serialized_value(table, "data_value")})
        else:
            if count_or_flags > (table.end - table.pos) // 8:
                table.fail(f"data array count {count_or_flags} exceeds section")
            items = []
            for _ in range(count_or_flags):
                key = table.string("data_key")
                items.append({"key": key, **serialized_value(table, "data_value")})
            data.append({"name": name, "items": items})
    table.finish()

    table = section_readers["conststr"]
    conststr = []
    for _ in range(table.count(8)):
        value = table.string("constant_pool")
        references = [table.uint() for _ in range(table.count(4))]
        conststr.append({"text": value, "references": references})
    table.finish()

    table = section_readers["linkinf"]
    # Both reference builds have two empty lists with an extra zero word each.
    # Preserve the words if another image populates this section.
    linkinf = [table.uint() for _ in range(table.end // 4)]
    table.finish()
    metadata = {
        "sha256": sha256(raw).hexdigest(),
        "header": {"magic": MAGIC.decode("ascii"), "image_type": image_type.decode("ascii"),
                   "size": HEADER_SIZE, "version_word": version_word, "reserved": reserved,
                   "flags": header_flags, "section_bytes": section_bytes,
                   "file_bytes": len(raw), "trailing_zero_bytes": len(raw) - reader.end},
        "sections": sections,
        "function_table_flags": function_flags,
        "initializer_offsets": initializers,
        "global": globals_,
        "data": data,
        "conststr": conststr,
        "linkinf_words": linkinf,
    }
    return Image(code, base, functions, initializers, globals_, data, conststr, strings, metadata)


@dataclass(slots=True)
class Instruction:
    offset: int
    end: int
    opcode: int
    fields: dict


def instruction(reader, pool, global_names, data_names):
    start = reader.pos
    op = reader.byte()
    if op >= len(OPS):
        reader.fail(f"unknown opcode 0x{op:02x}")
    fields = {}
    if op == 0:
        scope, tag = reader.byte(), reader.byte()
        fields = {"scope": scope, "type": tag}
        if tag == 0:
            fields["class"] = reader.string("type_name", pool)
        fields["name"] = reader.string("variable_name", pool)
    elif op == 2:
        mode, tag = reader.byte(), reader.byte()
        fields = {"mode": mode, "type": tag}
        if mode == 0:
            offset = reader.pos
            fields["value"] = scalar(reader, tag, "literal" if tag == 6 else "type_name", pool)
            if tag in (0, 6):
                fields["string_offset"] = reader.base + offset
        elif mode in REFS:
            if tag == 4:
                index = reader.uint()
                fields["index"] = index
                names = global_names if mode == 3 else data_names if mode == 4 else ()
                if index < len(names):
                    fields["name"] = names[index]
            elif tag == 6:
                fields["name"] = reader.string("reference_name", pool)
            elif tag != 1:
                reader.fail(f"unknown reference type 0x{tag:02x}")
        else:
            reader.fail(f"unknown reference mode 0x{mode:02x}")
    elif op == 4:
        name = reader.string("image_function_name", pool)
        count = reader.uint()
        fields = {"name": name}
        if count == 0xFFFFFFFF:
            if reader.byte() != 0:
                reader.fail("expected block marker 00")
            distance = reader.number(I32)
            fields.update(distance=distance, target=reader.pos + distance)
        else:
            if count > (reader.end - reader.pos) // 5:
                reader.fail(f"parameter count {count} exceeds function")
            params = []
            for _ in range(count):
                tag = reader.byte()
                param = {"type": tag}
                if tag == 0:
                    param["class"] = reader.string("type_name", pool)
                param["name"] = reader.string("parameter_name", pool)
                params.append(param)
            fields["parameters"] = params
    elif op in (6, 7):
        if op == 7:
            flag = reader.byte()
            fields = {"flag": flag, "condition": "true" if flag else "false"}
        distance = reader.number(I32)
        fields.update(distance=distance, target=reader.pos + distance)
    elif op == 8:
        mode = reader.byte()
        argc = reader.uint()
        if argc > reader.end - reader.start:
            reader.fail(f"argument count {argc} exceeds function size")
        name = reader.string("call_name", pool)
        fields = {"mode": mode, "argc": argc, "name": name}
    elif op == 10:
        tag = reader.byte()
        if tag not in (4, 6):
            reader.fail(f"unknown member selector type 0x{tag:02x}")
        fields = {"type": tag, "member": scalar(reader, tag, "member_name", pool)}
    elif op in (3, 9, 12, 13, 14):
        selector = reader.byte()
        fields["subcode"] = selector
        operators = OPERATORS.get(op, ())
        if op == 3:
            operators = OPERATORS[12]
        if selector < len(operators):
            fields["operator"] = operators[selector] + ("=" if op == 3 else "")
        elif op == 3 and selector == 0xff:
            fields["operator"] = "="
    return Instruction(start, reader.pos, op, fields)


@dataclass
class Function:
    name: str
    labels: list
    offset: int
    end: int
    instructions: list
    error: str | None = None


def disassemble(image):
    labels = {}
    for name, offset in image.functions.items():
        labels.setdefault(offset, []).append(name)
    for offset in image.initializers:
        labels.setdefault(offset, []).append(f"@Initialize_{offset:08x}")
    offsets = sorted(labels)
    if not offsets or offsets[0] != 0:
        offsets.insert(0, 0)
        labels[0] = ["@image_start"]
    offsets.append(len(image.code))
    pool = [entry["text"] for entry in image.conststr]
    globals_ = [entry["name"] for entry in image.globals]
    data = [entry["name"] for entry in image.data]
    for start, end in zip(offsets, offsets[1:]):
        names = labels[start]
        function = Function(names[0], names, start, end, [])
        reader = Reader(image.code, start, end, "image", image.base, image.strings)
        while reader.pos < end:
            pos = reader.pos
            string_count = len(image.strings)
            try:
                item = instruction(reader, pool, globals_, data)
                if pos == start and names[0] != "@image_start":
                    expected = "@Initialize" if names[0].startswith("@Initialize_") else names[0]
                    if item.opcode != 4 or item.fields["name"] != expected:
                        reader.fail(f"function prologue for {expected!r} does not match table")
            except FormatError as exc:
                del image.strings[string_count:]
                function.error = f"0x{pos:x}: {exc}"
                break
            function.instructions.append(item)
        yield function


def pop_values(stack, count):
    if count == 0:
        return []
    values = stack[-count:]
    del stack[-count:]
    return [None] * (count - len(values)) + values


def value_of(item):
    if item is None:
        return {"unknown": "stack input"}
    fields = item.fields
    if item.opcode == 2:
        mode = fields["mode"]
        if mode == 0:
            if fields["type"] in (4, 5, 6):
                return fields["value"]
            if fields["type"] == 0:
                return {"new": fields["value"]}
            return {"constant_type": fields["type"]}
        ref = {"ref": REFS[mode]}
        if "index" in fields:
            ref["index"] = fields["index"]
        if "name" in fields:
            ref["name"] = fields["name"]
        return ref
    return {"result_of": item.offset}


def recover_arguments(function, scenarios):
    """Annotate calls and branches using the operand stack within each block."""
    targets = {item.fields["target"] for item in function.instructions if "target" in item.fields}
    stack = []
    for item in function.instructions:
        if item.offset in targets:
            stack.clear()
        op, fields = item.opcode, item.fields
        if op == 2:
            stack.append(item)
        elif op == 8:
            sources = pop_values(stack, fields["argc"])
            if None in sources:
                fields["incomplete_args"] = True
            if fields["mode"] == 2 and sources:
                fields["receiver"] = value_of(sources.pop(0))
            args = [value_of(source) for source in sources]
            fields["args"] = args
            string_offsets = [
                source.fields.get("string_offset") if source is not None else None
                for source in sources
            ]
            if any(offset is not None for offset in string_offsets):
                fields["arg_string_offsets"] = string_offsets
            name = fields["name"]
            category = CALL_CATEGORY.get(name)
            first = args[0] if args else None
            if name == "SetCg":
                is_background = isinstance(first, str) and (
                    BACKGROUND.fullmatch(first) or first.upper() in {"BLACK", "WHITE"}
                )
                category = "background" if is_background else "cg"
            if category is not None:
                fields["category"] = category
            if name == "Change" and isinstance(first, str):
                if target := scenarios.get(first.casefold()):
                    fields["target_function"], fields["scenario_offset"] = target
                elif first.upper() == "EXIT_SCENARIO":
                    fields["scenario_exit"] = True
            stack.append(item)
        elif op == 7:
            fields["test"] = value_of(pop_values(stack, 1)[0])
        elif op in (1, 3, 10, 11, 12, 13, 14):
            count = 2 if op in (11, 12, 14) else 1
            sources = pop_values(stack, count)
            if op in (10, 11, 12, 13, 14):
                fields["operands"] = [value_of(source) for source in sources]
                stack.append(item)
        elif op in (4, 5, 6, 9):
            stack.clear()


def location(item, base):
    return {"offset": item.offset, "file_offset": base + item.offset}


def literal_offset(item, index):
    offsets = item.fields.get("arg_string_offsets")
    return offsets[index] if offsets else None


def extract_talk(function, base):
    """Read the scenario wrappers, keeping message pages and menu branch edges."""
    records = []
    active = None
    pending = []
    menu = []
    for index, item in enumerate(function.instructions):
        if item.opcode != 8 or item.fields["mode"] != 5:
            continue
        name, args = item.fields["name"], item.fields["args"]
        position = {"function": function.name, **location(item, base)}
        if name == "Talk" and len(args) == 2:
            raw_name, voice = args
            speaker = raw_name.replace("\0", "") if isinstance(raw_name, str) else None
            active = {
                "kind": "dialogue", **position, "origin": "Talk",
                "speaker": speaker if speaker != "心の声" else None,
                "speaker_label": speaker, "speaker_string_offset": literal_offset(item, 0),
                "voice": voice if isinstance(voice, str) and voice else None,
                "voice_string_offset": literal_offset(item, 1),
                "segments": [], "hitret_id": None, "hitret_offset": None,
            }
            records.append(active)
        elif name == "Mess" and len(args) == 1:
            if active is None:
                active = {
                    "kind": "dialogue", **position, "origin": "Mess",
                    "speaker": None, "speaker_label": None, "voice": None,
                    "segments": [], "hitret_id": None, "hitret_offset": None,
                }
                records.append(active)
            active["segments"].append({
                **location(item, base), "string_offset": literal_offset(item, 0),
                "text": args[0] if isinstance(args[0], str) else None,
            })
        elif name in ("Hitret", "HitretNewPage") and active is not None:
            active["hitret_id"] = args[0] if args and isinstance(args[0], int) else None
            active["hitret_offset"] = item.offset
            active = None
        elif name == "AddSelect" and len(args) == 2:
            option = {
                "kind": "choice", **position, "text": args[0], "flag": args[1],
                "string_offset": literal_offset(item, 0),
            }
            pending.append(option)
            records.append(option)
        elif name == "StartSelect":
            menu, pending = pending, []
            for option_index, option in enumerate(menu, 1):
                option.update(menu_offset=item.offset, index=option_index)
        elif name == "ChkSelect" and args and isinstance(args[0], int) and 1 <= args[0] <= len(menu):
            if index + 1 == len(function.instructions):
                continue
            branch = function.instructions[index + 1]
            if branch.opcode == 7:
                match, otherwise = branch.end, branch.fields["target"]
                if branch.fields["flag"]:
                    match, otherwise = otherwise, match
                menu[args[0] - 1].update(
                    test_offset=item.offset, branch_offset=branch.offset,
                    on_match_offset=match, otherwise_offset=otherwise,
                )
    line_index = 0
    for record in records:
        if record["kind"] == "dialogue":
            record["line_index"] = line_index
            record["text"] = "".join(
                entry["text"].replace("\0", "") for entry in record["segments"]
                if entry["text"] is not None
            )
            line_index += 1
    return records


def unknown_variant(item):
    op, fields = item.opcode, item.fields
    if op == 4 and not fields["name"]:
        return "04 anonymous prologue"
    if op == 8 and fields["mode"] not in (2, 5):
        return f"08 mode {fields['mode']:02x}"
    if op == 9 and fields["subcode"] not in (0, 1):
        return f"09 subcode {fields['subcode']:02x}"
    if op in (3, 12, 13, 14) and "operator" not in fields:
        return f"{op:02x} subcode {fields['subcode']:02x}"
    return None


def json_file(path, value):
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def json_array(path, entries):
    """Write a JSON array with one record per line for incremental inspection."""
    encoder = json.JSONEncoder(ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write("[")
        delimiter = "\n"
        for entry in entries:
            stream.write(delimiter)
            stream.write(encoder.encode(entry))
            delimiter = ",\n"
        stream.write("\n]\n")


def dump_image(image, output):
    output.mkdir(parents=True, exist_ok=True)
    scenarios = {
        name.casefold(): (name, offset) for name, offset in image.functions.items()
        if SCENARIO.fullmatch(name)
    }
    coverage = Counter()
    opcodes = Counter()
    calls = Counter()
    anomalies = {}
    unknown_spans = []
    bad_targets = []
    talk = []
    encoder = json.JSONEncoder(ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    with (output / "disasm.jsonl").open("w", encoding="utf-8", newline="\n") as stream:
        for function in disassemble(image):
            recover_arguments(function, scenarios)
            is_scenario = function.name.casefold() in scenarios
            if is_scenario:
                talk.extend(extract_talk(function, image.base))
            starts = {item.offset for item in function.instructions} | {function.end}
            coverage["functions"] += 1
            if function.error is None:
                coverage["complete_functions"] += 1
                if function.name in image.functions:
                    coverage["complete_named_functions"] += 1
            for item in function.instructions:
                coverage["decoded_bytes"] += item.end - item.offset
                opcodes[f"{item.opcode:02x} {OPS[item.opcode]}"] += 1
                fields = item.fields
                target = fields.get("target")
                if target is not None:
                    coverage["relative_targets"] += 1
                    if target not in starts:
                        bad_targets.append({"function": function.name, "offset": item.offset,
                                            "target": target})
                if item.opcode == 8:
                    calls[fields["name"]] += 1
                    coverage["calls"] += 1
                    coverage["calls_with_stack_gaps"] += bool(fields.get("incomplete_args"))
                    coverage["scenario_calls"] += is_scenario
                    coverage["scenario_calls_with_stack_gaps"] += (
                        is_scenario and bool(fields.get("incomplete_args"))
                    )
                if variant := unknown_variant(item):
                    detail = anomalies.setdefault(variant, {
                        "count": 0, "first_offset": item.offset, "function": function.name,
                    })
                    detail["count"] += 1
            disasm = {
                "function": function.name, "labels": function.labels, "offset": function.offset,
                "end": function.end, "file_offset": image.base + function.offset,
                "instructions": [
                    {"offset": item.offset, "size": item.end - item.offset, "opcode": item.opcode,
                     "op": OPS[item.opcode], **item.fields}
                    for item in function.instructions
                ],
            }
            if function.error is not None:
                start = function.instructions[-1].end if function.instructions else function.offset
                unknown = {
                    "function": function.name, "offset": start, "end": function.end,
                    "error": function.error,
                }
                unknown_spans.append(unknown)
                disasm["undecoded"] = {**unknown, "hex": image.code[start:function.end].hex()}
            stream.write(encoder.encode(disasm) + "\n")

    statistics = {
        "image_bytes": len(image.code),
        "named_functions": len(image.functions),
        "initializer_entries": len(image.initializers),
        "scenario_functions": len(scenarios),
        **coverage,
        "opcodes": dict(sorted(opcodes.items())),
        "unknown_instruction_spans": unknown_spans,
        "invalid_relative_targets": bad_targets,
        "semantics_pending": anomalies,
        "call_counts": dict(sorted(calls.items())),
        "string_occurrences": len(image.strings),
        "dialogue": sum(entry["kind"] == "dialogue" for entry in talk),
        "voiced_dialogue": sum(bool(entry.get("voice")) for entry in talk),
        "choices": sum(entry["kind"] == "choice" for entry in talk),
    }
    image.strings.sort(key=lambda entry: entry["offset"])
    json_file(output / "functions.json", image.functions)
    json_array(output / "strings.json", image.strings)
    json_array(output / "talk.json", talk)
    json_file(output / "sections.json", {**image.metadata, "coverage": statistics})
    return statistics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="input .csx file")
    parser.add_argument("--out", type=Path, required=True, help="dump directory")
    args = parser.parse_args()
    try:
        image = parse_csx(args.file.read_bytes())
        stats = dump_image(image, args.out)
    except (OSError, FormatError, RecursionError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")
    print(
        f"{stats['complete_functions']}/{stats['functions']} functions, "
        f"{stats['decoded_bytes']}/{stats['image_bytes']} image bytes, "
        f"{stats['dialogue']} dialogue, {stats['choices']} options, "
        f"{stats['voiced_dialogue']} voiced"
    )


if __name__ == "__main__":
    main()
