from __future__ import annotations

import copy
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .ass_outline_wipe import format_ass_color_rgba, parse_ass_color_rgba
from .chromalyric import find_chromalyric_exe
from .model import (
    KbpExtendedPalette,
    KbpHeader,
    KbpStyle,
    KbpStyleExtendedColors,
    atomic_write_text,
    read_kbp_text,
    style_index_to_letter,
    style_letter_to_index,
)

_BG_HEX_RE = re.compile(r"^#?(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_STYLE_SLOT_RE = re.compile(r"^Style(\d+)_(.*?)(_fixed)?$", re.IGNORECASE)
_BG_COMMENT_PREFIX = "; kbputils_background_1.0 color:"
_META_COMMENT_PREFIX = "; chromalyric_style_meta:"
_BAKED_EFFECT_PREFIXES = ("ChromaShadow", "ChromaShadow2D", "ChromaOutlineWipe")


def _normalize_bg_hex(raw: str) -> str:
    cleaned = str(raw or "").strip()
    if not cleaned or not _BG_HEX_RE.match(cleaned):
        return ""
    h = cleaned.lstrip("#").upper()
    if len(h) == 8 and h.startswith("FF"):
        return "#" + h[2:]
    return "#" + h


def parse_bg_hex_rgba(hex_str: str) -> Optional[Tuple[int, int, int, int]]:
    """
    Parse a background hex string (`#RRGGBB` or `#AARRGGBB`, Qt/ChromaLyric alpha convention
    where `FF` is opaque and `00` is transparent) into `(r, g, b, alpha_qt)`.
    """
    norm = _normalize_bg_hex(hex_str)
    if not norm:
        return None
    h = norm[1:]
    if len(h) == 8:
        return (int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16), int(h[0:2], 16))
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)


def _parse_style_slot_key(name: str) -> Optional[Tuple[int, bool]]:
    m = _STYLE_SLOT_RE.match(str(name or "").strip())
    if not m:
        return None
    return (int(m.group(1)), bool(m.group(3)))


def _split_style_fields(payload: str, format_cols: List[str]) -> Dict[str, str]:
    parts = [p.strip() for p in payload.split(",")]
    if format_cols:
        if len(parts) < len(format_cols):
            parts += [""] * (len(format_cols) - len(parts))
        elif len(parts) > len(format_cols):
            head = parts[: len(format_cols) - 1]
            tail = ",".join(parts[len(format_cols) - 1 :])
            parts = head + [tail]
        return dict(zip(format_cols, parts))
    return {}


def _format_style_line(fields: Dict[str, str], format_cols: List[str]) -> str:
    return "Style: " + ",".join(str(fields.get(col, "")) for col in format_cols)


def _match_snapshot_style(
    fresh_name: str,
    snap_styles: Dict[str, Dict[str, str]],
    slot_lookup: Dict[Tuple[int, bool], Tuple[str, Dict[str, str]]],
) -> Tuple[Optional[str], Optional[Dict[str, str]]]:
    if fresh_name in snap_styles:
        return fresh_name, snap_styles[fresh_name]
    slot_key = _parse_style_slot_key(fresh_name)
    if slot_key is not None and slot_key in slot_lookup:
        return slot_lookup[slot_key]
    return None, None


