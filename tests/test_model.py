from __future__ import annotations

from pathlib import Path
import pytest

from kbp_editor.history import HistoryManager
from kbp_editor.model import KbpProject, Line, Page, Syllable, KbpHeader


REAL_KBP = Path(
    r"C:\Users\Mattm\Desktop\Karaoke\Songs\xIn Progress\8) Angels and Airwaves - True Love\Karaoke Builder Files\Angels and Airwaves - True Love.kbp"
)


def _sample_project() -> KbpProject:
    header = KbpHeader.parse([
        "-----------------------------",
        "KARAOKE BUILDER STUDIO",
        "HEADERV2",
        "'Palette Colours (0-15)",
        "  055,FFF,000,E70,940",
        "  Style00,Default,1,2,3,4",
        "    Arial,12,B,0",
        "    2,2,2,2,0,0,0,L",
        "  StyleEnd",
        "'Margins : L,R,T,Line Spacing",
        "  2,2,7,12",
    ])
    p1 = Page(lines=[
        Line("C", "A", 975, 1350, syllables=[
            Syllable("➣➣➣", 1000, 1135),
            Syllable("Hel", 1136, 1200),
            Syllable("lo", 1201, 1300),
        ]),
        Line("C", "A", 975, 1650, syllables=[
            Syllable("➣➣➣", 1360, 1495),
            Syllable("world", 1496, 1600),
        ]),
    ])
    # Page 2 immediately follows Page 1 (no instrumental gap) even though it has ➣➣➣
    p2 = Page(lines=[
        Line("C", "A", 1400, 1950, syllables=[
            Syllable("➣➣➣", 1700, 1835),
            Syllable("fast", 1836, 1900),
        ]),
    ])
    # Page 3 comes after a long instrumental gap (1900 -> 3000 = 1100 cs >= 300)
    p3 = Page(lines=[
        Line("C", "A", 2700, 3350, syllables=[
            Syllable("➣➣➣", 3000, 3135),
            Syllable("again", 3136, 3300),
        ]),
    ])
    return KbpProject(header=header, pages=[p1, p2, p3])


def test_unlimited_undo_redo_and_dirty_tracking():
    proj = _sample_project()
    hist = HistoryManager(proj)
    assert not hist.can_undo
    assert not hist.can_redo
    assert not hist.is_dirty

    for step in range(1, 26):
        proj.shift_all(10)
        hist.push(f"Shift #{step}", proj)

    assert hist.count == 26
    assert hist.is_dirty
    assert proj.pages[0].lines[0].syllables[0].start == 1000 + 250

    for _ in range(25):
        proj = hist.undo()
    assert proj is not None
    assert proj.pages[0].lines[0].syllables[0].start == 1000
    assert not hist.can_undo
    assert not hist.is_dirty
    assert hist.can_redo

    proj = hist.redo()
    assert proj is not None
    assert proj.pages[0].lines[0].syllables[0].start == 1010


def test_reset_and_optimize_windows_rules():
    proj = _sample_project()

    # Reset to default: 300 cs lead-in, 50 cs clear hold
    proj.reset_windows()
    assert proj.pages[0].lines[0].display_start == 700
    assert proj.pages[0].lines[0].display_end == 1350
    assert proj.pages[2].lines[0].display_start == 2700

    # Optimize windows: shrinks Page 0 (first page) and Page 2 (gap 1100 >= 300),
    # leaves Page 1 (gap 100 < 300) at default 300 cs lead-in (Row 0 cleared at 1350 < 1400),
    # and never shrinks mid-page ➣➣➣
    opt_indices = proj.optimize_windows(optimized_lead_in_cs=25, gap_threshold_cs=300)
    assert opt_indices == [0, 2]
    assert proj.pages[0].lines[0].display_start == 975
    assert proj.pages[0].lines[1].display_start == 975  # mid-page ➣➣➣ stays aligned with page
    assert proj.pages[1].lines[0].display_start == 1400  # Row 0 of Page 0 cleared at 1350, so full 300 cs lead-in
    assert proj.pages[2].lines[0].display_start == 2975  # 3000 - 25 (instrumental gap)


def test_syllable_split_join_delete():
    proj = _sample_project()
    line = proj.pages[0].lines[0]
    assert len(line.syllables) == 3
    assert line.split_syllable(1, at_cs=1168)
    assert len(line.syllables) == 4
    assert line.syllables[1].end == 1168
    assert line.syllables[2].start == 1168
    assert line.join_syllables(1)
    assert len(line.syllables) == 3
    assert line.delete_syllable(0)
    assert len(line.syllables) == 2


def test_snap_to_adjacent_lyrics_and_split_join_lines():
    proj = _sample_project()
    # Add a gap around syllable 1 ("Hel": 1136..1200) -> shrink it to 1150..1185
    syl = proj.pages[0].lines[0].syllables[1]
    syl.start, syl.end = 1150, 1185
    assert proj.snap_syllable_start(0, 0, 1)
    assert syl.start == 1135  # previous syllable's end
    assert proj.snap_syllable_end(0, 0, 1)
    assert syl.end == 1201    # next syllable's start

    # Split Line 0 at syllable 1 -> now Page 0 has 3 lines
    assert proj.split_line(0, 0, 1)
    assert len(proj.pages[0].lines) == 3
    assert len(proj.pages[0].lines[0].syllables) == 1
    assert len(proj.pages[0].lines[1].syllables) == 2

    # Join Line 0 and Line 1 back together -> back to 2 lines
    assert proj.join_lines(0, 0)
    assert len(proj.pages[0].lines) == 2
    assert len(proj.pages[0].lines[0].syllables) == 3
    proj.reset_windows()
    assert proj.pages[0].lines[0].display_start <= proj.pages[0].lines[0].first_syl_start


@pytest.mark.skipif(not REAL_KBP.exists(), reason="Real KBP test file not present")
def test_real_true_love_kbp_roundtrip_and_optimize(tmp_path):
    orig_bytes = REAL_KBP.read_bytes()
    proj = KbpProject.load(REAL_KBP)
    assert len(proj.pages) == 9
    assert proj.header.title == "True Love"
    assert "A" in proj.header.styles and "B" in proj.header.styles

    # Round-trip save must match original bytes verbatim (CRLF + padding)
    out = tmp_path / "roundtrip.kbp"
    proj.save(out)
    assert out.read_bytes() == orig_bytes

    # Verify Optimized Windows detects the exact 4 instrumental-gap ➣➣➣ pages (Pages 1, 2, 4, 6 -> indices 0, 1, 3, 5)
    opt_pages = proj.optimize_windows(optimized_lead_in_cs=25, gap_threshold_cs=300)
    assert opt_pages == [0, 1, 3, 5]
    # Page 7 (index 6) starts with ➣➣➣ right after Page 6 (no gap) so it must NOT be shrunk
    assert proj.pages[6].lines[0].display_start == proj.pages[6].first_syl_start - 300


def test_insert_and_multi_delete_syllables():
    proj = _sample_project()
    line = proj.pages[0].lines[0]
    assert len(line.syllables) == 3

    # Insert two syllables ("new ", "word") at end of line
    assert line.insert_syllables(len(line.syllables), ["new ", "word"], duration_cs=25)
    assert len(line.syllables) == 5
    assert line.syllables[2].text.endswith(" ")
    assert line.syllables[3].text == "new "
    assert line.syllables[3].start == 1300
    assert line.syllables[4].text == "word"
    assert line.syllables[4].end == 1350

    # Delete multiple syllables at once
    assert line.delete_syllables([3, 4])
    assert len(line.syllables) == 3


def test_duplicate_line_and_page_preserves_original_style():
    proj = _sample_project()
    # Duplicating an [A] line keeps Style [A] right below it
    dup_l = proj.duplicate_line(0, 0)
    assert dup_l is not None
    assert dup_l.style == "A"
    assert len(proj.pages[0].lines) == 3

    # Explicit target_style override still works when requested
    dup_b = proj.duplicate_line(0, 0, target_style="B")
    assert dup_b is not None
    assert dup_b.style == "B"

    # Duplicating a fixed-text line preserves lowercase fixed style
    dup_b.set_fixed(True)
    dup_fixed = proj.duplicate_line(0, 1)
    assert dup_fixed is not None
    assert dup_fixed.style == "b"
    assert dup_fixed.is_fixed

    # Duplicating a page without target_style preserves original styles
    dup_p = proj.duplicate_page(page_number=2, in_place=True)
    assert [ln.style for ln in dup_p.lines] == [ln.style for ln in proj.pages[1].lines]

    # Explicit target_style override still works on duplicate_page
    style_b = proj.pick_duplicate_style(proj.pages[1].lines)
    assert style_b == "B"
    new_p = proj.duplicate_page(page_number=2, target_style=style_b)
    assert all(ln.style == "B" for ln in new_p.lines)

    # Duplicating the new [B] page picks [C], and a [C] page picks [D]
    style_c = proj.pick_duplicate_style(new_p.lines)
    assert style_c == "C"
    new_p_c = proj.duplicate_page(page_number=3, target_style=style_c)
    assert proj.pick_duplicate_style(new_p_c.lines) == "D"

    # In-place page duplication keeps exact same timestamps for dragging
    src_start = proj.pages[0].first_syl_start
    in_place_p = proj.duplicate_page(page_number=1, target_style="B", in_place=True)
    assert in_place_p.first_syl_start == src_start


