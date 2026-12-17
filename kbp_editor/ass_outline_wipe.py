from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


_KARAOKE_TAG_RE = re.compile(r"\\(kt|kf|ko|K|k)(-?\d+)")
_STRIP_KARAOKE_TAG_RE = re.compile(r"\\(?:kt|kf|ko|K|k)-?\d+")
_AN_TAG_RE = re.compile(r"\\an([1-9])(?![0-9])")
_POS_TAG_RE = re.compile(r"\\pos\(\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*\)")
_BLOCK_OR_TEXT_RE = re.compile(r"\{([^}]*)\}|([^{]+)")

_FONT_HEIGHT_RATIO_CACHE: Dict[Tuple[str, bool, bool], float] = {}


@dataclass(frozen=True)
class KaraokeSegment:
    """Single timed karaoke syllable slice with cumulative plain-text end offset."""

    start_cs: int
    end_cs: int
    progressive: bool
    char_end_idx: int


def parse_ass_color_rgba(value: object, fallback: Tuple[int, int, int, int] = (0, 0, 0, 0)) -> Tuple[int, int, int, int]:
    """Parse an ASS color (`ass.Color` or `&HAABBGGRR` / `&HBBGGRR`) into `(r, g, b, a)`."""
    if value is None:
        return fallback
    if hasattr(value, "r") and hasattr(value, "g") and hasattr(value, "b"):
        a = int(getattr(value, "a", 0))
        return (int(value.r), int(value.g), int(value.b), a)
    s = str(value).strip()
    if s.startswith("&H") or s.startswith("&h"):
        hex_part = s[2:].rstrip("&").strip()
        if len(hex_part) == 6:
            hex_part = "00" + hex_part
        if len(hex_part) == 8:
            try:
                a = int(hex_part[0:2], 16)
                b = int(hex_part[2:4], 16)
                g = int(hex_part[4:6], 16)
                r = int(hex_part[6:8], 16)
                return (r, g, b, a)
            except ValueError:
                return fallback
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
    an_match = _AN_TAG_RE.search(text)
    align_override = int(an_match.group(1)) if an_match else None

    pos_match = _POS_TAG_RE.search(text)
    pos_override: Optional[Tuple[float, float]] = (
        (float(pos_match.group(1)), float(pos_match.group(2))) if pos_match else None
    )

    cur_cs = 0
    pending_k: Optional[Tuple[str, int]] = None
    plain_parts: List[str] = []
    plain_len = 0
    segments: List[KaraokeSegment] = []
    has_line_break = False

    for match in _BLOCK_OR_TEXT_RE.finditer(text):
        tag_body, run_text = match.groups()
        if tag_body is not None:
            for km in _KARAOKE_TAG_RE.finditer(tag_body):
                kind = km.group(1)
                val = int(km.group(2))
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
                start_cs = cur_cs
                end_cs = cur_cs + dur_cs
                cur_cs = end_cs
                if disp:
                    segments.append(
                        KaraokeSegment(
                            start_cs=start_cs,
                            end_cs=end_cs,
                            progressive=(kind in ("kf", "K")),
                            char_end_idx=plain_len,
                        )
                    )

    return "".join(plain_parts), segments, align_override, pos_override, has_line_break


