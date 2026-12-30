#!/usr/bin/env python3
"""Global probabilistic genealogical record-linkage engine (Fellegi-Sunter + ABE margin guard).

Implements:
- Daitch-Mokotoff Soundex (multi-branch 6-digit phonetic codes for Eastern European / Ashkenazi / German names)
- Double Metaphone (compact phonetic encoder for Western European / Anglophone / Romance names)
- Jaro-Winkler string similarity
- 10 global naming-system normalizers (Slavic, Hispanic, Nordic, Germanic, Ashkenazi,
  Scottish/Irish, Arabic, East Asian, Dutch, French)
- Fellegi-Sunter log-likelihood ratio scoring with surname term-frequency (TF) adjustment
- Abramitzky-Boustan-Eriksson (ABE) homonym runner-up margin guard

Zero external dependencies (Python 3.11+ stdlib only).
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

if __package__:
    from . import configure_utf8_stdio
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from scripts import configure_utf8_stdio

log = logging.getLogger(__name__)

# --- Cyrillic & diacritic folding ---

_CYRILLIC_TO_LATIN: dict[str, str] = {
    "а": "a",
    "б": "b",
    "в": "v",
    "г": "g",
    "ґ": "g",
    "д": "d",
    "е": "e",
    "ё": "e",
    "є": "ye",
    "ж": "zh",
    "з": "z",
    "и": "i",
    "і": "i",
    "ї": "yi",
    "й": "y",
    "к": "k",
    "л": "l",
    "м": "m",
    "н": "n",
    "о": "o",
    "п": "p",
    "р": "r",
    "с": "s",
    "т": "t",
    "у": "u",
    "ў": "u",
    "ф": "f",
    "х": "kh",
    "ц": "ts",
    "ч": "ch",
    "ш": "sh",
    "щ": "shch",
    "ъ": "",
    "ы": "y",
    "ь": "",
    "э": "e",
    "ю": "yu",
    "я": "ya",
    "ѣ": "e",
    "ѳ": "f",
    "ѵ": "i",
}


def ascii_fold(text: str) -> str:
    """Transliterate Cyrillic and fold Latin diacritics to lowercase ASCII."""
    lower = text.lower().strip()
    trans = "".join(_CYRILLIC_TO_LATIN.get(ch, ch) for ch in lower)
    decomposed = unicodedata.normalize("NFKD", trans)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    stripped = stripped.replace("ß", "ss").replace("ø", "o").replace("ł", "l").replace("đ", "d")
    return re.sub(r"[^a-z\s'-]", " ", stripped)


def _compare_fold(text: str) -> str:
    """Fold Latin/Cyrillic to ASCII, or preserve NFKC casefolded native text for non-Latin scripts."""
    folded = ascii_fold(text).strip()
    if folded:
        return folded
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text).casefold()).strip()


# --- 10 Global Naming Systems ---

_SLAVIC_STEM_ENDINGS: tuple[tuple[str, str], ...] = (
    ("skaya", "sk"),
    ("skiy", "sk"),
    ("skii", "sk"),
    ("skoy", "sk"),
    ("sky", "sk"),
    ("ski", "sk"),
    ("ska", "sk"),
    ("cka", "ck"),
    ("cki", "ck"),
    ("ova", "ov"),
    ("eva", "ev"),
    ("ina", "in"),
    ("yna", "yn"),
    ("aya", "y"),
    ("oy", "y"),
)

_NORDIC_PATRONYMIC_RE = re.compile(r"(sson|son|sen|dotter|datter)$")
_GERMAN_PARTICLES = {"von", "vom", "zu", "zum", "zur", "der", "van"}
_DUTCH_PARTICLES = {"van", "de", "den", "der", "het", "ter", "ten", "te", "op", "in"}
_FRENCH_PARTICLES = {"de", "du", "des", "la", "le", "les", "d", "l", "dit", "dite"}
_HISPANIC_PARTICLES = {"de", "del", "la", "las", "los", "y", "e"}
_ARABIC_PREFIXES = ("al-", "el-", "al ", "el ")
_ARABIC_CONNECTORS = {"ibn", "bin", "bint", "abu", "umm", "al", "el"}

SUPPORTED_NAMING_SYSTEMS = (
    "auto",
    "slavic",
    "hispanic",
    "nordic",
    "germanic",
    "ashkenazi",
    "scottish_irish",
    "arabic",
    "east_asian",
    "dutch",
    "french",
)


def normalize_surname(surname: str, *, system: str = "auto") -> list[str]:
    """Return canonical normalized surname token(s) for a given global naming system."""
    raw = _compare_fold(surname)
    if not raw:
        return []
    tokens = [t for t in re.split(r"[\s'-]+", raw) if t]
    if not tokens:
        return []

    sys_key = system.lower()
    if sys_key == "slavic":
        base = tokens[-1]
        for suffix, stem in _SLAVIC_STEM_ENDINGS:
            if base.endswith(suffix) and len(base) > len(suffix) + 1:
                base = base[: -len(suffix)] + stem
                break
        return [base]

    if sys_key == "hispanic":
        # Double surname (paternal + maternal): return both non-particle components
        core = [t for t in tokens if t not in _HISPANIC_PARTICLES]
        return core[:2] if core else [tokens[0]]

    if sys_key == "nordic":
        base = tokens[-1]
        stem = _NORDIC_PATRONYMIC_RE.sub("", base)
        out = [base]
        if stem and stem != base:
            out.append(stem)
            if stem.endswith("s") and len(stem) > 3:
                out.append(stem[:-1])
        return out

    if sys_key == "germanic":
        core = [t for t in tokens if t not in _GERMAN_PARTICLES]
        joined = "".join(core or tokens)
        joined = joined.replace("ae", "a").replace("oe", "o").replace("ue", "u")
        return [joined]

    if sys_key == "ashkenazi":
        joined = "".join(tokens)
        # Common Yiddish/German/Slavic transliteration equivalences
        variants = {joined}
        variants.add(re.sub(r"sch", "sh", joined))
        variants.add(re.sub(r"tz|cz", "ts", joined))
        variants.add(re.sub(r"^w", "v", joined))
        return sorted(variants)

    if sys_key == "scottish_irish":
        joined = "".join(tokens)
        if joined.startswith("mc") and len(joined) > 3:
            return ["mac" + joined[2:], joined]
        if joined.startswith("o") and "'" in raw and len(joined) > 2:
            return [joined[1:], joined]
        return [joined]

    if sys_key == "arabic":
        cleaned = raw
        for pref in _ARABIC_PREFIXES:
            if cleaned.startswith(pref):
                cleaned = cleaned[len(pref) :]
        core = [t for t in re.split(r"[\s'-]+", cleaned) if t and t not in _ARABIC_CONNECTORS]
        return core or [tokens[-1]]

    if sys_key == "east_asian":
        # Common romanization equivalences (Wade-Giles / Pinyin / Korean)
        wg_map = {
            "chang": "zhang",
            "chen": "chen",
            "chou": "zhou",
            "chu": "zhu",
            "hsu": "xu",
            "hsieh": "xie",
            "tsai": "cai",
            "tsao": "cao",
            "teng": "deng",
            "kuo": "guo",
            "lee": "li",
            "park": "bak",
            "kim": "gim",
        }
        first = tokens[0]
        mapped = wg_map.get(first, first)
        return sorted({first, mapped})

    if sys_key == "dutch":
        core = [t for t in tokens if t not in _DUTCH_PARTICLES]
        return ["".join(core or tokens)]

    if sys_key == "french":
        # Handle "dit" aliases: "Tremblay dit Lucon" -> ["tremblay", "lucon"]
        if "dit" in tokens or "dite" in tokens:
            sep = "dit" if "dit" in tokens else "dite"
            idx = tokens.index(sep)
            left = "".join(t for t in tokens[:idx] if t not in _FRENCH_PARTICLES)
            right = "".join(t for t in tokens[idx + 1 :] if t not in _FRENCH_PARTICLES)
            return [x for x in (left, right) if x]
        core = [t for t in tokens if t not in _FRENCH_PARTICLES]
        return ["".join(core or tokens)]

    # "auto": apply light Slavic normalization + particle stripping
    base = tokens[-1]
    for suffix, stem in _SLAVIC_STEM_ENDINGS:
        if base.endswith(suffix) and len(base) > len(suffix) + 2:
            return [base[: -len(suffix)] + stem, base]
    core = [t for t in tokens if t not in _DUTCH_PARTICLES and t not in _FRENCH_PARTICLES]
    joined = "".join(core or tokens)
    return [joined]


# --- Daitch-Mokotoff Soundex ---
# Tuple format: (pattern, start_codes, before_vowel_codes, other_codes)
# Codes are tuples of strings to support multi-branching (e.g. CH -> ("5", "4")).

_VOWELS = frozenset("aeiouy")

_DM_RULES: tuple[tuple[str, tuple[str, ...], tuple[str, ...], tuple[str, ...]], ...] = (
    ("schtsch", ("2",), ("4",), ("4",)),
    ("schtsh", ("2",), ("4",), ("4",)),
    ("schtch", ("2",), ("4",), ("4",)),
    ("shtch", ("2",), ("4",), ("4",)),
    ("shch", ("2",), ("4",), ("4",)),
    ("stch", ("2",), ("4",), ("4",)),
    ("stsch", ("2",), ("4",), ("4",)),
    ("strz", ("2",), ("4",), ("4",)),
    ("strs", ("2",), ("4",), ("4",)),
    ("szcz", ("2",), ("4",), ("4",)),
    ("szcs", ("2",), ("4",), ("4",)),
    ("tsch", ("4",), ("4",), ("4",)),
    ("ttsch", ("4",), ("4",), ("4",)),
    ("ttch", ("4",), ("4",), ("4",)),
    ("schd", ("2",), ("43",), ("43",)),
    ("scht", ("2",), ("43",), ("43",)),
    ("dzh", ("4",), ("4",), ("4",)),
    ("sch", ("4",), ("4",), ("4",)),
    ("sht", ("2",), ("43",), ("43",)),
    ("szt", ("2",), ("43",), ("43",)),
    ("tch", ("4",), ("4",), ("4",)),
    ("chs", ("5",), ("54",), ("54",)),
    ("czs", ("4",), ("4",), ("4",)),
    ("drz", ("4",), ("4",), ("4",)),
    ("drs", ("4",), ("4",), ("4",)),
    ("dsh", ("4",), ("4",), ("4",)),
    ("trz", ("4",), ("4",), ("4",)),
    ("trs", ("4",), ("4",), ("4",)),
    ("tsh", ("4",), ("4",), ("4",)),
    ("ai", ("0",), ("1",), ("",)),
    ("aj", ("0",), ("1",), ("",)),
    ("ay", ("0",), ("1",), ("",)),
    ("au", ("0",), ("7",), ("",)),
    ("ch", ("5", "4"), ("5", "4"), ("5", "4")),
    ("ck", ("5", "45"), ("5", "45"), ("5", "45")),
    ("cs", ("4",), ("4",), ("4",)),
    ("cz", ("4",), ("4",), ("4",)),
    ("ds", ("4",), ("4",), ("4",)),
    ("dz", ("4",), ("4",), ("4",)),
    ("ei", ("0",), ("1",), ("",)),
    ("ej", ("0",), ("1",), ("",)),
    ("ey", ("0",), ("1",), ("",)),
    ("eu", ("1",), ("1",), ("",)),
    ("fb", ("7",), ("7",), ("7",)),
    ("ia", ("1",), ("",), ("",)),
    ("ie", ("1",), ("",), ("",)),
    ("io", ("1",), ("",), ("",)),
    ("iu", ("1",), ("",), ("",)),
    ("kh", ("5",), ("5",), ("5",)),
    ("ks", ("5",), ("54",), ("54",)),
    ("mn", ("66",), ("66",), ("66",)),
    ("nm", ("66",), ("66",), ("66",)),
    ("oi", ("0",), ("1",), ("",)),
    ("oj", ("0",), ("1",), ("",)),
    ("oy", ("0",), ("1",), ("",)),
    ("pf", ("7",), ("7",), ("7",)),
    ("ph", ("7",), ("7",), ("7",)),
    ("rz", ("94", "4"), ("94", "4"), ("94", "4")),
    ("rs", ("94", "4"), ("94", "4"), ("94", "4")),
    ("sc", ("2",), ("4",), ("4",)),
    ("sh", ("4",), ("4",), ("4",)),
    ("st", ("2",), ("43",), ("43",)),
    ("sz", ("4",), ("4",), ("4",)),
    ("tc", ("4",), ("4",), ("4",)),
    ("th", ("3",), ("3",), ("3",)),
    ("ts", ("4",), ("4",), ("4",)),
    ("tz", ("4",), ("4",), ("4",)),
    ("ui", ("0",), ("1",), ("",)),
    ("uj", ("0",), ("1",), ("",)),
    ("uy", ("0",), ("1",), ("",)),
    ("zd", ("2",), ("43",), ("43",)),
    ("zh", ("4",), ("4",), ("4",)),
    ("zs", ("4",), ("4",), ("4",)),
    ("a", ("0",), ("",), ("",)),
    ("b", ("7",), ("7",), ("7",)),
    ("c", ("5", "4"), ("5", "4"), ("5", "4")),
    ("d", ("3",), ("3",), ("3",)),
    ("e", ("0",), ("",), ("",)),
    ("f", ("7",), ("7",), ("7",)),
    ("g", ("5",), ("5",), ("5",)),
    ("h", ("5",), ("5",), ("",)),
    ("i", ("0",), ("",), ("",)),
    ("j", ("1", "4"), ("1", "4"), ("1", "4")),
    ("k", ("5",), ("5",), ("5",)),
    ("l", ("8",), ("8",), ("8",)),
    ("m", ("6",), ("6",), ("6",)),
    ("n", ("6",), ("6",), ("6",)),
    ("o", ("0",), ("",), ("",)),
    ("p", ("7",), ("7",), ("7",)),
    ("q", ("5",), ("5",), ("5",)),
    ("r", ("9",), ("9",), ("9",)),
    ("s", ("4",), ("4",), ("4",)),
    ("t", ("3",), ("3",), ("3",)),
    ("u", ("0",), ("",), ("",)),
    ("v", ("7",), ("7",), ("7",)),
    ("w", ("7",), ("7",), ("7",)),
    ("x", ("5",), ("54",), ("54",)),
    ("y", ("1",), ("",), ("",)),
    ("z", ("4",), ("4",), ("4",)),
)


def daitch_mokotoff(name: str) -> list[str]:
    """Compute sorted unique 6-digit Daitch-Mokotoff Soundex codes for a surname."""
    word = re.sub(r"[^a-z]", "", ascii_fold(name))
    if not word:
        return []
    # Each branch is (code_str, last_code_emitted)
    branches: list[tuple[str, str]] = [("", "")]
    pos = 0
    n = len(word)
    while pos < n:
        matched = False
        for pat, start_c, bv_c, other_c in _DM_RULES:
            if word.startswith(pat, pos):
                next_pos = pos + len(pat)
                before_vowel = next_pos < n and word[next_pos] in _VOWELS
                options = start_c if pos == 0 else (bv_c if before_vowel else other_c)
                new_branches: list[tuple[str, str]] = []
                for code_so_far, prev_code in branches:
                    for opt in options:
                        if not opt:
                            new_branches.append((code_so_far, ""))
                        elif opt == prev_code and opt != "66":
                            new_branches.append((code_so_far, opt))
                        else:
                            new_branches.append((code_so_far + opt, opt))
                # Deduplicate intermediate branches to prevent exponential blowup
                seen: set[tuple[str, str]] = set()
                branches = []
                for br in new_branches:
                    key = (br[0][:6], br[1])
                    if key not in seen:
                        seen.add(key)
                        branches.append(br)
                pos = next_pos
                matched = True
                break
        if not matched:
            pos += 1
    return sorted({(code + "000000")[:6] for code, _ in branches})


# --- Compact Double Metaphone ---


def double_metaphone(name: str) -> tuple[str, str]:
    """Compute (primary, secondary) phonetic keys using a compact Double Metaphone ruleset."""
    s = re.sub(r"[^a-z]", "", ascii_fold(name))
    if not s:
        return ("", "")
    prim: list[str] = []
    sec: list[str] = []
    i = 0
    n = len(s)
    while i < n and (len(prim) < 6 or len(sec) < 6):
        ch = s[i]
        nxt = s[i + 1] if i + 1 < n else ""
        if ch in _VOWELS:
            if i == 0:
                prim.append("A")
                sec.append("A")
            i += 1
        elif ch == "b":
            prim.append("P")
            sec.append("P")
            i += 2 if nxt == "b" else 1
        elif ch == "c":
            if s.startswith("ch", i):
                prim.append("X")
                sec.append("K")
                i += 2
            elif nxt in ("i", "e", "y"):
                prim.append("S")
                sec.append("S")
                i += 1
            else:
                prim.append("K")
                sec.append("K")
                i += 2 if nxt in ("c", "k") else 1
        elif ch == "d":
            if s.startswith("dg", i):
                prim.append("J")
                sec.append("J")
                i += 2
            else:
                prim.append("T")
                sec.append("T")
                i += 2 if nxt in ("d", "t") else 1
        elif ch == "f":
            prim.append("F")
            sec.append("F")
            i += 2 if nxt == "f" else 1
        elif ch == "g":
            if nxt == "h":
                if i == 0:
                    prim.append("K")
                    sec.append("K")
                i += 2
            elif nxt in ("i", "e", "y"):
                prim.append("J")
                sec.append("K")
                i += 1
            else:
                prim.append("K")
                sec.append("K")
                i += 2 if nxt == "g" else 1
        elif ch == "h":
            if (i == 0 or s[i - 1] in _VOWELS) and nxt in _VOWELS:
                prim.append("H")
                sec.append("H")
            i += 1
        elif ch == "j":
            prim.append("J")
            sec.append("H")
            i += 1
        elif ch == "k":
            prim.append("K")
            sec.append("K")
            i += 2 if nxt == "k" else 1
        elif ch == "l":
            prim.append("L")
            sec.append("L")
            i += 2 if nxt == "l" else 1
        elif ch == "m":
            prim.append("M")
            sec.append("M")
            i += 2 if nxt == "m" else 1
        elif ch == "n":
            prim.append("N")
            sec.append("N")
            i += 2 if nxt == "n" else 1
        elif ch == "p":
            if nxt == "h":
                prim.append("F")
                sec.append("F")
                i += 2
            else:
                prim.append("P")
                sec.append("P")
                i += 2 if nxt == "p" else 1
        elif ch == "q":
            prim.append("K")
            sec.append("K")
            i += 1
        elif ch == "r":
            prim.append("R")
            sec.append("R")
            i += 2 if nxt == "r" else 1
        elif ch == "s":
            if s.startswith("sh", i) or s.startswith("sch", i):
                prim.append("X")
                sec.append("X")
                i += 3 if s.startswith("sch", i) else 2
            else:
                prim.append("S")
                sec.append("S")
                i += 2 if nxt == "s" else 1
        elif ch == "t":
            if nxt == "h":
                prim.append("0")
                sec.append("T")
                i += 2
            else:
                prim.append("T")
                sec.append("T")
                i += 2 if nxt == "t" else 1
        elif ch in ("v", "w"):
            prim.append("F")
            sec.append("F")
            i += 1
        elif ch == "x":
            prim.append("KS")
            sec.append("KS")
            i += 1
        elif ch == "z":
            prim.append("S")
            sec.append("TS")
            i += 2 if nxt == "z" else 1
        else:
            i += 1
    return ("".join(prim)[:6], "".join(sec)[:6])


# --- Jaro-Winkler ---


def jaro_winkler(a: str, b: str, *, prefix_scale: float = 0.1) -> float:
    """Compute Jaro-Winkler similarity in [0.0, 1.0] (supports Latin, Cyrillic, and native Unicode scripts)."""
    s1 = _compare_fold(a)
    s2 = _compare_fold(b)
    if s1 == s2:
        return 1.0 if s1 else 0.0
    len1, len2 = len(s1), len(s2)
    if len1 == 0 or len2 == 0:
        return 0.0
    max_dist = max(len1, len2) // 2 - 1
    m1 = [False] * len1
    m2 = [False] * len2
    matches = 0
    for i in range(len1):
        lo = max(0, i - max_dist)
        hi = min(i + max_dist + 1, len2)
        for j in range(lo, hi):
            if not m2[j] and s1[i] == s2[j]:
                m1[i] = True
                m2[j] = True
                matches += 1
                break
    if matches == 0:
        return 0.0
    k = 0
    transpositions = 0
    for i in range(len1):
        if m1[i]:
            while not m2[k]:
                k += 1
            if s1[i] != s2[k]:
                transpositions += 1
            k += 1
    jaro = (matches / len1 + matches / len2 + (matches - transpositions / 2.0) / matches) / 3.0
    prefix = 0
    for c1, c2 in zip(s1[:4], s2[:4], strict=False):
        if c1 == c2:
            prefix += 1
        else:
            break
    return min(1.0, jaro + prefix * prefix_scale * (1.0 - jaro))


# --- Fellegi-Sunter Probabilistic Record Linkage + ABE Homonym Guard ---


def _llr(m: float, u: float) -> float:
    return math.log2(max(m, 1e-6) / max(u, 1e-6))


def score_pair(
    rec_a: dict[str, Any],
    rec_b: dict[str, Any],
    *,
    name_system: str = "auto",
    surname_freq: float | None = None,
) -> dict[str, Any]:
    """Compute Fellegi-Sunter log-likelihood match score and field-by-field breakdown.

    Supported fields in rec_a / rec_b:
    - surname, given_name, patronymic, birth_year (int), birth_place, sex, father_name, mother_name, spouse_name
    """
    breakdown: dict[str, dict[str, Any]] = {}
    total_llr = 0.0

    # 1. Surname (with TF adjustment, Daitch-Mokotoff, Double Metaphone, Jaro-Winkler)
    sur_a = str(rec_a.get("surname") or "").strip()
    sur_b = str(rec_b.get("surname") or "").strip()
    if sur_a and sur_b:
        norm_a = normalize_surname(sur_a, system=name_system)
        norm_b = normalize_surname(sur_b, system=name_system)
        is_hispanic = name_system.lower() == "hispanic" and bool(norm_a) and bool(norm_b)
        if is_hispanic:
            # Positional check: paternal surname (index 0) must agree for exact, phonetic, or fuzzy match
            exact_overlap = norm_a[0] == norm_b[0]
            cmp_a, cmp_b = norm_a[0], norm_b[0]
            cmp_norm_a, cmp_norm_b = [norm_a[0]], [norm_b[0]]
        else:
            exact_overlap = bool(set(norm_a) & set(norm_b))
            cmp_a, cmp_b = sur_a, sur_b
            cmp_norm_a, cmp_norm_b = norm_a, norm_b
        dm_overlap = bool(set(daitch_mokotoff(cmp_a)) & set(daitch_mokotoff(cmp_b)))
        bmpm_overlap = bool(set(bmpm_phonetic_tokens(cmp_a)) & set(bmpm_phonetic_tokens(cmp_b)))
        mp_a = {k for k in double_metaphone(cmp_a) if len(k) >= 2}
        mp_b = {k for k in double_metaphone(cmp_b) if len(k) >= 2}
        mp_overlap = bool(mp_a & mp_b)
        jw = max((jaro_winkler(x, y) for x in cmp_norm_a for y in cmp_norm_b), default=0.0)
        # Base u-probability modulated by surname frequency or polyphyletic prior (King & Jobling 2009)
        u_base, is_polyphyletic = _infer_surname_u(norm_a, norm_b, surname_freq)
        if exact_overlap:
            w = _llr(0.95, u_base)
            status = "exact"
        elif dm_overlap or bmpm_overlap or mp_overlap or jw >= 0.88:
            w = _llr(0.85, min(u_base * 4.0, 0.25))
            status = "phonetic_or_fuzzy"
        elif jw >= 0.78:
            w = _llr(0.30, 0.25)
            status = "weak_fuzzy"
        else:
            w = _llr(0.04, 0.95)
            status = "mismatch"
        total_llr += w
        breakdown["surname"] = {
            "status": status,
            "jw": round(jw, 3),
            "dm_match": dm_overlap,
            "bmpm_match": bmpm_overlap,
            "polyphyletic_prior": is_polyphyletic,
            "weight": round(w, 2),
        }

    # 2. Given name
    giv_a = str(rec_a.get("given_name") or "").strip()
    giv_b = str(rec_b.get("given_name") or "").strip()
    if giv_a and giv_b:
        fa, fb = _compare_fold(giv_a).split(), _compare_fold(giv_b).split()
        ga = fa[0] if fa else ""
        gb = fb[0] if fb else ""
        jw_g = jaro_winkler(ga, gb)
        if ga == gb and ga:
            w = _llr(0.92, 0.03)
            status = "exact"
        elif ga and gb and ga[0] == gb[0] and (len(ga) == 1 or len(gb) == 1):
            w = _llr(0.70, 0.12)
            status = "initial"
        elif ga and gb and (ga.startswith(gb) or gb.startswith(ga) or jw_g >= 0.85):
            w = _llr(0.80, 0.08)
            status = "prefix_or_fuzzy"
        else:
            w = _llr(0.05, 0.92)
            status = "mismatch"
        total_llr += w
        breakdown["given_name"] = {"status": status, "jw": round(jw_g, 3), "weight": round(w, 2)}

    # 3. Birth year (uses module-level _coerce_year)
    by_a = _coerce_year(rec_a.get("birth_year"))
    by_b = _coerce_year(rec_b.get("birth_year"))
    if by_a is not None and by_b is not None:
        diff = abs(by_a - by_b)
        if diff == 0:
            w = _llr(0.82, 0.025)
            status = "exact"
        elif diff <= 2:
            w = _llr(0.75, 0.08)
            status = f"within_{diff}y"
        elif diff <= 5:
            w = _llr(0.40, 0.16)
            status = f"within_{diff}y"
        elif diff <= 10:
            w = _llr(0.10, 0.25)
            status = f"far_{diff}y"
        else:
            w = _llr(0.01, 0.90)
            status = f"conflict_{diff}y"
        total_llr += w
        breakdown["birth_year"] = {"status": status, "diff": diff, "weight": round(w, 2)}

    # 4. Birth place (ignore generic geographic stopwords when scoring partial overlap)
    pl_a = str(rec_a.get("birth_place") or "").strip()
    pl_b = str(rec_b.get("birth_place") or "").strip()
    if pl_a and pl_b:
        ta = {t for t in _compare_fold(pl_a).split() if len(t) >= 2}
        tb = {t for t in _compare_fold(pl_b).split() if len(t) >= 2}
        ta_sig = ta - _PLACE_STOPWORDS
        tb_sig = tb - _PLACE_STOPWORDS
        jw_p = jaro_winkler(pl_a, pl_b)
        if ta and tb and ta == tb:
            w = _llr(0.88, 0.02)
            status = "exact"
        elif (ta_sig & tb_sig) or (not ta_sig and not tb_sig and (ta & tb)) or jw_p >= 0.85:
            w = _llr(0.75, 0.08)
            status = "partial_overlap"
        else:
            w = _llr(0.15, 0.85)
            status = "mismatch"
        total_llr += w
        breakdown["birth_place"] = {"status": status, "jw": round(jw_p, 3), "weight": round(w, 2)}

    # 5. Sex
    sx_a = str(rec_a.get("sex") or "").strip().upper()[:1]
    sx_b = str(rec_b.get("sex") or "").strip().upper()[:1]
    if sx_a in ("M", "F") and sx_b in ("M", "F"):
        if sx_a == sx_b:
            w = _llr(0.99, 0.50)
            status = "match"
        else:
            w = _llr(0.005, 0.50)
            status = "conflict"
        total_llr += w
        breakdown["sex"] = {"status": status, "weight": round(w, 2)}

    # 6. Supporting relatives (patronymic, father_name, mother_name, spouse_name)
    for rel_key in ("patronymic", "father_name", "mother_name", "spouse_name"):
        ra = str(rec_a.get(rel_key) or "").strip()
        rb = str(rec_b.get(rel_key) or "").strip()
        if ra and rb:
            jw_r = jaro_winkler(ra, rb)
            if jw_r >= 0.90:
                w = _llr(0.88, 0.04)
                status = "match"
            elif jw_r >= 0.80:
                w = _llr(0.65, 0.12)
                status = "fuzzy"
            else:
                w = _llr(0.08, 0.88)
                status = "mismatch"
            total_llr += w
            breakdown[rel_key] = {"status": status, "jw": round(jw_r, 3), "weight": round(w, 2)}

    # Count non-name discriminating facts matched and hard conflicts (Blind Record Check gate)
    hard_conflicts: list[str] = []
    if breakdown.get("sex", {}).get("status") == "conflict":
        hard_conflicts.append("sex")
    if str(breakdown.get("birth_year", {}).get("status", "")).startswith("conflict_"):
        hard_conflicts.append("birth_year")

    discriminators_matched = 0
    if breakdown.get("birth_year", {}).get("status") in (
        "exact",
        "within_1y",
        "within_2y",
        "within_3y",
        "within_4y",
        "within_5y",
    ):
        discriminators_matched += 1
    if breakdown.get("birth_place", {}).get("status") in ("exact", "partial_overlap"):
        discriminators_matched += 1
    # Patronymic and father_name count as a single father-identity discriminator
    if breakdown.get("patronymic", {}).get("status") in ("match", "fuzzy") or breakdown.get("father_name", {}).get(
        "status"
    ) in ("match", "fuzzy"):
        discriminators_matched += 1
    for rk in ("mother_name", "spouse_name"):
        if breakdown.get(rk, {}).get("status") in ("match", "fuzzy"):
            discriminators_matched += 1

    if hard_conflicts:
        verdict = "conflict"
    elif total_llr >= 10.0 and discriminators_matched >= 2:
        verdict = "strong-match"
    elif total_llr >= 5.0:
        verdict = "possible-match"
    else:
        verdict = "non-match"

    return {
        "llr_bits": round(total_llr, 2),
        "verdict": verdict,
        "discriminators_matched": discriminators_matched,
        "hard_conflicts": hard_conflicts,
        "fields": breakdown,
    }


def rank_candidates(
    query: dict[str, Any],
    candidates: list[dict[str, Any]],
    *,
    name_system: str = "auto",
    surname_freq: float | None = None,
    min_llr: float = 8.0,
    min_margin: float = 3.0,
    min_discriminators: int = 2,
) -> dict[str, Any]:
    """Rank candidates with ABE homonym margin guard and Blind Record Check discriminator gate.

    Accepts the top candidate ONLY if:
      - zero hard conflicts (sex / birth_year)
      - discriminators_matched >= min_discriminators (default 2)
      - best_llr >= min_llr
      - (best_llr - runner_up_llr) >= min_margin when multiple candidates exist.
    """
    scored: list[dict[str, Any]] = []
    for idx, cand in enumerate(candidates):
        res = score_pair(query, cand, name_system=name_system, surname_freq=surname_freq)
        scored.append({"index": idx, "id": cand.get("id", f"cand_{idx}"), "score": res})
    scored.sort(key=lambda item: item["score"]["llr_bits"], reverse=True)

    if not scored:
        return {"decision": "no-candidates", "winner": None, "margin_bits": None, "ranked": []}

    best = scored[0]
    best_llr = best["score"]["llr_bits"]
    runner_up_llr = scored[1]["score"]["llr_bits"] if len(scored) > 1 else None
    margin = round(best_llr - runner_up_llr, 2) if runner_up_llr is not None else None

    if best["score"]["hard_conflicts"]:
        decision = "reject-conflict"
        winner = None
    elif best_llr < min_llr:
        decision = "reject-below-threshold"
        winner = None
    elif best["score"]["discriminators_matched"] < min_discriminators:
        decision = "insufficient-discriminators"
        winner = None
    elif margin is not None and margin < min_margin:
        decision = "ambiguous-homonym"
        winner = None
    else:
        decision = "accept"
        winner = best["id"]

    return {
        "decision": decision,
        "winner": winner,
        "best_llr": best_llr,
        "runner_up_llr": runner_up_llr,
        "margin_bits": margin,
        "ranked": scored,
    }


# High-frequency / occupational / patronymic (polyphyletic) surnames (King & Jobling 2009; Manni 2005)
_POLYPHYLETIC_SURNAMES = frozenset(
    {
        "ivanov",
        "petrov",
        "sidorov",
        "smirnov",
        "kuznetsov",
        "popov",
        "sokolov",
        "lebedev",
        "kozlov",
        "novikov",
        "morozov",
        "volkov",
        "melnik",
        "shevchenko",
        "kovalenko",
        "bondarenko",
        "smith",
        "johnson",
        "williams",
        "brown",
        "jones",
        "miller",
        "davis",
        "wilson",
        "taylor",
        "muller",
        "mueller",
        "schmidt",
        "schneider",
        "fischer",
        "weber",
        "meyer",
        "wagner",
        "becker",
        "nowak",
        "kowalski",
        "wisniewski",
        "wojcik",
        "kowalczyk",
        "kaminski",
        "lewandowski",
        "cohen",
        "kohn",
        "kagan",
        "levy",
        "levi",
        "levin",
        "katz",
        "friedman",
        "goldberg",
        "klein",
        "garcia",
        "rodriguez",
        "martinez",
        "hernandez",
        "lopez",
        "gonzalez",
        "perez",
        "sanchez",
        "papadopoulos",
        "vlachos",
        "georgiou",
        "nikolaou",
        "kim",
        "lee",
        "park",
        "wang",
        "li",
        "zhang",
        "sato",
        "suzuki",
        "takahashi",
        "tanaka",
        "yilmaz",
        "kaya",
        "demir",
    }
)


def detect_name_language(raw: str) -> str:
    """Detect orthographic/linguistic family for language-conditioned phonetic matching (BMPM stage 1)."""
    if not raw:
        return "generic"
    if any("\u0400" <= ch <= "\u04ff" for ch in raw):
        return "cyrillic"
    if any("\u0590" <= ch <= "\u05ff" for ch in raw):
        return "hebrew_yiddish"
    if any("\u0370" <= ch <= "\u03ff" for ch in raw):
        return "greek"
    low = raw.lower()
    if any(tok in low for tok in ("cz", "sz", "rz", "dz", "ł", "ć", "ś", "ź", "ż", "ń")):
        return "polish"
    if any(tok in low for tok in ("sch", "tz", "ck", "ä", "ö", "ü", "ß", "ei", "eu")):
        return "german"
    return "generic"


_NON_ALPHA_RE = re.compile(r"[^a-z]")
_VOWEL_RUN_RE = re.compile(r"[aeiou]+")
_DUP_CHAR_RE = re.compile(r"(.)\1+")
_BMPM_BASE_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("sch", ("S",)),
    ("shch", ("S",)),
    ("sht", ("St",)),
    ("cz", ("C",)),
    ("sz", ("S",)),
    ("rz", ("r", "Z")),
    ("ch", ("x", "C")),
    ("kh", ("x",)),
    ("zh", ("Z",)),
    ("sh", ("S",)),
    ("tz", ("ts",)),
    ("ts", ("ts",)),
    ("ck", ("k",)),
    ("ph", ("f",)),
    ("th", ("t",)),
    ("ou", ("u",)),
    ("ei", ("ai",)),
    ("eu", ("oi",)),
)
_BMPM_EAST_EXTRA: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("w", ("v",)),
    ("v", ("v", "f")),
    ("j", ("y",)),
    ("y", ("i",)),
)
_BMPM_GREEK_EXTRA: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ps", ("ps",)),
    ("ai", ("e",)),
    ("oi", ("i",)),
)


def _coerce_year(val: Any) -> int | None:
    if isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, str) and val.strip().isdigit():
        return int(val.strip())
    return None


def bmpm_phonetic_tokens(raw: str, lang: str | None = None) -> list[str]:
    """Language-conditioned phonetic token set (lightweight Beider-Morse Phonetic Matching)."""
    if not raw or not raw.strip():
        return []
    detected = lang or detect_name_language(raw)
    folded = _compare_fold(raw)
    if not folded:
        return []
    base = _NON_ALPHA_RE.sub("", folded)
    if not base:
        return [folded]
    rules = _BMPM_BASE_RULES
    if detected in ("cyrillic", "polish", "german", "hebrew_yiddish"):
        rules = _BMPM_BASE_RULES + _BMPM_EAST_EXTRA
    elif detected == "greek":
        rules = _BMPM_BASE_RULES + _BMPM_GREEK_EXTRA

    variants = {base}
    for pat, repls in rules:
        if not any(pat in v for v in variants):
            continue
        next_v: set[str] = set()
        for v in variants:
            if pat in v:
                for rep in repls:
                    next_v.add(v.replace(pat, rep))
            else:
                next_v.add(v)
        variants = set(sorted(next_v)[:8]) if len(next_v) > 8 else next_v
    out: set[str] = set()
    for v in variants:
        lead = "A" if v and v[0] in "aeiou" else ""
        cons = _VOWEL_RUN_RE.sub("", v[1:] if lead else v)
        cons = _DUP_CHAR_RE.sub(r"\1", cons)
        tok = (lead + cons).upper()
        if tok:
            out.add(tok)
    return sorted(out)


_PLACE_STOPWORDS: frozenset[str] = frozenset(
    {
        "russia",
        "russian",
        "empire",
        "ussr",
        "ukraine",
        "belarus",
        "poland",
        "germany",
        "england",
        "scotland",
        "wales",
        "ireland",
        "usa",
        "united",
        "states",
        "county",
        "oblast",
        "guberniya",
        "gubernia",
        "uezd",
        "uyezd",
        "volost",
        "district",
        "province",
        "region",
        "state",
        "village",
        "town",
        "city",
        "parish",
        "synthetic",
        "rossiya",
        "selo",
        "derevnya",
        "gorod",
        "rayon",
    }
)


def _infer_surname_u(norm_a: list[str], norm_b: list[str], surname_freq: float | None) -> tuple[float, bool]:
    """Return (u_probability, is_polyphyletic) using King & Jobling (2009) frequency prior."""
    folded = {re.sub(r"[^a-z]", "", _compare_fold(s)) for s in norm_a + norm_b}
    is_poly = bool(folded & _POLYPHYLETIC_SURNAMES)
    if surname_freq is not None:
        if not math.isfinite(surname_freq) or surname_freq <= 0.0:
            raise ValueError(f"surname_freq must be a positive finite number (got {surname_freq!r})")
        return (min(max(surname_freq, 0.0002), 0.15), is_poly)
    return (0.03 if is_poly else 0.005, is_poly)


def score_household_pair(
    hh_a: dict[str, Any],
    hh_b: dict[str, Any],
    *,
    name_system: str = "auto",
) -> dict[str, Any]:
    """2-step household-anchored record linkage (IPUMS MLP / ABE-EI pattern).

    Stage 1: Score anchor adults (head / spouse) with strict precision.
    Stage 2: Propagate anchor match to resolve spouse across maiden->married surname
    shifts and match co-resident children by given name + birth year.
    """
    head_a = hh_a.get("head") or {}
    head_b = hh_b.get("head") or {}
    spouse_a = hh_a.get("spouse") or {}
    spouse_b = hh_b.get("spouse") or {}
    children_a = list(hh_a.get("children") or [])
    children_b = list(hh_b.get("children") or [])

    head_res = score_pair(head_a, head_b, name_system=name_system) if (head_a and head_b) else None
    stage1_anchor = bool(head_res and not head_res["hard_conflicts"] and head_res["llr_bits"] >= 8.0)

    # Stage 2a: Spouse matching (if head is anchored, allow surname change without penalty)
    spouse_res: dict[str, Any] | None = None
    spouse_llr_boost = 0.0
    if spouse_a and spouse_b:
        sa_cmp = dict(spouse_a)
        sb_cmp = dict(spouse_b)
        if stage1_anchor:
            sa_cmp.pop("surname", None)
            sb_cmp.pop("surname", None)
        spouse_res = score_pair(sa_cmp, sb_cmp, name_system=name_system)
        if not spouse_res["hard_conflicts"] and spouse_res["llr_bits"] >= 4.0:
            spouse_llr_boost = min(6.0, spouse_res["llr_bits"] * 0.6)
        elif spouse_res["hard_conflicts"]:
            spouse_llr_boost = -4.0

    # Stage 2b: Co-resident children matching (pre-fold children_b once; use _coerce_year)
    matched_children: list[dict[str, Any]] = []
    used_b: set[int] = set()
    prep_b = [
        (
            _compare_fold(str(cb.get("given_name") or "")).split()[:1],
            _coerce_year(cb.get("birth_year")),
            cb.get("given_name"),
        )
        for cb in children_b
    ]
    for ca in children_a:
        best_j: int | None = None
        best_score = 0.0
        ga = _compare_fold(str(ca.get("given_name") or "")).split()[:1]
        if not ga:
            continue
        bya = _coerce_year(ca.get("birth_year"))
        for j, (gb, byb, _name_b) in enumerate(prep_b):
            if j in used_b or not gb:
                continue
            if bya is not None and byb is not None and abs(bya - byb) > 3:
                continue
            jw = jaro_winkler(ga[0], gb[0])
            if jw >= 0.85 and jw > best_score:
                best_score = jw
                best_j = j
        if best_j is not None:
            used_b.add(best_j)
            matched_children.append(
                {
                    "child_a": ca.get("given_name"),
                    "child_b": prep_b[best_j][2],
                    "jw": round(best_score, 3),
                }
            )

    child_boost = min(8.0, len(matched_children) * 2.5)
    base_llr = head_res["llr_bits"] if head_res else 0.0
    total_llr = round(base_llr + spouse_llr_boost + child_boost, 2)
    hard_conflicts = list(head_res["hard_conflicts"]) if head_res else []

    if hard_conflicts:
        verdict = "conflict"
    elif total_llr >= 12.0 and (stage1_anchor or len(matched_children) >= 2):
        verdict = "strong-household-match"
    elif total_llr >= 7.0:
        verdict = "possible-household-match"
    else:
        verdict = "non-match"

    return {
        "household_llr_bits": total_llr,
        "verdict": verdict,
        "stage1_anchor": stage1_anchor,
        "head_score": head_res,
        "spouse_score": spouse_res,
        "matched_children": matched_children,
        "hard_conflicts": hard_conflicts,
    }


def rank_household_candidates(
    query_hh: dict[str, Any],
    candidates: list[dict[str, Any]],
    *,
    name_system: str = "auto",
    min_llr: float = 10.0,
    min_margin: float = 3.0,
) -> dict[str, Any]:
    """Rank candidate households using 2-step household linkage and runner-up margin guard."""
    scored: list[dict[str, Any]] = []
    for idx, cand in enumerate(candidates):
        res = score_household_pair(query_hh, cand, name_system=name_system)
        scored.append({"index": idx, "id": cand.get("id", f"hh_{idx}"), "score": res})
    scored.sort(key=lambda item: item["score"]["household_llr_bits"], reverse=True)
    if not scored:
        return {"decision": "no-candidates", "winner": None, "margin_bits": None, "ranked": []}
    best = scored[0]
    best_llr = best["score"]["household_llr_bits"]
    runner = scored[1]["score"]["household_llr_bits"] if len(scored) > 1 else None
    margin = round(best_llr - runner, 2) if runner is not None else None
    if best["score"]["hard_conflicts"]:
        decision, winner = "reject-conflict", None
    elif best_llr < min_llr:
        decision, winner = "reject-below-threshold", None
    elif margin is not None and margin < min_margin:
        decision, winner = "ambiguous-homonym", None
    else:
        decision, winner = "accept", best["id"]
    return {
        "decision": decision,
        "winner": winner,
        "best_llr": best_llr,
        "runner_up_llr": runner,
        "margin_bits": margin,
        "ranked": scored,
    }


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_ph = sub.add_parser("phonetic", help="Compute Daitch-Mokotoff Soundex and Double Metaphone codes")
    p_ph.add_argument("name")

    p_norm = sub.add_parser("normalize", help="Normalize a surname under a global naming system")
    p_norm.add_argument("surname")
    p_norm.add_argument("--system", choices=list(SUPPORTED_NAMING_SYSTEMS), default="auto")

    p_sc = sub.add_parser("score", help="Score two JSON record files using Fellegi-Sunter linkage")
    p_sc.add_argument("record_a", type=Path)
    p_sc.add_argument("record_b", type=Path)
    p_sc.add_argument("--system", choices=list(SUPPORTED_NAMING_SYSTEMS), default="auto")
    p_sc.add_argument("--surname-freq", type=float, default=None)

    p_rk = sub.add_parser("rank", help="Rank JSON candidates against a query with ABE homonym margin guard")
    p_rk.add_argument("query_json", type=Path)
    p_rk.add_argument("candidates_json", type=Path)
    p_rk.add_argument("--system", choices=list(SUPPORTED_NAMING_SYSTEMS), default="auto")
    p_rk.add_argument("--surname-freq", type=float, default=None)
    p_rk.add_argument("--min-llr", type=float, default=8.0)
    p_rk.add_argument("--min-margin", type=float, default=3.0)
    p_rk.add_argument("--min-discriminators", type=int, default=2)

    p_hrk = sub.add_parser(
        "household-rank",
        help="2-step household-anchored record linkage (IPUMS MLP / ABE-EI pattern)",
    )
    p_hrk.add_argument("query_household_json", type=Path)
    p_hrk.add_argument("candidates_json", type=Path)
    p_hrk.add_argument("--system", choices=list(SUPPORTED_NAMING_SYSTEMS), default="auto")
    p_hrk.add_argument("--min-llr", type=float, default=10.0)
    p_hrk.add_argument("--min-margin", type=float, default=3.0)

    args = parser.parse_args(argv)
    try:
        if args.command == "phonetic":
            out: Any = {
                "input": args.name,
                "detected_language": detect_name_language(args.name),
                "bmpm_tokens": bmpm_phonetic_tokens(args.name),
                "daitch_mokotoff": daitch_mokotoff(args.name),
                "double_metaphone": list(double_metaphone(args.name)),
            }
        elif args.command == "normalize":
            out = {
                "input": args.surname,
                "system": args.system,
                "normalized": normalize_surname(args.surname, system=args.system),
            }
        elif args.command == "score":
            ra = json.loads(args.record_a.read_text(encoding="utf-8"))
            rb = json.loads(args.record_b.read_text(encoding="utf-8"))
            if not isinstance(ra, dict) or not isinstance(rb, dict):
                raise ValueError("score requires two JSON objects")
            out = score_pair(ra, rb, name_system=args.system, surname_freq=args.surname_freq)
        elif args.command == "household-rank":
            qh = json.loads(args.query_household_json.read_text(encoding="utf-8"))
            ch = json.loads(args.candidates_json.read_text(encoding="utf-8"))
            if not isinstance(qh, dict) or not isinstance(ch, list):
                raise ValueError("household-rank requires a query JSON object and candidate JSON list")
            out = rank_household_candidates(
                qh,
                ch,
                name_system=args.system,
                min_llr=args.min_llr,
                min_margin=args.min_margin,
            )
        else:
            q = json.loads(args.query_json.read_text(encoding="utf-8"))
            cands = json.loads(args.candidates_json.read_text(encoding="utf-8"))
            if not isinstance(q, dict) or not isinstance(cands, list):
                raise ValueError("rank requires a query JSON object and candidate JSON list")
            out = rank_candidates(
                q,
                cands,
                name_system=args.system,
                surname_freq=args.surname_freq,
                min_llr=args.min_llr,
                min_margin=args.min_margin,
                min_discriminators=args.min_discriminators,
            )
        sys.stdout.write(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
        return 0
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        log.error("match_score failed: %s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
