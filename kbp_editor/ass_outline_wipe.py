from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


_KARAOKE_TAG_RE = re.compile(r"\\(kt|kf|ko|K|k)(-?\d+)")
_STRIP_KARAOKE_TAG_RE = re.compile(r"\\(?:kt|kf|ko|K|k)-?\d+")
_STRIP_SHADOW_TAG_RE = re.compile(r"\\(?:xshad|yshad|shad)[-+]?\d+(?:\.\d+)?")
_AN_TAG_RE = re.compile(r"\\an([1-9])(?![0-9])")
_POS_TAG_RE = re.compile(r"\\pos\(\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*\)")
_FRZ_TAG_RE = re.compile(r"\\frz\s*([-+]?\d+(?:\.\d+)?)")
_BLOCK_OR_TEXT_RE = re.compile(r"\{([^}]*)\}|([^{]+)")

_FONT_HEIGHT_RATIO_CACHE: Dict[Tuple[str, bool, bool], float] = {}


def upsert_ass_comment(doc, marker: str, comment_line: str) -> None:
    """Replace an existing comment containing `marker` (case-insensitive) or append `comment_line`."""
    needle = marker.lower()
    comments = list(getattr(doc.info, "comments", ()) or ())
    replaced = False
    for i, c in enumerate(comments):
        if needle in str(c).lower():
            comments[i] = comment_line
            replaced = True
            break
    if not replaced:
        comments.append(comment_line)
    doc.info.comments = comments


@dataclass(frozen=True)
class KaraokeSegment:
    """Single timed karaoke syllable slice with cumulative plain-text end offset."""

    start_cs: int
    end_cs: int
    progressive: bool
    char_end_idx: int


def parse_ass_color_rgba(value: object, fallback: Tuple[int, int, int, int] = (0, 0, 0, 0)) -> Tuple[int, int, int, int]:
    """Parse an ASS color (`ass.Color`, `&HAABBGGRR`, `&HBBGGRR`, short hex, or decimal int) into `(r, g, b, a)`."""
    if value is None:
        return fallback
    if hasattr(value, "r") and hasattr(value, "g") and hasattr(value, "b"):
        a = int(getattr(value, "a", 0))
        return (int(value.r), int(value.g), int(value.b), a)
    s = str(value).strip()
    if s.startswith("&H") or s.startswith("&h"):
        hex_part = s[2:].rstrip("&").strip()
        if 1 <= len(hex_part) <= 8:
            hex_part = hex_part.zfill(8)
            try:
                a = int(hex_part[0:2], 16)
                b = int(hex_part[2:4], 16)
                g = int(hex_part[4:6], 16)
                r = int(hex_part[6:8], 16)
                return (r, g, b, a)
            except ValueError:
                return fallback
    else:
        try:
            val = int(s) & 0xFFFFFFFF
            a = (val >> 24) & 0xFF
            b = (val >> 16) & 0xFF
            g = (val >> 8) & 0xFF
            r = val & 0xFF
            return (r, g, b, a)
        except ValueError:
            pass
    return fallback


def format_ass_color_rgba(rgba: Tuple[int, int, int, int]) -> str:
    r, g, b, a = (max(0, min(255, int(c))) for c in rgba)
    return f"&H{a:02X}{b:02X}{g:02X}{r:02X}"


