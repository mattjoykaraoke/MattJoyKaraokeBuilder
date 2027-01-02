from __future__ import annotations

import collections
import datetime
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .ass_outline_wipe import format_ass_color_rgba
from .model import (
    KbpExtendedPalette,
    KbpHeader,
    KbpProject,
    KbpStyle,
    Syllable,
    normalize_syllable_underscores,
    rgb_to_hex24,
    sanitize_style_name,
    style_letter_to_index,
)

# Canonical CD+G -> ASS layout constants (shared with kbp_editor.ui.common)
CDG_BORDER_X = 6
CDG_BORDER_Y = 12
CDG_RES_WITH_BORDER = (300, 216)
CDG_RES_NO_BORDER = (288, 192)
CDG_DEFAULT_LINE_HEIGHT = 19
ASS_FONT_HEIGHT_FACTOR = 1.4

OVERFLOW_NO_WRAP = "no_wrap"
OVERFLOW_EVEN_SPLIT = "even_split"
OVERFLOW_TOP_SPLIT = "top_split"
OVERFLOW_BOTTOM_SPLIT = "bottom_split"

OVERFLOW_WRAP_STYLE_MAP: Dict[str, int] = {
    OVERFLOW_EVEN_SPLIT: 0,
    OVERFLOW_TOP_SPLIT: 1,
    OVERFLOW_NO_WRAP: 2,
    OVERFLOW_BOTTOM_SPLIT: 3,
}

ALIGN_TO_ASS: Dict[str, int] = {
    "L": 7,
    "C": 8,
    "R": 9,
}

_STYLES_FORMAT_LINE = (
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
    "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
    "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding"
)
_EVENTS_FORMAT_LINE = (
    "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
)
_ASS_ESCAPE_RE = re.compile(r"\\(?=[Nnh])")


def rescale_coords(
    x: float,
    y: float,
    target_x: int,
    target_y: int,
    *,
    allow_float: bool = False,
    border: bool = True,
) -> Tuple[int | float, int | float]:
    """Scale CD+G coordinates `(x, y)` to target ASS canvas `(target_x, target_y)`."""
    cdg_x, cdg_y = CDG_RES_WITH_BORDER if border else CDG_RES_NO_BORDER
    rx = x * target_x / cdg_x
    ry = y * target_y / cdg_y
    if allow_float:
        return (
            int(rx) if int(rx) == rx else rx,
            int(ry) if int(ry) == ry else ry,
        )
    return (round(rx), round(ry))


def rescale_scalar(
    size: float,
    target_x: int,
    target_y: int,
    *,
    allow_float: bool = True,
    border: bool = True,
    font: bool = False,
) -> int | float:
    """Scale scalar metrics (font size, outline, shadow) uniformly to target ASS canvas."""
    cdg_x, cdg_y = CDG_RES_WITH_BORDER if border else CDG_RES_NO_BORDER
    scale = min(target_x / cdg_x, target_y / cdg_y)
    res = size * scale * (ASS_FONT_HEIGHT_FACTOR if font else 1.0)
    return res if (allow_float and int(res) != res) else round(res)


def format_ass_number(val: int | float) -> str:
    """Format an int or float cleanly for ASS fields/tags (stripping trailing zeros and `-0`)."""
    if isinstance(val, int) and not isinstance(val, bool):
        return str(val)
    fval = float(val)
    if fval == 0.0:
        return "0"
    if fval.is_integer():
        return str(int(round(fval)))
    text = f"{fval:.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def format_ass_timestamp(td: datetime.timedelta) -> str:
    """Format a `timedelta` as ASS `H:MM:SS.CC` (centiseconds)."""
    cs = max(0, int(round(td.total_seconds() * 100)))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


