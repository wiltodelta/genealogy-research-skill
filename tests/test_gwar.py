from __future__ import annotations

import hashlib
import json
import ssl
from pathlib import Path
from typing import Any

import pytest

from scripts.gwar import (
    CA_DIR,
    GwarClient,
    GwarError,
    build_gwar_ssl_context,
    build_query_body,
    cluster_gwar_hits,
    fetch_pages,
    main,
    parse_scan_xml,
)


def test_isolated_gwar_ssl_context_and_pinned_ca_fingerprints() -> None:
    ctx = build_gwar_ssl_context()
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_REQUIRED

    expected = {
        "russian_trusted_root_ca.pem": "aa800ef345422d6158c6fafe1c06c429dbda21c3df4bb1ccb45a920ec1111399",
        "russian_trusted_sub_ca.pem": "6f9d829c8e6712444fce3624658d8788672849c5d5b7b53fd9cf7e83eac4193e",
    }
    for name, digest in expected.items():
        raw_lf = (CA_DIR / name).read_bytes().replace(b"\r\n", b"\n")
        actual = hashlib.sha256(raw_lf).hexdigest()
        assert actual == digest

    client = GwarClient()
    with pytest.raises(GwarError, match="cross-host"):
        client.request("https://example.com/evil", as_json=False)
    with pytest.raises(GwarError, match="non-HTTPS"):
        client.request("http://gwar.mil.ru/heroes/", as_json=False)


def test_gwar_query_body_scan_xml_and_locality_clustering(tmp_path: Path) -> None:
    body = build_query_body({"last_name": "Ветров"}, offset=0, size=25)
    assert body["indices"] == ["gwar"]
    assert body["queryFields"]["last_name"] == "Ветров"

    xml = '<doc><img path="2015/01/f.16196/sample.001.jpg"/><s x="10" y="20" w="100" h="30"/></doc>'
    parsed = parse_scan_xml(xml)
    assert parsed["image_path"] == "2015/01/f.16196/sample.001.jpg"
    assert parsed["image_url"] == "https://gwar.mil.ru/cdn/imagesfww/2015/01/f.16196/sample.001.jpg"
    assert parsed["zones"] == [{"x": "10", "y": "20", "w": "100", "h": "30"}]

    # XXE / DOCTYPE declaration must be rejected rather than falling back to regex
    with pytest.raises(ValueError, match="DOCTYPE"):
        parse_scan_xml('<!DOCTYPE foo [<!ENTITY xxe "bad">]><doc><img path="a.jpg"/></doc>')

    # Host-pinned redirect handler blocks cross-host and HTTP downgrade redirects
    import http.client
    import io
    import urllib.request

    from scripts.gwar import _GwarHostPinnedRedirectHandler

    redir = _GwarHostPinnedRedirectHandler()
    req = urllib.request.Request("https://gwar.mil.ru/heroes/")
    with pytest.raises(GwarError, match="cross-host"):
        redir.redirect_request(req, io.BytesIO(), 302, "Found", http.client.HTTPMessage(), "https://evil.example/steal")
    with pytest.raises(GwarError, match="non-HTTPS"):
        redir.redirect_request(
            req, io.BytesIO(), 302, "Found", http.client.HTTPMessage(), "http://gwar.mil.ru/downgrade"
        )

    hits = [
        {
            "_id": "1",
            "_source": {"last_name": "Ветров", "guberniya": "Synthetic Gub.", "uezd": "Uezd A", "volost": "Sosnovka"},
        },
        {
            "_id": "2",
            "_source": {"last_name": "Ветров", "guberniya": "synthetic gub.", "uezd": "uezd a", "volost": "sosnovka"},
        },
        {
            "_id": "3",
            "_source": {"last_name": "Громов", "guberniya": "Other Gub.", "uezd": "Uezd B", "volost": "Zarechnoe"},
        },
    ]
    clusters = cluster_gwar_hits(hits)
    assert len(clusters) == 2
    assert clusters[0]["count"] == 2
    assert clusters[0]["locality"] == "sosnovka"

    hits_file = tmp_path / "hits.json"
    hits_file.write_text(json.dumps({"hits": hits}), encoding="utf-8")
    assert main(["cluster", str(hits_file)]) == 0


def test_gwar_fetch_pages_mocked_download_and_dry_run(tmp_path: Path) -> None:
    class FakeClient(GwarClient):
        def __init__(self) -> None:
            pass

        def request(
            self,
            path: str,
            payload: dict[str, Any] | None = None,
            as_json: bool = True,
            referer: str = "/heroes/",
            *,
            expect_image: bool = False,
            retries: int = 3,
        ) -> Any:
            if path == "/heroes/":
                return b"ok"
            if path.startswith("/gt_data/"):
                return {
                    "hits": {
                        "hits": [
                            {"_id": "p1", "_source": {"image_path": "2015/01/page_99.jpg"}},
                        ]
                    }
                }
            return b"FAKE_JPEG_BYTES"

    client = FakeClient()
    dry = fetch_pages(client, [99], download_dir=tmp_path, dry_run=True)
    assert dry[0]["downloaded_file"].startswith("[dry-run]")
    assert not (tmp_path / "gwar_page_99.jpg").exists()

    real = fetch_pages(client, [99], download_dir=tmp_path, dry_run=False)
    assert (tmp_path / "gwar_page_99.jpg").read_bytes() == b"FAKE_JPEG_BYTES"
    assert len(real[0]["sha256"]) == 64
