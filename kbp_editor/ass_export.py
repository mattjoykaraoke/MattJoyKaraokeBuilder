from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

from .ass_outline_wipe import (
    bake_outline_wipe_into_ass_doc,
    format_ass_color_rgba,
    parse_ass_color_rgba,
    upsert_ass_comment,
)
from .model import (
    KbpExtendedPalette,
    KbpProject,
    atomic_write_text,
    normalize_syllable_underscores,
    read_kbp_text,
    rgb_to_hex24,
    sanitize_style_name,
    style_index_to_letter,
    suggest_project_filename,
)

OVERFLOW_NO_WRAP = "no_wrap"
OVERFLOW_EVEN_SPLIT = "even_split"
OVERFLOW_TOP_SPLIT = "top_split"
OVERFLOW_BOTTOM_SPLIT = "bottom_split"

OVERFLOW_CHOICES = (
    (OVERFLOW_NO_WRAP, "No Wrap"),
    (OVERFLOW_EVEN_SPLIT, "Even Split"),
    (OVERFLOW_TOP_SPLIT, "Top Split"),
    (OVERFLOW_BOTTOM_SPLIT, "Bottom Split"),
)

RESOLUTION_PRESETS = (
    ("1920 × 1080 (1080p)", 1920, 1080),
    ("1280 × 720 (720p)", 1280, 720),
    ("3840 × 2160 (4K UHD)", 3840, 2160),
)


@dataclass(frozen=True)
class AssExportOptions:
    """Configuration for converting a KBP project/file into an ASS subtitle file."""

    target_x: int = 1920
    target_y: int = 1080
    fade_in: int = 0
    fade_out: int = 0
    overflow: str = OVERFLOW_NO_WRAP
    outline_wipe: Optional[bool] = None


def _import_kbputils():
    try:
        import kbputils  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "kbputils is not installed in this Python environment. "
            "Install it with: pip install kbputils"
        ) from exc
    return kbputils


def _resolve_overflow(kbputils_mod, overflow_key: str):
    ass_overflow = kbputils_mod.AssOverflow
    mapping = {
        OVERFLOW_NO_WRAP: ass_overflow.NO_WRAP,
        OVERFLOW_EVEN_SPLIT: ass_overflow.EVEN_SPLIT,
        OVERFLOW_TOP_SPLIT: ass_overflow.TOP_SPLIT,
        OVERFLOW_BOTTOM_SPLIT: ass_overflow.BOTTOM_SPLIT,
    }
    return mapping.get(overflow_key, ass_overflow.NO_WRAP)


def suggest_ass_path(project: KbpProject, fallback_dir: Optional[Path] = None) -> Path:
    """
    Build a sensible default `.ass` output path for `project`.
    Prefers placing the file next to `project.source_path` with the same stem.
    """
    if project.source_path is not None:
        return project.source_path.with_suffix(".ass")

    filename = suggest_project_filename(
        project.header.artist,
        project.header.title,
        ext=".ass",
        fallback_stem="untitled",
    )
    if fallback_dir is not None:
        return fallback_dir / filename
    return Path(filename)


def _kbp_text_to_kbpfile(content: str, filename_hint: str):
    kbputils = _import_kbputils()
    buf = io.StringIO(content)
    buf.filename = filename_hint  # type: ignore[attr-defined]
    kbp_file = kbputils.KBPFile(buf)
    kbp_file.filename = filename_hint
    return kbp_file


def load_kbp_for_ass(kbp_path: str | Path):
    """Load a `.kbp` file from disk using UTF-8 with CP1252 fallback."""
    path = Path(kbp_path)
    content = read_kbp_text(path)
    return _kbp_text_to_kbpfile(content, str(path))


def project_to_kbpfile(project: KbpProject):
    """Serialize an in-memory `KbpProject` into a `kbputils.KBPFile`."""
    content = project.to_bytes().decode("utf-8")
    hint = str(project.source_path) if project.source_path is not None else "project.kbp"
    return _kbp_text_to_kbpfile(content, hint)


def _rgb_to_ass_color(rgb: Tuple[int, int, int], alpha: int = 0) -> str:
    return format_ass_color_rgba((rgb[0], rgb[1], rgb[2], alpha)).rstrip("&")


def _apply_extended_palette_to_ass_doc(doc, extended_palette: KbpExtendedPalette) -> None:
    if not extended_palette.enabled:
        return

    if extended_palette.background_rgb is not None:
        bg_comment = f" kbputils_background_1.0 color: {rgb_to_hex24(extended_palette.background_rgb)}"
        upsert_ass_comment(doc, "kbputils_background_1.0", bg_comment)

    for st in getattr(doc, "styles", ()):
        name = str(getattr(st, "name", ""))
        m = re.match(r"^Style(\d+)_", name)
        if not m:
            continue
        s_idx = int(m.group(1)) - 1
        letter = style_index_to_letter(s_idx)
        ext = extended_palette.styles.get(letter)
        if ext is None:
            continue
        is_fixed = name.endswith("_fixed")

        def _preserve_alpha(existing_col, rgb: Tuple[int, int, int]) -> str:
            _r, _g, _b, cur_a = parse_ass_color_rgba(existing_col, (0, 0, 0, 0))
            return _rgb_to_ass_color(rgb, alpha=cur_a)

        st.secondary_color = _preserve_alpha(getattr(st, "secondary_color", None), ext.text_rgb)
        st.primary_color = _preserve_alpha(
            getattr(st, "primary_color", None), ext.text_rgb if is_fixed else ext.wipe_rgb
        )
        st.outline_color = _preserve_alpha(getattr(st, "outline_color", None), ext.outline_rgb)
        st.back_color = _preserve_alpha(
            getattr(st, "back_color", None), ext.outline_rgb if is_fixed else ext.wipe_outline_rgb
        )


