#!/usr/bin/env python3
"""Generic 4-tier prioritized Wikidata/Commons frontier crawler for GEDCOM 5.5.1 trees.

Walks outward from verified Wikidata QIDs in any UTF-8 GEDCOM 5.5.1 file in four
strict priority tiers anchored on one or more focal root person IDs (``--roots``):

1. ``direct_discover``: expand direct ancestors of all roots upward (P22 father, P25 mother),
   saving only people and fields immediately present in the initial Wikidata response.
2. ``direct_enrich``: enrich direct ancestors with missing dates, places (P19/P20/P119),
   occupations (P39/P106), education/awards (P69/P166), Wikipedia summaries, and
   open-license Wikimedia Commons portraits (via ``imageinfo`` ``iiurlwidth=900``).
3. ``side_discover``: expand side branches ordered by undirected BFS distance from the
   direct-ancestor trunk (P22/P25/P26/P40), people first without heavy detail fetches.
4. ``side_enrich``: enrich side branches in the same distance order once discovery is
   exhausted or reaches ``--max-people``.

Uses Python stdlib only for HTTP (``urllib.request``); optional ``Pillow`` normalizes
downloaded portraits to JPEG when installed.
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import re
import sys
import time
import urllib.parse
from collections import deque
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

if __package__:
    from . import __version__, atomic_write_bytes, configure_utf8_stdio, julian_to_gregorian_date
    from ._http import HttpFetchError, build_safe_opener, http_get_bytes, make_host_allowlist_validator
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from scripts import __version__, atomic_write_bytes, configure_utf8_stdio, julian_to_gregorian_date
    from scripts._http import HttpFetchError, build_safe_opener, http_get_bytes, make_host_allowlist_validator

log = logging.getLogger(__name__)

WIKIDATA_API = "https://www.wikidata.org/w/api.php"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
DEFAULT_USER_AGENT = f"GenealogyResearchSkill/{__version__} (https://github.com/wiltodelta/genealogy-research-skill)"
MAX_WIKIMEDIA_JSON_BYTES = 20 * 1024 * 1024
MAX_PORTRAIT_BYTES = 25 * 1024 * 1024
_WIKIMEDIA_URL_VALIDATOR = make_host_allowlist_validator(
    exact_hosts=frozenset({"www.wikidata.org", "commons.wikimedia.org", "upload.wikimedia.org"}),
    suffix_hosts=("wikipedia.org",),
    require_https=True,
)
_SAFE_FILENAME_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

DEFAULT_MAX_PEOPLE = 20000
DEFAULT_BATCH_SIZE = 25
DEFAULT_MAX_NEW_PER_RUN = 80
DEFAULT_MAX_PORTRAITS_PER_RUN = 50
UNREACHABLE_DISTANCE = 999_999

TIER_DIRECT_DISCOVER = "direct_discover"
TIER_DIRECT_ENRICH = "direct_enrich"
TIER_SIDE_DISCOVER = "side_discover"
TIER_SIDE_ENRICH = "side_enrich"
TIER_ORDER = (TIER_DIRECT_DISCOVER, TIER_DIRECT_ENRICH, TIER_SIDE_DISCOVER, TIER_SIDE_ENRICH)

PLACEHOLDER_NOTE_PREFIX = "1 NOTE Linked/added by frontier crawler (Wikidata "

NUM_TO_MON: dict[int, str] = {
    1: "JAN",
    2: "FEB",
    3: "MAR",
    4: "APR",
    5: "MAY",
    6: "JUN",
    7: "JUL",
    8: "AUG",
    9: "SEP",
    10: "OCT",
    11: "NOV",
    12: "DEC",
}

ALLOWED_LICENSES = (
    "public domain",
    "cc0",
    "cc by",
    "cc-by",
    "no restrictions",
    "pd-",
)

# Multilingual non-portrait filename hints (coats of arms, graves, buildings, plaques, signatures)
NON_PORTRAIT_FILENAME_HINTS = (
    "coat_of_arms",
    "coat of arms",
    "arms",
    "coa",
    "crest",
    "emblem",
    "seal",
    "herb",
    "gerb",
    "wappen",
    "blason",
    "escudo",
    "grave",
    "tomb",
    "mogila",
    "cemetery",
    "monument",
    "memorial",
    "plaque",
    "statue",
    "bust",
    "coin",
    "stamp",
    "signature",
    "autograph",
    "podpis",
    "palace",
    "castle",
    "house",
    "church",
    "cathedral",
    "map",
    "flag",
    "book",
    "title_page",
    "manuscript",
    "document",
    "certificate",
    "letter",
    "pedigree",
    "tree",
    "герб",
    "могила",
    "надгробие",
    "памятник",
    "подпись",
    "усадьба",
    "дворец",
    "церковь",
    "документ",
    "метрик",
)

FACT_TAIL_PREFIXES = ("1 FAMS", "1 FAMC", "1 OBJE", "1 NOTE", "1 SOUR", "1 RIN", "1 _")
QID_RE = re.compile(r"\b(Q\d+)\b")
YEAR_RE = re.compile(r"\b(\d{4})\b")


def clean_text(text: str) -> str:
    """Collapse whitespace/newlines and replace Unicode dashes with ASCII hyphens for GEDCOM 5.5.1."""
    return re.sub(r"\s+", " ", text.replace("\u2014", "-").replace("\u2013", "-")).strip()


def atomic_write_text(path: Path, content: str) -> None:
    """Write UTF-8 text atomically via shared `atomic_write_bytes`."""
    atomic_write_bytes(path, content.encode("utf-8"))


def load_frontier_state(state_path: Path) -> dict[str, Any]:
    """Load frontier state JSON, failing fast on damaged files and migrating v1 schemas."""
    if not state_path.exists():
        return {
            "schema_version": 2,
            "max_people": DEFAULT_MAX_PEOPLE,
            "expanded_parents_qids": [],
            "expanded_side_qids": [],
            "enriched_qids": [],
            "runs": [],
        }
    data = json.loads(state_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Invalid frontier state structure in {state_path}")
    if "expanded_parents_qids" in data and "expanded_side_qids" in data and "enriched_qids" in data:
        return data
    if "expanded_qids" in data:
        legacy = list(data["expanded_qids"])
        return {
            "schema_version": 2,
            "max_people": data.get("max_people", DEFAULT_MAX_PEOPLE),
            "expanded_parents_qids": list(legacy),
            "expanded_side_qids": list(legacy),
            "enriched_qids": [],
            "runs": list(data.get("runs") or []),
        }
    raise ValueError(f"Invalid frontier state structure in {state_path}")


def save_frontier_state(state_path: Path, state: dict[str, Any]) -> None:
    """Atomically persist bounded frontier state (rolling 60-run window)."""
    runs = state.get("runs") or []
    state["runs"] = sorted(runs, key=lambda r: r.get("fire_ts", ""), reverse=True)[:60]
    atomic_write_text(state_path, json.dumps(state, ensure_ascii=False, indent=2) + "\n")


def split_gedcom_records(text: str) -> list[list[str]]:
    """Split a GEDCOM 5.5.1 file into top-level 0-record line lists."""
    records: list[list[str]] = []
    cur: list[str] = []
    for line in text.splitlines():
        if line.startswith("0 ") and cur:
            records.append(cur)
            cur = [line]
        else:
            cur.append(line)
    if cur:
        records.append(cur)
    return records


def record_id(rec: list[str]) -> str:
    m = re.match(r"^0\s+@([^@]+)@", rec[0])
    return m.group(1) if m else ""


def extract_person_summary(rec: list[str]) -> dict[str, Any]:
    """Extract name, sex, birth year, QID, media presence, and family links from an INDI record."""
    name = ""
    sex = ""
    birt_year: int | None = None
    qid = ""
    fams: list[str] = []
    famc: list[str] = []
    cur_tag = ""
    has_obje = False
    for line in rec:
        if not qid and "wikidata" in line.casefold():
            qm = QID_RE.search(line)
            if qm:
                qid = qm.group(1)
        if line.startswith("1 "):
            parts = line.split()
            cur_tag = parts[1] if len(parts) >= 2 else ""
            if cur_tag == "NAME" and not name:
                name = line[7:].strip()
            elif cur_tag == "SEX" and len(parts) >= 3:
                sex = parts[2].strip()
            elif cur_tag == "FAMS" and len(parts) >= 3:
                fams.append(parts[2].strip("@"))
            elif cur_tag == "FAMC" and len(parts) >= 3:
                famc.append(parts[2].strip("@"))
            elif cur_tag == "OBJE":
                has_obje = True
        elif line.startswith("2 DATE ") and cur_tag == "BIRT" and birt_year is None:
            ym = YEAR_RE.search(line[7:])
            if ym:
                birt_year = int(ym.group(1))
    return {
        "name": name,
        "sex": sex,
        "birth_year": birt_year,
        "qid": qid,
        "fams": fams,
        "famc": famc,
        "has_obje": has_obje,
    }


def normalize_name_tokens(name: str) -> tuple[str, str]:
    """Return lowercase (given_first_token, surname_token) for conservative dedup."""
    cleaned = re.sub(r"[^\w\s-]", " ", name.replace("/", " ").strip().lower())
    tokens = [t for t in cleaned.split() if len(t) >= 2]
    if not tokens:
        return ("", "")
    if len(tokens) == 1:
        return (tokens[0], "")
    return (tokens[0], tokens[-1])


def _fact_insert_pos(rec: list[str]) -> int:
    for i, line in enumerate(rec):
        if line.startswith(FACT_TAIL_PREFIXES):
            return i
    return len(rec)


def _set_event_subtag(rec: list[str], tag: str, subtag: str, value: str, *, insert_first: bool = False) -> bool:
    """Attach `2 <subtag> <value>` under `1 <tag>` (creating `1 <tag>` if absent). Returns True if modified."""
    val = clean_text(value)
    if not val:
        return False
    for i, line in enumerate(rec):
        if line == f"1 {tag}" or line.startswith(f"1 {tag} "):
            if line == f"1 {tag} Y":
                rec[i] = f"1 {tag}"
            j = i + 1
            while j < len(rec) and not rec[j].startswith("1 "):
                if rec[j].startswith(f"2 {subtag} "):
                    return False
                j += 1
            rec.insert(i + 1 if insert_first else j, f"2 {subtag} {val}")
            return True
    pos = _fact_insert_pos(rec)
    rec[pos:pos] = [f"1 {tag}", f"2 {subtag} {val}"]
    return True


def parse_wd_time(claim: dict[str, Any], *, max_year: int | None = None) -> tuple[str | None, int | None]:
    """Parse a Wikidata time claim into (GEDCOM date string, year). Converts Julian >= 1582-10-05 to Gregorian."""
    val = claim.get("mainsnak", {}).get("datavalue", {}).get("value", {})
    t_str = val.get("time", "")
    prec = int(val.get("precision", 0))
    cal = str(val.get("calendarmodel", ""))
    m = re.match(r"^\+(\d{4})-(\d{2})-(\d{2})T", t_str)
    if not m:
        return (None, None)
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    upper_year = max_year if max_year is not None else date.today().year
    if y < 1000 or y > upper_year:
        return (None, None)
    if prec >= 11 and mo >= 1 and d >= 1:
        if cal.endswith("Q1985786") and (y, mo, d) >= (1582, 10, 5):
            dt = julian_to_gregorian_date(y, mo, d)
            if dt is None:
                return (str(y), y)
            return (f"{dt.day} {NUM_TO_MON[dt.month]} {dt.year}", dt.year)
        try:
            dt = date(y, mo, d)
        except ValueError:
            return (str(y), y)
        return (f"{dt.day} {NUM_TO_MON[dt.month]} {dt.year}", dt.year)
    if prec == 10 and 1 <= mo <= 12:
        return (f"{NUM_TO_MON[mo]} {y}", y)
    if prec >= 9:
        return (str(y), y)
    return (None, None)


def claim_qids(entity: dict[str, Any], prop: str) -> list[str]:
    out: list[str] = []
    for c in entity.get("claims", {}).get(prop, []):
        qid = c.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id")
        if qid and qid not in out:
            out.append(qid)
    return out


def claim_strings(entity: dict[str, Any], prop: str) -> list[str]:
    out: list[str] = []
    for c in entity.get("claims", {}).get(prop, []):
        v = c.get("mainsnak", {}).get("datavalue", {}).get("value")
        if isinstance(v, str) and v and v not in out:
            out.append(v)
    return out


def best_label(entity: dict[str, Any], languages: tuple[str, ...] = ("en", "ru", "de", "fr", "pl")) -> str:
    labels = entity.get("labels", {})
    for lang in languages:
        if lang in labels and labels[lang].get("value"):
            return clean_text(labels[lang]["value"])
    return ""


def is_age_plausible(parent_year: int | None, child_year: int | None) -> bool:
    """Validate biological parent-child age gap (14..75 years)."""
    if parent_year is None or child_year is None:
        return True
    diff = child_year - parent_year
    return 14 <= diff <= 75


def format_gedcom_name(full_label: str) -> tuple[str, str, str]:
    parts = full_label.split()
    if len(parts) < 2:
        return (full_label, full_label, "")
    surn = parts[-1]
    givn = " ".join(parts[:-1])
    return (f"{givn} /{surn}/", givn, surn)


def _is_non_portrait_filename(filename: str) -> bool:
    low = filename.lower()
    return any(h in low for h in NON_PORTRAIT_FILENAME_HINTS)


def is_open_portrait_candidate(filename: str, info: dict[str, Any]) -> bool:
    """Validate that a Commons image is an open-license portrait >= 180px."""
    if _is_non_portrait_filename(filename):
        return False
    mime = str(info.get("mime", ""))
    if not mime.startswith("image/") or mime == "image/svg+xml":
        return False
    if min(int(info.get("width", 0)), int(info.get("height", 0))) < 180:
        return False
    lic = str(info.get("license", "")).lower()
    return any(ok in lic for ok in ALLOWED_LICENSES)


def normalize_image_to_jpeg(raw: bytes) -> tuple[bytes, int, int] | None:
    """Normalize downloaded image bytes to JPEG if Pillow is available, else return raw JPEG bytes."""
    try:
        from PIL import Image
    except ImportError:
        return (raw, 0, 0) if raw.startswith(b"\xff\xd8") else None
    try:
        with Image.open(io.BytesIO(raw)) as im:
            rgb = im.convert("RGB")
            w, h = rgb.size
            if min(w, h) < 180:
                return None
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=88, optimize=True)
            return (buf.getvalue(), w, h)
    except Exception:
        return None


def _extract_family_links(by_id: dict[str, list[str]]) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Extract (fam_parents, fam_members) maps from all FAM records in by_id."""
    fam_parents: dict[str, list[str]] = {}
    fam_members: dict[str, list[str]] = {}
    for rid, rec in by_id.items():
        if not rec[0].endswith(" FAM"):
            continue
        parents: list[str] = []
        members: list[str] = []
        for line in rec:
            if line.startswith(("1 HUSB @", "1 WIFE @")):
                pid = line.split()[2].strip("@")
                parents.append(pid)
                members.append(pid)
            elif line.startswith("1 CHIL @"):
                members.append(line.split()[2].strip("@"))
        fam_parents[rid] = parents
        fam_members[rid] = members
    return (fam_parents, fam_members)


