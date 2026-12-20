from __future__ import annotations

from copy import deepcopy
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QSettings

from . import APP_SETTINGS_APP, APP_SETTINGS_ORG
from .model import (
    KbpExtendedPalette,
    KbpHeader,
    KbpStyleExtendedColors,
    parse_12bit_rgb,
    parse_hex24_rgb,
    rgb_to_hex24,
    sanitize_style_name,
    style_letter_to_index,
)


THEMES_SETTINGS_KEY = "project_themes_json"
DEFAULT_THEME_SETTINGS_KEY = "default_project_theme"


@dataclass
class StyleThemeEntry:
    letter: str
    name: str
    text_rgb: Tuple[int, int, int] = (255, 255, 255)
    outline_rgb: Tuple[int, int, int] = (0, 0, 0)
    wipe_rgb: Tuple[int, int, int] = (238, 119, 0)
    wipe_outline_rgb: Tuple[int, int, int] = (153, 68, 0)
    font_name: str = "Arial"
    font_size: int = 12
    font_style: str = "B"
    uppercase: str = "L"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "letter": self.letter,
            "name": self.name,
            "text": rgb_to_hex24(self.text_rgb),
            "outline": rgb_to_hex24(self.outline_rgb),
            "wipe": rgb_to_hex24(self.wipe_rgb),
            "wipe_outline": rgb_to_hex24(self.wipe_outline_rgb),
            "font_name": self.font_name,
            "font_size": int(self.font_size),
            "font_style": self.font_style,
            "uppercase": self.uppercase,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StyleThemeEntry":
        raw_letter = str(data.get("letter", "A")).strip().upper()[:1]
        letter = raw_letter if ("A" <= raw_letter <= "T") else "A"
        try:
            raw_size = int(data.get("font_size", 12))
        except (TypeError, ValueError):
            raw_size = 12
        return cls(
            letter=letter,
            name=sanitize_style_name(str(data.get("name", f"Style {letter}"))) or f"Style {letter}",
            text_rgb=parse_hex24_rgb(str(data.get("text", "#FFFFFF")), (255, 255, 255)),
            outline_rgb=parse_hex24_rgb(str(data.get("outline", "#000000")), (0, 0, 0)),
            wipe_rgb=parse_hex24_rgb(str(data.get("wipe", "#EE7700")), (238, 119, 0)),
            wipe_outline_rgb=parse_hex24_rgb(str(data.get("wipe_outline", "#994400")), (153, 68, 0)),
            font_name=sanitize_style_name(str(data.get("font_name", "Arial"))) or "Arial",
            font_size=max(6, min(96, raw_size)),
            font_style=str(data.get("font_style", "B")).strip().upper() or "B",
            uppercase="U" if str(data.get("uppercase", "L")).strip().upper() == "U" else "L",
        )


@dataclass
class ProjectTheme:
    name: str
    background_rgb: Tuple[int, int, int] = (0, 85, 85)
    styles: Dict[str, StyleThemeEntry] = field(default_factory=dict)
    extended_palette: bool = False
    builtin: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "background": rgb_to_hex24(self.background_rgb),
            "extended_palette": bool(self.extended_palette),
            "styles": [
                self.styles[lt].to_dict()
                for lt in sorted(self.styles.keys(), key=style_letter_to_index)
            ],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any], *, builtin: bool = False) -> "ProjectTheme":
        styles: Dict[str, StyleThemeEntry] = {}
        raw_styles = data.get("styles")
        if isinstance(raw_styles, list):
            for item in raw_styles:
                if isinstance(item, dict):
                    entry = StyleThemeEntry.from_dict(item)
                    styles[entry.letter] = entry
        elif isinstance(raw_styles, dict):
            for lt, item in raw_styles.items():
                if isinstance(item, dict):
                    merged = dict(item)
                    merged.setdefault("letter", lt)
                    entry = StyleThemeEntry.from_dict(merged)
                    styles[entry.letter] = entry
        return cls(
            name=sanitize_style_name(str(data.get("name", ""))) or "Untitled Theme",
            background_rgb=parse_hex24_rgb(str(data.get("background", "#005555")), (0, 85, 85)),
            styles=styles,
            extended_palette=bool(data.get("extended_palette", False)),
            builtin=builtin,
        )