def extract_ass_style_snapshot(ass_path: str | Path) -> Optional[Dict[str, Any]]:
    """
    Read `[V4+ Styles]`, `; chromalyric_style_meta:`, and `; kbputils_background_1.0 color:`
    from an `.ass` file on disk. Returns None if no style rows are found.
    """
    p = Path(ass_path)
    if not p.is_file():
        return None
    try:
        raw_text = read_kbp_text(p, allow_bom=True)
        st = p.stat()
    except OSError:
        return None

    lines = raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    section = ""
    format_cols: List[str] = []
    styles: Dict[str, Dict[str, str]] = {}
    style_meta: Dict[str, Dict[str, Any]] = {}
    background_hex = ""
    play_res_x = 1920
    play_res_y = 1080
    has_baked_effects = False

    for line in lines:
        stripped = line.strip()
        lower = stripped.lower()
        if lower.startswith("; kbputils_background_1.0 color:"):
            val = re.split(r"color:", stripped, maxsplit=1, flags=re.IGNORECASE)[1].strip()
            norm = _normalize_bg_hex(val)
            if norm:
                background_hex = norm
            continue
        if lower.startswith("; chromalyric_style_meta:"):
            payload = stripped.split(":", 1)[1].strip()
            try:
                parsed = json.loads(payload)
                if isinstance(parsed, dict):
                    style_meta = {
                        str(k): dict(v)
                        for k, v in parsed.items()
                        if isinstance(v, dict)
                    }
            except Exception:
                pass
            continue

        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip().lower()
            continue

        if section in ("", "script info"):
            if lower.startswith("playresx:"):
                try:
                    rx = int(round(float(stripped.split(":", 1)[1].strip())))
                    if rx > 0:
                        play_res_x = rx
                except ValueError:
                    pass
            elif lower.startswith("playresy:"):
                try:
                    ry = int(round(float(stripped.split(":", 1)[1].strip())))
                    if ry > 0:
                        play_res_y = ry
                except ValueError:
                    pass
        elif section in ("v4+ styles", "v4 styles"):
            if lower.startswith("format:"):
                fmt_payload = stripped.split(":", 1)[1]
                format_cols = [c.strip() for c in fmt_payload.split(",") if c.strip()]
            elif lower.startswith("style:"):
                payload = stripped.split(":", 1)[1].lstrip()
                fields = _split_style_fields(payload, format_cols)
                name = fields.get("Name", "").strip()
                if name:
                    styles[name] = fields
        elif section == "events" and lower.startswith("dialogue:"):
            d_parts = stripped.split(":", 1)[1].split(",", 9)
            if len(d_parts) == 10:
                effect = d_parts[8].strip()
                if effect.startswith(_BAKED_EFFECT_PREFIXES):
                    has_baked_effects = True

    if not styles:
        return None

    for sname, sfields in styles.items():
        meta_entry = style_meta.get(sname)
        if not isinstance(meta_entry, dict) or "spacing" not in meta_entry:
            continue
        cur_sp = _safe_float(sfields.get("Spacing"))
        if cur_sp is None or abs(cur_sp) < 1e-6:
            meta_sp = _safe_float(meta_entry.get("spacing"))
            if meta_sp is not None and abs(meta_sp) > 1e-6:
                sfields["Spacing"] = f"{meta_sp:g}"

    # Also treat style_meta flags that require ChromaLyric baking as baked effects
    if not has_baked_effects:
        for sname, meta in style_meta.items():
            if not isinstance(meta, dict):
                continue
            if meta.get("is_3d") is True or meta.get("outline_wipe") is True:
                has_baked_effects = True
                break
            if "angle" in meta and sname in styles:
                try:
                    sh = float(styles[sname].get("Shadow", 0) or 0)
                    if sh > 0:
                        has_baked_effects = True
                        break
                except (TypeError, ValueError):
                    pass

    return {
        "version": 1,
        "source_ass_path": str(p),
        "source_mtime_ns": int(st.st_mtime_ns),
        "play_res_x": int(play_res_x),
        "play_res_y": int(play_res_y),
        "style_format": format_cols,
        "styles": styles,
        "style_meta": style_meta,
        "background_hex": background_hex,
        "has_baked_chromalyric_effects": bool(has_baked_effects),
    }


def snapshot_needs_chromalyric_rebake(snapshot: Optional[Dict[str, Any]]) -> bool:
    """Return True if the snapshot requires a ChromaLyric CLI bake pass for 3D shadows, angled shadows, or outline wipe."""
    if not isinstance(snapshot, dict):
        return False
    if snapshot.get("has_baked_chromalyric_effects"):
        return True
    style_meta = snapshot.get("style_meta")
    styles = snapshot.get("styles")
    if not isinstance(style_meta, dict):
        return False
    for sname, meta in style_meta.items():
        if not isinstance(meta, dict):
            continue
        if meta.get("is_3d") is True or meta.get("outline_wipe") is True:
            return True
        if "angle" in meta and isinstance(styles, dict) and sname in styles:
            try:
                sh = float(styles[sname].get("Shadow", 0) or 0)
                if sh > 0:
                    return True
            except (TypeError, ValueError):
                pass
    return False


