"""Phase 9: replay a saved Phase 5 opening reply, then compare full-plan retry with the SQL retry.

  uv run python scripts/arc/phase9.py offline --out runs/phase9-offline-1        # all 8 cells
  uv run python scripts/arc/phase9.py live --n 1 --endpoint http://127.0.0.1:PORT/v1 \\
      --serving-dir DIR --approved runs/phase9-offline-1 --allocation JOB --concurrency 8 \\
      --check-only                              # drop --check-only to run the review

Arm A retries the full plan; arm B sets MIGPROTO_SOLO_SQL_RETRY=1. Everything else is Phase 5
arm A. Each cell is one process running the production controller. Only the LLM client's transport
is replaced: the first generation returns the saved reply, charged at its original token count.
`offline` stops at the first retry request and contacts nothing. `live` needs an approved offline
report made from the same code, starts one review and never starts a cell twice. Its precheck reads
the serving record, lock, ports, database, cache and model server without generating anything. Only
after it passes does the driver create the cell folder and print CELL USED. This script opens no
tunnel and submits no job.
"""

import argparse
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlparse

import requests

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "runs"
PROTOCOL = ROOT / "research" / "decisions" / "phase9-fixed-draft-pairs.md"
SCORER = ROOT / "scripts" / "evaluation" / "score_phase9.py"
CHECK_TIMEOUT = 5   # seconds, for each precheck request
sys.path.insert(0, str(ROOT))

SOURCES = ("003848", "003854", "003851", "003900")
# Launch order from research/decisions/phase9-fixed-draft-pairs.md. Every draft appears once per arm.
CELLS = [(arm, s) for s, order in zip(SOURCES, ("AB", "BA", "BA", "AB")) for arm in order]
# Reply hashes recorded by Phase 6. The other two replies have no earlier recorded hash.
PINS = {"003848": "663ecd5f900b7d81f73087830338ec09b45891d65a578f996479adb548868e0d",
        "003854": "44bba3a44fe4b1a1e1fdea4808e62b6a3e7ee178b1fd0355461253dbbcea9159"}
BUDGET = {"max_revisions": 1, "max_model_calls": 5, "max_total_tokens": 110_000,
          "max_wall_seconds": 2100}
COMMON = {
    "MIGPROTO_SOLO_COMPACT": "0", "MIGPROTO_LLM_COMPACT_RETRIES": "0",
    "MIGPROTO_LLM_THINKING_BUDGET": "8192", "MIGPROTO_LLM_MAX_COMPLETION_TOKENS": "16384",
    "MIGPROTO_LLM_TEMPERATURE": "1.0", "MIGPROTO_LLM_TOP_P": "0.95",
    "MIGPROTO_STRICT": "1", "MIGPROTO_STRICT_ROWS": "100000", "MIGPROTO_LARGE_RUNS": "1",
    "MIGPROTO_DRY_RUN_FIXES": "2", "MIGPROTO_DRY_RUN_RACE": "1", "MIGPROTO_DRY_RUN_FACTS": "1",
    "MIGPROTO_DRY_RUN_ALL_ERRORS": "1", "MIGPROTO_SCHEMA_PROFILE": "1",
    "MIGPROTO_REPEAT_NOTICE": "1", "MIGPROTO_STATE_GOAL": "1", "MIGPROTO_REPAIR_STAGE_IDS": "1",
    "MIGPROTO_TESTER_CASES": "0", "MIGPROTO_SOLO_REPAIR_FALLBACK": "0",
    "MIGPROTO_DRY_RUN_CONTRACT_WRITES": "0", "MIGPROTO_DRY_RUN_CUSTOMER_EVENTS": "0",
    "MIGPROTO_DRY_RUN_MOVE_LOCKS": "0", "MIGPROTO_SOLO_FAILURE_CONTEXT": "0",
    "MIGPROTO_DRY_RUN_DIAGNOSE": "0",
}
SERVING = {"model": "MIGPROTO_LLM_MODEL", "revision": "MIGPROTO_LLM_REVISION",
           "serving_backend": "MIGPROTO_SERVING_BACKEND",
           "serving_version": "MIGPROTO_SERVING_VERSION", "serving_flags": "MIGPROTO_SERVING_FLAGS",
           "hardware": "MIGPROTO_SERVING_HARDWARE", "driver": "MIGPROTO_SERVING_DRIVER",
           "cuda": "MIGPROTO_SERVING_CUDA", "brev_instance": "MIGPROTO_BREV_INSTANCE",
           "prefix_caching": "MIGPROTO_PREFIX_CACHING",
           "reasoning_parser": "MIGPROTO_REASONING_PARSER"}