def strip_karaoke_tags(text: str) -> str:
    """Remove all ASS karaoke tags (`\\k`, `\\kf`, `\\K`, `\\ko`, `\\kt`) and empty `{}` blocks."""

    def _clean_block(m: re.Match[str]) -> str:
        inner = _STRIP_KARAOKE_TAG_RE.sub("", m.group(1))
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
) -> Tuple[float, List[float]]:
    """
    Measure `(total_w, segment_end_x_rels)` calibrated to `libass` Fontsize (line-height).
    Uses Qt `QFontMetricsF` at 10x pixel size when `QGuiApplication` exists, with a
    proportional fallback for headless non-Qt callers.
    """
    sx_factor = max(0.01, float(scale_x) / 100.0)
    sp = float(spacing)

    use_qt = False
    try:
        from PySide6.QtGui import QFont, QFontMetricsF, QGuiApplication

        use_qt = QGuiApplication.instance() is not None
    except Exception:
        use_qt = False

    if use_qt:
        from PySide6.QtGui import QFont, QFontMetricsF

        fname = fontname or "Arial"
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

        def _adv(s: str) -> float:
            if not s:
                return 0.0
            return (fm.horizontalAdvance(s) / 10.0 + sp * len(s)) * sx_factor

        total_w = _adv(plain_text)
        end_rels = [_adv(plain_text[:idx]) for idx in char_end_indices]
        return total_w, end_rels

    # Proportional non-Qt fallback
    em_px = max(1.0, float(fontsize) / 1.117)

    def _est_adv(s: str) -> float:
        w = 0.0
        for ch in s:
            if ch == " ":
                w += em_px * 0.28
            elif ch in "ilIjtf!.,;:|'":
                w += em_px * 0.30
            elif ch in "mwMW@#":
                w += em_px * 0.80
            else:
                w += em_px * 0.55
            w += sp
        return w * sx_factor

    total_w = _est_adv(plain_text)
    end_rels = [_est_adv(plain_text[:idx]) for idx in char_end_indices]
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
    if first_t0 > 0:
        parts.append(f"\\{cmd}(0,0,0,{H})")
        t_prev = max(0, first_t0 - 1)
        parts.append(f"\\t({t_prev},{first_t0},\\{cmd}(0,0,{x_left},{H}))")
    else:
        parts.append(f"\\{cmd}(0,0,{x_left},{H})")

    last_idx = len(segments) - 1
    for idx, (seg, x_end_rel) in enumerate(zip(segments, seg_x_ends_rel)):
        pad = (outline_w + 2.0) if idx == last_idx else 0.0
        x_int = max(0, min(W, int(round(x_start + x_end_rel + pad))))
        t0 = max(0, int(round(seg.start_cs * 10)))
        t1 = max(t0, int(round(seg.end_cs * 10)))
        if seg.progressive and t1 > t0:
            parts.append(f"\\t({t0},{t1},\\{cmd}(0,0,{x_int},{H}))")
        else:
            t_prev = max(0, t0 - 1)
            parts.append(f"\\t({t_prev},{t0},\\{cmd}(0,0,{x_int},{H}))")

    last_end_ms = max(0, int(round(segments[-1].end_cs * 10)))
    parts.append(f"\\t({last_end_ms},{last_end_ms + 1},\\{cmd}(0,0,{W},{H}))")
    return "".join(parts)


def _format_fill_override(sec_rgba: Tuple[int, int, int, int]) -> str:
    r, g, b, a = (max(0, min(255, int(c))) for c in sec_rgba)
    tag = f"\\1c&H{b:02X}{g:02X}{r:02X}&"
    if a != 0:
        tag += f"\\1a&H{a:02X}&"
    return tag


def _format_outline_override(wo_rgba: Tuple[int, int, int, int]) -> str:
    r, g, b, a = (max(0, min(255, int(c))) for c in wo_rgba)
    tag = f"\\3c&H{b:02X}{g:02X}{r:02X}&"
    if a != 0:
        tag += f"\\3a&H{a:02X}&"
    return tag


def _upsert_chromalyric_style_meta(doc, style_meta: Dict[str, Dict[str, object]]) -> None:
    if not style_meta:
        return
    meta_comment = f" chromalyric_style_meta: {json.dumps(style_meta, separators=(',', ':'))}"
    comments = list(getattr(doc.info, "comments", ()) or ())
    replaced = False
    for i, c in enumerate(comments):
        if "chromalyric_style_meta:" in str(c).lower():
            comments[i] = meta_comment
            replaced = True
            break
    if not replaced:
        comments.append(meta_comment)
    doc.info.comments = comments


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
        stripped_text = strip_karaoke_tags(text)

        if shadow_dist > 0.0:
            shad_ev = copy.deepcopy(ev)
            shad_ev.layer = base_layer
            shad_ev.effect = f"ChromaShadow2D;{orig_effect}" if orig_effect else "ChromaShadow2D"
            shad_ev.text = text
            new_events.append(shad_ev)

            base_ev = copy.deepcopy(ev)
            base_ev.layer = base_layer + 1
            base_ev.effect = orig_effect
            base_ev.text = f"{{\\xshad0\\yshad0{base_fill_tag}{iclip_tags}}}{text}"
            new_events.append(base_ev)

            wipe_ev = copy.deepcopy(ev)
            wipe_ev.layer = base_layer + 2
            wipe_ev.effect = wipe_effect
            wipe_ev.text = f"{{\\xshad0\\yshad0{wipe_out_tag}{clip_tags}}}{stripped_text}"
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