def transplant_ass_style_snapshot_to_text(
    ass_text: str,
    snapshot: Dict[str, Any],
) -> Tuple[str, bool]:
    """
    Apply a saved ASS style snapshot (`[V4+ Styles]`, `; chromalyric_style_meta:`,
    and `; kbputils_background_1.0 color:`) verbatim onto freshly generated ASS text.
    Returns `(updated_text, transplanted_any)`.
    """
    if not isinstance(snapshot, dict):
        return ass_text, False

    snap_styles_raw = snapshot.get("styles")
    snap_styles: Dict[str, Dict[str, str]] = (
        {str(k): {str(ck): str(cv) for ck, cv in v.items()} for k, v in snap_styles_raw.items() if isinstance(v, dict)}
        if isinstance(snap_styles_raw, dict)
        else {}
    )
    snap_meta_raw = snapshot.get("style_meta")
    snap_meta: Dict[str, Dict[str, Any]] = (
        {str(k): dict(v) for k, v in snap_meta_raw.items() if isinstance(v, dict)}
        if isinstance(snap_meta_raw, dict)
        else {}
    )
    bg_hex = _normalize_bg_hex(str(snapshot.get("background_hex", "") or ""))

    slot_lookup: Dict[Tuple[int, bool], Tuple[str, Dict[str, str]]] = {}
    for sname, sfields in snap_styles.items():
        sk = _parse_style_slot_key(sname)
        if sk is not None and sk not in slot_lookup:
            slot_lookup[sk] = (sname, sfields)

    use_crlf = "\r\n" in ass_text
    lines = ass_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    had_trailing_nl = ass_text.endswith(("\n", "\r"))
    if had_trailing_nl and lines and lines[-1] == "":
        lines.pop()

    section = ""
    fresh_format_cols: List[str] = []
    events_format_cols: List[str] = []
    name_remap: Dict[str, str] = {}
    neg_spacing_by_style: Dict[str, float] = {}
    transplanted_any = False

    new_lines: List[str] = []
    for line in lines:
        stripped = line.strip()
        lower = stripped.lower()

        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip().lower()
            new_lines.append(line)
            continue

        if section in ("v4+ styles", "v4 styles"):
            if lower.startswith("format:"):
                fmt_payload = stripped.split(":", 1)[1]
                fresh_format_cols = [c.strip() for c in fmt_payload.split(",") if c.strip()]
                new_lines.append(line)
                continue
            if lower.startswith("style:") and fresh_format_cols:
                payload = stripped.split(":", 1)[1].lstrip()
                fresh_fields = _split_style_fields(payload, fresh_format_cols)
                fresh_name = fresh_fields.get("Name", "").strip()
                matched_name, matched_fields = _match_snapshot_style(fresh_name, snap_styles, slot_lookup)
                if matched_fields is not None and matched_name is not None:
                    merged = dict(fresh_fields)
                    for col in fresh_format_cols:
                        if col == "Name":
                            merged[col] = fresh_name
                        elif col in matched_fields:
                            merged[col] = matched_fields[col]
                    sp_val = _safe_float(merged.get("Spacing"))
                    if (sp_val is None or abs(sp_val) < 1e-6) and matched_name in snap_meta:
                        sp_val = _safe_float(snap_meta[matched_name].get("spacing"))
                        if sp_val is not None and abs(sp_val) > 1e-6:
                            merged["Spacing"] = f"{sp_val:g}"
                    if sp_val is not None and sp_val < -1e-6:
                        neg_spacing_by_style[fresh_name] = float(sp_val)
                    name_remap[matched_name] = fresh_name
                    new_lines.append(_format_style_line(merged, fresh_format_cols))
                    transplanted_any = True
                    continue

        elif section == "events" and neg_spacing_by_style:
            if lower.startswith("format:"):
                fmt_payload = stripped.split(":", 1)[1]
                events_format_cols = [c.strip() for c in fmt_payload.split(",") if c.strip()]
                new_lines.append(line)
                continue
            if lower.startswith("dialogue:") and events_format_cols:
                prefix, payload = line.split(":", 1)
                raw_parts = payload.split(",", len(events_format_cols) - 1)
                if len(raw_parts) == len(events_format_cols):
                    style_idx = next(
                        (i for i, c in enumerate(events_format_cols) if c.lower() == "style"),
                        -1,
                    )
                    text_idx = len(events_format_cols) - 1
                    if style_idx >= 0:
                        d_style = raw_parts[style_idx].strip()
                        neg_sp = neg_spacing_by_style.get(d_style)
                        if neg_sp is not None:
                            d_text = raw_parts[text_idx]
                            cleaned_txt = re.sub(r"\\fsp-?[0-9.]+", "", d_text).replace("{}", "")
                            fsp_str = f"{neg_sp:g}"
                            raw_parts[text_idx] = f"{{\\fsp{fsp_str}}}{cleaned_txt}"
                            new_lines.append(f"{prefix}:" + ",".join(raw_parts))
                            continue

        new_lines.append(line)

    # Remap style_meta keys if any styles were renamed (matched by slot index)
    merged_meta: Dict[str, Dict[str, Any]] = {}
    if snap_meta:
        for old_name, meta_val in snap_meta.items():
            target_name = name_remap.get(old_name, old_name)
            merged_meta[target_name] = dict(meta_val)

    def _upsert_comment(prefix: str, full_line: str) -> None:
        prefix_lower = prefix.lower()
        for i, ln in enumerate(new_lines):
            if ln.strip().lower().startswith(prefix_lower):
                new_lines[i] = full_line
                return
        # Insert right before [V4+ Styles] / [Events] if possible, else append
        insert_idx = len(new_lines)
        for i, ln in enumerate(new_lines):
            s = ln.strip().lower()
            if s in ("[v4+ styles]", "[v4 styles]", "[events]"):
                insert_idx = i
                break
        if insert_idx > 0 and new_lines[insert_idx - 1].strip() == "":
            new_lines.insert(insert_idx - 1, full_line)
        else:
            new_lines.insert(insert_idx, full_line)

    if merged_meta:
        meta_line = f"{_META_COMMENT_PREFIX} {json.dumps(merged_meta, separators=(',', ':'))}"
        _upsert_comment(_META_COMMENT_PREFIX, meta_line)
        transplanted_any = True

    if bg_hex:
        bg_line = f"{_BG_COMMENT_PREFIX} {bg_hex}"
        _upsert_comment(_BG_COMMENT_PREFIX, bg_line)
        transplanted_any = True

    nl = "\r\n" if use_crlf else "\n"
    out = nl.join(new_lines)
    if had_trailing_nl:
        out += nl
    return out, transplanted_any


