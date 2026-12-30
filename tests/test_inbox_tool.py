from __future__ import annotations

from pathlib import Path

import pytest

from scripts.inbox_tool import archive_patch, list_patches, main, submit_patch


def test_inbox_rejects_path_traversal(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Invalid patch_id"):
        archive_patch(tmp_path, "../../etc/passwd", resolution="bad")


def test_inbox_submit_list_archive_and_dry_run(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"

    dry = submit_patch(
        inbox,
        contributor="Cousin Synthetic",
        person_id="@I1@",
        field_name="BIRT.DATE",
        proposed_value="25 MAR 1892",
        basis="family-lore",
        dry_run=True,
    )
    assert dry["dry_run"] is True
    assert list_patches(inbox, "pending") == []

    submitted = submit_patch(
        inbox,
        contributor="Cousin Synthetic",
        person_id="@I1@",
        field_name="BIRT.DATE",
        proposed_value="25 MAR 1892",
        basis="family-lore",
        notes="13-day Julian/Gregorian offset hypothesis",
    )
    pid = submitted["patch"]["patch_id"]
    assert len(list_patches(inbox, "pending")) == 1

    dry_arch = archive_patch(inbox, pid, resolution="kept-as-gregorian-note", archival_source="@S1@", dry_run=True)
    assert dry_arch["dry_run"] is True
    assert len(list_patches(inbox, "pending")) == 1

    archived = archive_patch(inbox, pid, resolution="kept-as-gregorian-note", archival_source="@S1@")
    assert archived["patch"]["status"] == "archived"
    assert list_patches(inbox, "pending") == []
    assert len(list_patches(inbox, "archived")) == 1

    assert main(["--inbox-dir", str(inbox), "list", "--state", "archived"]) == 0

    with pytest.raises(ValueError, match="Invalid inbox state"):
        list_patches(inbox, "unknown")
