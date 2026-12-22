"""Regression tests for build behavior without a `python` binary on PATH."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from hatchling.builders.wheel import WheelBuilder

REPO_ROOT = Path(__file__).resolve().parent.parent


def _copy_project_files(dest: Path) -> None:
    for name in ("pyproject.toml", "package.json", "generate_css.py", "hatch_build.py"):
        src = REPO_ROOT / name
        if src.exists():
            shutil.copy2(src, dest / name)
    shutil.copytree(REPO_ROOT / "jupyterlab_pygments", dest / "jupyterlab_pygments")
    (dest / "style").mkdir(exist_ok=True)


def _create_failing_python_shims(bin_dir: Path) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        for name in ("python", "python3"):
            script = bin_dir / name
            script.write_text(
                f"#!/bin/sh\necho 'hardcoded {name} should not be called' >&2\nexit 127\n",
                encoding="utf-8",
            )
            script.chmod(script.stat().st_mode | stat.S_IXUSR)


def _path_without_python(fake_bin: Path, keep_dirs: set[Path]) -> str:
    entries: list[str] = [str(fake_bin)]
    python_names = (
        ("python.exe", "python3.exe", "python.cmd", "python.bat")
        if sys.platform == "win32"
        else ("python", "python3")
    )
    for raw_entry in os.environ.get("PATH", "").split(os.pathsep):
        if not raw_entry:
            continue
        entry_path = Path(raw_entry)
        try:
            resolved = entry_path.resolve()
        except OSError:
            resolved = entry_path
        has_python = any((entry_path / name).exists() for name in python_names)
        if has_python and resolved not in keep_dirs:
            continue
        entries.append(raw_entry)
    return os.pathsep.join(entries)


def test_build_css_uses_active_python_not_hardcoded_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify hatch build hooks and build:css execute sys.executable without PATH python."""
    npm_cmd = shutil.which("npm")
    node_cmd = shutil.which("node")
    if npm_cmd is None or node_cmd is None:
        pytest.skip("node and npm executables are required for build:css")

    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _copy_project_files(project_dir)

    fake_bin = tmp_path / "fake_bin"
    _create_failing_python_shims(fake_bin)
    keep_dirs = {Path(npm_cmd).resolve().parent, Path(node_cmd).resolve().parent}
    monkeypatch.setenv("PATH", _path_without_python(fake_bin, keep_dirs))
    monkeypatch.setenv("PYTHON", "/nonexistent/python")
    monkeypatch.chdir(project_dir)

    site_override = tmp_path / "site_override"
    site_override.mkdir()
    marker_file = tmp_path / "executed_python.txt"
    (site_override / "sitecustomize.py").write_text(
        "import os, pathlib, sys\n"
        "marker = os.environ.get('BUILD_CSS_MARKER')\n"
        "if marker:\n"
        "    pathlib.Path(marker).write_text(sys.executable, encoding='utf-8')\n",
        encoding="utf-8",
    )

    existing_pythonpath = os.environ.get("PYTHONPATH")
    pythonpath = (
        f"{site_override}{os.pathsep}{existing_pythonpath}"
        if existing_pythonpath
        else str(site_override)
    )
    monkeypatch.setenv("PYTHONPATH", pythonpath)
    monkeypatch.setenv("BUILD_CSS_MARKER", str(marker_file))

    builder = WheelBuilder(str(project_dir))
    hooks = builder.get_build_hooks(str(tmp_path / "dist"))
    hook_names = list(hooks)
    assert "custom" in hook_names
    assert "jupyter-builder" in hook_names
    assert hook_names.index("custom") < hook_names.index("jupyter-builder")

    build_data = builder.get_default_build_data()
    builder.set_build_data_defaults(build_data)
    initialized_hooks = []
    for name, hook in hooks.items():
        if name == "jupyter-builder":
            break
        hook.initialize("standard", build_data)
        initialized_hooks.append(hook)

    assert os.environ.get("PYTHON") == sys.executable

    try:
        result = subprocess.run(
            [npm_cmd, "run", "build:css"],
            cwd=str(project_dir),
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        for hook in reversed(initialized_hooks):
            hook.finalize("standard", build_data, str(tmp_path / "dist" / "dummy.whl"))

    assert os.environ.get("PYTHON") == "/nonexistent/python"
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert marker_file.is_file()
    assert Path(marker_file.read_text(encoding="utf-8").strip()).resolve() == Path(sys.executable).resolve()

    base_css = project_dir / "style" / "base.css"
    assert base_css.is_file()
    assert ".highlight" in base_css.read_text(encoding="utf-8")


def test_custom_hook_restores_unset_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify CustomBuildHook removes PYTHON in finalize if it was previously unset."""
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _copy_project_files(project_dir)

    monkeypatch.delenv("PYTHON", raising=False)
    monkeypatch.chdir(project_dir)

    builder = WheelBuilder(str(project_dir))
    hook = builder.get_build_hooks(str(tmp_path / "dist"))["custom"]
    hook.initialize("standard", {})
    assert os.environ.get("PYTHON") == sys.executable
    hook.finalize("standard", {}, str(tmp_path / "dist" / "dummy.whl"))
    assert "PYTHON" not in os.environ