MACHINE = ("hardware", "driver", "cuda")   # may differ from Phase 5; reported, not required
RECORD_KEYS = {"t", "run_id", "attempt_id", "timestamp", "base_url", "budget", *MACHINE}
# Phase 5 recorded these files under the paths on the left; they are now at the paths on the right.
PROMPT_FILES = {f"migproto/{then}.py": f"migproto/{now}.py" for then, now in (
    ("agents/roles", "agents/prompts/roles"), ("agents/facts", "agents/prompts/facts"),
    ("agents/solo", "agents/topologies/solo"), ("agents/request", "agents/prompts/request"),
    ("agents/llm", "agents/client/llm"), ("plans", "definitions/plans"),
    ("scenarios", "definitions/scenarios"), ("strict", "runner/strict"),
    ("profile", "definitions/profile"))}
# What all eight live reviews must share. The precheck and the scorer both compare it.
SHARED = ("code_sha256", "protocol_sha256", "serving_sha256", "allocation_id", "concurrency")


class Refused(Exception):
    """The replay does not match. Not a type the client or the controller retries on."""


class OfflineStop(Exception):
    """Offline mode reached the first request that would need a model."""


@dataclass(frozen=True)
class Source:
    """The opening request and reply of one saved review. Later replies are never kept."""
    run: str
    messages: list
    reply: str
    reasoning: str | None
    usage: dict
    error: str
    seconds: float
    config: dict
    request: dict
    profile: dict | None
    transcript_sha256: str


