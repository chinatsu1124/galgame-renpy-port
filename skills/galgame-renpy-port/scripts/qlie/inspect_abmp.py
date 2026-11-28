import argparse
import json
import re
import struct
from pathlib import Path
from io import BytesIO


RAW_MARKERS = [
    b"abmp",
    b"abdata",
    b"abimage",
    b"abimgdat",
    b"ablayer",
    b"abmotion",
    b"absound",
    b"absnddat",
    b"TimeLine",
    b"Preview",
    b"GUIPar",
    b"GUITimeLinePar",
    b"GUIPreviewPar",
]

ABMP_SECTION_MAGICS = {
    b"abdata10\x00\x00\x00\x00\x00\x00\x00\x00",
    b"abdata11\x00\x00\x00\x00\x00\x00\x00\x00",
    b"abdata12\x00\x00\x00\x00\x00\x00\x00\x00",
    b"abdata13\x00\x00\x00\x00\x00\x00\x00\x00",
    b"abdata14\x00\x00\x00\x00\x00\x00\x00\x00",  # engine exe (v3.1 era) FUN_00593b94 → FUN_00594e94
    # late engine builds：wide root name + 4*u32 (flags,w,h,duration) + wide gui；
    # motion 为 abmotion12、layer 为 ablayer25（字节级反推，2026-11-24，见 parse_1pc_abmp_stream 注释）
    b"abdata15\x00\x00\x00\x00\x00\x00\x00\x00",
    b"abimage10\x00\x00\x00\x00\x00\x00\x00",
    b"absound10\x00\x00\x00\x00\x00\x00\x00",
}

ABMP_RESOURCE_MAGICS = {
    b"abimgdat10\x00\x00\x00\x00\x00\x00",
    b"abimgdat11\x00\x00\x00\x00\x00\x00",
    b"abimgdat12\x00\x00\x00\x00\x00\x00",
    b"abimgdat13\x00\x00\x00\x00\x00\x00",
    b"abimgdat14\x00\x00\x00\x00\x00\x00",
    b"abimgdat15\x00\x00\x00\x00\x00\x00",  # engine exe (v3.1 era) FUN_0059838c
    b"absnddat10\x00\x00\x00\x00\x00\x00",
    b"absnddat11\x00\x00\x00\x00\x00\x00",
    b"absnddat12\x00\x00\x00\x00\x00\x00",  # engine exe (v3.1 era) FUN_00596300
}

# Engine-verified per-version resource entry layouts (engine exe (v3.1 era) readers):
#   abimgdat10..14 share FUN_00597f5c, cumulative fields:
#     v10: name + u8 fmt + u32 size
#     v11: + name2            v12: + 2×u32   v13: + 1×u32   v14: + 0x40 bytes
#   abimgdat15 (FUN_0059838c): u32 + wide name + name2 + u8 fmt
#                              + 3×u32 + u8 + u32 + u32 size
#   absnddat10/11 (FUN_005960e8): name [+ name2 for v11] + u8 fmt + u32 size
#   absnddat12 (FUN_00596300):  u32 + wide name + name2 + u8 fmt + u32 size
_RESOURCE_WIDE_NAME = {
    b"abimgdat15\x00\x00\x00\x00\x00\x00",
    b"absnddat12\x00\x00\x00\x00\x00\x00",
}
_RESOURCE_LEADING_U32 = _RESOURCE_WIDE_NAME  # u32 before the wide name
_RESOURCE_HAS_NAME2 = {
    b"abimgdat11\x00\x00\x00\x00\x00\x00",
    b"abimgdat12\x00\x00\x00\x00\x00\x00",
    b"abimgdat13\x00\x00\x00\x00\x00\x00",
    b"abimgdat14\x00\x00\x00\x00\x00\x00",
    b"abimgdat15\x00\x00\x00\x00\x00\x00",
    b"absnddat11\x00\x00\x00\x00\x00\x00",
    b"absnddat12\x00\x00\x00\x00\x00\x00",
}
# Fixed bytes between the format byte and the u32 data size.
_RESOURCE_POST_FMT_SKIP = {
    b"abimgdat12\x00\x00\x00\x00\x00\x00": 8,            # 2×u32
    b"abimgdat13\x00\x00\x00\x00\x00\x00": 12,           # 3×u32
    b"abimgdat14\x00\x00\x00\x00\x00\x00": 12 + 0x40,    # 3×u32 + 64
    b"abimgdat15\x00\x00\x00\x00\x00\x00": 12 + 1 + 4,   # 3×u32 + u8 + u32
}

TEXT_MARKERS = [
    "abmp",
    "abdata",
    "abimage",
    "abimgdat",
    "ablayer",
    "abmotion",
    "absound",
    "absnddat",
    "TimeLine",
    "Preview",
    "GUIPar",
    "GUITimeLinePar",
    "GUIPreviewPar",
    "layer18",
    "motion10",
]

GUI_KEY_RE = re.compile(r"\*?(GUI(?:TimeLinePar|PreviewPar|Par))")
CP932_TEXT_RE = re.compile(
    r"[A-Za-z0-9_\- ,./:+()$%!'?]{2,}|"
    r"[ぁ-んァ-ヶ一-龯ー、。，．・！？「」『』（）…％]{2,}"
)


def all_positions(data: bytes, needle: bytes) -> list[int]:
    positions = []
    start = 0
    while True:
        pos = data.find(needle, start)
        if pos < 0:
            break
        positions.append(pos)
        start = pos + 1
    return positions


def printable_ascii_runs(data: bytes, min_len: int = 4) -> list[dict]:
    runs = []
    start = None
    for i, b in enumerate(data):
        if 32 <= b <= 126:
            if start is None:
                start = i
        else:
            if start is not None and i - start >= min_len:
                text = data[start:i].decode("ascii", "ignore")
                runs.append({"offset": start, "text": text})
            start = None
    if start is not None and len(data) - start >= min_len:
        text = data[start:].decode("ascii", "ignore")
        runs.append({"offset": start, "text": text})
    return runs


def summarize_runs(runs: list[dict]) -> list[dict]:
    seen = set()
    out = []
    for run in runs:
        text = run["text"]
        if text not in seen:
            seen.add(text)
            out.append(run)
    return out


def decode_cp932_window(data: bytes, start: int, end: int) -> str:
    chunk = data[start:end]
    try:
        return chunk.decode("cp932", "ignore")
    except LookupError:
        return chunk.decode("shift_jis", "ignore")


def decode_cp932_text(data: bytes) -> str:
    try:
        return data.decode("cp932", "ignore")
    except LookupError:
        return data.decode("shift_jis", "ignore")


def hex_window(data: bytes, offset: int, radius: int = 48) -> dict:
    start = max(0, offset - radius)
    end = min(len(data), offset + radius)
    chunk = data[start:end]
    return {
        "start": start,
        "end": end,
        "hex": chunk.hex(" "),
        "ascii": "".join(chr(b) if 32 <= b <= 126 else "." for b in chunk),
        "cp932": decode_cp932_window(data, start, end),
    }


def read_u32_le(data: bytes, offset: int) -> int | None:
    if offset + 4 > len(data):
        return None
    return struct.unpack_from("<I", data, offset)[0]


def decode_1pc(data: bytes) -> dict:
    if len(data) < 12 or data[:4] != b"1PC\xff":
        raise ValueError("Not a 1PC stream.")

    stream = BytesIO(data)
    stream.read(4)
    use_short_size = struct.unpack("<I", stream.read(4))[0] > 0
    output_size = struct.unpack("<I", stream.read(4))[0]
    output = bytearray()

    while stream.tell() < len(data) and len(output) < output_size:
        dict1 = list(range(256))
        dict2 = [0] * 256

        d = 0
        while d < 256:
            raw = stream.read(1)
            if not raw:
                break
            c = raw[0]
            if c > 0x7F:
                d += c - 0x7F
                c = 0
                if d >= 256:
                    break

            for _ in range(c + 1):
                entry_raw = stream.read(1)
                if not entry_raw:
                    break
                entry = entry_raw[0]
                dict1[d] = entry
                if entry != d:
                    ref_raw = stream.read(1)
                    if not ref_raw:
                        break
                    dict2[d] = ref_raw[0]
                d += 1
                if d >= 256:
                    break

        size_fmt = "<H" if use_short_size else "<I"
        size_len = 2 if use_short_size else 4
        encoded_len_raw = stream.read(size_len)
        if len(encoded_len_raw) != size_len:
            break
        bytes_left = struct.unpack(size_fmt, encoded_len_raw)[0]

        stack: list[int] = []
        while len(output) < output_size:
            if stack:
                value = stack.pop()
            else:
                if bytes_left == 0:
                    break
                chunk = stream.read(1)
                if not chunk:
                    break
                bytes_left -= 1
                value = chunk[0]

            if dict1[value] == value:
                output.append(value)
            else:
                stack.append(dict2[value])
                stack.append(dict1[value])

    return {
        "use_short_size": use_short_size,
        "declared_output_size": output_size,
        "actual_output_size": len(output),
        "data": bytes(output),
    }


def read_lp_string(data: bytes, offset: int) -> tuple[str, int]:
    if offset + 2 > len(data):
        raise ValueError("Truncated length-prefixed string.")
    length = struct.unpack_from("<H", data, offset)[0]
    offset += 2
    if offset + length > len(data):
        raise ValueError("Truncated length-prefixed string payload.")
    text = decode_cp932_text(data[offset : offset + length])
    return text, offset + length


