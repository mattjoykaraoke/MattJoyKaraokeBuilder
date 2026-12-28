from __future__ import annotations

import copy
import json
import os
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .model import (
    DEFAULT_CLEAR_HOLD_CS,
    DEFAULT_LEAD_IN_CS,
    KbpExtendedPalette,
    KbpHeader,
    KbpProject,
    Line,
    Page,
    SEPARATOR,
    Syllable,
    atomic_write_bytes,
    atomic_write_text,
    encode_syllable_underscores,
    extract_kbp_header_lines,
    normalize_syllable_underscores,
    parse_line_to_syllables,
    read_kbp_text,
    rgb_to_12bit_hex,
)
from .themes import ThemeStore, apply_theme_to_header

_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")
_SAFE_ID_RE = re.compile(r"[^A-Za-z0-9_-]+")


DEFAULT_KBP_HEADER_LINES: List[str] = [
    SEPARATOR,
    "KARAOKE BUILDER STUDIO",
    "www.KaraokeBuilder.com",
    "",
    SEPARATOR,
    "HEADERV2",
    "",
    "'--- Template Information ---",
    "",
    "'Palette Colours (0-15)",
    "  055,FFF,000,E70,940,CFF,033,0DD,077,FCF,303,F3F,818,000,FFF,000",
    "",
    "'Styles (00-19)",
    "'  Number,Name",
    "'  Colour: Text,Outline,Text Wipe,Outline Wipe",
    "'  Font  : Name,Size,Style,Charset",
    "'  Other : Outline*4,Shadow*2,Wiping,Uppercase",
    "",
    "  Style00,Default,1,2,3,4",
    "    Arial,12,B,0",
    "    2,2,2,2,0,0,0,L",
    "",
    "  Style01,Male,5,6,7,8",
    "    Arial,12,B,0",
    "    2,2,2,2,0,0,0,L",
    "",
    "  Style02,Female,9,10,11,12",
    "    Arial,12,B,0",
    "    2,2,2,2,0,0,0,L",
    "",
    "  Style03,Other,4,8,12,14",
    "    Arial,12,B,0",
    "    2,2,2,2,0,0,0,L",
    "",
    "  StyleEnd",
    "",
    "'Margins : L,R,T,Line Spacing",
    "  2,2,7,12",
    "",
    "'Other: Border Colour,Detail Level",
    "  0,2",
    "",
    "'--- Track Information ---",
    "",
    "Status    1",
    "Title     ",
    "Artist    ",
    "Audio     ",
    "BuildFile ",
    "Intro     ",
    "Outro     ",
    "",
    "Comments  Hacked by Matt Joy",
    "          github.com/mattjoykaraoke",
    "",
]

DUET_KBP_HEADER_LINES: List[str] = [
    SEPARATOR,
    "KARAOKE BUILDER STUDIO",
    "www.KaraokeBuilder.com",
    "",
    SEPARATOR,
    "HEADERV2",
    "",
    "'--- Template Information ---",
    "",
    "'Palette Colours (0-15)",
    "  000,FCC,000,F33,611,CEF,000,38F,137,ECF,000,B4F,417,FFF,000,FC0",
    "",
    "'Styles (00-19)",
    "'  Number,Name",
    "'  Colour: Text,Outline,Text Wipe,Outline Wipe",
    "'  Font  : Name,Size,Style,Charset",
    "'  Other : Outline*4,Shadow*2,Wiping,Uppercase",
    "",
    "  Style00,Singer 1,1,2,3,4",
    "    Arial,12,B,0",
    "    2,2,2,2,0,0,0,L",
    "",
    "  Style01,Singer 2,5,6,7,8",
    "    Arial,12,B,0",
    "    2,2,2,2,0,0,0,L",
    "",
    "  Style02,Together,9,10,11,12",
    "    Arial,12,B,0",
    "    2,2,2,2,0,0,0,L",
    "",
    "  Style03,Label,13,14,15,2",
    "    Arial,12,B,0",
    "    2,2,2,2,0,0,0,L",
    "",
    "  StyleEnd",
    "",
    "'Margins : L,R,T,Line Spacing",
    "  2,2,7,12",
    "",
    "'Other: Border Colour,Detail Level",
    "  0,2",
    "",
    "'--- Track Information ---",
    "",
    "Status    1",
    "Title     ",
    "Artist    ",
    "Audio     ",
    "BuildFile ",
    "Intro     ",
    "Outro     ",
    "",
    "Comments  Hacked by Matt Joy",
    "          github.com/mattjoykaraoke",
    "",
]


@dataclass
class TapSyllable:
    text: str
    start_cs: Optional[int] = None
    end_cs: Optional[int] = None

    @property
    def has_start(self) -> bool:
        return self.start_cs is not None

    @property
    def is_synced(self) -> bool:
        return self.start_cs is not None and self.end_cs is not None

    def clear(self) -> None:
        self.start_cs = None
        self.end_cs = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "start_cs": self.start_cs,
            "end_cs": self.end_cs,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TapSyllable":
        return cls(
            text=normalize_syllable_underscores(str(data.get("text", ""))),
            start_cs=int(data["start_cs"]) if data.get("start_cs") is not None else None,
            end_cs=int(data["end_cs"]) if data.get("end_cs") is not None else None,
        )


