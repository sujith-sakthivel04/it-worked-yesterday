# Gate 1 feasibility harness

This harness uses the supplied corrected `core_logic.py` and `reference_fix.py`. The exchange-rate replies, trip expenses and poster are synthetic fixtures. The live mode uses Fly.io Sprites 2 and retrieves replay recordings from Box through the connector gateway.

## Local verification

Use two Python 3.12 environments with `pytest` and the respective `pydantic` pins. From the project root, the Windows commands are:

```powershell
.\.venv-gate1\Scripts\python.exe -m pytest -q
.\.venv-gate1-v1\Scripts\python.exe -m pytest -q
.\.venv-gate1\Scripts\python.exe -m gate1.check_local --v1 .\.venv-gate1-v1\Scripts\python.exe --v2 .\.venv-gate1\Scripts\python.exe
```

All 89 supplied tests and 47 harness tests passed on each Pydantic version using CPython 3.12.5 and pytest 9.2.0. The local smoke run took 36.97 seconds for both histories and the repair checks. Each matrix used three independent local guest processes per result. Both produced `P/P/P/F` and `both_together`. The fake Fly API also completed all four scheduled live cases and matched the projected operation counts. Checkpoint positions below are one-based.

| Local history | Latest joint pass | Last compatible with today's reply | Became fragile | Failure began |
|---|---:|---:|---:|---:|
| Upgrade first | 1 | 2 | 3 | 4 |
| Service response first | 3 | 3 | 4 | 4 |

The local smoke also verifies the exact balances, rejects 12 invalid reference values per history, preserves leading zeros and zero, checks the poster and exact expense, and confirms that removing the repair brings the original failure back. It exercises hash-mismatch handling and an error delivered in a successful HTTP stream.

## Account and budget

- Run from the PowerShell window that already has `SPRITES_TOKEN`. The runner reads it from that process for Sprites API authentication. The token needs authorization to create, fork, configure spend limits and network policies, execute commands and delete the run's Sprites.
- The account owner confirmed the Fly Free plan and $1.00 in existing credit. The approved Gate 1 budget is **$0.25 total**. Every run reserves an estimate in `.gate1-evidence` before resource creation. The estimate uses published rates at full resource limits, allows for 2,000 storage requests for the connector check or 5,000 for the full run, and includes a $0.001 model allowance. After verified cleanup, the journal uses observed Sprite lifetimes, including time spent stopped, and retains Fly's own spend estimate if it is higher. An unresolved reservation blocks new runs. Remaining account credit is checked through Fly Billing. Per-Sprite Fly limits are set separately and checked by Fly about every five minutes. [Fly Free plan](https://docs.fly.io/about/free-plan) · [Fly pricing](https://fly.io/pricing/) · [Fly storage request rates](https://www.fly.io/blog/a-penny-for-your-bots/) · [Groq model pricing](https://console.groq.com/docs/model/openai/gpt-oss-20b)
- Box OAuth and the Groq Custom API connector are configured for the `iwy-controller` prefix. Controllers use `iwy-controller-` and probes use `iwy-g1-probe-`. The harness confirms deny-all egress for every probe and checks connector isolation on the first probe. The Box root of the separate demo account is the default destination. [Fly connector discovery](https://docs.fly.io/sprites/sprites-2/connectors) · [Fly connector catalogue](https://fly.io/sprites/ecosystem/)

## Connector verification

The `connectors` mode gives one controller a ten-minute window including cleanup. The controller discovers the configured Groq connector through `sprite-env`, uses `/models` relative to its configured `/openai/v1` base, and sends one bounded completion after confirming `openai/gpt-oss-20b` is listed. It also uploads one reply to Box, clears the local copy, downloads it through the Box connector, and checks the archive and body hashes. No checkpoints or probes are involved. The printed result identifies the run and records connector timings, estimated spend and cleanup status. [Fly Custom API connectors](https://docs.fly.io/sprites/api/2026-12-01/connectors/create-a-custom-api-connector) · [Groq API reference](https://console.groq.com/docs/api-reference) · [Groq reasoning](https://console.groq.com/docs/reasoning)

The controller receives fixture files as raw bytes through Fly's deprecated `fs/write` endpoint. If Fly refuses that endpoint, the same run sends base64 chunks of up to 2,000 characters and moves each decoded temporary file into place. Every file must match its local SHA-256 before the controller runs the fixture. The journal names each exec step, and the runner checks argument counts and lengths before sending the request. [Fly file write API](https://docs.fly.io/sprites/api/2026-12-01/filesystem/write-a-file) · [Fly exec API](https://docs.fly.io/sprites/api/2026-12-01/exec/run-a-command)

```powershell
.\.venv-gate1\Scripts\python.exe -m gate1.run connectors --model 'groq:openai/gpt-oss-20b' --spend-limit-cents 3
```

## Full feasibility and evidence

Full feasibility uses six checkpoints. The two four-checkpoint histories share their baseline and earlier outage. The controller runs `sync` before each checkpoint. It restores the shared outage checkpoint before recording the second order and verifies that the first branch's checkpoint IDs remain listed. The upgrade-first order runs three rounds and the service-first order runs one. Each comparison uses three fresh trials, grouped by app snapshot within each round. The own-reply trials must verify all six checkpoints. Any Box or model failure stops the full run and starts cleanup. [Sprites 2 API](https://docs.fly.io/sprites/api/2026-12-01) · [Forking and templates](https://docs.fly.io/sprites/concepts/checkpoints)

The pilot runs after the first checkpoint. It changes the probe's package, file and SQLite state, verifies that a reset restores the checkpoint, then independently verifies a controller restore. If a cold reset fails, the plan allows a real delete and re-fork and records the method. The standard workload uses 17 forks, 86 cold stop/start resets, 100 individual trials and two repair checks. Each first trial on a fork starts on its clean cold boot. The runner projects the remaining work from pilot timings and stops if it exceeds the time or budget. Each fork requires verified ownership, deny-all egress, its spend limit, and Fly configuration of at most 2 CPUs, 2 GiB of memory and 20 GiB of disk. The first probe also records its guest resources and checks connector isolation. The controller waits for `running` after applying or removing the network policy. [Ephemeral disks](https://docs.fly.io/sprites/sprites-2/disks) · [Egress policies](https://docs.fly.io/sprites/sprites-2/egress-policies)

The settled estimate after connector run `fb7e1a02282b` is $0.035011. A 42-minute run reserves an estimated $0.214930, for $0.249941 cumulatively. The live run sets an 8-cent per-Sprite limit and checks the cumulative estimate before creating anything. Progress reports the current step, elapsed time, estimated spend and projected finish once the pilot finishes.

The evidence journal is `.gate1-evidence/<run-id>.jsonl`. Normal exit and handled interruptions clean up controllers and probes. After a hard interruption, wait for the original process to exit and run `python -m gate1.run cleanup --run-id <run-id>` using the same authorized organization. Cleanup checks the journaled name and ownership label, and checks the Sprite ID when the create was confirmed. Box demo recordings remain as evidence.

## Current gate status

**Connector verification passed. Full Gate 1 is pending.** Run `fb7e1a02282b` confirmed Groq selected `settle_total`, the Box download matched its recorded hashes, and cleanup completed. The full fork, reset and counterfactual run still requires live verification.