def test_line_and_page_crud():
    proj = _sample_project()
    # Add & delete line
    orig_lines = len(proj.pages[0].lines)
    added = proj.add_line(0, 0, ["new ", "line"], duration_cs=25, style="A")
    assert added is not None
    assert len(proj.pages[0].lines) == orig_lines + 1
    assert proj.delete_line(0, 1)
    assert len(proj.pages[0].lines) == orig_lines

    # Split & join page
    orig_pages = len(proj.pages)
    assert proj.split_page(0, 1)
    assert len(proj.pages) == orig_pages + 1
    assert len(proj.pages[0].lines) == 1
    assert len(proj.pages[1].lines) == 1
    assert proj.join_pages(0)
    assert len(proj.pages) == orig_pages
    assert len(proj.pages[0].lines) == 2

    # Add & delete page
    proj.add_page(0, [["fresh ", "page"]], duration_cs=30)
    assert len(proj.pages) == orig_pages + 1
    assert proj.delete_page(1)
    assert len(proj.pages) == orig_pages


def test_non_conforming_kbp_auto_repair_and_backup(tmp_path):
    broken_kbp = tmp_path / "broken.kbp"
    raw_content = "\r\n".join([
        "-----------------------------",
        "KARAOKE BUILDER STUDIO",
        "HEADERV2",
        "'Palette Colours (0-15)",
        "  055,FFF,000,E70,940",
        "  Style00,Default,1,2,3,4",
        "    Arial,12,B,0",
        "    2,2,2,2,0,0,0,L",
        "  StyleEnd",
        "-----------------------------",
        "PAGEV2",
        "C/A/-50/1200/0/0/0",
        "Neg/           -25/100/0",
        "Swap/          500/420/0",
        "ZeroEnd/       600/0/0",
        "BadNum/        abc/def/0",
        "",
        "C/A/1500/900/0/0/0",
        "InvWin/        1000/1100/0",
        "",
        "-----------------------------",
        "",
    ])
    broken_kbp.write_text(raw_content, encoding="utf-8")
    orig_bytes = broken_kbp.read_bytes()

    proj = KbpProject.load(broken_kbp)
    # Original file on disk must be untouched!
    assert broken_kbp.read_bytes() == orig_bytes
    assert len(proj.load_issues) >= 5

    l0 = proj.pages[0].lines[0]
    assert l0.display_start == 0  # clamped from -50
    assert l0.syllables[0].start == 0 and l0.syllables[0].end == 100  # clamped from -25
    assert l0.syllables[1].start == 420 and l0.syllables[1].end == 500  # swapped
    assert l0.syllables[2].start == 600 and l0.syllables[2].end > 600  # zero end fixed
    assert l0.syllables[3].start >= 0 and l0.syllables[3].end > l0.syllables[3].start  # malformed recovered

    l1 = proj.pages[0].lines[1]
    assert l1.display_end >= l1.display_start  # inverted display window fixed

    # Non-destructive backup creation (and collision safety)
    bak1 = KbpProject.create_backup(broken_kbp)
    assert bak1.name == "broken.kbp.bak"
    assert bak1.read_bytes() == orig_bytes
    bak2 = KbpProject.create_backup(broken_kbp)
    assert bak2.name == "broken.kbp.bak1"
    assert bak2.read_bytes() == orig_bytes


def test_prepend_glyphs_matches_mjkcs():
    proj = _sample_project()
    line = proj.pages[0].lines[0]
    # Syllable 1 is "Hel" starting at 1136
    assert line.prepend_glyph(1, "➣➣➣", 135)
    g1 = line.syllables[1]
    assert g1.text == "➣➣➣"
    assert g1.is_glyph is True
    assert g1.end == 1136
    assert g1.start == 1001  # 1136 - 135

    # Now prepend •• (68 cs) before syllable 0 (start 1000) -> 932..1000, pulls display_start if needed
    line.display_start = 980
    assert line.prepend_glyph(0, "••", 68)
    g2 = line.syllables[0]
    assert g2.text == "••"
    assert g2.is_glyph is True
    assert g2.end == 1000
    assert g2.start == 932
    assert line.display_start == 932


def test_edited_appended_glyph_preserves_optimized_windows():
    proj = _sample_project()
    # Replace the lead-in glyph character on Page 1 and Page 3 with custom user characters
    p0_glyph = proj.pages[0].lines[0].syllables[0]
    assert p0_glyph.is_glyph is True
    p0_glyph.text = ">>>"

    p2_glyph = proj.pages[2].lines[0].syllables[0]
    assert p2_glyph.is_glyph is True
    p2_glyph.text = "★"

    # Both pages must still be recognized as lead-in pages and optimized cleanly
    assert proj.pages[0].starts_with_marker() is True
    assert proj.pages[2].starts_with_marker() is True
    opt_indices = proj.optimize_windows(optimized_lead_in_cs=25, gap_threshold_cs=300)
    assert opt_indices == [0, 2]
    assert proj.pages[0].lines[0].display_start == 975
    assert proj.pages[2].lines[0].display_start == 2975


def test_insert_syllable_between_adjacent_and_short_neighbors():
    # Case 1: long prev (32 cs) + short next (16 cs) adjacent -> borrows proportionally, never squishes < 8 cs, no overlap
    ln = Line(
        "C", "A", 17600, 17900,
        syllables=[
            Syllable("light ", 17697, 17729),  # 32 cs
            Syllable("is ", 17729, 17745),     # 16 cs
            Syllable("the ", 17745, 17761),    # 16 cs
        ],
    )
    assert ln.insert_syllables(1, ["bright"], duration_cs=30)
    assert len(ln.syllables) == 4
    # Strictly non-overlapping and every syllable >= 8 cs
    for i, s in enumerate(ln.syllables):
        assert s.duration >= 8, f"Syllable {s.text} squished to {s.duration} cs"
        if i > 0:
            assert s.start >= ln.syllables[i - 1].end, "Inserted syllable overlapped neighbor!"
    # Longer neighbor ('light') absorbed more of the trim than short neighbor ('is')
    assert (17729 - ln.syllables[0].end) > (ln.syllables[2].start - 17729)

    # Case 2: two ultra-short 8 cs neighbors with a downstream gap -> ripples minimally and absorbs into gap
    ln2 = Line(
        "C", "A", 900, 1200,
        syllables=[
            Syllable("a ", 1000, 1008),    # 8 cs (at minimum)
            Syllable("b ", 1008, 1016),    # 8 cs (at minimum)
            Syllable("c", 1040, 1080),     # 24 cs gap before 'c'
        ],
    )
    assert ln2.insert_syllables(1, ["x"], duration_cs=30)
    assert len(ln2.syllables) == 4
    for i, s in enumerate(ln2.syllables):
        assert s.duration >= 8
        if i > 0:
            assert s.start >= ln2.syllables[i - 1].end
    # Downstream 'c' was completely untouched because the ripple was absorbed by the gap!
    assert ln2.syllables[3].start == 1040 and ln2.syllables[3].end == 1080


def test_nudge_syllable_border_sticky_and_non_sticky():
    # Syllables: "Hel" (100..150), "lo " (151..200) [touching within 2 cs], "world" (230..280) [gap 30 cs]
    ln = Line(
        "C", "A", 50, 330,
        syllables=[
            Syllable("Hel", 100, 150),
            Syllable("lo ", 151, 200),
            Syllable("world", 230, 280),
        ],
    )

    # 1. Sticky ON: nudging "lo " left border left by -5 cs pulls touching "Hel" end along with it
    assert ln.nudge_syllable_border(1, "left", -5, sticky=True)
    assert ln.syllables[1].start == 146
    assert ln.syllables[0].end == 146

    # 2. Sticky ON: nudging "lo " left border right by +3 cs pushes "Hel" end right along with it
    assert ln.nudge_syllable_border(1, "left", +3, sticky=True)
    assert ln.syllables[1].start == 149
    assert ln.syllables[0].end == 149

    # 3. Sticky ON, but "lo " and "world" have a 30 cs gap (> 2 cs) -> NOT sticky, moves independently
    assert ln.nudge_syllable_border(1, "right", +10, sticky=True)
    assert ln.syllables[1].end == 210
    assert ln.syllables[2].start == 230

    # 4. Sticky OFF: nudging "lo " left border right leaves "Hel" end untouched
    assert ln.nudge_syllable_border(1, "left", +5, sticky=False)
    assert ln.syllables[1].start == 154
    assert ln.syllables[0].end == 149

    # 5. Clamping: cannot cross neighbor or collapse duration below 1 cs
    assert ln.nudge_syllable_border(1, "left", -100, sticky=False)
    assert ln.syllables[1].start == 149  # clamped to prev.end
    assert not ln.nudge_syllable_border(1, "left", -1, sticky=False)  # already at limit

    # 6. Sticky clamping: cannot collapse neighbor below 1 cs duration
    assert ln.nudge_syllable_border(1, "left", -100, sticky=True)
    assert ln.syllables[1].start == 101
    assert ln.syllables[0].end == 101  # prev keeps >= 1 cs duration (100..101)
    assert not ln.nudge_syllable_border(1, "left", -1, sticky=True)


