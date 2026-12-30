#!/usr/bin/env python3
"""Search, cluster, and download WWI records/scans from gwar.mil.ru using an isolated Russian Trusted Root CA.

Adapted from ex-ussr-kinship-research (MIT License, Copyright (c) 2026 Denis Shiryaev).
The extra CA certificates in `scripts/ca/` are loaded only into this client's SSLContext
and never modify the operating system trust store.
"""

from __future__ import annotations

import argparse
import hashlib
import http.cookiejar
import json
import logging
import re
import ssl
import sys
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import Any

if __package__:
    from . import __version__, configure_utf8_stdio
    from ._http import HttpFetchError, SafeRedirectHandler, build_safe_opener, http_request_bytes
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import __version__, configure_utf8_stdio
    from scripts._http import HttpFetchError, SafeRedirectHandler, build_safe_opener, http_request_bytes

log = logging.getLogger(__name__)
MAX_GWAR_JSON_BYTES = 16 * 1024 * 1024
MAX_GWAR_SCAN_BYTES = 50 * 1024 * 1024


class _NoDoctypeBuilder(ET.TreeBuilder):
    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise ValueError("XML DOCTYPE/ENTITY declarations are rejected")


def _validate_gwar_https_url(url: str) -> None:
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").casefold()
    if parsed.scheme.casefold() != "https":
        raise GwarError(f"Blocked non-HTTPS URL in GWAR client: {parsed.scheme!r}")
    if host != "gwar.mil.ru" and not host.endswith(".gwar.mil.ru"):
        raise GwarError(f"Blocked cross-host URL in GWAR client: {host!r}")


class _GwarHostPinnedRedirectHandler(SafeRedirectHandler):
    def __init__(self) -> None:
        super().__init__(_validate_gwar_https_url)


BASE_URL = "https://gwar.mil.ru"
ENTITY_KINDS: dict[str, str] = {
    "reports": "chelovek_donesenie",
    "hospitals": "chelovek_gospital",
    "awards": "chelovek_nagrazhdenie",
    "pows": "chelovek_plen",
}
CA_DIR = Path(__file__).resolve().parent / "ca"


