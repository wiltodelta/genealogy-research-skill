#!/usr/bin/env python3
"""Universal IIIF Presentation (v2/v3) manifest parser and Image API URL builder/downloader.

Supports 12 major national libraries and archival portals that publish IIIF manifests:
BnF Gallica, Library of Congress, Vatican Library, Bodleian, British Library, Europeana,
e-codices, Austrian National Library (ONB), BSB Munich, Polona, Swedish Riksarkivet,
and Norwegian Digitalarkivet.

Zero external dependencies (Python 3.11+ stdlib only).
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Any

if __package__:
    from . import __version__, atomic_write_bytes, configure_utf8_stdio
    from ._http import HttpFetchError, build_safe_opener, http_get_bytes
    from ._http import validate_public_http_url as _validate_public_http_url
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from scripts import __version__, atomic_write_bytes, configure_utf8_stdio
    from scripts._http import HttpFetchError, build_safe_opener, http_get_bytes
    from scripts._http import validate_public_http_url as _validate_public_http_url

log = logging.getLogger(__name__)

DEFAULT_USER_AGENT = f"genealogy-research-skill/{__version__} (+https://github.com/wiltodelta/genealogy-research-skill)"
MAX_MANIFEST_BYTES = 10 * 1024 * 1024
MAX_IMAGE_BYTES = 100 * 1024 * 1024


def validate_public_http_url(url: str) -> None:
    """Block non-HTTP(S) schemes and private/loopback/link-local/reserved destinations (SSRF guard)."""
    _validate_public_http_url(url)


def _public_url_validator(url: str) -> list[str]:
    _, ips = _validate_public_http_url(url)
    return ips


INSTITUTION_PATTERNS: tuple[tuple[str, str], ...] = (
    ("gallica.bnf.fr", "BnF Gallica (France)"),
    ("loc.gov", "Library of Congress (USA)"),
    ("digi.vatlib.it", "Vatican Apostolic Library"),
    ("iiif.bodleian.ox.ac.uk", "Bodleian Library (Oxford)"),
    ("api.bl.uk", "British Library (UK)"),
    ("iiif.europeana.eu", "Europeana"),
    ("e-codices.unifr.ch", "e-codices (Switzerland)"),
    ("iiif.onb.ac.at", "Austrian National Library (ONB)"),
    ("api.digitale-sammlungen.de", "Bavarian State Library (BSB Munich)"),
    ("polona.pl", "Polona (National Library of Poland)"),
    ("riksarkivet.se", "Swedish National Archives (Riksarkivet)"),
    ("digitalarkivet.no", "Digitalarkivet (Norway)"),
)


def detect_institution(url: str) -> str:
    """Identify the archival institution from an IIIF manifest or image service URL."""
    hostname = (urllib.parse.urlparse(url).hostname or "").lower()
    for domain, label in INSTITUTION_PATTERNS:
        if hostname == domain or hostname.endswith("." + domain):
            return label
    return hostname or "unknown"


def _extract_lang_text(val: Any) -> str:
    """Extract a plain string from IIIF v2 (str/list) or v3 ({lang: [str]}) label fields."""
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, list):
        parts = [_extract_lang_text(x) for x in val]
        return " | ".join(p for p in parts if p)
    if isinstance(val, dict):
        if "@value" in val:
            return str(val["@value"]).strip()
        for preferred in ("en", "none", "fr", "de", "ru"):
            if preferred in val:
                return _extract_lang_text(val[preferred])
        for v in val.values():
            text = _extract_lang_text(v)
            if text:
                return text
    return str(val).strip()


def _extract_service_url(body: dict[str, Any]) -> tuple[str | None, int]:
    """Return (image_service_base_url, detected_image_api_version)."""
    service = body.get("service")
    if isinstance(service, list) and service:
        service = service[0]
    if isinstance(service, dict):
        svc_id = service.get("@id") or service.get("id")
        if isinstance(svc_id, str) and svc_id.startswith(("http://", "https://")):
            svc_type = str(service.get("type") or service.get("@context") or "")
            ver = 3 if ("ImageService3" in svc_type or "/image/3" in svc_type) else 2
            return (svc_id.rstrip("/"), ver)
    direct = body.get("@id") or body.get("id")
    if isinstance(direct, str) and direct.startswith(("http://", "https://")):
        return (direct, 0)
    return (None, 0)


def parse_iiif_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    """Parse an IIIF Presentation API v2 or v3 manifest into a normalized canvas list."""
    manifest_id = str(manifest.get("id") or manifest.get("@id") or "")
    label = _extract_lang_text(manifest.get("label"))
    req_stmt = manifest.get("requiredStatement")
    attribution = _extract_lang_text(
        manifest.get("attribution") or (req_stmt.get("value") if isinstance(req_stmt, dict) else None)
    )
    rights = str(manifest.get("rights") or manifest.get("license") or "")

    manifest_type = str(manifest.get("type") or manifest.get("@type") or "")
    is_collection = "Collection" in manifest_type
    if is_collection:
        child_items = manifest.get("items") or manifest.get("manifests") or []
        members = [
            {
                "id": str(it.get("id") or it.get("@id") or ""),
                "label": _extract_lang_text(it.get("label")),
                "type": str(it.get("type") or it.get("@type") or ""),
            }
            for it in child_items
            if isinstance(it, dict)
        ]
        return {
            "manifest_id": manifest_id,
            "institution": detect_institution(manifest_id),
            "presentation_version": 3 if "items" in manifest else 2,
            "is_collection": True,
            "label": label,
            "attribution": attribution,
            "rights": rights,
            "canvas_count": 0,
            "canvases": [],
            "collections": members,
        }

    canvases_out: list[dict[str, Any]] = []
    # IIIF Presentation v3: top-level "items"
    if isinstance(manifest.get("items"), list):
        presentation_version = 3
        for idx, canvas in enumerate(manifest["items"], 1):
            if not isinstance(canvas, dict):
                continue
            c_label = _extract_lang_text(canvas.get("label")) or f"Canvas {idx}"
            svc_url: str | None = None
            img_api_ver = 0
            for apage in canvas.get("items") or []:
                if not isinstance(apage, dict):
                    continue
                for anno in apage.get("items") or []:
                    body = anno.get("body") if isinstance(anno, dict) else None
                    if isinstance(body, list) and body:
                        body = body[0]
                    if isinstance(body, dict):
                        svc_url, img_api_ver = _extract_service_url(body)
                        if svc_url:
                            break
                if svc_url:
                    break
            canvases_out.append(
                {
                    "index": idx,
                    "label": c_label,
                    "width": canvas.get("width"),
                    "height": canvas.get("height"),
                    "service_url": svc_url,
                    "image_api_version": img_api_ver,
                }
            )
    else:
        # IIIF Presentation v2: "sequences"[0]["canvases"]
        presentation_version = 2
        sequences = manifest.get("sequences") or []
        raw_canvases = sequences[0].get("canvases", []) if sequences and isinstance(sequences[0], dict) else []
        for idx, canvas in enumerate(raw_canvases, 1):
            if not isinstance(canvas, dict):
                continue
            c_label = _extract_lang_text(canvas.get("label")) or f"Canvas {idx}"
            svc_url = None
            img_api_ver = 0
            for img in canvas.get("images") or []:
                res = img.get("resource") if isinstance(img, dict) else None
                if isinstance(res, dict):
                    svc_url, img_api_ver = _extract_service_url(res)
                    if svc_url:
                        break
            canvases_out.append(
                {
                    "index": idx,
                    "label": c_label,
                    "width": canvas.get("width"),
                    "height": canvas.get("height"),
                    "service_url": svc_url,
                    "image_api_version": img_api_ver,
                }
            )

    return {
        "manifest_id": manifest_id,
        "institution": detect_institution(manifest_id),
        "presentation_version": presentation_version,
        "label": label,
        "attribution": attribution,
        "rights": rights,
        "canvas_count": len(canvases_out),
        "canvases": canvases_out,
    }


def build_image_url(
    service_url: str,
    *,
    region: str = "full",
    size: str = "max",
    rotation: int = 0,
    quality: str = "default",
    fmt: str = "jpg",
    api_version: int = 2,
) -> str:
    """Build a standard IIIF Image API v2 or v3 URL (or return direct URL when api_version == 0)."""
    if api_version == 0:
        return service_url
    effective_size = "full" if (api_version == 2 and size == "max") else size
    base = service_url.rstrip("/")
    return f"{base}/{region}/{effective_size}/{rotation}/{quality}.{fmt}"


def _safe_filename(index: int, label: str, fmt: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", label).strip("_")[:48] or "page"
    safe_fmt = re.sub(r"[^A-Za-z0-9]+", "", fmt).lower() or "jpg"
    return f"{index:04d}_{slug}.{safe_fmt}"


def fetch_json(url: str, *, timeout: float = 20.0) -> dict[str, Any]:
    """Fetch a JSON document from a public remote URL with DNS-pinned SSRF guard and bounded read."""
    body, _status, _ctype = http_get_bytes(
        url,
        headers={"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"},
        timeout=timeout,
        max_bytes=MAX_MANIFEST_BYTES,
        label="IIIF manifest",
        retries=3,
        validator=_public_url_validator,
        disable_proxies=True,
        pin_public_ips=True,
    )
    data = json.loads(body.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"IIIF manifest must be a JSON object: {url!r}")
    return data


def download_canvases(
    parsed: dict[str, Any],
    out_dir: Path,
    *,
    size: str = "max",
    region: str = "full",
    fmt: str = "jpg",
    start: int = 1,
    end: int | None = None,
    delay_sec: float = 1.0,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Download selected canvases politely (dry-run by default so no accidental bulk fetch occurs)."""
    selected = [
        c for c in parsed["canvases"] if c["service_url"] and c["index"] >= start and (end is None or c["index"] <= end)
    ]
    planned: list[dict[str, Any]] = []
    opener = None
    pinned_ips: dict[str, str] | None = None
    if not dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)
        opener, pinned_ips = build_safe_opener(
            validator=_public_url_validator,
            disable_proxies=True,
            pin_public_ips=True,
        )
    for pos, canvas in enumerate(selected):
        url = build_image_url(
            canvas["service_url"],
            region=region,
            size=size,
            fmt=fmt,
            api_version=int(canvas.get("image_api_version", 2)),
        )
        dest = out_dir / _safe_filename(canvas["index"], canvas["label"], fmt)
        item = {"index": canvas["index"], "label": canvas["label"], "url": url, "path": str(dest), "downloaded": False}
        if not dry_run:
            if pos > 0 and delay_sec > 0:
                time.sleep(delay_sec)
            body, _status, _ctype = http_get_bytes(
                url,
                headers={"User-Agent": DEFAULT_USER_AGENT},
                timeout=30.0,
                max_bytes=MAX_IMAGE_BYTES,
                label=f"IIIF canvas {canvas['index']}",
                retries=3,
                validator=_public_url_validator,
                disable_proxies=True,
                pin_public_ips=True,
                opener=opener,
                pinned_ips=pinned_ips,
                expect_image=True,
            )
            atomic_write_bytes(dest, body)
            item["downloaded"] = True
            log.info("Downloaded canvas %s -> %s", canvas["index"], dest)
        planned.append(item)
    return {
        "institution": parsed["institution"],
        "label": parsed["label"],
        "dry_run": dry_run,
        "count": len(planned),
        "items": planned,
    }


