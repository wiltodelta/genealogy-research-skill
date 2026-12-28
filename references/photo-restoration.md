# Historical photo restoration and delicate colorization

Restore damaged historical family portraits and scenes without ever modifying canonical originals in `media/photos/`. Every derivative is provenance-tracked, bounded in size, checksummed in `restoration_manifest.json`, and presented in the static HTML atlas with an instant toggle back to the canonical original.

## 1. Strict archival-document exclusion rules

Before running any restoration pass, classify every photo under `media/photos/` with `scripts/restore_photos.py inventory`. The classifier assigns one of 7 categories:

1. `archival_document` (**BLOCKED**) — parish metric books, revision lists, military/census/ZAGS ledgers, printed directories, newspapers, and stereopairs with text.
2. `artwork_or_artifact` (**BLOCKED**) — paintings, drawings, silhouettes, ex-libris, medals, seals, and engravings.
3. `grave_or_memorial` — gravestones, monuments, and portrait medallions.
4. `modern_color_photo` — skipped by default in batch restoration; detected by combining HSV saturation/hue dispersion with a CIELAB `a*`/`b*` spread check (`a_std > 3.8` and `b_std > 5.5` on a 256x256 downsampled image) so warm-palette modern color photos (skin plus brick/neutral wall) are not mistaken for sepia B&W.
5. `notable_wikimedia_photo` — historical public-domain portraits.
6. `historical_scene_photo` — archival streetscapes, buildings, and panoramas.
7. `family_historical_photo` — historical family portraits and group photos.

**Hard safety guard:** `archival_document` and `artwork_or_artifact` belong to `BLOCKED_CATEGORIES`. `baseline`, `restore` (even with `--dry-run`), `promote`, and `scripts/gedcom_tool.py verify-restorations` refuse them unconditionally. Archival documents must never be AI-restored or colorized because generative edits can alter handwriting, ink strokes, and dates.

The inventory also computes degradation hints (`sepia_or_yellowed`, `halftone_screen` via 2D FFT high-frequency peak ratio, `soft_focus_or_blur` via Laplacian variance, and `low_resolution`).

## 2. Deterministic local baseline (`baseline`)

For zero-hallucination local cleanup (or before deciding whether generative restoration is needed), run the deterministic OpenCV pipeline:

```bash
python3 scripts/restore_photos.py baseline \
  --archive-root path/to/archive \
  --manifest path/to/archive/media_manifest.json \
  --out-dir path/to/work/baseline \
  --descreen auto
```

Steps applied locally (never touching `media/photos/`): monochrome neutralization, optional 2D FFT halftone descreening, gentle Non-Local Means denoising, CLAHE local contrast, and subtle unsharp masking. Each output writes a sidecar `.json` provenance file (`source_sha256`, `steps`, UTC timestamp, and output checksum). Pass `--dry-run` to preview the plan without writing files.

## 3. Two-step Gemini / Nano Banana workflow (`restore`)

Obtain explicit user approval before uploading family photographs to an external API, and never upload photos of living people without authorization.

Run the two-step editing pipeline using `gemini-2.5-flash-image` (default `--model`, reusing a single `genai.Client` across the batch):

```bash
python3 scripts/restore_photos.py restore \
  --archive-root path/to/archive \
  --manifest path/to/archive/media_manifest.json \
  --out-dir path/to/work/staging \
  --mode both \
  --model gemini-2.5-flash-image \
  --ext webp \
  --qa-html path/to/work/staging/qa.html
```

- **Pass 1 (`restored`):** Monochrome archival restoration with a strict facial identity lock (exact bone structure, eyes, expression, pose, clothing, and background preserved) and authentic vintage silver-gelatin grain retention.
- **Pass 2 (`colorized`):** Delicate, period-accurate colorization built directly from the Pass 1 monochrome output, using muted archival tones and avoiding plastic/airbrushed skin or modern HDR gloss.
- Use `--dry-run` first to verify eligibility and blocked-category guards without making API calls.

## 4. Human visual QA gate, promotion, and cutout sync

