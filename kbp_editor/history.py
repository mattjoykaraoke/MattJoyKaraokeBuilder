from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import List, Optional

from .model import KbpHeader, KbpProject


@dataclass
class HistoryEntry:
    label: str
    snapshot: KbpProject
    coalesce_key: Optional[str] = None


def _snapshot_project(project: KbpProject) -> KbpProject:
    """Deep-copy a project without transient file-metadata so Undo/Redo never rewinds source_path."""
    snap = deepcopy(project)
    snap.source_path = None
    snap.load_issues = []
    snap.normalized_underscore_count = 0
    return snap


class HistoryManager:
    """Bounded snapshot-based Undo/Redo stack for KbpProject."""

    def __init__(self, initial: Optional[KbpProject] = None, max_entries: int = 150) -> None:
        self._stack: List[HistoryEntry] = []
        self._index: int = -1
        self._saved_index: int = -1
        self._max_entries: int = max(1, int(max_entries))
        self._coalesce_open: bool = False
        if initial is not None:
            self.reset(initial)

    def reset(self, project: KbpProject, label: str = "Load Project") -> None:
        self._stack = [HistoryEntry(label=label, snapshot=_snapshot_project(project))]
        self._index = 0
        self._saved_index = 0
        self._coalesce_open = False

    def can_coalesce(self, coalesce_key: Optional[str]) -> bool:
        return (
            self._coalesce_open
            and coalesce_key is not None
            and self._index > 0
            and self._index != self._saved_index
            and self._index == len(self._stack) - 1
            and self._stack[self._index].coalesce_key == coalesce_key
        )

    def push(self, label: str, project: KbpProject, *, coalesce_key: Optional[str] = None) -> None:
        if self.can_coalesce(coalesce_key):
            self._stack[self._index] = HistoryEntry(
                label=label,
                snapshot=_snapshot_project(project),
                coalesce_key=coalesce_key,
            )
            return
        # Discard any redo branch
        if self._index < len(self._stack) - 1:
            self._stack = self._stack[: self._index + 1]
            if self._saved_index > self._index:
                self._saved_index = -1
        self._stack.append(
            HistoryEntry(label=label, snapshot=_snapshot_project(project), coalesce_key=coalesce_key)
        )
        if len(self._stack) > self._max_entries:
            overflow = len(self._stack) - self._max_entries
            del self._stack[:overflow]
            if self._saved_index >= 0:
                self._saved_index -= overflow
                if self._saved_index < 0:
                    self._saved_index = -1
        self._index = len(self._stack) - 1
        self._coalesce_open = coalesce_key is not None

    @property
    def can_undo(self) -> bool:
        return self._index > 0

    @property
    def can_redo(self) -> bool:
        return 0 <= self._index < len(self._stack) - 1

    @property
    def undo_label(self) -> str:
        return self._stack[self._index].label if self.can_undo else ""

    @property
    def redo_label(self) -> str:
        return self._stack[self._index + 1].label if self.can_redo else ""

    @property
    def is_dirty(self) -> bool:
        return self._index != self._saved_index

    @property
    def count(self) -> int:
        return len(self._stack)

    @property
    def current_index(self) -> int:
        return self._index

    def mark_saved(self) -> None:
        self._saved_index = self._index
        self._coalesce_open = False

    def mark_dirty(self) -> None:
        self._saved_index = -1

    def update_current_header(self, header: KbpHeader) -> None:
        """Update the current snapshot's header in place without altering undo index or dirty state."""
        if 0 <= self._index < len(self._stack):
            self._stack[self._index].snapshot.header = deepcopy(header)

    def undo(self) -> Optional[KbpProject]:
        if not self.can_undo:
            return None
        self._index -= 1
        self._coalesce_open = False
        return deepcopy(self._stack[self._index].snapshot)

    def redo(self) -> Optional[KbpProject]:
        if not self.can_redo:
            return None
        self._index += 1
        self._coalesce_open = False
        return deepcopy(self._stack[self._index].snapshot)

    def history_labels(self) -> List[str]:
        return [entry.label for entry in self._stack]