def _parse_hex24_rgb(hex_str: str) -> Optional[Tuple[int, int, int]]:
    rgba = parse_bg_hex_rgba(hex_str)
    if rgba is None:
        return None
    return (rgba[0], rgba[1], rgba[2])


def _ass_col_to_rgb(val: Any, fallback: Tuple[int, int, int]) -> Tuple[int, int, int]:
    r, g, b, _a = parse_ass_color_rgba(val, (fallback[0], fallback[1], fallback[2], 0))
    return (r, g, b)


def _replace_ass_col_rgb(existing_val: Any, rgb: Tuple[int, int, int]) -> str:
    _r, _g, _b, cur_a = parse_ass_color_rgba(existing_val, (rgb[0], rgb[1], rgb[2], 0))
    return format_ass_color_rgba((rgb[0], rgb[1], rgb[2], cur_a)).rstrip("&")


def _safe_float(val: Any) -> Optional[float]:
    if val is None or str(val).strip() == "":
        return None
    try:
        return float(str(val).strip())
    except (TypeError, ValueError):
        return None


def _snapshot_scale(snapshot: Dict[str, Any]) -> float:
    try:
        rx = max(1, int(snapshot.get("play_res_x") or 1920))
    except (TypeError, ValueError):
        rx = 1920
    try:
        ry = max(1, int(snapshot.get("play_res_y") or 1080))
    except (TypeError, ValueError):
        ry = 1080
    return max(1e-6, min(rx / 300.0, ry / 216.0))


def map_snapshot_styles_to_letters(
    snapshot: Dict[str, Any],
    header_styles: Optional[Dict[str, KbpStyle]] = None,
) -> Dict[str, Tuple[str, Dict[str, str]]]:
    """
    Map KBP style letters (`"A"`..`"T"`) to `(ass_style_name, fields_dict)` for non-`_fixed`
    styles in `snapshot`. Matches `StyleNN_*` slot keys first, then case-insensitive style
    name matches, and finally falls back to positional mapping if zero styles matched.
    """
    snap_styles = snapshot.get("styles") if isinstance(snapshot, dict) else None
    if not isinstance(snap_styles, dict):
        return {}

    mapped: Dict[str, Tuple[str, Dict[str, str]]] = {}
    used_names: set[str] = set()

    # Pass 1: StyleNN_* slot keys
    for sname, fields in snap_styles.items():
        if not isinstance(fields, dict):
            continue
        sk = _parse_style_slot_key(sname)
        if sk is None:
            continue
        num, is_fixed = sk
        if is_fixed:
            continue
        s_idx = num - 1
        if 0 <= s_idx < 20:
            letter = style_index_to_letter(s_idx)
            if letter not in mapped:
                mapped[letter] = (str(sname), fields)
                used_names.add(str(sname))

    # Pass 2: case-insensitive name match against header_styles
    if header_styles:
        unmapped_by_name: Dict[str, str] = {}
        for lt, st in sorted(header_styles.items(), key=lambda kv: style_letter_to_index(kv[0])):
            lt_u = str(lt).strip().upper()
            if lt_u in mapped:
                continue
            st_name = str(getattr(st, "name", "") or "").strip().lower()
            if st_name and st_name not in unmapped_by_name:
                unmapped_by_name[st_name] = lt_u
        for sname, fields in snap_styles.items():
            sname_s = str(sname)
            if sname_s in used_names or not isinstance(fields, dict):
                continue
            if sname_s.lower().endswith("_fixed"):
                continue
            hit_letter = unmapped_by_name.get(sname_s.strip().lower())
            if hit_letter and hit_letter not in mapped:
                mapped[hit_letter] = (sname_s, fields)
                used_names.add(sname_s)

    # Pass 3: positional fallback when zero styles matched passes 1-2
    if not mapped:
        remaining = [
            (str(sname), fields)
            for sname, fields in snap_styles.items()
            if isinstance(fields, dict) and not str(sname).lower().endswith("_fixed")
        ]
        if header_styles:
            target_letters = [
                str(lt).strip().upper()
                for lt in sorted(header_styles.keys(), key=style_letter_to_index)
            ]
        else:
            target_letters = [style_index_to_letter(i) for i in range(min(20, len(remaining)))]
        for lt, (sname_s, fields) in zip(target_letters, remaining):
            if lt not in mapped:
                mapped[lt] = (sname_s, fields)

    return mapped