Never promote generative outputs automatically without human inspection:

1. **Inspect side-by-side QA:** Open the generated `qa.html` (Original | Restored | Colorized) and verify that facial identity, age, eye gaze, clothing insignia, and background details match the canonical original. Reject and re-run (or fall back to `baseline`) on any drift or plastic artifacts.
2. **Promote approved files (`promote`):** Converts approved images into bounded-size WebP (`quality=88`, max long edge `1600 px`, hashed in memory via `BytesIO`) under `media/restored/<STEM>.webp` and `media/colorized/<STEM>.webp`, registering them in `restoration_manifest.json` (`schema_version: "1.0"`, `default_view: "restored"`):
   ```bash
   python3 scripts/restore_photos.py promote \
     --archive-root path/to/archive \
     --manifest path/to/archive/media_manifest.json \
     --restorations path/to/archive/restoration_manifest.json \
     --staging-dir path/to/work/staging \
     --rin M7
   ```
3. **Sync avatar cutouts (`sync-cutouts`):** Derives restored and colorized face-cutout avatars (max `512x512` WebP) from promoted parent photos using `parent_rin` and `crops[].position` boxes in `media_manifest.json`:
   ```bash
   python3 scripts/restore_photos.py sync-cutouts \
     --archive-root path/to/archive \
     --manifest path/to/archive/media_manifest.json \
     --restorations path/to/archive/restoration_manifest.json
   ```
4. **Validate and rebuild the atlas:**
   ```bash
   python3 scripts/gedcom_tool.py verify-restorations \
     path/to/archive/restoration_manifest.json \
     --media-manifest path/to/archive/media_manifest.json \
     --archive-root path/to/archive

   python3 scripts/build_atlas.py path/to/archive/family.ged \
     --restorations path/to/archive/restoration_manifest.json \
     --lang en \
     --copy-media-from path/to/archive \
     --out path/to/share_site/index.html
   ```

## 5. Semi-automated workflow for newly added historical portraits

Whenever a new historical family portrait is added through archival search or the relatives crowdsourcing inbox (`scripts/inbox_tool.py`):

1. Save the canonical scan untouched under `media/photos/` and update `media_manifest.json`.
2. Run `inventory` to confirm the image is eligible (not `archival_document`, `artwork_or_artifact`, or `modern_color_photo`).
3. Offer deterministic `baseline` cleanup locally or, with user approval, run two-step `restore` into a staging directory with `--qa-html`.
4. After the user approves the visual QA comparison, run `promote`, `sync-cutouts`, `verify-restorations`, and rebuild the static HTML atlas (and `.gdz`/`.gpkg` bundle with `--restorations`).


## Biometric Identity Drift, Physical-Medium Forensics & C2PA Provenance (v4.0)

- **Ban AI-restored derivatives from facial/kinship comparisons:** Peer-reviewed evaluations of GFPGAN, CodeFormer, and diffusion BFR (Yang et al. 2024; Liu et al., AAAI-25; Gao et al., ACM CSUR 2025) prove generative restoration induces biometric identity drift and can worsen ArcFace similarity. Run all face/kinship comparisons strictly on the immutable, unaltered archival master scan (FADGI 2023).
- **Dual-evidence gate for visual kinship:** Unconstrained kinship verification (FIW/RFIW, Robinson et al., IEEE TPAMI 2018-2021) peaks around 65-78% on balanced 50/50 splits (20%+ FPR). Visual similarity is only a candidate-ranking signal, never standalone proof.
- **Physical-medium dating bounds first:** Anchor undated portraits by medium (*daguerreotype* 1839-1860s, *ambrotype* 1854-1880s, *tintype* 1856-1900s, *CdV* 1854-1910s, *cabinet card* 1866-1900s, *RPPC* 1900-1950s) before applying fashion/CV style priors (4-8+ yr MAE plus regional lag).
- **Mandatory C2PA / IPTC labeling:** Tag every AI-restored or colorized copy as `compositeWithTrainedAlgorithmicMedia` in viewer UIs and manifests, linking back to the unaltered master.
