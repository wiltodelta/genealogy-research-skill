from __future__ import annotations

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_skill_md_links_all_exist_on_disk() -> None:
    skill_text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    refs = set(re.findall(r"`(references/[A-Za-z0-9_/\-]+\.md)`", skill_text))
    scripts = set(re.findall(r"`(scripts/[a-z0-9_]+\.py)`", skill_text))
    assert len(refs) >= 15
    assert len(scripts) >= 10
    for rel in sorted(refs | scripts):
        assert (ROOT / rel).is_file(), f"Missing path referenced in SKILL.md: {rel}"


def test_evals_scenarios_valid_and_grounded() -> None:
    data = json.loads((ROOT / "evals" / "scenarios.json").read_text(encoding="utf-8"))
    scenarios = data["scenarios"]
    assert len(scenarios) >= 6
    seen_ids: set[str] = set()
    for sc in scenarios:
        assert sc["id"] not in seen_ids
        seen_ids.add(sc["id"])
        assert (ROOT / sc["reference"]).is_file()
        assert sc["must_do"] and sc["must_not_do"]


def test_scripts_use_logging_not_print_and_license_has_mit_attribution() -> None:
    for py_file in sorted((ROOT / "scripts").glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "print", f"Unexpected print() in {py_file.name}:{node.lineno}"

    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in license_text
    assert "Third-Party Attributions" not in license_text

    notices_text = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "Denis Shiryaev" in notices_text
    assert "ex-ussr-kinship-research" in notices_text
    assert "Dmitrii Ilenkov" in notices_text


def test_no_accidental_personal_emails_or_phone_numbers_in_repo() -> None:
    email_re = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
    phone_re = re.compile(r"\+7[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}")
    allowed_synthetic = {"genealogy-research@genealogy-research", "user@example.com", "test@example.com"}
    scan_targets = [ROOT / p for p in ("references", "evals", "tests", "scripts", "docs", "examples", "README.md")]
    for target in scan_targets:
        paths = [target] if target.is_file() else list(target.rglob("*"))
        for path in paths:
            if not path.is_file() or path.suffix.lower() in {".png", ".jpg", ".webp", ".gz", ".pyc", ".pem"}:
                continue
            if "__pycache__" in path.parts or "demo" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            for match in email_re.findall(text):
                if match.lower() in allowed_synthetic or match.endswith((".example", ".invalid")):
                    continue
                raise AssertionError(f"Unexpected email address {match!r} in {path.relative_to(ROOT)}")
            assert not phone_re.search(text), f"Unexpected phone number in {path.relative_to(ROOT)}"


def test_reference_guides_have_no_duplicate_section_numbers() -> None:
    """Prevent accidental duplicate '## N.' section headings across all reference guides."""
    heading_num_re = re.compile(r"^##\s+(\d+)\.\s+", re.MULTILINE)
    for path in sorted((ROOT / "references").glob("*.md")):
        nums = heading_num_re.findall(path.read_text(encoding="utf-8"))
        assert len(nums) == len(set(nums)), f"Duplicate numbered headings in {path.name}: {nums}"


def test_every_cli_script_configures_utf8_stdio() -> None:
    """Every script with a main() entrypoint must call configure_utf8_stdio() for Windows Cyrillic safety."""
    for path in sorted((ROOT / "scripts").glob("*.py")):
        if path.name == "__init__.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        has_main = any(isinstance(n, ast.FunctionDef) and n.name == "main" for n in tree.body)
        if not has_main:
            continue
        calls_utf8 = any(
            isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "configure_utf8_stdio"
            for node in ast.walk(tree)
        )
        assert calls_utf8, f"{path.name} defines main() without calling configure_utf8_stdio()"


def test_v3_progressive_disclosure_and_eval_suites() -> None:
    skill_lines = (ROOT / "SKILL.md").read_text(encoding="utf-8").splitlines()
    assert len(skill_lines) < 300, f"SKILL.md exceeded 300-line progressive-disclosure budget ({len(skill_lines)})"
    assert (ROOT / "references" / "regions" / "INDEX.md").is_file()

    # Validate trigger_matrix.json
    trig = json.loads((ROOT / "evals" / "trigger_matrix.json").read_text(encoding="utf-8"))
    assert len(trig["positive_triggers"]) >= 8
    assert len(trig["negative_triggers"]) >= 5
    for item in trig["positive_triggers"]:
        for tool_path in item["expected_tools"]:
            assert (ROOT / tool_path).is_file(), f"Missing expected tool/ref in trigger_matrix: {tool_path}"

    # Validate trap_scenarios.json
    traps = json.loads((ROOT / "evals" / "trap_scenarios.json").read_text(encoding="utf-8"))
    assert len(traps["traps"]) >= 5
    for t in traps["traps"]:
        assert t["must_do"] and t["must_not_do"]


def test_recursive_links_global_manifests_and_executable_cli_evals(tmp_path: Path) -> None:
    from scripts.dna_triangulate import main as dna_main
    from scripts.gedcom_tool import main as ged_main
    from scripts.match_score import main as match_main

    # 1. Every references/**/*.md link (including uppercase INDEX.md) must exist on disk
    link_re = re.compile(r"`(references/[A-Za-z0-9_/\-]+\.md)`")
    for md_path in [ROOT / "SKILL.md", *sorted((ROOT / "references").rglob("*.md"))]:
        text = md_path.read_text(encoding="utf-8")
        for ref in link_re.findall(text):
            assert (ROOT / ref).is_file(), f"Broken link {ref!r} in {md_path.relative_to(ROOT)}"

    # 2. All 5 plugin manifests advertise Global scope (including Codex longDescription)
    for mrel in (
        ".claude-plugin/plugin.json",
        ".claude-plugin/marketplace.json",
        ".codex-plugin/plugin.json",
        ".cursor-plugin/plugin.json",
        "gemini-extension.json",
    ):
        txt = (ROOT / mrel).read_text(encoding="utf-8")
        assert "global" in txt.lower(), f"Manifest {mrel} missing Global scope description"
    codex_manifest = json.loads((ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert "global" in codex_manifest["interface"]["longDescription"].lower()

    # 3. Executable CLI golden-workflow checks matching evals/trigger_matrix.json
    sample_ged = ROOT / "tests" / "fixtures" / "sample_family.ged"
    assert ged_main(["check", str(sample_ged)]) == 0  # auto-detected root
    assert ged_main(["fan", str(sample_ged), "--overlay", "gaps", "--out", str(tmp_path / "f.svg")]) == 0
    assert ged_main(["calendar", "18 Brumaire An 8", "--to", "gregorian"]) == 0
    assert ged_main(["calendar", "תרפ״ג", "--to", "hebrew-gematria"]) == 0
    assert dna_main(["ydna-tmrca", "--snps-a", "3", "--snps-b", "5", "--preset", "bigy700"]) == 0
    q_file = tmp_path / "q.json"
    c_file = tmp_path / "c.json"
    q_file.write_text(json.dumps({"surname": "Schwartz", "given_name": "Ivan", "birth_year": 1888}), encoding="utf-8")
    c_file.write_text(
        json.dumps([{"id": "a", "surname": "Schwartz", "given_name": "Ivan", "birth_year": 1888}]), encoding="utf-8"
    )
    assert match_main(["rank", str(q_file), str(c_file)]) == 0