def test_nudge_syllable_border_closing_gap_direction_guard():
    # "Hel" (100..150), gap 5 cs, "lo " (155..200), gap 5 cs, "world" (205..250)
    ln = Line(
        "C", "A", 50, 300,
        syllables=[
            Syllable("Hel", 100, 150),
            Syllable("lo ", 155, 200),
            Syllable("world", 205, 250),
        ],
    )

    # Walk "lo " left border inward 1 cs at a time with Sticky ON.
    # At gap == 2 (152), 1 cs left nudge to 151 must NOT stretch "Hel" rightward to 151.
    for expected_start in (154, 153, 152, 151, 150):
        assert ln.nudge_syllable_border(1, "left", -1, sticky=True)
        assert ln.syllables[1].start == expected_start
        assert ln.syllables[0].end == 150

    # Once touching, nudging left further pushes "Hel" end leftward
    assert ln.nudge_syllable_border(1, "left", -1, sticky=True)
    assert ln.syllables[1].start == 149
    assert ln.syllables[0].end == 149

    # Walk "lo " right border inward 1 cs at a time with Sticky ON.
    # At gap == 2 (203), 1 cs right nudge to 204 must NOT stretch "world" leftward to 204.
    for expected_end in (201, 202, 203, 204, 205):
        assert ln.nudge_syllable_border(1, "right", +1, sticky=True)
        assert ln.syllables[1].end == expected_end
        assert ln.syllables[2].start == 205

    # Once touching, nudging right further pushes "world" start rightward
    assert ln.nudge_syllable_border(1, "right", +1, sticky=True)
    assert ln.syllables[1].end == 206
    assert ln.syllables[2].start == 206

    # Verify Sticky OFF clamps cleanly at gap 0 without modifying neighbor
    ln2 = Line(
        "C", "A", 50, 300,
        syllables=[
            Syllable("Hel", 100, 150),
            Syllable("lo ", 152, 200),
            Syllable("world", 202, 250),
        ],
    )
    assert ln2.nudge_syllable_border(1, "left", -1, sticky=False)
    assert ln2.syllables[1].start == 151 and ln2.syllables[0].end == 150
    assert ln2.nudge_syllable_border(1, "left", -1, sticky=False)
    assert ln2.syllables[1].start == 150 and ln2.syllables[0].end == 150
    assert not ln2.nudge_syllable_border(1, "left", -1, sticky=False)

    assert ln2.nudge_syllable_border(1, "right", +1, sticky=False)
    assert ln2.syllables[1].end == 201 and ln2.syllables[2].start == 202
    assert ln2.nudge_syllable_border(1, "right", +1, sticky=False)
    assert ln2.syllables[1].end == 202 and ln2.syllables[2].start == 202
    assert not ln2.nudge_syllable_border(1, "right", +1, sticky=False)

    # Verify already-touching within tolerance (gap 2) moving away still stretches neighbor
    ln3 = Line(
        "C", "A", 50, 300,
        syllables=[
            Syllable("Hel", 100, 150),
            Syllable("lo ", 152, 200),
            Syllable("world", 202, 250),
        ],
    )
    assert ln3.nudge_syllable_border(1, "left", +1, sticky=True)
    assert ln3.syllables[1].start == 153 and ln3.syllables[0].end == 153
    assert ln3.nudge_syllable_border(1, "right", -1, sticky=True)
    assert ln3.syllables[1].end == 199 and ln3.syllables[2].start == 199


def test_flush_one_cs_gaps_zero_drift():
    proj = _sample_project()
    # Record every original start timestamp across the project
    orig_starts = [
        [s.start for s in ln.syllables]
        for p in proj.pages
        for ln in p.lines
    ]
    # Add a deliberate 20 cs gap in Page 0 Line 0 between syl 1 and syl 2? Keep original first:
    # _sample_project has 1 cs gaps: 1135->1136, 1200->1201, 1495->1496, 1835->1836, 3135->3136 (5 total)
    flushed = proj.flush_one_cs_gaps()
    assert flushed == 5

    # Every start timestamp must be 100% untouched (zero drift!)
    new_starts = [
        [s.start for s in ln.syllables]
        for p in proj.pages
        for ln in p.lines
    ]
    assert new_starts == orig_starts

    # All 1 cs gaps are now 0 cs flush
    l0 = proj.pages[0].lines[0]
    assert l0.syllables[0].end == l0.syllables[1].start == 1136
    assert l0.syllables[1].end == l0.syllables[2].start == 1201

    # Idempotent: second call flushes 0
    assert proj.flush_one_cs_gaps() == 0

    # Larger gaps (>= 2 cs) are NOT touched
    l0.syllables[1].end = 1190
    assert proj.flush_one_cs_gaps() == 0
    assert l0.syllables[1].end == 1190


def test_header_set_audio_path_updates_existing_and_missing(tmp_path):
    # Case 1: Header with existing Audio line preserves prefix and updates round-trip
    hdr = KbpHeader.parse([
        "Title   My Song",
        "Artist  My Band",
        "Audio   C:\\missing\\old.mp3",
    ])
    hdr.set_audio_path(r"C:\music\fixed.flac")
    assert hdr.audio_path == r"C:\music\fixed.flac"
    assert "Audio   C:\\music\\fixed.flac" in hdr.raw_lines
    reparsed = KbpHeader.parse(hdr.raw_lines)
    assert reparsed.audio_path == r"C:\music\fixed.flac"

    # Case 2: Header without Audio line inserts one cleanly
    hdr2 = KbpHeader.parse(["Title   No Audio Yet", "Artist  Band"])
    hdr2.set_audio_path(r"C:\music\added.wav")
    assert hdr2.audio_path == r"C:\music\added.wav"
    assert KbpHeader.parse(hdr2.raw_lines).audio_path == r"C:\music\added.wav"


def test_cross_line_and_cross_page_adjacent_syllable_snapping():
    proj = _sample_project()
    # Snap first syllable of Page 0 Line 1 ("➣➣➣" at 1360..1495) back to last syllable of Page 0 Line 0 ("lo" ending at 1300)
    assert proj.snap_syllable_start(0, 1, 0)
    assert proj.pages[0].lines[1].syllables[0].start == 1300

    # Snap last syllable of Page 0 Line 1 ("world" at 1496..1600) forward to first syllable of Page 1 Line 0 ("➣➣➣" starting at 1700)
    assert proj.snap_syllable_end(0, 1, 1)
    assert proj.pages[0].lines[1].syllables[1].end == 1700


def test_bounded_history_manager_trims_oldest_snapshots():
    proj = _sample_project()
    hist = HistoryManager(proj, max_entries=5)
    assert hist.count == 1
    assert not hist.is_dirty

    for step in range(1, 8):
        proj.shift_all(10)
        hist.push(f"Step {step}", proj)

    assert hist.count == 5
    assert hist.is_dirty
    assert hist.history_labels() == ["Step 3", "Step 4", "Step 5", "Step 6", "Step 7"]
    hist.mark_saved()
    assert not hist.is_dirty

    # Push one more so saved index shifts down by 1 and remains valid
    proj.shift_all(10)
    hist.push("Step 8", proj)
    assert hist.count == 5
    assert hist.is_dirty
    undone = hist.undo()
    assert undone is not None
    assert not hist.is_dirty