def resolve_snapshot_style_for_letter(
    snapshot: Optional[Dict[str, Any]],
    letter: str,
    style_name: str = "",
    header_styles: Optional[Dict[str, KbpStyle]] = None,
) -> Tuple[Optional[str], Optional[Dict[str, str]], Optional[Dict[str, Any]]]:
    """
    Resolve `(ass_style_name, fields_dict, meta_dict)` from `snapshot` for KBP style `letter`.
    Returns `(None, None, None)` if no match exists.
    """
    if not isinstance(snapshot, dict):
        return None, None, None
    lt_u = (letter or "").strip().upper()
    if not lt_u:
        return None, None, None

    eff_header_styles = header_styles
    if not eff_header_styles and style_name:
        eff_header_styles = {lt_u: KbpStyle(index=max(0, style_letter_to_index(lt_u)), name=style_name)}

    mapped = map_snapshot_styles_to_letters(snapshot, eff_header_styles)
    hit = mapped.get(lt_u)
    if hit is None:
        return None, None, None
    sname, fields = hit
    snap_meta = snapshot.get("style_meta")
    meta_entry = (
        snap_meta.get(sname)
        if isinstance(snap_meta, dict) and isinstance(snap_meta.get(sname), dict)
        else None
    )
    return sname, fields, meta_entry


def resolve_snapshot_spacing_1080(
    snapshot: Optional[Dict[str, Any]],
    letter: str,
    style_name: str = "",
    header_styles: Optional[Dict[str, KbpStyle]] = None,
) -> float:
    """
    Resolve the ASS `Spacing` (kerning) for KBP style `letter` scaled to 1920x1080 logical pixels.
    Returns `0.0` if no snapshot or style match exists.
    """
    if not isinstance(snapshot, dict):
        return 0.0
    _sname, fields, meta_entry = resolve_snapshot_style_for_letter(
        snapshot, letter, style_name, header_styles
    )
    if fields is None and meta_entry is None:
        return 0.0
    raw_sp = _safe_float(fields.get("Spacing")) if isinstance(fields, dict) else None
    if (raw_sp is None or abs(raw_sp) < 1e-6) and isinstance(meta_entry, dict):
        meta_sp = _safe_float(meta_entry.get("spacing"))
        if meta_sp is not None and abs(meta_sp) > 1e-6:
            raw_sp = meta_sp
    if raw_sp is None or abs(raw_sp) < 1e-6:
        return 0.0
    try:
        play_res_x = max(1, int(snapshot.get("play_res_x") or 1920))
    except (TypeError, ValueError):
        play_res_x = 1920
    try:
        play_res_y = max(1, int(snapshot.get("play_res_y") or 1080))
    except (TypeError, ValueError):
        play_res_y = 1080
    res_scale = min(1920.0 / play_res_x, 1080.0 / play_res_y)
    return float(raw_sp) * res_scale