def read_lp_string_wide(data: bytes, offset: int) -> tuple[str, int]:
    """Wide variant of the engine's `_LoadString` (engine exe (v3.1 era) FUN_004e0e04):
    i16 char COUNT followed by count*2 bytes of UTF-16LE. Used by the
    abmotion11 / ablayer22 / abimgdat15 / absnddat12 readers (flag=0)."""
    if offset + 2 > len(data):
        raise ValueError("Truncated length-prefixed wide string.")
    length = struct.unpack_from("<H", data, offset)[0]
    offset += 2
    byte_len = length * 2
    if offset + byte_len > len(data):
        raise ValueError("Truncated length-prefixed wide string payload.")
    text = data[offset : offset + byte_len].decode("utf-16-le", errors="replace")
    return text, offset + byte_len


_RECORD_SCHEMA_DOC = """\
ablayer18 record layout (0xA2 = 162 bytes), as recovered from an early engine exe
disassembly via IDA Pro (functions referenced below; image base 0x400000):

  +0x00 u32   time_ms                            sub_4F32C0 init, sub_4EE884 preserve
  +0x04 u8    render_type (a.k.a. command)       sub_4EAB78 dispatch, sub_4E9BD0 switch
  +0x05 u8    render_subvariant                  sub_4E870C ABMP7→modern map
  +0x06 u16   slot_or_variant                    sub_4F0180 reads as u16 packed
  +0x08 u16   interp_a [interpolatable]          sub_4F0180 sub_4EF0C8 (group 1)
  +0x0A u16   interp_b [interpolatable]
  +0x0C u16   interp_c [interpolatable]
  +0x0E u16   interp_d [interpolatable]
  +0x10..+0x17 reserved (zero-filled at init)
  +0x18 s16   x                                  sub_4F0180 sub_4E9BD0
  +0x1A s16   y
  +0x1C u16   scale_x (default 100)              sub_4EE884
  +0x1E u16   scale_y (default 100)              sub_4EE884
  +0x20 u16   param_a (ABMP7 +0x14 → here)       sub_4E870C
  +0x22 u16   param_b
  +0x24 u32   color_secondary (default 0)        sub_4EE884
  +0x28 u32   tint_rgb24 + alpha (HIBYTE)        sub_4EE884 default 0x00FFFFFF
  +0x2C u8    blend_hint
  +0x2D u8    legacy_delta_marker
  +0x2D u8    ease_curve_type (at +45)           sub_4F0180 v10 = record[+45]
  +0x2E u8    pct_2E (default 100)               sub_4EE884
  +0x30 u8    legacy_delta_marker_b              sub_4E870C +28 → here
  +0x31 u8    pct_31 (default 100)               sub_4EE884
  +0x32 u8    type_tag (4 for cmd=4)             sub_4E9BD0
  +0x33 u8    pct_33 (default 100)               sub_4EE884
  +0x34 u8    state_2_low                        active(0x00) stop(0x01) marker
  +0x35 u16   alpha_2 (default 0x00FF)           sub_4EE884
  +0x37 u8    pct_37 (default 100)               sub_4EE884
  +0x3A u16   field_3A_default0xFFFF or 0
  +0x3C u16   field_3C
  +0x3E u16   field_3E
  +0x40 u16   interp_e [interpolatable, group 2] sub_4F0180 (also seed param 0 for particles)
  +0x42 u16   interp_f [interpolatable, group 2] (seed param 1)
  +0x44 u16   interp_g [interpolatable, group 2] (seed param 2)
  +0x46 u16   interp_h [interpolatable, group 2] (seed param 3)
  +0x4C u8    pct_4C (default 100 at +76)        sub_4EE884
  +0x54 u8    pct_54 (default 100 at +84)        sub_4EE884
  +0x60 u8    pct_60 (default 100 at +96)        sub_4EE884
  +0x6C u8    pct_6C (default 100 at +108)       sub_4EE884
  +0x78 u8    pct_78 (default 100 at +120)       sub_4EE884
  +0x85 u8    visual_anchor_x_pct                title/logo records
  +0x87 u8    visual_anchor_y_pct
  +0x96 u16   particle_lifetime_ms / pct_96      sub_4ED318 (default 100 at +150)
  +0x98..+0x9F u16x4 default 0xFFFF              sub_4EE884 (+152..+158)
  +0xA0 u8    field_A0 (default 1)               sub_4EE884
  +0xA1 u8    field_A1 (default 1)               sub_4EE884

Containers (.b → abmp12 → abimage10 / absound10 → abimgdat10..13 / absnddat10..11):
  abmp12 parser              sub_4EA3D8
  abimage10 parser           sub_4F75C4
  absound10 parser           sub_4F5058
  abimgdat 10..13 parser     sub_4F5FA8 (per-version fields gated by version int)
  absnddat 10..11 parser     sub_4F5534
  abdata10..13 parser        sub_4F47B8 (dispatched via sub_4F7BD0 vtable)
  abmotion10 parser          sub_4F45C8 (reads name + u8 layer_count + ablayerXX[])
  ablayer10..18 parser       sub_4F2E94 dispatcher (modern: sub_4F4284 ablayer18)

Particle subsystem (render_type=20):
  Per-tick scheduler         sub_4ED318
  Random table accessor      sub_4ED220 reads off_5707B8[seed & 0x3FF] >> 8 (24-bit)
  seed_base                  = 777 * (uint16) runtime+0x80 OR runtime+0xDE
  PRNG offsets per particle  +234, +555, +777, +999  (constant per stage)
                             +123, +678, +789, +234, +345, +899  (per-cycle variation)
"""


# Maps the u8 render_type (record +0x04) to a human-readable command label.
# Sourced from sub_4EAB78 valid-command list and sub_4E9BD0 switch / sub_4E870C
# ABMP7 → modern mapping. Values 15/16/17 are also observed in early engine builds effect/UI
# timelines and were confirmed as valid transform/release helper commands.
RENDER_TYPE_NAMES = {
    0: "keyframe_or_state_only",
    1: "background_or_canvas_bind",
    2: "image_slot_bind_or_update",
    3: "image_slot_bind_variant",
    # 4 与 20 的字符串可能被下游生成器按名字匹配，改名前先检查。
    4: "image_slot_bind_or_update",
    5: "extra_motion_5",
    6: "collision_or_hotspot_define",
    7: "particle_legacy",
    8: "image_slot_with_filter",
    9: "timeline_preview_bind",
    10: "am2FadeStrRot",
    11: "am2MaskStrRot",
    12: "amScreenMaskReset",
    13: "transform_attach_b",
    14: "amScreenMaskRect",
    15: "amTransformReset",
    16: "amTransform",
    17: "amTransformReturn",
    18: "am3DModel",
    19: "am3DModelMorph",
    20: "particle_layer",
    21: "amParticleSphere",
    22: "amStrRotMosaic",
    23: "amBillBoard",
    24: "am2OverlapStrRot",
}

# 权威枚举：engine exe (v3.1 era) 数据区 0x577140 起的 `TABMPBlendMethod12`（0 起顺序），
# 与 `FUN_00587680` 的 25 项跳转表（`CMP EDX,0x18; JA default; JMP [EDX*4+0x587de8]`）
# 一一对应。证据见 docs/第四部移植/反编译审计/ablayer22槽位语义.md §6。
# 注意：RENDER_TYPE_NAMES 里 4/20 两个字符串是为兼容旧生成器保留的别名，
# 真名分别是 amStrRotBlend / amParticleBox。
RENDER_TYPE_QLIE_NAMES = {
    0: "amNone",
    1: "amRect",
    2: "amBlend",
    3: "amStrBlend",
    4: "amStrRotBlend",
    5: "amMotionBlur",
    6: "amCollusionRect",
    7: "amAnimationBMP",
    8: "amCollusionStrRot",
    9: "am2BlendStrRot",
    10: "am2FadeStrRot",
    11: "am2MaskStrRot",
    12: "amScreenMaskReset",
    13: "amScreenMaskStrRot",
    14: "amScreenMaskRect",
    15: "amTransformReset",
    16: "amTransform",
    17: "amTransformReturn",
    18: "am3DModel",
    19: "am3DModelMorph",
    20: "amParticleBox",
    21: "amParticleSphere",
    22: "amStrRotMosaic",
    23: "amBillBoard",
    24: "am2OverlapStrRot",
}