@dataclass
class TapLine:
    syllables: List[TapSyllable] = field(default_factory=list)
    style: str = "A"
    align: str = "C"

    @property
    def full_text(self) -> str:
        return "".join(s.text for s in self.syllables)

    @property
    def slash_text(self) -> str:
        """Reconstruct KBS slash/underscore-delimited text for editing."""
        out: List[str] = []
        for i, s in enumerate(self.syllables):
            out.append(encode_syllable_underscores(s.text))
            if i + 1 < len(self.syllables) and not s.text.endswith(" "):
                out.append("/")
        return "".join(out)

    @property
    def sync_state(self) -> str:
        """Return 'none', 'partial', or 'full'."""
        if not self.syllables:
            return "none"
        started = sum(1 for s in self.syllables if s.start_cs is not None)
        if started == 0:
            return "none"
        if started == len(self.syllables) and all(s.end_cs is not None for s in self.syllables):
            return "full"
        return "partial"

    @property
    def first_start_cs(self) -> Optional[int]:
        vals = [s.start_cs for s in self.syllables if s.start_cs is not None]
        return min(vals) if vals else None

    @property
    def last_end_cs(self) -> Optional[int]:
        vals = [s.end_cs for s in self.syllables if s.end_cs is not None]
        if vals:
            return max(vals)
        vals_s = [s.start_cs for s in self.syllables if s.start_cs is not None]
        return max(vals_s) if vals_s else None

    def clear_timing(self) -> None:
        for s in self.syllables:
            s.clear()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "style": self.style,
            "align": self.align,
            "syllables": [s.to_dict() for s in self.syllables],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TapLine":
        return cls(
            style=str(data.get("style", "A")),
            align=str(data.get("align", "C")),
            syllables=[TapSyllable.from_dict(s) for s in data.get("syllables", [])],
        )


@dataclass
class TapPage:
    lines: List[TapLine] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"lines": [ln.to_dict() for ln in self.lines]}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TapPage":
        return cls(lines=[TapLine.from_dict(ln) for ln in data.get("lines", [])])


