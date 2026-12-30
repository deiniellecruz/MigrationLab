# Quickstart with prepared Saleor plans

One script sets everything up and runs two prepared plans on real Saleor servers and Postgres. No model is used. It downloads about 350 MB and uses about 3 GB of disk. To look at recorded runs without installing Docker, use the [replay](../../README.md#try-it-without-a-gpu).

## Run it

You need Linux, Docker with Compose, `git`, `uv`, `libmagic`, a C compiler, and free ports 55432, 56379, 8001 and 8002. On Debian or Ubuntu, `sudo apt install build-essential libmagic1` covers the last two. From the repository root:

```bash
bash scripts/quickstart.sh
```

It takes no arguments and stops at the first failure:

| Step | Command | Effect |
|---|---|---|
| 1 | `uv sync --locked` | Installs this project's environment in `.venv` |
| 2 | `migproto setup` | Starts Postgres and Valkey from [docker-compose.yml](../../docker-compose.yml), then fetches Saleor and builds its versions and environment in `vendor/` |
| 3 | Read-only seed check | Stops if a different or incomplete `migproto_seed` database exists |
| 4 | `migproto baseline --skip-pytest` | Creates the standard test data, or reuses it, and checks the old app |
| 5 | `migproto agent-loop --proposals scripted` | Runs [plan_v1](../../research/scenarios/proposals/scripted/plan_v1.json), then the revised [plan_v2](../../research/scenarios/proposals/scripted/plan_v2.json) |

The sample is the default `rename-note` scenario: Saleor's `account_user.note` becomes `customer_note`. The first plan should **fail**, because old-app writes after the backfill never reach the new column. The second should **pass**. The script exits 0 only if the loop ends in a pass.

The first run needs the network for Python packages, two container images and the public Saleor source.

## What it changes

- **Results:** each command adds a new directory under `runs/`. Existing ones are not changed.
- **Seed database:** a matching seed is reused. A different one, such as an Olist seed, is never replaced. The script stops and prints the command that would replace it.
- **Vendor:** an existing Saleor clone and worktrees are reused. Saleor's environment is synced to its lock file.
- **Credentials:** API keys, tokens, model and tracing settings, and every `MIGPROTO_*` variable are removed for the child commands, and `.env` is not read. Proxy and `DOCKER_*` settings are kept, and Docker and Git can still use their own configuration files. Saleor's `admin` and `saleor` logins are local defaults.
- **Afterward:** Postgres and Valkey keep running. `docker compose stop` stops them. Postgres data is in memory, so stopping it discards **every** database there, including the seed.

Do not run it during an experiment. The services, seed and app ports are shared between checkouts, and the lock covers only one checkout. A process with its own `MIGPROTO_LOCK_PATH` is not blocked either.

## What a pass means

The scripted plans passed this project's own checks for this data, these versions and this sequence of requests. The checks were written here and are not Saleor's tests, which this script does not run. A pass says nothing about model quality, production safety, concurrency or other migrations.