def _sha(value) -> str:
    if not isinstance(value, (str, bytes)):
        value = json.dumps(value, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def load_source(run_dir: Path) -> Source:
    raw = (run_dir / "agents" / "transcript-planner-1.json").read_bytes()
    first = json.loads(raw)[0]
    if (first["attempt"] != 0 or first["schema_valid"] or not first["error"]
            or first["finish_reason"] != "stop"
            or [m["role"] for m in first["messages"]] != ["system", "user"]):
        raise Refused(f"{run_dir.name}: reply 0 is not a complete, invalid opening reply")
    with (run_dir / "events.jsonl").open() as events:
        config = next(e for e in map(json.loads, events) if e["kind"] == "agent_config")
    profile = run_dir / "agents" / "schema_profile.json"
    return Source(
        run_dir.name, first["messages"], first["response"], first["reasoning_content"],
        first["usage"], first["error"], first["seconds"], config,
        json.loads((run_dir / "agents" / "review-request.json").read_text()),
        json.loads(profile.read_text()) if profile.is_file() else None, _sha(raw))


def approved_source(source_id: str) -> Source:
    source = load_source(RUNS / f"20261227-{source_id}-agent-loop-llm")
    if source_id in PINS and _sha(source.reply) != PINS[source_id]:
        raise Refused(f"{source_id}: the saved reply differs from the one Phase 6 recorded")
    if source.request.get("budget") != BUDGET or source.request.get("agent_topology") != "solo":
        raise Refused(f"{source_id}: the saved request is not a solo review with the Phase 5 budget")
    return source


def config_differences(source: dict, now: dict, arm: str) -> list[str]:
    """Settings that differ from Phase 5 arm A plus this arm's one change."""
    want = {**source, "solo_sql_retry": arm == "B", "solo_failure_context": False,
            "solo_failure_context_version": None, "solo_repair_fallback": False,
            **{f"dry_run_{k}": False for k in (
                "contract_writes", "customer_events", "move_locks", "diagnose")}}
    changed = [k for k in want.keys() | now.keys()
               if k not in RECORD_KEYS and want.get(k) != now.get(k)]
    changed += [f"budget.{k}" for k in BUDGET if source["budget"][k] != now["budget"][k]]
    return sorted(changed)


def source_hashes() -> dict:
    """Everything that decides what a review does: the project package and this driver."""
    files = [*sorted((ROOT / "migproto").rglob("*.py")), Path(__file__).resolve()]
    return {str(f.relative_to(ROOT)): _sha(f.read_bytes()) for f in files}


def code_sha256() -> str:
    return _sha(source_hashes())


def cell_name(n: int) -> str:
    return f"{n:02d}-{'-'.join(CELLS[n - 1])}"


def shared(record: dict) -> dict:
    """The SHARED values of one live cell's replay.json; None where it does not record one."""
    launch, code = record.get("launch") or {}, (record.get("fingerprint") or {}).get("code_sha256")
    return {k: code if k == "code_sha256" else launch.get(k) for k in SHARED}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _chat(source: Source) -> dict:
    """The part of the opening request that the token count and the generation have in common."""
    c = source.config
    return {"model": c["model"], "messages": source.messages, "chat_template_kwargs": {
        "force_nonempty_content": c["force_nonempty_content"],
        "enable_thinking": c["reasoning_enabled"]}}


def _count(response) -> int | None:
    """The token count in a /tokenize reply; None when there is no usable one."""
    try:
        count = response.json()["count"]
    except (ValueError, KeyError, TypeError):
        return None
    return count if type(count) is int and count > 0 else None


def _response(body: dict):
    return SimpleNamespace(status_code=200, text="", json=lambda: deepcopy(body),
                           raise_for_status=lambda: None)


class Replay:
    """Transport for one review. Serves the saved opening once, then forwards (live) or stops."""

    def __init__(self, source: Source, arm: str, base_url: str, forward=None,
                 approved: dict | None = None):
        self.source, self.arm, self.forward, self.approved = source, arm, forward, approved
        self.chat_url = f"{base_url}/chat/completions"
        self.count_url = base_url.removesuffix("/v1") + "/tokenize"
        self.log = self.config = self.refused = None
        self.counted = False
        self.calls: list[dict] = []
        self.faults: list[dict] = []   # failed requests, including counts that leave no transcript
        self._fingerprint = None

    def attach(self, log) -> None:
        self.log = log
        log.listeners.append(self._listen)

    def _listen(self, record: dict) -> None:
        if record["kind"] == "agent_config":
            self.config = json.loads(json.dumps(record, default=str))

    def installed(self):
        """Replace `requests` in the LLM client only; the runner's own app requests are untouched."""
        from migproto.agents.client import llm
        return patch.object(llm, "requests", SimpleNamespace(
            post=self.post, RequestException=requests.RequestException))

    def post(self, url: str, **kwargs):
        if self.refused:
            raise Refused(self.refused)
        try:
            return self._post(url, **kwargs)
        except (OfflineStop, requests.RequestException):
            raise
        except Exception as exc:
            # Also covers KeyError or ValueError here, which chat_json would otherwise retry.
            self.refused = str(exc) if isinstance(exc, Refused) else f"{type(exc).__name__}: {exc}"
            raise Refused(self.refused) from exc

    def _post(self, url: str, **kwargs):
        if url not in (self.chat_url, self.count_url):
            raise Refused(f"unexpected URL {url}")
        payload, counting = kwargs["json"], url == self.count_url
        if not self.calls:
            self._check_opening(payload, counting)
            return self._count_opening(url, kwargs) if counting else self._play()
        if len(self.calls) == 1:
            self._check_first_retry(payload, counting)
        if counting:
            if self.forward is None:   # placeholder; the real count needs the server
                return _response({"count": self.source.usage["total_tokens"]})
            return self._send("token count", url, kwargs)
        call = self._record("live" if self.forward else "not sent", payload)
        if self.forward is None:
            raise OfflineStop
        response = self._send("generation", url, kwargs)
        call["status"] = response.status_code
        try:
            body = response.json()
        except ValueError:
            body = None   # chat_json reports the bad reply
        call["usage"] = body.get("usage") if isinstance(body, dict) else None
        return response

    def _send(self, what: str, url: str, kwargs: dict):
        """Forward one request and note any fault. The client then handles it as usual."""
        fault = None
        try:
            response = self.forward(url, **kwargs, allow_redirects=False)
            if response.status_code != 200:
                fault = f"HTTP {response.status_code}"
            elif what == "token count" and _count(response) is None:
                fault = "no token count in the reply"
            return response
        except requests.RequestException as exc:
            fault = type(exc).__name__
            raise
        finally:
            if fault:
                self.faults.append({"request": what, "after_call": len(self.calls), "error": fault})

    def _record(self, provenance: str, payload: dict, usage: dict | None = None) -> dict:
        self.calls.append({
            "n": len(self.calls) + 1, "provenance": provenance,
            "schema": payload["response_format"].get("json_schema", {}).get("name"),
            "messages": len(payload["messages"]),
            "messages_sha256": _sha(payload["messages"]), "payload_sha256": _sha(payload),
            "max_completion_tokens": payload.get("max_completion_tokens"), "usage": usage})
        return self.calls[-1]

    def _schema(self) -> dict:
        from migproto.agents.prompts import facts, roles
        return roles.plan_schema(
            facts.for_scenario(self.source.config["scenario"], roles.SEARCH_ROOTS).variants)

    def fingerprint(self) -> dict:
        if self._fingerprint is None:
            s = self.source
            self._fingerprint = {
                "reply_sha256": _sha(s.reply), "messages_sha256": _sha(s.messages),
                "transcript_sha256": s.transcript_sha256, "request_sha256": _sha(s.request),
                "schema_sha256": _sha(self._schema()), "code_sha256": code_sha256()}
        return self._fingerprint

    def _check_opening(self, payload: dict, counting: bool) -> None:
        if self.config is None:
            raise Refused("the review recorded no configuration before its first request")
        if self.approved is not None and self.approved != self.fingerprint():
            raise Refused("source, schema or code differs from the approved offline report")
        if changed := config_differences(self.source.config, self.config, self.arm):
            raise Refused(f"configuration differs from Phase 5: {changed}")
        c = self.source.config
        want = _chat(self.source)
        if counting:
            want["add_generation_prompt"] = True
        else:
            if not self.counted:
                raise Refused("the opening prompt was not counted")
            want.update(
                temperature=c["temperature"], top_p=c["top_p"],
                response_format={"type": "json_schema", "json_schema": self._schema()},
                max_completion_tokens=min(
                    c["max_completion_tokens"],
                    c["budget"]["max_total_tokens"] - self.source.usage["prompt_tokens"]))
            if c["reasoning_enabled"] and c["thinking_token_budget"] is not None:
                want["thinking_token_budget"] = c["thinking_token_budget"]
        if changed := sorted(k for k in want.keys() | payload.keys()
                             if want.get(k) != payload.get(k)):
            raise Refused(f"opening request differs from Phase 5: {changed}")

    def _count_opening(self, url: str, kwargs: dict):
        saved = self.source.usage["prompt_tokens"]
        if self.forward is not None:
            response = self._send("token count", url, kwargs)
            if response.status_code != 200:
                raise Refused(f"token count failed: HTTP {response.status_code}")
            if (count := _count(response)) != saved:
                raise Refused(f"opening prompt has {count} tokens, Phase 5 had {saved}")
        self.counted = True
        return _response({"count": saved})

    def _play(self):
        s = self.source
        self.calls.append({"n": 1, "provenance": "frozen", "schema": "migration_plan",
                           "messages": len(s.messages), "messages_sha256": _sha(s.messages),
                           "usage": s.usage})
        self.log.event("frozen_opening", provenance="replay", source_run=s.run, arm=self.arm,
                       reply_sha256=_sha(s.reply), usage=s.usage, historical_seconds=s.seconds,
                       msg="saved Phase 5 reply, not generated in this run")
        return _response({"usage": s.usage, "choices": [{"finish_reason": "stop", "message": {
            "content": s.reply, "reasoning_content": s.reasoning}}]})

    def _check_first_retry(self, payload: dict, counting: bool) -> None:
        """The saved draft must fail exactly as in Phase 5 and get this arm's kind of retry."""
        s, messages = self.source, payload["messages"]
        ok = s.error in messages[-1]["content"]
        if self.arm == "A":
            ok &= messages[:-1] == [*s.messages, {"role": "assistant", "content": s.reply}]
        else:
            ok &= [m["role"] for m in messages] == ["system", "user"] and messages != s.messages
        if not counting:
            name = payload["response_format"].get("json_schema", {}).get("name")
            ok &= name == ("migration_plan" if self.arm == "A" else "solo_sql_repair")
        if not ok:
            raise Refused("the request after the opening is not the expected first retry")

    def report(self) -> dict:
        s, now = self.source, self.config or {}
        live = [c for c in self.calls if c["provenance"] == "live"]
        return {
            "arm": self.arm, "source_run": s.run, "source_reply": 0,
            "run": self.log.run_id if self.log else None, "refused": self.refused,
            "fingerprint": self.fingerprint(), "calls": self.calls, "faults": self.faults,
            "frozen_tokens_charged": sum(c["usage"]["total_tokens"] for c in self.calls
                                         if c["provenance"] == "frozen"),
            # Unknown when any call has no usage: a partial sum would look like a saving.
            "live_tokens": (sum(c["usage"]["total_tokens"] for c in live) if all(
                (c["usage"] or {}).get("total_tokens") for c in live) else None),
            "live_calls_without_usage": sum(not c["usage"] for c in live),
            "historical_opening_seconds": s.seconds,   # not part of this review's wall time
            "opening_prompt_count": ("checked" if self.forward and self.counted else
                                     "not checked against a server"),
            "machine": {k: {"phase5": s.config.get(k), "now": now.get(k)} for k in MACHINE}}


def phase5_drift() -> dict:
    """Files behind the prompt, schema and validation that changed since Phase 5."""
    saved = json.loads((RUNS / "arc-batch-20261227-003839" / "source-hashes.json").read_text())
    return {"changed_files": [then for then, now in PROMPT_FILES.items()
                              if saved.get(then) != _sha((ROOT / now).read_bytes())],
            "schema": "Phase 5 transcripts do not record the response schema, so equality is "
                      "unproven. Review the changed files before approving."}


def check_endpoint(url: str) -> str:
    u = urlparse(url)
    if (u.scheme != "http" or u.hostname != "127.0.0.1" or not u.port or u.username or u.password
            or u.path.rstrip("/") != "/v1" or u.query or u.fragment):
        raise Refused("the endpoint must be http://127.0.0.1:PORT/v1 (the cluster tunnel)")
    return f"http://127.0.0.1:{u.port}/v1"


def cell_env(n: int, serving: dict, base_url: str) -> dict:
    """All project settings of cell n: its arm's switch, and its own ports, lock and Redis database."""
    return {**COMMON, **serving, "MIGPROTO_LLM_BASE_URL": base_url,
            "MIGPROTO_SOLO_SQL_RETRY": str(int(CELLS[n - 1][0] == "B")),
            "MIGPROTO_PORT_OLD": str(8001 + 10 * n), "MIGPROTO_PORT_NEW": str(8002 + 10 * n),
            "MIGPROTO_LOCK_PATH": str(RUNS / f".migproto-execution-w{n}.lock"),
            "MIGPROTO_CACHE_URL": f"redis://127.0.0.1:56379/{n}"}


def use_env(env: dict) -> None:
    """The runner reads its settings at import, so this must come first."""
    if "migproto" in sys.modules:
        raise Refused("each cell needs its own process")
    for k in list(os.environ):
        if (k.startswith(("MIGPROTO_", "LANGFUSE_")) or k == "UV_PROJECT_ENVIRONMENT"
                or k.lower().endswith("_proxy")):
            del os.environ[k]
    os.environ.update(env)


def phase5_serving(source: Source) -> dict:
    """The serving.env values behind the saved configuration."""
    values = {env: source.config.get(k) for k, env in SERVING.items()}
    return {k: str(v).lower() if isinstance(v, bool) else str(v)
            for k, v in values.items() if v is not None}


def read_serving(serving_dir: Path, source: Source) -> tuple[dict, str]:
    """(serving settings, key), refused unless the deployment is the Phase 5 one.

    Messages name settings and never show values, because flags can carry a key."""
    lines = (line.split("=", 1) for line in (serving_dir / "serving.env").read_text().splitlines()
             if "=" in line)
    serving = {k: v for k, v in lines if k in SERVING.values()}
    want, machine = phase5_serving(source), {SERVING[k] for k in MACHINE}
    if changed := sorted(k for k in want.keys() | serving.keys()
                         if k not in machine and want.get(k) != serving.get(k)):
        raise Refused(f"serving.env differs from Phase 5 in {changed} (the flags include the "
                      "server's own --port)")
    if missing := [SERVING[k] for k in ("hardware", "driver") if not serving.get(SERVING[k])]:
        raise Refused(f"serving.env does not record {missing}")
    key = (serving_dir / "endpoint.key").read_text().strip()
    if not re.fullmatch(r"[A-Za-z0-9._~+/=-]+", key):   # requests would quote a bad key in its error
        raise Refused("endpoint.key is empty or not a plain token")
    return serving, key


def check_batch(n: int, now: dict) -> None:
    """Cells start once, in the fixed order, and all share one setup. `now` holds SHARED."""
    from migproto.core import lock
    names = {m: cell_name(m) for m in range(1, len(CELLS) + 1)}
    used = [m for m in names if (RUNS / "phase9-live" / names[m]).exists()]
    if n in used:
        raise Refused(f"{names[n]} was already used and cannot start again")
    if used != list(range(1, n)):
        raise Refused(f"cells must start in order; used so far: {[names[m] for m in used]}")
    for m in used:
        before = shared(json.loads((RUNS / "phase9-live" / names[m] / "replay.json").read_text()))
        if changed := [k for k in SHARED if before[k] != now[k]]:
            raise Refused(f"{changed} changed since {names[m]} was launched")
    # The lock decides, not its owner record, which outlives a crash. A probe error refuses the cell.
    running = sum(lock.is_locked(Path(cell_env(m, {}, "")["MIGPROTO_LOCK_PATH"]))
                  for m in names if m != n)
    if running >= now["concurrency"]:
        raise Refused(f"{running} reviews are running; the configured limit is {now['concurrency']}")


def check_machine(env: dict) -> None:
    """Read-only: the app ports are free, the cache answers and the seed database exists."""
    import psycopg
    from migproto.databases.postgresql import db
    for name in ("MIGPROTO_PORT_OLD", "MIGPROTO_PORT_NEW"):
        try:
            socket.create_connection(("127.0.0.1", int(env[name])), CHECK_TIMEOUT).close()
        except ConnectionRefusedError:
            continue
        raise Refused(f"app port {env[name]} is in use")
    cache = urlparse(env["MIGPROTO_CACHE_URL"])
    with socket.create_connection((cache.hostname, cache.port), CHECK_TIMEOUT) as conn:
        conn.sendall(b"PING\r\n")
        if not conn.recv(16).startswith(b"+PONG"):
            raise Refused("the cache did not answer")
    try:
        with psycopg.connect(db.url("postgres"), autocommit=True, connect_timeout=CHECK_TIMEOUT,
                             options="-c default_transaction_read_only=on "
                                     f"-c statement_timeout={CHECK_TIMEOUT * 1000}") as conn:
            seed = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s",
                                (db.SEED_DB,)).fetchone()
    except psycopg.Error as exc:
        raise Refused(f"the database is not ready: {type(exc).__name__}") from None
    if seed is None:
        raise Refused(f"the seed database {db.SEED_DB} does not exist")


