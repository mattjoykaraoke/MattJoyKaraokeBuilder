"""Headless CLI entrypoint for MJKB exports (ASS conversion & FFmpeg video rendering).

Used by companion automation (such as MJKCS) so MJKB remains the single source of truth
for `.kbp`/`.mjkp` -> `.ass` conversion (including 24-bit extended palette and native
outline wipe baking) and FFmpeg video rendering.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from .ass_export import (
    OVERFLOW_NO_WRAP,
    AssExportOptions,
    convert_kbp_file_to_ass,
)
from .video_export import (
    find_ffmpeg_exe,
    inspect_ass_video_metadata,
    render_karaoke_video,
)


def _cmd_export_ass(args: argparse.Namespace) -> int:
    src = Path(args.input)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    outline_wipe: Optional[bool] = None
    if args.outline_wipe:
        outline_wipe = True
    elif args.no_outline_wipe:
        outline_wipe = False

    opts = AssExportOptions(
        target_x=int(args.target_x),
        target_y=int(args.target_y),
        fade_in=int(args.fade_in),
        fade_out=int(args.fade_out),
        overflow=str(args.overflow or OVERFLOW_NO_WRAP),
        outline_wipe=outline_wipe,
    )

    preserve_from_ass: Optional[Path] = None
    persist_mjkp: Optional[Path] = None
    if args.preserve_from:
        cand = Path(args.preserve_from)
        if cand.is_file():
            preserve_from_ass = cand
    elif args.preserve_styling and out.is_file():
        preserve_from_ass = out

    if args.preserve_from or args.preserve_styling:
        sibling_mjkp = src if src.suffix.lower() == ".mjkp" else src.with_suffix(".mjkp")
        if sibling_mjkp.is_file():
            persist_mjkp = sibling_mjkp

    saved = convert_kbp_file_to_ass(
        src,
        out,
        opts,
        preserve_from_ass=preserve_from_ass,
        backup_existing=bool(args.backup),
        chromalyric_exe=args.chromalyric or None,
        persist_snapshot_mjkp=persist_mjkp,
    )
    if args.json:
        print(json.dumps({"ok": True, "output": str(saved)}), flush=True)
    else:
        print(str(saved), flush=True)
    return 0


def _cmd_render_video(args: argparse.Namespace) -> int:
    ass_path = Path(args.ass)
    audio_path = Path(args.audio)
    out_path = Path(args.out)

    ffmpeg_exe = find_ffmpeg_exe(args.ffmpeg or "")
    if ffmpeg_exe is None:
        raise FileNotFoundError(
            "FFmpeg executable not found. Pass --ffmpeg <path> or ensure ffmpeg is on PATH."
        )

    detected_bg, detected_trans, _rx, _ry = inspect_ass_video_metadata(ass_path)
    bg_color = (args.bg_color or "").strip() or detected_bg or "#000000"
    if args.transparent:
        transparent = True
    elif args.opaque:
        transparent = False
    else:
        transparent = detected_trans

    bg_image = Path(args.bg_image) if args.bg_image else None

    def _on_progress(line: str) -> None:
        print(line, flush=True)

    saved = render_karaoke_video(
        ffmpeg_exe,
        ass_path,
        audio_path,
        out_path,
        bg_color,
        transparent=transparent,
        bg_image_path=bg_image,
        progress_cb=_on_progress,
    )
    print(f"RENDER_DONE: {saved}", flush=True)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kbp_editor.cli", description="Matt Joy Karaoke Builder headless CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ass = sub.add_parser("export-ass", help="Convert a .kbp or synced .mjkp file to .ass")
    p_ass.add_argument("input", help="Path to source .kbp or synced .mjkp file")
    p_ass.add_argument("--out", required=True, help="Output .ass file path")
    p_ass.add_argument("--target-x", type=int, default=1920)
    p_ass.add_argument("--target-y", type=int, default=1080)
    p_ass.add_argument("--fade-in", type=int, default=0)
    p_ass.add_argument("--fade-out", type=int, default=0)
    p_ass.add_argument("--overflow", default=OVERFLOW_NO_WRAP)
    ow_grp = p_ass.add_mutually_exclusive_group()
    ow_grp.add_argument("--outline-wipe", action="store_true", default=False)
    ow_grp.add_argument("--no-outline-wipe", action="store_true", default=False)
    p_ass.add_argument(
        "--preserve-styling",
        action="store_true",
        default=False,
        help="Preserve ChromaLyric styling from existing --out .ass (or stored .mjkp snapshot)",
    )
    p_ass.add_argument(
        "--preserve-from",
        default="",
        help="Explicit .ass file to pull ChromaLyric styling from",
    )
    p_ass.add_argument(
        "--backup",
        action="store_true",
        default=False,
        help="Save <out>.bak before overwriting an existing .ass file",
    )
    p_ass.add_argument(
        "--chromalyric",
        default="",
        help="Optional path to ChromaLyric.exe for rebaking 3D shadows and outline wipe",
    )
    p_ass.add_argument("--json", action="store_true", default=False)
    p_ass.set_defaults(func=_cmd_export_ass)

    p_vid = sub.add_parser("render-video", help="Render an .ass + audio track to .mp4/.mov via FFmpeg")
    p_vid.add_argument("--ass", required=True, help="Path to input .ass subtitle file")
    p_vid.add_argument("--audio", required=True, help="Path to input audio file")
    p_vid.add_argument("--out", required=True, help="Path to output .mp4 or .mov file")
    p_vid.add_argument("--bg-color", default="", help="Hex background color (auto-detected from .ass if omitted)")
    tr_grp = p_vid.add_mutually_exclusive_group()
    tr_grp.add_argument("--transparent", action="store_true", default=False)
    tr_grp.add_argument("--opaque", action="store_true", default=False)
    p_vid.add_argument("--bg-image", default="", help="Optional background image path")
    p_vid.add_argument("--ffmpeg", default="", help="Optional path to ffmpeg.exe or its bin directory")
    p_vid.set_defaults(func=_cmd_render_video)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if sys.stderr is not None and hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
