"""scripts/quickstart.sh with fake docker, git and uv: no Docker, network or database."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from migproto import cli

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "quickstart.sh"
BASH = shutil.which("bash")

# Logs one line per call plus its environment, then fails if the call matches fail-on.
# State sits beside the fake because the script clears unknown environment variables.
FAKE = r"""#!%s
here="${0%%/*}"
line="${0##*/} $*"
line="${line//$'\n'/ }"
printf '%%s\n' "$line" >> "$here/calls"
{ for n in $(compgen -e); do printf '%%s=%%s\n' "$n" "${!n}"; done; printf 'CWD=%%s\n' "$PWD"; } >> "$here/env"
if [[ -f "$here/fail-on" ]] && [[ "$line" == *"$(<"$here/fail-on")"* ]]; then echo "reason from the tool" >&2; exit 7; fi
""" % BASH

RUN = "uv run --no-sync --no-env-file "
STEPS = ["uv sync --locked", RUN + "migproto setup", RUN + "python -c",
         RUN + "migproto baseline --skip-pytest", RUN + "migproto agent-loop --proposals scripted"]


class Box:
    def __init__(self, tmp_path):
        self.repo = tmp_path / "repo with space"
        (self.repo / "scripts").mkdir(parents=True)
        self.script = shutil.copy(SCRIPT, self.repo / "scripts")
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        self.cwd = tmp_path
        for name in ("docker", "git", "uv"):
            (self.bin / name).write_text(FAKE)
            (self.bin / name).chmod(0o755)

    def run(self, *args, fail_on=None, **env):
        if fail_on:
            (self.bin / "fail-on").write_text(fail_on)
        # PATH holds only the fakes, so a real docker, git or uv cannot be reached.
        return subprocess.run([BASH, str(self.script), *args], cwd=self.cwd, text=True,
                              env={"PATH": str(self.bin), "HOME": str(self.cwd), **env},
                              capture_output=True, timeout=30)

    def calls(self, tool=""):
        log = self.bin / "calls"
        lines = log.read_text().splitlines() if log.exists() else []
        return [line for line in lines if line.startswith(tool)]

    def env(self):
        return (self.bin / "env").read_text()


@pytest.fixture
def box(tmp_path):
    return Box(tmp_path)


def assert_steps(calls, expected):
    assert len(calls) == len(expected), calls
    for call, want in zip(calls, expected):
        assert call.startswith(want) if want.endswith("python -c") else call == want


def test_steps_run_in_order(box):
    p = box.run()
    assert p.returncode == 0, p.stderr
    assert box.calls()[:2] == ["docker info", "docker compose version"]
    assert_steps(box.calls()[2:], STEPS)


@pytest.mark.parametrize("n, fail_on", list(enumerate(
    ["sync --locked", "migproto setup", "python -c", "migproto baseline", "migproto agent-loop"])))
def test_the_first_failure_stops_the_run(box, n, fail_on):
    p = box.run(fail_on=fail_on)
    assert p.returncode != 0
    assert "Done." not in p.stdout
    assert_steps(box.calls("uv"), STEPS[:n + 1])


def test_a_different_seed_is_never_replaced(box):
    p = box.run(fail_on="python -c")
    assert "--rebuild-seed" in p.stderr
    assert not [c for c in box.calls() if "baseline --" in c]


@pytest.mark.parametrize("fail_on", ["docker info", "docker compose version"])
def test_unavailable_docker_stops_before_any_install(box, fail_on):
    p = box.run(fail_on=fail_on)
    assert p.returncode == 1 and "Docker" in p.stderr
    assert "reason from the tool" in p.stderr   # such as a permission error, not only "start it"
    assert box.calls("uv") == []


@pytest.mark.parametrize("tool", ["docker", "git", "uv"])
def test_a_missing_tool_is_named(box, tool):
    (box.bin / tool).unlink()
    p = box.run()
    assert p.returncode == 1 and f"'{tool}'" in p.stderr
    assert box.calls() == []


def test_arguments_are_rejected(box):
    assert box.run("--proposals", "llm").returncode == 2
    assert box.calls() == []


def test_children_get_no_keys_model_settings_or_foreign_environment(box):
    dropped = ["MIGPROTO_LLM_API_KEY", "MIGPROTO_LLM_BASE_URL", "MIGPROTO_LLM_MODEL",
               "MIGPROTO_STRICT", "MIGPROTO_LOCK_PATH", "LANGFUSE_PUBLIC_KEY",
               "LANGFUSE_SECRET_KEY", "OPENAI_API_KEY", "GITHUB_TOKEN", "UV_PROJECT_ENVIRONMENT",
               "UV_ENV_FILE", "VIRTUAL_ENV", "PYTHONPATH", "COMPOSE_PROJECT_NAME"]
    p = box.run(**dict.fromkeys(dropped, "leaked-value"), COMPOSE_FILE="/elsewhere.yml",
                DOCKER_HOST="unix:///fake.sock", HTTPS_PROXY="http://127.0.0.1:9")
    assert p.returncode == 0, p.stderr
    env = box.env()
    assert "leaked-value" not in env and "leaked-value" not in p.stdout + p.stderr
    for name in dropped:
        assert not re.search(rf"^{name}=", env, re.M), name
    calls = len(box.calls())
    for kept in (f"COMPOSE_FILE={box.repo}/docker-compose.yml", "COMPOSE_DISABLE_ENV_FILE=1",
                 "GIT_TERMINAL_PROMPT=0", "DOCKER_HOST=unix:///fake.sock",
                 "HTTPS_PROXY=http://127.0.0.1:9", f"CWD={box.repo}"):
        assert env.splitlines().count(kept) == calls, kept


def test_the_commands_exist_in_the_real_cli(monkeypatch):
    seen = []
    for name in ("setup", "baseline", "agent_loop"):
        monkeypatch.setattr(cli, f"cmd_{name}", lambda args: seen.append(args) or 0)
    for command in (STEPS[1], STEPS[3], STEPS[4]):
        assert cli.main(command.split("migproto ")[1].split()) == 0
    assert [a.cmd for a in seen] == ["setup", "baseline", "agent-loop"]
    assert seen[1].skip_pytest and not seen[1].rebuild_seed and seen[2].proposals == "scripted"