def check_server(source: Source, base_url: str, key: str) -> None:
    """The model is served and counts the saved opening as Phase 5 did. Generates nothing."""
    def ask(method, url: str, **kwargs):
        try:
            response = method(url, headers={"Authorization": f"Bearer {key}"},
                              timeout=CHECK_TIMEOUT, allow_redirects=False, **kwargs)
        except requests.RequestException as exc:
            raise Refused(f"the model server is not ready: {type(exc).__name__}") from None
        if response.status_code != 200:
            raise Refused(f"the model server answered HTTP {response.status_code}")
        return response

    model, listed = source.config["model"], ask(requests.get, f"{base_url}/models").json()["data"]
    served = next((m for m in listed if m.get("id") == model), None)
    if served is None:
        raise Refused(f"the server does not list {model}")
    length = re.search(r"--max-model-len (\d+)", source.config.get("serving_flags") or "")
    if length and served.get("max_model_len") not in (None, int(length[1])):
        raise Refused("the server's context length differs from Phase 5")
    count = _count(ask(requests.post, base_url.removesuffix("/v1") + "/tokenize",
                       json={**_chat(source), "add_generation_prompt": True}))
    if count != source.usage["prompt_tokens"]:
        raise Refused(f"the server counts {count} opening tokens, Phase 5 had "
                      f"{source.usage['prompt_tokens']}")


