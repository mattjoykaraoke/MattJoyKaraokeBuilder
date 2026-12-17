from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

from .ass_outline_wipe import bake_outline_wipe_into_ass_doc, parse_ass_color_rgba
from .model import (
    KbpExtendedPalette,
    KbpProject,
    normalize_syllable_underscores,
    read_kbp_text,
    rgb_to_hex24,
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
    ass_overflow = getattr(kbputils_mod, "AssOverflow", None)
    if ass_overflow is not None:
        mapping = {
            OVERFLOW_NO_WRAP: ass_overflow.NO_WRAP,
            OVERFLOW_EVEN_SPLIT: ass_overflow.EVEN_SPLIT,
            OVERFLOW_TOP_SPLIT: ass_overflow.TOP_SPLIT,
            OVERFLOW_BOTTOM_SPLIT: ass_overflow.BOTTOM_SPLIT,
        }
        return mapping.get(overflow_key, ass_overflow.NO_WRAP)
    fallback_ints = {
        OVERFLOW_EVEN_SPLIT: 0,
        OVERFLOW_TOP_SPLIT: 1,
        OVERFLOW_NO_WRAP: 2,
        OVERFLOW_BOTTOM_SPLIT: 3,
    }
    return fallback_ints.get(overflow_key, 2)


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


def _rgb_to_ass_color(rgb: Tuple[int, int, int]) -> str:
    r = max(0, min(255, int(rgb[0])))
    g = max(0, min(255, int(rgb[1])))
    b = max(0, min(255, int(rgb[2])))
    return f"&H00{b:02X}{g:02X}{r:02X}"


def _apply_extended_palette_to_ass_doc(doc, extended_palette: KbpExtendedPalette) -> None:
    if not extended_palette.enabled:
        return

    if extended_palette.background_rgb is not None:
        bg_comment = f" kbputils_background_1.0 color: {rgb_to_hex24(extended_palette.background_rgb)}"
        comments = list(getattr(doc.info, "comments", ()) or ())
        replaced = False
        for i, c in enumerate(comments):
            if "kbputils_background_1.0" in str(c).lower():
                comments[i] = bg_comment
                replaced = True
                break
        if not replaced:
            comments.append(bg_comment)
        doc.info.comments = comments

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
        st.secondary_color = _rgb_to_ass_color(ext.text_rgb)
        st.primary_color = _rgb_to_ass_color(ext.text_rgb if is_fixed else ext.wipe_rgb)
        st.outline_color = _rgb_to_ass_color(ext.outline_rgb)
        st.back_color = _rgb_to_ass_color(ext.outline_rgb if is_fixed else ext.wipe_outline_rgb)


def _load_sibling_mjkp_extended_palette(kbp_path: Path) -> Optional[KbpExtendedPalette]:
    sibling = kbp_path.with_suffix(".mjkp")
    if not sibling.is_file():
        return None
    try:
        raw = json.loads(sibling.read_text(encoding="utf-8"))
        ext_data = raw.get("extended_palette") if isinstance(raw, dict) else None
        if isinstance(ext_data, dict):
            pal = KbpExtendedPalette.from_dict(ext_data)
            if pal.enabled:
                return pal
    except Exception:
        return None
    return None


def _load_sibling_mjkp_outline_wipe(kbp_path: Path) -> bool:
    sibling = kbp_path.with_suffix(".mjkp")
    if not sibling.is_file():
        return False
    try:
        raw = json.loads(sibling.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return bool(raw.get("outline_wipe_enabled", False))
    except Exception:
        return False
    return False


def _write_ass_document(
    kbp_file,
    output_path: str | Path,
    options: AssExportOptions,
    *,
    extended_palette: Optional[KbpExtendedPalette] = None,
    outline_wipe: bool = False,
) -> Path:
    kbputils = _import_kbputils()
    for page in getattr(kbp_file, "pages", ()):
        for line in getattr(page, "lines", ()):
            for idx, syl in enumerate(line.syllables):
                cleaned = normalize_syllable_underscores(syl.syllable)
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

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf_8_sig") as fh:
        doc.dump_file(fh)
    return out_path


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
    ext = extended_palette if extended_palette is not None else _load_sibling_mjkp_extended_palette(path)
    eff_outline_wipe = (
        _load_sibling_mjkp_outline_wipe(path)
        if opts.outline_wipe is None
        else bool(opts.outline_wipe)
    )
    return _write_ass_document(
        kbp_file,
        output_path,
        opts,
        extended_palette=ext,
        outline_wipe=eff_outline_wipe,
    )