class AssScriptInfo(dict):
    """Dictionary holding `[Script Info]` entries plus ordered semicolon comment lines."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.comments: List[str] = []

    def add_comment(self, text: str) -> None:
        self.comments.append(str(text))


@dataclass
class AssStyle:
    """Represents a single row in `[V4+ Styles]`."""

    name: str
    fontname: str = "Arial"
    fontsize: int | float = 48
    primary_color: str = "&H00FFFFFF"
    secondary_color: str = "&H00FFFFFF"
    outline_color: str = "&H00000000"
    back_color: str = "&H00000000"
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike_out: bool = False
    scale_x: int | float = 100
    scale_y: int | float = 100
    spacing: int | float = 0
    angle: int | float = 0
    border_style: int = 1
    outline: int | float = 0
    shadow: int | float = 0
    alignment: int = 2
    margin_l: int | float = 0
    margin_r: int | float = 0
    margin_v: int | float = 0
    encoding: int = 0
    # Non-serialized 2D shadow metadata for downstream outline-wipe baking
    shadow_x: int | float = 0
    shadow_y: int | float = 0

    def format_line(self) -> str:
        fields = (
            self.name,
            self.fontname,
            format_ass_number(self.fontsize),
            self.primary_color,
            self.secondary_color,
            self.outline_color,
            self.back_color,
            "-1" if self.bold else "0",
            "-1" if self.italic else "0",
            "-1" if self.underline else "0",
            "-1" if self.strike_out else "0",
            format_ass_number(self.scale_x),
            format_ass_number(self.scale_y),
            format_ass_number(self.spacing),
            format_ass_number(self.angle),
            str(int(self.border_style)),
            format_ass_number(self.outline),
            format_ass_number(self.shadow),
            str(int(self.alignment)),
            format_ass_number(self.margin_l),
            format_ass_number(self.margin_r),
            format_ass_number(self.margin_v),
            str(int(self.encoding)),
        )
        return "Style: " + ",".join(str(f) for f in fields)


@dataclass
class AssDialogue:
    """Represents a single `Dialogue:` row in `[Events]`."""

    layer: int = 0
    start: datetime.timedelta = field(default_factory=lambda: datetime.timedelta(0))
    end: datetime.timedelta = field(default_factory=lambda: datetime.timedelta(0))
    style: str = "Default"
    name: str = ""
    margin_l: int | float = 0
    margin_r: int | float = 0
    margin_v: int | float = 0
    effect: str = ""
    text: str = ""

    def format_line(self) -> str:
        return (
            f"Dialogue: {int(self.layer)},"
            f"{format_ass_timestamp(self.start)},"
            f"{format_ass_timestamp(self.end)},"
            f"{self.style},"
            f"{self.name},"
            f"{format_ass_number(self.margin_l)},"
            f"{format_ass_number(self.margin_r)},"
            f"{format_ass_number(self.margin_v)},"
            f"{self.effect},"
            f"{self.text}"
        )


@dataclass
class AssDocument:
    """Minimal self-contained ASS v4.00+ document container."""

    info: AssScriptInfo = field(default_factory=AssScriptInfo)
    styles: List[AssStyle] = field(default_factory=list)
    events: List[AssDialogue] = field(default_factory=list)

    def dump_text(self) -> str:
        lines: List[str] = ["[Script Info]"]
        for c in self.info.comments:
            cs = str(c)
            if cs.startswith(";"):
                lines.append(cs)
            elif cs.startswith(" "):
                lines.append(f";{cs}")
            else:
                lines.append(f"; {cs}")
        for k, v in self.info.items():
            lines.append(f"{k}: {v}")

        lines.append("")
        lines.append("[V4+ Styles]")
        lines.append(_STYLES_FORMAT_LINE)
        for st in self.styles:
            lines.append(st.format_line())

        lines.append("")
        lines.append("[Events]")
        lines.append(_EVENTS_FORMAT_LINE)
        for ev in self.events:
            lines.append(ev.format_line())

        return "\n".join(lines) + "\n"

    def dump_file(self, fp) -> None:
        fp.write(self.dump_text())


def escape_ass_syllable(
    text: str,
    *,
    first_syl: bool = False,
    uppercase: bool = False,
) -> str:
    """Escape KBP syllable text for safe emission into an ASS dialogue line."""
    res = normalize_syllable_underscores(text)
    res = res.replace("{~}", "/")
    if uppercase:
        res = res.upper()
    res = _ASS_ESCAPE_RE.sub("\\\u200b", res)
    res = res.replace("{", "(").replace("}", ")")
    if first_syl and res.startswith(" "):
        res = r"\h" + res[1:]
    return res


def clamp_fade_ms(fade_in: int, fade_out: int, duration_ms: int) -> Tuple[int, int]:
    """Proportionally clamp `\\fad(in, out)` when their sum exceeds a line's duration."""
    fi = max(0, int(fade_in))
    fo = max(0, int(fade_out))
    if fi + fo > duration_ms > 0:
        total = fi + fo
        eff_in = int(round(fi * duration_ms / total))
        eff_out = max(0, duration_ms - eff_in)
        return eff_in, eff_out
    return fi, fo


