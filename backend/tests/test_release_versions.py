"""Tests for the single version source of truth and the release flow.

The project version lives in ``frontend/package.json``. Every other surface
that reports or renders it must match, and ``docs/CHANGELOG.md`` must carry a
dated section for the current version so the tag-driven release workflow can
render release notes from it.
"""

import json
import re
from datetime import date
from pathlib import Path

import pytest
import yaml

from config import APP_VERSION, read_project_version
from main import app

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_JSON = REPO_ROOT / "frontend" / "package.json"
CHANGELOG = REPO_ROOT / "docs" / "CHANGELOG.md"
RELEASE_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release.yml"
DOCKER_PUBLISH_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "docker-publish.yml"
RELEASE_NOTES_SCRIPT = REPO_ROOT / "scripts" / "release-notes.mjs"

SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
VERSION_HEADING = re.compile(r"^## \[(\d+\.\d+\.\d+)\](?: - (\d{4}-\d{2}-\d{2}))?\s*$")


def package_version() -> str:
    """Read the version from the frontend package manifest."""
    return json.loads(PACKAGE_JSON.read_text(encoding="utf-8"))["version"]


def changelog_version_sections() -> list[tuple[str, str | None]]:
    """Return ``(version, date)`` for every version heading in the changelog."""
    sections = []
    for line in CHANGELOG.read_text(encoding="utf-8").splitlines():
        match = VERSION_HEADING.match(line)
        if match:
            sections.append((match.group(1), match.group(2)))
    return sections


class TestVersionSourceOfTruth:
    def test_package_version_is_semver(self):
        assert SEMVER.match(package_version()), package_version()

    def test_backend_app_version_matches_package_json(self):
        assert APP_VERSION == package_version()

    def test_fastapi_app_version_matches_package_json(self):
        assert app.version == package_version()

    def test_changelog_newest_version_matches_package_json(self):
        sections = changelog_version_sections()
        assert sections, "docs/CHANGELOG.md has no versioned section"
        assert sections[0][0] == package_version()


class TestChangelogFormat:
    def test_changelog_is_keep_a_changelog(self):
        head = CHANGELOG.read_text(encoding="utf-8").splitlines()[:8]
        text = "\n".join(head)
        assert head[0] == "# Changelog"
        assert "Keep a Changelog" in text
        assert "Semantic Versioning" in text

    def test_every_version_section_is_dated_and_valid(self):
        sections = changelog_version_sections()
        assert len(sections) >= 2, "expected at least the 0.1.0 catch-up and current"
        for version, raw_date in sections:
            assert raw_date, f"[{version}] has no release date"
            # Raises ValueError if the date is not a real calendar date.
            assert date.fromisoformat(raw_date).isoformat() == raw_date

    def test_unreleased_section_precedes_versioned_sections(self):
        text = CHANGELOG.read_text(encoding="utf-8")
        assert "## [Unreleased]" in text
        assert text.index("## [Unreleased]") < text.index(f"## [{package_version()}]")


class TestChangelogHasNotesForCurrentVersion:
    def test_current_version_section_is_not_empty(self):
        text = CHANGELOG.read_text(encoding="utf-8")
        heading = f"## [{package_version()}]"
        start = text.index(heading)
        rest = text[start + len(heading):]
        next_section = rest.find("\n## [")
        body = rest if next_section == -1 else rest[:next_section]
        assert re.search(r"^### ", body, re.MULTILINE), "no change categories listed"


class TestReadProjectVersion:
    def test_first_readable_manifest_wins(self, tmp_path):
        first = tmp_path / "missing.json"
        second = tmp_path / "package.json"
        second.write_text(json.dumps({"version": "1.2.3"}), encoding="utf-8")
        assert read_project_version([first, second]) == "1.2.3"

    def test_invalid_manifest_is_skipped(self, tmp_path):
        broken = tmp_path / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        good = tmp_path / "package.json"
        good.write_text(json.dumps({"version": "2.0.0"}), encoding="utf-8")
        assert read_project_version([broken, good]) == "2.0.0"

    def test_missing_manifests_fall_back(self, tmp_path):
        assert read_project_version([tmp_path / "nope.json"]) == "0.0.0"


class TestReleaseWorkflows:
    def _load(self, path: Path) -> dict:
        return yaml.safe_load(path.read_text(encoding="utf-8"))

    def test_release_workflow_is_tag_driven(self):
        workflow = self._load(RELEASE_WORKFLOW)
        tags = workflow[True]["push"]["tags"]
        assert tags == ["v*.*.*"]
        steps = " ".join(
            str(step) for step in workflow["jobs"]["verify"]["steps"]
        )
        assert "frontend/package.json" in steps
        assert "pytest" in steps
        assert "npm run build" in steps

    def test_release_workflow_creates_draft_release_from_changelog(self):
        workflow = self._load(RELEASE_WORKFLOW)
        release = workflow["jobs"]["release"]
        assert release["needs"] == "verify"
        assert release["permissions"]["contents"] == "write"
        steps = " ".join(str(step) for step in release["steps"])
        assert "scripts/release-notes.mjs" in steps
        assert "docs/CHANGELOG.md" in steps
        assert "gh release create" in steps
        assert "--draft" in steps

    def test_docker_publish_is_gated_on_tests(self):
        workflow = self._load(DOCKER_PUBLISH_WORKFLOW)
        assert workflow["jobs"]["build-and-push"]["needs"] == "test"
        test_steps = " ".join(
            str(step) for step in workflow["jobs"]["test"]["steps"]
        )
        assert "pytest" in test_steps
        assert "npm run build" in test_steps

    def test_docker_publish_verifies_tag_version(self):
        workflow = self._load(DOCKER_PUBLISH_WORKFLOW)
        test_steps = " ".join(
            str(step) for step in workflow["jobs"]["test"]["steps"]
        )
        assert "frontend/package.json" in test_steps

    def test_release_notes_script_exists(self):
        assert RELEASE_NOTES_SCRIPT.is_file()
        source = RELEASE_NOTES_SCRIPT.read_text(encoding="utf-8")
        assert "CHANGELOG" in source