def test_spacer_lines_do_not_poison_display_windows():
    """Blank 0/0 spacer lines (top, middle, or bottom) stay at 0–0 and do not corrupt optimize_windows."""
    header = KbpHeader.parse(["HEADERV2", "Status    1"])
    p1 = Page(
        lines=[
            Line("C", "A", 0, 0, syllables=[Syllable("", 0, 0)]),
            Line("C", "A", 0, 0, syllables=[Syllable("▅▅▅▅▅▅▅", 133, 338)]),
            Line("C", "A", 0, 0, syllables=[Syllable("Ro", 338, 362), Syllable("bin", 363, 400)]),
        ]
    )
    p2 = Page(
        lines=[
            Line("C", "A", 0, 0, syllables=[Syllable("", 0, 0)]),
            Line("C", "A", 0, 0, syllables=[Syllable("", 0, 0)]),
            Line("C", "A", 0, 0, syllables=[Syllable("➤", 1031, 1172), Syllable("Re", 1173, 1250)]),
        ]
    )
    p3 = Page(
        lines=[
            Line("C", "A", 0, 0, syllables=[Syllable("", 0, 0)]),
            Line("C", "A", 0, 0, syllables=[Syllable("▅▅▅▅▅▅▅", 1892, 2058)]),
            Line("C", "A", 0, 0, syllables=[Syllable("Ne", 2058, 2100), Syllable("ver", 2101, 2150)]),
        ]
    )
    proj = KbpProject(header=header, pages=[p1, p2, p3])

    assert p1.lines[0].is_spacer
    assert not p1.lines[1].is_spacer
    assert p1.first_syl_start == 133
    assert p2.first_syl_start == 1031
    assert p3.first_syl_start == 1892
    assert p1.lines[1].syllables[0].is_glyph
    assert p2.lines[2].syllables[0].is_glyph
    assert p1.starts_with_marker()
    assert p2.starts_with_marker()
    assert p3.starts_with_marker()

    opt = proj.optimize_windows(optimized_lead_in_cs=25, gap_threshold_cs=300)
    # Page 1 (first page), Page 2 (gap 1031 - 400 = 631 >= 300), Page 3 (gap 1892 - 1250 = 642 >= 300)
    assert opt == [0, 1, 2]

    # Blank spacer lines stay pinned at 0-0
    assert (p1.lines[0].display_start, p1.lines[0].display_end) == (0, 0)
    assert (p2.lines[0].display_start, p2.lines[0].display_end) == (0, 0)
    assert (p2.lines[1].display_start, p2.lines[1].display_end) == (0, 0)
    assert (p3.lines[0].display_start, p3.lines[0].display_end) == (0, 0)

    # Real lines get clean optimized lead-ins (never jumping back to 51 cs!)
    assert p1.lines[1].display_start == 108
    assert p2.lines[2].display_start == 1006
    assert p3.lines[1].display_start == 1867


def test_middle_spacer_between_duet_singers():
    """A blank spacer line in the middle between Singer A and Singer B stays at 0–0 without breaking row timing."""
    header = KbpHeader.parse(["HEADERV2", "Status    1"])
    p1 = Page(
        lines=[
            Line("C", "A", 0, 0, syllables=[Syllable("Top", 500, 700)]),
            Line("C", "A", 0, 0, syllables=[Syllable("", 0, 0)]),
            Line("C", "B", 0, 0, syllables=[Syllable("Bot", 750, 950)]),
        ]
    )
    proj = KbpProject(header=header, pages=[p1])
    proj.reset_windows()

    assert (p1.lines[1].display_start, p1.lines[1].display_end) == (0, 0)
    assert p1.lines[0].display_start == 200
    assert p1.lines[2].display_start == 200
    assert p1.lines[2].display_end == 1000


def test_fixed_text_lines_preserved_across_page_and_glyph_on_line_2():
    """Lowercase style lines are fixed text: no wipe, stay visible across the page, and don't hide a Line 2 glyph."""
    header = KbpHeader.parse(["HEADERV2", "Status    1"])
    p1 = Page(
        lines=[
            Line("C", "d", 1443, 2079, syllables=[Syllable("[John Dragonetti]", 1446, 1471)]),
            Line("C", "C", 1443, 1650, syllables=[Syllable("▅▅▅▅▅▅▅", 1446, 1546)]),
            Line("C", "A", 1443, 2429, syllables=[Syllable("You're ", 1546, 1700), Syllable("gone", 1701, 2364)]),
        ]
    )
    proj = KbpProject(header=header, pages=[p1])

    assert p1.lines[0].is_fixed
    assert not p1.lines[1].is_fixed
    assert not p1.lines[0].syllables[0].is_glyph
    assert p1.lines[1].syllables[0].is_glyph
    assert p1.first_timed_line_index == 1
    assert p1.starts_with_marker()

    opt = proj.optimize_windows(optimized_lead_in_cs=25, gap_threshold_cs=300)
    assert opt == [0]
    # Fixed header appears with the page (1446 - 25 = 1421) and stays visible until the page finishes (2364 + 50 = 2414)
    assert p1.lines[0].display_start == 1421
    assert p1.lines[0].display_end == 2414
    assert p1.lines[1].display_start == 1421

    # Toggle fixed text off/on
    p1.lines[0].set_fixed(False)
    assert p1.lines[0].style == "D"
    assert not p1.lines[0].is_fixed
    p1.lines[0].set_fixed(True)
    assert p1.lines[0].style == "d"
    assert p1.lines[0].is_fixed


def test_fixed_header_clears_before_next_page_preventing_overlap_and_zero_lead_in():
    """Back-to-back pages with fixed headers must clear Page 1's header before Page 2's lead-in starts."""
    header = KbpHeader.parse(["HEADERV2", "Status    1"])
    p1 = Page(
        lines=[
            Line("C", "d", 0, 0, syllables=[Syllable("[John]", 1446, 1471)]),
            Line("C", "C", 0, 0, syllables=[Syllable("▅▅▅▅▅▅▅", 1446, 1546)]),
            Line("C", "A", 0, 0, syllables=[Syllable("Line1", 1546, 1800)]),
            Line("C", "A", 0, 0, syllables=[Syllable("Line2", 2169, 2364)]),
        ]
    )
    p2 = Page(
        lines=[
            Line("C", "d", 0, 0, syllables=[Syllable("[John]", 2380, 2409)]),
            Line("C", "A", 0, 0, syllables=[Syllable("Everyone", 2407, 2600)]),
            Line("C", "A", 0, 0, syllables=[Syllable("Second", 2600, 2900)]),
        ]
    )
    proj = KbpProject(header=header, pages=[p1, p2])
    proj.optimize_windows(optimized_lead_in_cs=25, gap_threshold_cs=300)

    # Page 1's fixed header clears at 2106 (1 cs before Page 2's 300 cs lead-in at 2107)
    assert p1.lines[0].display_end == 2106
    # Page 2's fixed header appears at 2107 (ZERO overlap with Page 1's header!)
    assert p2.lines[0].display_start == 2107
    assert p1.lines[0].display_end < p2.lines[0].display_start
    # Page 2's first sung line gets a full 300 cs lead-in instead of popping in at 2407!
    assert p2.lines[1].display_start == 2107
    assert p2.lines[1].first_syl_start - p2.lines[1].display_start == 300


def test_universal_glyph_detection_ignores_mid_line_punctuation():
    """Only leading non-alphanumeric syllables (or KNOWN_GLYPHS) are auto-flagged as glyphs."""
    ln = Line(
        "C",
        "A",
        0,
        0,
        syllables=[
            Syllable("▶", 100, 200),
            Syllable("Hel", 201, 250),
            Syllable("...", 251, 280),
        ],
    )
    assert ln.syllables[0].is_glyph
    assert not ln.syllables[1].is_glyph
    assert not ln.syllables[2].is_glyph


def test_add_blank_line_creates_valid_spacer_at_top_or_middle():
    proj = _sample_project()
    # Insert blank spacer before Line 1 (index 0)
    spacer_top = proj.add_blank_line(0, 0)
    assert spacer_top is not None
    assert spacer_top.is_spacer
    assert (spacer_top.display_start, spacer_top.display_end) == (0, 0)
    assert proj.pages[0].lines[0] is spacer_top
    assert proj.pages[0].first_syl_start == 1000
    assert proj.pages[0].starts_with_marker()

    # Insert blank spacer in the middle (index 2)
    spacer_mid = proj.add_blank_line(0, 2)
    assert spacer_mid is not None
    assert spacer_mid.is_spacer
    proj.optimize_windows()
    assert (spacer_top.display_start, spacer_top.display_end) == (0, 0)
    assert (spacer_mid.display_start, spacer_mid.display_end) == (0, 0)
    assert proj.pages[0].lines[1].display_start == 975