class GwarError(RuntimeError):
    """Raised when a GWAR request or TLS setup fails."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def build_gwar_ssl_context(ca_dir: Path = CA_DIR) -> ssl.SSLContext:
    """Create an isolated SSLContext that trusts the bundled Russian Trusted Root CA."""
    context = ssl.create_default_context()
    for filename in ("russian_trusted_root_ca.pem", "russian_trusted_sub_ca.pem"):
        cert_path = ca_dir / filename
        if not cert_path.is_file():
            raise GwarError(f"Missing isolated GWAR CA certificate: {cert_path}")
        context.load_verify_locations(cafile=str(cert_path))
    return context


class GwarClient:
    """Minimal HTTP/JSON client for gwar.mil.ru with cookie session and isolated TLS."""

    def __init__(self, base_url: str = BASE_URL, ca_dir: Path = CA_DIR, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.context = build_gwar_ssl_context(ca_dir)
        self.cookies = http.cookiejar.CookieJar()
        self.opener, _ = build_safe_opener(
            validator=_validate_gwar_https_url,
            ssl_context=self.context,
            disable_proxies=True,
            extra_handlers=(urllib.request.HTTPCookieProcessor(self.cookies),),
        )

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
        url = path if "://" in path else (self.base_url + path)
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {
            "User-Agent": f"genealogy-research-skill/{__version__} (archival research)",
            "Referer": self.base_url + referer,
        }
        if data is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
        try:
            raw, _status, _ctype = http_request_bytes(
                url,
                method="POST" if data is not None else "GET",
                data=data,
                headers=headers,
                timeout=self.timeout,
                max_bytes=MAX_GWAR_JSON_BYTES if as_json else MAX_GWAR_SCAN_BYTES,
                label="GWAR response",
                retries=retries,
                backoff_base=1.5,
                validator=_validate_gwar_https_url,
                opener=self.opener,
                expect_image=expect_image,
            )
            return json.loads(raw.decode("utf-8")) if as_json else raw
        except HttpFetchError as exc:
            raise GwarError(str(exc), status=exc.status) from exc


def build_query_body(
    query_fields: dict[str, Any],
    offset: int = 0,
    size: int = 100,
    entities: list[str] | None = None,
    builder: str = "Heroes",
) -> dict[str, Any]:
    """Construct the JSON body expected by gwar.mil.ru `/gt_data/`."""
    return {
        "indices": ["gwar_document" if builder == "Documents" else "gwar"],
        "entities": entities or list(ENTITY_KINDS.values()),
        "queryFields": query_fields,
        "filterFields": {},
        "facetField": None,
        "from": offset,
        "size": size,
        "builderType": builder,
    }


def parse_scan_xml(xml_text: str, *, base_url: str = BASE_URL) -> dict[str, Any]:
    """Extract image path, CDN URL, and highlight zones from a GWAR scan XML payload."""
    raw = str(xml_text or "")
    if "<!doctype" in raw.casefold() or "<!entity" in raw.casefold():
        raise ValueError("XML DOCTYPE/ENTITY declarations are rejected")
    img_match = re.search(r"[A-Za-z0-9_.\-/]+\.(?:jpe?g|png|tiff?)", raw, flags=re.IGNORECASE)
    img_path = img_match.group(0) if img_match else None
    zones: list[dict[str, str]] = []
    try:
        parser = ET.XMLParser(target=_NoDoctypeBuilder())
        root = ET.fromstring(raw, parser=parser)
        for elem in root.iter():
            if elem.tag.rsplit("}", 1)[-1] == "s":
                zones.append(dict(elem.attrib))
    except ET.ParseError:
        for match in re.finditer(r"<s\s+([^>]+?)/?>", raw):
            zones.append(dict(re.findall(r'([\w:]+)\s*=\s*"([^"]*)"', match.group(1))))
    return {
        "image_path": img_path,
        "image_url": f"{base_url.rstrip('/')}/cdn/imagesfww/{img_path.lstrip('/')}" if img_path else None,
        "zones": zones,
    }


def _norm_key(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def cluster_gwar_hits(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Cluster GWAR hero hits by normalized historical province/uezd/volost/locality.

    Locality clusters locate candidate ancestral parishes/villages; they never prove kinship.
    """
    buckets: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for hit in hits:
        src = hit.get("_source") if isinstance(hit.get("_source"), dict) else hit
        if not isinstance(src, dict):
            continue
        gub = str(src.get("guberniya") or src.get("place_birth_guberniya") or "").strip()
        uezd = str(src.get("uezd") or src.get("place_birth_uezd") or "").strip()
        place = str(src.get("volost") or src.get("place_birth") or "").strip()
        key = (_norm_key(gub), _norm_key(uezd), _norm_key(place))
        buckets[key].append(
            {
                "id": hit.get("_id", ""),
                "surname": str(src.get("last_name") or "").strip(),
                "first_name": str(src.get("first_name") or "").strip(),
                "patronymic": str(src.get("middle_name") or "").strip(),
                "place": ", ".join(p for p in (gub, uezd, place) if p),
            }
        )

    clusters = [
        {
            "guberniya": key[0],
            "uezd": key[1],
            "locality": key[2],
            "count": len(records),
            "surnames": sorted({r["surname"] for r in records if r["surname"]}),
            "records": records,
        }
        for key, records in buckets.items()
    ]
    clusters.sort(key=lambda c: (-c["count"], c["guberniya"], c["uezd"], c["locality"]))
    return clusters


