#!/usr/bin/env python3
"""Historical photo classification, OpenCV baseline, two-step Gemini restoration, promotion, and cutout sync.

Subcommands:
- `inventory`: Classify images under `media/photos/` into 7 categories with hard safety guards
  blocking archival documents and artworks/artifacts, combined HSV + CIELAB color detection,
  and degradation hints (sepia/yellowed, 2D FFT halftone screen, Laplacian blur, low resolution).
- `baseline`: Deterministic local OpenCV restoration (optional FFT halftone descreening, gentle NLM
  denoise, CLAHE, subtle unsharp mask, monochrome neutralization) with sidecar provenance JSON.
- `restore`: Two-step Gemini / Nano Banana image-editing pipeline (Pass 1 monochrome restoration
  with facial identity lock; Pass 2 delicate period-accurate colorization built from Pass 1).
- `promote`: Convert human-approved restored/colorized images into bounded-size WebP (max 1600 px,
  quality 88, hashed in memory via BytesIO) under `media/restored/` and `media/colorized/` and
  register them in `restoration_manifest.json`.
- `sync-cutouts`: Derive restored/colorized avatar cutouts (max 512x512 WebP) from promoted parent
  photos using `parent_rin` and `crops[].position` boxes from `media_manifest.json`.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import importlib
import io
import json
import logging
import math
import os
import re
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

if __package__:
    from . import RESTORATION_BLOCKED_CATEGORIES as BLOCKED_CATEGORIES
    from . import atomic_write_bytes as _atomic_write_bytes
    from . import (
        configure_utf8_stdio,
        file_sha256_and_size,
    )
    from . import load_media_manifest_entries as load_media_manifest
    from . import normalize_archive_rel_path as normalize_photo_rel_path
    from ._http import RETRYABLE_STATUS_CODES
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import RESTORATION_BLOCKED_CATEGORIES as BLOCKED_CATEGORIES
    from scripts import atomic_write_bytes as _atomic_write_bytes
    from scripts import (
        configure_utf8_stdio,
        file_sha256_and_size,
    )
    from scripts import load_media_manifest_entries as load_media_manifest
    from scripts import normalize_archive_rel_path as normalize_photo_rel_path
    from scripts._http import RETRYABLE_STATUS_CODES

log = logging.getLogger(__name__)

SCHEMA_VERSION = "1.0"
DEFAULT_VIEW = "restored"
DEFAULT_MODEL = "gemini-2.5-flash-image"
PROMOTE_MAX_EDGE = 1600
PROMOTE_WEBP_QUALITY = 88
CUTOUT_MAX_EDGE = 512

CATEGORIES: tuple[str, ...] = (
    "archival_document",
    "artwork_or_artifact",
    "grave_or_memorial",
    "modern_color_photo",
    "notable_wikimedia_photo",
    "historical_scene_photo",
    "family_historical_photo",
)

IMAGE_EXTENSIONS: frozenset[str] = frozenset({".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"})

# Keyword patterns for metadata-driven classification (checked in priority order).
_ARCHIVAL_DOC_RE = re.compile(
    r"(?:metric|метрик|метрическ|revision|ревиз|zags|загс|census|перепис|ledger|ведомост|"
    r"список|приказ|упк|наград|документ|справк|свидетельств|паспорт|анкет|аттестат|диплом|"
    r"удостоверен|архив|фонд|опись|дело|directory|справочник|календар|newspaper|газет|"
    r"объявлен|вырезк|stereopair|стереопар|certificate|registry|extract|выписк|похоронк|"
    r"извещен|трудов|военн_?билет|document|archive_?scan)",
    re.IGNORECASE,
)

_ARTWORK_ARTIFACT_RE = re.compile(
    r"(?:painting|картин|oil_?on|акварел|watercolor|drawing|рисун|sketch|эскиз|гравюр|"
    r"engraving|литограф|lithograph|офорт|silhouette|силуэт|ex-?libris|экслибрис|герб|"
    r"coat_?of_?arms|medal|медаль|орден|badge|значок|artifact|артефакт|монет|coin|seal|"
    r"печать|artwork|illustration|иллюстрац)",
    re.IGNORECASE,
)

_GRAVE_MEMORIAL_RE = re.compile(
    r"(?:grave|могил|надгроб|памятник|monument|memorial|мемориал|cemetery|кладбищ|"
    r"tombstone|headstone|obelisk|обелиск|plaque|табличк|cenotaph)",
    re.IGNORECASE,
)

_WIKIMEDIA_NOTABLE_RE = re.compile(
    r"(?:wikimedia|commons|wikipedia|wiki_|notable|public_?domain_?portrait|encyclopedia)",
    re.IGNORECASE,
)

_HISTORICAL_SCENE_RE = re.compile(
    r"(?:street|улиц|building|здани|house|дом_|church|церков|собор|station|вокзал|"
    r"city|город|village|село|деревн|panorama|панорам|view_?of|вид_|landscape|пейзаж|"
    r"factory|фабрик|завод|bridge|мост|square|площад|manor|усадьб|scene|сцены?)",
    re.IGNORECASE,
)

PASS1_RESTORE_PROMPT = (
    "Restore this archival historical photograph as a clean, neutral monochrome silver-gelatin print. "
    "Carefully remove dust specks, surface scratches, fold creases, physical tears, stains, and yellowing "
    "while recovering balanced shadow and midtone contrast and subtle clarity on eyes, hair, and clothing. "
    "Preserve authentic vintage silver-gelatin film grain and natural skin texture; do not over-smooth or "
    "produce a glossy digital look. "
    "STRICT IDENTITY CONSTRAINT: Keep every person's exact facial structure, bone structure, eyes, nose, "
    "mouth, expression, age, pose, clothing, and background composition strictly identical to the source "
    "photograph. Never beautify, morph, hallucinate, or invent new facial features or objects. "
    "Output a neutral black-and-white photograph only."
)

PASS2_COLORIZE_PROMPT = (
    "Delicately colorize this restored monochrome historical photograph using historically grounded, "
    "muted period-accurate tones. Apply natural subtle skin undertones, understated period clothing "
    "fabrics, and realistic atmospheric background colors consistent with the original lighting direction "
    "and film grain. "
    "STRICT VISUAL CONSTRAINT: Avoid plastic or airbrushed skin, modern HDR gloss, neon or oversaturated "
    "hues, and artificial sharpening. Keep every facial feature, expression, pose, clothing detail, and "
    "background element completely unchanged from the input photograph."
)


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    encoded = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    _atomic_write_bytes(path, encoded)


def compute_sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_sha256(path: Path) -> str:
    return file_sha256_and_size(path)[0]


def resolve_archive_path(archive_root: Path, rel_path: str) -> Path:
    """Resolve a relative path safely inside archive_root, blocking path traversal."""
    root = archive_root.resolve()
    candidate = (root / rel_path).resolve()
    if candidate != root and root not in candidate.parents:
        raise ValueError(f"Path escapes archive root: {rel_path}")
    return candidate


def _is_photo_under_media_photos(rel_path: str) -> bool:
    norm = normalize_photo_rel_path(rel_path)
    return norm.startswith("media/photos/") and Path(norm).suffix.lower() in IMAGE_EXTENSIONS


def _require_imaging_deps() -> tuple[Any, Any, Any, Any]:
    try:
        import cv2
        import numpy as np
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise RuntimeError(
            "Photo analysis/restoration requires pillow, numpy, and opencv-python-headless "
            "(install with `uv sync --extra restoration`)"
        ) from exc
    return Image, ImageOps, np, cv2


def analyze_image_metrics(image_path: Path) -> dict[str, Any]:
    """Compute color (HSV + CIELAB 256x256), sharpness (Laplacian), halftone (2D FFT), and size metrics."""
    Image, ImageOps, np, cv2 = _require_imaging_deps()

    with Image.open(image_path) as im:
        im_norm = ImageOps.exif_transpose(im).convert("RGB")
        width, height = im_norm.size
        im_256 = im_norm.resize((256, 256), Image.Resampling.BILINEAR)
        arr_256 = np.asarray(im_256, dtype=np.uint8)
        gray_full = np.asarray(im_norm.convert("L"), dtype=np.uint8)

    # Color detection: combined HSV saturation/hue dispersion + CIELAB a*/b* spread on 256x256
    hsv = cv2.cvtColor(arr_256, cv2.COLOR_RGB2HSV)
    lab = cv2.cvtColor(arr_256, cv2.COLOR_RGB2LAB)

    a_std = float(np.std(lab[:, :, 1].astype(np.float32)))
    b_std = float(np.std(lab[:, :, 2].astype(np.float32)))
    b_mean = float(np.mean(lab[:, :, 2].astype(np.float32)))
    mean_sat = float(np.mean(hsv[:, :, 1].astype(np.float32)))

    sat_mask = hsv[:, :, 1] > 35
    sat_frac = float(np.mean(sat_mask))
    if np.any(sat_mask):
        # OpenCV Hue is in [0, 179] representing [0, 358] degrees
        angles = hsv[:, :, 0][sat_mask].astype(np.float32) * (2.0 * math.pi / 180.0)
        mean_r = float(math.hypot(float(np.mean(np.cos(angles))), float(np.mean(np.sin(angles)))))
        hue_dispersion = max(0.0, 1.0 - mean_r)
    else:
        hue_dispersion = 0.0

    # CIELAB spread catches warm-palette modern color photos (skin + neutral/brick wall)
    lab_color = a_std > 3.8 and b_std > 5.5
    hsv_color = sat_frac > 0.15 and hue_dispersion > 0.12
    is_color = bool(lab_color or hsv_color)

    # 2D FFT high-frequency peak ratio for halftone screen detection (native center crop preserves dot pitch)
    fft_size = 512
    gh, gw = gray_full.shape
    if gh >= fft_size and gw >= fft_size:
        y0 = (gh - fft_size) // 2
        x0 = (gw - fft_size) // 2
        gray_fft = gray_full[y0 : y0 + fft_size, x0 : x0 + fft_size].astype(np.float32)
    else:
        gray_fft = cv2.resize(gray_full, (fft_size, fft_size), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    gray_fft -= float(np.mean(gray_fft))
    window = np.outer(np.hanning(fft_size), np.hanning(fft_size)).astype(np.float32)
    spectrum = np.abs(np.fft.fftshift(np.fft.fft2(gray_fft * window)))

    cy = cx = fft_size // 2
    yy, xx = np.ogrid[:fft_size, :fft_size]
    dy = yy - cy
    dx = xx - cx
    rr = np.sqrt(dx * dx + dy * dy)
    # High/mid-frequency annulus excluding DC center and exact horizontal/vertical axes (frame edges)
    ring_mask = (rr >= fft_size * 0.08) & (rr <= fft_size * 0.48) & (np.abs(dx) > 2) & (np.abs(dy) > 2)
    hf_vals = spectrum[ring_mask]
    hf_median = float(np.median(hf_vals)) if hf_vals.size else 0.0
    hf_max = float(np.max(hf_vals)) if hf_vals.size else 0.0
    fft_peak_ratio = hf_max / (hf_median + 1e-6)

    # Sharpness via Laplacian variance on bounded grayscale
    scale = min(1.0, 1024.0 / max(1, max(width, height)))
    if scale < 1.0:
        gray_lap = cv2.resize(
            gray_full,
            (max(1, int(width * scale)), max(1, int(height * scale))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        gray_lap = gray_full
    laplacian_var = float(cv2.Laplacian(gray_lap, cv2.CV_64F).var())

    degradation_hints: list[str] = []
    if not is_color and (abs(b_mean - 128.0) > 4.0 or mean_sat > 12.0):
        degradation_hints.append("sepia_or_yellowed")
    if fft_peak_ratio > 25.0:
        degradation_hints.append("halftone_screen")
    if laplacian_var < 60.0:
        degradation_hints.append("soft_focus_or_blur")
    if min(width, height) < 600 or max(width, height) < 800:
        degradation_hints.append("low_resolution")

    return {
        "width": width,
        "height": height,
        "a_std": round(a_std, 3),
        "b_std": round(b_std, 3),
        "b_mean": round(b_mean, 3),
        "mean_sat": round(mean_sat, 3),
        "sat_frac": round(sat_frac, 4),
        "hue_dispersion": round(hue_dispersion, 4),
        "is_color": is_color,
        "fft_peak_ratio": round(fft_peak_ratio, 2),
        "laplacian_var": round(laplacian_var, 2),
        "degradation_hints": degradation_hints,
    }


def _metadata_blob(entry: dict[str, Any]) -> str:
    parts = [
        str(entry.get("rel_path") or ""),
        str(entry.get("title") or ""),
        str(entry.get("description") or ""),
        str(entry.get("source") or ""),
        str(entry.get("kind") or ""),
    ]
    tags = entry.get("tags")
    if isinstance(tags, list):
        parts.extend(str(t) for t in tags)
    elif isinstance(tags, str):
        parts.append(tags)
    return " ".join(parts)


def classify_photo_entry(entry: dict[str, Any], image_path: Path | None = None) -> dict[str, Any]:
    """Classify a single photo manifest entry into one of the 7 canonical categories."""
    explicit_cat = str(entry.get("category") or "").strip()
    blob = _metadata_blob(entry)
    metrics: dict[str, Any] = {}
    if image_path is not None and image_path.is_file():
        metrics = analyze_image_metrics(image_path)

    if explicit_cat in CATEGORIES:
        category = explicit_cat
    elif _ARCHIVAL_DOC_RE.search(blob):
        category = "archival_document"
    elif _ARTWORK_ARTIFACT_RE.search(blob):
        category = "artwork_or_artifact"
    elif _GRAVE_MEMORIAL_RE.search(blob):
        category = "grave_or_memorial"
    elif _WIKIMEDIA_NOTABLE_RE.search(blob):
        category = "notable_wikimedia_photo"
    elif _HISTORICAL_SCENE_RE.search(blob):
        category = "historical_scene_photo"
    elif metrics.get("is_color"):
        category = "modern_color_photo"
    else:
        category = "family_historical_photo"

    blocked = category in BLOCKED_CATEGORIES
    eligible = not blocked and category != "modern_color_photo"
    return {
        "rin": entry["rin"],
        "rel_path": entry["rel_path"],
        "category": category,
        "blocked": blocked,
        "eligible": eligible,
        "degradation_hints": list(metrics.get("degradation_hints") or []),
        "metrics": {k: v for k, v in metrics.items() if k != "degradation_hints"},
    }


def build_inventory(
    archive_root: Path,
    media_manifest_path: Path,
    rins: list[str] | None = None,
) -> dict[str, Any]:
    """Classify images under `media/photos/` listed in `media_manifest.json` (optionally scoped to `rins`)."""
    entries = load_media_manifest(media_manifest_path)
    rin_filter = set(rins) if rins else None
    items: list[dict[str, Any]] = []
    counts: dict[str, int] = {cat: 0 for cat in CATEGORIES}

    for entry in entries:
        if not _is_photo_under_media_photos(entry["rel_path"]):
            continue
        if rin_filter is not None and entry["rin"] not in rin_filter:
            continue
        img_path = resolve_archive_path(archive_root, entry["rel_path"])
        classified = classify_photo_entry(entry, img_path if img_path.is_file() else None)
        classified["exists"] = img_path.is_file()
        counts[classified["category"]] += 1
        items.append(classified)

    return {
        "archive_root": str(archive_root),
        "manifest": str(media_manifest_path),
        "total_photos": len(items),
        "blocked_count": sum(1 for i in items if i["blocked"]),
        "eligible_count": sum(1 for i in items if i["eligible"]),
        "counts_by_category": counts,
        "items": items,
    }


def _fft_descreen_gray(gray: Any, np: Any) -> Any:
    """Attenuate periodic high-frequency halftone peaks in 2D FFT magnitude."""
    h, w = gray.shape
    f = np.fft.fftshift(np.fft.fft2(gray.astype(np.float32)))
    mag = np.abs(f)
    cy, cx = h // 2, w // 2
    yy, xx = np.ogrid[:h, :w]
    dy = yy - cy
    dx = xx - cx
    rr = np.sqrt(dx * dx + dy * dy)
    min_dim = min(h, w)
    ring = (rr >= min_dim * 0.08) & (np.abs(dx) > 2) & (np.abs(dy) > 2)
    if np.any(ring):
        med = float(np.median(mag[ring]))
        threshold = med * 12.0
        peaks = ring & (mag > threshold)
        if np.any(peaks):
            # Attenuate peak amplitudes down to local median level while preserving phase
            scale = np.ones_like(mag)
            scale[peaks] = med / (mag[peaks] + 1e-6)
            f = f * scale
    restored = np.real(np.fft.ifft2(np.fft.ifftshift(f)))
    return np.clip(restored, 0, 255).astype(np.uint8)


def _baseline_restore_image(image_path: Path, descreen: bool) -> tuple[Any, list[str]]:
    """Run deterministic OpenCV baseline restoration on a single image, returning (PIL.Image, steps)."""
    Image, ImageOps, np, cv2 = _require_imaging_deps()
    steps: list[str] = []

    with Image.open(image_path) as im:
        im_norm = ImageOps.exif_transpose(im).convert("RGB")
        rgb = np.asarray(im_norm, dtype=np.uint8)

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    steps.append("monochrome_neutralize")

    if descreen:
        gray = _fft_descreen_gray(gray, np)
        steps.append("fft_halftone_descreen")

    denoised = cv2.fastNlMeansDenoising(gray, None, h=6, templateWindowSize=7, searchWindowSize=21)
    steps.append("nlm_denoise")

    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    contrasted = clahe.apply(denoised)
    steps.append("clahe")

    blurred = cv2.GaussianBlur(contrasted, (0, 0), 1.2)
    sharpened = cv2.addWeighted(contrasted, 1.25, blurred, -0.25, 0)
    steps.append("unsharp_mask")

    neutral_rgb = cv2.cvtColor(sharpened, cv2.COLOR_GRAY2RGB)
    return Image.fromarray(neutral_rgb, mode="RGB"), steps


def _output_stem_for_item(rel_path: str, rin: str, stem_counts: Counter[str]) -> str:
    stem = Path(rel_path).stem
    if stem_counts.get(stem, 0) > 1:
        safe_rin = re.sub(r"[^A-Za-z0-9_-]+", "_", rin).strip("_") or "item"
        return f"{stem}_{safe_rin}"
    return stem


def _count_manifest_photo_stems(media_manifest_path: Path) -> Counter[str]:
    """Count photo filename stems across the full unfiltered manifest so single-RIN and batch runs agree."""
    return Counter(
        Path(entry["rel_path"]).stem
        for entry in load_media_manifest(media_manifest_path)
        if _is_photo_under_media_photos(entry["rel_path"])
    )


def _select_targets(
    inventory: dict[str, Any],
    rins: list[str] | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Select target items from inventory, enforcing hard safety guard on blocked categories."""
    by_rin = {item["rin"]: item for item in inventory["items"]}
    if rins:
        selected: list[dict[str, Any]] = []
        for rin in rins:
            if rin not in by_rin:
                raise ValueError(f"RIN not found in photo inventory: {rin}")
            item = by_rin[rin]
            if item["category"] in BLOCKED_CATEGORIES:
                raise ValueError(
                    f"Refusing to restore blocked category '{item['category']}' for RIN {rin} ({item['rel_path']})"
                )
            selected.append(item)
        return selected, []

    selected = [item for item in inventory["items"] if item["eligible"]]
    skipped = [item for item in inventory["items"] if not item["eligible"]]
    return selected, skipped


