"""Packaging boundary tests for `myhome-proptech-core` (`myhome_core`)."""

from __future__ import annotations

import ast
import importlib.metadata
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_CORE_DIR = _REPO_ROOT / "custom_components" / "elektronny_gorod" / "_core"
_BRIDGE_DIR = _REPO_ROOT / "bridge"
_FORBIDDEN_IMPORTS = frozenset(
    {"homeassistant", "probatio", "firebase_messaging", "custom_components"}
)
_RUNTIME_DEPS = (
    "aiohttp",
    "yarl",
    "aiohappyeyeballs",
    "aiosignal",
    "attrs",
    "frozenlist",
    "idna",
    "multidict",
    "propcache",
)


def _stage_clean_repo(dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for fname in ("pyproject.toml", "MANIFEST.in", "LICENSE"):
        shutil.copy2(_REPO_ROOT / fname, dst / fname)
    core_dst = dst / "custom_components" / "elektronny_gorod" / "_core"
    shutil.copytree(_CORE_DIR, core_dst)
    shutil.copytree(
        _BRIDGE_DIR,
        dst / "bridge",
        ignore=shutil.ignore_patterns(".venv", "__pycache__", "*.egg-info", ".pytest_cache"),
    )


def _copy_non_ha_deps(target_site: Path) -> None:
    for pkg in _RUNTIME_DEPS:
        dist = importlib.metadata.distribution(pkg)
        for rel in dist.files or ():
            src = Path(str(dist.locate_file(rel)))
            if not src.exists() or src.is_dir():
                continue
            dst = target_site / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def test_pyproject_and_core_dependency_boundary() -> None:
    """Root `pyproject.toml` maps `myhome_core` cleanly without HA or probatio deps."""
    data = tomllib.loads((_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = data["project"]
    assert project["name"] == "myhome-proptech-core"
    assert project["requires-python"] == ">=3.14"
    deps = [d.lower() for d in project["dependencies"]]
    assert any(d.startswith("aiohttp") for d in deps)
    assert any(d.startswith("yarl") for d in deps)
    assert not any(bad in d for d in deps for bad in _FORBIDDEN_IMPORTS)
    assert data["tool"]["setuptools"]["packages"] == ["myhome_core"]
    assert (
        data["tool"]["setuptools"]["package-dir"]["myhome_core"]
        == "custom_components/elektronny_gorod/_core"
    )
    assert (_CORE_DIR / "py.typed").is_file()


def test_core_modules_have_zero_forbidden_imports() -> None:
    """AST scan ensures `_core` never imports HA, probatio, FCM, or parent integration."""
    for py_file in sorted(_CORE_DIR.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in _FORBIDDEN_IMPORTS, (
                        f"{py_file.name}: forbidden import {alias.name}"
                    )
            elif isinstance(node, ast.ImportFrom):
                assert node.level <= 1, f"{py_file.name}: parent escape relative import"
                if node.module:
                    assert node.module.split(".")[0] not in _FORBIDDEN_IMPORTS, (
                        f"{py_file.name}: forbidden import {node.module}"
                    )


def _run_uv_build(src_dir: Path, flag: str, out_dir: Path) -> None:
    env = {
        k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "VIRTUAL_ENV"}
    }
    env.setdefault("UV_CACHE_DIR", str(Path.home() / ".cache" / "uv"))
    cmd = ["uv", "build", "--offline", flag, "--out-dir", str(out_dir), str(src_dir)]
    res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60, check=False)
    if res.returncode != 0 and "network was disabled" in (res.stderr or ""):
        res = subprocess.run(
            ["uv", "build", flag, "--out-dir", str(out_dir), str(src_dir)],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    assert res.returncode == 0, res.stderr or res.stdout


def _verify_isolated_coinstall(tmp_path: Path, core_whl: Path, bridge_whl: Path) -> None:
    site = tmp_path / "site"
    _copy_non_ha_deps(site)
    for whl in (core_whl, bridge_whl):
        with zipfile.ZipFile(whl) as zf:
            zf.extractall(site)

    check_code = (
        "import importlib.util, myhome_core, myhome_bridge\n"
        "assert importlib.util.find_spec('homeassistant') is None\n"
        "assert importlib.util.find_spec('probatio') is None\n"
        "assert importlib.util.find_spec('custom_components') is None\n"
        "client = myhome_core.CoreOperatorClient(\n"
        "    myhome_core.CoreHTTP(lambda: None, myhome_core.UserAgent(), None, None, None)\n"
        ")\n"
        "assert client.http.user_agent\n"
    )
    base_py = getattr(sys, "_base_executable", sys.executable)
    res = subprocess.run(
        [base_py, "-S", "-c", check_code],
        cwd=tmp_path,
        env={"PATH": "", "PYTHONPATH": str(site)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr or res.stdout


def test_sdist_to_wheel_and_bridge_coinstall_without_ha(tmp_path: Path) -> None:
    """Build `sdist -> wheel`, verify payload isolation, and co-install with `myhome_bridge`."""
    if shutil.which("uv") is None:
        pytest.skip("uv not installed in environment")
    workspace = tmp_path / "repo"
    sdist_dir, unpack_dir = tmp_path / "sdist", tmp_path / "unpack"
    wheel_dir, bridge_wheel_dir = tmp_path / "wheel", tmp_path / "bridge_wheel"
    _stage_clean_repo(workspace)

    _run_uv_build(workspace, "--sdist", sdist_dir)
    sdists = list(sdist_dir.glob("myhome_proptech_core-*.tar.gz"))
    assert len(sdists) == 1
    with tarfile.open(sdists[0], "r:gz") as tf:
        names = tf.getnames()
        assert not any("__init__.py" in n and "_core" not in n for n in names)
        assert not any("/tests/" in n or "/bridge/" in n for n in names)
        tf.extractall(unpack_dir, filter="data")

    sdist_root = unpack_dir / sdists[0].name.removesuffix(".tar.gz")
    _run_uv_build(sdist_root, "--wheel", wheel_dir)
    _run_uv_build(workspace / "bridge", "--wheel", bridge_wheel_dir)

    core_whls = list(wheel_dir.glob("myhome_proptech_core-*.whl"))
    bridge_whls = list(bridge_wheel_dir.glob("myhome_bridge-*.whl"))
    assert len(core_whls) == 1 and len(bridge_whls) == 1
    with zipfile.ZipFile(core_whls[0]) as zf:
        for member in zf.namelist():
            assert member.startswith(("myhome_core/", "myhome_proptech_core-")), member

    _verify_isolated_coinstall(tmp_path, core_whls[0], bridge_whls[0])
