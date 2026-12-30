from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from PIL import Image, ImageFilter

from scripts.restore_photos import (
    BLOCKED_CATEGORIES,
    DEFAULT_MODEL,
    PASS1_RESTORE_PROMPT,
    PASS2_COLORIZE_PROMPT,
    build_inventory,
    compute_sha256,
    main,
    promote_restorations,
    render_qa_comparison_html,
    run_baseline,
    run_restore,
    sync_cutouts,
)


def _save_array(path: Path, arr: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr.astype(np.uint8), mode="RGB").save(path, format="PNG")


def _make_bw_portrait(size: tuple[int, int] = (600, 800), sepia: bool = False) -> np.ndarray:
    """Create a synthetic crisp grayscale or sepia-toned portrait-like image."""
    h, w = size[1], size[0]
    yy, xx = np.mgrid[0:h, 0:w]
    # Smooth studio background with sharp geometric foreground details
    base = np.full((h, w), 140, dtype=np.float32)
    oval = ((xx - w * 0.5) / (w * 0.22)) ** 2 + ((yy - h * 0.42) / (h * 0.28)) ** 2 <= 1.0
    base[oval] = 205
    # High-contrast eye/collar edges so Laplacian variance is high (not blurry)
    base[int(h * 0.36) : int(h * 0.39), int(w * 0.42) : int(w * 0.46)] = 40
    base[int(h * 0.36) : int(h * 0.39), int(w * 0.54) : int(w * 0.58)] = 40
    base[int(h * 0.68) : int(h * 0.95), int(w * 0.28) : int(w * 0.72)] = 55
    rng = np.random.default_rng(42)
    grain = rng.normal(0, 8.0, size=(h, w))
    gray = np.clip(base + grain, 0, 255)
    if not sepia:
        return np.stack([gray, gray, gray], axis=-1)
    # Uniform warm sepia tone: narrow hue dispersion, small a_std
    r = np.clip(gray * 1.08 + 12, 0, 255)
    g = np.clip(gray * 0.98 + 4, 0, 255)
    b = np.clip(gray * 0.80 - 6, 0, 255)
    return np.stack([r, g, b], axis=-1)