def parse_abmp_record_fields(record: bytes) -> dict:
    u16_head = [struct.unpack_from("<H", record, pos)[0] for pos in range(0, 64, 2)]
    u32_head = [struct.unpack_from("<I", record, pos)[0] for pos in range(0, 64, 4)]
    # Full u16 view spanning the entire 0xA2 record so render_type=20 particle
    # fields at u16[32..35] (+0x40..+0x46) and u16[75] (+0x96) are reachable.
    full_u16_count = len(record) // 2
    u16_full = [struct.unpack_from("<H", record, pos * 2)[0] for pos in range(full_u16_count)]
    full_u8 = list(record)
    # render_type and render_subvariant are independent u8 fields per sub_4EAB78
    # / sub_4E870C — earlier code packed them as a u16 "command" word, kept here
    # under the same name for backward compatibility.
    render_type = record[4] if len(record) > 4 else 0
    render_subvariant = record[5] if len(record) > 5 else 0
    command = render_type | (render_subvariant << 8)
    render_submode = render_subvariant
    qlie_draw_mode = {
        0: 1,
        1: 3,
        2: 4,
        3: 5,
        4: 6,
        5: 7,
        6: 8,
        7: 9,
        8: 10,
    }.get(render_submode)
    slot_or_variant = u16_head[3]
    normalized_slot = slot_or_variant // 256 if slot_or_variant and slot_or_variant % 256 == 0 else slot_or_variant
    tint_rgb24 = u32_head[10] & 0xFFFFFF
    color_alpha_byte = (u32_head[10] >> 24) & 0xFF
    color_secondary_u32 = u32_head[9]  # +0x24, default 0
    render_type_name = RENDER_TYPE_NAMES.get(render_type, "unknown")
    # Backward-compatible: keep `command_name` in named_fields while exposing
    # the new render_type_name. Both indexes the same lookup.
    command_name = render_type_name
    state_2 = u16_head[26]
    state_2_name = {
        0: "active_or_hold",
        1: "final_off_legacy",
        7: "short_hold_variant_7",
        8: "short_hold_variant_8",
        9: "legacy_rain_layer_id",
        257: "hold_override_fade_variant",
        264: "short_hold_variant_264",
        513: "hold_override_fade",
        7936: "ui_state_0x1f00",
        16128: "ui_state_0x3f00",
        24064: "particle_state_0x5e00",
        24320: "ui_state_0x5f00",
        30464: "effect_state_0x7700",
        32512: "particle_state_0x7f00",
        32768: "alternate_track_family",
        40704: "fade_state_0x9f00",
        48640: "particle_state_0xbe00",
        48896: "ui_or_fade_state_0xbf00",
        53248: "ui_state_0xd000",
        57088: "particle_back_layer_active",
        65280: "active",
        65281: "stop_or_disable",
        65283: "pre_roll_hidden",
        65288: "active_variant_8",
    }.get(state_2, "unknown")
    state_0 = u16_head[24]
    state_1 = u16_head[25]
    state_0_name = {
        2563: "low_range_drift_track",
        6401: "low_range_particle_or_move_track",
        6403: "low_range_drift_track",
        6404: "low_range_settled_track",
        12800: "sprite_slot_hold",
        12803: "sprite_slot_zoom_in",
        12804: "sprite_slot_zoom_peak",
        25600: "default",
        25601: "particle_or_move_track",
        25603: "drift_track",
        25604: "settled_track",
        25608: "zoom_focus_track",
        25609: "wander_track",
        38403: "high_range_drift_track",
        38404: "high_range_settled_track",
        51203: "entrance_drift_track",
        51204: "entrance_track",
    }.get(state_0, "unknown")
    state_1_name = {
        0: "default",
        4: "variant_flag_4",
        6: "variant_flag_6",
        256: "interpolation_or_variant_flag",
        260: "interpolation_variant_flag_4",
        262: "interpolation_variant_flag_6",
        768: "sprite_slot_peak",
        1024: "fullscreen_variant",
    }.get(state_1, "unknown")
    param_a = u16_head[16]
    param_b = u16_head[17]
    param_c = u16_head[18]
    param_d = u16_head[19]
    param_b_signed = struct.unpack_from("<h", record, 34)[0]
    param_c_signed = struct.unpack_from("<h", record, 36)[0]
    param_d_signed = struct.unpack_from("<h", record, 38)[0]
    visual_anchor_x_pct = None
    visual_anchor_y_pct = None
    if len(record) > 135:
        # Title/logo records store 00 32 / 00 32 at +0x84/+0x86.
        # Treat the high byte as an anchor percentage, i.e. 50/50 = centered.
        anchor_x = record[133]
        anchor_y = record[135]
        if anchor_x or anchor_y:
            visual_anchor_x_pct = anchor_x
            visual_anchor_y_pct = anchor_y
    param_a_name = {
        0: "default",
        5: "small_offset_or_slot_profile",
        10: "particle_small_size_or_slot",
        15: "particle_back_hold_size_or_slot",
        20: "small_motion_or_slot_profile",
        25: "particle_front_hold_size_or_slot",
        40: "particle_back_initial_size_or_slot",
        50: "message_window_slot_profile",
        90: "release_profile_90",
        100: "particle_front_initial_size_or_slot",
        200: "petal_motion_profile",
        490: "release_profile_490",
        500: "title_or_character_slot_profile",
        900: "release_profile_900",
        990: "petal_front_profile",
        65436: "negative_offset_100_profile",
        64536: "transform_begin_profile",
        65535: "sentinel_slot_profile",
    }.get(param_a, "unknown")
    state_3 = u16_head[27]
    state_4 = u16_head[28]
    state_5 = u16_head[29]
    state_6 = u16_head[30]
    state_7 = u16_head[31]
    tail_state_name = {
        (65280, 65280, 25600, 25601, 25600): "default_visual_tail",
        (0, 65280, 25600, 25601, 25600): "override_fade_tail",
        (0, 0, 25600, 25600, 25600): "timeline_preview_tail",
        (0, 0, 25603, 25600, 25600): "timeline_preview_drift_tail",
        (0, 0, 25604, 25600, 25600): "timeline_preview_settled_tail",
        (255, 65280, 25600, 25601, 25600): "low_alpha_override_fade_tail",
        (255, 65281, 25600, 25601, 25600): "low_alpha_stop_tail",
        (65280, 0, 25600, 25600, 25600): "zero_blend_tail",
        (65280, 0, 25600, 25601, 25600): "image_slot_zero_blend_tail",
        (65280, 0, 25602, 25600, 25600): "zero_blend_move_tail",
        (65280, 0, 25617, 25600, 25600): "particle_tail_17",
        (65280, 0, 25619, 25601, 25600): "particle_tail_19",
        (65280, 0, 25648, 25601, 25600): "particle_tail_48",
        (65280, 0, 25654, 25600, 25600): "particle_front_tail",
        (65280, 0, 25663, 25601, 25600): "particle_tail_63",
        (65280, 0, 25664, 25601, 25600): "particle_tail_64",
        (65280, 0, 25672, 25601, 25600): "particle_tail_72",
        (65280, 0, 25680, 25601, 25600): "particle_tail_80",
        (65280, 0, 25706, 25600, 25600): "particle_back_tail",
        (65280, 0, 25732, 25600, 25600): "text_window_tail",
        (65280, 65280, 25600, 25600, 25600): "default_zero_move_tail",
        (65280, 65280, 12800, 25601, 25600): "fullscreen_fill_tail",
        (65280, 65280, 51200, 25601, 25600): "entrance_tail",
    }.get((state_3, state_4, state_5, state_6, state_7), "unknown")

    return {
        "u16_fields_head": u16_head,
        "u32_fields_head": u32_head,
        "named_fields": {
            "command": command,
            "command_name": command_name,
            "render_type": render_type,
            "render_submode": render_submode,
            "qlie_draw_mode": qlie_draw_mode,
            "slot_or_variant": slot_or_variant,
            "x": struct.unpack_from("<h", record, 24)[0],
            "y": struct.unpack_from("<h", record, 26)[0],
            "scale_x": struct.unpack_from("<H", record, 28)[0],
            "scale_y": struct.unpack_from("<H", record, 30)[0],
            "param_a": param_a,
            "param_a_name": param_a_name,
            "param_b": param_b,
            "param_b_signed": param_b_signed,
            "param_c": param_c,
            "param_c_signed": param_c_signed,
            "param_d": param_d,
            "param_d_signed": param_d_signed,
            "visual_anchor_x_pct": visual_anchor_x_pct,
            "visual_anchor_y_pct": visual_anchor_y_pct,
            "tint_rgb24": tint_rgb24,
            "tint_rgb_hex": f"#{tint_rgb24:06x}",
            "blend_hint": u16_head[22],
            "opacity_pct": u16_head[23],
            "state_0": state_0,
            "state_0_name": state_0_name,
            "state_1": state_1,
            "state_1_name": state_1_name,
            "state_2": state_2,
            "state_2_name": state_2_name,
            "state_3": state_3,
            "state_4": state_4,
            "state_5": state_5,
            "state_6": state_6,
            "state_7": state_7,
            "tail_state_name": tail_state_name,
            "packed_xy_u32": struct.unpack_from("<I", record, 24)[0],
            "packed_scale_u32": struct.unpack_from("<I", record, 28)[0],
            "packed_param_ab_u32": struct.unpack_from("<I", record, 32)[0],
            "packed_param_cd_u32": struct.unpack_from("<I", record, 36)[0],
            "resource_slot_guess": normalized_slot if command in {4, 9} else None,
            "is_stop_record_guess": command == 0 and state_2 in {1, 65281},
            "render_type_name": render_type_name,
            "render_subvariant": render_subvariant,
            "ease_curve_type": full_u8[45] if len(record) > 45 else None,
            "color_alpha_byte": color_alpha_byte,
            "color_secondary_u32": color_secondary_u32,
            "interp_group1_u16": u16_head[4:8] if len(u16_head) >= 8 else u16_head[4:],
            "interp_group2_u16": [
                u16_full[idx] if idx < len(u16_full) else None
                for idx in (32, 33, 34, 35)
            ],
            "default_pct_bytes": {
                f"+0x{off:02X}": full_u8[off] if off < len(full_u8) else None
                for off in (0x2E, 0x31, 0x33, 0x37, 0x4C, 0x54, 0x60, 0x6C, 0x78)
            },
            "tail_init_words": [
                u16_full[idx] if idx < len(u16_full) else None
                for idx in (0x4C, 0x4D, 0x4E, 0x4F)  # +0x98..+0x9E (u16 indices)
            ],
            "trailer_flags_u8": [
                full_u8[off] if off < len(full_u8) else None for off in (0xA0, 0xA1)
            ],
            **_render_type_20_particle_fields(render_type, u16_full, param_b_signed),
            **_record_byte_coverage(record),
        },
    }


