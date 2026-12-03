"""Exercise packaging without building an image or requiring a Docker daemon."""

import os
from pathlib import Path
import shutil
import subprocess
import zipfile

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def package_workspace(tmp_path):
    if not shutil.which("zip"):
        pytest.skip("zip is required by the packaging script")
    (tmp_path / "scripts").mkdir()
    shutil.copy2(ROOT / "scripts/package.sh", tmp_path / "scripts/package.sh")
    shutil.copytree(ROOT / "deploy/chart", tmp_path / "deploy/chart")
    (tmp_path / ".env").write_text("PRIVATE_TEST_VALUE=must-not-be-packaged\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text('''#!/usr/bin/env bash
set -eu
printf '%s\\n' "$*" >> "$DOCKER_CALLS"
case "$1" in
  info) exit "${DOCKER_INFO_STATUS:-0}" ;;
  build) exit 0 ;;
  save) printf 'test image archive' > "$3" ;;
  *) exit 1 ;;
esac
''')
    docker.chmod(0o755)
    env = {**os.environ, "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"],
           "DOCKER_CALLS": str(tmp_path / "docker-calls")}
    return tmp_path, env


def test_custom_tag_is_used_by_image_and_packaged_chart_without_changing_source(package_workspace):
    work, env = package_workspace
    values = work / "deploy/chart/msairagent/values.yaml"
    original = values.read_text()
    result = subprocess.run(["bash", "scripts/package.sh", "review-123"], cwd=work, env=env,
                            text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert values.read_text() == original
    calls = (work / "docker-calls").read_text()
    assert "build --platform linux/amd64 -t msairagent:review-123 ." in calls
    assert "save -o dist/msairagent-review-123.tar msairagent:review-123" in calls
    with zipfile.ZipFile(work / "dist/msairagent-chart.zip") as archive:
        packaged = archive.read("msairagent/values.yaml").decode()
        assert 'tag: "review-123"' in packaged
        assert all(not name.endswith(".env") for name in archive.namelist())
        assert all(b"must-not-be-packaged" not in archive.read(name)
                   for name in archive.namelist() if not name.endswith("/"))


def test_invalid_tag_stops_before_any_docker_call(package_workspace):
    work, env = package_workspace
    result = subprocess.run(["bash", "scripts/package.sh", "../../bad"], cwd=work, env=env,
                            text=True, capture_output=True)
    assert result.returncode == 2
    assert "Invalid Docker image tag" in result.stderr
    assert not (work / "docker-calls").exists()
    assert not (work / "dist").exists()


def test_unavailable_docker_stops_before_building_or_creating_artifacts(package_workspace):
    work, env = package_workspace
    result = subprocess.run(["bash", "scripts/package.sh"], cwd=work,
                            env={**env, "DOCKER_INFO_STATUS": "1"}, text=True, capture_output=True)
    assert result.returncode == 1
    assert "Docker is not running" in result.stderr
    assert (work / "docker-calls").read_text() == "info\n"
    assert not (work / "dist").exists()