def _prepare(n: int, out: Path, source: Source) -> tuple[Path, Path]:
    arm, source_id = CELLS[n - 1]
    cell = out / cell_name(n)
    cell.mkdir(parents=True)   # fails if this cell was already started
    request = cell / "request.json"
    request.write_text(json.dumps(
        {**source.request, "request_id": f"phase9-{arm}-{source_id}"}, indent=2) + "\n")
    return cell, request


def _write_report(cell: Path, report: dict) -> None:
    (cell / "replay.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")


def _forbidden(*_args, **_kwargs):
    raise Refused("offline mode tried to use a service")


def offline_cell(n: int, out: Path) -> int:
    arm, source_id = CELLS[n - 1]
    source = approved_source(source_id)
    base_url = "http://phase9-offline.invalid/v1"
    use_env(cell_env(n, phase5_serving(source), base_url))
    from migproto import runner_api
    from migproto.agents import loop
    from migproto.core.runlog import RunLog

    cell, request = _prepare(n, out, source)
    replay = Replay(source, arm, base_url)
    log = RunLog("phase9-offline", root=cell)
    replay.attach(log)
    ok, reason = False, None
    with ExitStack() as stack:
        stack.enter_context(replay.installed())
        stack.enter_context(patch.object(socket.socket, "connect", _forbidden))
        stack.enter_context(patch.object(runner_api, "scenario_profile", lambda *_: source.profile))
        stack.enter_context(patch.object(runner_api, "dry_run", _forbidden))
        stack.enter_context(patch.object(runner_api, "execute_plan", _forbidden))
        try:
            result = loop.run(log, "llm", request=str(request), topology="solo")
            reason = f"the review ended before a retry: {result['reason']}"
        except OfflineStop:
            ok = True
        except Refused as exc:
            reason = str(exc)
    _write_report(cell, {
        "mode": "offline", "cell": cell.name, "ok": ok, "reason": reason, "reply_hash_pinned": source_id in PINS,
        "schema_profile": "saved Phase 5 profile, not measured", "phase5_drift": phase5_drift(),
        **replay.report()})
    print(f"{cell.name}: {'ok' if ok else 'FAILED: ' + str(reason)}")
    return 0 if ok else 1