def _make_warm_modern_color_photo(size: tuple[int, int] = (600, 800)) -> np.ndarray:
    """Warm-palette modern color photo (warm skin + terracotta brick wall + neutral slate shirt)."""
    h, w = size[1], size[0]
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    # Brick wall background (terracotta red-orange)
    arr[:, :] = (176, 98, 76)
    # Neutral light wall trim on left third
    arr[:, : w // 3] = (212, 208, 200)
    # Warm skin-toned face oval in center
    yy, xx = np.mgrid[0:h, 0:w]
    oval = ((xx - w * 0.55) / (w * 0.18)) ** 2 + ((yy - h * 0.42) / (h * 0.22)) ** 2 <= 1.0
    arr[oval] = (224, 178, 146)
    # Muted olive/teal collar at bottom
    arr[int(h * 0.66) :, int(w * 0.38) : int(w * 0.72)] = (74, 108, 118)
    return arr


def _make_halftone_photo(size: tuple[int, int] = (600, 800)) -> np.ndarray:
    """Create a B&W image with a strong 45-degree periodic halftone dot screen."""
    base = _make_bw_portrait(size=size, sepia=False)[:, :, 0].astype(np.float32)
    h, w = base.shape
    yy, xx = np.mgrid[0:h, 0:w]
    # Realistic 45-degree halftone screen (diagonal FFT peaks at +-f, +-f)
    screen = 25.0 * (np.sin(2.0 * np.pi * (xx + yy) / 8.0) + np.sin(2.0 * np.pi * (xx - yy) / 8.0))
    combined = np.clip(base + screen, 0, 255)
    return np.stack([combined, combined, combined], axis=-1)


def _make_blurry_lowres_photo() -> np.ndarray:
    im = Image.fromarray(_make_bw_portrait(size=(400, 320)).astype(np.uint8), mode="RGB")
    blurred = im.filter(ImageFilter.GaussianBlur(radius=6.0))
    return np.asarray(blurred, dtype=np.uint8)


def _setup_synthetic_archive(tmp_path: Path) -> tuple[Path, Path]:
    archive = tmp_path / "archive"
    photos = archive / "media" / "photos"
    photos.mkdir(parents=True, exist_ok=True)

    _save_array(photos / "metric_book_1892.png", _make_bw_portrait())
    _save_array(photos / "family_exlibris_drawing.png", _make_bw_portrait())
    _save_array(photos / "grave_monument_1955.png", _make_bw_portrait())
    _save_array(photos / "modern_brick_portrait.png", _make_warm_modern_color_photo())
    _save_array(photos / "wikimedia_notable_author.png", _make_bw_portrait())
    _save_array(photos / "main_street_panorama_1912.png", _make_bw_portrait())
    _save_array(photos / "grandpa_sepia_1925.png", _make_bw_portrait(sepia=True))
    _save_array(photos / "newspaper_halftone_portrait.png", _make_halftone_photo())
    _save_array(photos / "blurry_small_portrait.png", _make_blurry_lowres_photo())
    # Cutout source file referenced by parent_rin
    _save_array(photos / "grandpa_face_cutout.png", _make_bw_portrait(size=(300, 300), sepia=True))

    manifest_entries = [
        {"rin": "M1", "rel_path": "media/photos/metric_book_1892.png", "title": "Parish metric book scan"},
        {"rin": "M2", "rel_path": "media/photos/family_exlibris_drawing.png", "title": "Ex-libris engraving"},
        {"rin": "M3", "rel_path": "media/photos/grave_monument_1955.png", "title": "Cemetery grave stone"},
        {"rin": "M4", "rel_path": "media/photos/modern_brick_portrait.png", "title": "Modern family portrait"},
        {"rin": "M5", "rel_path": "media/photos/wikimedia_notable_author.png", "title": "Wikimedia Commons portrait"},
        {"rin": "M6", "rel_path": "media/photos/main_street_panorama_1912.png", "title": "Historic street view"},
        {
            "rin": "M7",
            "rel_path": "media/photos/grandpa_sepia_1925.png",
            "title": "Synthetic ancestor studio portrait 1925",
            "crops": [
                {
                    "rin": "M10",
                    "rel_path": "media/photos/grandpa_face_cutout.png",
                    "position": [0.25, 0.15, 0.75, 0.65],
                }
            ],
        },
        {
            "rin": "M8",
            "rel_path": "media/photos/newspaper_halftone_portrait.png",
            "title": "Portrait print",
            "category": "family_historical_photo",
        },
        {"rin": "M9", "rel_path": "media/photos/blurry_small_portrait.png", "title": "Soft snapshot"},
        {
            "rin": "M10",
            "rel_path": "media/photos/grandpa_face_cutout.png",
            "title": "Ancestor avatar cutout",
            "parent_rin": "M7",
        },
    ]
    manifest_path = archive / "media_manifest.json"
    manifest_path.write_text(json.dumps({"items": manifest_entries}, indent=2), encoding="utf-8")
    return archive, manifest_path


@pytest.fixture(scope="module")
def shared_synthetic_archive(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    return _setup_synthetic_archive(tmp_path_factory.mktemp("restore_archive"))


def test_inventory_classifies_all_seven_categories_and_degradations(
    shared_synthetic_archive: tuple[Path, Path],
) -> None:
    archive, manifest_path = shared_synthetic_archive
    inv = build_inventory(archive, manifest_path)
    by_rin = {item["rin"]: item for item in inv["items"]}

    assert by_rin["M1"]["category"] == "archival_document"
    assert by_rin["M1"]["blocked"] is True
    assert by_rin["M2"]["category"] == "artwork_or_artifact"
    assert by_rin["M2"]["blocked"] is True
    assert by_rin["M3"]["category"] == "grave_or_memorial"
    assert by_rin["M4"]["category"] == "modern_color_photo"
    assert by_rin["M4"]["metrics"]["a_std"] > 3.8
    assert by_rin["M4"]["metrics"]["b_std"] > 5.5
    assert by_rin["M5"]["category"] == "notable_wikimedia_photo"
    assert by_rin["M6"]["category"] == "historical_scene_photo"
    assert by_rin["M7"]["category"] == "family_historical_photo"
    assert "sepia_or_yellowed" in by_rin["M7"]["degradation_hints"]
    assert "halftone_screen" in by_rin["M8"]["degradation_hints"]
    assert "soft_focus_or_blur" in by_rin["M9"]["degradation_hints"]
    assert "low_resolution" in by_rin["M9"]["degradation_hints"]
    assert {"archival_document", "artwork_or_artifact"} == set(BLOCKED_CATEGORIES)


def test_baseline_restoration_preserves_original_and_blocks_documents(
    shared_synthetic_archive: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    archive, manifest_path = shared_synthetic_archive
    out_dir = tmp_path / "baseline_out"
    orig_path = archive / "media" / "photos" / "grandpa_sepia_1925.png"
    orig_sha = compute_sha256(orig_path)

    # Blocked category refused even in --dry-run
    with pytest.raises(ValueError, match="blocked category"):
        run_baseline(archive, manifest_path, out_dir, rins=["M1"], dry_run=True)

    # Dry-run writes nothing
    dry = run_baseline(archive, manifest_path, out_dir, rins=["M7"], dry_run=True)
    assert dry["processed_count"] == 1
    assert not out_dir.exists()

    # Real run restores sepia portrait and halftone portrait (auto-descreen)
    res = run_baseline(archive, manifest_path, out_dir, rins=["M7", "M8"], descreen="auto", ext="webp", dry_run=False)
    assert res["processed_count"] == 2
    assert compute_sha256(orig_path) == orig_sha

    m7_sidecar = out_dir / "grandpa_sepia_1925.webp.json"
    assert m7_sidecar.is_file()
    prov7 = json.loads(m7_sidecar.read_text(encoding="utf-8"))
    assert prov7["source_sha256"] == orig_sha
    assert "clahe" in prov7["steps"]
    assert "nlm_denoise" in prov7["steps"]
    assert prov7["created_at"].endswith("Z")

    m8_sidecar = out_dir / "newspaper_halftone_portrait.webp.json"
    prov8 = json.loads(m8_sidecar.read_text(encoding="utf-8"))
    assert "fft_halftone_descreen" in prov8["steps"]


class _FakeModels:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def generate_content(self, *, model: str, contents: list[Any], config: Any = None) -> Any:
        prompt = contents[0]
        img_part = contents[1]
        in_bytes = img_part["data"] if isinstance(img_part, dict) else img_part.inline_data.data
        self.calls.append({"model": model, "prompt": prompt, "input_sha": hashlib.sha256(in_bytes).hexdigest()})

        # Return distinct synthetic images for Pass 1 (neutral) vs Pass 2 (colorized)
        is_color_pass = "colorize" in prompt.lower()
        arr = _make_warm_modern_color_photo((640, 640)) if is_color_pass else _make_bw_portrait((640, 640))
        buf = io.BytesIO()
        Image.fromarray(arr.astype(np.uint8), mode="RGB").save(buf, format="PNG")
        return SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    content=SimpleNamespace(parts=[SimpleNamespace(inline_data=SimpleNamespace(data=buf.getvalue()))])
                )
            ]
        )