# Bytes inside the 162-byte ablayer18 record that the inspector explicitly
# reads and labels. Anything outside this set ends up in `unnamed_byte_runs`
# of the coverage report so that a "fully parsed" claim is auditable.
_NAMED_RECORD_BYTE_RANGES = (
    (0x00, 4, "time_ms"),
    (0x04, 1, "render_type"),
    (0x05, 1, "render_subvariant"),
    (0x06, 2, "slot_or_variant"),
    (0x08, 8, "interp_group1_u16x4"),
    (0x10, 8, "reserved_zero_init"),
    (0x18, 4, "x_y_s16x2"),
    (0x1C, 4, "scale_x_y_u16x2"),
    (0x20, 4, "param_a_b_u16x2"),
    (0x24, 4, "color_secondary_u32"),
    (0x28, 4, "tint_rgba_u32"),
    (0x2C, 1, "blend_hint"),
    (0x2D, 1, "ease_curve_type"),
    (0x2E, 1, "pct_2E_default100"),
    (0x2F, 1, "pad_2F"),
    (0x30, 1, "pad_30"),
    (0x31, 1, "pct_31_default100"),
    (0x32, 1, "type_tag"),
    (0x33, 1, "pct_33_default100"),
    (0x34, 1, "state_2_low"),
    (0x35, 2, "alpha_2_default0xFF"),
    (0x37, 1, "pct_37_default100"),
    (0x38, 6, "state_3_to_5"),
    (0x3E, 2, "state_7"),
    (0x40, 8, "interp_group2_u16x4"),
    (0x48, 4, "interp_group2_pad"),
    (0x4C, 1, "pct_4C_default100"),
    (0x4D, 7, "block_4D_pad"),
    (0x54, 1, "pct_54_default100"),
    (0x55, 11, "block_55_pad"),
    (0x60, 1, "pct_60_default100"),
    (0x61, 11, "block_61_pad"),
    (0x6C, 1, "pct_6C_default100"),
    (0x6D, 11, "block_6D_pad"),
    (0x78, 1, "pct_78_default100"),
    (0x79, 12, "block_79_pad"),
    (0x85, 1, "visual_anchor_x_pct"),
    (0x86, 1, "anchor_pad_86"),
    (0x87, 1, "visual_anchor_y_pct"),
    (0x88, 14, "block_88_pad"),
    (0x96, 2, "particle_lifetime_ms_or_pct_96"),
    (0x98, 8, "tail_init_words_default0xFFFF"),
    (0xA0, 1, "trailer_flag_A0_default1"),
    (0xA1, 1, "trailer_flag_A1_default1"),
)


def _record_byte_coverage(record: bytes) -> dict:
    covered = bytearray(len(record))
    named_byte_count = 0
    for offset, length, _name in _NAMED_RECORD_BYTE_RANGES:
        for i in range(offset, min(offset + length, len(record))):
            if not covered[i]:
                covered[i] = 1
                named_byte_count += 1
    unnamed_runs = []
    run_start = None
    for i in range(len(record)):
        if not covered[i]:
            if run_start is None:
                run_start = i
        else:
            if run_start is not None:
                unnamed_runs.append({"offset": run_start, "length": i - run_start})
                run_start = None
    if run_start is not None:
        unnamed_runs.append({"offset": run_start, "length": len(record) - run_start})
    return {
        "schema_coverage": {
            "named_bytes": named_byte_count,
            "total_bytes": len(record),
            "coverage_pct": round(100.0 * named_byte_count / max(1, len(record)), 2),
            "unnamed_runs": unnamed_runs,
        }
    }


def _render_type_20_particle_fields(render_type: int, u16_full: list, param_b_signed: int) -> dict:
    if render_type != 20:
        return {}
    # Field offsets recovered from CHS.exe disassembly (FUN_004ED318, FUN_004F0180):
    #   u16[4]  +0x08  particle batch count - 1
    #   u16[5]  +0x0A  boundary / fade auxiliary
    #   u16[32..35] +0x40..+0x46  random distribution / phase params
    #   u16[75] +0x96  batch period / particle lifetime ms
    # state_2 (u16[26]) of subsequent keyframes encodes active(0xFF00)/stop(0xFF01).
    def safe(idx):
        return u16_full[idx] if idx < len(u16_full) else None
    def safe_signed(idx):
        v = safe(idx)
        if v is None:
            return None
        return v - 0x10000 if v & 0x8000 else v
    batch_minus_one = safe(4)
    batch_count = batch_minus_one + 1 if batch_minus_one is not None else None
    return {
        "particle_batch_count": batch_count,
        "particle_boundary": safe(5),
        "particle_seed_p0": safe(32),
        "particle_seed_p1": safe(33),
        "particle_seed_p2": safe(34),
        "particle_seed_p3": safe(35),
        "particle_seed_p3_signed": safe_signed(35),
        "particle_lifetime_ms": safe(75),
        "particle_dir_bias": param_b_signed,
    }