def apply_snapshot_to_extended_palette(
    ext_pal: KbpExtendedPalette,
    snapshot: Dict[str, Any],
    *,
    header_styles: Optional[Dict[str, KbpStyle]] = None,
) -> Tuple[bool, Optional[bool]]:
    """
    Populate a `KbpExtendedPalette` from an ASS style snapshot.
    Returns `(palette_changed, outline_wipe_enabled_or_none)`.
    """
    changed = False
    bg_rgb = _parse_hex24_rgb(str(snapshot.get("background_hex", "") or ""))
    if bg_rgb is not None:
        if ext_pal.background_rgb != bg_rgb or not ext_pal.enabled:
            ext_pal.background_rgb = bg_rgb
            ext_pal.enabled = True
            changed = True

    snap_meta = snapshot.get("style_meta") if isinstance(snapshot.get("style_meta"), dict) else {}
    mapped = map_snapshot_styles_to_letters(snapshot, header_styles)

    for letter, (sname, fields) in mapped.items():
        existing = ext_pal.styles.get(letter) or KbpStyleExtendedColors(
            text_rgb=(255, 255, 255),
            outline_rgb=(0, 0, 0),
            wipe_rgb=(255, 255, 0),
            wipe_outline_rgb=(0, 0, 0),
        )
        text_rgb = _ass_col_to_rgb(fields.get("SecondaryColour"), existing.text_rgb)
        wipe_rgb = _ass_col_to_rgb(fields.get("PrimaryColour"), existing.wipe_rgb)
        out_rgb = _ass_col_to_rgb(fields.get("OutlineColour"), existing.outline_rgb)
        meta_entry = snap_meta.get(sname) if isinstance(snap_meta, dict) else None
        wo_source = (
            meta_entry.get("outline_wipe_color")
            if isinstance(meta_entry, dict) and meta_entry.get("outline_wipe_color")
            else fields.get("BackColour")
        )
        wo_rgb = _ass_col_to_rgb(wo_source, existing.wipe_outline_rgb)
        updated = KbpStyleExtendedColors(
            text_rgb=text_rgb,
            outline_rgb=out_rgb,
            wipe_rgb=wipe_rgb,
            wipe_outline_rgb=wo_rgb,
        )
        if ext_pal.styles.get(letter) != updated or not ext_pal.enabled:
            ext_pal.styles[letter] = updated
            ext_pal.enabled = True
            changed = True

    outline_wipe_val: Optional[bool] = None
    if isinstance(snap_meta, dict):
        has_explicit_ow = any(
            isinstance(v, dict) and "outline_wipe" in v
            for v in snap_meta.values()
        )
        if has_explicit_ow:
            outline_wipe_val = any(
                bool(v.get("outline_wipe"))
                for v in snap_meta.values()
                if isinstance(v, dict)
            )
    return changed, outline_wipe_val


def sync_snapshot_into_kbp_header(header: KbpHeader, snapshot: Dict[str, Any]) -> bool:
    """
    Store a deep copy of `snapshot` on `header.ass_style_snapshot` and mirror
    background hex, 24-bit style colors, typography, outline/shadow metrics,
    KBS 12-bit palette/`raw_lines`, and outline-wipe toggle into `header`.
    Returns True if any header styling field changed.
    """
    snap_copy = copy.deepcopy(snapshot)
    changed = header.ass_style_snapshot != snap_copy
    header.ass_style_snapshot = snap_copy

    pal_changed, ow_val = apply_snapshot_to_extended_palette(
        header.extended_palette,
        snap_copy,
        header_styles=header.styles,
    )
    if pal_changed:
        changed = True

    scale = _snapshot_scale(snap_copy)
    snap_meta = snap_copy.get("style_meta") if isinstance(snap_copy.get("style_meta"), dict) else {}
    mapped = map_snapshot_styles_to_letters(snap_copy, header.styles)

    for letter, (sname, fields) in mapped.items():
        st = header.styles.get(letter)
        if st is None:
            continue

        raw_font = str(fields.get("Fontname", "") or "").strip()
        font_name = raw_font if raw_font else None

        ass_fs = _safe_float(fields.get("Fontsize"))
        font_size = max(6, min(96, int(round(ass_fs / (scale * 1.4))))) if (ass_fs is not None and ass_fs > 0) else None

        raw_bold = _safe_float(fields.get("Bold"))
        raw_italic = _safe_float(fields.get("Italic"))
        font_style: Optional[str] = None
        if raw_bold is not None or raw_italic is not None:
            is_bold = (raw_bold != 0) if raw_bold is not None else st.is_bold
            is_italic = (raw_italic != 0) if raw_italic is not None else st.is_italic
            if is_bold and is_italic:
                font_style = "BI"
            elif is_bold:
                font_style = "B"
            elif is_italic:
                font_style = "I"
            else:
                font_style = "R"

        if header.set_style_font(letter, font_name=font_name, font_size=font_size, font_style=font_style):
            changed = True

        ass_outline = _safe_float(fields.get("Outline"))
        if ass_outline is not None and ass_outline >= 0:
            o_cdg = max(0, min(15, int(round(ass_outline / scale))))
            new_ow = (o_cdg, o_cdg, o_cdg, o_cdg)
            if st.outline_widths != new_ow:
                st.outline_widths = new_ow
                changed = True

        ass_shadow = _safe_float(fields.get("Shadow"))
        if ass_shadow is not None and ass_shadow >= 0:
            if ass_shadow > 0:
                meta_entry = snap_meta.get(sname) if isinstance(snap_meta, dict) else None
                angle_val = _safe_float(meta_entry.get("angle")) if isinstance(meta_entry, dict) else None
                angle_deg = angle_val if angle_val is not None else 45.0
                rad = math.radians(angle_deg)
                sh_x = max(0, min(15, int(round(abs(ass_shadow * math.cos(rad)) / scale))))
                sh_y = max(0, min(15, int(round(abs(ass_shadow * math.sin(rad)) / scale))))
                new_sh = (sh_x, sh_y)
            else:
                new_sh = (0, 0)
            if st.shadow_offset != new_sh:
                st.shadow_offset = new_sh
                changed = True

    style_rgbs = {lt: header.effective_style_colors(lt) for lt in header.styles}
    header.rebuild_kbs_palette_and_raw_lines(
        bg_rgb=header.effective_background_rgb(),
        style_rgbs=style_rgbs,
    )

    if ow_val is not None and header.outline_wipe_enabled != ow_val:
        header.outline_wipe_enabled = ow_val
        changed = True
    return changed