def _c12(code: str) -> Tuple[int, int, int]:
    return parse_12bit_rgb(code)


BUILTIN_STANDARD_THEME = ProjectTheme(
    name="Standard Default",
    background_rgb=_c12("055"),
    extended_palette=False,
    builtin=True,
    styles={
        "A": StyleThemeEntry("A", "Default", _c12("FFF"), _c12("000"), _c12("E70"), _c12("940")),
        "B": StyleThemeEntry("B", "Male", _c12("CFF"), _c12("033"), _c12("0DD"), _c12("077")),
        "C": StyleThemeEntry("C", "Female", _c12("FCF"), _c12("303"), _c12("F3F"), _c12("818")),
        "D": StyleThemeEntry("D", "Other", _c12("940"), _c12("077"), _c12("818"), _c12("FFF")),
    },
)

BUILTIN_DUET_THEME = ProjectTheme(
    name="Duet Default",
    background_rgb=_c12("000"),
    extended_palette=False,
    builtin=True,
    styles={
        "A": StyleThemeEntry("A", "Singer 1", _c12("FCC"), _c12("000"), _c12("F33"), _c12("611")),
        "B": StyleThemeEntry("B", "Singer 2", _c12("CEF"), _c12("000"), _c12("38F"), _c12("137")),
        "C": StyleThemeEntry("C", "Together", _c12("ECF"), _c12("000"), _c12("B4F"), _c12("417")),
        "D": StyleThemeEntry("D", "Label", _c12("FFF"), _c12("000"), _c12("FC0"), _c12("000")),
    },
)

BUILTIN_MIDNIGHT_NEON_THEME = ProjectTheme(
    name="Midnight Neon",
    background_rgb=_c12("013"),
    extended_palette=False,
    builtin=True,
    styles={
        "A": StyleThemeEntry("A", "Default", _c12("FFF"), _c12("000"), _c12("0EF"), _c12("047")),
        "B": StyleThemeEntry("B", "Male", _c12("CEF"), _c12("000"), _c12("39F"), _c12("137")),
        "C": StyleThemeEntry("C", "Female", _c12("FDE"), _c12("000"), _c12("F3A"), _c12("714")),
        "D": StyleThemeEntry("D", "Other", _c12("FFD"), _c12("000"), _c12("FC0"), _c12("750")),
    },
)

BUILTIN_SUNSET_STAGE_THEME = ProjectTheme(
    name="Sunset Stage",
    background_rgb=_c12("202"),
    extended_palette=False,
    builtin=True,
    styles={
        "A": StyleThemeEntry("A", "Default", _c12("FFE"), _c12("000"), _c12("F72"), _c12("720")),
        "B": StyleThemeEntry("B", "Male", _c12("FEE"), _c12("000"), _c12("F35"), _c12("702")),
        "C": StyleThemeEntry("C", "Female", _c12("FEF"), _c12("000"), _c12("E4F"), _c12("617")),
        "D": StyleThemeEntry("D", "Other", _c12("FFC"), _c12("000"), _c12("FD0"), _c12("750")),
    },
)

BUILTIN_EMERALD_LOUNGE_THEME = ProjectTheme(
    name="Emerald Lounge",
    background_rgb=_c12("021"),
    extended_palette=False,
    builtin=True,
    styles={
        "A": StyleThemeEntry("A", "Default", _c12("FFF"), _c12("000"), _c12("2E7"), _c12("052")),
        "B": StyleThemeEntry("B", "Male", _c12("CFF"), _c12("000"), _c12("0CD"), _c12("056")),
        "C": StyleThemeEntry("C", "Female", _c12("FFE"), _c12("000"), _c12("FB3"), _c12("640")),
        "D": StyleThemeEntry("D", "Other", _c12("DFC"), _c12("000"), _c12("9E3"), _c12("360")),
    },
)