def parse_karaoke_text(
    text: str,
) -> Tuple[str, List[KaraokeSegment], Optional[int], Optional[Tuple[float, float]], bool]:
    """
    Parse ASS dialogue text into `(plain_text, segments, align_override, pos_override, has_line_break)`.
    """
    align_override: Optional[int] = None
    pos_override: Optional[Tuple[float, float]] = None

    cur_cs = 0
    pending_k: Optional[Tuple[str, int]] = None
    plain_parts: List[str] = []
    plain_len = 0
    segments: List[KaraokeSegment] = []
    has_line_break = False
    seg_start_cs = 0
    seg_end_cs = 0
    seg_progressive = True
    seg_open = False

    def _flush_open_segment() -> None:
        nonlocal seg_open
        if seg_open and plain_len > 0:
            segments.append(
                KaraokeSegment(
                    start_cs=seg_start_cs,
                    end_cs=seg_end_cs,
                    progressive=seg_progressive,
                    char_end_idx=plain_len,
                )
            )
            seg_open = False

    for match in _BLOCK_OR_TEXT_RE.finditer(text):
        tag_body, run_text = match.groups()
        if tag_body is not None:
            if align_override is None:
                an_m = _AN_TAG_RE.search(tag_body)
                if an_m:
                    align_override = int(an_m.group(1))
            if pos_override is None:
                pos_m = _POS_TAG_RE.search(tag_body)
                if pos_m:
                    pos_override = (float(pos_m.group(1)), float(pos_m.group(2)))
            for km in _KARAOKE_TAG_RE.finditer(tag_body):
                kind = km.group(1)
                val = int(km.group(2))
                _flush_open_segment()
                if kind == "kt":
                    if pending_k is not None:
                        cur_cs += pending_k[1]
                        pending_k = None
                    cur_cs = max(0, val)
                else:
                    if pending_k is not None:
                        cur_cs += pending_k[1]
                    pending_k = (kind, max(0, val))
        elif run_text is not None:
            if "\\N" in run_text or "\\n" in run_text:
                has_line_break = True
            disp = run_text.replace("\\h", " ").replace("\u200b", "")
            plain_parts.append(disp)
            plain_len += len(disp)
            if pending_k is not None:
                kind, dur_cs = pending_k
                pending_k = None
                seg_start_cs = cur_cs
                seg_end_cs = cur_cs + dur_cs
                cur_cs = seg_end_cs
                seg_progressive = kind in ("kf", "K")
                seg_open = bool(disp)
            elif seg_open and disp:
                # Non-karaoke override block split a syllable (e.g. {\kf50}Hel{\b1}lo): extend segment
                pass

    _flush_open_segment()
    return "".join(plain_parts), segments, align_override, pos_override, has_line_break


def strip_karaoke_tags(text: str) -> str:
    """Remove all ASS karaoke tags (`\\k`, `\\kf`, `\\K`, `\\ko`, `\\kt`) and empty `{}` blocks."""

    def _clean_block(m: re.Match[str]) -> str:
        inner = _STRIP_KARAOKE_TAG_RE.sub("", m.group(1))
        return f"{{{inner}}}" if inner else ""

    return re.sub(r"\{([^}]*)\}", _clean_block, text)


def strip_shadow_tags(text: str) -> str:
    """Remove ASS shadow override tags (`\\xshad`, `\\yshad`, `\\shad`) and empty `{}` blocks."""

    def _clean_block(m: re.Match[str]) -> str:
        inner = _STRIP_SHADOW_TAG_RE.sub("", m.group(1))
        return f"{{{inner}}}" if inner else ""

    return re.sub(r"\{([^}]*)\}", _clean_block, text)


def _measure_font_advances(
    fontname: str,
    fontsize: float,
    bold: bool,
    italic: bool,
    scale_x: float,
    spacing: float,
    plain_text: str,
    char_end_indices: List[int],
    fm_cache: Optional[Dict[Tuple[str, float, bool, bool], object]] = None,
) -> Tuple[float, List[float]]:
    """
    Measure `(total_w, segment_end_x_rels)` calibrated to `libass` Fontsize (line-height).
    Uses Qt `QFontMetricsF` at 10x pixel size when `QGuiApplication` exists, with a
    proportional fallback for headless non-Qt callers.
    """
    sx_factor = max(0.01, float(scale_x) / 100.0)
    sp = float(spacing)
    trimmed_text = plain_text.rstrip(" ")

    use_qt = False
    try:
        from PySide6.QtGui import QFont, QFontMetricsF, QGuiApplication

        use_qt = QGuiApplication.instance() is not None
    except Exception:
        use_qt = False

    if use_qt:
        fname = fontname or "Arial"
        fm_key = (fname, float(fontsize), bool(bold), bool(italic))
        fm = fm_cache.get(fm_key) if fm_cache is not None else None
        if fm is None:
            cache_key = (fname, bool(bold), bool(italic))
            ratio = _FONT_HEIGHT_RATIO_CACHE.get(cache_key)
            if ratio is None:
                ref = QFont(fname)
                ref.setPixelSize(100)
                ref.setBold(bool(bold))
                ref.setItalic(bool(italic))
                h = QFontMetricsF(ref).height()
                ratio = max(0.8, min(2.0, h / 100.0 if h > 0 else 1.117))
                _FONT_HEIGHT_RATIO_CACHE[cache_key] = ratio

            em_px = max(1.0, float(fontsize) / ratio)
            f = QFont(fname)
            f.setPixelSize(max(10, int(round(em_px * 10.0))))
            f.setBold(bool(bold))
            f.setItalic(bool(italic))
            fm = QFontMetricsF(f)
            if fm_cache is not None:
                fm_cache[fm_key] = fm

        def _adv(s: str) -> float:
            if not s:
                return 0.0
            extra_sp = sp * max(0, len(s) - 1)
            return (fm.horizontalAdvance(s) / 10.0 + extra_sp) * sx_factor  # type: ignore[union-attr]

        total_w = _adv(trimmed_text)
        end_rels = [_adv(plain_text[: min(idx, len(trimmed_text))]) for idx in char_end_indices]
        return total_w, end_rels

    # Proportional non-Qt fallback
    em_px = max(1.0, float(fontsize) / 1.117)

    def _est_adv(s: str) -> float:
        w = 0.0
        for idx_ch, ch in enumerate(s):
            if ch == " ":
                w += em_px * 0.28
            elif ch in "ilIjtf!.,;:|'":
                w += em_px * 0.30
            elif ch in "mwMW@#":
                w += em_px * 0.80
            else:
                w += em_px * 0.55
            if idx_ch + 1 < len(s):
                w += sp
        return w * sx_factor

    total_w = _est_adv(trimmed_text)
    end_rels = [_est_adv(plain_text[: min(idx, len(trimmed_text))]) for idx in char_end_indices]
    return total_w, end_rels


