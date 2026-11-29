"""Tests for scripts/bump_version.py."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "bump_version.py"

BASE_FILES = [
    "plugins/ux/.plugin/plugin.json",
    "pyproject.toml",
    "uv.lock",
]


def _make_repo(tmp_path: Path, version: str = "0.1.0") -> Path:
    (tmp_path / "plugins/ux/.plugin").mkdir(parents=True)
    (tmp_path / "plugins/ux/.plugin/plugin.json").write_text(
        f'{{\n  "name": "ux",\n  "version": "{version}"\n}}\n',
        encoding="utf-8",
    )
    (tmp_path / "pyproject.toml").write_text(
        f'[project]\nname = "ux-creator-agent"\nversion = "{version}"\n\n'
        '[tool.ruff]\ntarget-version = "py312"\n',
        encoding="utf-8",
    )
    (tmp_path / "src/ux_creator").mkdir(parents=True)
    (tmp_path / "src/ux_creator/__init__.py").write_text(
        f'__version__ = "{version}"\n',
        encoding="utf-8",
    )
    for skill in ("ux-workflow", "ux-producer"):
        skill_dir = tmp_path / f"plugins/ux/skills/{skill}"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            f"---\nname: {skill}\nversion: {version}\nlicense: BSD-3-Clause\n---\n",
            encoding="utf-8",
        )
    (tmp_path / "uv.lock").write_text(
        '[[package]]\nname = "other"\nversion = "9.9.9"\n\n'
        f'[[package]]\nname = "ux-creator-agent"\nversion = "{version}"\n'
        'source = { virtual = "." }\n',
        encoding="utf-8",
    )
    return tmp_path


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _versions(tmp_path: Path) -> list[str]:
    skill_files = sorted((tmp_path / "plugins/ux/skills").glob("*/SKILL.md"))
    files = [
        *BASE_FILES[:2],
        "src/ux_creator/__init__.py",
        *(path.relative_to(tmp_path).as_posix() for path in skill_files),
        "uv.lock",
    ]
    texts = [(tmp_path / rel).read_text(encoding="utf-8") for rel in files]
    found: list[str] = []
    for rel, text in zip(files, texts, strict=True):
        if rel.endswith("plugin.json"):
            m = re.search(r'"version": "([^"]+)"', text)
        elif rel == "pyproject.toml":
            m = re.search(r'(?m)^version = "([^"]+)"', text)
        elif rel == "src/ux_creator/__init__.py":
            m = re.search(r'__version__ = "([^"]+)"', text)
        elif rel == "uv.lock":
            m = re.search(r'name = "ux-creator-agent"\nversion = "([^"]+)"', text)
        else:
            m = re.search(r"(?m)^version: (.+)$", text)
        assert m
        found.append(m.group(1))
    return found


def _assert_all_versions(root: Path, expected: str) -> None:
    versions = _versions(root)
    assert versions
    assert set(versions) == {expected}


@pytest.mark.parametrize(
    ("bump", "expected"),
    [("patch", "0.1.1"), ("minor", "0.2.0"), ("major", "1.0.0")],
)
def test_bump(tmp_path: Path, bump: str, expected: str) -> None:
    root = _make_repo(tmp_path)
    proc = _run("--bump", bump, "--root", str(root))
    assert proc.returncode == 0
    assert proc.stdout.strip() == expected
    _assert_all_versions(root, expected)


def test_set_version(tmp_path: Path) -> None:
    root = _make_repo(tmp_path)
    proc = _run("--set", "2.5.0", "--root", str(root))
    assert proc.returncode == 0
    assert proc.stdout.strip() == "2.5.0"
    _assert_all_versions(root, "2.5.0")


def test_set_rejects_lower(tmp_path: Path) -> None:
    root = _make_repo(tmp_path)
    proc = _run("--set", "0.1.0", "--root", str(root))
    assert proc.returncode == 1
    assert "must be greater than" in proc.stderr
    _assert_all_versions(root, "0.1.0")


def test_inconsistent_rejected(tmp_path: Path) -> None:
    root = _make_repo(tmp_path)
    (root / "pyproject.toml").write_text('[project]\nversion = "9.9.9"\n', encoding="utf-8")
    proc = _run("--bump", "patch", "--root", str(root))
    assert proc.returncode == 1
    assert "mismatch" in proc.stderr
    assert "9.9.9" in proc.stderr


def test_dry_run_leaves_files(tmp_path: Path) -> None:
    root = _make_repo(tmp_path)
    proc = _run("--bump", "minor", "--dry-run", "--root", str(root))
    assert proc.returncode == 0
    assert proc.stdout.strip() == "0.2.0"
    _assert_all_versions(root, "0.1.0")


def test_bump_discovers_new_skill_directory(tmp_path: Path) -> None:
    root = _make_repo(tmp_path)
    skill = root / "plugins/ux/skills/ux-late-added/SKILL.md"
    skill.parent.mkdir()
    skill.write_text(
        "---\nname: ux-late-added\nversion: 0.1.0\n---\n",
        encoding="utf-8",
    )
    proc = _run("--bump", "patch", "--root", str(root))
    assert proc.returncode == 0
    assert proc.stdout.strip() == "0.1.1"
    _assert_all_versions(root, "0.1.1")


def test_uv_lock_other_versions_untouched(tmp_path: Path) -> None:
    root = _make_repo(tmp_path)
    _run("--bump", "patch", "--root", str(root))
    lock = (root / "uv.lock").read_text(encoding="utf-8")
    assert 'name = "other"\nversion = "9.9.9"' in lock
    assert 'name = "ux-creator-agent"\nversion = "0.1.1"' in lock


def test_github_output(tmp_path: Path) -> None:
    root = _make_repo(tmp_path)
    out = tmp_path / "ghout"
    out.write_text("tag=v0.2.0\n", encoding="utf-8")
    proc = _run("--bump", "minor", "--github-output", str(out), "--root", str(root))
    assert proc.returncode == 0
    assert out.read_text(encoding="utf-8") == "tag=v0.2.0\nversion=0.2.0\n"


def test_plugin_load_check_uses_plugin_json_version() -> None:
    import json

    plugin = json.loads((REPO_ROOT / "plugins/ux/.plugin/plugin.json").read_text(encoding="utf-8"))
    assert plugin["version"].count(".") == 2
