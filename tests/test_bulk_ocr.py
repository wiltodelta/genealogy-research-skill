from __future__ import annotations

import sys
from pathlib import Path

import pytest

import scripts.bulk_ocr as bulk_ocr
from scripts.bulk_ocr import detect_available_backends, main, process_batch, process_pdf


def test_bulk_ocr_command_backend_resume_and_dry_run(tmp_path: Path) -> None:
    scans = tmp_path / "scans"
    out = tmp_path / "ocr_out"
    scans.mkdir()
    (scans / "frame_001.jpg").write_bytes(b"img1")
    (scans / "frame_002.jpg").write_bytes(b"img2")

    cmd = f"{sys.executable} -c \"import sys; print('OCR:' + sys.argv[1])\" {{image}}"

    dry = process_batch(scans, out, backend="command", cmd_template=cmd, dry_run=True)
    assert dry["dry_run"] is True
    assert dry["pending"] == 2
    assert not out.exists()

    first = process_batch(scans, out, backend="command", cmd_template=cmd)
    assert first["processed_now"] == 2
    assert first["already_completed"] == 0
    assert (out / "frame_001.txt").is_file()
    transcript = (out / "_combined_transcript.md").read_text(encoding="utf-8")
    assert "=== frame 1 (frame_001.jpg) ===" in transcript
    assert "=== frame 2 (frame_002.jpg) ===" in transcript

    # Verify surya is not falsely returned by detect_available_backends()
    assert "surya" not in detect_available_backends()

    # Resume run skips already completed frames
    resumed = process_batch(scans, out, backend="command", cmd_template=cmd)
    assert resumed["already_completed"] == 2
    assert resumed["processed_now"] == 0

    assert "command" in detect_available_backends()
    assert main([str(scans), "--out-dir", str(out), "--backend", "command", "--cmd", cmd, "--dry-run"]) == 0


def test_bulk_ocr_pdf_uses_embedded_text_and_falls_back_to_ocr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf = tmp_path / "chronicle.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")
    out = tmp_path / "pdf_out"

    monkeypatch.setattr(bulk_ocr, "_extract_pdf_text_pages", lambda _p: ["Page 1 embedded text", ""])
    monkeypatch.setattr(bulk_ocr, "_render_pdf_page_to_png", lambda _p, _i, target, dpi=200: target.write_bytes(b"png"))

    cmd = f"{sys.executable} -c \"print('OCR_PAGE_2')\" {{image}}"
    res = process_pdf(pdf, out, backend="command", cmd_template=cmd)
    assert res["processed_text_layer"] == 1
    assert res["processed_ocr"] == 1
    assert "Page 1 embedded text" in (out / "page_0001.txt").read_text(encoding="utf-8")
    assert "OCR_PAGE_2" in (out / "page_0002.txt").read_text(encoding="utf-8")
    assert "=== frame 2 (chronicle.pdf#page=2) ===" in (out / "_combined_transcript.md").read_text(encoding="utf-8")

    # Stem collisions (.jpg + .png with same stem) produce distinct .txt files; BCP-47 maps cleanly to Tesseract
    coll = tmp_path / "coll"
    coll.mkdir()
    (coll / "scan_01.jpg").write_bytes(b"a")
    (coll / "scan_01.png").write_bytes(b"b")
    coll_out = tmp_path / "coll_out"
    res_coll = process_batch(coll, coll_out, backend="command", cmd_template=cmd)
    assert res_coll["processed_now"] == 2
    assert (coll_out / "scan_01_jpg.txt").is_file()
    assert (coll_out / "scan_01_png.txt").is_file()
    assert bulk_ocr._tesseract_lang_spec("uk-UA,de-DE,pl-PL") == "ukr+deu+pol"
