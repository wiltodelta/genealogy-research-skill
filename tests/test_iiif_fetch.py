from __future__ import annotations

import json
from pathlib import Path

import pytest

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


def test_iiif_pagination_direct_url_and_error_handling(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    multi = {
        "@context": "http://iiif.io/api/presentation/3/context.json",
        "id": "https://polona.pl/iiif/item/sample/manifest.json",
        "label": {"en": ["Two Pages"]},
        "items": [
            {
                "type": "Canvas",
                "label": {"en": ["Cover"]},
                "items": [{"type": "AnnotationPage", "items": [{"body": {"id": "https://polona.pl/direct/1.jpg"}}]}],
            },
            {
                "type": "Canvas",
                "label": {"en": ["Page 2"]},
                "items": [
                    {
                        "type": "AnnotationPage",
                        "items": [
                            {"body": {"service": [{"id": "https://polona.pl/iiif/img/2", "type": "ImageService3"}]}}
                        ],
                    }
                ],
            },
        ],
    }
    mf = tmp_path / "multi.json"
    mf.write_text(json.dumps(multi), encoding="utf-8")

    # Direct URL without service preserves exact URL
    parsed = parse_iiif_manifest(multi)
    assert parsed["institution"] == "Polona (National Library of Poland)"
    assert build_image_url(parsed["canvases"][0]["service_url"], api_version=0) == "https://polona.pl/direct/1.jpg"

    # CLI pagination --start 2 --end 2 emits only Page 2
    capsys.readouterr()
    assert main(["urls", str(mf), "--start", "2", "--end", "2"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["count"] == 1
    assert out["urls"][0]["index"] == 2
    assert out["urls"][0]["url"].endswith("/full/max/0/default.jpg")

    # Missing file returns exit code 2
    assert main(["inspect", str(tmp_path / "does_not_exist.json")]) == 2


def test_ssrf_guard_cgnat_and_iiif_collection() -> None:
    import io
    import urllib.request

    from scripts._http import SafeRedirectHandler, read_bounded
    from scripts.iiif_fetch import _public_url_validator, validate_public_http_url

    with pytest.raises(ValueError):
        validate_public_http_url("http://127.0.0.1/manifest.json")
    with pytest.raises(ValueError):
        validate_public_http_url("http://100.64.0.1/manifest.json")
    with pytest.raises(ValueError):
        validate_public_http_url("http://169.254.169.254/latest/meta-data/")
    with pytest.raises(ValueError):
        validate_public_http_url("http://[::1]/manifest.json")
    with pytest.raises(ValueError):
        validate_public_http_url("http://[::ffff:127.0.0.1]/manifest.json")
    with pytest.raises(ValueError):
        validate_public_http_url("file:///etc/passwd")

    # Redirect SSRF guard blocks 302 hops to private/loopback targets
    import http.client

    redir = SafeRedirectHandler(_public_url_validator)
    req = urllib.request.Request("https://gallica.bnf.fr/manifest.json")
    with pytest.raises(ValueError):
        redir.redirect_request(req, io.BytesIO(), 302, "Found", http.client.HTTPMessage(), "http://127.0.0.1/secret")

    # Bounded reader rejects payloads exceeding max_bytes
    with pytest.raises(ValueError, match="safety limit"):
        read_bounded(io.BytesIO(b"x" * 2048), 1024)

    # Institution matching requires exact domain or subdomain suffix (not substring spoofing)
    assert detect_institution("https://notloc.gov.evil.com/manifest.json") == "notloc.gov.evil.com"

    col = {
        "@context": "http://iiif.io/api/presentation/3/context.json",
        "id": "https://gallica.bnf.fr/iiif/ark:/12148/col/manifest.json",
        "type": "Collection",
        "label": {"fr": ["Registres 1790-1800"]},
        "items": [
            {"id": "https://gallica.bnf.fr/iiif/ark:/12148/vol1/manifest.json", "type": "Manifest", "label": "Vol 1"}
        ],
    }
    parsed = parse_iiif_manifest(col)
    assert parsed["is_collection"] is True
    assert parsed["canvas_count"] == 0
    assert len(parsed["collections"]) == 1
