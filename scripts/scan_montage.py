#!/usr/bin/env python3
"""Build numbered single-column contact strips from unindexed archival scan runs.

Adapted from ex-ussr-kinship-research (MIT License, Copyright (c) 2026 Denis Shiryaev).
Also supports `--audit-only` to check filename-number gaps without Pillow.
Creating JPEG contact strips requires Pillow (`pip install "pillow>=13.0.0"`).
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from pathlib import Path
from typing import Any

if __package__:
    from . import configure_utf8_stdio
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import configure_utf8_stdio

log = logging.getLogger(__name__)

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}


def frame_number(path: Path) -> int | None:
    match = re.search(r"(\d+)(?!.*\d)", path.stem)
    return int(match.group(1)) if match else None


def select_frames(
    directory: Path,
    first: int | None = None,
    last: int | None = None,
    skipped: list[Path] | None = None,
) -> list[Path]:
    frames: list[Path] = []
    for path in sorted(directory.iterdir()):
        if not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        num = frame_number(path)
        if num is None:
            if skipped is not None:
                skipped.append(path)
            continue
        if first is not None and num < first:
            continue
        if last is not None and num > last:
            continue
        frames.append(path)
    return sorted(frames, key=lambda p: (frame_number(p) or 0, p.name))


def audit_frames(directory: Path, first: int, last: int) -> dict[str, Any]:
    """Report filename-number gaps without interpreting them as archival folio gaps."""
    unnumbered: list[Path] = []
    frames = select_frames(directory, first, last, unnumbered)
    by_number: dict[int, list[str]] = {}
    for path in frames:
        num = frame_number(path)
        if num is not None:
            by_number.setdefault(num, []).append(path.name)
    missing: list[list[int]] = []
    expected = first
    for num in sorted(by_number):
        if num > expected:
            missing.append([expected, num - 1])
        expected = num + 1
    if expected <= last:
        missing.append([expected, last])
    return {
        "directory": str(directory),
        "requested_filename_numbers": [first, last],
        "numbered_files": len(frames),
        "missing_filename_number_ranges": missing,
        "duplicate_filename_numbers": [
            {"number": num, "filenames": names} for num, names in sorted(by_number.items()) if len(names) > 1
        ],
        "unnumbered_image_files": [p.name for p in unnumbered],
        "limitation": "Filename numbers only; makes no claim about archival folios or completeness.",
    }


def parse_box(value: str) -> tuple[float, float, float, float]:
    parts = [float(x) for x in value.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("Expected four comma-separated fractions: x0,y0,x1,y1")
    x0, y0, x1, y1 = parts
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise argparse.ArgumentTypeError("Fractions must satisfy 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1")
    return x0, y0, x1, y1


def build_sheets(
    frames: list[Path],
    box: tuple[float, float, float, float],
    half: str,
    rotate: int,
    width: int,
    contrast: float,
    per_sheet: int,
    out_dir: Path,
    prefix: str = "strip-",
) -> list[Path]:
    """Crop the target column from each frame and stack numbered strips into JPEG sheets."""
    from PIL import Image, ImageDraw, ImageEnhance, ImageOps

    if "/" in prefix or "\\" in prefix or ":" in prefix:
        raise ValueError("--prefix must be a filename prefix, not a path")
    if per_sheet <= 0:
        raise ValueError("--per-sheet must be a positive integer")
    if width <= 0:
        raise ValueError("--width must be a positive integer")
    nums = [frame_number(p) for p in frames]
    if len(nums) != len(set(nums)):
        raise ValueError("Duplicate frame numbers found; select an unambiguous series")

    chunks = [frames[i : i + per_sheet] for i in range(0, len(frames), per_sheet)]
    targets = [
        out_dir / f"{prefix}{(frame_number(chunk[0]) or 0):04d}-{(frame_number(chunk[-1]) or 0):04d}.jpg"
        for chunk in chunks
    ]
    for target in targets:
        if target.exists() or target.is_symlink():
            raise FileExistsError(f"Refusing to overwrite existing sheet: {target}")

    label_width = 70
    written: list[Path] = []
    x0, y0, x1, y1 = box
    for chunk, target in zip(chunks, targets, strict=True):
        rows: list[Image.Image] = []
        for path in chunk:
            with Image.open(path) as src:
                img = ImageOps.exif_transpose(src).convert("L")
            w, h = img.size
            if half == "right" or (half == "auto" and w > h):
                img = img.crop((w // 2, 0, w, h))
            elif half == "left":
                img = img.crop((0, 0, w // 2, h))
            if rotate:
                img = img.rotate(rotate, expand=True)
            w, h = img.size
            crop_box = (int(w * x0), int(h * y0), int(w * x1), int(h * y1))
            if crop_box[2] <= crop_box[0] or crop_box[3] <= crop_box[1]:
                raise ValueError(f"Crop area is empty after rounding for {path.name}")
            strip = img.crop(crop_box)
            if contrast != 1.0:
                strip = ImageEnhance.Contrast(strip).enhance(contrast)
            height = max(1, round(width * strip.size[1] / strip.size[0]))
            strip = strip.resize((width, height))
            row_img = Image.new("L", (label_width + width, max(20, strip.size[1] + 4)), 255)
            row_img.paste(strip, (label_width, 0))
            ImageDraw.Draw(row_img).text((4, 4), str(frame_number(path)), fill=0)
            rows.append(row_img)

        sheet = Image.new("L", (label_width + width, sum(r.size[1] for r in rows)), 255)
        y = 0
        for row_img in rows:
            sheet.paste(row_img, (0, y))
            y += row_img.size[1]
        with target.open("xb") as handle:
            sheet.save(handle, format="JPEG", quality=82)
        written.append(target)
    return written


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Folder of scan frames")
    parser.add_argument("--out", type=Path, help="Output folder for contact strips")
    parser.add_argument("--box", type=parse_box, help="Crop box in fractions after rotation: x0,y0,x1,y1")
    parser.add_argument("--audit-only", action="store_true", help="Audit filename numbers without creating sheets")
    parser.add_argument("--first", type=int, help="First frame number")
    parser.add_argument("--last", type=int, help="Last frame number")
    parser.add_argument("--half", choices=["none", "left", "right", "auto"], default="none")
    parser.add_argument("--rotate", type=int, choices=[0, 90, -90, 180], default=0)
    parser.add_argument("--per-sheet", type=int, default=12)
    parser.add_argument("--width", type=int, default=1000)
    parser.add_argument("--contrast", type=float, default=1.0)
    parser.add_argument("--prefix", default="strip-")
    args = parser.parse_args(argv)

    if not args.directory.is_dir():
        log.error("Directory not found: %s", args.directory)
        return 2

    if args.audit_only:
        if args.first is None or args.last is None or args.first < 0 or args.last < args.first:
            log.error("--audit-only requires nonnegative --first and --last in ascending order")
            return 2
        report = audit_frames(args.directory, args.first, args.last)
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        return 0

    if args.out is None or args.box is None:
        log.error("Creating montage sheets requires --out and --box")
        return 2

    try:
        frames = select_frames(args.directory, args.first, args.last)
        if not frames:
            log.warning("No numbered image frames found in range")
            return 1
        args.out.mkdir(parents=True, exist_ok=True)
        written = build_sheets(
            frames,
            args.box,
            args.half,
            args.rotate,
            args.width,
            args.contrast,
            args.per_sheet,
            args.out,
            args.prefix,
        )
        for sheet_path in written:
            sys.stdout.write(f"{sheet_path}\n")
        log.info("Processed %s frames into %s montage sheets", len(frames), len(written))
        return 0
    except ImportError as exc:
        log.error("Pillow is required for montage creation: %s", exc)
        return 2
    except (OSError, ValueError) as exc:
        log.error("Scan montage failed: %s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