def sync_kbp_header_into_snapshot(header: KbpHeader, *, sync_outline_wipe: bool = False) -> None:
    """
    Propagate edits made in MJKB (Project Settings or Outline Wipe toggle) back into
    `header.ass_style_snapshot` without losing untouched ASS alpha values or ChromaLyric metadata.
    """
    snap = header.ass_style_snapshot
    if not isinstance(snap, dict):
        return

    bg_r, bg_g, bg_b = header.effective_background_rgb()
    existing_bg = _normalize_bg_hex(str(snap.get("background_hex", "") or ""))
    if len(existing_bg) == 9 and existing_bg[1:3] != "FF":
        snap["background_hex"] = f"#{existing_bg[1:3]}{bg_r:02X}{bg_g:02X}{bg_b:02X}"
    else:
        snap["background_hex"] = f"#{bg_r:02X}{bg_g:02X}{bg_b:02X}"

    scale = _snapshot_scale(snap)
    raw_meta = snap.get("style_meta")
    snap_meta: Dict[str, Dict[str, Any]] = raw_meta if isinstance(raw_meta, dict) else {}
    snap["style_meta"] = snap_meta

    mapped = map_snapshot_styles_to_letters(snap, header.styles)
    for letter, (sname, fields) in mapped.items():
        st = header.styles.get(letter)
        if st is None:
            continue

        fields["Fontname"] = st.font_name

        cur_ass_fs = _safe_float(fields.get("Fontsize"))
        cur_kbp_fs = (
            max(6, min(96, int(round(cur_ass_fs / (scale * 1.4)))))
            if (cur_ass_fs is not None and cur_ass_fs > 0)
            else None
        )
        if cur_kbp_fs != st.font_size:
            fields["Fontsize"] = f"{st.font_size * scale * 1.4:g}"

        fields["Bold"] = "-1" if st.is_bold else "0"
        fields["Italic"] = "-1" if st.is_italic else "0"

        t_rgb, o_rgb, w_rgb, wo_rgb = header.effective_style_colors(letter)
        fields["SecondaryColour"] = _replace_ass_col_rgb(fields.get("SecondaryColour"), t_rgb)
        fields["PrimaryColour"] = _replace_ass_col_rgb(fields.get("PrimaryColour"), w_rgb)
        fields["OutlineColour"] = _replace_ass_col_rgb(fields.get("OutlineColour"), o_rgb)

        existing_meta = snap_meta.get(sname)
        if isinstance(existing_meta, dict):
            ow_src = existing_meta.get("outline_wipe_color") or fields.get("BackColour")
            existing_meta["outline_wipe_color"] = _replace_ass_col_rgb(ow_src, wo_rgb)
        else:
            back_rgb = parse_ass_color_rgba(fields.get("BackColour"), (wo_rgb[0], wo_rgb[1], wo_rgb[2], 0))[:3]
            if back_rgb != wo_rgb or sync_outline_wipe:
                snap_meta[sname] = {
                    "outline_wipe_color": _replace_ass_col_rgb(fields.get("BackColour"), wo_rgb)
                }

    if sync_outline_wipe:
        snap_styles = snap.get("styles")
        if isinstance(snap_styles, dict):
            for sname in snap_styles:
                if str(sname).lower().endswith("_fixed"):
                    continue
                meta_entry = snap_meta.get(sname)
                if not isinstance(meta_entry, dict):
                    meta_entry = {}
                    snap_meta[sname] = meta_entry
                meta_entry["outline_wipe"] = bool(header.outline_wipe_enabled)

        needs_rebake = False
        if isinstance(snap_styles, dict):
            for sname, meta_entry in snap_meta.items():
                if not isinstance(meta_entry, dict):
                    continue
                if meta_entry.get("is_3d") is True or meta_entry.get("outline_wipe") is True:
                    needs_rebake = True
                    break
                if "angle" in meta_entry and sname in snap_styles:
                    sh_val = _safe_float(snap_styles[sname].get("Shadow"))
                    if sh_val is not None and sh_val > 0:
                        needs_rebake = True
                        break
        snap["has_baked_chromalyric_effects"] = needs_rebake