def compute_graph_priorities(
    summaries: dict[str, dict[str, Any]],
    fam_parents: dict[str, list[str]],
    fam_members: dict[str, list[str]],
    root_ids: set[str],
) -> tuple[dict[str, int], dict[str, int]]:
    """Return (direct_ancestors_depth, side_distance_from_direct) for all INDI records."""
    direct_depth: dict[str, int] = {}
    up_queue: deque[tuple[str, int]] = deque()
    for rid in sorted(root_ids):
        if rid in summaries:
            direct_depth[rid] = 0
            up_queue.append((rid, 0))

    while up_queue:
        pid, depth = up_queue.popleft()
        for fid in summaries[pid]["famc"]:
            for parent_id in fam_parents.get(fid, ()):
                if parent_id in summaries and (parent_id not in direct_depth or depth + 1 < direct_depth[parent_id]):
                    direct_depth[parent_id] = depth + 1
                    up_queue.append((parent_id, depth + 1))

    side_dist: dict[str, int] = dict.fromkeys(direct_depth, 0)
    side_queue: deque[str] = deque(sorted(direct_depth))
    while side_queue:
        pid = side_queue.popleft()
        cur_d = side_dist[pid]
        summ = summaries[pid]
        for fid in (*summ["famc"], *summ["fams"]):
            for neighbor in fam_members.get(fid, ()):
                if neighbor in summaries and neighbor not in side_dist:
                    side_dist[neighbor] = cur_d + 1
                    side_queue.append(neighbor)

    return (direct_depth, side_dist)