def test_duet_zone_layout_anchors_singer2_bottom_and_places_c_in_free_zone(tmp_path):
    header = KbpHeader.parse([
        "HEADERV2",
        "'Margins : L,R,T,Line Spacing",
        "  2,2,7,12",
        "Status    1",
    ])
    pitch = 31  # 12 + 19

    # Page 1: [B] solo -> must STILL anchor at Row 4 (slot 3 = 3 * pitch), never Row 1!
    p1 = Page(lines=[
        Line("C", "B", 0, 0, syllables=[Syllable("Solo B1", 200, 350)]),
        Line("C", "B", 0, 0, syllables=[Syllable("Solo B2", 351, 500)]),
    ])
    # Page 2: [A] + [C] -> [A] in Top (slot 0), [C] in free Bottom Zone (slot 3)
    p2 = Page(lines=[
        Line("C", "A", 0, 0, syllables=[Syllable("A1", 900, 1050)]),
        Line("C", "C", 0, 0, syllables=[Syllable("Together", 1051, 1200)]),
    ])
    # Page 3: [B] + [C] -> [C] in free Top Zone (slot 0), [B] in Bottom Zone (slot 3)
    p3 = Page(lines=[
        Line("C", "B", 0, 0, syllables=[Syllable("B1", 1600, 1750)]),
        Line("C", "C", 0, 0, syllables=[Syllable("TogetherTop", 1600, 1750)]),
    ])
    # Page 4: Pure [C] chorus -> full screen starting at Row 1 (slots 0, 1)
    p4 = Page(lines=[
        Line("C", "C", 0, 0, syllables=[Syllable("Chorus1", 2200, 2350)]),
        Line("C", "C", 0, 0, syllables=[Syllable("Chorus2", 2351, 2500)]),
    ])

    proj = KbpProject(header=header, pages=[p1, p2, p3, p4])
    proj.apply_duet_layout(split_overflow_pages=True)

    assert proj.line_visual_y(0, proj.pages[0].lines[0]) == 3 * pitch
    assert proj.line_visual_y(1, proj.pages[0].lines[1]) == 4 * pitch

    assert proj.line_visual_y(0, proj.pages[1].lines[0]) == 0 * pitch
    assert proj.line_visual_y(1, proj.pages[1].lines[1]) == 3 * pitch

    assert proj.line_visual_y(0, proj.pages[2].lines[0]) == 3 * pitch
    assert proj.line_visual_y(1, proj.pages[2].lines[1]) == 0 * pitch

    assert proj.line_visual_y(0, proj.pages[3].lines[0]) == 0 * pitch
    assert proj.line_visual_y(1, proj.pages[3].lines[1]) == 1 * pitch

    # Roundtrip save/load auto-detects duet_mode from [B]'s Bottom-zone offset_y
    out = tmp_path / "duet_zones.kbp"
    proj.save(out)
    reloaded = KbpProject.load(out)
    assert reloaded.duet_mode is True
    assert reloaded.line_visual_y(0, reloaded.pages[0].lines[0]) == 3 * pitch


def test_duet_splits_6_singer1_lines_plus_overlapping_singer2_without_collision():
    """When Singer 1 sings 6 lines and Singer 2 sings 1 overlapping line, splits into 3+3 Top while Bottom sustains."""
    header = KbpHeader.parse(["HEADERV2", "Status    1"])
    a_lines = [
        Line("C", "A", 0, 0, syllables=[Syllable(f"A{i+1}", 1000 + i * 200, 1180 + i * 200)])
        for i in range(6)  # 1000..2180
    ]
    # Singer 2 sings 1 long overlapping line across the middle (1300..1900), spanning both 3-line [A] groups!
    b_line = Line("C", "B", 0, 0, syllables=[Syllable("HoldB", 1300, 1900)])
    proj = KbpProject(header=header, pages=[Page(lines=[*a_lines, b_line])])

    proj.apply_duet_layout(split_overflow_pages=True)
    assert len(proj.pages) == 2

    # Page 1 gets A1..A3 (Top) + HoldB (Bottom Row 4); Page 2 gets A4..A6 (Top)
    assert [ln.full_text for ln in proj.pages[0].lines] == ["A1", "A2", "A3", "HoldB"]
    assert [ln.full_text for ln in proj.pages[1].lines] == ["A4", "A5", "A6"]
    assert proj.line_duet_zone(3, proj.pages[0].lines[3]) == "bottom"

    # HoldB stays on Row 4 until 1950 while Page 2's A4..A6 roll into Rows 1..3 — zero vertical overlap!
    pitch = proj.header.margins[3] + 19
    for t in range(600, 2300, 10):
        ys = [
            ri * pitch + ln.offset_y
            for pg in proj.pages
            for ri, ln in enumerate(pg.lines)
            if ln.display_start <= t <= ln.display_end
        ]
        ys.sort()
        for y1, y2 in zip(ys, ys[1:]):
            assert y2 - y1 >= 19


def test_duet_call_and_response_pulls_response_start_to_match_call_instead_of_mid_line_pop_in():
    """If [A] sings on Page 1 (Top only) and [B] responds on Page 2 (Bottom), [B] appears WITH [A] at Page 1's start."""
    header = KbpHeader.parse(["HEADERV2", "Status    1"])
    p1 = Page(lines=[
        Line("C", "A", 0, 0, syllables=[Syllable("➣➣➣", 865, 1000), Syllable("Call1", 1001, 1300)]),
        Line("C", "A", 0, 0, syllables=[Syllable("Call2", 1301, 1600)]),
    ])
    p2 = Page(lines=[
        Line("C", "B", 0, 0, syllables=[Syllable("••", 1380, 1448), Syllable("Resp1", 1449, 1800)]),
    ])
    proj = KbpProject(header=header, pages=[p1, p2])
    proj.apply_duet_layout(split_overflow_pages=True)

    # Page 1 starts at 865 - 25 = 840 cs.
    # Because Page 1's Bottom Zone is empty and [B] responds during Call2, [B] is pulled back to 840 cs
    # (appearing right alongside [A], NOT popping in mid-line at 1080 cs or shrinking to 1355 cs!).
    assert proj.pages[0].lines[0].display_start == 840
    assert proj.pages[1].lines[0].display_start == 840


def test_move_line_within_and_across_pages_preserves_timestamps():
    """move_line shuffles lines within a page, crosses page boundaries, removes empty pages, and keeps timestamps."""
    header = KbpHeader.parse(["HEADERV2", "Status    1"])
    p1 = Page(lines=[
        Line("C", "A", 0, 0, syllables=[Syllable("L1", 100, 200)]),
        Line("C", "A", 0, 0, syllables=[Syllable("L2", 250, 350)]),
    ])
    p2 = Page(lines=[
        Line("C", "A", 0, 0, syllables=[Syllable("L3", 400, 500)]),
    ])
    proj = KbpProject(header=header, pages=[p1, p2])

    # Boundary no-ops
    assert proj.move_line(0, 0, -1) is None
    assert proj.move_line(1, 0, 1) is None

    # Duplicate P1 L1 (becomes P1 L2) then shuffle it down to P1 L3
    proj.duplicate_line(0, 0)
    assert [ln.full_text for ln in proj.pages[0].lines] == ["L1", "L1", "L2"]
    assert proj.move_line(0, 1, 1) == (0, 2)
    assert [ln.full_text for ln in proj.pages[0].lines] == ["L1", "L2", "L1"]
    assert proj.pages[0].lines[2].syllables[0].start == 100
    assert proj.pages[0].lines[2].syllables[0].end == 200

    # Cross down from bottom of P1 into top of P2
    assert proj.move_line(0, 2, 1) == (1, 0)
    assert [ln.full_text for ln in proj.pages[0].lines] == ["L1", "L2"]
    assert [ln.full_text for ln in proj.pages[1].lines] == ["L1", "L3"]

    # Cross up from top of P2 back to bottom of P1
    assert proj.move_line(1, 0, -1) == (0, 2)
    assert [ln.full_text for ln in proj.pages[0].lines] == ["L1", "L2", "L1"]
    assert [ln.full_text for ln in proj.pages[1].lines] == ["L3"]

    # Moving the sole line of P2 up into P1 removes the now-empty P2
    assert proj.move_line(1, 0, -1) == (0, 3)
    assert len(proj.pages) == 1
    assert [ln.full_text for ln in proj.pages[0].lines] == ["L1", "L2", "L1", "L3"]

    # Moving the sole line of a 1-line P1 down into P2 removes the now-empty P1 and shifts target page to 0
    proj2 = KbpProject(
        header=header,
        pages=[
            Page(lines=[Line("C", "A", 0, 0, syllables=[Syllable("Solo", 10, 20)])]),
            Page(lines=[Line("C", "A", 0, 0, syllables=[Syllable("Next", 30, 40)])]),
        ],
    )
    assert proj2.move_line(0, 0, 1) == (0, 0)
    assert len(proj2.pages) == 1
    assert [ln.full_text for ln in proj2.pages[0].lines] == ["Solo", "Next"]


