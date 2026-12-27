#!/usr/bin/env python3
"""Resumable, pluggable bulk OCR runner for folders of archival scans and PDFs.

Writes one UTF-8 `.txt` transcript per frame/page under `--out-dir` (directly searchable by
`scripts/htr_search.py`) plus a combined `_combined_transcript.md` with `=== frame N` headers.
Already-completed frame `.txt` files are skipped automatically so long runs resume cleanly.

Supported backends:
- `command`: Any custom OCR or Vision-LLM command template (e.g., `--cmd "ollama-ocr {image}"`),
  recommended for 19th-century cursive handwriting or modern neural OCR (Surya, PaddleOCR, Qwen-VL).
- `macos-vision`: Optional macOS native Vision framework (fast, accurate on printed Cyrillic/Latin).
- `tesseract`: Optional legacy fallback for clean modern typescripts.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

if __package__:
    from . import configure_utf8_stdio
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import configure_utf8_stdio

log = logging.getLogger(__name__)

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}

SWIFT_VISION_SCRIPT = """import Foundation
import Vision
import AppKit

let args = CommandLine.arguments
guard args.count >= 2 else { exit(2) }
let imagePath = args[1]
let langs = args.count >= 3 ? args[2].split(separator: ",").map(String.init) : ["ru-RU", "en-US"]
guard let image = NSImage(contentsOfFile: imagePath),
      let tiff = image.tiffRepresentation,
      let rep = NSBitmapImageRep(data: tiff),
      let cgImage = rep.cgImage else {
    fputs("Failed to load image\\n", stderr)
    exit(1)
}
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = langs
request.usesLanguageCorrection = true
let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
try handler.perform([request])
for obs in request.results ?? [] {
    if let best = obs.topCandidates(1).first {
        print(best.string)
    }
}
"""


def detect_available_backends() -> list[str]:
    """Return implemented OCR backends detected on the current machine."""
    available: list[str] = []
    if platform.system() == "Darwin" and shutil.which("swift"):
        available.append("macos-vision")
    if shutil.which("tesseract"):
        available.append("tesseract")
    available.append("command")
    return available


def discover_images(input_dir: Path) -> list[Path]:
    """Return sorted image files in input_dir."""
    if not input_dir.is_dir():
        raise ValueError(f"Input directory not found: {input_dir}")
    return [p for p in sorted(input_dir.iterdir()) if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES]


def run_ocr_on_image(
    image_path: Path,
    backend: str,
    languages: str = "ru-RU,en-US",
    cmd_template: str | None = None,
) -> str:
    """Run the selected OCR backend on a single image and return extracted UTF-8 text."""
    if backend == "command":
        if not cmd_template or "{image}" not in cmd_template:
            raise ValueError("Backend 'command' requires --cmd containing '{image}'")
        tokens = shlex.split(cmd_template, posix=(os.name != "nt"))
        argv = [part.strip('"').replace("{image}", str(image_path)) for part in tokens]
        proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"Custom OCR command failed ({proc.returncode}): {proc.stderr.strip()}")
        return proc.stdout.strip()

    if backend == "macos-vision":
        if platform.system() != "Darwin" or not shutil.which("swift"):
            raise RuntimeError("macos-vision backend requires macOS with swift installed")
        with tempfile.NamedTemporaryFile("w", suffix=".swift", delete=False, encoding="utf-8") as tmp:
            tmp.write(SWIFT_VISION_SCRIPT)
            script_path = Path(tmp.name)
        try:
            proc = subprocess.run(
                ["swift", str(script_path), str(image_path), languages],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"macOS Vision OCR failed: {proc.stderr.strip()}")
            return proc.stdout.strip()
        finally:
            script_path.unlink(missing_ok=True)

    if backend == "tesseract":
        if not shutil.which("tesseract"):
            raise RuntimeError("tesseract binary not found on PATH")
        tess_lang = languages.replace(",", "+").replace("ru-RU", "rus").replace("en-US", "eng")
        proc = subprocess.run(
            ["tesseract", str(image_path), "stdout", "-l", tess_lang],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Tesseract failed: {proc.stderr.strip()}")
        return proc.stdout.strip()

    raise ValueError(f"Unsupported OCR backend: {backend}")


def process_batch(
    input_dir: Path,
    out_dir: Path,
    backend: str = "auto",
    languages: str = "ru-RU,en-US",
    cmd_template: str | None = None,
    force: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Run resumable OCR across all images in input_dir and write per-frame + combined transcripts."""
    images = discover_images(input_dir)
    if backend == "auto":
        if cmd_template:
            chosen = "command"
        else:
            avail = detect_available_backends()
            chosen = avail[0] if avail else "command"
    else:
        chosen = backend

    pending: list[Path] = []
    skipped: list[Path] = []
    for img in images:
        out_txt = out_dir / f"{img.stem}.txt"
        if out_txt.is_file() and not force:
            skipped.append(img)
        else:
            pending.append(img)

    if dry_run:
        return {
            "backend": chosen,
            "input_dir": str(input_dir),
            "out_dir": str(out_dir),
            "total_images": len(images),
            "already_completed": len(skipped),
            "pending": len(pending),
            "dry_run": True,
        }

    out_dir.mkdir(parents=True, exist_ok=True)
    processed = 0
    for img in pending:
        text = run_ocr_on_image(img, backend=chosen, languages=languages, cmd_template=cmd_template)
        (out_dir / f"{img.stem}.txt").write_text(text + "\n", encoding="utf-8")
        processed += 1

    # Rebuild combined transcript with === frame N markers
    combined_lines: list[str] = []
    for idx, img in enumerate(images, start=1):
        frame_txt = out_dir / f"{img.stem}.txt"
        body = frame_txt.read_text(encoding="utf-8").strip() if frame_txt.is_file() else ""
        combined_lines.append(f"=== frame {idx} ({img.name}) ===")
        if body:
            combined_lines.append(body)
        combined_lines.append("")
    combined_path = out_dir / "_combined_transcript.md"
    combined_path.write_text("\n".join(combined_lines), encoding="utf-8")

    return {
        "backend": chosen,
        "input_dir": str(input_dir),
        "out_dir": str(out_dir),
        "total_images": len(images),
        "already_completed": len(skipped),
        "processed_now": processed,
        "combined_transcript": str(combined_path),
        "dry_run": False,
    }