def _load_sibling_mjkp_options(kbp_path: Path) -> Tuple[Optional[KbpExtendedPalette], bool]:
    """Read sibling `.mjkp` once and return `(extended_palette_if_enabled, outline_wipe_enabled)`."""
    sibling = kbp_path.with_suffix(".mjkp")
    if not sibling.is_file():
        return None, False
    try:
        raw = json.loads(sibling.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None, False
        ext_pal: Optional[KbpExtendedPalette] = None
        ext_data = raw.get("extended_palette")
        if isinstance(ext_data, dict):
            pal = KbpExtendedPalette.from_dict(ext_data)
            if pal.enabled:
                ext_pal = pal
        return ext_pal, bool(raw.get("outline_wipe_enabled", False))
    except Exception:
        return None, False


def _write_ass_document(
    kbp_file,
    output_path: str | Path,
    options: AssExportOptions,
    *,
    extended_palette: Optional[KbpExtendedPalette] = None,
    outline_wipe: bool = False,
) -> Path:
    kbputils = _import_kbputils()
    for st in getattr(kbp_file, "styles", ()):
        raw_name = getattr(st, "name", "")
        if raw_name and ("," in raw_name or "\n" in raw_name or "\r" in raw_name):
            st.name = sanitize_style_name(raw_name)
    for page in getattr(kbp_file, "pages", ()):
        for line in getattr(page, "lines", ()):
            for idx, syl in enumerate(line.syllables):
                cleaned = normalize_syllable_underscores(syl.syllable)
                if getattr(line, "is_fixed", False):
                    cleaned = cleaned.replace("{", "(").replace("}", ")")
                if cleaned != syl.syllable:
                    line.syllables[idx] = syl._replace(syllable=cleaned)
    overflow_val = _resolve_overflow(kbputils, options.overflow)
    converter = kbputils.AssConverter(
        kbp_file,
        target_x=int(options.target_x),
        target_y=int(options.target_y),
        fade_in=int(options.fade_in),
        fade_out=int(options.fade_out),
        overflow=overflow_val,
        offset=False,
    )
    doc = converter.ass_document()
    if extended_palette is not None and extended_palette.enabled:
        _apply_extended_palette_to_ass_doc(doc, extended_palette)

    style_wipe_outline_rgbas: Dict[str, Tuple[int, int, int, int]] = {}
    for st in getattr(doc, "styles", ()):
        name = str(getattr(st, "name", ""))
        if name.endswith("_fixed"):
            continue
        style_wipe_outline_rgbas[name] = parse_ass_color_rgba(getattr(st, "back_color", None), (0, 0, 0, 0))
    bake_outline_wipe_into_ass_doc(doc, style_wipe_outline_rgbas, enabled=bool(outline_wipe))

    buf = io.StringIO()
    doc.dump_file(buf)
    return atomic_write_text(Path(output_path), buf.getvalue(), encoding="utf_8_sig")


def convert_project_to_ass(
    project: KbpProject,
    output_path: str | Path,
    options: Optional[AssExportOptions] = None,
) -> Path:
    """Convert an in-memory `KbpProject` directly to an `.ass` subtitle file."""
    opts = options if options is not None else AssExportOptions()
    kbp_file = project_to_kbpfile(project)
    eff_outline_wipe = (
        bool(project.header.outline_wipe_enabled)
        if opts.outline_wipe is None
        else bool(opts.outline_wipe)
    )
    return _write_ass_document(
        kbp_file,
        output_path,
        opts,
        extended_palette=project.header.extended_palette,
        outline_wipe=eff_outline_wipe,
    )


def convert_kbp_file_to_ass(
    kbp_path: str | Path,
    output_path: str | Path,
    options: Optional[AssExportOptions] = None,
    *,
    extended_palette: Optional[KbpExtendedPalette] = None,
) -> Path:
    """Convert a `.kbp` file on disk to an `.ass` subtitle file."""
    opts = options if options is not None else AssExportOptions()
    path = Path(kbp_path)
    kbp_file = load_kbp_for_ass(path)
    ext_sib, ow_sib = _load_sibling_mjkp_options(path)
    ext = extended_palette if extended_palette is not None else ext_sib
    eff_outline_wipe = ow_sib if opts.outline_wipe is None else bool(opts.outline_wipe)
    return _write_ass_document(
        kbp_file,
        output_path,
        opts,
        extended_palette=ext,
        outline_wipe=eff_outline_wipe,
    )