def test_optimize_windows_gapless_under_10s_and_normal_over_10s():
    from kbp_editor.model import DEFAULT_GAP_THRESHOLD_CS

    assert DEFAULT_GAP_THRESHOLD_CS == 1000
    header = KbpHeader.parse(["HEADERV2", "Status    1"])

    # Page 0: starts with glyph (first page -> short 25 cs lead-in), ends syl at 4000 -> display_end 4050
    p0 = Page(lines=[
        Line("C", "A", 0, 0, syllables=[Syllable("➣➣➣", 1000, 1135), Syllable("Start", 1136, 1500)]),
        Line("C", "A", 0, 0, syllables=[Syllable("End", 3500, 4000)]),
    ])
    # Page 1: NO glyph, 4.5s gap (4450 - 4000 = 450 cs < 1000 cs).
    # Standard 300 cs lead-in would start at 4150 (leaving blank 4050..4150).
    # Gapless pulls all lines back to 4051 (prev_page.display_end + 1).
    p1 = Page(lines=[
        Line("C", "A", 0, 0, syllables=[Syllable("Mid1", 4450, 4700)]),
        Line("C", "A", 0, 0, syllables=[Syllable("Mid2", 4750, 5000)]),
    ])
    # Page 2: WITH glyph (••), 5.0s gap (5500 - 5000 = 500 cs < 1000 cs).
    # Must NOT shrink to 25 cs (5475); must pull gaplessly to p1.display_end + 1 = 5051.
    p2 = Page(lines=[
        Line("C", "A", 0, 0, syllables=[Syllable("••", 5500, 5568), Syllable("Cont1", 5569, 5800)]),
        Line("C", "A", 0, 0, syllables=[Syllable("Cont2", 5850, 6000)]),
    ])
    # Page 3: fast back-to-back (< 3s gap: 6200 - 6000 = 200 cs < 1000 cs).
    # Standard 300 cs lead-in (5900) is earlier than p2.display_end + 1 (6051),
    # so Row 0 clears p2 Line 0 at 5850 + 1 = 5851? Wait: 5900 > 5851 so 5900!
    p3 = Page(lines=[
        Line("C", "A", 0, 0, syllables=[Syllable("Fast", 6200, 6400)]),
    ])
    # Page 4: WITH glyph (➣➣➣), >= 10s gap (7600 - 6400 = 1200 cs >= 1000 cs).
    # Should keep the short 25 cs glyph intro (7575), leaving instrumental screen blank.
    p4 = Page(lines=[
        Line("C", "A", 0, 0, syllables=[Syllable("➣➣➣", 7600, 7735), Syllable("Solo", 7736, 8000)]),
    ])
    # Page 5: NO glyph, >= 10s gap (9200 - 8000 = 1200 cs >= 1000 cs).
    # Should keep standard 300 cs lead-in (8900), NOT pull back to 8051.
    p5 = Page(lines=[
        Line("C", "A", 0, 0, syllables=[Syllable("Late", 9200, 9500)]),
    ])

    proj = KbpProject(header=header, pages=[p0, p1, p2, p3, p4, p5])

    # Direct reset_windows() must NOT apply gapless pull
    proj.reset_windows()
    assert p1.lines[0].display_start == 4150
    assert p2.lines[0].display_start == 5200

    # optimize_windows() with default 10s threshold
    opt_pages = proj.optimize_windows()
    assert opt_pages == [0, 4]

    # Page 0: 25 cs glyph lead-in
    assert p0.lines[0].display_start == 975
    assert p0.lines[1].display_start == 975
    assert p0.display_end == 4050

    # Page 1 (< 10s, no glyph): gapless start at 4051 on all lines
    assert p1.lines[0].display_start == 4051
    assert p1.lines[1].display_start == 4051
    assert p1.display_end == 5050

    # Page 2 (< 10s, with glyph): NOT shrunk to 25 cs; gapless start at 5051 on all lines
    assert p2.lines[0].display_start == 5051
    assert p2.lines[1].display_start == 5051
    assert p2.display_end == 6050

    # Page 3 (fast back-to-back): keeps standard 300 cs lead-in (5900) since p2 Row 0 clears at 5850
    assert p3.lines[0].display_start == 5900
    assert p3.display_end == 6450

    # Page 4 (>= 10s, with glyph): short 25 cs glyph intro
    assert p4.lines[0].display_start == 7575
    assert p4.display_end == 8050

    # Page 5 (>= 10s, no glyph): standard 300 cs lead-in (8900), not pulled to 8051
    assert p5.lines[0].display_start == 8900

    # Helper boundary checks
    assert proj.gapless_page_start(0) is None
    assert proj.gapless_page_start(1) == 4051
    assert proj.gapless_page_start(2) == 5051
    assert proj.gapless_page_end(0) == 4050
    assert proj.gapless_page_end(1) == 5050
    assert proj.gapless_page_end(5) is None


def test_kbp_load_cleans_mid_syllable_underscores_but_preserves_progress_bars(tmp_path):
    kbp_path = tmp_path / "synced_underscores.kbp"
    kbp_path.write_bytes(
        "\r\n".join([
            "-----------------------------",
            "KARAOKE BUILDER STUDIO",
            "HEADERV2",
            "'Palette Colours (0-15)",
            "  055,FFF,000,E70,940",
            "  Style00,Default,1,2,3,4",
            "    Arial,12,B,0",
            "    2,2,2,2,0,0,0,L",
            "  StyleEnd",
            "Status    1",
            "Title     Underscore Song",
            "Artist    Test Band",
            "-----------------------------",
            "PAGEV2",
            "C/A/100/500/0/0/0",
            "lo/            120/150/0",
            "go_em /        150/190/0",
            "Que_eu /       190/240/0",
            "(Me_tirar_da_solidão)/ 240/350/0",
            "",
            "C/D/100/500/0/0/0",
            "____/          100/500/0",
            "",
            "-----------------------------",
            "",
        ]).encode("utf-8")
    )

    proj = KbpProject.load(kbp_path)
    assert proj.normalized_underscore_count == 3
    assert proj.load_issues == []

    line0 = proj.pages[0].lines[0]
    assert [s.text for s in line0.syllables] == [
        "lo",
        "go em ",
        "Que eu ",
        "(Me tirar da solidão)",
    ]
    assert line0.full_text == "logo em Que eu (Me tirar da solidão)"
    # Progress bar underscores are preserved verbatim
    assert proj.pages[0].lines[1].syllables[0].text == "____"

    saved_path = tmp_path / "cleaned.kbp"
    proj.save(saved_path)
    saved_text = saved_path.read_text(encoding="utf-8")
    assert "go em /" in saved_text
    assert "Que eu /" in saved_text
    assert "(Me tirar da solidão)/" in saved_text
    assert "____/" in saved_text
    assert "go_em" not in saved_text
    assert "Que_eu" not in saved_text
    assert "Me_tirar" not in saved_text


def test_header_set_margins_round_trip_and_ass_export(tmp_path):
    from kbp_editor.ass_export import convert_project_to_ass
    from kbp_editor.model import DEFAULT_KBP_MARGINS, KbpHeader, KbpProject, Line, Page, Syllable
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES

    hdr = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    assert hdr.margins == DEFAULT_KBP_MARGINS

    hdr.set_margins(4, 5, 1, 0)
    assert hdr.margins == (4, 5, 1, 0)
    assert "  4,5,1,0" in hdr.raw_lines

    proj = KbpProject(
        header=hdr,
        pages=[
            Page(
                lines=[
                    Line("L", "A", 100, 500, syllables=[Syllable("Row ", 120, 200), Syllable("One", 200, 280)]),
                    Line("L", "A", 100, 500, syllables=[Syllable("Row ", 300, 380), Syllable("Two", 380, 460)]),
                ]
            )
        ],
    )
    saved_kbp = tmp_path / "custom_margins.kbp"
    proj.save(saved_kbp)
    reloaded = KbpProject.load(saved_kbp)
    assert reloaded.header.margins == (4, 5, 1, 0)

    # Export to .ass with custom margins vs defaults and verify ASS export respects them
    custom_ass = tmp_path / "custom.ass"
    convert_project_to_ass(reloaded, custom_ass)
    custom_txt = custom_ass.read_text(encoding="utf_8_sig")
    # Row 0 L: x=(6+4)*6.4=64, y=(12+1)*5=65; Row 1 L: y=(12+1+19+0)*5=160
    assert r"\pos(64,65)" in custom_txt
    assert r"\pos(64,160)" in custom_txt

    reloaded.header.reset_margins()
    assert reloaded.header.margins == DEFAULT_KBP_MARGINS
    default_ass = tmp_path / "default.ass"
    convert_project_to_ass(reloaded, default_ass)
    default_txt = default_ass.read_text(encoding="utf_8_sig")
    # Row 0 L: x=(6+2)*6.4=51.2->51, y=(12+7)*5=95; Row 1 L: y=(12+7+19+12)*5=250
    assert r"\pos(51,95)" in default_txt
    assert r"\pos(51,250)" in default_txt


def test_header_set_margins_inserts_section_when_missing(tmp_path):
    from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable

    raw_no_margins = [
        "-----------------------------",
        "KARAOKE BUILDER STUDIO",
        "HEADERV2",
        "'Palette Colours (0-15)",
        "  055,FFF,000,E70,940",
        "  Style00,Default,1,2,3,4",
        "    Arial,12,B,0",
        "    2,2,2,2,0,0,0,L",
        "  StyleEnd",
        "'Other: Border Colour,Detail Level",
        "  0,2",
        "Status    1",
        "Title     No Margins",
        "Artist    Test",
        "-----------------------------",
    ]
    hdr = KbpHeader.parse(raw_no_margins)
    hdr.set_margins(1, 3, 2, 0)
    assert hdr.margins == (1, 3, 2, 0)
    assert "'Margins : L,R,T,Line Spacing" in hdr.raw_lines
    assert "  1,3,2,0" in hdr.raw_lines

    proj = KbpProject(
        header=hdr,
        pages=[Page(lines=[Line("C", "A", 100, 300, syllables=[Syllable("Test", 120, 200)])])],
    )
    out = tmp_path / "inserted_margins.kbp"
    proj.save(out)
    reloaded = KbpProject.load(out)
    assert reloaded.header.margins == (1, 3, 2, 0)