def _compute_x_start(
    alignment: int,
    pos_override: Optional[Tuple[float, float]],
    total_w: float,
    play_res_x: float,
    eff_margin_l: float,
    eff_margin_r: float,
) -> float:
    if pos_override is not None:
        px = pos_override[0]
        if alignment in (1, 4, 7):
            return px
        if alignment in (3, 6, 9):
            return px - total_w
        return px - total_w * 0.5

    if alignment in (1, 4, 7):
        return eff_margin_l
    if alignment in (3, 6, 9):
        return play_res_x - eff_margin_r - total_w
    return eff_margin_l + (play_res_x - eff_margin_l - eff_margin_r - total_w) * 0.5


def build_clip_tag_sequence(
    *,
    cmd: str,
    x_start: float,
    outline_w: float,
    play_res_x: float,
    play_res_y: float,
    segments: List[KaraokeSegment],
    seg_x_ends_rel: List[float],
) -> str:
    """Build initial `\\clip`/`\\iclip` + timed `\\t(...)` wipe sweep tags."""
    W = max(1, int(round(play_res_x)))
    H = max(1, int(round(play_res_y)))
    x_left = max(0, min(W, int(math.floor(x_start - outline_w - 2.0))))
    first_t0 = max(0, int(round(segments[0].start_cs * 10)))

    parts: List[str] = []
    init_x = x_left
    start_idx = 0
    last_idx = len(segments) - 1

    # Snap any t=0 non-progressive/zero-duration initial segment(s) directly to avoid libass \t(0,0,...) bug
    if first_t0 == 0:
        while start_idx < len(segments):
            s0 = segments[start_idx]
            st0 = max(0, int(round(s0.start_cs * 10)))
            st1 = max(st0, int(round(s0.end_cs * 10)))
            if st0 == 0 and (not s0.progressive or st1 == st0):
                pad = (outline_w + 2.0) if start_idx == last_idx else 0.0
                init_x = max(0, min(W, int(round(x_start + seg_x_ends_rel[start_idx] + pad))))
                start_idx += 1
            else:
                break
        parts.append(f"\\{cmd}(0,0,{init_x},{H})")
    else:
        parts.append(f"\\{cmd}(0,0,0,{H})")
        t_prev = max(0, first_t0 - 1)
        parts.append(f"\\t({t_prev},{first_t0},\\{cmd}(0,0,{x_left},{H}))")

    prev_t_end = 0
    for idx in range(start_idx, len(segments)):
        seg = segments[idx]
        x_end_rel = seg_x_ends_rel[idx]
        pad = (outline_w + 2.0) if idx == last_idx else 0.0
        x_int = max(0, min(W, int(round(x_start + x_end_rel + pad))))
        t0 = max(0, int(round(seg.start_cs * 10)))
        t1 = max(t0, int(round(seg.end_cs * 10)))
        if seg.progressive and t1 > t0:
            parts.append(f"\\t({t0},{t1},\\{cmd}(0,0,{x_int},{H}))")
            prev_t_end = max(prev_t_end, t1)
        else:
            # Avoid overlapping the previous transform or emitting \t(0,0,...)
            snap_t0 = max(prev_t_end, t0 - 1) if t0 > 0 else 0
            snap_t1 = max(snap_t0 + 1, t0)
            parts.append(f"\\t({snap_t0},{snap_t1},\\{cmd}(0,0,{x_int},{H}))")
            prev_t_end = max(prev_t_end, snap_t1)

    last_end_ms = max(prev_t_end, int(round(segments[-1].end_cs * 10)))
    parts.append(f"\\t({last_end_ms},{last_end_ms + 1},\\{cmd}(0,0,{W},{H}))")
    return "".join(parts)