def is_syllable_progressive(syl: Syllable, default_detail_level: int) -> bool:
    """Return True if syllable wipe style is progressive (`\\kf`) rather than instant (`\\k`)."""
    try:
        wipe_val = int(syl.flag)
    except (TypeError, ValueError):
        wipe_val = 0
    if wipe_val == 0:
        wipe_val = default_detail_level if default_detail_level > 0 else 2
    return wipe_val < 5


def _kbp_rgb_to_ass(rgb: Tuple[int, int, int], *, transparent: bool = False) -> str:
    alpha = 0xFF if transparent else 0x00
    return format_ass_color_rgba((rgb[0], rgb[1], rgb[2], alpha))


def _resolve_line_style(header: KbpHeader, raw_style_letter: str) -> Tuple[KbpStyle, str, bool]:
    raw = (raw_style_letter or "A").strip()
    is_fixed = bool(raw) and raw.islower()
    letter_upper = raw.upper() if raw else "A"
    if letter_upper in header.styles:
        return header.styles[letter_upper], letter_upper, is_fixed
    fallback_style = header.get_style(letter_upper)
    return fallback_style, fallback_style.letter, is_fixed


def _ass_style_name(style: KbpStyle, *, is_fixed: bool) -> str:
    safe_name = sanitize_style_name(style.name) if style.name else f"Style{style.index + 1}"
    suffix = "_fixed" if is_fixed else ""
    return f"Style{style.index + 1:02d}_{safe_name}{suffix}"


