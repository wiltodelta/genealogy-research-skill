# Darwin-Wedgwood public showcase

Verified public-domain historical dataset demonstrating the interactive family atlas, offline Natural Earth place map, reversible photo restoration viewer, and radial ancestor fan charts.

[**Open the live interactive showcase**](https://wiltodelta.com/projects/genealogy-research-skill/demo/)

![Radial ancestor fan chart of Francis Darwin highlighting shared Wedgwood grandparents in violet](demo/fan-collapse.svg)

## What is inside

| Path | Description |
| --- | --- |
| [`darwin_wedgwood.ged`](darwin_wedgwood.ged) | Canonical GEDCOM 5.5.1 pedigree (17 individuals, 1730-1943, primary parish and census citations) |
| [`places.json`](places.json) | Coordinates for 15 recorded English and Welsh towns used by the offline place map |
| [`updates.json`](updates.json) | Sample research milestones rendered in the atlas Updates tab |
| [`restoration_manifest.json`](restoration_manifest.json) | Verified SHA-256 manifest linking `media/charles_darwin.webp` to its deterministic tonal cleanup copy in `media/restored/` |
| [`media/`](media/) | 10 Wikimedia Commons public-domain portraits plus the restored derivative (see [`CREDITS.md`](CREDITS.md)) |
| [`demo/`](demo/) | Prebuilt static HTML atlases (`darwin-atlas.html`, `vetrov-atlas.html`) and radial SVG fan charts (`fan-collapse.svg`, `fan-gaps.svg`, `fan-xdna.svg`) |

## Rebuild locally

Requires Python 3.11 or newer:

```bash
python3 scripts/sync_release_surfaces.py --write --rebuild-demos
```

All portraits and historical records in this folder are public domain. See [`CREDITS.md`](CREDITS.md) for full Wikimedia Commons source attributions.