def _count_priority_tiers(
    qid_to_pid: dict[str, str],
    direct_depth: dict[str, int],
    *,
    expanded_parents: set[str],
    expanded_side: set[str],
    enriched: set[str],
    can_discover: bool,
) -> dict[str, int]:
    """Count pending QIDs per tier in O(N) without sorting."""
    counts: dict[str, int] = dict.fromkeys(TIER_ORDER, 0)
    for qid, pid in qid_to_pid.items():
        is_direct = pid in direct_depth
        if can_discover:
            if is_direct and qid not in expanded_parents:
                counts[TIER_DIRECT_DISCOVER] += 1
            if qid not in expanded_side:
                counts[TIER_SIDE_DISCOVER] += 1
        if qid not in enriched:
            counts[TIER_DIRECT_ENRICH if is_direct else TIER_SIDE_ENRICH] += 1
    return counts


def _next_active_tier(counts_or_queues: dict[str, Any]) -> str | None:
    return next((t for t in TIER_ORDER if counts_or_queues[t]), None)


def build_priority_queues(
    qid_to_pid: dict[str, str],
    direct_depth: dict[str, int],
    side_dist: dict[str, int],
    *,
    expanded_parents: set[str],
    expanded_side: set[str],
    enriched: set[str],
    can_discover: bool,
) -> dict[str, list[str]]:
    """Build the four ordered QID queues according to priority tiers."""
    direct_qids = [q for q, pid in qid_to_pid.items() if pid in direct_depth]
    direct_qids.sort(key=lambda q: (direct_depth[qid_to_pid[q]], qid_to_pid[q]))

    all_qids = list(qid_to_pid)
    all_qids.sort(key=lambda q: (side_dist.get(qid_to_pid[q], UNREACHABLE_DISTANCE), qid_to_pid[q]))

    return {
        TIER_DIRECT_DISCOVER: [q for q in direct_qids if q not in expanded_parents] if can_discover else [],
        TIER_DIRECT_ENRICH: [q for q in direct_qids if q not in enriched],
        TIER_SIDE_DISCOVER: [q for q in all_qids if q not in expanded_side] if can_discover else [],
        TIER_SIDE_ENRICH: [q for q in all_qids if qid_to_pid[q] not in direct_depth and q not in enriched],
    }