def run_baseline(
    archive_root: Path,
    media_manifest_path: Path,
    out_dir: Path,
    rins: list[str] | None = None,
    descreen: str = "auto",
    ext: str = "webp",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Run deterministic local OpenCV baseline restoration with sidecar JSON provenance."""
    if descreen not in {"auto", "on", "off"}:
        raise ValueError(f"Unsupported descreen mode: {descreen}")
    if ext not in {"webp", "png"}:
        raise ValueError(f"Unsupported output extension: {ext}")

    inventory = build_inventory(archive_root, media_manifest_path, rins=rins)
    targets, skipped = _select_targets(inventory, rins)
    stem_counts = _count_manifest_photo_stems(media_manifest_path)
    processed: list[dict[str, Any]] = []

    for item in targets:
        src_path = resolve_archive_path(archive_root, item["rel_path"])
        if not src_path.is_file():
            raise FileNotFoundError(f"Source photo missing on disk: {src_path}")
        source_sha256 = compute_sha256(src_path)
        do_descreen = descreen == "on" or (descreen == "auto" and "halftone_screen" in item["degradation_hints"])
        planned_steps = ["monochrome_neutralize"]
        if do_descreen:
            planned_steps.append("fft_halftone_descreen")
        planned_steps.extend(["nlm_denoise", "clahe", "unsharp_mask"])

        out_stem = _output_stem_for_item(item["rel_path"], item["rin"], stem_counts)
        out_path = out_dir / f"{out_stem}.{ext}"
        sidecar_path = out_dir / f"{out_stem}.{ext}.json"

        record: dict[str, Any] = {
            "rin": item["rin"],
            "category": item["category"],
            "source_rel_path": item["rel_path"],
            "source_sha256": source_sha256,
            "steps": planned_steps,
            "output_path": str(out_path),
            "sidecar_path": str(sidecar_path),
            "dry_run": dry_run,
        }

        if not dry_run:
            restored_im, actual_steps = _baseline_restore_image(src_path, descreen=do_descreen)
            encoded = _encode_pil_image(restored_im, ext=ext)
            _atomic_write_bytes(out_path, encoded["data"])

            provenance = {
                "pipeline": "baseline_opencv",
                "rin": item["rin"],
                "category": item["category"],
                "source_rel_path": item["rel_path"],
                "source_sha256": source_sha256,
                "steps": actual_steps,
                "created_at": _utc_now_iso(),
                "output_sha256": encoded["sha256"],
                "width": encoded["width"],
                "height": encoded["height"],
                "bytes": encoded["bytes"],
            }
            _atomic_write_json(sidecar_path, provenance)
            record["steps"] = actual_steps
            record["output_sha256"] = provenance["output_sha256"]
            record["created_at"] = provenance["created_at"]
            log.info("Baseline restored %s -> %s (%s)", item["rin"], out_path, ", ".join(actual_steps))

        processed.append(record)

    return {
        "pipeline": "baseline_opencv",
        "dry_run": dry_run,
        "processed_count": len(processed),
        "skipped_count": len(skipped),
        "processed": processed,
        "skipped": [{"rin": s["rin"], "category": s["category"], "blocked": s["blocked"]} for s in skipped],
    }


def _create_genai_client() -> Any:
    try:
        genai: Any = importlib.import_module("google.genai")
    except ImportError as exc:
        raise RuntimeError(
            "Gemini restoration requires `google-genai` (install with `uv sync --extra restoration`)"
        ) from exc
    try:
        genai_types: Any = importlib.import_module("google.genai.types")
        http_opts = genai_types.HttpOptions(timeout=120_000)
        return genai.Client(http_options=http_opts)
    except Exception:
        return genai.Client()


def _extract_image_bytes_from_response(response: Any) -> bytes:
    """Extract inline image bytes from a google-genai generate_content response."""
    all_parts: list[Any] = []
    finish_reasons: list[str] = []
    for cand in getattr(response, "candidates", None) or []:
        fr = getattr(cand, "finish_reason", None)
        if fr is not None:
            finish_reasons.append(str(fr))
        content = getattr(cand, "content", None)
        all_parts.extend(getattr(content, "parts", None) or [])
    all_parts.extend(getattr(response, "parts", None) or [])
    text_snippets: list[str] = []
    for part in all_parts:
        inline_data = getattr(part, "inline_data", None)
        data = getattr(inline_data, "data", None) if inline_data is not None else None
        if isinstance(data, bytes) and data:
            return data
        txt = getattr(part, "text", None)
        if isinstance(txt, str) and txt.strip():
            text_snippets.append(txt.strip()[:200])
    detail_bits: list[str] = []
    if finish_reasons:
        detail_bits.append(f"finish_reasons={finish_reasons}")
    if text_snippets:
        detail_bits.append(f"text={text_snippets[0]!r}")
    detail = f" ({'; '.join(detail_bits)})" if detail_bits else ""
    raise RuntimeError(f"Gemini response did not contain any inline image data{detail}")


def _encode_pil_image(
    im: Any,
    *,
    ext: str = "webp",
    max_edge: int | None = None,
    quality: int = PROMOTE_WEBP_QUALITY,
) -> dict[str, Any]:
    """Resize an RGB PIL image (optional max_edge), encode in memory, and return bytes + metadata + SHA-256."""
    from PIL import Image

    out_im = im.convert("RGB")
    if max_edge is not None:
        w, h = out_im.size
        long_edge = max(w, h)
        if long_edge > max_edge:
            ratio = max_edge / float(long_edge)
            out_im = out_im.resize((max(1, round(w * ratio)), max(1, round(h * ratio))), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    if ext == "webp":
        out_im.save(buf, format="WEBP", quality=quality, method=6)
    else:
        out_im.save(buf, format="PNG")
    data = buf.getvalue()
    return {
        "data": data,
        "width": out_im.width,
        "height": out_im.height,
        "bytes": len(data),
        "sha256": compute_sha256_bytes(data),
    }


def _encode_image_bytes(raw_bytes: bytes, ext: str) -> tuple[bytes, int, int]:
    """Normalize raw image bytes into target format (`webp` or `png`) in memory."""
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(raw_bytes)) as im:
        encoded = _encode_pil_image(ImageOps.exif_transpose(im), ext=ext)
        return encoded["data"], encoded["width"], encoded["height"]


def _invoke_gemini_edit(
    client: Any,
    model: str,
    image_bytes: bytes,
    mime_type: str,
    prompt: str,
    *,
    retries: int = 3,
) -> bytes:
    """Send an image-editing request through a shared genai.Client with transient retry/backoff."""
    log.info(
        "Calling Gemini image edit: model=%s mime=%s input_bytes=%s prompt_chars=%s",
        model,
        mime_type,
        len(image_bytes),
        len(prompt),
    )
    attempts = max(1, retries)
    try:
        genai_types: Any = importlib.import_module("google.genai.types")
        image_part: Any = genai_types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
        req_contents: list[Any] = [prompt, image_part]
        req_config: Any = genai_types.GenerateContentConfig(response_modalities=["IMAGE"])
    except ImportError:
        req_contents = [prompt, {"mime_type": mime_type, "data": image_bytes}]
        req_config = None

    for attempt in range(attempts):
        try:
            if req_config is not None:
                response = client.models.generate_content(model=model, contents=req_contents, config=req_config)
            else:
                response = client.models.generate_content(model=model, contents=req_contents)
            out_bytes = _extract_image_bytes_from_response(response)
            log.info("Received Gemini image edit response: model=%s output_bytes=%s", model, len(out_bytes))
            return out_bytes
        except Exception as exc:
            code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
            is_retryable = code in RETRYABLE_STATUS_CODES
            log.warning(
                "Gemini image edit failed (attempt %s/%s, code=%s): %s",
                attempt + 1,
                attempts,
                code,
                exc,
            )
            if is_retryable and attempt + 1 < attempts:
                time.sleep(1.5 * (attempt + 1))
                continue
            if isinstance(exc, (RuntimeError, ValueError, OSError)):
                raise
            raise RuntimeError(f"Gemini API error (code={code}): {exc}") from exc
    raise AssertionError("unreachable")


def _mime_for_path(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if suffix == ".webp":
        return "image/webp"
    if suffix in {".tif", ".tiff"}:
        return "image/tiff"
    return "image/png"


def run_restore(
    archive_root: Path,
    media_manifest_path: Path,
    out_dir: Path,
    rins: list[str] | None = None,
    mode: str = "both",
    model: str = DEFAULT_MODEL,
    ext: str = "webp",
    dry_run: bool = False,
    client: Any = None,
) -> dict[str, Any]:
    """Run two-step Gemini / Nano Banana restoration (Pass 1 monochrome -> Pass 2 delicate colorization)."""
    if mode not in {"restored", "colorized", "both"}:
        raise ValueError(f"Unsupported restore mode: {mode}")
    if ext not in {"webp", "png"}:
        raise ValueError(f"Unsupported output extension: {ext}")

    inventory = build_inventory(archive_root, media_manifest_path, rins=rins)
    targets, skipped = _select_targets(inventory, rins)
    stem_counts = _count_manifest_photo_stems(media_manifest_path)

    # Reuse a single genai.Client across the entire batch (created only when executing real calls)
    shared_client = client
    if not dry_run and targets and shared_client is None:
        shared_client = _create_genai_client()

    processed: list[dict[str, Any]] = []
    for item in targets:
        src_path = resolve_archive_path(archive_root, item["rel_path"])
        if not src_path.is_file():
            raise FileNotFoundError(f"Source photo missing on disk: {src_path}")
        source_sha256 = compute_sha256(src_path)
        stem = _output_stem_for_item(item["rel_path"], item["rin"], stem_counts)

        restored_path = out_dir / "restored" / f"{stem}.{ext}"
        colorized_path = out_dir / "colorized" / f"{stem}.{ext}"

        entry_result: dict[str, Any] = {
            "rin": item["rin"],
            "category": item["category"],
            "source_rel_path": item["rel_path"],
            "source_sha256": source_sha256,
            "model": model,
            "mode": mode,
            "dry_run": dry_run,
            "outputs": {},
        }

        if dry_run:
            if mode in {"restored", "both"}:
                entry_result["outputs"]["restored"] = str(restored_path)
            if mode in {"colorized", "both"}:
                entry_result["outputs"]["colorized"] = str(colorized_path)
            processed.append(entry_result)
            continue

        src_bytes = src_path.read_bytes()
        src_mime = _mime_for_path(src_path)
        pass1_bytes: bytes | None = None
        pass1_mime = "image/webp" if ext == "webp" else "image/png"

        if mode in {"restored", "both"}:
            raw_p1 = _invoke_gemini_edit(shared_client, model, src_bytes, src_mime, PASS1_RESTORE_PROMPT)
            encoded_p1, w1, h1 = _encode_image_bytes(raw_p1, ext)
            _atomic_write_bytes(restored_path, encoded_p1)
            p1_sha = compute_sha256_bytes(encoded_p1)
            _atomic_write_json(
                restored_path.with_suffix(restored_path.suffix + ".json"),
                {
                    "pipeline": "gemini_restore_pass1",
                    "rin": item["rin"],
                    "category": item["category"],
                    "source_rel_path": item["rel_path"],
                    "source_sha256": source_sha256,
                    "model": model,
                    "created_at": _utc_now_iso(),
                    "output_sha256": p1_sha,
                    "width": w1,
                    "height": h1,
                    "bytes": len(encoded_p1),
                },
            )
            pass1_bytes = encoded_p1
            entry_result["outputs"]["restored"] = {
                "path": str(restored_path),
                "sha256": p1_sha,
                "width": w1,
                "height": h1,
                "bytes": len(encoded_p1),
            }

        if mode in {"colorized", "both"}:
            # Pass 2 always builds from Pass 1 monochrome output when available
            if pass1_bytes is not None:
                p2_input, p2_mime = pass1_bytes, pass1_mime
            elif restored_path.is_file():
                p2_input, p2_mime = restored_path.read_bytes(), pass1_mime
            else:
                p2_input, p2_mime = src_bytes, src_mime

            raw_p2 = _invoke_gemini_edit(shared_client, model, p2_input, p2_mime, PASS2_COLORIZE_PROMPT)
            encoded_p2, w2, h2 = _encode_image_bytes(raw_p2, ext)
            _atomic_write_bytes(colorized_path, encoded_p2)
            p2_sha = compute_sha256_bytes(encoded_p2)
            _atomic_write_json(
                colorized_path.with_suffix(colorized_path.suffix + ".json"),
                {
                    "pipeline": "gemini_colorize_pass2",
                    "rin": item["rin"],
                    "category": item["category"],
                    "source_rel_path": item["rel_path"],
                    "source_sha256": source_sha256,
                    "built_from_pass1": pass1_bytes is not None or restored_path.is_file(),
                    "model": model,
                    "created_at": _utc_now_iso(),
                    "output_sha256": p2_sha,
                    "width": w2,
                    "height": h2,
                    "bytes": len(encoded_p2),
                },
            )
            entry_result["outputs"]["colorized"] = {
                "path": str(colorized_path),
                "sha256": p2_sha,
                "width": w2,
                "height": h2,
                "bytes": len(encoded_p2),
            }

        processed.append(entry_result)

    return {
        "pipeline": "gemini_two_step",
        "model": model,
        "mode": mode,
        "dry_run": dry_run,
        "processed_count": len(processed),
        "skipped_count": len(skipped),
        "processed": processed,
        "skipped": [{"rin": s["rin"], "category": s["category"], "blocked": s["blocked"]} for s in skipped],
    }


def _qa_img_src(raw_path: str, html_dir: Path) -> str:
    """Convert a filesystem path to a POSIX path relative to `html_dir` (for cross-platform HTML img src)."""
    if not raw_path:
        return ""
    if raw_path.startswith(("data:", "http://", "https://", "file://")):
        return raw_path
    p = Path(raw_path)
    if p.is_absolute() or p.exists():
        try:
            rel = os.path.relpath(p.resolve(), html_dir.resolve())
            return Path(rel).as_posix()
        except ValueError:
            return p.resolve().as_uri()
    return raw_path.replace("\\", "/")


def render_qa_comparison_html(
    items: list[dict[str, Any]],
    out_html: Path,
    title: str = "Photo Restoration Visual QA",
) -> Path:
    """Generate a static side-by-side HTML visual QA page (Original | Restored | Colorized) before promotion."""
    safe_title = html.escape(title)
    html_dir = out_html.parent.resolve()
    rows: list[str] = []
    for item in items:
        rin = html.escape(str(item.get("rin") or ""))
        cat = html.escape(str(item.get("category") or ""))
        orig = html.escape(_qa_img_src(str(item.get("original_path") or item.get("source_rel_path") or ""), html_dir))
        rest = html.escape(_qa_img_src(str(item.get("restored_path") or ""), html_dir))
        col = html.escape(_qa_img_src(str(item.get("colorized_path") or ""), html_dir))
        cols = [f"<figure><img src='{orig}' alt='Original {rin}'><figcaption>Original</figcaption></figure>"]
        if rest:
            cols.append(
                f"<figure><img src='{rest}' alt='Restored {rin}'><figcaption>Restored (Pass 1)</figcaption></figure>"
            )
        if col:
            cols.append(
                f"<figure><img src='{col}' alt='Colorized {rin}'><figcaption>Colorized (Pass 2)</figcaption></figure>"
            )
        rows.append(
            f"<section class='qa-item'><h2>{rin} <span class='tag'>{cat}</span></h2>"
            f"<div class='grid'>{''.join(cols)}</div></section>"
        )

    csp = "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:;"
    favicon_svg = (
        "data:image/svg+xml,"
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'>"
        "<circle cx='8' cy='8' r='7' fill='%231b4965'/></svg>"
    )
    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta http-equiv="Content-Security-Policy" content="{csp}">
<link rel="icon" href="{favicon_svg}">
<title>{safe_title}</title>
<style>
  :root {{
    color-scheme: light;
    --bg: #f7f5f0;
    --surface: #ffffff;
    --ink: #182028;
    --muted: #55616d;
    --line: #dcd7cc;
    --tag-bg: #e8eef5;
    --tag-ink: #1f3347;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      color-scheme: dark;
      --bg: #11171f;
      --surface: #18212c;
      --ink: #ebf1f7;
      --muted: #a9b6c4;
      --line: #2b3847;
      --tag-bg: #243446;
      --tag-ink: #cfe2f5;
    }}
  }}
  *, *::before, *::after {{ box-sizing: border-box; }}
  body {{
    font-family: system-ui, -apple-system, sans-serif;
    margin: 1.5rem;
    background: var(--bg);
    color: var(--ink);
    line-height: 1.48;
  }}
  main {{ max-width: 1280px; margin: 0 auto; }}
  .qa-item {{
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 1rem;
    margin-bottom: 1.25rem;
  }}
  .tag {{
    font-size: 0.8rem;
    background: var(--tag-bg);
    color: var(--tag-ink);
    padding: 0.15rem 0.5rem;
    border-radius: 4px;
    display: inline-block;
  }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(min(260px, 100%), 1fr)); gap: 1rem; }}
  figure {{ margin: 0; text-align: center; min-width: 0; }}
  img {{
    display: block;
    margin: 0 auto;
    max-width: 100%;
    height: auto;
    border: 1px solid var(--line);
    border-radius: 4px;
  }}
  figcaption {{ font-size: 0.85rem; color: var(--muted); margin-top: 0.35rem; }}
  @media (max-width: 480px) {{
    body {{ margin: 0.75rem; }}
    .qa-item {{ padding: 0.75rem; }}
  }}
</style>
</head>
<body>
<main>
<h1>{safe_title}</h1>
<p>Verify facial identity, grain fidelity, and period-accurate colors before running <code>promote</code>.</p>
{"".join(rows)}
</main>
</body>
</html>
"""
    _atomic_write_bytes(out_html, doc.encode("utf-8"))
    return out_html


def _encode_bounded_webp_in_memory(
    image_path: Path,
    max_edge: int,
    quality: int = PROMOTE_WEBP_QUALITY,
) -> dict[str, Any]:
    """Resize image to max_edge, encode as WebP in BytesIO, and return bytes + metadata + SHA-256."""
    from PIL import Image, ImageOps

    with Image.open(image_path) as im:
        return _encode_pil_image(ImageOps.exif_transpose(im), ext="webp", max_edge=max_edge, quality=quality)


def _load_or_init_restoration_manifest(manifest_path: Path) -> dict[str, Any]:
    if manifest_path.is_file():
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"Invalid restoration manifest JSON object: {manifest_path}")
        data.setdefault("schema_version", SCHEMA_VERSION)
        data.setdefault("default_view", DEFAULT_VIEW)
        data.setdefault("entries", {})
        return data
    return {
        "schema_version": SCHEMA_VERSION,
        "default_view": DEFAULT_VIEW,
        "entries": {},
    }


