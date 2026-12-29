# Gate 2 · Upgrade day

Stage A is the offline verification stage. Run the live commands below only after the Gate 2 review and approval.

Trip Kitty is a FastAPI 0.119.1 app with SQLite expenses, a settlement route and screen, CSV export, and today's poster. The same app and original rate reader run with Pydantic 1.10.27 and 2.14.4. Setup prepares five saved snapshots and today. The dependency changes at snapshot 3. Today's snapshot adds the poster and an exact 2,713-paise expense. The prepared synthetic service sends its number reply only for today.

Host setup checks for Python 3.12 or newer on the controller, creates directories through exec, and installs each staged upload as the exec user. It checks file ownership, permissions, and SHA-256. It creates a three-hour child from the PowerShell token, restricts it to `iwy-lab-`, and transfers it as a private file-write body. The final token file has mode 0600 in an exec-owned directory with mode 0700. If setup cannot verify deletion of the staging copy, it stops and revokes the child. The setup journal contains the revocation ID. The child has an 80-create ceiling for the four intended cases, extra repair attempts, and interruptions. Fly resolves exact Sprite scope entries at mint time, so future probes need the wildcard actions under the lab prefix. The runner checks every probe's ownership and network policy, verifies connector isolation, and uses a single probe at a time. The controller is never checkpointed. The patient sleeps during the case. [Fly scoped tokens](https://docs.fly.io/sprites/sprites-2/scoped-tokens) · [Fly file ownership](https://docs.fly.io/sprites/sprites-2/sdks#work-with-files-that-root-owns)

The controller saves state and progress in SQLite. It verifies the six Box recordings against their hashes, runs the corrected logic, and uploads the terminal case file to Box. A fresh fork supplies the first clean result. Later results on that fork get a cold reset. Each result launches three independent processes with their own SQLite copies. Fingerprints cover app files, installed packages, and the original database. The controller checks each 15-line adapter proposal before execution and runs it only on a probe. All seven proof checks are required before the case qualifies.

## Offline checks

```powershell
.\.venv-gate2\Scripts\python.exe -m pytest -q
.\.venv-gate2-v1\Scripts\python.exe -m pytest -q
$env:IWY_GATE2_REAL = '1'
.\.venv-gate2\Scripts\python.exe -m pytest -q -s gate2/test_real.py
Remove-Item Env:IWY_GATE2_REAL
```

The opt-in test runs the entire case using real FastAPI requests and both pinned interpreters. Fly, Box, and Groq are offline substitutes in that test. The fake Fly cases use the control-plane event shapes and verify six forks, five cold resets, and 39 subprocess observations for a successful first proposal.

## PowerShell commands for Stage B

Run from the project root in the same PowerShell process that has `SPRITES_TOKEN`. The default Box folder is the root of the separate demo account. The parent token needs permission to mint a child for three hours. [Fly mint-token API](https://docs.fly.io/sprites/api/2026-12-01/tokens/mint-a-token)

```powershell
.\.venv-gate2\Scripts\python.exe -m gate2.run setup
.\.venv-gate2\Scripts\python.exe -m gate2.run case --confirm-test settle_total --complaint "Settle-up worked before, now it crashes. Please check how much Asha and Dev owe."
.\.venv-gate2\Scripts\python.exe -m gate2.run three --confirm-test settle_total --complaint "Settle-up worked before, now it crashes. Please check how much Asha and Dev owe."
.\.venv-gate2\Scripts\python.exe -m gate2.run teardown
```

The controller starts a single detached worker with a ten-minute keep-awake hold and releases it before publishing the summary. The host polls with short exec calls, retries a lost poll, and displays durable progress. To reconnect within the active reservation, repeat the case command. The host selects the existing case ID. Setup, case, and teardown diagnostics go to `.gate2-evidence/steps.jsonl`. Before deleting the controller, teardown tries to export each available case record and its events to `.gate2-evidence/case-<id>.json`. Teardown may be retried after a failed attempt or when the budget is exhausted. After three correct cases in a row, teardown keeps the controller and patient stopped, removes the private token file and revokes the child. [Fly keep-awake holds](https://docs.fly.io/sprites/sprites-2/troubleshooting#background-work-stops-or-pauses-when-the-sprite-goes-idle)

## Projection and budget

The first-proposal estimate is **3:19 to classify** and **3:54 to finish**. It uses the verified Gate 1 run `f927940befca` for platform operation means, allows 0.85 seconds per fresh process and 0.5 seconds per fingerprint pair, and adds 20% time margin. Model retries can take longer. Gate 2 reservations and outcomes are separate from Gate 1. The bounded plan for setup, a first case, three repeat cases, and teardown reserves an estimated **$0.221446** under the approved **$0.30**. These are estimates based on Fly list prices and timed operations. Live billing and timings remain for Stage B. [Fly pricing](https://fly.io/pricing/) · [Fly spend limits](https://docs.fly.io/sprites/sprites-2/spend-limits)