def _extract_pdf_text_pages(pdf_path: Path) -> list[str] | None:
    """Try extracting embedded text per page using PyMuPDF (fitz) or pypdf; return None if unavailable."""
    try:
        import fitz  # type: ignore[import-not-found]

        with fitz.open(pdf_path) as doc:
            return [page.get_text("text").strip() for page in doc]
    except ImportError:
        pass
    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]

        reader = PdfReader(str(pdf_path))
        return [(page.extract_text() or "").strip() for page in reader.pages]
    except ImportError:
        pass
    if shutil.which("pdftotext"):
        proc = subprocess.run(["pdftotext", str(pdf_path), "-"], capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            raw_pages = proc.stdout.split("\f")
            if raw_pages and not raw_pages[-1].strip():
                raw_pages.pop()
            return [p.strip() for p in raw_pages]
    return None


def _render_pdf_page_to_png(pdf_path: Path, page_index_zero: int, target_png: Path, dpi: int = 200) -> None:
    """Render a single 0-based PDF page to PNG using PyMuPDF or pdftoppm."""
    try:
        import fitz  # type: ignore[import-not-found]

        with fitz.open(pdf_path) as doc:
            pix = doc[page_index_zero].get_pixmap(dpi=dpi)
            pix.save(str(target_png))
            return
    except ImportError:
        pass
    if shutil.which("pdftoppm"):
        page_one = str(page_index_zero + 1)
        prefix = target_png.with_suffix("")
        cmd = [
            "pdftoppm",
            "-png",
            "-r",
            str(dpi),
            "-f",
            page_one,
            "-l",
            page_one,
            "-singlefile",
            str(pdf_path),
            str(prefix),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode == 0 and target_png.is_file():
            return
    raise RuntimeError("Rendering PDF pages requires PyMuPDF (`pip install pymupdf`) or `pdftoppm` on PATH")


def process_pdf(
    pdf_path: Path,
    out_dir: Path,
    backend: str = "auto",
    languages: str = "ru-RU,en-US",
    cmd_template: str | None = None,
    force: bool = False,
    force_ocr: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Process a PDF file: extract embedded text layer first, falling back to OCR on blank/image pages."""
    if not pdf_path.is_file():
        raise ValueError(f"PDF file not found: {pdf_path}")
    text_pages = _extract_pdf_text_pages(pdf_path)
    if text_pages is None:
        raise RuntimeError("Reading PDFs requires PyMuPDF (`pymupdf`), `pypdf`, or `pdftotext` on PATH")

    chosen = (
        "command"
        if (backend == "auto" and cmd_template)
        else (detect_available_backends()[0] if backend == "auto" else backend)
    )
    total = len(text_pages)
    pending_indices = [i for i in range(total) if force or not (out_dir / f"page_{i + 1:04d}.txt").is_file()]
    if dry_run:
        return {
            "backend": chosen,
            "input_pdf": str(pdf_path),
            "out_dir": str(out_dir),
            "total_pages": total,
            "already_completed": total - len(pending_indices),
            "pending": len(pending_indices),
            "dry_run": True,
        }

    out_dir.mkdir(parents=True, exist_ok=True)
    text_layer_used = 0
    ocr_used = 0
    with tempfile.TemporaryDirectory(prefix="bulk-ocr-pdf-") as tmp_str:
        tmp_dir = Path(tmp_str)
        for idx in pending_indices:
            embedded = text_pages[idx]
            if embedded and not force_ocr:
                content = embedded
                text_layer_used += 1
            else:
                png_path = tmp_dir / f"page_{idx + 1:04d}.png"
                _render_pdf_page_to_png(pdf_path, idx, png_path)
                content = run_ocr_on_image(png_path, backend=chosen, languages=languages, cmd_template=cmd_template)
                ocr_used += 1
            (out_dir / f"page_{idx + 1:04d}.txt").write_text(content + "\n", encoding="utf-8")

    combined_lines: list[str] = []
    for idx in range(total):
        frame_txt = out_dir / f"page_{idx + 1:04d}.txt"
        body = frame_txt.read_text(encoding="utf-8").strip() if frame_txt.is_file() else ""
        combined_lines.append(f"=== frame {idx + 1} ({pdf_path.name}#page={idx + 1}) ===")
        if body:
            combined_lines.append(body)
        combined_lines.append("")
    combined_path = out_dir / "_combined_transcript.md"
    combined_path.write_text("\n".join(combined_lines), encoding="utf-8")

    return {
        "backend": chosen,
        "input_pdf": str(pdf_path),
        "out_dir": str(out_dir),
        "total_pages": total,
        "already_completed": total - len(pending_indices),
        "processed_text_layer": text_layer_used,
        "processed_ocr": ocr_used,
        "combined_transcript": str(combined_path),
        "dry_run": False,
    }


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_path", type=Path, help="Directory of archival scan images OR a PDF file")
    parser.add_argument("--out-dir", type=Path, required=True, help="Output directory for per-frame .txt transcripts")
    parser.add_argument(
        "--backend",
        choices=["auto", "macos-vision", "command", "tesseract"],
        default="auto",
        help="OCR backend (prefer macos-vision or --cmd with a modern VLM/neural OCR)",
    )
    parser.add_argument("--languages", default="ru-RU,en-US", help="Comma-separated OCR language codes")
    parser.add_argument("--cmd", dest="cmd_template", default=None, help="Custom OCR command containing '{image}'")
    parser.add_argument("--force", action="store_true", help="Re-run even if per-frame .txt already exists")
    parser.add_argument("--force-ocr", action="store_true", help="Ignore embedded PDF text layer and run OCR")
    parser.add_argument("--dry-run", action="store_true", help="Plan batch without running OCR or writing files")
    args = parser.parse_args(argv)

    try:
        if args.input_path.is_file() and args.input_path.suffix.lower() == ".pdf":
            result = process_pdf(
                args.input_path,
                args.out_dir,
                backend=args.backend,
                languages=args.languages,
                cmd_template=args.cmd_template,
                force=args.force,
                force_ocr=args.force_ocr,
                dry_run=args.dry_run,
            )
        else:
            result = process_batch(
                args.input_path,
                args.out_dir,
                backend=args.backend,
                languages=args.languages,
                cmd_template=args.cmd_template,
                force=args.force,
                dry_run=args.dry_run,
            )
        sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        log.error("Bulk OCR failed: %s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
