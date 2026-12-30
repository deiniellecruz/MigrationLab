"""Reproducible environment setup: services, pinned clone, worktrees, venv."""

import ctypes
import ctypes.util
import os
import shutil
import subprocess
import time

from ...databases.postgresql import db
from ...core.config import (
    BRANCHES,
    PATCHES,
    ROOT,
    SALEOR_CLONE,
    SALEOR_COMMIT,
    SALEOR_REPO,
    VENDOR,
    VENV,
    WORKTREES,
)
from ...core.runlog import MANUAL, RunLog


def sh(log: RunLog, cmd: list[str], cwd=None, env=None, check=True) -> subprocess.CompletedProcess:
    t0 = time.monotonic()
    proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    log.event("command", cmd=" ".join(cmd), cwd=str(cwd or ROOT), exit=proc.returncode,
              seconds=round(time.monotonic() - t0, 1),
              stderr_tail=proc.stderr[-800:] if proc.returncode else "")
    if check and proc.returncode:
        raise RuntimeError(f"command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stderr[-2000:]}")
    return proc


def check_system_packages() -> None:
    """Fail before the long steps, which would report these two late and unclearly."""
    if not VENV.exists() and not shutil.which("cc"):
        raise RuntimeError("BLOCKER: a C compiler (cc) is needed to build one of Saleor's "
                           "packages. On Debian or Ubuntu: sudo apt install build-essential")
    try:
        ctypes.CDLL(ctypes.util.find_library("magic") or "libmagic.so.1")
    except OSError as exc:
        raise RuntimeError("BLOCKER: Saleor needs libmagic. "
                           "On Debian or Ubuntu: sudo apt install libmagic1") from exc


def ensure_services(log: RunLog) -> None:
    try:
        info = sh(log, ["docker", "info"], check=False)
    except FileNotFoundError as exc:
        raise RuntimeError("BLOCKER: Docker CLI not found. Install Docker Desktop or Docker Engine "
                           "and put docker on PATH.") from exc
    if info.returncode:
        raise RuntimeError("BLOCKER: Docker daemon is unavailable. Start Docker Desktop or "
                           "Docker Engine and check that docker info succeeds.\n"
                           f"{info.stderr[-2000:]}")
    compose = sh(log, ["docker", "compose", "version"], check=False)
    if compose.returncode:
        raise RuntimeError("BLOCKER: Docker Compose is unavailable. Install the Docker Compose "
                           "plugin or update Docker Desktop, then run docker compose version.\n"
                           f"{compose.stderr[-2000:]}")
    sh(log, ["docker", "compose", "up", "-d", "--wait"], cwd=ROOT)
    for _ in range(30):
        try:
            db.exists("postgres")
            return
        except Exception:
            time.sleep(1)
    raise RuntimeError("BLOCKER: postgres not reachable on 127.0.0.1:55432")


def ensure_clone(log: RunLog) -> None:
    VENDOR.mkdir(exist_ok=True)
    # A download that failed halfway leaves .git without the pinned branch, so check for both.
    started = (SALEOR_CLONE / ".git").exists()
    if not started or sh(log, ["git", "rev-parse", "--verify", "-q", "refs/heads/pinned"],
                         cwd=SALEOR_CLONE, check=False).returncode:
        sh(log, ["git", "init", "-q", str(SALEOR_CLONE)])
        sh(log, ["git", "config", "remote.origin.url", SALEOR_REPO], cwd=SALEOR_CLONE)
        sh(log, ["git", "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*"],
           cwd=SALEOR_CLONE)
        sh(log, ["git", "fetch", "-q", "--depth", "1", "origin", SALEOR_COMMIT], cwd=SALEOR_CLONE)
        sh(log, ["git", "checkout", "-q", "-b", "pinned", "FETCH_HEAD"], cwd=SALEOR_CLONE)
        sh(log, ["git", "config", "user.email", "migproto@local"], cwd=SALEOR_CLONE)
        sh(log, ["git", "config", "user.name", "migproto"], cwd=SALEOR_CLONE)
    head = sh(log, ["git", "rev-parse", "pinned"], cwd=SALEOR_CLONE).stdout.strip()
    if head != SALEOR_COMMIT:
        raise RuntimeError(f"pinned branch is at {head}, expected {SALEOR_COMMIT}")


def ensure_worktrees(log: RunLog) -> None:
    if not WORKTREES["old"].exists():
        sh(log, ["git", "worktree", "add", "-q", "--detach", str(WORKTREES["old"]), "pinned"],
           cwd=SALEOR_CLONE)
    from ...definitions import (
        scenarios,  # registers scenario variant worktrees in WORKTREES
    )

    branches = dict(BRANCHES)
    for version in scenarios.variant_versions():
        branches.setdefault(version, f"exp/{scenarios.file_safe(version)}")
    for version, branch in branches.items():
        path = WORKTREES[version]
        if path.exists():
            continue
        patches = sorted((PATCHES / version).glob("*.patch"))
        if not patches:
            log.event("patch_missing", provenance=MANUAL, name=version,
                      msg=f"no patches in research/scenarios/patches/{version}/; scenario variant not built")
            continue
        sh(log, ["git", "worktree", "add", "-q", "-b", branch, str(path), "pinned"], cwd=SALEOR_CLONE)
        sh(log, ["git", "am", "-q", *map(str, patches)], cwd=path)
        log.event("patch", provenance=MANUAL, name=version, patches=[p.name for p in patches])
    for version, path in WORKTREES.items():
        if not path.exists():
            continue
        rev = sh(log, ["git", "log", "--oneline", "-1"], cwd=path).stdout.strip()
        log.event("worktree", name=version, path=str(path), head=rev)


def ensure_venv(log: RunLog) -> None:
    env = dict(os.environ, UV_PROJECT_ENVIRONMENT=str(VENV))
    uv = shutil.which("uv") or "uv"
    sh(log, [uv, "sync", "--locked", "--python", "3.12"], cwd=SALEOR_CLONE, env=env)


def run(log: RunLog) -> dict:
    t0 = time.monotonic()
    check_system_packages()
    ensure_services(log)
    ensure_clone(log)
    ensure_worktrees(log)
    ensure_venv(log)
    return {"setup_seconds": round(time.monotonic() - t0, 1), "saleor_commit": SALEOR_COMMIT}
