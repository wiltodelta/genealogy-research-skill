from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from scripts import __version__

ROOT = Path(__file__).resolve().parents[1]


def _read_skill_frontmatter() -> tuple[dict[str, str], str]:
    text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\n"), "SKILL.md must begin with YAML frontmatter"
    _, fm_block, body = text.split("---\n", 2)
    fields: dict[str, str] = {}
    for line in fm_block.splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            fields[k.strip()] = v.strip().strip('"')
        elif line.strip().startswith("version:"):
            fields["version"] = line.split(":", 1)[1].strip().strip('"')
    return fields, body


def _pyproject_version() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
    assert match is not None
    return match.group(1)


def test_skill_frontmatter_and_line_budget() -> None:
    fm, _ = _read_skill_frontmatter()
    lines = (ROOT / "SKILL.md").read_text(encoding="utf-8").splitlines()
    assert len(lines) < 300, f"SKILL.md exceeds 300-line progressive-disclosure budget ({len(lines)} lines)"
    assert re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}[a-z0-9]", fm["name"])
    assert 20 <= len(fm["description"]) <= 1024
    assert len(fm.get("compatibility", "")) <= 500
    assert fm.get("license") == "MIT"


def test_all_harness_manifests_agree_on_name_version_and_paths() -> None:
    expected_version = _pyproject_version()
    assert __version__ == expected_version
    fm, _ = _read_skill_frontmatter()
    expected_name = fm["name"]
    assert fm["version"] == expected_version

    claude_market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    claude_plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    codex_plugin = json.loads((ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
    cursor_plugin = json.loads((ROOT / ".cursor-plugin" / "plugin.json").read_text(encoding="utf-8"))
    gemini_ext = json.loads((ROOT / "gemini-extension.json").read_text(encoding="utf-8"))

    assert claude_market["name"] == expected_name
    assert claude_market["metadata"]["version"] == expected_version
    assert claude_market["plugins"][0]["name"] == expected_name

    for manifest in (claude_plugin, codex_plugin, cursor_plugin, gemini_ext):
        assert manifest["name"] == expected_name
        assert manifest["version"] == expected_version

    # Verify declared relative paths stay inside repo and exist
    for rel in (
        claude_market["plugins"][0]["source"],
        claude_plugin["skills"],
        codex_plugin["skills"],
        codex_plugin["interface"]["logo"],
        codex_plugin["interface"]["composerIcon"],
        cursor_plugin["skills"],
        cursor_plugin["logo"],
        gemini_ext["contextFileName"],
    ):
        resolved = (ROOT / rel).resolve()
        assert resolved == ROOT or ROOT in resolved.parents
        assert resolved.exists(), f"Manifest path does not exist: {rel}"


def test_every_script_and_reference_is_documented_in_skill_md() -> None:
    skill_text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    for py_file in sorted((ROOT / "scripts").glob("*.py")):
        if py_file.name.startswith("_"):
            continue
        assert f"scripts/{py_file.name}" in skill_text, f"Undocumented script in SKILL.md: {py_file.name}"
    for ref_file in sorted((ROOT / "references").rglob("*.md")):
        rel = ref_file.relative_to(ROOT).as_posix()
        assert rel in skill_text, f"Undocumented reference in SKILL.md: {rel}"


def test_icon_is_self_contained_svg_and_no_dynamic_exec_in_scripts() -> None:
    svg = (ROOT / "assets" / "icon.svg").read_text(encoding="utf-8")
    assert svg.lstrip().startswith("<svg")
    assert "<script" not in svg.lower()
    assert 'href="http' not in svg.lower()
    assert len(svg) < 4096

    for py_file in sorted((ROOT / "scripts").glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"eval", "exec"}, f"Dynamic {node.func.id}() in {py_file.name}"


def test_release_surfaces_sync_and_website_contract() -> None:
    from scripts.sync_release_surfaces import (
        extract_changelog_section,
        load_release_meta,
        sync_all,
        validate_website_content,
    )

    assert sync_all(ROOT, write=False) == []
    meta = load_release_meta(ROOT)
    assert meta["version"] == _pyproject_version()
    assert extract_changelog_section(meta["version"], ROOT)
    try:
        extract_changelog_section("99.99.99", ROOT)
        raise AssertionError("Expected ValueError for missing changelog version")
    except ValueError:
        pass

    from scripts.gedcom_tool import verify_restoration_manifest

    rest_check = verify_restoration_manifest(
        ROOT / "examples" / "darwin_wedgwood" / "restoration_manifest.json",
        archive_root=ROOT / "examples" / "darwin_wedgwood",
    )
    assert rest_check["valid"] is True, rest_check["errors"]

    bad_jargon = {
        "intro": "Run the CLI right now.",
        "requirements": "Works with Claude Code.",
        "sections": [["Title", "Plain body text."]],
    }
    assert any("CLI" in err for err in validate_website_content(bad_jargon))

    bad_keys = {"intro": "Hi", "requirements": "Py", "sections": [["A", "B"]], "extra": "no"}
    assert validate_website_content(bad_keys)

    bad_html = {
        "intro": "<b>Bold</b> text",
        "requirements": "Works everywhere.",
        "sections": [["Title", "Plain body text."]],
    }
    assert validate_website_content(bad_html)