@dataclass
class TapSyncDraft:
    pages: List[TapPage] = field(default_factory=list)
    title: str = ""
    artist: str = ""
    audio_path: str = ""
    vocal_path: str = ""
    template_kbp_path: str = ""
    raw_header_lines: Optional[List[str]] = None
    latency_enabled: bool = True
    latency_cs: int = 4
    pre_roll_cs: int = 150
    duet_mode: bool = False
    duet_pass: int = 1  # 1 = Singer 1 [A] + Together [C], 2 = Singer 2 [B]
    draft_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    updated_at: str = ""
    extended_palette: Optional[Dict[str, Any]] = None
    outline_wipe_enabled: bool = False
    ass_style_snapshot: Optional[Dict[str, Any]] = None
    synced_kbp_text: Optional[str] = None

    @property
    def display_name(self) -> str:
        if self.artist and self.title:
            return f"{self.artist} - {self.title}"
        if self.title:
            return self.title
        if self.artist:
            return self.artist
        for p in self.pages:
            for ln in p.lines:
                txt = ln.full_text.strip()
                if txt:
                    return txt[:48]
        return "Untitled Draft"

    def default_archive_filename(self) -> str:
        slug = _SLUG_RE.sub("_", self.display_name).strip("_")[:48] or "draft"
        safe_id = _SAFE_ID_RE.sub("", str(self.draft_id))[:16] or "draft"
        return f"{slug}_{safe_id}.mjkp"

    def flat_lines(self) -> List[Tuple[int, int, TapLine]]:
        out: List[Tuple[int, int, TapLine]] = []
        for p_idx, page in enumerate(self.pages):
            for l_idx, line in enumerate(page.lines):
                out.append((p_idx, l_idx, line))
        return out

    def total_syllables(self) -> int:
        return sum(len(ln.syllables) for p in self.pages for ln in p.lines)

    def synced_syllables(self) -> int:
        return sum(1 for p in self.pages for ln in p.lines for s in ln.syllables if s.is_synced)

    @property
    def has_any_sync(self) -> bool:
        """True if any syllable has a recorded start or end timestamp."""
        return any(
            s.start_cs is not None or s.end_cs is not None
            for p in self.pages
            for ln in p.lines
            for s in ln.syllables
        )

    def can_save_as_unsynced_kbp(self) -> bool:
        """
        True when this draft can be saved losslessly as an unsynced LYRICSV2 .kbp file
        (no synced timestamps, no Duet Mode, no non-default styles/align, no extended palette,
        no outline wipe, and no vocal stem link).
        """
        if not self.pages or self.has_any_sync or self.duet_mode:
            return False
        if self.outline_wipe_enabled or self.vocal_path or self.ass_style_snapshot:
            return False
        if isinstance(self.extended_palette, dict) and self.extended_palette.get("enabled"):
            return False
        return all(
            (ln.style or "A") == "A" and (ln.align or "C").upper() == "C"
            for p in self.pages
            for ln in p.lines
        )

    def is_line_in_pass(self, line: TapLine, duet_pass: Optional[int] = None) -> bool:
        """True if `line` is active during `duet_pass` (always True when duet_mode is False)."""
        if not self.duet_mode:
            return True
        p = duet_pass if duet_pass is not None else self.duet_pass
        st = (line.style or "A").upper()
        if p == 2:
            return st == "B"
        # Round 1 syncs Singer 1 [A] and Together [C] (plus any non-B style)
        return st != "B"

    def pass_syllable_counts(self, duet_pass: Optional[int] = None) -> Tuple[int, int]:
        """Return (synced_syllables, total_syllables) for the specified duet pass."""
        total = 0
        synced = 0
        for p in self.pages:
            for ln in p.lines:
                if not self.is_line_in_pass(ln, duet_pass):
                    continue
                total += len(ln.syllables)
                synced += sum(1 for s in ln.syllables if s.is_synced)
        return synced, total

    def first_unsynced_coord_for_pass(self, duet_pass: Optional[int] = None) -> Optional[Tuple[int, int, int]]:
        for p_idx, page in enumerate(self.pages):
            for l_idx, line in enumerate(page.lines):
                if not self.is_line_in_pass(line, duet_pass):
                    continue
                for s_idx, syl in enumerate(line.syllables):
                    if not syl.has_start:
                        return (p_idx, l_idx, s_idx)
        return None

    def first_coord_for_pass(self, duet_pass: Optional[int] = None) -> Optional[Tuple[int, int, int]]:
        for p_idx, page in enumerate(self.pages):
            for l_idx, line in enumerate(page.lines):
                if self.is_line_in_pass(line, duet_pass) and line.syllables:
                    return (p_idx, l_idx, 0)
        return None

    def first_unsynced_coord(self) -> Optional[Tuple[int, int, int]]:
        if self.duet_mode:
            return self.first_unsynced_coord_for_pass(self.duet_pass)
        for p_idx, page in enumerate(self.pages):
            for l_idx, line in enumerate(page.lines):
                for s_idx, syl in enumerate(line.syllables):
                    if not syl.has_start:
                        return (p_idx, l_idx, s_idx)
        return None

    def to_lyrics_text(self) -> str:
        page_blocks: List[str] = []
        for page in self.pages:
            lines_txt = [ln.slash_text for ln in page.lines if ln.syllables]
            if lines_txt:
                page_blocks.append("\n".join(lines_txt))
        return "\n\n".join(page_blocks)

    @classmethod
    def from_lyrics_text(cls, text: str) -> "TapSyncDraft":
        """Parse plain slash-delimited lyrics where blank lines separate pages."""
        pages: List[TapPage] = []
        cur_lines: List[TapLine] = []
        for raw in text.splitlines():
            stripped = raw.strip()
            if not stripped:
                if cur_lines:
                    pages.append(TapPage(lines=cur_lines))
                    cur_lines = []
                continue
            syls = parse_line_to_syllables(stripped)
            if syls:
                cur_lines.append(TapLine(syllables=[TapSyllable(text=t) for t in syls]))
        if cur_lines:
            pages.append(TapPage(lines=cur_lines))
        return cls(pages=pages)

    @classmethod
    def from_kbp_project(
        cls,
        proj: KbpProject,
        audio_path: str = "",
        vocal_path: str = "",
        *,
        include_synced_kbp: bool = True,
    ) -> "TapSyncDraft":
        """Build a TapSyncDraft directly from an in-memory synced KbpProject, preserving timings and header."""
        pages: List[TapPage] = []
        for page in proj.pages:
            t_lines: List[TapLine] = []
            for line in page.lines:
                t_syls = [TapSyllable(text=s.text, start_cs=s.start, end_cs=s.end) for s in line.syllables]
                if t_syls:
                    t_lines.append(TapLine(syllables=t_syls, style=line.style, align=line.align))
            if t_lines:
                pages.append(TapPage(lines=t_lines))

        resolved_audio = audio_path
        if not resolved_audio and proj.header.audio_path:
            if proj.source_path is not None:
                resolved_audio = cls._resolve_audio_path(proj.header.audio_path, proj.source_path.parent)
            else:
                resolved_audio = proj.header.audio_path

        synced_text = proj.to_bytes().decode("utf-8") if include_synced_kbp else None

        return cls(
            pages=pages,
            title=proj.header.title,
            artist=proj.header.artist,
            audio_path=resolved_audio,
            vocal_path=vocal_path,
            raw_header_lines=list(proj.header.raw_lines),
            duet_mode=bool(proj.duet_mode),
            extended_palette=(
                proj.header.extended_palette.to_dict()
                if proj.header.extended_palette.enabled
                else None
            ),
            outline_wipe_enabled=bool(proj.header.outline_wipe_enabled),
            ass_style_snapshot=(
                copy.deepcopy(proj.header.ass_style_snapshot)
                if isinstance(proj.header.ass_style_snapshot, dict)
                else None
            ),
            synced_kbp_text=synced_text,
        )

    def to_synced_kbp_project(
        self,
        *,
        source_path: Optional[Path] = None,
        auto_repair: bool = True,
    ) -> Optional[KbpProject]:
        """Reconstruct a full synced KbpProject from `synced_kbp_text` (including extended palette)."""
        if not self.synced_kbp_text:
            return None
        proj = KbpProject.from_text(
            self.synced_kbp_text,
            source_path=source_path,
            auto_repair=auto_repair,
        )
        proj.duet_mode = bool(self.duet_mode or proj.duet_mode)
        if isinstance(self.extended_palette, dict):
            pal = KbpExtendedPalette.from_dict(self.extended_palette)
            if pal.enabled:
                proj.header.extended_palette = pal
                proj.header.set_extended_palette_enabled(True)
        proj.header.outline_wipe_enabled = bool(self.outline_wipe_enabled)
        proj.header.ass_style_snapshot = (
            copy.deepcopy(self.ass_style_snapshot)
            if isinstance(self.ass_style_snapshot, dict)
            else None
        )
        return proj

    @classmethod
    def from_kbp_file(cls, path: str | Path) -> "TapSyncDraft":
        """
        Parse an unsynced KBP file (LYRICSV2) or a synced KBP file (PAGEV2) into a TapSyncDraft,
        preserving its HEADERV2 (styles, colors, fonts, title, artist, audio path).
        """
        p = Path(path)
        raw_lines = read_kbp_text(p).splitlines()

        lyrics_idx, header_lines = extract_kbp_header_lines(raw_lines, section_markers=("LYRICSV2",))
        if lyrics_idx is not None:
            header = KbpHeader.parse(header_lines)

            body_lines: List[str] = []
            for raw_l in raw_lines[lyrics_idx + 1 :]:
                if raw_l.strip().startswith("---"):
                    break
                body_lines.append(raw_l)
            draft = cls.from_lyrics_text("\n".join(body_lines))
            draft.title = header.title
            draft.artist = header.artist
            draft.audio_path = cls._resolve_audio_path(header.audio_path, p.parent)
            draft.raw_header_lines = list(header_lines)
            return draft

        # Fallback: synced PAGEV2 .kbp — import its syllables & existing timings!
        proj = KbpProject.load(p)
        vocal_path = ""
        sibling_mjkp = p.with_suffix(".mjkp")
        if sibling_mjkp.is_file():
            try:
                sib = cls.load_json(sibling_mjkp)
                if isinstance(sib.extended_palette, dict):
                    pal = KbpExtendedPalette.from_dict(sib.extended_palette)
                    if pal.enabled:
                        proj.header.extended_palette = pal
                proj.header.outline_wipe_enabled = bool(sib.outline_wipe_enabled)
                if isinstance(sib.ass_style_snapshot, dict):
                    proj.header.ass_style_snapshot = copy.deepcopy(sib.ass_style_snapshot)
                if sib.vocal_path:
                    vocal_path = cls._resolve_audio_path(sib.vocal_path, p.parent)
            except Exception:
                pass
        return cls.from_kbp_project(proj, vocal_path=vocal_path)

    @staticmethod
    def _resolve_audio_path(raw_audio: str, kbp_dir: Path) -> str:
        """Resolve an audio path from a KBP header (supports relative, absolute, and moved-sibling paths)."""
        cleaned = raw_audio.strip().strip('"')
        if not cleaned:
            return ""
        cand = Path(cleaned)
        if not cand.is_absolute():
            rel = (kbp_dir / cand).resolve()
            if rel.exists() and rel.is_file():
                return str(rel)
        if cand.exists() and cand.is_file():
            return str(cand)
        # Sibling fallback if the folder was moved/renamed alongside the .kbp
        sibling = kbp_dir / cand.name
        if sibling.exists() and sibling.is_file():
            return str(sibling)
        return cleaned

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "version": 1,
            "draft_id": self.draft_id,
            "updated_at": self.updated_at or datetime.now().isoformat(timespec="seconds"),
            "title": self.title,
            "artist": self.artist,
            "audio_path": self.audio_path,
            "vocal_path": self.vocal_path,
            "template_kbp_path": self.template_kbp_path,
            "raw_header_lines": self.raw_header_lines,
            "latency_enabled": self.latency_enabled,
            "latency_cs": self.latency_cs,
            "pre_roll_cs": self.pre_roll_cs,
            "duet_mode": self.duet_mode,
            "duet_pass": self.duet_pass,
            "extended_palette": self.extended_palette,
            "outline_wipe_enabled": bool(self.outline_wipe_enabled),
            "pages": [p.to_dict() for p in self.pages],
        }
        if self.ass_style_snapshot is not None:
            out["ass_style_snapshot"] = self.ass_style_snapshot
        if self.synced_kbp_text is not None:
            out["synced_kbp_text"] = self.synced_kbp_text
        return out

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TapSyncDraft":
        raw_hdr = data.get("raw_header_lines")
        raw_ext = data.get("extended_palette")
        raw_snap = data.get("ass_style_snapshot")
        raw_synced = data.get("synced_kbp_text")
        raw_pass = int(data.get("duet_pass", 1))
        return cls(
            pages=[TapPage.from_dict(p) for p in data.get("pages", [])],
            title=str(data.get("title", "")),
            artist=str(data.get("artist", "")),
            audio_path=str(data.get("audio_path", "")),
            vocal_path=str(data.get("vocal_path", "")),
            template_kbp_path=str(data.get("template_kbp_path", "")),
            raw_header_lines=[str(x) for x in raw_hdr] if isinstance(raw_hdr, list) else None,
            latency_enabled=bool(data.get("latency_enabled", True)),
            latency_cs=int(data.get("latency_cs", 4)),
            pre_roll_cs=int(data.get("pre_roll_cs", 150)),
            duet_mode=bool(data.get("duet_mode", False)),
            duet_pass=2 if raw_pass == 2 else 1,
            draft_id=str(data.get("draft_id") or uuid.uuid4().hex[:10]),
            updated_at=str(data.get("updated_at", "")),
            extended_palette=dict(raw_ext) if isinstance(raw_ext, dict) else None,
            outline_wipe_enabled=bool(data.get("outline_wipe_enabled", False)),
            ass_style_snapshot=copy.deepcopy(raw_snap) if isinstance(raw_snap, dict) else None,
            synced_kbp_text=str(raw_synced) if isinstance(raw_synced, str) and raw_synced.strip() else None,
        )

    def save_json(self, path: str | Path) -> Path:
        self.updated_at = datetime.now().isoformat(timespec="seconds")
        target = Path(path)
        return atomic_write_text(target, json.dumps(self.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")

    def save_unsynced_kbp(self, path: str | Path) -> Path:
        """Write this unsynced draft as a LYRICSV2 .kbp file, preserving HEADERV2 styles and metadata."""
        header = self.resolve_header()
        header.set_title(self.title)
        header.set_artist(self.artist)
        header.set_audio_path(self.audio_path)
        header.ensure_default_comments()
        self.raw_header_lines = list(header.raw_lines)

        out: List[str] = list(header.raw_lines)
        out.append(SEPARATOR)
        out.append("LYRICSV2")
        lyrics_text = self.to_lyrics_text()
        if lyrics_text:
            out.extend(lyrics_text.splitlines())
        out.append(SEPARATOR)
        out.append("")

        target = Path(path)
        return atomic_write_bytes(target, "\r\n".join(out).encode("utf-8"))

    @classmethod
    def load_json(cls, path: str | Path) -> "TapSyncDraft":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(data)

    def export_bundle_zip(self, zip_path: str | Path, include_audio: bool = True) -> Path:
        """
        Package this draft (plus optional main audio & vocal stem) into a portable .zip
        bundle so a project can be transferred cleanly between people/machines.
        """
        target = Path(zip_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = self.to_dict()
        payload["bundle_audio_rel"] = ""
        payload["bundle_vocal_rel"] = ""
        # Strip private local absolute paths from portable bundle metadata
        payload["audio_path"] = ""
        payload["vocal_path"] = ""
        payload["template_kbp_path"] = ""

        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            if include_audio and self.audio_path and Path(self.audio_path).is_file():
                ap = Path(self.audio_path)
                rel = f"audio/{ap.name}"
                zf.write(ap, rel, compress_type=zipfile.ZIP_STORED)
                payload["bundle_audio_rel"] = rel
            if include_audio and self.vocal_path and Path(self.vocal_path).is_file():
                vp = Path(self.vocal_path)
                rel_v = f"vocal/{vp.name}"
                zf.write(vp, rel_v, compress_type=zipfile.ZIP_STORED)
                payload["bundle_vocal_rel"] = rel_v
            zf.writestr("project.mjkp", json.dumps(payload, indent=2, ensure_ascii=False))
        return target

    @classmethod
    def import_bundle_zip(cls, zip_path: str | Path, extract_dir: str | Path) -> Tuple["TapSyncDraft", Path]:
        """
        Extract a portable .zip project bundle into `extract_dir`, re-link any bundled
        main/vocal audio paths to the extracted files, and return (draft, saved_sync_path).
        """
        dest = Path(extract_dir)
        dest.mkdir(parents=True, exist_ok=True)
        dest_resolved = dest.resolve()
        with zipfile.ZipFile(zip_path, "r") as zf:
            # Safe extraction (guard against zip-slip including prefix collisions)
            for member in zf.infolist():
                resolved = (dest_resolved / member.filename).resolve()
                if not resolved.is_relative_to(dest_resolved):
                    continue
                zf.extract(member, dest_resolved)

        sync_path = dest_resolved / "project.mjkp"
        if not sync_path.exists():
            raise ValueError("Bundle does not contain project.mjkp")
        raw = json.loads(sync_path.read_text(encoding="utf-8"))
        draft = cls.from_dict(raw)
        rel_a = str(raw.get("bundle_audio_rel", "")).strip()
        rel_v = str(raw.get("bundle_vocal_rel", "")).strip()
        if rel_a:
            cand_a = (dest_resolved / rel_a).resolve()
            if cand_a.is_relative_to(dest_resolved) and cand_a.is_file():
                draft.audio_path = str(cand_a)
                # Keep header/synced_kbp_text audio path in sync with extracted file
                if draft.raw_header_lines:
                    hdr = KbpHeader.parse(draft.raw_header_lines)
                    hdr.set_audio_path(draft.audio_path)
                    draft.raw_header_lines = list(hdr.raw_lines)
                if draft.synced_kbp_text:
                    try:
                        sp = KbpProject.from_text(draft.synced_kbp_text, auto_repair=False)
                        sp.header.set_audio_path(draft.audio_path)
                        draft.synced_kbp_text = sp.to_bytes().decode("utf-8")
                    except Exception:
                        pass
        if rel_v:
            cand_v = (dest_resolved / rel_v).resolve()
            if cand_v.is_relative_to(dest_resolved) and cand_v.is_file():
                draft.vocal_path = str(cand_v)
        draft.save_json(sync_path)
        return draft, sync_path

    @staticmethod
    def _extract_header_from_kbp(path: str | Path) -> Optional[List[str]]:
        p = Path(path)
        if not p.exists():
            return None
        raw_lines = read_kbp_text(p).splitlines()
        marker_idx, header_lines = extract_kbp_header_lines(raw_lines, section_markers=("PAGEV2", "LYRICSV2"))
        return header_lines if marker_idx is not None else None

    @staticmethod
    def _apply_duet_styles_to_header_lines(base_lines: Optional[List[str]]) -> List[str]:
        """
        Build a KBP header with Duet Mode's Red / Blue / Purple base+wipe palette while
        inheriting font, outline/shadow, margins, and background color from `base_lines` if present.
        """
        if not base_lines:
            return list(DUET_KBP_HEADER_LINES)
        parsed = KbpHeader.parse(base_lines)
        st0 = parsed.get_style("A")
        bg_rgb = parsed.color(parsed.border_color_idx, (0, 0, 0))
        bg_hex = rgb_to_12bit_hex(bg_rgb)
        font_line = f"    {st0.font_name},{st0.font_size},{st0.font_style},{st0.charset}"
        ow = st0.outline_widths
        sh = st0.shadow_offset
        other_line = f"    {ow[0]},{ow[1]},{ow[2]},{ow[3]},{sh[0]},{sh[1]},{st0.wiping},{st0.uppercase}"
        m = parsed.margins
        margin_line = f"  {m[0]},{m[1]},{m[2]},{m[3]}"
        other_hdr = f"  0,{parsed.detail_level}"

        out: List[str] = []
        i = 0
        while i < len(DUET_KBP_HEADER_LINES):
            ln = DUET_KBP_HEADER_LINES[i]
            s = ln.strip()
            if s.startswith("'Palette Colours") and i + 1 < len(DUET_KBP_HEADER_LINES):
                out.append(ln)
                out.append(f"  {bg_hex},FCC,000,F33,611,CEF,000,38F,137,ECF,000,B4F,417,FFF,000,FC0")
                i += 2
                continue
            if s.startswith("Style0") and i + 2 < len(DUET_KBP_HEADER_LINES):
                out.append(ln)
                out.append(font_line)
                out.append(other_line)
                i += 3
                continue
            if s.startswith("'Margins") and i + 1 < len(DUET_KBP_HEADER_LINES):
                out.append(ln)
                out.append(margin_line)
                i += 2
                continue
            if s.startswith("'Other:") and i + 1 < len(DUET_KBP_HEADER_LINES):
                out.append(ln)
                out.append(other_hdr)
                i += 2
                continue
            out.append(ln)
            i += 1
        return out

    def resolve_header(self) -> KbpHeader:
        """
        Resolve the effective KbpHeader (fonts, styles, margins, colors) that will be used
        when building this draft into a .kbp / 16:9 video.
        """
        header_lines: Optional[List[str]] = None
        used_builtin_default = False
        if self.template_kbp_path:
            header_lines = self._extract_header_from_kbp(self.template_kbp_path)
        if header_lines is None and self.raw_header_lines:
            header_lines = list(self.raw_header_lines)
        if self.duet_mode:
            already_duet = False
            if header_lines is not None:
                parsed_check = KbpHeader.parse(header_lines)
                st_a = parsed_check.styles.get("A")
                st_b = parsed_check.styles.get("B")
                if st_a and st_b and (
                    (st_a.name == "Singer 1" and st_b.name == "Singer 2")
                    or (st_a.name.lower() not in ("default", "") and st_b.name.lower() not in ("male", ""))
                ):
                    already_duet = True
            if not already_duet:
                header_lines = self._apply_duet_styles_to_header_lines(header_lines)
        elif header_lines is None:
            header_lines = list(DEFAULT_KBP_HEADER_LINES)
            used_builtin_default = True
        header = KbpHeader.parse(header_lines)
        if used_builtin_default and not self.duet_mode:
            try:
                default_theme = ThemeStore().get_default_theme()
            except Exception:
                default_theme = None
            if default_theme is not None:
                apply_theme_to_header(header, default_theme)
        if isinstance(self.extended_palette, dict):
            pal = KbpExtendedPalette.from_dict(self.extended_palette)
            header.extended_palette = pal
            if pal.enabled:
                header.set_extended_palette_enabled(True)
        header.outline_wipe_enabled = bool(self.outline_wipe_enabled)
        header.ass_style_snapshot = (
            copy.deepcopy(self.ass_style_snapshot)
            if isinstance(self.ass_style_snapshot, dict)
            else None
        )
        return header

    def replace_page_from_text(self, page_idx: int, text: str) -> Tuple[int, int]:
        """
        Replace `self.pages[page_idx]` with the page(s) parsed from slash-delimited `text`.
        - Blank lines inside `text` split the page into multiple pages.
        - Exact unchanged lines (matching slash_text) preserve their style, align, and syllable timings.
        - Lines with identical full_text (only slash splits changed) preserve their style and align.
        Returns `(focus_page_idx, num_pages_inserted)`.
        """
        if not (0 <= page_idx < len(self.pages)):
            return (0, 0)

        old_page = self.pages[page_idx]
        parsed_pages = TapSyncDraft.from_lyrics_text(text).pages

        # Build preservation buckets from the old page's lines
        exact_by_slash: Dict[str, List[TapLine]] = {}
        style_by_full: Dict[str, List[Tuple[str, str]]] = {}
        for old_ln in old_page.lines:
            sk = old_ln.slash_text.strip()
            if sk:
                exact_by_slash.setdefault(sk, []).append(old_ln)
            fk = old_ln.full_text.strip()
            if fk:
                style_by_full.setdefault(fk, []).append((old_ln.style, old_ln.align))

        for new_page in parsed_pages:
            for new_ln in new_page.lines:
                sk = new_ln.slash_text.strip()
                exact_bucket = exact_by_slash.get(sk)
                if exact_bucket:
                    prev_ln = exact_bucket.pop(0)
                    new_ln.style = prev_ln.style
                    new_ln.align = prev_ln.align
                    if len(prev_ln.syllables) == len(new_ln.syllables):
                        for ns, os_ in zip(new_ln.syllables, prev_ln.syllables):
                            ns.start_cs = os_.start_cs
                            ns.end_cs = os_.end_cs
                    # Consume matching style bucket entry too so duplicate lines stay balanced
                    fk = new_ln.full_text.strip()
                    sb = style_by_full.get(fk)
                    if sb:
                        target_pair = (prev_ln.style, prev_ln.align)
                        if target_pair in sb:
                            sb.remove(target_pair)
                        else:
                            sb.pop(0)
                    continue

                fk = new_ln.full_text.strip()
                style_bucket = style_by_full.get(fk)
                if style_bucket:
                    st, al = style_bucket.pop(0)
                    new_ln.style = st
                    new_ln.align = al

        self.synced_kbp_text = None
        if not parsed_pages:
            del self.pages[page_idx]
            focus_idx = min(page_idx, len(self.pages) - 1) if self.pages else 0
            return (focus_idx, 0)

        self.pages[page_idx : page_idx + 1] = parsed_pages
        return (page_idx, len(parsed_pages))

    def build_kbp_project(self, default_tail_cs: int = 35) -> KbpProject:
        """
        Convert this TapSyncDraft into a full KbpProject with 0 cs flush borders
        and optimized Display/Remove windows.
        Any unsynced syllables (if building a partial draft) are placed sequentially
        after the last synced timestamp so the resulting KBP is always valid.
        """
        header = self.resolve_header()
        header.set_title(self.title)
        header.set_artist(self.artist)
        header.set_audio_path(self.audio_path)
        header.ensure_default_comments()

        built_pages: List[Page] = []
        cursor_cs = 100
        for t_page in self.pages:
            built_lines: List[Line] = []
            for t_line in t_page.lines:
                if not t_line.syllables:
                    continue
                is_spacer_line = all(
                    not ts.text.strip() and (ts.start_cs or 0) == 0 and (ts.end_cs or 0) == 0
                    for ts in t_line.syllables
                )
                is_fixed_line = bool(t_line.style) and t_line.style.islower()
                if is_spacer_line:
                    built_lines.append(
                        Line(
                            align=t_line.align,
                            style=t_line.style,
                            display_start=0,
                            display_end=0,
                            syllables=[Syllable(text="", start=0, end=0)],
                        )
                    )
                    continue
                if is_fixed_line and all(ts.start_cs is None or ts.start_cs == 0 for ts in t_line.syllables):
                    syls_fixed = [
                        Syllable(text=normalize_syllable_underscores(ts.text), start=0, end=0)
                        for ts in t_line.syllables
                    ]
                    built_lines.append(
                        Line(
                            align=t_line.align,
                            style=t_line.style,
                            display_start=0,
                            display_end=0,
                            syllables=syls_fixed,
                        )
                    )
                    continue

                syls: List[Syllable] = []
                n_s = len(t_line.syllables)
                for i, ts in enumerate(t_line.syllables):
                    raw_start = ts.start_cs if ts.start_cs is not None else cursor_cs
                    start = max(0, raw_start)
                    if ts.end_cs is not None and ts.end_cs > raw_start:
                        end = max(start + 1, ts.end_cs)
                    elif i + 1 < n_s and t_line.syllables[i + 1].start_cs is not None and t_line.syllables[i + 1].start_cs > raw_start:
                        end = max(start + 1, t_line.syllables[i + 1].start_cs)
                    else:
                        end = start + max(10, default_tail_cs)
                    syls.append(
                        Syllable(
                            text=normalize_syllable_underscores(ts.text),
                            start=start,
                            end=end,
                        )
                    )
                    cursor_cs = end

                built_lines.append(
                    Line(
                        align=t_line.align,
                        style=t_line.style,
                        display_start=max(0, syls[0].start - DEFAULT_LEAD_IN_CS),
                        display_end=syls[-1].end + DEFAULT_CLEAR_HOLD_CS,
                        syllables=syls,
                    )
                )
            if built_lines:
                built_pages.append(Page(lines=built_lines))

        proj = KbpProject(header=header, pages=built_pages, duet_mode=bool(self.duet_mode))
        if self.duet_mode:
            proj.apply_duet_layout(split_overflow_pages=True)
        else:
            proj.optimize_windows()
        return proj


def _app_data_dir(subdir: str = "", *, create: bool = True) -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    d = Path(base) / "MattJoyKaraokeBuilder"
    if subdir:
        d = d / subdir
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def default_drafts_dir(*, create: bool = True) -> Path:
    return _app_data_dir("drafts", create=create)


def default_autosaves_dir(*, create: bool = True) -> Path:
    return _app_data_dir("autosaves", create=create)


def default_saved_projects_registry() -> Path:
    return _app_data_dir() / "saved_projects.json"


def register_saved_project(path: str | Path, registry_path: Optional[Path] = None) -> None:
    """Record an explicitly saved .kbp or .mjkp project in the Saved Projects registry."""
    reg = registry_path or default_saved_projects_registry()
    try:
        norm = str(Path(path).resolve())
    except Exception:
        norm = str(Path(path))
    items: List[str] = []
    if reg.exists():
        try:
            raw = json.loads(reg.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                items = [str(x) for x in raw if x]
        except Exception:
            items = []
    items = [p for p in items if p.lower() != norm.lower() and Path(p).is_file()]
    items.insert(0, norm)
    atomic_write_text(reg, json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")


def unregister_saved_projects(paths: List[str | Path], registry_path: Optional[Path] = None) -> None:
    """Remove one or more project paths from the Saved Projects registry (does not delete files)."""
    reg = registry_path or default_saved_projects_registry()
    if not reg.exists():
        return
    remove_keys = set()
    for p in paths:
        try:
            remove_keys.add(str(Path(p).resolve()).lower())
        except Exception:
            remove_keys.add(str(Path(p)).lower())
    try:
        raw = json.loads(reg.read_text(encoding="utf-8"))
        items = [str(x) for x in raw if x] if isinstance(raw, list) else []
    except Exception:
        items = []
    kept = []
    for x in items:
        try:
            k = str(Path(x).resolve()).lower()
        except Exception:
            k = str(x).lower()
        if k not in remove_keys:
            kept.append(x)
    atomic_write_text(reg, json.dumps(kept, indent=2, ensure_ascii=False), encoding="utf-8")


def list_saved_projects(registry_path: Optional[Path] = None) -> List[Path]:
    """Return existing explicitly saved project paths (.kbp and .mjkp), newest-first."""
    reg = registry_path or default_saved_projects_registry()
    if not reg.exists():
        return []
    try:
        raw = json.loads(reg.read_text(encoding="utf-8"))
        items = [str(x) for x in raw if x] if isinstance(raw, list) else []
    except Exception:
        return []
    out: List[Path] = []
    seen = set()
    for s in items:
        p = Path(s)
        if not p.is_file():
            continue
        k = str(p).lower()
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out


def list_autosave_drafts(
    autosaves_dir: Optional[Path] = None,
    include_legacy: bool = True,
) -> List[Tuple[Path, TapSyncDraft]]:
    """Return background Tap Sync autosaves sorted newest-first (optionally including legacy drafts/)."""
    folders: List[Path] = [autosaves_dir or default_autosaves_dir(create=False)]
    if include_legacy and autosaves_dir is None:
        legacy = default_drafts_dir(create=False)
        if legacy.exists() and legacy not in folders:
            folders.append(legacy)
    entries: List[Tuple[float, Path, TapSyncDraft]] = []
    seen = set()
    for folder in folders:
        if not folder.exists():
            continue
        for p in folder.glob("*.mjkp"):
            key = str(p.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)
            try:
                d = TapSyncDraft.load_json(p)
                mtime = p.stat().st_mtime
                entries.append((mtime, p, d))
            except Exception:
                continue
    entries.sort(key=lambda item: item[0], reverse=True)
    return [(p, d) for _, p, d in entries]
