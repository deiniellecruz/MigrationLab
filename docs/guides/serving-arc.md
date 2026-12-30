# Serving Qwen3.8-27B on a Slurm cluster

The model runs on a cluster GPU node. The runner, Saleor, Postgres and all results stay on the
runner machine, which reaches the model through an SSH tunnel. No Brev instance is involved.

## Rules this setup follows

- Nothing runs on the login node except Slurm commands and SSH forwarding.
- Use `sbatch` (since 2026-12-25; `salloc` before that), and release the node when done.
- Large files go in one BeeGFS folder, `/mnt/beegfs/$USER/migrationlab`. BeeGFS is shared and
  not backed up, so only re-downloadable files belong there. Logs go in `~/migrationlab-logs`.
- vLLM listens on `127.0.0.1` and needs a key, because other users could share the node.

## Contents of the BeeGFS folder

| Folder | What |
|---|---|
| `models/Qwen3.8-27B-FP8` | Weights, 30.9 GB, revision `c3a462cc3d38cf351f3b26cbd763469eeb74ef81` |
| `python`, `venv`, `bin` | Self-contained Python 3.12, vLLM 0.27.1, `uv` |
| `cache`, `tmp` | Download and compile caches |

The Python is self-contained because cluster nodes do not all have the same system Python.

## Start a session

1. Connect the cluster VPN.
2. Copy `scripts/arc/serve_qwen.sh` and `scripts/arc/serve_qwen.sbatch` to `~/migrationlab-logs/`
   on the cluster.
3. Submit the server from the login node, in the home folder:

   ```bash
   sbatch migrationlab-logs/serve_qwen.sbatch
   squeue -u $USER -o "%i %T %l %L %N"   # state, time limit, time left, node
   ```

   The job keeps running if the VPN drops. It ends with `scancel <id>` (do this as soon as the
   reviews are done), at its time limit of 8 hours, or after 45 minutes without a request. The
   partition allows up to 8 days: for longer work, pass for example `sbatch --time=24:00:00`.
   Check the limit you were given: the cluster has replaced a requested limit before (2026-12-24).
   The log is `~/migrationlab-logs/serve-<id>.out`.
4. Copy `serving.env` and `endpoint.key` from `~/migrationlab-logs/` to a private folder on the
   runner machine. Never commit the key.
5. Run reviews with `scripts/arc/run_batch.py` (see its `--help`).

## The thinking limit (found 2026-12-25)

Until this date the server closed the thinking with a sentence ("I have to give the answer based on
the thinking so far." plus `</think>` and a blank line). In vLLM 0.27.1 that breaks in two ways:

- The limit ends the thinking only when the **whole** text was produced. Draft tokens (MTP) garble a
  word of it, and then there is no limit any more. One call ran to 53,869 tokens and returned nothing.
- Our JSON grammar starts at `</think>` and refuses the blank line after it: HTTP 500.

Now it closes with `</think>` alone, one token. Test with real prompts of the merge-duplicates case,
limit 1,024 tokens:

| Closing text | Draft tokens | Requests | Limit held and JSON came back |
|---|---|---|---|
| Sentence | off | 12 | 0 (12 times HTTP 500) |
| `</think>` | on | 24 | 24 |
| `</think>` | off | 24 | 24 |

With the sentence and draft tokens on, a test of 12 requests did not finish within 110 s. In the
earlier rename trial 5 of 30 first-round calls missed the limit. That trial and the move-columns
trial used the sentence, so their minutes and tokens include such calls.

## Remove everything

Stop the job first, then run this from a compute node, not the login node:

```bash
rm -rf /mnt/beegfs/$USER/migrationlab
```