def _build_ass_style(
    header: KbpHeader,
    kbp_style: KbpStyle,
    *,
    is_fixed: bool,
    alignment_char: str,
    target_x: int,
    target_y: int,
    border: bool,
    transparency: bool,
    ext_pal: Optional[KbpExtendedPalette],
) -> Tuple[AssStyle, bool, int | float, int | float]:
    letter_upper = kbp_style.letter
    if ext_pal is not None and ext_pal.enabled and letter_upper in ext_pal.styles:
        ext = ext_pal.styles[letter_upper]
        text_rgb = ext.text_rgb
        outline_rgb = ext.outline_rgb
        wipe_rgb = ext.wipe_rgb
        wipe_outline_rgb = ext.wipe_outline_rgb
    else:
        text_rgb = header.color(kbp_style.text_color_idx, (255, 255, 255))
        outline_rgb = header.color(kbp_style.outline_color_idx, (0, 0, 0))
        wipe_rgb = header.color(kbp_style.wipe_color_idx, (238, 119, 0))
        wipe_outline_rgb = header.color(kbp_style.wipe_outline_color_idx, (153, 68, 0))

    text_col = _kbp_rgb_to_ass(
        text_rgb, transparent=(transparency and kbp_style.text_color_idx == 0)
    )
    outline_col = _kbp_rgb_to_ass(
        outline_rgb, transparent=(transparency and kbp_style.outline_color_idx == 0)
    )
    wipe_col = _kbp_rgb_to_ass(
        wipe_rgb, transparent=(transparency and kbp_style.wipe_color_idx == 0)
    )
    wipe_outline_col = _kbp_rgb_to_ass(
        wipe_outline_rgb, transparent=(transparency and kbp_style.wipe_outline_color_idx == 0)
    )

    dx, dy = kbp_style.shadow_offset if len(kbp_style.shadow_offset) >= 2 else (0, 0)
    sx = rescale_scalar(dx, target_x, target_y, allow_float=True, border=border)
    sy = rescale_scalar(dy, target_x, target_y, allow_float=True, border=border)
    if sx == sy and sx >= 0:
        style_shadow: int | float = sx
        needs_2d_override = False
    else:
        style_shadow = max(abs(sx), abs(sy))
        needs_2d_override = True

    font_style = (kbp_style.font_style or "").upper()
    outlines = kbp_style.outline_widths if len(kbp_style.outline_widths) >= 4 else (2, 2, 2, 2)
    outline_val = rescale_scalar(sum(outlines), target_x, target_y, allow_float=True, border=border) / 4
    if float(outline_val).is_integer():
        outline_val = int(round(outline_val))

    st = AssStyle(
        name=_ass_style_name(kbp_style, is_fixed=is_fixed),
        fontname=kbp_style.font_name or "Arial",
        fontsize=rescale_scalar(kbp_style.font_size, target_x, target_y, allow_float=True, border=border, font=True),
        primary_color=text_col if is_fixed else wipe_col,
        secondary_color=text_col,
        outline_color=outline_col,
        back_color=outline_col if is_fixed else wipe_outline_col,
        bold="B" in font_style,
        italic="I" in font_style,
        underline="U" in font_style,
        strike_out="S" in font_style,
        outline=outline_val,
        shadow=style_shadow,
        alignment=ALIGN_TO_ASS.get(alignment_char, 8),
        margin_l=0,
        margin_r=0,
        margin_v=0,
        encoding=int(kbp_style.charset),
        shadow_x=sx,
        shadow_y=sy,
    )
    return st, needs_2d_override, sx, sy


def _resolve_audio_metadata_path(project: KbpProject) -> str:
    audio_raw = (project.header.audio_path or "").strip()
    if not audio_raw:
        return ""
    if project.source_path is not None and not os.path.isabs(audio_raw):
        return os.path.abspath(os.path.join(str(project.source_path.parent), audio_raw))
    return os.path.abspath(audio_raw)