def _find_staged_variant(staging_dir: Path, variant: str, stem: str) -> Path | None:
    for ext in (".webp", ".png", ".jpg", ".jpeg"):
        candidate = staging_dir / variant / f"{stem}{ext}"
        if candidate.is_file():
            return candidate
    if variant == "restored":
        for ext in (".webp", ".png", ".jpg", ".jpeg"):
            flat = staging_dir / f"{stem}{ext}"
            if flat.is_file():
                return flat
    return None


def promote_restorations(
    archive_root: Path,
    media_manifest_path: Path,
    restoration_manifest_path: Path,
    staging_dir: Path | None = None,
    rins: list[str] | None = None,
    restored_file: Path | None = None,
    colorized_file: Path | None = None,
    model: str = DEFAULT_MODEL,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Promote human-approved restored/colorized images into `media/restored/` & `media/colorized/` WebP."""
    inventory = build_inventory(archive_root, media_manifest_path, rins=rins)
    by_rin = {item["rin"]: item for item in inventory["items"]}
    stem_counts = _count_manifest_photo_stems(media_manifest_path)
    manifest = _load_or_init_restoration_manifest(restoration_manifest_path)

    target_rins = rins if rins else list(by_rin.keys())
    if (restored_file or colorized_file) and len(target_rins) != 1:
        raise ValueError("--restored and --colorized explicit file overrides require exactly one --rin")

    promoted: list[dict[str, Any]] = []
    for rin in target_rins:
        if rin not in by_rin:
            raise ValueError(f"RIN not found in photo inventory: {rin}")
        item = by_rin[rin]
        if item["category"] in BLOCKED_CATEGORIES:
            if rins:
                raise ValueError(
                    f"Refusing to promote blocked category '{item['category']}' for RIN {rin} ({item['rel_path']})"
                )
            continue

        src_path = resolve_archive_path(archive_root, item["rel_path"])
        if not src_path.is_file():
            raise FileNotFoundError(f"Canonical original missing on disk: {src_path}")
        stem = _output_stem_for_item(item["rel_path"], rin, stem_counts)

        cand_restored = restored_file or (
            _find_staged_variant(staging_dir, "restored", stem) if staging_dir is not None else None
        )
        cand_colorized = colorized_file or (
            _find_staged_variant(staging_dir, "colorized", stem) if staging_dir is not None else None
        )
        if cand_restored is None and cand_colorized is None:
            if rins:
                raise FileNotFoundError(f"No staged restored or colorized image found for RIN {rin} ({stem})")
            continue

        source_sha256 = compute_sha256(src_path)
        src_metrics = item.get("metrics") or {}
        entry_payload: dict[str, Any] = {
            "rin": rin,
            "category": item["category"],
            "source_rel_path": item["rel_path"],
            "source_sha256": source_sha256,
            "source_width": src_metrics.get("width"),
            "source_height": src_metrics.get("height"),
            "model": model,
            "approved_at": _utc_now_iso(),
        }

        writes: list[tuple[Path, bytes]] = []
        for variant, cand_path in (("restored", cand_restored), ("colorized", cand_colorized)):
            if cand_path is None:
                continue
            encoded = _encode_bounded_webp_in_memory(cand_path, PROMOTE_MAX_EDGE, PROMOTE_WEBP_QUALITY)
            rel_dest = f"media/{variant}/{stem}.webp"
            dest_path = resolve_archive_path(archive_root, rel_dest)
            writes.append((dest_path, encoded["data"]))
            entry_payload[variant] = {
                "rel_path": rel_dest,
                "width": encoded["width"],
                "height": encoded["height"],
                "bytes": encoded["bytes"],
                "sha256": encoded["sha256"],
            }

        if not dry_run:
            for dest_path, raw_bytes in writes:
                _atomic_write_bytes(dest_path, raw_bytes)
            manifest["entries"][rin] = entry_payload
            log.info("Promoted %s (%s)", rin, ", ".join(k for k in ("restored", "colorized") if k in entry_payload))

        promoted.append(entry_payload)

    if not dry_run and promoted:
        _atomic_write_json(restoration_manifest_path, manifest)

    return {
        "dry_run": dry_run,
        "promoted_count": len(promoted),
        "manifest_path": str(restoration_manifest_path),
        "promoted": promoted,
    }


def _parse_crop_box(
    position: Any,
    width: int,
    height: int,
    *,
    source_width: int | None = None,
    source_height: int | None = None,
) -> tuple[int, int, int, int]:
    """Convert a crop box (normalized [x1,y1,x2,y2], pixel [x1,y1,x2,y2], or dict) into clamped pixel coords.

    When `source_width`/`source_height` differ from `(width, height)` (e.g. parent downscaled by `promote`),
    pixel-coordinate crop boxes authored against the original scan are scaled proportionally.
    """
    if isinstance(position, dict):
        if all(k in position for k in ("left", "top", "right", "bottom")):
            vals = [
                float(position["left"]),
                float(position["top"]),
                float(position["right"]),
                float(position["bottom"]),
            ]
        elif all(k in position for k in ("x", "y", "w", "h")):
            x, y, w, h = float(position["x"]), float(position["y"]), float(position["w"]), float(position["h"])
            vals = [x, y, x + w, y + h]
        elif all(k in position for k in ("x1", "y1", "x2", "y2")):
            vals = [float(position["x1"]), float(position["y1"]), float(position["x2"]), float(position["y2"])]
        else:
            raise ValueError(f"Unsupported crop position dict keys: {sorted(position.keys())}")
    elif isinstance(position, (list, tuple)) and len(position) == 4:
        vals = [float(v) for v in position]
    else:
        raise ValueError(f"Unsupported crop position format: {position!r}")

    # Normalized coordinates when all values are within [0, 1]
    if all(0.0 <= v <= 1.0 for v in vals):
        x1 = int(round(vals[0] * width))
        y1 = int(round(vals[1] * height))
        x2 = int(round(vals[2] * width))
        y2 = int(round(vals[3] * height))
    else:
        sx = (width / float(source_width)) if (source_width and source_width > 0) else 1.0
        sy = (height / float(source_height)) if (source_height and source_height > 0) else 1.0
        x1 = int(round(vals[0] * sx))
        y1 = int(round(vals[1] * sy))
        x2 = int(round(vals[2] * sx))
        y2 = int(round(vals[3] * sy))

    x1 = max(0, min(width - 1, x1))
    y1 = max(0, min(height - 1, y1))
    x2 = max(x1 + 1, min(width, x2))
    y2 = max(y1 + 1, min(height, y2))
    return (x1, y1, x2, y2)


def _crop_and_encode_webp(
    source_path: Path,
    position: Any,
    max_edge: int = CUTOUT_MAX_EDGE,
    *,
    source_width: int | None = None,
    source_height: int | None = None,
) -> dict[str, Any]:
    """Crop a promoted parent image by `position`, bound to `max_edge`, and encode WebP in memory."""
    Image, ImageOps, _, _ = _require_imaging_deps()

    with Image.open(source_path) as im:
        im_norm = ImageOps.exif_transpose(im).convert("RGB")
        box = _parse_crop_box(
            position,
            im_norm.width,
            im_norm.height,
            source_width=source_width,
            source_height=source_height,
        )
        return _encode_pil_image(im_norm.crop(box), ext="webp", max_edge=max_edge, quality=PROMOTE_WEBP_QUALITY)


def sync_cutouts(
    archive_root: Path,
    media_manifest_path: Path,
    restoration_manifest_path: Path,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Derive restored/colorized avatar cutouts (max 512x512 WebP) from promoted parent photos."""
    Image, ImageOps, _, _ = _require_imaging_deps()
    media_entries = load_media_manifest(media_manifest_path)
    media_by_rin = {e["rin"]: e for e in media_entries}
    manifest = _load_or_init_restoration_manifest(restoration_manifest_path)
    restored_entries: dict[str, Any] = manifest["entries"]

    # Collect (cutout_rin, parent_rin, position, cutout_rel_path) specs from both parent.crops[] and child.parent_rin
    cutout_specs: dict[str, dict[str, Any]] = {}
    for entry in media_entries:
        parent_rin = entry["rin"]
        crops = entry.get("crops")
        if isinstance(crops, list):
            for crop in crops:
                if not isinstance(crop, dict) or "position" not in crop:
                    continue
                crop_rin = str(crop.get("rin") or crop.get("cutout_rin") or "").strip()
                if not crop_rin:
                    continue
                crop_entry = media_by_rin.get(crop_rin, {})
                crop_rel = normalize_photo_rel_path(
                    str(crop.get("rel_path") or crop.get("path") or crop_entry.get("rel_path") or "")
                )
                cutout_specs[crop_rin] = {
                    "rin": crop_rin,
                    "parent_rin": parent_rin,
                    "position": crop["position"],
                    "source_rel_path": crop_rel,
                }

    for entry in media_entries:
        p_rin = str(entry.get("parent_rin") or "").strip()
        if not p_rin:
            continue
        c_rin = entry["rin"]
        if c_rin in cutout_specs:
            if not cutout_specs[c_rin]["source_rel_path"]:
                cutout_specs[c_rin]["source_rel_path"] = entry["rel_path"]
            continue
        pos = entry.get("position")
        if pos is not None:
            cutout_specs[c_rin] = {
                "rin": c_rin,
                "parent_rin": p_rin,
                "position": pos,
                "source_rel_path": entry["rel_path"],
            }

    all_stems = Counter(Path(str(me.get("rel_path") or "")).stem for me in media_entries)
    parent_dims_cache: dict[str, tuple[int | None, int | None]] = {}

    def _oriented_size(img_path: Path) -> tuple[int, int]:
        with Image.open(img_path) as pim:
            w, h = pim.size
            orient = pim.getexif().get(274, 1)
            return (h, w) if orient in (5, 6, 7, 8) else (w, h)

    synced: list[dict[str, Any]] = []
    for c_rin, spec in sorted(cutout_specs.items()):
        p_rin = spec["parent_rin"]
        parent_rest = restored_entries.get(p_rin)
        if not isinstance(parent_rest, dict):
            continue
        if parent_rest.get("category") in BLOCKED_CATEGORIES:
            continue

        cutout_rel = spec["source_rel_path"]
        if not cutout_rel:
            continue
        cutout_src_path = resolve_archive_path(archive_root, cutout_rel)
        if not cutout_src_path.is_file():
            raise FileNotFoundError(f"Cutout source file missing on disk: {cutout_src_path}")
        cutout_stem = _output_stem_for_item(cutout_rel, c_rin, all_stems)
        cutout_sha = compute_sha256(cutout_src_path)

        if p_rin not in parent_dims_cache:
            pw, ph = parent_rest.get("source_width"), parent_rest.get("source_height")
            if isinstance(pw, int) and isinstance(ph, int):
                parent_dims_cache[p_rin] = (pw, ph)
            else:
                parent_src_rel = str(parent_rest.get("source_rel_path") or "")
                parent_src_path = resolve_archive_path(archive_root, parent_src_rel) if parent_src_rel else None
                parent_dims_cache[p_rin] = (
                    _oriented_size(parent_src_path)
                    if parent_src_path is not None and parent_src_path.is_file()
                    else (None, None)
                )
        parent_orig_w, parent_orig_h = parent_dims_cache[p_rin]

        entry_payload: dict[str, Any] = {
            "rin": c_rin,
            "parent_rin": p_rin,
            "category": parent_rest["category"],
            "source_rel_path": cutout_rel,
            "source_sha256": cutout_sha,
            "model": parent_rest.get("model", DEFAULT_MODEL),
            "approved_at": _utc_now_iso(),
        }

        writes: list[tuple[Path, bytes]] = []
        for variant in ("restored", "colorized"):
            parent_var = parent_rest.get(variant)
            if not isinstance(parent_var, dict) or not parent_var.get("rel_path"):
                continue
            parent_var_path = resolve_archive_path(archive_root, parent_var["rel_path"])
            if not parent_var_path.is_file():
                continue
            cropped = _crop_and_encode_webp(
                parent_var_path,
                spec["position"],
                CUTOUT_MAX_EDGE,
                source_width=parent_orig_w if isinstance(parent_orig_w, int) else None,
                source_height=parent_orig_h if isinstance(parent_orig_h, int) else None,
            )
            rel_dest = f"media/{variant}/{cutout_stem}.webp"
            dest_path = resolve_archive_path(archive_root, rel_dest)
            writes.append((dest_path, cropped["data"]))
            entry_payload[variant] = {
                "rel_path": rel_dest,
                "width": cropped["width"],
                "height": cropped["height"],
                "bytes": cropped["bytes"],
                "sha256": cropped["sha256"],
            }

        if not writes:
            continue

        if not dry_run:
            for dest_path, raw_bytes in writes:
                _atomic_write_bytes(dest_path, raw_bytes)
            restored_entries[c_rin] = entry_payload
            log.info("Synced cutout %s from parent %s", c_rin, p_rin)

        synced.append(entry_payload)

    if not dry_run and synced:
        _atomic_write_json(restoration_manifest_path, manifest)

    return {
        "dry_run": dry_run,
        "synced_count": len(synced),
        "manifest_path": str(restoration_manifest_path),
        "synced": synced,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory", help="Classify photos under media/photos/ into 7 categories")
    p_inv.add_argument("--archive-root", type=Path, required=True, help="Root directory of the family archive")
    p_inv.add_argument("--manifest", type=Path, required=True, help="Path to media_manifest.json")
    p_inv.add_argument("--out", type=Path, default=None, help="Optional output JSON report path")

    p_base = sub.add_parser("baseline", help="Deterministic local OpenCV photo restoration")
    p_base.add_argument("--archive-root", type=Path, required=True, help="Root directory of the family archive")
    p_base.add_argument("--manifest", type=Path, required=True, help="Path to media_manifest.json")
    p_base.add_argument("--out-dir", type=Path, required=True, help="Output directory for baseline restorations")
    p_base.add_argument("--rin", action="append", default=[], help="Target specific photo RIN (repeatable)")
    p_base.add_argument("--descreen", choices=("auto", "on", "off"), default="auto", help="FFT halftone descreening")
    p_base.add_argument("--ext", choices=("webp", "png"), default="webp", help="Output image format")
    p_base.add_argument("--dry-run", action="store_true", help="Plan without writing files")

    p_rest = sub.add_parser("restore", help="Two-step Gemini / Nano Banana restoration & delicate colorization")
    p_rest.add_argument("--archive-root", type=Path, required=True, help="Root directory of the family archive")
    p_rest.add_argument("--manifest", type=Path, required=True, help="Path to media_manifest.json")
    p_rest.add_argument("--out-dir", type=Path, required=True, help="Staging directory for QA before promotion")
    p_rest.add_argument("--rin", action="append", default=[], help="Target specific photo RIN (repeatable)")
    p_rest.add_argument("--mode", choices=("restored", "colorized", "both"), default="both")
    p_rest.add_argument("--model", default=DEFAULT_MODEL, help="Gemini image editing model name")
    p_rest.add_argument("--ext", choices=("webp", "png"), default="webp", help="Staged output format")
    p_rest.add_argument("--qa-html", type=Path, default=None, help="Optional side-by-side QA HTML report path")
    p_rest.add_argument("--dry-run", action="store_true", help="Validate eligibility and plan without API calls")

    p_prom = sub.add_parser("promote", help="Promote human-approved restorations to media/restored & media/colorized")
    p_prom.add_argument("--archive-root", type=Path, required=True, help="Root directory of the family archive")
    p_prom.add_argument("--manifest", type=Path, required=True, help="Path to media_manifest.json")
    p_prom.add_argument("--restorations", type=Path, required=True, help="Path to restoration_manifest.json")
    p_prom.add_argument("--staging-dir", type=Path, default=None, help="Staging directory with restored/ & colorized/")
    p_prom.add_argument("--rin", action="append", default=[], help="Target specific photo RIN (repeatable)")
    p_prom.add_argument("--restored", type=Path, default=None, help="Approved restored image for single --rin")
    p_prom.add_argument("--colorized", type=Path, default=None, help="Approved colorized image for single --rin")
    p_prom.add_argument("--model", default=DEFAULT_MODEL, help="Model identifier to record in provenance")
    p_prom.add_argument("--dry-run", action="store_true", help="Validate and encode without writing files")

    p_cut = sub.add_parser("sync-cutouts", help="Derive restored/colorized avatar cutouts from promoted parent photos")
    p_cut.add_argument("--archive-root", type=Path, required=True, help="Root directory of the family archive")
    p_cut.add_argument("--manifest", type=Path, required=True, help="Path to media_manifest.json")
    p_cut.add_argument("--restorations", type=Path, required=True, help="Path to restoration_manifest.json")
    p_cut.add_argument("--dry-run", action="store_true", help="Plan cutout derivation without writing files")

    return parser


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "inventory":
            report = build_inventory(args.archive_root, args.manifest)
            encoded = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
            if args.out:
                _atomic_write_bytes(args.out, encoded.encode("utf-8"))
                log.info("Wrote photo inventory (%s photos) to %s", report["total_photos"], args.out)
            else:
                sys.stdout.write(encoded)
            return 0

        if args.command == "baseline":
            report = run_baseline(
                args.archive_root,
                args.manifest,
                args.out_dir,
                rins=args.rin or None,
                descreen=args.descreen,
                ext=args.ext,
                dry_run=args.dry_run,
            )
            sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            return 0

        if args.command == "restore":
            report = run_restore(
                args.archive_root,
                args.manifest,
                args.out_dir,
                rins=args.rin or None,
                mode=args.mode,
                model=args.model,
                ext=args.ext,
                dry_run=args.dry_run,
            )
            if args.qa_html and not args.dry_run:
                qa_items = []
                for p in report["processed"]:
                    outs = p.get("outputs") or {}
                    qa_items.append(
                        {
                            "rin": p["rin"],
                            "category": p["category"],
                            "original_path": str(resolve_archive_path(args.archive_root, p["source_rel_path"])),
                            "restored_path": outs.get("restored", {}).get("path", "")
                            if isinstance(outs.get("restored"), dict)
                            else "",
                            "colorized_path": outs.get("colorized", {}).get("path", "")
                            if isinstance(outs.get("colorized"), dict)
                            else "",
                        }
                    )
                render_qa_comparison_html(qa_items, args.qa_html)
            sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            return 0

        if args.command == "promote":
            report = promote_restorations(
                args.archive_root,
                args.manifest,
                args.restorations,
                staging_dir=args.staging_dir,
                rins=args.rin or None,
                restored_file=args.restored,
                colorized_file=args.colorized,
                model=args.model,
                dry_run=args.dry_run,
            )
            sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            return 0

        if args.command == "sync-cutouts":
            report = sync_cutouts(
                args.archive_root,
                args.manifest,
                args.restorations,
                dry_run=args.dry_run,
            )
            sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            return 0

        return 2
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        log.error("restore_photos failed: %s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