def parse_abmp_record_fields_v21(record: bytes) -> dict:
    """Parse ablayer21 record (440 bytes, u32-aligned layout).

    a mid engine build introduced ablayer21 which promotes most ablayer18 fields from
    packed u8/u16 to u32-aligned slots and adds new fields for nested
    ABMP resource support and extended animation parameters.

    u32 slot layout (110 slots = 440 bytes):
      [0] time_ms, [1] render_type, [2] render_subvariant/slot_type,
      [3..6] interp_group1, [7] pad,
      [8] scale_x, [9] resource_slot_index, [10] pad, [11] blend_flags,
      [12] scale_y, [13] transition_duration_ms,
      [14..16] pad, [17] const_1, [18] pad, [19] const_100,
      [20..27] pad,
      [28] anchor_x_pct, [29] anchor_y_pct, [30] const_1, [31] type_tag,
      [32] const_100, [33] x(s32), [34] y(s32), [35] pad,
      [36] display_width, [37] display_height, [38] const_100,
      [39..41] pad, [42] effect_profile(param_a), [43] const_100, [44] pad,
      [45] state_0, [46] const_100,
      [47] tint_rgb24, [48] state_flags(state_2), [49] alpha_1, [50] alpha_2,
      [51..56] pad,
      [57] state_3, [58] state_4, [59] pad, [60] const_100,
      [61] param_b(s32), [62] state_6(param_c), [63] state_7(param_d),
      [64..67] interp_group2,
      [68] const_100, [69..75] pad,
      [76] const_100, [77..83] pad,
      [84] const_100, [85..88] pad,
      [89..92] sentinel (0xFFFFFFFF each),
      [93] pad(0), [94] const_6, [95] const_0x3E, [96] const_3,
      [97..109] tail_padding (all zeros)
    """
    u32_count = len(record) // 4
    u32s = [struct.unpack_from("<I", record, i * 4)[0] for i in range(u32_count)]
    s32s = [struct.unpack_from("<i", record, i * 4)[0] for i in range(u32_count)]

    # Build u16_head/u32_head compat views for downstream consumers
    u16_head = []
    for i in range(min(32, len(record) // 2)):
        u16_head.append(struct.unpack_from("<H", record, i * 2)[0])
    u32_head = u32s[:16] if len(u32s) >= 16 else u32s

    time_ms = u32s[0]
    render_type = u32s[1]
    render_subvariant = u32s[2] & 0xFF
    render_submode = render_subvariant
    qlie_draw_mode = {
        0: 1, 1: 3, 2: 4, 3: 5, 4: 6, 5: 7, 6: 8, 7: 9, 8: 10,
    }.get(render_submode)

    # Slot binding: u32[9] = resource slot index, u32[2] high bits = slot type
    slot_index = u32s[9] if len(u32s) > 9 else 0
    slot_type = (u32s[2] >> 8) & 0xFF if len(u32s) > 2 else 0
    is_nested_abmp = (u32s[2] == 3) if len(u32s) > 2 else False

    render_type_name = RENDER_TYPE_NAMES.get(render_type, "unknown")
    command_name = render_type_name

    x = s32s[33] if len(s32s) > 33 else 0
    y = s32s[34] if len(s32s) > 34 else 0
    scale_x = u32s[8] if len(u32s) > 8 else 100
    scale_y = u32s[12] if len(u32s) > 12 else 100
    display_w = u32s[36] if len(u32s) > 36 else 100
    display_h = u32s[37] if len(u32s) > 37 else 100
    anchor_x = u32s[28] if len(u32s) > 28 else 50
    anchor_y = u32s[29] if len(u32s) > 29 else 50
    transition_ms = u32s[13] if len(u32s) > 13 else 0

    # Alpha / blend
    alpha_1 = u32s[49] if len(u32s) > 49 else 255
    alpha_2 = u32s[50] if len(u32s) > 50 else 255

    # State fields (promoted from u16 to u32)
    state_flags = u32s[48] if len(u32s) > 48 else 0
    state_2_name = {
        0: "inactive",
        0x00FFFFFF: "active",
        0x00FF7F00: "pre_entrance",
    }.get(state_flags, f"0x{state_flags:08x}")

    # Tint / color at u32[47]
    tint_rgb24 = (u32s[47] if len(u32s) > 47 else 0) & 0xFFFFFF

    # Trail / sentinel at u32[89..92]
    sentinel = u32s[89] if len(u32s) > 89 else 0

    # Param fields
    param_a = u32s[42] if len(u32s) > 42 else 0  # effect profile (was u16 at +0x20)
    param_b = s32s[61] if len(s32s) > 61 else 0
    param_c = u32s[62] if len(u32s) > 62 else 0
    param_d = u32s[63] if len(u32s) > 63 else 0
    param_c_signed = struct.unpack_from("<i", record, 62 * 4)[0] if len(record) > 62 * 4 else 0
    param_d_signed = struct.unpack_from("<i", record, 63 * 4)[0] if len(record) > 63 * 4 else 0

    param_a_name = {
        0: "default",
        10: "particle_small_size_or_slot",
        20: "small_motion_or_slot_profile",
        200: "petal_motion_profile",
        500: "title_or_character_slot_profile",
        990: "petal_front_profile",
    }.get(param_a, f"profile_{param_a}")

    # State fields (promoted from u16 to u32)
    state_flags = u32s[48] if len(u32s) > 48 else 0
    state_2_name = {
        0: "inactive",
        0x00FFFFFF: "active",
        0x00FF7F00: "pre_entrance",
    }.get(state_flags, f"0x{state_flags:08x}")

    state_0 = u32s[45] if len(u32s) > 45 else 0
    state_1 = u32s[46] if len(u32s) > 46 else 0
    state_0_name = {
        0: "default",
        1: "particle_or_move_track",
    }.get(state_0, f"0x{state_0:04x}")
    state_1_name = {
        0: "default",
        1: "variant_flag",
    }.get(state_1, f"0x{state_1:04x}")

    # State tail at u32[89..92]
    tail_sentinel = [u32s[i] if len(u32s) > i else None for i in (89, 90, 91, 92)]
    tail_state_name = "v21_tail" if tail_sentinel[0] == 0xFFFFFFFF else "unknown"

    # Build v21-specific named fields
    named = {
        "command": render_type | (render_subvariant << 8),
        "command_name": command_name,
        "render_type": render_type,
        "render_submode": render_submode,
        "qlie_draw_mode": qlie_draw_mode,
        "render_type_name": render_type_name,
        "render_subvariant": render_subvariant,
        "slot_or_variant": slot_index,
        "slot_index": slot_index,
        "slot_type": slot_type,
        "is_nested_abmp": is_nested_abmp,
        "x": x,
        "y": y,
        "scale_x": scale_x,
        "scale_y": scale_y,
        "display_width": display_w,
        "display_height": display_h,
        "anchor_x_pct": anchor_x,
        "anchor_y_pct": anchor_y,
        "transition_duration_ms": transition_ms,
        "alpha_1": alpha_1,
        "alpha_2": alpha_2,
        "state_flags": state_flags,
        "state_2_name": state_2_name,
        "tint_rgb24": tint_rgb24,
        "tint_rgb_hex": f"#{tint_rgb24:06x}",
        "param_a": param_a,
        "param_a_name": param_a_name,
        "param_b": param_b,
        "param_b_signed": param_b,
        "param_c": param_c,
        "param_c_signed": param_c_signed,
        "param_d": param_d,
        "param_d_signed": param_d_signed,
        "sentinel": sentinel,
        "tail_sentinel": tail_sentinel,
        "opacity_pct": alpha_2 * 100 // 255 if alpha_2 else 0,
        "blend_hint": u32s[11] if len(u32s) > 11 else 0,
        "resource_slot_guess": slot_index if render_type in {4, 9} else None,
        "is_stop_record_guess": render_type == 0 and x == 0 and y == 0 and state_flags != 0x00FFFFFF,
        "visual_anchor_x_pct": anchor_x,
        "visual_anchor_y_pct": anchor_y,
        "state_0": state_0,
        "state_0_name": state_0_name,
        "state_1": state_1,
        "state_1_name": state_1_name,
        "state_2": state_flags,
        "state_2_name": state_2_name,
        "state_3": u32s[57] if len(u32s) > 57 else 0,
        "state_4": u32s[58] if len(u32s) > 58 else 0,
        "state_5": u32s[60] if len(u32s) > 60 else 0,
        "state_6": u32s[62] if len(u32s) > 62 else 0,
        "state_7": u32s[63] if len(u32s) > 63 else 0,
        "tail_state_name": tail_state_name,
        "interp_group1_u16": u32s[3:7] if len(u32s) >= 7 else [],
        "interp_group2_u16": u32s[64:68] if len(u32s) >= 68 else [],
        "ease_curve_type": None,
        "color_alpha_byte": 255,
        "color_secondary_u32": 0,
        "packed_xy_u32": 0,
        "packed_scale_u32": 0,
        "packed_param_ab_u32": 0,
        "packed_param_cd_u32": 0,
        "default_pct_bytes": {},
        "tail_init_words": tail_sentinel,
        "trailer_flags_u8": [u32s[94] if len(u32s) > 94 else None, u32s[95] if len(u32s) > 95 else None],
    }

    return {
        "u16_fields_head": u16_head,
        "u32_fields_head": u32_head,
        "named_fields": named,
    }


def parse_abmp_records(data: bytes, offset: int, count: int, record_size: int, layer_magic: str = "ablayer18") -> tuple[list[dict], int]:
    records = []
    for index in range(count):
        record = data[offset : offset + record_size]
        if len(record) != record_size:
            raise ValueError("Truncated ABMP layer record.")
        if layer_magic in ("ablayer20", "ablayer21", "ablayer22", "ablayer25"):
            parsed = parse_abmp_record_fields_v21(record)
        else:
            parsed = parse_abmp_record_fields(record)
        records.append(
            {
                "index": index,
                "offset": offset,
                "time_ms": struct.unpack_from("<I", record, 0)[0],
                "u16_fields_head": parsed["u16_fields_head"],
                "u32_fields_head": parsed["u32_fields_head"],
                "named_fields": parsed["named_fields"],
                "guessed_fields": parsed["named_fields"],
                "hex_head": record[:64].hex(" "),
            }
        )
        offset += record_size
    return records, offset


def summarize_layer_records(records: list[dict]) -> dict:
    if not records:
        return {}

    fields = [record["named_fields"] for record in records]
    resource_slots = sorted({field["resource_slot_guess"] for field in fields if field["resource_slot_guess"] is not None})
    commands = sorted({field["command"] for field in fields})
    slot_command_pairs = sorted({(field["command"], field["slot_or_variant"]) for field in fields})

    return {
        "times_ms": [record["time_ms"] for record in records],
        "commands": commands,
        "command_names": sorted({field["command_name"] for field in fields}),
        "render_types": sorted({field["render_type"] for field in fields}),
        "render_submodes": sorted({field["render_submode"] for field in fields}),
        "qlie_draw_modes": sorted({field["qlie_draw_mode"] for field in fields if field["qlie_draw_mode"] is not None}),
        "slot_command_pairs": [
            {"command": command, "slot_or_variant": slot_or_variant}
            for command, slot_or_variant in slot_command_pairs
        ],
        "resource_slot_guesses": resource_slots,
        "positions": [{"x": field["x"], "y": field["y"]} for field in fields],
        "scales": [{"x": field["scale_x"], "y": field["scale_y"]} for field in fields],
        "param_a_values": sorted({field["param_a"] for field in fields}),
        "param_a_names": sorted({field["param_a_name"] for field in fields}),
        "param_b_values": sorted({field["param_b_signed"] for field in fields}),
        "param_c_values": sorted({field["param_c_signed"] for field in fields}),
        "param_d_values": sorted({field["param_d_signed"] for field in fields}),
        "opacity_values": sorted({field["opacity_pct"] for field in fields}),
        "blend_values": sorted({field["blend_hint"] for field in fields}),
        "state_0_values": sorted({field["state_0"] for field in fields}),
        "state_0_names": sorted({field["state_0_name"] for field in fields}),
        "state_1_values": sorted({field["state_1"] for field in fields}),
        "state_1_names": sorted({field["state_1_name"] for field in fields}),
        "state_2_values": sorted({field["state_2"] for field in fields}),
        "state_2_names": sorted({field["state_2_name"] for field in fields}),
        "tail_state_names": sorted({field["tail_state_name"] for field in fields}),
        "stop_record_indices": [record["index"] for record in records if record["named_fields"]["is_stop_record_guess"]],
    }


def parse_abmp_layer_objects(data: bytes, offset: int, count: int) -> tuple[list[dict], int]:
    layers = []
    for index in range(count):
        type_magic = trim_nul_ascii(data[offset : offset + 16])
        offset += 16
        # engine exe (v3.1 era) layer readers (FUN_0058f0b4 dispatch): every version reads
        # name + u8 + u8 count + u8, then count * record_size records.
        # ablayer22 reads its name WIDE (FUN_00592998 → _LoadString flag 0);
        # 15/16/17/18/20/21 read narrow (flag 1).
        if type_magic in ("ablayer22", "ablayer25"):
            name, offset = read_lp_string_wide(data, offset)
        else:
            name, offset = read_lp_string(data, offset)
        record_size_override = None
        if type_magic == "ablayer25":
            # late engine builds：name(wide) + u8 field1 + u8 count + u32 field2 + u32 record_size（实测恒 0x1CC=460）。
            # 记录 = ablayer22 的 110 槽原样 + 末尾追加 5 个 u32（槽 110..114）；槽 94 常量 6→12，
            # 原尾部填充里槽 105=100、106=255 开始有值。
            if offset + 10 > len(data):
                raise ValueError("Truncated ablayer25 header.")
            field1 = data[offset]
            record_count = data[offset + 1]
            # +2..+4 三字节实测恒 0；+5 取值 0/1/2，对应旧版 field2（normal/helper/static）
            field2 = data[offset + 5]
            record_size_override = struct.unpack_from("<I", data, offset + 6)[0]
            offset += 10
        else:
            if offset + 3 > len(data):
                raise ValueError("Truncated ABMP layer header.")
            field1 = data[offset]
            record_count = data[offset + 1]
            field2 = data[offset + 2]
            offset += 3
        # Record sizes verified against engine exe (v3.1 era) readers (FUN_00592374/…/FUN_00592998):
        record_size = {
            "ablayer15": 0x5C,   # FUN_00592374
            "ablayer16": 0x91,   # FUN_005924ac
            "ablayer17": 0xA2,   # FUN_005925e8 (same size as 18, extra postprocess)
            "ablayer18": 0xA2,   # FUN_00592724
            "ablayer20": 0x1B8,  # FUN_00592820
            "ablayer21": 0x1B8,  # FUN_005928e8 — 440 bytes, u32-aligned
            "ablayer22": 0x1B8,  # FUN_00592998 — same layout as 21, wide name
        }.get(type_magic, 0xA2) if record_size_override is None else record_size_override
        records, offset = parse_abmp_records(data, offset, record_count, record_size, layer_magic=type_magic)
        field1_name = {
            0: "base_image_track",
            1: "effect_or_overlay_track",
        }.get(field1, "unknown")
        field2_name = {
            0: "normal",
            1: "helper_timeline_track",
            2: "static_control_track",
        }.get(field2, "unknown")
        layers.append(
            {
                "index": index,
                "type_magic": type_magic,
                "name": name,
                "field1": field1,
                "field1_name": field1_name,
                "record_count": record_count,
                "field2": field2,
                "field2_name": field2_name,
                "record_size": record_size,
                "records": records,
                "summary": summarize_layer_records(records),
            }
        )
    return layers, offset


def parse_1pc_abmp_stream(data: bytes, path_hint: str) -> dict:
    # engine exe (v3.1 era) reads the root name NARROW for abdata13 and earlier, but WIDE
    # (_LoadString flag=0, i16 char count * 2 bytes UTF-16LE) for abdata14 —
    # same widening as abmotion11 (FUN_00593238) and ablayer22 (FUN_00592998).
    # Engine abdata14 reader FUN_00594e94: u32 + name(wide) + 6*u32
    # (flags, w, h, duration, u32, u32) + gui string (WIDE, so the u16 gui
    # length is a CHARACTER count, byte length = len*2) + u8 motion_count.
    # The abdata13 reader FUN_00594d10 uses flag=1 (narrow) for both the root
    # name and the gui string. Try narrow first so older streams keep their
    # historical parse.
    root_name = None
    root_fields = None
    gui_len = None
    gui_blob = b""
    gui_wide = False
    motion_count = None
    root_header_size = None

    for read_name in (read_lp_string, read_lp_string_wide):
        wide = read_name is read_lp_string_wide
        try:
            candidate_name, name_end = read_name(data, 0)
        except ValueError:
            continue
        for candidate_size in (24, 16):
            candidate_end = name_end + candidate_size
            if candidate_end + 3 > len(data):
                continue
            candidate_gui_len = struct.unpack_from("<H", data, candidate_end)[0]
            gui_bytes = candidate_gui_len * 2 if wide else candidate_gui_len
            gui_end = candidate_end + 2 + gui_bytes
            if gui_end >= len(data):
                continue
            candidate_motion_count = data[gui_end]
            type_pos = gui_end + 1
            if type_pos + 16 > len(data):
                continue
            type_magic = trim_nul_ascii(data[type_pos : type_pos + 16])
            if not type_magic.startswith("abmotion"):
                continue

            if candidate_size == 24:
                root_fields = {
                    "flags": struct.unpack_from("<I", data, name_end)[0],
                    "width": struct.unpack_from("<I", data, name_end + 4)[0],
                    "height": struct.unpack_from("<I", data, name_end + 8)[0],
                    "duration_ms": struct.unpack_from("<I", data, name_end + 12)[0],
                    "u32_10": struct.unpack_from("<I", data, name_end + 16)[0],
                    "u32_14": struct.unpack_from("<I", data, name_end + 20)[0],
                }
            else:
                root_fields = {
                    "flags": struct.unpack_from("<I", data, name_end)[0],
                    "width": struct.unpack_from("<I", data, name_end + 4)[0],
                    "height": struct.unpack_from("<I", data, name_end + 8)[0],
                    "duration_ms": struct.unpack_from("<I", data, name_end + 12)[0],
                }

            root_name = candidate_name
            root_header_size = candidate_size
            offset = candidate_end
            gui_len = candidate_gui_len
            gui_wide = wide
            gui_blob = data[offset + 2 : offset + 2 + gui_bytes]
            offset += 2 + gui_bytes
            motion_count = candidate_motion_count
            offset += 1
            break
        if root_name is not None:
            break

    if root_name is None or root_fields is None or gui_len is None or motion_count is None or root_header_size is None:
        raise ValueError("Unable to determine ABMP root header variant.")

    motions = []
    for motion_index in range(motion_count):
        type_magic = trim_nul_ascii(data[offset : offset + 16])
        offset += 16
        # engine exe (v3.1 era) FUN_00592e44 dispatches abmotion10 → FUN_00593188,
        # abmotion11 → FUN_00593238. v11 layout adds THREE u32 fields and a
        # WIDE name: magic + u32 + name(wide) + u32 + u32 + u8 count.
        motion_fields = None
        if type_magic == "abmotion11":
            if offset + 4 > len(data):
                raise ValueError("Truncated abmotion11 header.")
            motion_fields = {"u32_head": struct.unpack_from("<I", data, offset)[0]}
            offset += 4
            motion_name, offset = read_lp_string_wide(data, offset)
            if offset + 8 > len(data):
                raise ValueError("Truncated abmotion11 tail fields.")
            motion_fields["u32_a"] = struct.unpack_from("<I", data, offset)[0]
            motion_fields["u32_b"] = struct.unpack_from("<I", data, offset + 4)[0]
            offset += 8
        elif type_magic == "abmotion12":
            # late engine builds：abmotion11 + 再多一个 u32：magic + u32 + name(wide) + u32 + u32 + u32 + u8 count
            if offset + 4 > len(data):
                raise ValueError("Truncated abmotion12 header.")
            motion_fields = {"u32_head": struct.unpack_from("<I", data, offset)[0]}
            offset += 4
            motion_name, offset = read_lp_string_wide(data, offset)
            if offset + 12 > len(data):
                raise ValueError("Truncated abmotion12 tail fields.")
            motion_fields["u32_a"] = struct.unpack_from("<I", data, offset)[0]
            motion_fields["u32_b"] = struct.unpack_from("<I", data, offset + 4)[0]
            motion_fields["u32_c"] = struct.unpack_from("<I", data, offset + 8)[0]
            offset += 12
        else:
            motion_name, offset = read_lp_string(data, offset)
        if offset >= len(data):
            raise ValueError("Truncated ABMP layer count.")
        layer_count = data[offset]
        offset += 1
        layers, offset = parse_abmp_layer_objects(data, offset, layer_count)
        motions.append(
            {
                "index": motion_index,
                "type_magic": type_magic,
                "name": motion_name,
                "motion_fields": motion_fields,
                "layer_count": layer_count,
                "layers": layers,
            }
        )

    return {
        "path": path_hint,
        "root_name": root_name,
        "root_fields": root_fields,
        "root_header_size": root_header_size,
        "gui_len": gui_len,
        "gui_wide": gui_wide,
        "gui_text": (
            gui_blob.decode("utf-16-le", errors="replace") if gui_wide else decode_cp932_text(gui_blob)
        ),
        "motion_count": motion_count,
        "motions": motions,
        "end_offset": offset,
        "stream_size": len(data),
    }


def inspect_unknown_dat_bytes(data: bytes, path_hint: str) -> dict:
    cp932_text = decode_cp932_text(data)
    markers = {}
    for marker in TEXT_MARKERS:
        pos = all_positions(data, marker.encode("ascii"))
        if pos:
            markers[marker] = pos

    runs = printable_ascii_runs(data)
    interesting = [
        run for run in runs
        if any(token in run["text"] for token in TEXT_MARKERS)
    ]
    if not interesting:
        interesting = summarize_runs(runs)[:80]

    cp932_hits = extract_cp932_hits(cp932_text)
    cp932_fragments = extract_cp932_fragments(cp932_text)
    gui_fields = extract_gui_fields(cp932_text)
    prefixed_labels = extract_prefixed_labels(data)

    marker_windows = {}
    for marker, positions in markers.items():
        marker_windows[marker] = [hex_window(data, pos) for pos in positions[:4]]

    header = {
        "magic_u32_le": read_u32_le(data, 0),
        "u32_04": read_u32_le(data, 4),
        "u32_08": read_u32_le(data, 8),
        "u32_0c": read_u32_le(data, 12),
    }

    signature = classify_unknown_dat(markers, interesting, len(data))

    result = {
        "path": path_hint,
        "size": len(data),
        "signature": signature,
        "header": header,
        "markers": markers,
        "interesting_ascii_runs": interesting[:120],
        "interesting_cp932_hits": cp932_hits,
        "interesting_cp932_fragments": cp932_fragments,
        "gui_fields": gui_fields,
        "prefixed_labels": prefixed_labels,
        "marker_windows": marker_windows,
    }

    if data[:4] == b"1PC\xff":
        try:
            decoded = decode_1pc(data)
            abmp_stream = parse_1pc_abmp_stream(
                decoded["data"],
                f"{path_hint}::decompressed",
            )
            result["onepc"] = {
                "use_short_size": decoded["use_short_size"],
                "declared_output_size": decoded["declared_output_size"],
                "actual_output_size": decoded["actual_output_size"],
                "abmp_stream": abmp_stream,
            }
            result["playback_export"] = build_playback_export(abmp_stream)
        except Exception as exc:
            result["onepc_error"] = str(exc)

    return result


def inspect_unknown_dat(path: Path) -> dict:
    return inspect_unknown_dat_bytes(path.read_bytes(), str(path))


def trim_nul_ascii(data: bytes) -> str:
    return data.rstrip(b"\0").decode("ascii", "ignore")


def parse_abmp_resources(section_magic: bytes, data: bytes, offset: int) -> tuple[dict, int]:
    section = {
        "kind": "resources",
        "magic": trim_nul_ascii(section_magic),
        "offset": offset - 16,
        "entries": [],
    }
    if offset >= len(data):
        section["error"] = "missing_file_count"
        return section, len(data)

    file_count = data[offset]
    offset += 1
    section["file_count"] = file_count

    for _ in range(file_count):
        if offset + 18 > len(data):
            section["error"] = "truncated_resource_header"
            return section, len(data)

        entry_magic = data[offset : offset + 16]
        offset += 16

        entry = {
            "magic": trim_nul_ascii(entry_magic),
        }

        if entry_magic not in ABMP_RESOURCE_MAGICS:
            entry["error"] = "unknown_resource_magic"
            section["entries"].append(entry)
            return section, len(data)

        # v15/snd12 carry a u32 before the (wide) name — engine reads it first.
        if entry_magic in _RESOURCE_LEADING_U32:
            if offset + 4 > len(data):
                entry["error"] = "truncated_resource_head_u32"
                section["entries"].append(entry)
                return section, len(data)
            entry["head_u32"] = struct.unpack_from("<I", data, offset)[0]
            offset += 4

        if entry_magic in _RESOURCE_WIDE_NAME:
            name, offset = read_lp_string_wide(data, offset)
        else:
            name_size = struct.unpack_from("<H", data, offset)[0]
            offset += 2
            raw_name = data[offset : offset + name_size]
            offset += name_size
            name = decode_cp932_text(raw_name)
        entry["name"] = name

        if entry_magic in _RESOURCE_HAS_NAME2:
            if offset + 2 > len(data):
                entry["error"] = "truncated_resource_extra_len"
                section["entries"].append(entry)
                return section, len(data)
            extra_len = struct.unpack_from("<H", data, offset)[0]
            offset += 2
            entry["extra_len"] = extra_len
            entry["name2"] = decode_cp932_text(data[offset : offset + extra_len])
            offset += extra_len

        if offset >= len(data):
            entry["error"] = "truncated_resource_flags"
            section["entries"].append(entry)
            return section, len(data)

        entry["flags"] = data[offset]
        offset += 1

        offset += _RESOURCE_POST_FMT_SKIP.get(entry_magic, 0)
        if entry_magic == b"abimgdat15\x00\x00\x00\x00\x00\x00" and entry.get("head_u32", 0) >= 2:
            # late engine builds：同一 magic，head_u32 = 2 的条目在 size 前再多 3×u32（12 字节；实测多为 0，
            # 末个 u32 常见 0x00404908）。head_u32 = 1 与 v3.1-era builds 布局相同。（2026-11-24 字节级反推）
            entry["post_fmt_extra_v2"] = data[offset : offset + 12].hex()
            offset += 12

        if offset + 4 > len(data):
            entry["error"] = "truncated_resource_size"
            section["entries"].append(entry)
            return section, len(data)

        entry_size = struct.unpack_from("<I", data, offset)[0]
        offset += 4
        entry["size"] = entry_size
        entry["data_offset"] = offset
        section["entries"].append(entry)
        offset += entry_size

    return section, offset


def build_playback_export(stream: dict, resource_entries: list[dict] | None = None) -> dict:
    slot_names: dict[int, str] = {}
    if resource_entries:
        for index, entry in enumerate(resource_entries):
            slot_names[index] = entry.get("name", f"slot_{index}")

    motions = []
    for motion in stream["motions"]:
        export_layers = []
        for layer in motion["layers"]:
            frames = []
            summary = layer.get("summary") or {}
            for record in layer["records"]:
                nf = record["named_fields"]
                slot_index = nf["resource_slot_guess"]
                frames.append(
                    {
                        "time_ms": record["time_ms"],
                        "command": nf["command_name"],
                        "render_type": nf["render_type"],
                        "render_submode": nf["render_submode"],
                        "qlie_draw_mode": nf["qlie_draw_mode"],
                        "slot_index": slot_index,
                        "slot_name": slot_names.get(slot_index) if slot_index is not None else None,
                        "x": nf["x"],
                        "y": nf["y"],
                        "scale_x": nf["scale_x"],
                        "scale_y": nf["scale_y"],
                        "display_width": nf.get("display_width"),
                        "display_height": nf.get("display_height"),
                        "transition_duration_ms": nf.get("transition_duration_ms"),
                        "alpha_1": nf.get("alpha_1"),
                        "alpha_2": nf.get("alpha_2"),
                        "is_nested_abmp": nf.get("is_nested_abmp"),
                        "param_a": nf["param_a_name"],
                        "param_b": nf["param_b_signed"],
                        "anchor_x": nf["visual_anchor_x_pct"],
                        "anchor_y": nf["visual_anchor_y_pct"],
                        "state_0": nf["state_0_name"],
                        "state_1": nf["state_1_name"],
                        "state_2": nf["state_2_name"],
                        "tail": nf["tail_state_name"],
                        "blend": nf["blend_hint"],
                    }
                )

            export_layers.append(
                {
                    "name": layer["name"],
                    "field1": layer["field1_name"],
                    "field2": layer["field2_name"],
                    "type_magic": layer["type_magic"],
                    "record_size": layer["record_size"],
                    "summary": {
                        "commands": summary.get("command_names", []),
                        "render_types": summary.get("render_types", []),
                        "render_submodes": summary.get("render_submodes", []),
                        "qlie_draw_modes": summary.get("qlie_draw_modes", []),
                        "slots": [
                            {
                                "index": slot_index,
                                "name": slot_names.get(slot_index, f"slot_{slot_index}"),
                            }
                            for slot_index in summary.get("resource_slot_guesses", [])
                        ],
                        "state_2": summary.get("state_2_names", []),
                        "tail": summary.get("tail_state_names", []),
                    },
                    "frames": frames,
                }
            )

        motions.append(
            {
                "name": motion["name"],
                "layers": export_layers,
            }
        )

    return {
        "root_name": stream["root_name"],
        "root_fields": stream["root_fields"],
        "gui_text": stream["gui_text"],
        "resource_slots": [
            {
                "index": index,
                "name": slot_names.get(index, f"slot_{index}"),
            }
            for index in sorted(slot_names)
        ],
        "motions": motions,
    }


def parse_abmp_sections(data: bytes, path_hint: str) -> dict:
    version = trim_nul_ascii(data[:16]) if len(data) >= 16 else ""
    offset = 16
    sections = []

    while offset + 16 <= len(data):
        section_magic = data[offset : offset + 16]
        offset += 16
        if section_magic not in ABMP_SECTION_MAGICS:
            sections.append(
                {
                    "kind": "unknown",
                    "magic": trim_nul_ascii(section_magic),
                    "offset": offset - 16,
                }
            )
            break

        if section_magic.startswith(b"abdata"):
            if offset + 4 > len(data):
                sections.append(
                    {
                        "kind": "data",
                        "magic": trim_nul_ascii(section_magic),
                        "offset": offset - 16,
                        "error": "truncated_data_size",
                    }
                )
                break

            size = struct.unpack_from("<I", data, offset)[0]
            offset += 4
            payload = data[offset : offset + size]
            sections.append(
                {
                    "kind": "data",
                    "magic": trim_nul_ascii(section_magic),
                    "offset": offset - 20,
                    "size": size,
                    "analysis": inspect_unknown_dat_bytes(payload, f"{path_hint}::unknown.dat"),
                }
            )
            offset += size
            continue

        section, offset = parse_abmp_resources(section_magic, data, offset)
        sections.append(section)
        if "error" in section:
            break

    return {
        "version": version,
        "sections": sections,
    }


def inspect_raw_b(path: Path) -> dict:
    data = path.read_bytes()
    markers = {}
    for marker in RAW_MARKERS:
        pos = all_positions(data, marker)
        if pos:
            markers[marker.decode("ascii")] = pos

    png_start = data.find(b"\x89PNG\r\n\x1a\n")
    jpeg_start = data.find(b"\xff\xd8\xff")
    png_end = data.find(b"IEND")
    iend_end = png_end + 8 if png_end >= 0 else -1

    container = parse_abmp_sections(data, str(path))
    resource_entries = []
    for section in container.get("sections", []):
        if section.get("kind") == "resources" and str(section.get("magic", "")).startswith("abimage"):
            resource_entries.extend(section.get("entries", []))

    playback_export = None
    for section in container.get("sections", []):
        analysis = section.get("analysis")
        if not analysis:
            continue
        onepc = analysis.get("onepc")
        if not onepc:
            continue
        playback_export = build_playback_export(onepc["abmp_stream"], resource_entries)
        break

    # Recursively parse nested ABMP resources
    nested_abmp_exports = []
    for entry in resource_entries:
        offset = entry.get("data_offset")
        size = entry.get("size")
        if not isinstance(offset, int) or not isinstance(size, int) or size < 16:
            continue
        payload = data[offset : offset + size]
        if not payload.startswith(b"abmp"):
            continue
        try:
            nested_result = inspect_raw_b_bytes(payload, f"{path}::{entry.get('name', 'nested')}")
            nested_abmp_exports.append({
                "slot_name": entry.get("name", ""),
                "slot_index": resource_entries.index(entry),
                "playback": nested_result.get("playback_export"),
                "resources": nested_result.get("nested_abmp_exports", []),
            })
        except Exception:
            pass

    if playback_export:
        playback_export["nested_abmp"] = nested_abmp_exports

    return {
        "path": str(path),
        "size": len(data),
        "container": container,
        "playback_export": playback_export,
        "nested_abmp_exports": nested_abmp_exports,
        "markers": markers,
        "header_u32": {
            "u32_00": read_u32_le(data, 0),
            "u32_04": read_u32_le(data, 4),
            "u32_08": read_u32_le(data, 8),
            "u32_0c": read_u32_le(data, 12),
        },
        "embedded_image": {
            "png_start": png_start,
            "png_end_marker": png_end,
            "png_tail_end_guess": iend_end,
            "jpeg_start": jpeg_start,
        },
        "marker_windows": {
            name: [hex_window(data, pos) for pos in positions[:3]]
            for name, positions in markers.items()
        },
    }


def inspect_raw_b_bytes(data: bytes, path_hint: str) -> dict:
    """Parse raw .b bytes (used for nested ABMP containers)."""
    container = parse_abmp_sections(data, path_hint)
    resource_entries = []
    for section in container.get("sections", []):
        if section.get("kind") == "resources" and str(section.get("magic", "")).startswith("abimage"):
            resource_entries.extend(section.get("entries", []))

    playback_export = None
    for section in container.get("sections", []):
        analysis = section.get("analysis")
        if not analysis:
            continue
        onepc = analysis.get("onepc")
        if not onepc:
            continue
        playback_export = build_playback_export(onepc["abmp_stream"], resource_entries)
        break

    # Recurse into further nested containers
    nested_exports = []
    for entry in resource_entries:
        offset = entry.get("data_offset")
        size = entry.get("size")
        if not isinstance(offset, int) or not isinstance(size, int) or size < 16:
            continue
        payload = data[offset : offset + size]
        if not payload.startswith(b"abmp"):
            continue
        try:
            nested_result = inspect_raw_b_bytes(payload, f"{path_hint}::{entry.get('name', 'nested')}")
            nested_exports.append({
                "slot_name": entry.get("name", ""),
                "slot_index": resource_entries.index(entry),
                "playback": nested_result.get("playback_export"),
                "resources": nested_result.get("nested_abmp_exports", []),
            })
        except Exception:
            pass

    if playback_export:
        playback_export["nested_abmp"] = nested_exports

    return {
        "path": path_hint,
        "size": len(data),
        "container": container,
        "playback_export": playback_export,
        "nested_abmp_exports": nested_exports,
    }


def classify_unknown_dat(markers: dict, interesting_runs: list[dict], size: int) -> dict:
    texts = [run["text"] for run in interesting_runs]
    has = lambda key: key in markers

    tags = []
    if has("abmotion") or has("motion10"):
        tags.append("motion")
    if has("ablayer") or has("layer18"):
        tags.append("layer")
    if has("TimeLine"):
        tags.append("timeline")
    if has("Preview"):
        tags.append("preview")
    if has("GUIPar") or has("GUITimeLinePar") or has("GUIPreviewPar"):
        tags.append("gui")
    if not tags:
        tags.append("opaque")

    if "timeline" in tags and "preview" in tags:
        family = "timeline_preview"
    elif "motion" in tags and "layer" in tags:
        family = "motion_layer"
    elif "motion" in tags:
        family = "motion_only"
    else:
        family = "opaque"

    return {
        "family": family,
        "tags": tags,
        "size_bucket": (
            "small" if size < 256 else
            "medium" if size < 1024 else
            "large"
        ),
        "ascii_tokens": texts[:20],
    }


def extract_cp932_hits(text: str) -> list[str]:
    hits: list[str] = []
    for token in ["GUIPar", "GUITimeLinePar", "GUIPreviewPar", "TimeLine", "Preview", "motion10", "layer18", "1000ms"]:
        if token in text and token not in hits:
            hits.append(token)
    return hits


def extract_cp932_fragments(text: str) -> list[str]:
    fragments: list[str] = []
    for match in CP932_TEXT_RE.finditer(text):
        fragment = match.group(0).strip()
        if len(fragment) < 2:
            continue
        if fragment in fragments:
            continue
        if fragment in TEXT_MARKERS:
            continue
        if fragment.startswith("1PC"):
            continue
        fragments.append(fragment)
    return fragments[:80]


def extract_gui_fields(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    matches = list(GUI_KEY_RE.finditer(text))
    for idx, match in enumerate(matches):
        key = match.group(1)
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else min(len(text), start + 160)
        payload = text[start:end].replace("\x00", "").strip()
        payload = normalize_gui_payload_v2(payload)
        if payload:
            fields[key] = payload
    return fields


def normalize_gui_payload(payload: str) -> str:
    text = payload
    text = text.replace("ｨ", "=")
    text = text.replace("ｩ", "")
    text = text.replace("＝", "=")
    text = text.lstrip("=").strip()
    for stopper in ["motion10", "layer18", "TimeLine", "Preview", "GUIPar", "GUITimeLinePar", "GUIPreviewPar"]:
        idx = text.find(stopper)
        if idx > 0:
            text = text[:idx].rstrip()
            break
    return text


def extract_prefixed_labels(data: bytes) -> list[dict]:
    labels: list[dict] = []
    seen: set[tuple[int, str]] = set()
    start = None
    current: list[int] = []

    for i, b in enumerate(data):
        if 32 <= b <= 126:
            if start is None:
                start = i
                current = [b]
            else:
                current.append(b)
            continue

        if start is not None and len(current) >= 3:
            text = bytes(current).decode("ascii", "ignore").strip()
            if text and (text.startswith("*") or any(ch.isalpha() for ch in text)):
                key = (start, text)
                if key not in seen:
                    seen.add(key)
                    labels.append({"offset": start, "text": text})
        start = None
        current = []

    if start is not None and len(current) >= 3:
        text = bytes(current).decode("ascii", "ignore").strip()
        if text and (text.startswith("*") or any(ch.isalpha() for ch in text)):
            key = (start, text)
            if key not in seen:
                labels.append({"offset": start, "text": text})

    return labels[:120]


def normalize_gui_payload_v2(payload: str) -> str:
    return normalize_gui_payload(payload)


def inspect_path(path: Path) -> dict:
    if path.is_dir():
        result = {
            "type": "directory",
            "path": str(path),
            "files": [],
        }
        for child in sorted(path.iterdir(), key=lambda p: p.name):
            if child.is_file():
                result["files"].append({
                    "name": child.name,
                    "size": child.stat().st_size,
                })
        unknown = path / "unknown.dat"
        if unknown.exists():
            result["unknown_dat"] = inspect_unknown_dat(unknown)
        return result

    suffix = path.suffix.lower()
    if suffix == ".b":
        return {"type": "abmp_raw", "analysis": inspect_raw_b(path)}
    if path.is_file():
        head = path.read_bytes()[:4]
        if path.name.lower() == "unknown.dat" or head == b"1PC\xff":
            return {"type": "unknown_dat", "analysis": inspect_unknown_dat(path)}

    return {
        "type": "file",
        "path": str(path),
        "size": path.stat().st_size,
    }


def collect_inputs(inputs: list[str], expand_dirs: bool) -> list[Path]:
    paths: list[Path] = []
    for item in inputs:
        p = Path(item)
        if expand_dirs and p.is_dir():
            for child in sorted(p.iterdir(), key=lambda x: x.name):
                paths.append(child)
        else:
            paths.append(p)
    return paths


def build_summary(results: list[dict]) -> dict:
    summary = {
        "by_type": {},
        "unknown_dat_families": {},
        "unknown_dat_paths": [],
    }

    for result in results:
        summary["by_type"][result["type"]] = summary["by_type"].get(result["type"], 0) + 1

        unknown = None
        if result["type"] == "directory":
            unknown = result.get("unknown_dat")
        elif result["type"] == "unknown_dat":
            unknown = result.get("analysis")

        if unknown:
            family = unknown["signature"]["family"]
            summary["unknown_dat_families"][family] = summary["unknown_dat_families"].get(family, 0) + 1
            summary["unknown_dat_paths"].append({
                "path": unknown["path"],
                "family": family,
                "tags": unknown["signature"]["tags"],
                "size": unknown["size"],
            })

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect QLiE ABMP .b files and extracted unknown.dat metadata.")
    parser.add_argument("inputs", nargs="+", help="Paths to .b files, extracted directories, or unknown.dat files.")
    parser.add_argument("-o", "--output", help="Write JSON report to this file.")
    parser.add_argument("--expand-dirs", action="store_true", help="Expand input directories one level and inspect children instead.")
    args = parser.parse_args()

    resolved_inputs = collect_inputs(args.inputs, args.expand_dirs)
    report = {
        "inputs": [str(p) for p in resolved_inputs],
        "results": [inspect_path(p) for p in resolved_inputs],
    }
    report["summary"] = build_summary(report["results"])

    report["schema_doc"] = _RECORD_SCHEMA_DOC
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