def offline_all(out: Path) -> int:
    out.mkdir(parents=True)
    codes = [subprocess.run([sys.executable, __file__, "offline", "--out", str(out), "--n", str(n)],
                            cwd=ROOT).returncode for n in range(1, len(CELLS) + 1)]
    print(f"{codes.count(0)}/{len(CELLS)} cells ok, no model or service contacted")
    return int(any(codes))


def _precheck(n: int, endpoint: str, serving_dir: Path, approved_dir: Path, allocation: str,
              concurrency: int, held: ExitStack) -> tuple[Replay, dict]:
    """Everything that can refuse cell n before it is used. Keeps the cell's lock in `held`."""
    base_url = check_endpoint(endpoint)
    if not re.fullmatch(r"\d+(_\d+)?", allocation) or concurrency not in range(1, len(CELLS) + 1):
        raise Refused("--allocation must be the Slurm job ID and --concurrency 1 to 8")
    arm, source_id = CELLS[n - 1]
    source = approved_source(source_id)
    approved = json.loads((approved_dir / cell_name(n) / "replay.json").read_text())
    if (approved.get("mode") != "offline" or approved.get("ok") is not True
            or (approved.get("arm"), approved.get("source_run")) != (arm, source.run)):
        raise Refused("the offline report for this cell did not pass or is for another cell")
    serving, key = read_serving(serving_dir, source)
    env = cell_env(n, serving, base_url)
    use_env({**env, "MIGPROTO_LLM_API_KEY": key})
    from migproto.core import lock

    replay = Replay(source, arm, base_url, forward=requests.post, approved=approved["fingerprint"])
    if replay.fingerprint() != approved["fingerprint"]:
        raise Refused("source, schema or code differs from the approved offline report")
    launch = {"allocation_id": allocation, "concurrency": concurrency,
              "protocol_sha256": _sha(PROTOCOL.read_bytes()),
              "scorer_sha256": _sha(SCORER.read_bytes()), "serving_sha256": _sha(serving),
              "settings": env, "started_at": None, "finished_at": None}   # env has no key
    held.enter_context(lock.execution_lock("phase9-live"))
    check_batch(n, shared({"launch": launch, "fingerprint": replay.fingerprint()}))
    check_machine(env)
    check_server(source, base_url, key)
    return replay, launch