def test_restore_two_step_reuses_client_and_blocks_documents_in_dry_run(
    shared_synthetic_archive: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    archive, manifest_path = shared_synthetic_archive
    staging = tmp_path / "staging"

    # Hard guard: archival_document and artwork_or_artifact refused even in --dry-run
    with pytest.raises(ValueError, match="blocked category"):
        run_restore(archive, manifest_path, staging, rins=["M1"], dry_run=True)
    with pytest.raises(ValueError, match="blocked category"):
        run_restore(archive, manifest_path, staging, rins=["M2"], dry_run=True)

    # Dry-run succeeds for eligible photo and creates no files
    dry = run_restore(archive, manifest_path, staging, rins=["M7"], mode="both", dry_run=True)
    assert dry["processed_count"] == 1
    assert not staging.exists()

    # Two-step real run with injected fake client across a 2-photo batch
    fake_models = _FakeModels()
    fake_client = SimpleNamespace(models=fake_models)
    res = run_restore(
        archive,
        manifest_path,
        staging,
        rins=["M7", "M9"],
        mode="both",
        model=DEFAULT_MODEL,
        ext="webp",
        dry_run=False,
        client=fake_client,
    )
    assert res["processed_count"] == 2
    assert len(fake_models.calls) == 4  # 2 photos x 2 passes on the SAME client

    # Verify Pass 1 uses PASS1_RESTORE_PROMPT and Pass 2 builds from Pass 1 output bytes
    assert fake_models.calls[0]["prompt"] == PASS1_RESTORE_PROMPT
    assert fake_models.calls[1]["prompt"] == PASS2_COLORIZE_PROMPT
    p1_sha = res["processed"][0]["outputs"]["restored"]["sha256"]
    assert fake_models.calls[1]["input_sha"] == p1_sha

    qa_html = render_qa_comparison_html(
        [
            {
                "rin": "M7",
                "category": "family_historical_photo",
                "original_path": str(archive / "media" / "photos" / "grandpa_sepia_1925.png"),
                "restored_path": res["processed"][0]["outputs"]["restored"]["path"],
                "colorized_path": res["processed"][0]["outputs"]["colorized"]["path"],
            }
        ],
        tmp_path / "qa.html",
    )
    qa_text = qa_html.read_text(encoding="utf-8")
    assert "Restored (Pass 1)" in qa_text
    assert "staging/restored/grandpa_sepia_1925.webp" in qa_text
    assert str(archive) not in qa_text  # relative POSIX path instead of raw absolute OS path
    assert 'name="viewport"' in qa_text and "@media (prefers-color-scheme: dark)" in qa_text
    assert "<main>" in qa_text and "minmax(min(260px, 100%), 1fr)" in qa_text


def test_promote_and_sync_cutouts_bounded_webp_and_manifest(
    shared_synthetic_archive: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    import shutil

    src_archive, _ = shared_synthetic_archive
    archive = tmp_path / "archive"
    shutil.copytree(src_archive, archive)
    manifest_path = archive / "media_manifest.json"
    staging = tmp_path / "staging"
    restorations_path = archive / "restoration_manifest.json"

    # Place oversized (1800x1200) approved restored and colorized images in staging
    _save_array(staging / "restored" / "grandpa_sepia_1925.png", _make_bw_portrait((1800, 1200)))
    _save_array(staging / "colorized" / "grandpa_sepia_1925.png", _make_warm_modern_color_photo((1800, 1200)))

    # Blocked category refused on promote
    with pytest.raises(ValueError, match="blocked category"):
        promote_restorations(archive, manifest_path, restorations_path, staging_dir=staging, rins=["M1"])

    # Dry-run writes nothing
    dry_prom = promote_restorations(
        archive, manifest_path, restorations_path, staging_dir=staging, rins=["M7"], dry_run=True
    )
    assert dry_prom["promoted_count"] == 1
    assert not restorations_path.exists()

    # Real promote bounds long edge to 1600 px and writes restoration_manifest.json
    prom = promote_restorations(
        archive, manifest_path, restorations_path, staging_dir=staging, rins=["M7"], dry_run=False
    )
    assert prom["promoted_count"] == 1
    manifest = json.loads(restorations_path.read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "1.0"
    assert manifest["default_view"] == "restored"
    m7 = manifest["entries"]["M7"]
    assert m7["restored"]["rel_path"] == "media/restored/grandpa_sepia_1925.webp"
    assert m7["colorized"]["rel_path"] == "media/colorized/grandpa_sepia_1925.webp"
    assert max(m7["restored"]["width"], m7["restored"]["height"]) == 1600
    assert compute_sha256(archive / m7["restored"]["rel_path"]) == m7["restored"]["sha256"]
    assert compute_sha256(archive / m7["colorized"]["rel_path"]) == m7["colorized"]["sha256"]

    # Sync cutouts derives bounded <=512x512 WebP avatars for M10 from promoted parent M7
    cut_res = sync_cutouts(archive, manifest_path, restorations_path, dry_run=False)
    assert cut_res["synced_count"] == 1
    manifest_after = json.loads(restorations_path.read_text(encoding="utf-8"))
    m10 = manifest_after["entries"]["M10"]
    assert m10["parent_rin"] == "M7"
    assert m10["restored"]["rel_path"] == "media/restored/grandpa_face_cutout.webp"
    assert m10["colorized"]["rel_path"] == "media/colorized/grandpa_face_cutout.webp"
    assert max(m10["restored"]["width"], m10["restored"]["height"]) <= 512
    assert compute_sha256(archive / m10["restored"]["rel_path"]) == m10["restored"]["sha256"]

    # Pixel-coordinate crop box scales proportionally when parent was downscaled from original
    from scripts.restore_photos import _parse_crop_box

    scaled = _parse_crop_box([600, 400, 1200, 800], width=1200, height=800, source_width=2400, source_height=1600)
    assert scaled == (300, 200, 600, 400)


def test_cli_entrypoints_inventory_and_dry_run_block(
    shared_synthetic_archive: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    archive, manifest_path = shared_synthetic_archive
    out_inv = tmp_path / "inv.json"
    rc = main(["inventory", "--archive-root", str(archive), "--manifest", str(manifest_path), "--out", str(out_inv)])
    assert rc == 0
    assert json.loads(out_inv.read_text(encoding="utf-8"))["total_photos"] == 10

    # CLI refuses blocked category even in --dry-run
    rc_blocked = main(
        [
            "restore",
            "--archive-root",
            str(archive),
            "--manifest",
            str(manifest_path),
            "--out-dir",
            str(tmp_path / "stage"),
            "--rin",
            "M1",
            "--dry-run",
        ]
    )
    assert rc_blocked == 2
