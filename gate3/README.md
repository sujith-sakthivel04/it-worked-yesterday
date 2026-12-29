# Gate 3

The browser follows a case from a locked choice through two measured reply lanes, the verdict, and its proof. The exchange-rate service is simulated. The local server uses actual FastAPI and SQLite checkpoint copies under Pydantic 1.10.27 and 2.14.4, with local stand-ins for Fly, Box, and Groq.

## Local PowerShell

```powershell
.\.venv-gate2\Scripts\python.exe -m gate3.local
```

Open [the local test page](http://127.0.0.1:8080) when the server is ready. The two existing Gate 2 virtual environments provide the pinned interpreters. `IWY_GATE3_PYTHON_V1` and `IWY_GATE3_PYTHON_V2` can point to equivalent local interpreters. The live service has a separate entry point and its deployment excludes the local stand-ins.

## Browser API

Create a case with JSON fields `day` (`monday` or `tuesday`), `choice`, `complaint`, and `typed` when the choice is `typed`. The response contains the case ID, lock code, queue place, and one-time cancellation secret. Confirm with `{"test":"settle_total"}`, and cancel with `{"secret":"<cancellation secret>"}`. Poll with the most recent event sequence as `since`. Proof and the lock reveal become available when the case ends.

To verify a reveal, serialize its four fields as JSON with keys sorted alphabetically, no indentation or separator whitespace, and non-ASCII characters escaped. The SHA-256 of those UTF-8 bytes equals the original lock code. The app stores the raw typed string so the check also commits to its spelling and whitespace.

The browser does not choose a verdict. Each result follows three independent runs on a clean checkpoint and a verified recording. Missing recordings produce unknown. The detached worker and scoped lifecycle use one probe at a time. An interrupted worker's successor cleans up its probe before closing the interrupted case and admitting the next one. An in-flight probe operation has a bounded timeout, so cancellation may wait for it to return.

The current tab keeps its active case and resumes from the saved events after a refresh or dropped connection. A Gate 3 recording plays its stored event gaps at 1× or 8×. A Gate 2 recording shows the finished result and its real duration. Live write requests must use the exact public HTTPS origin saved by setup.

## Live PowerShell commands for a later authorized run

```powershell
.\.venv-gate2\Scripts\python.exe -m gate3.run setup --ttl-hours 6
.\.venv-gate2\Scripts\python.exe -m gate3.run status
.\.venv-gate2\Scripts\python.exe -m gate3.run open
.\.venv-gate2\Scripts\python.exe -m gate3.run close
.\.venv-gate2\Scripts\python.exe -m gate3.run export --case-id '<finished live case ID>'
.\.venv-gate2\Scripts\python.exe -m gate3.run teardown
```

Setup verifies the Gate 2 owner and the three complete case copies before retiring those Sprites. It seeds the recorded view from an archived Gate 2 live case when available. A subsequent export updates that view from a finished Gate 3 live case. The operator commands use the existing PowerShell credential and provision only the scoped worker credential through the private Gate 2 transfer path. The setup and evidence directories are ignored by Git.

Fly precreates the default `http` service and rejects deleting it. Setup replaces it with the versioned PUT endpoint. `open` and `close` use separate URL-settings updates with `public` and `sprite`. [Replace a service](https://docs.fly.io/sprites/api/2026-12-01/services/create-or-replace-a-service) · [Sprite URL access](https://docs.fly.io/sprites/concepts/services)

## Estimated spend and latency

An unused budget allows four case reservations at $0.034492 each. Setup, controller idle, and cleanup allowances bring the initial planned ceiling to $0.298968. A later setup uses what remains in the same spend ledger. SQLite counts reservations in UTC and refunds cases that close before starting. Test selection has a separate limit of 40 requests per UTC day. Failed probe cleanup backs off and stops admissions after five failures. Operator cleanup remains available.

Setup imports and constructs the service under the normal exec user before replacing HTTP. Fly documents the default image user for commands. Its service API does not explicitly guarantee the same effective UID, so startup writes a private UID and error code. Failed startup saves only those fields to the evidence folder before teardown. [Sprite creation](https://docs.fly.io/sprites/api/2026-12-01/sprites/create-a-sprite) · [Service process options](https://docs.fly.io/sprites/api/2026-12-01/services/create-or-replace-a-service)

The estimates below cover the path to the verdict. They include measured Gate 1 platform operation averages, the Gate 2 fresh-process assumption, and a 20% time margin. Repairs and model retries add time. Gate 2's three successful live cases took 101, 114, and 106 seconds end to end.

| Scenario | Estimated live verdict time | Estimated spend to verdict |
|---|---:|---:|
| Missing recording | 4 seconds | $0.012300 |
| Cannot reproduce | 32 seconds | $0.014400 |
| Your change, unchanged reply | 126 seconds | $0.021447 |
| Both together, or your change with a number reply | 194 seconds | $0.026545 |
| Outside change or either one | 231 seconds | $0.029319 |

## Opt-in real matrix

```powershell
$env:IWY_GATE3_REAL = '1'
.\.venv-gate2\Scripts\python.exe -m pytest -q -s gate3/test_real.py
Remove-Item Env:IWY_GATE3_REAL
```

The browser tests use the installed Chromium browser and Node's built-in APIs. Six verdict fixtures come from this real local matrix. The finished recording fixture comes from the qualified Gate 2 live case. Queue, connection, validation, cancellation, and availability faults are injected by the loopback test server.

```powershell
node --test gate3/test_page.mjs
```