def project_to_ass_document(
    project: KbpProject,
    *,
    target_x: int = 1920,
    target_y: int = 1080,
    fade_in: int = 0,
    fade_out: int = 0,
    overflow: str = OVERFLOW_NO_WRAP,
    border: bool = True,
    float_pos: bool = False,
    transparency: bool = True,
    allow_kt: bool = False,
    extended_palette: Optional[KbpExtendedPalette] = None,
) -> AssDocument:
    """Convert an in-memory `KbpProject` directly into an `AssDocument`."""
    header = project.header
    ext_pal = extended_palette if extended_palette is not None else header.extended_palette

    title_parts = [p for p in ((header.artist or "").strip(), (header.title or "").strip()) if p]
    info = AssScriptInfo(
        Title=" - ".join(title_parts),
        ScriptType="v4.00+",
        WrapStyle=OVERFLOW_WRAP_STYLE_MAP.get(overflow, 2),
        ScaledBorderAndShadow="yes",
        Collisions="Normal",
        PlayResX=int(target_x),
        PlayResY=int(target_y),
    )

    if ext_pal is not None and ext_pal.enabled and ext_pal.background_rgb is not None:
        bg_rgb = ext_pal.background_rgb
    else:
        bg_rgb = header.color(header.border_color_idx, (0, 0, 0))
    info.add_comment(f" kbputils_background_1.0 color: {rgb_to_hex24(bg_rgb)}")

    aud_path = _resolve_audio_metadata_path(project)
    if aud_path:
        info.add_comment(f" kbputils_audio_1.0 {aud_path}")

    # Vote most-used alignment per (style_letter, is_fixed) to minimize \anX overrides
    align_freqs: Dict[Tuple[str, bool], Dict[str, int]] = collections.defaultdict(
        lambda: collections.defaultdict(int)
    )
    used_fixed_keys: List[Tuple[str, bool]] = []
    seen_fixed_keys: set[Tuple[str, bool]] = set()
    for page in project.pages:
        for line in page.lines:
            if line.is_spacer:
                continue
            _st, letter_upper, is_fixed = _resolve_line_style(header, line.style)
            key = (letter_upper, is_fixed)
            align_char = line.align if line.align in ALIGN_TO_ASS else "C"
            align_freqs[key][align_char] += 1
            if is_fixed and key not in seen_fixed_keys:
                seen_fixed_keys.add(key)
                used_fixed_keys.append(key)

    default_aligns: Dict[Tuple[str, bool], str] = {}
    for key, counts in align_freqs.items():
        default_aligns[key] = max(counts, key=counts.get)  # type: ignore[arg-type]

    # Build styles: all defined header styles (by index) + any referenced fixed styles
    styles_out: List[AssStyle] = []
    style_meta_by_key: Dict[Tuple[str, bool], Tuple[AssStyle, bool, int | float, int | float]] = {}

    sorted_header_styles = sorted(header.styles.values(), key=lambda s: s.index)
    if not sorted_header_styles:
        sorted_header_styles = [header.get_style("A")]

    for kbp_style in sorted_header_styles:
        key = (kbp_style.letter, False)
        built = _build_ass_style(
            header,
            kbp_style,
            is_fixed=False,
            alignment_char=default_aligns.get(key, "C"),
            target_x=target_x,
            target_y=target_y,
            border=border,
            transparency=transparency,
            ext_pal=ext_pal,
        )
        styles_out.append(built[0])
        style_meta_by_key[key] = built

    for key in sorted(used_fixed_keys, key=lambda k: style_letter_to_index(k[0])):
        kbp_style = header.get_style(key[0])
        built = _build_ass_style(
            header,
            kbp_style,
            is_fixed=True,
            alignment_char=default_aligns.get(key, "C"),
            target_x=target_x,
            target_y=target_y,
            border=border,
            transparency=transparency,
            ext_pal=ext_pal,
        )
        styles_out.append(built[0])
        style_meta_by_key[key] = built

    # Build dialogue events
    margin_l_cdg, margin_r_cdg, margin_t_cdg, line_spacing_cdg = (
        header.margins if len(header.margins) >= 4 else (0, 0, 7, 12)
    )
    cdg_res_x = CDG_RES_WITH_BORDER[0] if border else CDG_RES_NO_BORDER[0]
    row_step_cdg = line_spacing_cdg + CDG_DEFAULT_LINE_HEIGHT

    events_out: List[AssDialogue] = []
    for page in project.pages:
        for row_idx, line in enumerate(page.lines):
            # Advance row_idx even for spacers so vertical CDG grid positions match KBS/preview
            if line.is_spacer:
                continue

            kbp_style, letter_upper, is_fixed = _resolve_line_style(header, line.style)
            key = (letter_upper, is_fixed)
            if key not in style_meta_by_key:
                built = _build_ass_style(
                    header,
                    kbp_style,
                    is_fixed=is_fixed,
                    alignment_char=default_aligns.get(key, "C"),
                    target_x=target_x,
                    target_y=target_y,
                    border=border,
                    transparency=transparency,
                    ext_pal=ext_pal,
                )
                styles_out.append(built[0])
                style_meta_by_key[key] = built

            ass_style, needs_2d_override, sx, sy = style_meta_by_key[key]
            style_default_align = default_aligns.get(key, "C")

            line_align = line.align if line.align in ALIGN_TO_ASS else "R"
            y_cdg = (
                margin_t_cdg
                + line.offset_y
                + row_idx * row_step_cdg
                + (CDG_BORDER_Y if border else 0)
            )
            if line_align == "L":
                x_cdg = margin_l_cdg + line.offset_x + (CDG_BORDER_X if border else 0)
            elif line_align == "C":
                x_cdg = cdg_res_x / 2 + line.offset_x
            else:
                x_cdg = cdg_res_x - margin_r_cdg + line.offset_x - (CDG_BORDER_X if border else 0)

            x_scaled, y_scaled = rescale_coords(
                x_cdg, y_cdg, target_x, target_y, allow_float=float_pos, border=border
            )

            ml_cdg = margin_l_cdg - (
                0 if line_align == "L" or (line_align == "C" and line.offset_x > 0) else line.offset_x
            )
            mr_cdg = margin_r_cdg + (
                0 if line_align == "R" or (line_align == "C" and line.offset_x < 0) else line.offset_x
            )
            ev_ml, _ = rescale_coords(
                ml_cdg, y_scaled, target_x, target_y, allow_float=float_pos, border=border
            )
            ev_mr, _ = rescale_coords(
                mr_cdg, y_scaled, target_x, target_y, allow_float=float_pos, border=border
            )
            ev_ml = max(0, ev_ml) if isinstance(ev_ml, int) else max(0.0, ev_ml)
            ev_mr = max(0, ev_mr) if isinstance(ev_mr, int) else max(0.0, ev_mr)

            pos_tags = ""
            if line_align != style_default_align:
                pos_tags += f"\\an{ALIGN_TO_ASS.get(line_align, 8)}"
            if line.rotation:
                pos_tags += f"\\frz{line.rotation}"
            pos_tags += f"\\pos({format_ass_number(x_scaled)},{format_ass_number(y_scaled)})"
            if needs_2d_override:
                pos_tags += f"\\xshad{format_ass_number(sx)}\\yshad{format_ass_number(sy)}"

            line_start = max(0, int(line.display_start))
            line_end = max(line_start, int(line.display_end))
            eff_fi, eff_fo = clamp_fade_ms(fade_in, fade_out, (line_end - line_start) * 10)
            prefix = f"{{{pos_tags}}}{{\\fad({eff_fi},{eff_fo})}}"

            is_upper = (kbp_style.uppercase or "L").strip().upper() == "U"
            if is_fixed:
                body = "".join(
                    escape_ass_syllable(s.text, first_syl=(idx == 0), uppercase=is_upper)
                    for idx, s in enumerate(line.syllables)
                )
                text = prefix + body
            else:
                parts: List[str] = [prefix]
                cur = line_start
                syls = line.syllables
                for idx, syl in enumerate(syls):
                    s_start = max(line_start, int(syl.start))
                    s_end = max(s_start, int(syl.end))
                    delay = s_start - cur
                    dur = s_end - s_start

                    if delay > 0:
                        parts.append(f"{{\\k{delay}}}")
                        cur += delay
                    elif delay < 0:
                        if allow_kt:
                            parts.append(f"{{\\kt{s_start - line_start}}}")
                            cur = s_start
                        else:
                            dur += delay

                    # Merge default 1 cs gap between consecutive syllables so errors don't accumulate
                    if idx + 1 < len(syls) and int(syls[idx + 1].start) - s_end == 1:
                        dur += 1

                    if dur < 0:
                        dur = 0

                    wipe_tag = r"\kf" if is_syllable_progressive(syl, header.detail_level) else r"\k"
                    escaped = escape_ass_syllable(
                        syl.text, first_syl=(idx == 0), uppercase=is_upper
                    )
                    parts.append(f"{{{wipe_tag}{dur}}}{escaped}")
                    cur += dur
                text = "".join(parts)

            events_out.append(
                AssDialogue(
                    layer=0,
                    start=datetime.timedelta(milliseconds=line_start * 10),
                    end=datetime.timedelta(milliseconds=line_end * 10),
                    style=ass_style.name,
                    name="",
                    margin_l=ev_ml,
                    margin_r=ev_mr,
                    margin_v=0,
                    effect="karaoke",
                    text=text,
                )
            )

    return AssDocument(info=info, styles=styles_out, events=events_out)
