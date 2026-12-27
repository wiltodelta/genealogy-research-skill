from __future__ import annotations

import json
from pathlib import Path

from scripts.iiif_fetch import (
    build_image_url,
    detect_institution,
    download_canvases,
    main,
    parse_iiif_manifest,
)


def _sample_v2_manifest() -> dict:
    return {
        "@context": "http://iiif.io/api/presentation/2/context.json",
        "@id": "https://gallica.bnf.fr/iiif/ark:/12148/btv1b8422965p/manifest.json",
        "label": "Registre paroissial 1793",
        "attribution": "Bibliotheque nationale de France",
        "sequences": [
            {
                "canvases": [
                    {
                        "label": "f. 1r",
                        "width": 3000,
                        "height": 4200,
                        "images": [
                            {
                                "resource": {
                                    "service": {
                                        "@id": "https://gallica.bnf.fr/iiif/ark:/12148/btv1b8422965p/f1",
                                        "@context": "http://iiif.io/api/image/2/context.json",
                                    }
                                }
                            }
                        ],
                    }
                ]
            }
        ],
    }


def _sample_v3_manifest() -> dict:
    return {
        "@context": "http://iiif.io/api/presentation/3/context.json",
        "id": "https://iiif.bodleian.ox.ac.uk/iiif/manifest/sample.json",
        "label": {"en": ["Parish Register 1810"]},
        "items": [
            {
                "type": "Canvas",
                "label": {"en": ["Page 1"]},
                "width": 2400,
                "height": 3200,
                "items": [
                    {
                        "type": "AnnotationPage",
                        "items": [
                            {
                                "type": "Annotation",
                                "body": {
                                    "type": "Image",
                                    "service": [
                                        {
                                            "id": "https://iiif.bodleian.ox.ac.uk/iiif/image/sample-1",
                                            "type": "ImageService3",
                                        }
                                    ],
                                },
                            }
                        ],
                    }
                ],
            }
        ],
    }


def test_parse_v2_and_v3_manifests_and_url_builder(tmp_path: Path) -> None:
    p2 = parse_iiif_manifest(_sample_v2_manifest())
    assert p2["presentation_version"] == 2
    assert p2["institution"] == "BnF Gallica (France)"
    assert p2["canvas_count"] == 1
    url_v2 = build_image_url(p2["canvases"][0]["service_url"], size="max", api_version=2)
    assert url_v2.endswith("/full/full/0/default.jpg")

    p3 = parse_iiif_manifest(_sample_v3_manifest())
    assert p3["presentation_version"] == 3
    assert p3["institution"] == "Bodleian Library (Oxford)"
    url_v3 = build_image_url(
        p3["canvases"][0]["service_url"],
        region="100,200,800,600",
        size="max",
        api_version=3,
    )
    assert url_v3.endswith("/100,200,800,600/max/0/default.jpg")

    assert detect_institution("https://digi.vatlib.it/iiif/MSS_Vat/manifest.json") == "Vatican Apostolic Library"

    # Dry-run download creates no files and makes zero network requests
    out_dir = tmp_path / "dl"
    dl = download_canvases(p2, out_dir, dry_run=True)
    assert dl["dry_run"] is True
    assert dl["count"] == 1
    assert not out_dir.exists()

    # CLI smoke test on local manifest JSON
    mf = tmp_path / "manifest.json"
    mf.write_text(json.dumps(_sample_v3_manifest()), encoding="utf-8")
    assert main(["inspect", str(mf)]) == 0
    assert main(["urls", str(mf), "--size", "1200,"]) == 0
    assert main(["download", str(mf), "--out-dir", str(out_dir)]) == 0
    assert not out_dir.exists()
