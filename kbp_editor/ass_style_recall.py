from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .ass_outline_wipe import parse_ass_color_rgba
from .chromalyric import find_chromalyric_exe
from .model import (
    KbpExtendedPalette,
    KbpHeader,
    KbpStyleExtendedColors,
    atomic_write_text,
    read_kbp_text,
    style_index_to_letter,
)

_HEX6_RE = re.compile(r"^#?[0-9a-fA-F]{6}$")
_STYLE_SLOT_RE = re.compile(r"^Style(\d+)_(.*?)(_fixed)?$", re.IGNORECASE)
_BG_COMMENT_PREFIX = "; kbputils_background_1.0 color:"
_META_COMMENT_PREFIX = "; chromalyric_style_meta:"
_BAKED_EFFECT_PREFIXES = ("ChromaShadow", "ChromaShadow2D", "ChromaOutlineWipe")


def _normalize_hex6(raw: str) -> str:
    cleaned = str(raw or "").strip()
    if not cleaned:
        return ""
    if _HEX6_RE.match(cleaned):
        return "#" + cleaned.lstrip("#").upper()
    return ""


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
    has_baked_effects = False

    for line in lines:
        stripped = line.strip()
        lower = stripped.lower()
        if lower.startswith("; kbputils_background_1.0 color:"):
            val = stripped.split("color:", 1)[1].strip()
            norm = _normalize_hex6(val)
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

        if section in ("v4+ styles", "v4 styles"):
            if lower.startswith("format:"):
                fmt_payload = stripped.split(":", 1)[1]
                format_cols = [c.strip() for c in fmt_payload.split(",") if c.strip()]
            elif lower.startswith("style:"):
                payload = stripped.split(":", 1)[1].lstrip()
                fields = _split_style_fields(payload, format_cols)
                name = fields.get("Name", "").strip()
                if name:
                    styles[name] = fields
        elif section == "events" and stripped.startswith("Dialogue:"):
            d_parts = stripped.split(":", 1)[1].split(",", 9)
            if len(d_parts) == 10:
                effect = d_parts[8].strip()
                if effect.startswith(_BAKED_EFFECT_PREFIXES):
                    has_baked_effects = True

    if not styles:
        return None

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
    bg_hex = _normalize_hex6(str(snapshot.get("background_hex", "") or ""))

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
    name_remap: Dict[str, str] = {}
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
                    name_remap[matched_name] = fresh_name
                    new_lines.append(_format_style_line(merged, fresh_format_cols))
                    transplanted_any = True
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
    norm = _normalize_hex6(hex_str)
    if not norm:
        return None
    return (int(norm[1:3], 16), int(norm[3:5], 16), int(norm[5:7], 16))


def _ass_col_to_rgb(val: Any, fallback: Tuple[int, int, int]) -> Tuple[int, int, int]:
    r, g, b, _a = parse_ass_color_rgba(val, (fallback[0], fallback[1], fallback[2], 0))
    return (r, g, b)


def apply_snapshot_to_extended_palette(
    ext_pal: KbpExtendedPalette,
    snapshot: Dict[str, Any],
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

    snap_styles = snapshot.get("styles")
    snap_meta = snapshot.get("style_meta") if isinstance(snapshot.get("style_meta"), dict) else {}

    if isinstance(snap_styles, dict):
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
            if not (0 <= s_idx < 20):
                continue
            letter = style_index_to_letter(s_idx)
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
    background hex, 24-bit style colors, and outline-wipe toggle into `header`.
    Returns True if any header styling field changed.
    """
    snap_copy = copy.deepcopy(snapshot)
    changed = header.ass_style_snapshot != snap_copy
    header.ass_style_snapshot = snap_copy

    pal_changed, ow_val = apply_snapshot_to_extended_palette(header.extended_palette, snap_copy)
    if pal_changed:
        changed = True
    if ow_val is not None and header.outline_wipe_enabled != ow_val:
        header.outline_wipe_enabled = ow_val
        changed = True
    return changed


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