BUILTIN_CLASSIC_STAGE_BLUE_THEME = ProjectTheme(
    name="Classic Stage Blue",
    background_rgb=_c12("015"),
    extended_palette=False,
    builtin=True,
    styles={
        "A": StyleThemeEntry("A", "Default", _c12("FFF"), _c12("000"), _c12("FE0"), _c12("750")),
        "B": StyleThemeEntry("B", "Male", _c12("CEF"), _c12("000"), _c12("4CF"), _c12("147")),
        "C": StyleThemeEntry("C", "Female", _c12("FDE"), _c12("000"), _c12("F6B"), _c12("714")),
        "D": StyleThemeEntry("D", "Other", _c12("DDD"), _c12("000"), _c12("5F9"), _c12("163")),
    },
)

BUILTIN_THEMES: Tuple[ProjectTheme, ...] = (
    BUILTIN_STANDARD_THEME,
    BUILTIN_DUET_THEME,
    BUILTIN_MIDNIGHT_NEON_THEME,
    BUILTIN_SUNSET_STAGE_THEME,
    BUILTIN_EMERALD_LOUNGE_THEME,
    BUILTIN_CLASSIC_STAGE_BLUE_THEME,
)


def theme_from_header(name: str, header: KbpHeader) -> ProjectTheme:
    """Capture the current header's background, extended mode, style names, fonts, and colors as a `ProjectTheme`."""
    styles: Dict[str, StyleThemeEntry] = {}
    for st in sorted(header.styles.values(), key=lambda s: s.index):
        lt = st.letter
        t_rgb, o_rgb, w_rgb, wo_rgb = header.effective_style_colors(lt)
        styles[lt] = StyleThemeEntry(
            letter=lt,
            name=st.name,
            text_rgb=t_rgb,
            outline_rgb=o_rgb,
            wipe_rgb=w_rgb,
            wipe_outline_rgb=wo_rgb,
            font_name=st.font_name,
            font_size=st.font_size,
            font_style=st.font_style,
            uppercase=st.uppercase,
        )
    return ProjectTheme(
        name=sanitize_style_name(name) or "Custom Theme",
        background_rgb=header.effective_background_rgb(),
        styles=styles,
        extended_palette=bool(header.extended_palette.enabled),
        builtin=False,
    )


def apply_theme_to_header(header: KbpHeader, theme: ProjectTheme) -> None:
    """Apply a `ProjectTheme` (names, fonts, colors, background, extended mode) onto `header`."""
    style_rgbs: Dict[
        str,
        Tuple[Tuple[int, int, int], Tuple[int, int, int], Tuple[int, int, int], Tuple[int, int, int]],
    ] = {}
    for lt in sorted(theme.styles.keys(), key=style_letter_to_index):
        entry = theme.styles[lt]
        header.set_style_name(lt, entry.name, create_if_missing=True)
        st = header.styles.get(lt)
        if st is not None:
            cleaned_font = sanitize_style_name(entry.font_name)
            if cleaned_font:
                st.font_name = cleaned_font
            st.font_size = max(6, min(96, int(entry.font_size)))
            fs_up = str(entry.font_style).strip().upper()
            if "B" in fs_up and "I" in fs_up:
                st.font_style = "BI"
            elif "B" in fs_up:
                st.font_style = "B"
            elif "I" in fs_up:
                st.font_style = "I"
            else:
                st.font_style = "R"
            st.uppercase = "U" if str(entry.uppercase).strip().upper() == "U" else "L"
        style_rgbs[lt] = (entry.text_rgb, entry.outline_rgb, entry.wipe_rgb, entry.wipe_outline_rgb)

    if theme.extended_palette:
        header.extended_palette = KbpExtendedPalette(
            enabled=True,
            background_rgb=theme.background_rgb,
            styles={
                lt: KbpStyleExtendedColors(
                    text_rgb=entry.text_rgb,
                    outline_rgb=entry.outline_rgb,
                    wipe_rgb=entry.wipe_rgb,
                    wipe_outline_rgb=entry.wipe_outline_rgb,
                )
                for lt, entry in theme.styles.items()
            },
        )
    else:
        header.extended_palette = KbpExtendedPalette(enabled=False)

    header.rebuild_kbs_palette_and_raw_lines(
        bg_rgb=theme.background_rgb,
        style_rgbs=style_rgbs,
    )