def test_header_set_style_names_round_trip_and_ass_export(tmp_path):
    from kbp_editor.ass_export import convert_project_to_ass
    from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable, sanitize_style_name
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES

    assert sanitize_style_name("  Lead, Vocal\n1  ") == "Lead Vocal 1"
    assert sanitize_style_name(" , \r\n ") == ""

    hdr = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    assert hdr.set_style_name("A", "Default") is False  # unchanged
    assert hdr.set_style_name("A", "  ,  ") is False  # empty after sanitize
    assert hdr.set_style_name("Z", "Missing") is False  # undefined style

    assert hdr.set_style_name("a", "  Lead, Singer  ") is True
    assert hdr.styles["A"].name == "Lead Singer"
    assert "  Style00,Lead Singer,1,2,3,4" in hdr.raw_lines

    changed = hdr.set_style_names({
        "A": "Lead Singer",  # unchanged
        "B": "Backup\nVox",
        "C": "Crowd",
    })
    assert changed == ["B", "C"]
    assert "  Style01,Backup Vox,5,6,7,8" in hdr.raw_lines
    assert "  Style02,Crowd,9,10,11,12" in hdr.raw_lines

    proj = KbpProject(
        header=hdr,
        pages=[
            Page(
                lines=[
                    Line("C", "A", 100, 300, syllables=[Syllable("One", 120, 200)]),
                    Line("C", "B", 300, 500, syllables=[Syllable("Two", 320, 400)]),
                ]
            )
        ],
    )
    saved_kbp = tmp_path / "renamed_styles.kbp"
    proj.save(saved_kbp)
    reloaded = KbpProject.load(saved_kbp)
    assert reloaded.header.styles["A"].name == "Lead Singer"
    assert reloaded.header.styles["B"].name == "Backup Vox"
    assert reloaded.header.styles["C"].name == "Crowd"

    out_ass = tmp_path / "renamed_styles.ass"
    convert_project_to_ass(reloaded, out_ass)
    ass_txt = out_ass.read_text(encoding="utf_8_sig")
    assert "Style: Style01_Lead Singer," in ass_txt
    assert "Style: Style02_Backup Vox," in ass_txt
    assert "Dialogue: 0,0:00:01.00,0:00:03.00,Style01_Lead Singer," in ass_txt
    assert "Dialogue: 0,0:00:03.00,0:00:05.00,Style02_Backup Vox," in ass_txt


def test_header_create_new_styles_e_f_g_round_trip_and_ass_export(tmp_path):
    from kbp_editor.ass_export import convert_project_to_ass
    from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES

    # Use a minimal 5-color palette to verify color index clamping
    raw = [
        "-----------------------------",
        "KARAOKE BUILDER STUDIO",
        "HEADERV2",
        "'Palette Colours (0-15)",
        "  055,FFF,000,E70,940",
        "  Style00,Default,1,2,3,4",
        "    Arial,12,B,0",
        "    2,2,2,2,0,0,0,L",
        "",
        "  StyleEnd",
        "'Margins : L,R,T,Line Spacing",
        "  2,2,7,12",
    ]
    hdr_small = KbpHeader.parse(raw)
    assert hdr_small.set_style_name("Z", "Invalid", create_if_missing=True) is False
    assert hdr_small.set_style_name("E", "Backing", create_if_missing=False) is False
    assert hdr_small.set_style_name("E", "Backing", create_if_missing=True) is True
    assert hdr_small.styles["E"].index == 4
    assert all(
        0 <= idx < 5
        for idx in (
            hdr_small.styles["E"].text_color_idx,
            hdr_small.styles["E"].outline_color_idx,
            hdr_small.styles["E"].wipe_color_idx,
            hdr_small.styles["E"].wipe_outline_color_idx,
        )
    )

    # Full default header: out-of-order creation (F then E, then G) preserves ascending Style04..Style06
    hdr = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    changed = hdr.set_style_names({"F": "Choir", "E": "Backing", "G": "Bridge"}, create_if_missing=True)
    assert changed == ["E", "F", "G"]
    style_lines = [ln.strip() for ln in hdr.raw_lines if ln.strip().startswith("Style") and "," in ln]
    assert [ln.split(",")[0] for ln in style_lines] == [
        "Style00",
        "Style01",
        "Style02",
        "Style03",
        "Style04",
        "Style05",
        "Style06",
    ]
    assert hdr.raw_lines.index("  Style04,Backing,1,2,3,4") < hdr.raw_lines.index("  Style05,Choir,1,2,3,4")
    assert hdr.raw_lines.index("  Style06,Bridge,1,2,3,4") < hdr.raw_lines.index("  StyleEnd")

    proj = KbpProject(
        header=hdr,
        pages=[
            Page(
                lines=[
                    Line("C", "E", 100, 300, syllables=[Syllable("Back", 120, 200)]),
                    Line("C", "F", 300, 500, syllables=[Syllable("Choir", 320, 400)]),
                    Line("C", "G", 500, 700, syllables=[Syllable("Bridge", 520, 600)]),
                ]
            )
        ],
    )
    saved_kbp = tmp_path / "created_styles.kbp"
    proj.save(saved_kbp)
    reloaded = KbpProject.load(saved_kbp)
    assert reloaded.header.styles["E"].name == "Backing"
    assert reloaded.header.styles["F"].name == "Choir"
    assert reloaded.header.styles["G"].name == "Bridge"

    out_ass = tmp_path / "created_styles.ass"
    convert_project_to_ass(reloaded, out_ass)
    ass_txt = out_ass.read_text(encoding="utf_8_sig")
    assert "Style: Style05_Backing," in ass_txt
    assert "Style: Style06_Choir," in ass_txt
    assert "Style: Style07_Bridge," in ass_txt
    assert "Dialogue: 0,0:00:01.00,0:00:03.00,Style05_Backing," in ass_txt
    assert "Dialogue: 0,0:00:03.00,0:00:05.00,Style06_Choir," in ass_txt
    assert "Dialogue: 0,0:00:05.00,0:00:07.00,Style07_Bridge," in ass_txt


def test_project_remove_styles_moves_lines_up_and_exports_ass(tmp_path):
    from kbp_editor.ass_export import convert_project_to_ass
    from kbp_editor.model import (
        KbpHeader,
        KbpProject,
        Line,
        Page,
        Syllable,
        next_available_style_up,
    )
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES

    assert next_available_style_up("E", ["A", "B", "C", "D"]) == "D"
    assert next_available_style_up("E", ["A", "C"]) == "C"
    assert next_available_style_up("B", ["A", "D"]) == "A"
    assert next_available_style_up("B", ["D"]) == "D"
    assert next_available_style_up("C", []) == "A"

    hdr = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    hdr.set_style_name("E", "Backing", create_if_missing=True)
    assert hdr.remove_style("A") is False
    assert hdr.remove_style("Z") is False
    assert hdr.remove_style("D") is True
    assert "D" not in hdr.styles
    assert all(not ln.strip().startswith("Style03,") for ln in hdr.raw_lines)
    assert hdr.remove_style("D") is False

    # Re-build project with A..E and both timed E and fixed e lines
    hdr2 = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    hdr2.set_style_name("E", "Backing", create_if_missing=True)
    proj = KbpProject(
        header=hdr2,
        pages=[
            Page(
                lines=[
                    Line("C", "A", 100, 300, syllables=[Syllable("Lead", 120, 200)]),
                    Line("C", "D", 300, 500, syllables=[Syllable("Other", 320, 400)]),
                    Line("C", "E", 500, 700, syllables=[Syllable("Back", 520, 600)]),
                    Line("C", "e", 500, 700, syllables=[Syllable("Tag", 500, 500)]),
                ]
            )
        ],
    )

    affected, reassigned = proj.remove_styles(["E"])
    assert affected == ["E"]
    assert reassigned == 2
    assert "E" not in proj.header.styles
    assert proj.pages[0].lines[2].style == "D"
    assert proj.pages[0].lines[3].style == "d"
    assert proj.pages[0].lines[3].is_fixed is True

    # Cascading removal of D (and E) moves D lines up to C
    hdr3 = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    hdr3.set_style_name("E", "Backing", create_if_missing=True)
    proj2 = KbpProject(
        header=hdr3,
        pages=[
            Page(
                lines=[
                    Line("C", "A", 100, 300, syllables=[Syllable("Lead", 120, 200)]),
                    Line("C", "D", 300, 500, syllables=[Syllable("Other", 320, 400)]),
                    Line("C", "E", 500, 700, syllables=[Syllable("Back", 520, 600)]),
                ]
            )
        ],
    )
    affected2, reassigned2 = proj2.remove_styles(["D", "E"])
    assert affected2 == ["D", "E"]
    assert reassigned2 == 2
    assert set(proj2.header.styles.keys()) == {"A", "B", "C"}
    assert proj2.pages[0].lines[1].style == "C"
    assert proj2.pages[0].lines[2].style == "C"

    saved_kbp = tmp_path / "removed_styles.kbp"
    proj2.save(saved_kbp)
    reloaded = KbpProject.load(saved_kbp)
    assert set(reloaded.header.styles.keys()) == {"A", "B", "C"}

    out_ass = tmp_path / "removed_styles.ass"
    convert_project_to_ass(reloaded, out_ass)
    ass_txt = out_ass.read_text(encoding="utf_8_sig")
    assert "Style04_" not in ass_txt
    assert "Style05_" not in ass_txt
    assert "Dialogue: 0,0:00:03.00,0:00:05.00,Style03_Female," in ass_txt
    assert "Dialogue: 0,0:00:05.00,0:00:07.00,Style03_Female," in ass_txt