class WikidataClient:
    """Polite stdlib HTTP client for Wikidata, Wikipedia REST summaries, and Wikimedia Commons."""

    def __init__(self, user_agent: str = DEFAULT_USER_AGENT, languages: str = "en|ru|de|fr|pl") -> None:
        self.user_agent = user_agent
        self.languages = languages
        self._opener, self._pinned_ips = build_safe_opener(
            validator=_WIKIMEDIA_URL_VALIDATOR,
            disable_proxies=True,
        )

    def close(self) -> None:
        return None

    def _get_bytes(
        self,
        url: str,
        params: dict[str, str] | None = None,
        *,
        max_bytes: int = MAX_WIKIMEDIA_JSON_BYTES,
        label: str = "Wikimedia response",
    ) -> bytes | None:
        full_url = f"{url}?{urllib.parse.urlencode(params)}" if params else url
        try:
            body, status, _ctype = http_get_bytes(
                full_url,
                headers={"User-Agent": self.user_agent},
                timeout=25.0,
                max_bytes=max_bytes,
                label=label,
                retries=3,
                backoff_base=1.5,
                validator=_WIKIMEDIA_URL_VALIDATOR,
                disable_proxies=True,
                opener=self._opener,
                pinned_ips=self._pinned_ips,
            )
            return body if status == 200 else None
        except (HttpFetchError, ValueError) as exc:
            log.warning("Wikimedia fetch failed for %s: %s", full_url, exc)
            return None

    def _get_json(self, url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        raw = self._get_bytes(url, params=params)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    def fetch_entities(self, qids: list[str], props: str = "labels|claims|sitelinks") -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        unique = list(dict.fromkeys(qids))
        for i in range(0, len(unique), 50):
            batch = unique[i : i + 50]
            data = self._get_json(
                WIKIDATA_API,
                params={
                    "action": "wbgetentities",
                    "ids": "|".join(batch),
                    "props": props,
                    "languages": self.languages,
                    "format": "json",
                },
            )
            for qid, ent in data.get("entities", {}).items():
                if "missing" not in ent:
                    out[qid] = ent
            time.sleep(0.25)
        return out

    def fetch_labels(self, qids: list[str]) -> dict[str, str]:
        ents = self.fetch_entities(qids, props="labels")
        langs = tuple(self.languages.split("|"))
        return {qid: lbl for qid, ent in ents.items() if (lbl := best_label(ent, langs))}

    def fetch_commons_imageinfo(self, filenames: list[str], width: int = 900) -> dict[str, dict[str, Any]]:
        """Query Commons imageinfo with iiurlwidth to obtain valid thumbnail URLs and licenses."""
        out: dict[str, dict[str, Any]] = {}
        unique = list(dict.fromkeys(filenames))
        for i in range(0, len(unique), 25):
            batch = unique[i : i + 25]
            titles = "|".join(f"File:{fn}" for fn in batch)
            data = self._get_json(
                COMMONS_API,
                params={
                    "action": "query",
                    "titles": titles,
                    "prop": "imageinfo",
                    "iiprop": "url|size|mime|extmetadata",
                    "iiurlwidth": str(width),
                    "format": "json",
                },
            )
            for page in data.get("query", {}).get("pages", {}).values():
                title = str(page.get("title", "")).removeprefix("File:")
                infos = page.get("imageinfo") or []
                if not infos:
                    continue
                ii = infos[0]
                meta = ii.get("extmetadata") or {}
                lic = str((meta.get("LicenseShortName") or {}).get("value", ""))
                out[title] = {
                    "url": ii.get("thumburl") or ii.get("url") or "",
                    "orig_url": ii.get("url") or "",
                    "width": int(ii.get("thumbwidth") or ii.get("width") or 0),
                    "height": int(ii.get("thumbheight") or ii.get("height") or 0),
                    "mime": str(ii.get("mime", "")),
                    "license": lic,
                }
            time.sleep(0.25)
        return out

    def fetch_wiki_summary(self, lang: str, title: str) -> str:
        safe_lang = re.sub(r"[^a-z0-9-]", "", lang.lower()) or "en"
        encoded_title = urllib.parse.quote(title.replace(" ", "_"), safe="")
        url = f"https://{safe_lang}.wikipedia.org/api/rest_v1/page/summary/{encoded_title}"
        data = self._get_json(url)
        extract = clean_text(str(data.get("extract", "")))
        return extract[:600] if len(extract) >= 30 else ""

    def download_image(self, url: str, fallback_url: str = "") -> bytes | None:
        for candidate in (url, fallback_url):
            if not candidate:
                continue
            parsed = urllib.parse.urlparse(candidate)
            clean_url = urllib.parse.urlunparse(parsed._replace(query=""))
            raw = self._get_bytes(clean_url, max_bytes=MAX_PORTRAIT_BYTES, label="Wikimedia portrait")
            if raw:
                return raw
        return None


def _find_or_create_family(
    husb_pid: str | None,
    wife_pid: str | None,
    new_fam_recs: list[list[str]],
    by_id: dict[str, list[str]],
    fam_index: dict[tuple[str | None, str | None], str],
    next_fam_num: int,
) -> tuple[str, int]:
    key = (husb_pid, wife_pid)
    if key in fam_index:
        return (fam_index[key], next_fam_num)
    fid = f"F{next_fam_num}"
    next_fam_num += 1
    fam_rec = [f"0 @{fid}@ FAM"]
    if husb_pid:
        fam_rec.append(f"1 HUSB @{husb_pid}@")
        if f"1 FAMS @{fid}@" not in by_id[husb_pid]:
            by_id[husb_pid].append(f"1 FAMS @{fid}@")
    if wife_pid:
        fam_rec.append(f"1 WIFE @{wife_pid}@")
        if f"1 FAMS @{fid}@" not in by_id[wife_pid]:
            by_id[wife_pid].append(f"1 FAMS @{fid}@")
    new_fam_recs.append(fam_rec)
    by_id[fid] = fam_rec
    fam_index[key] = fid
    return (fid, next_fam_num)


def _link_child(child_pid: str, fid: str, by_id: dict[str, list[str]]) -> None:
    if f"1 CHIL @{child_pid}@" not in by_id[fid]:
        by_id[fid].append(f"1 CHIL @{child_pid}@")
    if f"1 FAMC @{fid}@" not in by_id[child_pid]:
        by_id[child_pid].append(f"1 FAMC @{fid}@")


def _link_family_relation(
    rel: str,
    sex: str,
    seed_pid: str,
    target_pid: str,
    seed_sum: dict[str, Any],
    new_fam_recs: list[list[str]],
    by_id: dict[str, list[str]],
    fam_index: dict[tuple[str | None, str | None], str],
    next_fam_num: int,
) -> int:
    if rel in ("father", "mother"):
        expected_sex, role_tag = ("M", "HUSB") if rel == "father" else ("F", "WIFE")
        if sex != expected_sex:
            return next_fam_num
        if seed_sum["famc"]:
            fid = seed_sum["famc"][0]
            if fid in by_id:
                if any(line.startswith(f"1 {role_tag} ") for line in by_id[fid]):
                    # Parent role is already occupied; never create a duplicate second FAMC
                    return next_fam_num
                by_id[fid].insert(1, f"1 {role_tag} @{target_pid}@")
                by_id[target_pid].append(f"1 FAMS @{fid}@")
                return next_fam_num
        husb, wife = (target_pid, None) if rel == "father" else (None, target_pid)
        fid, next_fam_num = _find_or_create_family(husb, wife, new_fam_recs, by_id, fam_index, next_fam_num)
        _link_child(seed_pid, fid, by_id)
        seed_sum["famc"].append(fid)
        return next_fam_num

    if rel == "spouse":
        if seed_sum["sex"] == "M" or (seed_sum["sex"] != "F" and sex == "F"):
            husb, wife = (seed_pid, target_pid)
        else:
            husb, wife = (target_pid, seed_pid)
        fid, next_fam_num = _find_or_create_family(husb, wife, new_fam_recs, by_id, fam_index, next_fam_num)
        if fid not in seed_sum["fams"]:
            seed_sum["fams"].append(fid)
        return next_fam_num

    if rel == "child":
        # Only reuse an existing FAMS when there is a single unambiguous family; otherwise create a single-parent FAM
        if len(seed_sum["fams"]) == 1:
            fid = seed_sum["fams"][0]
        else:
            husb, wife = (seed_pid, None) if seed_sum["sex"] == "M" else (None, seed_pid)
            fid, next_fam_num = _find_or_create_family(husb, wife, new_fam_recs, by_id, fam_index, next_fam_num)
            if fid not in seed_sum["fams"]:
                seed_sum["fams"].append(fid)
        _link_child(target_pid, fid, by_id)
    return next_fam_num


def _ensure_qid_note(rec: list[str], qid: str) -> None:
    if any(qid in line for line in rec):
        return
    rec.append(f"{PLACEHOLDER_NOTE_PREFIX}{qid}).")


def _index_gedcom(
    records: list[list[str]],
) -> tuple[
    dict[str, list[str]],
    dict[str, str],
    dict[str, dict[str, Any]],
    dict[tuple[str, str, int], str],
    dict[tuple[str | None, str | None], str],
    dict[str, list[str]],
    dict[str, list[str]],
    int,
    int,
]:
    by_id: dict[str, list[str]] = {}
    qid_to_pid: dict[str, str] = {}
    summaries: dict[str, dict[str, Any]] = {}
    name_year_index: dict[tuple[str, str, int], str] = {}
    fam_index: dict[tuple[str | None, str | None], str] = {}
    max_indi_num = 1000
    max_fam_num = 1000

    for rec in records:
        rid = record_id(rec)
        if not rid:
            continue
        by_id[rid] = rec
        if rec[0].endswith(" INDI"):
            m_num = re.search(r"(\d+)$", rid)
            if m_num:
                max_indi_num = max(max_indi_num, int(m_num.group(1)))
            summ = extract_person_summary(rec)
            summaries[rid] = summ
            if summ["qid"]:
                qid_to_pid[summ["qid"]] = rid
            if summ["birth_year"]:
                g_tok, s_tok = normalize_name_tokens(summ["name"])
                if g_tok and s_tok:
                    for dy in (-1, 0, 1):
                        name_year_index.setdefault((g_tok, s_tok, summ["birth_year"] + dy), rid)
        elif rec[0].endswith(" FAM"):
            m_num = re.search(r"(\d+)$", rid)
            if m_num:
                max_fam_num = max(max_fam_num, int(m_num.group(1)))
            h = next((line.split()[2].strip("@") for line in rec if line.startswith("1 HUSB @")), None)
            w = next((line.split()[2].strip("@") for line in rec if line.startswith("1 WIFE @")), None)
            if h or w:
                fam_index[(h, w)] = rid

    fam_parents, fam_members = _extract_family_links(by_id)
    return (
        by_id,
        qid_to_pid,
        summaries,
        name_year_index,
        fam_index,
        fam_parents,
        fam_members,
        max_indi_num,
        max_fam_num,
    )


def _enrich_targets(
    targets: list[tuple[str, str, str, dict[str, Any]]],
    by_id: dict[str, list[str]],
    summaries: dict[str, dict[str, Any]],
    wd: WikidataClient,
) -> tuple[int, list[tuple[str, str, str, str]]]:
    label_qids: list[str] = []
    for _pid, _nqid, _lbl, ent in targets:
        for prop, lim in (("P19", 1), ("P20", 1), ("P119", 1), ("P39", 2), ("P106", 3), ("P69", 2), ("P166", 2)):
            label_qids.extend(claim_qids(ent, prop)[:lim])
    labels_map = wd.fetch_labels(label_qids) if label_qids else {}

    enriched_fields = 0
    portrait_candidates: list[tuple[str, str, str, str]] = []
    for target_pid, nqid, label, ent in targets:
        rec = by_id[target_pid]
        b_claims = ent.get("claims", {}).get("P569", [])
        d_claims = ent.get("claims", {}).get("P570", [])
        b_str, _ = parse_wd_time(b_claims[0]) if b_claims else (None, None)
        d_str, _ = parse_wd_time(d_claims[0]) if d_claims else (None, None)
        if b_str and _set_event_subtag(rec, "BIRT", "DATE", b_str, insert_first=True):
            enriched_fields += 1
        if d_str and _set_event_subtag(rec, "DEAT", "DATE", d_str, insert_first=True):
            enriched_fields += 1

        for prop, tag in (("P19", "BIRT"), ("P20", "DEAT"), ("P119", "BURI")):
            qlist = claim_qids(ent, prop)
            if qlist and qlist[0] in labels_map and _set_event_subtag(rec, tag, "PLAC", labels_map[qlist[0]]):
                enriched_fields += 1
        if not any(line == "1 OCCU" or line.startswith("1 OCCU ") for line in rec):
            occ_qids = claim_qids(ent, "P39")[:2] + claim_qids(ent, "P106")[:3]
            occ_labels = list(dict.fromkeys(labels_map[q] for q in occ_qids if q in labels_map))
            if occ_labels:
                rec.insert(_fact_insert_pos(rec), f"1 OCCU {clean_text(', '.join(occ_labels))[:180]}")
                enriched_fields += 1

        sitelinks = ent.get("sitelinks", {})
        bio = ""
        for w_key, lang in (("enwiki", "en"), ("ruwiki", "ru"), ("dewiki", "de")):
            if w_key in sitelinks and sitelinks[w_key].get("title"):
                bio = wd.fetch_wiki_summary(lang, sitelinks[w_key]["title"])
                if bio:
                    break
        extras: list[str] = []
        edu = [labels_map[q] for q in claim_qids(ent, "P69")[:2] if q in labels_map]
        awd = [labels_map[q] for q in claim_qids(ent, "P166")[:2] if q in labels_map]
        if edu:
            extras.append("Education: " + ", ".join(edu))
        if awd:
            extras.append("Awards: " + ", ".join(awd))
        note_body = " ".join(p for p in (bio, "; ".join(extras)) if p)
        if note_body:
            new_note = f"1 NOTE {clean_text(note_body)} (Wikidata {nqid})"
            placeholder_idx = next(
                (i for i, line in enumerate(rec) if line.startswith(f"{PLACEHOLDER_NOTE_PREFIX}{nqid}")),
                None,
            )
            if placeholder_idx is not None:
                rec[placeholder_idx] = new_note
                enriched_fields += 1
            elif not any(line.startswith("1 NOTE ") and clean_text(note_body)[:60] in line for line in rec):
                rec.append(new_note)
                enriched_fields += 1
        else:
            _ensure_qid_note(rec, nqid)

        p18_files = claim_strings(ent, "P18")
        if p18_files and not summaries[target_pid]["has_obje"] and not _is_non_portrait_filename(p18_files[0]):
            portrait_candidates.append((target_pid, nqid, label, p18_files[0]))

    return (enriched_fields, portrait_candidates)


def _download_portraits(
    portrait_candidates: list[tuple[str, str, str, str]],
    *,
    max_portraits: int,
    dry_run: bool,
    media_dir: Path | None,
    by_id: dict[str, list[str]],
    wd: WikidataClient,
) -> int:
    if not portrait_candidates or max_portraits <= 0 or media_dir is None:
        return 0
    ii_map = wd.fetch_commons_imageinfo([c[3] for c in portrait_candidates])
    added = 0
    if not dry_run:
        media_dir.mkdir(parents=True, exist_ok=True)
    resolved_media = media_dir.resolve()
    for pid, nqid, label, fname in portrait_candidates:
        if added >= max_portraits:
            break
        info = ii_map.get(fname) or ii_map.get(fname.replace("_", " "))
        if not info or not is_open_portrait_candidate(fname, info):
            continue
        if dry_run:
            added += 1
            continue
        raw_img = wd.download_image(info["url"], info.get("orig_url", ""))
        if not raw_img:
            continue
        norm = normalize_image_to_jpeg(raw_img)
        if not norm:
            continue
        data_bytes, _w, _h = norm
        if not _SAFE_FILENAME_ID_RE.fullmatch(pid) or not QID_RE.fullmatch(nqid):
            log.warning("Skipping portrait write for unsafe IDs pid=%r qid=%r", pid, nqid)
            continue
        out_name = f"{pid}_frontier_{nqid.lower()}_portrait.jpg"
        dest_path = (resolved_media / out_name).resolve()
        if dest_path.parent != resolved_media:
            log.warning("Refusing portrait path escaping media_dir: %s", out_name)
            continue
        atomic_write_bytes(dest_path, data_bytes)
        title = clean_text(f"{label} (portrait, Wikimedia Commons, {info['license']}, Wikidata {nqid})")
        by_id[pid].extend(["1 OBJE", "2 FORM jpg", f"2 TITL {title}", f"2 FILE {out_name}"])
        added += 1
    return added


def run_frontier_cycle(
    gedcom_path: Path,
    *,
    state_path: Path | None = None,
    root_ids: set[str] | None = None,
    media_dir: Path | None = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
    max_new: int = DEFAULT_MAX_NEW_PER_RUN,
    max_people: int = DEFAULT_MAX_PEOPLE,
    max_portraits: int = DEFAULT_MAX_PORTRAITS_PER_RUN,
    dry_run: bool = True,
    client: WikidataClient | None = None,
    reference_year: int | None = None,
) -> dict[str, Any]:
    """Execute one bounded 4-tier prioritized frontier cycle on any GEDCOM 5.5.1 file."""
    resolved_state = state_path or gedcom_path.with_name("frontier_state.json")
    ref_yr = reference_year if reference_year is not None else date.today().year
    records = split_gedcom_records(gedcom_path.read_text(encoding="utf-8-sig"))
    state = load_frontier_state(resolved_state)
    state["max_people"] = max_people

    (
        by_id,
        qid_to_pid,
        summaries,
        name_year_index,
        fam_index,
        fam_parents,
        fam_members,
        max_indi_num,
        max_fam_num,
    ) = _index_gedcom(records)

    total_people = len(summaries)
    roots = root_ids or set()
    direct_depth, side_dist = compute_graph_priorities(summaries, fam_parents, fam_members, roots)
    expanded_parents = set(state.get("expanded_parents_qids", []))
    expanded_side = set(state.get("expanded_side_qids", []))
    enriched_set = set(state.get("enriched_qids", []))

    queues = build_priority_queues(
        qid_to_pid,
        direct_depth,
        side_dist,
        expanded_parents=expanded_parents,
        expanded_side=expanded_side,
        enriched=enriched_set,
        can_discover=total_people < max_people,
    )
    active_tier = _next_active_tier(queues)
    batch_qids = queues[active_tier][:batch_size] if active_tier else []

    stats: dict[str, Any] = {
        "fire_ts": datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ"),
        "dry_run": dry_run,
        "active_tier": active_tier or "idle",
        "batch_seeds": len(batch_qids),
        "expanded_this_run": 0,
        "enriched_this_run": 0,
        "new_people": 0,
        "linked_existing": 0,
        "new_portraits": 0,
        "enriched_fields": 0,
        "total_people": total_people,
        "queue_remaining": max(0, len(queues[active_tier]) - len(batch_qids)) if active_tier else 0,
        "tier_counts": {k: len(v) for k, v in queues.items()},
    }
    if not active_tier or not batch_qids:
        return stats

    own_client = client is None
    wd = client or WikidataClient()
    try:
        new_indi_recs: list[list[str]] = []
        new_fam_recs: list[list[str]] = []

        if active_tier in (TIER_DIRECT_DISCOVER, TIER_SIDE_DISCOVER):
            edge_specs: tuple[tuple[str, str], ...] = (
                (("P22", "father"), ("P25", "mother"))
                if active_tier == TIER_DIRECT_DISCOVER
                else (("P22", "father"), ("P25", "mother"), ("P26", "spouse"), ("P40", "child"))
            )
            seed_ents = wd.fetch_entities(batch_qids, props="claims")
            edges_by_seed: dict[str, list[tuple[str, str]]] = {}
            neighbor_qids: list[str] = []
            for sqid in batch_qids:
                ent = seed_ents.get(sqid)
                if not ent:
                    continue
                seed_edges: list[tuple[str, str]] = []
                for prop, rel in edge_specs:
                    for nqid in claim_qids(ent, prop):
                        seed_edges.append((rel, nqid))
                        if nqid not in qid_to_pid:
                            neighbor_qids.append(nqid)
                edges_by_seed[sqid] = seed_edges

            neighbor_ents = wd.fetch_entities(neighbor_qids, props="labels|claims") if neighbor_qids else {}
            next_indi_num = max_indi_num + 1
            next_fam_num = max_fam_num + 1
            completed_seeds: list[str] = []

            for sqid in batch_qids:
                if sqid not in edges_by_seed:
                    continue
                seed_pid = qid_to_pid.get(sqid)
                if not seed_pid or seed_pid not in by_id:
                    completed_seeds.append(sqid)
                    continue
                seed_sum = summaries[seed_pid]
                truncated = False

                for rel, nqid in edges_by_seed[sqid]:
                    if nqid in qid_to_pid:
                        continue
                    ent = neighbor_ents.get(nqid)
                    if not ent or "Q5" not in claim_qids(ent, "P31"):
                        continue
                    label = best_label(ent)
                    if not label or len(label.split()) < 2:
                        continue
                    sex_qids = claim_qids(ent, "P21")
                    sex = "M" if "Q6581097" in sex_qids else ("F" if "Q6581072" in sex_qids else "")
                    if not sex:
                        continue
                    b_claims = ent.get("claims", {}).get("P569", [])
                    d_claims = ent.get("claims", {}).get("P570", [])
                    b_str, b_yr = parse_wd_time(b_claims[0], max_year=ref_yr) if b_claims else (None, None)
                    d_str, _ = parse_wd_time(d_claims[0], max_year=ref_yr) if d_claims else (None, None)
                    if b_yr is None and d_str is None:
                        continue
                    # Skip living Wikidata individuals (no death date and born within 105 years)
                    if d_str is None and (b_yr is None or b_yr > ref_yr - 105):
                        continue
                    if rel in ("father", "mother") and not is_age_plausible(b_yr, seed_sum["birth_year"]):
                        continue
                    if rel == "child" and not is_age_plausible(seed_sum["birth_year"], b_yr):
                        continue

                    g_tok, s_tok = normalize_name_tokens(label)
                    matched_pid = name_year_index.get((g_tok, s_tok, b_yr)) if (b_yr and g_tok and s_tok) else None
                    if matched_pid and matched_pid in by_id and not summaries[matched_pid]["qid"]:
                        qid_to_pid[nqid] = matched_pid
                        summaries[matched_pid]["qid"] = nqid
                        _ensure_qid_note(by_id[matched_pid], nqid)
                        stats["linked_existing"] += 1
                        continue

                    if total_people >= max_people or stats["new_people"] >= max_new:
                        truncated = True
                        continue

                    target_pid = f"I{next_indi_num}"
                    next_indi_num += 1
                    ged_name, givn, surn = format_gedcom_name(label)
                    new_rec = [f"0 @{target_pid}@ INDI", f"1 NAME {ged_name}", f"2 GIVN {givn}"]
                    if surn:
                        new_rec.append(f"2 SURN {surn}")
                    new_rec.append(f"1 SEX {sex}")
                    if b_str:
                        new_rec.extend(["1 BIRT", f"2 DATE {b_str}"])
                    if d_str:
                        new_rec.extend(["1 DEAT", f"2 DATE {d_str}"])
                    _ensure_qid_note(new_rec, nqid)

                    new_indi_recs.append(new_rec)
                    by_id[target_pid] = new_rec
                    summaries[target_pid] = {
                        "name": ged_name,
                        "sex": sex,
                        "birth_year": b_yr,
                        "qid": nqid,
                        "fams": [],
                        "famc": [],
                        "has_obje": False,
                    }
                    if b_yr and g_tok and s_tok:
                        for dy in (-1, 0, 1):
                            name_year_index.setdefault((g_tok, s_tok, b_yr + dy), target_pid)
                    qid_to_pid[nqid] = target_pid
                    total_people += 1
                    stats["new_people"] += 1
                    next_fam_num = _link_family_relation(
                        rel, sex, seed_pid, target_pid, seed_sum, new_fam_recs, by_id, fam_index, next_fam_num
                    )

                if not truncated:
                    completed_seeds.append(sqid)

            if active_tier == TIER_DIRECT_DISCOVER:
                expanded_parents.update(completed_seeds)
            else:
                expanded_side.update(completed_seeds)
                expanded_parents.update(completed_seeds)
            stats["expanded_this_run"] = len(completed_seeds)
        else:
            batch_ents = wd.fetch_entities(batch_qids)
            targets: list[tuple[str, str, str, dict[str, Any]]] = []
            enriched_batch: list[str] = []
            for qid in batch_qids:
                pid = qid_to_pid.get(qid)
                ent = batch_ents.get(qid)
                if not pid or pid not in by_id:
                    enriched_batch.append(qid)
                    continue
                if not ent:
                    # Do NOT mark failed/empty remote fetches as permanently enriched
                    continue
                label = best_label(ent) or summaries[pid]["name"].replace("/", "")
                targets.append((pid, qid, label, ent))
                enriched_batch.append(qid)

            enriched_fields, portrait_candidates = _enrich_targets(targets, by_id, summaries, wd)
            stats["enriched_fields"] = enriched_fields
            stats["new_portraits"] = _download_portraits(
                portrait_candidates,
                max_portraits=max_portraits,
                dry_run=dry_run,
                media_dir=media_dir,
                by_id=by_id,
                wd=wd,
            )
            enriched_set.update(enriched_batch)
            stats["enriched_this_run"] = len(enriched_batch)

        if new_indi_recs or new_fam_recs:
            for pid, rec in by_id.items():
                if pid in summaries:
                    summaries[pid]["famc"] = [ln.split()[2].strip("@") for ln in rec if ln.startswith("1 FAMC @")]
                    summaries[pid]["fams"] = [ln.split()[2].strip("@") for ln in rec if ln.startswith("1 FAMS @")]
            post_fam_parents, post_fam_members = _extract_family_links(by_id)
            post_direct, _ = compute_graph_priorities(summaries, post_fam_parents, post_fam_members, roots)
        else:
            post_direct = direct_depth
        post_counts = _count_priority_tiers(
            qid_to_pid,
            post_direct,
            expanded_parents=expanded_parents,
            expanded_side=expanded_side,
            enriched=enriched_set,
            can_discover=total_people < max_people,
        )
        stats["total_people"] = total_people
        stats["tier_counts"] = post_counts
        stats["queue_remaining"] = post_counts[active_tier]

        if dry_run:
            return stats

        if new_indi_recs:
            trlr_pos = next((i for i, r in enumerate(records) if r[0].startswith("0 TRLR")), len(records))
            fam_pos = next((i for i, r in enumerate(records) if r[0].endswith(" FAM")), trlr_pos)
            records[fam_pos:fam_pos] = new_indi_recs
        if new_fam_recs:
            trlr_pos = next((i for i, r in enumerate(records) if r[0].startswith("0 TRLR")), len(records))
            records[trlr_pos:trlr_pos] = new_fam_recs

        if stats["new_people"] or stats["linked_existing"] or stats["new_portraits"] or stats["enriched_fields"]:
            atomic_write_text(gedcom_path, "\n".join(line for rec in records for line in rec) + "\n")

        state["schema_version"] = 2
        state["expanded_parents_qids"] = sorted(expanded_parents)
        state["expanded_side_qids"] = sorted(expanded_side)
        state["enriched_qids"] = sorted(enriched_set)
        state.pop("expanded_qids", None)
        state["runs"] = [*state.get("runs", []), stats]
        save_frontier_state(resolved_state, state)
        return stats
    finally:
        if own_client:
            wd.close()


def _parse_roots(raw: str) -> set[str]:
    return {tok.strip().strip("@") for tok in raw.split(",") if tok.strip()}


def cmd_status(gedcom_path: Path, state_path: Path | None, root_ids: set[str]) -> dict[str, Any]:
    resolved_state = state_path or gedcom_path.with_name("frontier_state.json")
    records = split_gedcom_records(gedcom_path.read_text(encoding="utf-8-sig"))
    _, qid_to_pid, summaries, _, _, fam_parents, fam_members, _, _ = _index_gedcom(records)
    state = load_frontier_state(resolved_state)
    direct_depth, _ = compute_graph_priorities(summaries, fam_parents, fam_members, root_ids)
    max_people = int(state.get("max_people", DEFAULT_MAX_PEOPLE))
    tier_counts = _count_priority_tiers(
        qid_to_pid,
        direct_depth,
        expanded_parents=set(state.get("expanded_parents_qids", [])),
        expanded_side=set(state.get("expanded_side_qids", [])),
        enriched=set(state.get("enriched_qids", [])),
        can_discover=len(summaries) < max_people,
    )
    return {
        "total_people": len(summaries),
        "max_people": max_people,
        "roots": sorted(root_ids),
        "direct_ancestors": len(direct_depth),
        "known_qids": len(qid_to_pid),
        "tier_counts": tier_counts,
        "next_tier": _next_active_tier(tier_counts) or "idle",
        "recent_runs": (state.get("runs") or [])[:5],
    }


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description="Generic 4-tier prioritized GEDCOM frontier crawler.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_stat = sub.add_parser("status", help="Show frontier queue counts and recent runs.")
    p_stat.add_argument("--gedcom", type=Path, required=True)
    p_stat.add_argument("--state", type=Path, default=None)
    p_stat.add_argument("--roots", type=str, default="", help="Comma-separated focal INDI IDs (e.g. I1,I2).")

    p_run = sub.add_parser("run", help="Execute one prioritized discovery or enrichment cycle.")
    p_run.add_argument("--gedcom", type=Path, required=True)
    p_run.add_argument("--state", type=Path, default=None)
    p_run.add_argument("--roots", type=str, default="", help="Comma-separated focal INDI IDs (e.g. I1,I2).")
    p_run.add_argument("--media-dir", type=Path, default=None, help="Directory for downloaded Commons portraits.")
    p_run.add_argument("--batch", type=int, default=DEFAULT_BATCH_SIZE)
    p_run.add_argument("--max-new", type=int, default=DEFAULT_MAX_NEW_PER_RUN)
    p_run.add_argument("--max-people", type=int, default=DEFAULT_MAX_PEOPLE)
    p_run.add_argument("--max-portraits", type=int, default=DEFAULT_MAX_PORTRAITS_PER_RUN)
    p_run.add_argument("--apply", action="store_true", help="Write changes to GEDCOM/state (default is dry-run).")

    args = parser.parse_args(argv)
    roots = _parse_roots(args.roots)
    try:
        if args.command == "status":
            summary = cmd_status(args.gedcom, args.state, roots)
            sys.stdout.write(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
            return 0
        stats = run_frontier_cycle(
            args.gedcom,
            state_path=args.state,
            root_ids=roots,
            media_dir=args.media_dir,
            batch_size=args.batch,
            max_new=args.max_new,
            max_people=args.max_people,
            max_portraits=args.max_portraits,
            dry_run=not args.apply,
        )
        sys.stdout.write(json.dumps(stats, ensure_ascii=False, indent=2) + "\n")
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        log.error("frontier_crawler failed: %s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