def live_cell(n: int, *args, check_only: bool = False) -> int:
    name = cell_name(n)
    with ExitStack() as held:
        try:
            replay, launch = _precheck(n, *args, held)
        except (Refused, RuntimeError, OSError, ValueError, KeyError, TypeError) as exc:
            detail = (str(exc) if isinstance(exc, (Refused, RuntimeError, OSError))
                      else type(exc).__name__)
            raise Refused(f"precheck of {name} failed, nothing was started: {detail}") from None
        print(f"PRECHECK OK: {name} is ready and has not been used", flush=True)
        return 0 if check_only else _run_live(n, replay, launch)


def _run_live(n: int, replay: Replay, launch: dict) -> int:
    from migproto import cli
    from migproto.agents import loop

    cell, request = _prepare(n, RUNS / "phase9-live", replay.source)
    code = None
    launch["started_at"] = _now()

    def save() -> None:
        _write_report(cell, {"mode": "live", "cell": cell.name, "exit_code": code,
                             "launch": launch, **replay.report()})

    save()   # a killed review keeps this record, without a finish time
    print(f"CELL USED: {cell.name} cannot be started again", flush=True)
    (cell / "source-hashes.json").write_text(json.dumps(source_hashes(), indent=2) + "\n")
    for frozen in (Path(__file__), PROTOCOL, SCORER):
        (cell / f"frozen-{frozen.name}").write_bytes(frozen.read_bytes())

    def review(log):
        replay.attach(log)
        return loop.run(log, "llm", request=str(request), topology="solo")

    try:
        with replay.installed():
            code = cli._run("agent-loop-llm", review)   # as `migproto agent-loop`: lock, log, summary
    finally:
        launch["finished_at"] = _now()
        save()
    return code


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="mode", required=True)
    cells = range(1, len(CELLS) + 1)
    off = sub.add_parser("offline", help="check the replay up to the first retry; no services")
    off.add_argument("--out", type=Path, required=True)
    off.add_argument("--n", type=int, choices=cells, help="one cell (default: all, one process each)")
    live = sub.add_parser("live", help="run one review through an existing loopback tunnel")
    live.add_argument("--n", type=int, choices=cells, required=True)
    live.add_argument("--endpoint", required=True)
    live.add_argument("--serving-dir", type=Path, required=True,
                      help="directory with serving.env and endpoint.key")
    live.add_argument("--approved", type=Path, required=True, help="reviewed `offline --out` directory")
    live.add_argument("--allocation", required=True, help="Slurm job ID of the model server")
    live.add_argument("--concurrency", type=int, required=True,
                      help="most reviews you run at once; the same for all eight cells")
    live.add_argument("--check-only", action="store_true",
                      help="run the precheck and stop; does not use the cell")
    a = p.parse_args(argv)
    try:
        if a.mode == "live":
            return live_cell(a.n, a.endpoint, a.serving_dir, a.approved, a.allocation,
                             a.concurrency, check_only=a.check_only)
        return offline_cell(a.n, a.out.resolve()) if a.n else offline_all(a.out.resolve())
    except Refused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError) as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