def test_kbs_12bit_and_extended_palette_mjkp_and_ass_export(tmp_path):
    from kbp_editor.ass_export import convert_kbp_file_to_ass, convert_project_to_ass
    from kbp_editor.model import (
        KbpHeader,
        KbpProject,
        Line,
        Page,
        Syllable,
        kbs12_to_rgb,
        parse_hex24_rgb,
        quantize_rgb_to_kbs12,
        rgb_to_12bit_hex,
        rgb_to_12bit_tuple,
    )
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES, TapSyncDraft

    assert rgb_to_12bit_tuple((238, 119, 0)) == (14, 7, 0)
    assert kbs12_to_rgb(14, 7, 0) == (238, 119, 0)
    assert quantize_rgb_to_kbs12((240, 120, 4)) == (238, 119, 0)
    assert rgb_to_12bit_hex((238, 119, 0)) == "E70"
    assert parse_hex24_rgb("#0C2238") == (12, 34, 56)

    hdr = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    assert hdr.extended_palette.enabled is False

    # Compatibility mode quantizes colors and packs >15 distinct colors safely into 16 slots
    hdr.set_background_rgb((10, 20, 30))
    assert hdr.effective_background_rgb() == quantize_rgb_to_kbs12((10, 20, 30))
    for i, lt in enumerate(("A", "B", "C", "D", "E", "F")):
        hdr.set_style_name(lt, f"Singer {lt}", create_if_missing=True)
        hdr.set_style_colors(
            lt,
            text_rgb=(i * 34, 255, 0),
            outline_rgb=(0, i * 34, 17),
            wipe_rgb=(255, i * 34, 51),
            wipe_outline_rgb=(17, 0, i * 34),
        )
    assert len(hdr.palette) == 16
    assert hdr.border_color_idx == 0

    # Extended palette mode preserves exact 24-bit RGBs in .mjkp and exports verbatim to .ass
    hdr_ext = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    hdr_ext.set_extended_palette_enabled(True)
    hdr_ext.set_background_rgb((12, 34, 56))  # #0C2238
    hdr_ext.set_style_colors(
        "A",
        text_rgb=(250, 200, 123),         # #FAC87B -> ASS &H007BC8FA
        outline_rgb=(10, 20, 30),         # #0A141E -> ASS &H001E140A
        wipe_rgb=(123, 210, 45),          # #7BD22D -> ASS &H002DD27B
        wipe_outline_rgb=(66, 33, 99),    # #422163 -> ASS &H00632142
    )
    hdr_ext.set_style_font("A", font_name="Verdana", font_size=16, font_style="BI", uppercase="U")

    proj = KbpProject(
        header=hdr_ext,
        pages=[
            Page(
                lines=[
                    Line("C", "A", 100, 300, syllables=[Syllable("Hi", 120, 200)]),
                    Line("C", "a", 100, 300, syllables=[Syllable("Tag", 100, 100)]),
                ]
            )
        ],
    )

    # Round-trip through .mjkp preserves extended 24-bit palette
    draft = TapSyncDraft.from_kbp_project(proj)
    mjkp_path = tmp_path / "song.mjkp"
    draft.save_json(mjkp_path)
    reloaded_draft = TapSyncDraft.load_json(mjkp_path)
    rebuilt_proj = reloaded_draft.build_kbp_project()
    assert rebuilt_proj.header.extended_palette.enabled is True
    assert rebuilt_proj.header.effective_background_rgb() == (12, 34, 56)
    assert rebuilt_proj.header.effective_style_colors("A") == (
        (250, 200, 123),
        (10, 20, 30),
        (123, 210, 45),
        (66, 33, 99),
    )

    # Direct project -> .ass export writes 24-bit ASS colors and #0C2238 background comment
    out_ass = tmp_path / "song.ass"
    convert_project_to_ass(proj, out_ass)
    ass_txt = out_ass.read_text(encoding="utf_8_sig")
    assert "; kbputils_background_1.0 color: #0C2238" in ass_txt
    assert "Style: Style01_Default,Verdana," in ass_txt
    assert "&H002DD27B,&H007BC8FA,&H001E140A,&H00632142" in ass_txt
    assert "Style: Style01_Default_fixed,Verdana," in ass_txt
    assert "&H007BC8FA,&H007BC8FA,&H001E140A,&H001E140A" in ass_txt

    # File-based .kbp -> .ass picks up sibling .mjkp extended palette automatically
    kbp_path = tmp_path / "song.kbp"
    proj.save(kbp_path)
    out_ass2 = tmp_path / "song_from_file.ass"
    convert_kbp_file_to_ass(kbp_path, out_ass2)
    ass_txt2 = out_ass2.read_text(encoding="utf_8_sig")
    assert "; kbputils_background_1.0 color: #0C2238" in ass_txt2
    assert "&H002DD27B,&H007BC8FA,&H001E140A,&H00632142" in ass_txt2

    # Disabling extended palette snaps back to 12-bit KBS RGB
    hdr_ext.set_extended_palette_enabled(False)
    assert hdr_ext.extended_palette.enabled is False
    assert hdr_ext.effective_background_rgb() == quantize_rgb_to_kbs12((12, 34, 56))
    assert hdr_ext.effective_style_colors("A")[0] == quantize_rgb_to_kbs12((250, 200, 123))


def test_synced_mjkp_snapshot_roundtrip_preserves_windows_spacers_and_palette(tmp_path):
    from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES, TapSyncDraft

    hdr = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    hdr.set_artist("Artist")
    hdr.set_title("Song")
    hdr.set_audio_path(str(tmp_path / "song.mp3"))
    hdr.set_extended_palette_enabled(True)
    hdr.set_background_rgb((15, 31, 47))
    hdr.set_style_colors("A", text_rgb=(210, 220, 230), wipe_rgb=(45, 195, 95))

    spacer = Line("C", "A", 0, 0, syllables=[Syllable("", 0, 0)])
    custom_line = Line(
        "C",
        "B",
        111,
        555,
        extra_fields=["0", "25", "10"],
        syllables=[Syllable("Line", 150, 240)],
    )
    fixed_line = Line("C", "a", 90, 555, syllables=[Syllable("Singer:", 90, 90)])

    proj = KbpProject(
        header=hdr,
        pages=[Page(lines=[fixed_line, spacer, custom_line])],
        duet_mode=True,
    )

    # KbpProject.from_text parses raw text identically to KbpProject.load
    raw_txt = proj.to_bytes().decode("utf-8")
    assert all("extended" not in ln.lower() for ln in raw_txt.splitlines()[:10])
    parsed_text = KbpProject.from_text(raw_txt)
    assert parsed_text.pages[0].lines[1].is_spacer is True
    assert parsed_text.pages[0].lines[2].display_start == 111
    assert parsed_text.pages[0].lines[2].display_end == 555
    assert parsed_text.pages[0].lines[2].offset_y == 25

    draft = TapSyncDraft.from_kbp_project(
        proj,
        audio_path=str(tmp_path / "song.mp3"),
        vocal_path=str(tmp_path / "vocals.flac"),
    )
    assert draft.synced_kbp_text is not None
    mjkp_path = tmp_path / "Artist - Song.mjkp"
    draft.save_json(mjkp_path)

    reloaded_draft = TapSyncDraft.load_json(mjkp_path)
    restored = reloaded_draft.to_synced_kbp_project()
    assert restored is not None
    assert restored.duet_mode is True
    assert len(restored.pages[0].lines) == 3
    assert restored.pages[0].lines[0].is_fixed is True
    assert restored.pages[0].lines[1].is_spacer is True
    assert restored.pages[0].lines[2].display_start == 111
    assert restored.pages[0].lines[2].display_end == 555
    assert restored.pages[0].lines[2].offset_x == 0
    assert restored.pages[0].lines[2].offset_y == 25
    assert restored.header.extended_palette.enabled is True
    assert restored.header.effective_background_rgb() == (15, 31, 47)
    assert restored.header.effective_style_colors("A")[0] == (210, 220, 230)
    assert restored.header.effective_style_colors("A")[2] == (45, 195, 95)

    # Without synced_kbp_text (e.g. Tap Sync internal draft), returns None
    draft_no_snap = TapSyncDraft.from_kbp_project(proj, include_synced_kbp=False)
    assert draft_no_snap.synced_kbp_text is None
    assert draft_no_snap.to_synced_kbp_project() is None





