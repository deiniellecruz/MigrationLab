"""Setup checks with Docker and Postgres replaced by local mocks."""

import subprocess
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from migproto.apps.saleor import setup_env
from migproto.core import config


@pytest.mark.parametrize("name, parts", [
    ("posix", ("bin", "python")),
    ("nt", ("Scripts", "python.exe")),
])
def test_venv_python_layout(monkeypatch, tmp_path, name, parts):
    monkeypatch.setattr(config, "os", SimpleNamespace(name=name))
    assert config.venv_python(tmp_path) == tmp_path.joinpath(*parts)


INFO = ["docker", "info"]
COMPOSE_VERSION = ["docker", "compose", "version"]
COMPOSE_UP = ["docker", "compose", "up", "-d", "--wait"]


@pytest.mark.parametrize("commands, results, message", [
    ([INFO], [FileNotFoundError()], "Docker CLI not found"),
    ([INFO], [subprocess.CompletedProcess(INFO, 1, "", "daemon error")],
     "Docker daemon is unavailable"),
    ([INFO, COMPOSE_VERSION], [
        subprocess.CompletedProcess(INFO, 0, "", ""),
        subprocess.CompletedProcess(COMPOSE_VERSION, 1, "", "compose error"),
    ], "Docker Compose is unavailable"),
])
def test_services_report_docker_prerequisite_failures(monkeypatch, commands, results, message):
    run = Mock(side_effect=results)
    exists = Mock()
    monkeypatch.setattr(setup_env.subprocess, "run", run)
    monkeypatch.setattr(setup_env.db, "exists", exists)

    with pytest.raises(RuntimeError, match=message):
        setup_env.ensure_services(Mock())

    assert run.call_args_list == [
        call(cmd, cwd=None, env=None, capture_output=True, text=True) for cmd in commands
    ]
    exists.assert_not_called()


def test_services_start_compose_from_project_root_and_check_postgres(monkeypatch):
    commands = [INFO, COMPOSE_VERSION, COMPOSE_UP]
    run = Mock(side_effect=[subprocess.CompletedProcess(cmd, 0, "", "") for cmd in commands])
    exists = Mock(return_value=True)
    monkeypatch.setattr(setup_env.subprocess, "run", run)
    monkeypatch.setattr(setup_env.db, "exists", exists)

    setup_env.ensure_services(Mock())

    assert run.call_args_list == [
        call(INFO, cwd=None, env=None, capture_output=True, text=True),
        call(COMPOSE_VERSION, cwd=None, env=None, capture_output=True, text=True),
        call(COMPOSE_UP, cwd=config.ROOT, env=None, capture_output=True, text=True),
    ]
    exists.assert_called_once_with("postgres")


def git(*args, cwd=None):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@localhost", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def upstream(tmp_path, monkeypatch):
    """A local stand-in for Saleor's repository, and an empty place to clone it into."""
    source = tmp_path / "source"
    git("init", "-q", str(source))
    (source / "file").write_text("content")
    git("add", "file", cwd=source)
    git("commit", "-q", "-m", "one", cwd=source)
    commit = git("rev-parse", "HEAD", cwd=source)
    clone = tmp_path / "vendor" / "saleor"
    for name, value in (("VENDOR", clone.parent), ("SALEOR_CLONE", clone),
                        ("SALEOR_COMMIT", commit), ("SALEOR_REPO", str(source))):
        monkeypatch.setattr(setup_env, name, value)
    return source, clone, commit


def test_setup_recovers_from_an_interrupted_saleor_download(monkeypatch, upstream):
    source, clone, commit = upstream
    monkeypatch.setattr(setup_env, "SALEOR_REPO", str(source) + "-offline")
    with pytest.raises(RuntimeError, match="command failed"):
        setup_env.ensure_clone(Mock())
    assert (clone / ".git").exists()   # what the failed download leaves behind
    monkeypatch.setattr(setup_env, "SALEOR_REPO", str(source))
    setup_env.ensure_clone(Mock())
    assert git("rev-parse", "pinned", cwd=clone) == commit


def test_a_finished_saleor_download_is_not_fetched_again(monkeypatch, upstream):
    _, clone, commit = upstream
    setup_env.ensure_clone(Mock())
    monkeypatch.setattr(setup_env, "SALEOR_REPO", "/nonexistent")
    setup_env.ensure_clone(Mock())
    assert git("rev-parse", "pinned", cwd=clone) == commit


@pytest.mark.parametrize("compiler, library, venv, message", [
    (None, True, False, "C compiler"), ("/usr/bin/cc", False, False, "libmagic"),
    (None, True, True, None), ("/usr/bin/cc", True, False, None)])
def test_missing_system_packages_are_named_before_anything_is_installed(
        monkeypatch, tmp_path, compiler, library, venv, message):
    if venv:
        (tmp_path / "venv").mkdir()
    monkeypatch.setattr(setup_env, "VENV", tmp_path / "venv")
    monkeypatch.setattr(setup_env.shutil, "which", lambda name: compiler)
    monkeypatch.setattr(setup_env.ctypes, "CDLL",
                        Mock(side_effect=None if library else OSError("not found")))
    if message:
        with pytest.raises(RuntimeError, match=message):
            setup_env.check_system_packages()
    else:
        setup_env.check_system_packages()