def backup_existing_ass(ass_path: str | Path) -> Optional[Path]:
    """Create `<name>.ass.bak` beside an existing `.ass` file before overwriting it."""
    p = Path(ass_path)
    if not p.is_file():
        return None
    bak_path = p.with_name(p.name + ".bak")
    shutil.copy2(p, bak_path)
    return bak_path


def rebake_ass_with_chromalyric(
    ass_path: str | Path,
    chromalyric_exe: Optional[str | Path] = None,
    *,
    timeout_sec: float = 120.0,
) -> bool:
    """
    Run `ChromaLyric.exe <tmp.ass> --cli --out <tmp.ass>` silently to deterministically
    re-bake 3D shadows, angled 2D shadows, and outline wipes onto updated lyrics.
    Returns True if rebaked successfully, False if ChromaLyric executable is unavailable.
    """
    exe = find_chromalyric_exe(str(chromalyric_exe) if chromalyric_exe else "")
    if exe is None or not exe.is_file():
        return False

    target = Path(ass_path).resolve()
    if not target.is_file():
        raise FileNotFoundError(f"ASS subtitle file not found for rebake:\n{target}")

    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.stem}.", suffix=".ass")
    os.close(fd)
    tmp_ass = Path(tmp_name)
    shutil.copy2(target, tmp_ass)

    cmd = [str(exe), str(tmp_ass), "--cli", "--out", str(tmp_ass)]
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(exe.parent),
                creationflags=creationflags,
                timeout=timeout_sec,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"ChromaLyric CLI timed out after {int(timeout_sec)} seconds.") from None

        if res.returncode != 0:
            detail = "\n".join(
                part.strip() for part in (res.stderr, res.stdout) if part and part.strip()
            ).strip()
            if detail:
                raise RuntimeError(f"ChromaLyric CLI rebake failed (exit code {res.returncode}):\n{detail}")
            raise RuntimeError(f"ChromaLyric CLI rebake failed (exit code {res.returncode}).")

        if tmp_ass.is_file() and tmp_ass.stat().st_size > 0:
            os.replace(tmp_ass, target)
            return True
        return False
    finally:
        try:
            tmp_ass.unlink(missing_ok=True)
        except OSError:
            pass


def persist_ass_style_snapshot_to_mjkp(
    mjkp_path: str | Path,
    snapshot: Dict[str, Any],
    *,
    sync_extended_palette: bool = True,
) -> bool:
    """
    Update an existing `.mjkp` file with `ass_style_snapshot` (and optionally sync
    its `extended_palette` and `outline_wipe_enabled`). Returns True if written.
    """
    p = Path(mjkp_path)
    if not p.is_file():
        return False
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return False
    except Exception:
        return False

    data["ass_style_snapshot"] = copy.deepcopy(snapshot)
    if sync_extended_palette:
        raw_ext = data.get("extended_palette")
        ext_pal = (
            KbpExtendedPalette.from_dict(raw_ext)
            if isinstance(raw_ext, dict)
            else KbpExtendedPalette()
        )
        pal_changed, ow_val = apply_snapshot_to_extended_palette(ext_pal, snapshot)
        if pal_changed or ext_pal.enabled:
            data["extended_palette"] = ext_pal.to_dict()
        if ow_val is not None:
            data["outline_wipe_enabled"] = bool(ow_val)

    atomic_write_text(p, json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return True
