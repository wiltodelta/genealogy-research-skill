from __future__ import annotations

from pathlib import Path

from scripts.scan_montage import audit_frames, build_sheets, select_frames


def test_audit_frames_reports_missing_and_unnumbered(tmp_path: Path) -> None:
    (tmp_path / "frame_001.jpg").write_bytes(b"a")
    (tmp_path / "frame_002.jpg").write_bytes(b"b")
    (tmp_path / "frame_005.jpg").write_bytes(b"c")
    (tmp_path / "cover.jpg").write_bytes(b"d")

    report = audit_frames(tmp_path, first=1, last=5)
    assert report["numbered_files"] == 3
    assert report["missing_filename_number_ranges"] == [[3, 4]]
    assert report["unnumbered_image_files"] == ["cover.jpg"]


def test_build_sheets_creates_contact_strip_with_pillow(tmp_path: Path) -> None:
    from PIL import Image

    frames_dir = tmp_path / "frames"
    out_dir = tmp_path / "sheets"
    frames_dir.mkdir()
    out_dir.mkdir()
    for num in (1, 2):
        img = Image.new("L", (200, 120), color=220)
        img.save(frames_dir / f"scan_{num:03d}.png")

    frames = select_frames(frames_dir, 1, 2)
    sheets = build_sheets(
        frames,
        box=(0.1, 0.1, 0.9, 0.5),
        half="none",
        rotate=0,
        width=200,
        contrast=1.2,
        per_sheet=2,
        out_dir=out_dir,
    )
    assert len(sheets) == 1
    assert sheets[0].name == "strip-0001-0002.jpg"
    assert sheets[0].is_file()

    import pytest

    with pytest.raises(ValueError, match="per-sheet"):
        build_sheets(frames, (0.1, 0.1, 0.9, 0.5), "none", 0, 200, 1.0, 0, out_dir)
    with pytest.raises(ValueError, match="width"):
        build_sheets(frames, (0.1, 0.1, 0.9, 0.5), "none", 0, 0, 1.0, 2, out_dir)
    with pytest.raises(ValueError, match="prefix"):
        build_sheets(frames, (0.1, 0.1, 0.9, 0.5), "none", 0, 200, 1.0, 2, out_dir, prefix="C:bad")