def search_heroes(
    client: GwarClient,
    surname: str,
    first_name: str = "",
    patronymic: str = "",
    place: str = "",
    kinds: list[str] | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Search GWAR hero cards and return structured results with coverage metadata."""
    fields: dict[str, str] = {"last_name": surname.strip()}
    if first_name.strip():
        fields["first_name"] = first_name.strip()
    if patronymic.strip():
        fields["middle_name"] = patronymic.strip()
    if place.strip():
        fields["place_birth"] = place.strip()

    entities = [ENTITY_KINDS[k] for k in (kinds or list(ENTITY_KINDS))]
    client.request("/heroes/", as_json=False)
    body = build_query_body(fields, offset=0, size=limit, entities=entities, builder="Heroes")
    data = client.request("/gt_data/?builder=Heroes", payload=body, as_json=True)
    if isinstance(data, dict) and "response" in data:
        data = data["response"]
    hits_box = data.get("hits") if isinstance(data, dict) else None
    if not isinstance(hits_box, dict) or not isinstance(hits_box.get("hits"), list):
        raise GwarError("Unexpected GWAR response shape")
    total_raw = hits_box.get("total", 0)
    total = total_raw.get("value", 0) if isinstance(total_raw, dict) else int(total_raw)
    hits = hits_box["hits"]
    return {
        "source": "gwar.mil.ru",
        "query": fields,
        "entities": entities,
        "total_reported": total,
        "retrieved": len(hits),
        "complete": len(hits) >= total,
        "hits": hits,
    }


def fetch_pages(
    client: GwarClient,
    page_ids: list[int],
    download_dir: Path | None = None,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    """Fetch GWAR linked page records and optionally download their scan images."""
    client.request("/heroes/", as_json=False)
    results: list[dict[str, Any]] = []
    for page_id in dict.fromkeys(page_ids):
        body = build_query_body(
            {"linkedPages": [int(page_id)]},
            offset=0,
            size=100,
            entities=["stranitsa"],
            builder="HeroesStranitsa",
        )
        data = client.request("/gt_data/?builder=HeroesStranitsa", payload=body, as_json=True)
        if isinstance(data, dict) and "response" in data:
            data = data["response"]
        hits_box = data.get("hits") if isinstance(data, dict) else None
        hits = hits_box.get("hits", []) if isinstance(hits_box, dict) else []
        for idx, hit in enumerate(hits, start=1):
            raw_src = hit.get("_source") if isinstance(hit, dict) else {}
            src = raw_src if isinstance(raw_src, dict) else {}
            scan_info = parse_scan_xml(
                str(src.get("image_path") or src.get("scan") or ""),
                base_url=getattr(client, "base_url", BASE_URL),
            )
            entry: dict[str, Any] = {
                "page_id": page_id,
                "hit_id": hit.get("_id") if isinstance(hit, dict) else "",
                "image_url": scan_info["image_url"],
                "downloaded_file": None,
                "sha256": None,
            }
            if download_dir is not None and scan_info["image_url"]:
                ext = Path(scan_info["image_path"] or "scan.jpg").suffix or ".jpg"
                suffix = f"_{idx}" if len(hits) > 1 else ""
                target = download_dir / f"gwar_page_{page_id}{suffix}{ext}"
                if dry_run:
                    entry["downloaded_file"] = f"[dry-run] {target}"
                else:
                    if target.exists() or target.is_symlink():
                        raise FileExistsError(f"Refusing to overwrite existing scan: {target}")
                    download_dir.mkdir(parents=True, exist_ok=True)
                    img_bytes = client.request(scan_info["image_url"], as_json=False, expect_image=True)
                    with target.open("xb") as fh:
                        fh.write(img_bytes)
                    entry["downloaded_file"] = str(target)
                    entry["sha256"] = hashlib.sha256(img_bytes).hexdigest()
            results.append(entry)
    return results


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_search = sub.add_parser("search", help="Search GWAR WWI hero cards")
    p_search.add_argument("--surname", required=True)
    p_search.add_argument("--first-name", default="")
    p_search.add_argument("--patronymic", default="")
    p_search.add_argument("--place", default="")
    p_search.add_argument("--kind", choices=sorted(ENTITY_KINDS), action="append")
    p_search.add_argument("--limit", type=int, default=50)
    p_search.add_argument("--out", type=Path, default=None)

    p_pages = sub.add_parser("pages", help="Fetch GWAR linked page metadata and optionally download scans")
    p_pages.add_argument("--page-id", type=int, action="append", required=True)
    p_pages.add_argument("--download-dir", type=Path, default=None)
    p_pages.add_argument("--dry-run", action="store_true")

    p_cluster = sub.add_parser("cluster", help="Cluster saved GWAR JSON search results by locality")
    p_cluster.add_argument("json_file", type=Path)

    p_scan = sub.add_parser("parse-scan", help="Parse a saved GWAR scan XML string/file offline")
    p_scan.add_argument("xml_file", type=Path)

    args = parser.parse_args(argv)
    try:
        if args.command == "parse-scan":
            parsed = parse_scan_xml(args.xml_file.read_text(encoding="utf-8"))
            sys.stdout.write(json.dumps(parsed, ensure_ascii=False, indent=2) + "\n")
            return 0

        if args.command == "cluster":
            data = json.loads(args.json_file.read_text(encoding="utf-8-sig"))
            hits = data.get("hits", []) if isinstance(data, dict) else data
            clusters = cluster_gwar_hits(hits)
            sys.stdout.write(
                json.dumps(
                    {
                        "clusters": clusters,
                        "notice": "Locality clusters are geographic leads only, not proof of kinship.",
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n"
            )
            return 0

        client = GwarClient()
        if args.command == "pages":
            fetched = fetch_pages(client, args.page_id, download_dir=args.download_dir, dry_run=args.dry_run)
            sys.stdout.write(json.dumps({"pages": fetched}, ensure_ascii=False, indent=2) + "\n")
            return 0

        result = search_heroes(
            client,
            surname=args.surname,
            first_name=args.first_name,
            patronymic=args.patronymic,
            place=args.place,
            kinds=args.kind,
            limit=args.limit,
        )
        encoded = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if args.out:
            args.out.write_text(encoded, encoding="utf-8")
            log.info("Saved %s GWAR hits to %s", result["retrieved"], args.out)
        else:
            sys.stdout.write(encoded)
        return 0
    except (OSError, GwarError, ValueError, json.JSONDecodeError) as exc:
        log.error("GWAR command failed: %s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