class ThemeStore:
    """Persists user-saved karaoke style/color themes and the default theme selection in `QSettings`."""

    def __init__(self, settings: Optional[QSettings] = None) -> None:
        self._settings = settings if settings is not None else QSettings(APP_SETTINGS_ORG, APP_SETTINGS_APP)

    def _load_custom_themes(self) -> List[ProjectTheme]:
        raw = str(self._settings.value(THEMES_SETTINGS_KEY, "[]") or "[]")
        try:
            parsed = json.loads(raw)
        except Exception:
            return []
        if not isinstance(parsed, list):
            return []
        out: List[ProjectTheme] = []
        builtin_names = {t.name.lower() for t in BUILTIN_THEMES}
        for item in parsed:
            if not isinstance(item, dict):
                continue
            try:
                theme = ProjectTheme.from_dict(item, builtin=False)
            except (TypeError, ValueError, KeyError):
                continue
            if theme.name and theme.name.lower() not in builtin_names:
                out.append(theme)
        return out

    def _save_custom_themes(self, themes: List[ProjectTheme]) -> None:
        payload = [t.to_dict() for t in themes if not t.builtin]
        self._settings.setValue(THEMES_SETTINGS_KEY, json.dumps(payload))
        self._settings.sync()

    def list_themes(self) -> List[ProjectTheme]:
        return [*(deepcopy(t) for t in BUILTIN_THEMES), *self._load_custom_themes()]

    def get_theme(self, name: str) -> Optional[ProjectTheme]:
        target = (name or "").strip().lower()
        if not target:
            return None
        for t in self.list_themes():
            if t.name.strip().lower() == target:
                return t
        return None

    def save_theme(self, theme: ProjectTheme) -> None:
        clean_name = sanitize_style_name(theme.name)
        if not clean_name:
            raise ValueError("Theme name cannot be empty.")
        if clean_name.lower() in {b.name.lower() for b in BUILTIN_THEMES}:
            raise ValueError(f"'{clean_name}' is a reserved built-in theme name.")
        existing = self._load_custom_themes()
        updated = ProjectTheme(
            name=clean_name,
            background_rgb=theme.background_rgb,
            styles=dict(theme.styles),
            extended_palette=bool(theme.extended_palette),
            builtin=False,
        )
        replaced = False
        for i, cur in enumerate(existing):
            if cur.name.strip().lower() == clean_name.lower():
                existing[i] = updated
                replaced = True
                break
        if not replaced:
            existing.append(updated)
        self._save_custom_themes(existing)

    def delete_theme(self, name: str) -> bool:
        target = (name or "").strip().lower()
        if not target or target in {b.name.lower() for b in BUILTIN_THEMES}:
            return False
        existing = self._load_custom_themes()
        filtered = [t for t in existing if t.name.strip().lower() != target]
        if len(filtered) == len(existing):
            return False
        self._save_custom_themes(filtered)
        if self.default_theme_name().strip().lower() == target:
            self.set_default_theme("")
        return True

    def default_theme_name(self) -> str:
        return str(self._settings.value(DEFAULT_THEME_SETTINGS_KEY, "", type=str) or "").strip()

    def set_default_theme(self, name: str) -> None:
        clean = (name or "").strip()
        self._settings.setValue(DEFAULT_THEME_SETTINGS_KEY, clean)
        self._settings.sync()

    def get_default_theme(self) -> Optional[ProjectTheme]:
        name = self.default_theme_name()
        if not name:
            return None
        return self.get_theme(name)
