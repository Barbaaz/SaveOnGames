"""
docker/start.sh on the testers' copies (DEMO_MODE=1, the teste/ launchers): the demo marketplace
users and the moderator come on either kind of data, the demo file or the invented sample
(user, 2026-12-18). Run with stand-ins for python and waitress-serve.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MARKET = ["python -m database.demo_market --if-missing", "python -m database.users role demo_eva moderator"]


def start(tmp_path, demo_file=False, **env_vars):
    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("no sh to run docker/start.sh")
    bin_dir, log = tmp_path / "bin", tmp_path / "calls.log"
    bin_dir.mkdir()
    for name in ("python", "waitress-serve"):
        stand_in = bin_dir / name
        stand_in.write_text(f'#!/bin/sh\necho "{name} $*" >> "{log.as_posix()}"\n', newline="\n")
        stand_in.chmod(0o755)
    demo = tmp_path / "demo.json.gz"
    if demo_file:
        demo.write_bytes(b"")
    env = {k: v for k, v in os.environ.items() if k not in ("SAMPLE_DATA", "DEMO_MODE")}
    env.update(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", DEMO_FILE=demo.as_posix(), **env_vars)
    subprocess.run([sh, "docker/start.sh"], cwd=ROOT, env=env, check=True, timeout=30)
    return log.read_text().splitlines()


def test_demo_mode_on_the_sample_data(tmp_path):
    calls = start(tmp_path, SAMPLE_DATA="1", DEMO_MODE="1")
    assert calls[:2] == ["python -m database.setup --wait 120", "python -m database.sample --if-empty"]
    assert calls[2:4] == MARKET
    assert calls[-1].startswith("waitress-serve ")


def test_demo_mode_on_the_demo_file(tmp_path):
    calls = start(tmp_path, demo_file=True, SAMPLE_DATA="1", DEMO_MODE="1")
    assert calls[0].startswith("python -m database.setup --wait 120 --demo ")
    assert "python -m database.sample --if-empty" not in calls
    assert calls[1:3] == MARKET


def test_without_demo_mode_no_demo_users(tmp_path):
    calls = start(tmp_path, SAMPLE_DATA="1")
    assert not set(MARKET) & set(calls)