def _format_fill_override(sec_rgba: Tuple[int, int, int, int]) -> str:
    r, g, b, a = (max(0, min(255, int(c))) for c in sec_rgba)
    # Always emit explicit \1a so opaque fills do not inherit a transparent PrimaryColour alpha
    return f"\\1c&H{b:02X}{g:02X}{r:02X}&\\1a&H{a:02X}&"


def _format_outline_override(wo_rgba: Tuple[int, int, int, int]) -> str:
    r, g, b, a = (max(0, min(255, int(c))) for c in wo_rgba)
    # Always emit explicit \3a so opaque wipe outlines do not inherit a transparent base OutlineColour alpha
    return f"\\3c&H{b:02X}{g:02X}{r:02X}&\\3a&H{a:02X}&"


def _upsert_chromalyric_style_meta(doc, style_meta: Dict[str, Dict[str, object]]) -> None:
    if not style_meta:
        return
    meta_comment = f" chromalyric_style_meta: {json.dumps(style_meta, separators=(',', ':'))}"
    upsert_ass_comment(doc, "chromalyric_style_meta:", meta_comment)


def bake_outline_wipe_into_ass_doc(
    doc,
    style_wipe_outline_rgbas: Dict[str, Tuple[int, int, int, int]],
    *,
    enabled: bool,
) -> None:
    """
    Write `; chromalyric_style_meta:` for all non-fixed styles and, when `enabled` is True,
    replace eligible karaoke `ass.Dialogue` events with two-layer `\\iclip` + `\\clip` events.
    """
    styles_by_name = {}
    style_meta: Dict[str, Dict[str, object]] = {}

    for st in getattr(doc, "styles", ()):
        name = str(getattr(st, "name", ""))
        styles_by_name[name] = st
        if name.endswith("_fixed"):
            continue
        wo_rgba = style_wipe_outline_rgbas.get(
            name,
            parse_ass_color_rgba(getattr(st, "back_color", None), (0, 0, 0, 0)),
        )
        style_meta[name] = {
            "outline_wipe": bool(enabled),
            "outline_wipe_color": format_ass_color_rgba(wo_rgba),
        }

    _upsert_chromalyric_style_meta(doc, style_meta)

    if not enabled:
        return

    play_res_x = float(doc.info.get("PlayResX", 1920) or 1920)
    play_res_y = float(doc.info.get("PlayResY", 1080) or 1080)

    new_events = []
    fm_cache: Dict[Tuple[str, float, bool, bool], object] = {}
    for ev in getattr(doc, "events", ()):
        st_name = str(getattr(ev, "style", ""))
        st = styles_by_name.get(st_name)
        if st is None or st_name.endswith("_fixed"):
            new_events.append(ev)
            continue

        outline_w = float(getattr(st, "outline", 0) or 0)
        if outline_w <= 0.0:
            new_events.append(ev)
            continue

        text = str(getattr(ev, "text", ""))
        # Skip rotated lines where axis-aligned vertical clips slice diagonally
        if _FRZ_TAG_RE.search(text):
            frz_m = _FRZ_TAG_RE.search(text)
            if frz_m and abs(float(frz_m.group(1))) > 0.01:
                new_events.append(ev)
                continue

        plain_text, segments, align_override, pos_override, has_line_break = parse_karaoke_text(text)
        if has_line_break or not segments:
            new_events.append(ev)
            continue

        alignment = align_override if align_override is not None else int(getattr(st, "alignment", 2) or 2)
        fontsize = float(getattr(st, "fontsize", 48) or 48)
        fontname = str(getattr(st, "fontname", "Arial") or "Arial")
        bold = bool(getattr(st, "bold", False))
        italic = bool(getattr(st, "italic", False))
        scale_x = float(getattr(st, "scale_x", 100) or 100)
        spacing = float(getattr(st, "spacing", 0) or 0)

        total_w, seg_x_ends_rel = _measure_font_advances(
            fontname=fontname,
            fontsize=fontsize,
            bold=bold,
            italic=italic,
            scale_x=scale_x,
            spacing=spacing,
            plain_text=plain_text,
            char_end_indices=[seg.char_end_idx for seg in segments],
            fm_cache=fm_cache,
        )

        ev_ml = float(getattr(ev, "margin_l", 0) or 0)
        ev_mr = float(getattr(ev, "margin_r", 0) or 0)
        st_ml = float(getattr(st, "margin_l", 0) or 0)
        st_mr = float(getattr(st, "margin_r", 0) or 0)
        eff_ml = ev_ml if ev_ml > 0 else st_ml
        eff_mr = ev_mr if ev_mr > 0 else st_mr

        x_start = _compute_x_start(
            alignment=alignment,
            pos_override=pos_override,
            total_w=total_w,
            play_res_x=play_res_x,
            eff_margin_l=eff_ml,
            eff_margin_r=eff_mr,
        )

        iclip_tags = build_clip_tag_sequence(
            cmd="iclip",
            x_start=x_start,
            outline_w=outline_w,
            play_res_x=play_res_x,
            play_res_y=play_res_y,
            segments=segments,
            seg_x_ends_rel=seg_x_ends_rel,
        )
        clip_tags = build_clip_tag_sequence(
            cmd="clip",
            x_start=x_start,
            outline_w=outline_w,
            play_res_x=play_res_x,
            play_res_y=play_res_y,
            segments=segments,
            seg_x_ends_rel=seg_x_ends_rel,
        )

        sec_rgba = parse_ass_color_rgba(getattr(st, "secondary_color", None), (255, 255, 255, 0))
        wo_rgba = style_wipe_outline_rgbas.get(
            st_name,
            parse_ass_color_rgba(getattr(st, "back_color", None), (0, 0, 0, 0)),
        )
        base_fill_tag = _format_fill_override(sec_rgba)
        wipe_out_tag = _format_outline_override(wo_rgba)

        base_layer = int(getattr(ev, "layer", 0) or 0)
        orig_effect = str(getattr(ev, "effect", "") or "")
        wipe_effect = f"ChromaOutlineWipe;{orig_effect}" if orig_effect else "ChromaOutlineWipe"
        shadow_dist = float(getattr(st, "shadow", 0) or 0)
        shadow_x = float(getattr(st, "shadow_x", 0) or 0)
        shadow_y = float(getattr(st, "shadow_y", 0) or 0)
        has_shadow = (shadow_dist > 0.0) or (abs(shadow_x) > 1e-6) or (abs(shadow_y) > 1e-6)
        stripped_text = strip_karaoke_tags(text)

        if has_shadow:
            shad_ev = copy.deepcopy(ev)
            shad_ev.layer = base_layer
            shad_ev.effect = f"ChromaShadow2D;{orig_effect}" if orig_effect else "ChromaShadow2D"
            # Hide fill/outline on shadow layer so semi-transparent fades don't double-bleed
            shad_ev.text = f"{{\\1a&HFF&\\3a&HFF&}}{stripped_text}"
            new_events.append(shad_ev)

            base_ev = copy.deepcopy(ev)
            base_ev.layer = base_layer + 1
            base_ev.effect = orig_effect
            base_ev.text = f"{{\\xshad0\\yshad0{base_fill_tag}{iclip_tags}}}{strip_shadow_tags(text)}"
            new_events.append(base_ev)

            wipe_ev = copy.deepcopy(ev)
            wipe_ev.layer = base_layer + 2
            wipe_ev.effect = wipe_effect
            wipe_ev.text = f"{{\\xshad0\\yshad0{wipe_out_tag}{clip_tags}}}{strip_shadow_tags(stripped_text)}"
            new_events.append(wipe_ev)
        else:
            base_ev = copy.deepcopy(ev)
            base_ev.layer = base_layer
            base_ev.effect = orig_effect
            base_ev.text = f"{{{base_fill_tag}{iclip_tags}}}{text}"
            new_events.append(base_ev)

            wipe_ev = copy.deepcopy(ev)
            wipe_ev.layer = base_layer + 1
            wipe_ev.effect = wipe_effect
            wipe_ev.text = f"{{{wipe_out_tag}{clip_tags}}}{stripped_text}"
            new_events.append(wipe_ev)

    doc.events = new_events