def _load_manifest_input(source: str) -> dict[str, Any]:
    if source.startswith(("http://", "https://")):
        return fetch_json(source)
    path = Path(source)
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    raise ValueError(f"Manifest source must be an existing JSON file or http(s) URL: {source}")


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect an IIIF v2/v3 manifest (local JSON file or URL)")
    p_ins.add_argument("manifest", help="Path to local manifest.json or https:// manifest URL")

    p_urls = sub.add_parser("urls", help="Emit IIIF Image API URLs for canvases in a manifest")
    p_urls.add_argument("manifest", help="Path to local manifest.json or https:// manifest URL")
    p_urls.add_argument("--size", default="max", help="IIIF size parameter (e.g. max, 1200,, pct:50)")
    p_urls.add_argument("--region", default="full", help="IIIF region parameter (full or x,y,w,h)")
    p_urls.add_argument("--start", type=int, default=1)
    p_urls.add_argument("--end", type=int, default=None)

    p_dl = sub.add_parser("download", help="Download canvases politely (use --apply to actually fetch)")
    p_dl.add_argument("manifest", help="Path to local manifest.json or https:// manifest URL")
    p_dl.add_argument("--out-dir", type=Path, required=True)
    p_dl.add_argument("--size", default="max")
    p_dl.add_argument("--region", default="full")
    p_dl.add_argument("--start", type=int, default=1)
    p_dl.add_argument("--end", type=int, default=None)
    p_dl.add_argument("--delay", type=float, default=1.0)
    p_dl.add_argument("--apply", action="store_true", help="Perform network downloads (default is dry-run)")

    args = parser.parse_args(argv)
    try:
        parsed = parse_iiif_manifest(_load_manifest_input(args.manifest))
        if args.command == "inspect":
            out: Any = parsed
        elif args.command == "urls":
            items = [
                {
                    "index": c["index"],
                    "label": c["label"],
                    "url": build_image_url(
                        c["service_url"],
                        region=args.region,
                        size=args.size,
                        api_version=int(c.get("image_api_version", 2)),
                    ),
                }
                for c in parsed["canvases"]
                if c["service_url"] and c["index"] >= args.start and (args.end is None or c["index"] <= args.end)
            ]
            out = {"institution": parsed["institution"], "count": len(items), "urls": items}
        else:
            out = download_canvases(
                parsed,
                args.out_dir,
                size=args.size,
                region=args.region,
                start=args.start,
                end=args.end,
                delay_sec=args.delay,
                dry_run=not args.apply,
            )
        sys.stdout.write(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
        return 0
    except (OSError, ValueError, HttpFetchError, json.JSONDecodeError, urllib.error.URLError) as exc:
        log.error("iiif_fetch failed: %s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
