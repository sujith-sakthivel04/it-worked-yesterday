# Gate 3

The browser follows a case from a locked choice through two measured reply lanes, the verdict, and its proof. The exchange-rate service is simulated. The local server uses actual FastAPI and SQLite checkpoint copies under Pydantic 1.10.27 and 2.14.4, with local stand-ins for Fly, Box, and Groq.

## Local PowerShell

```powershell
.\.venv-gate2\Scripts\python.exe -m gate3.local
```

Open [the local test page](http://127.0.0.1:8080) when the server is ready. The two existing Gate 2 virtual environments provide the pinned interpreters. `IWY_GATE3_PYTHON_V1` and `IWY_GATE3_PYTHON_V2` can point to equivalent local interpreters. The live service has a separate entry point and its deployment excludes the local stand-ins.

## Browser API

Create a case with JSON fields `day` (`monday` or `tuesday`), `choice`, `complaint`, and `typed` when the choice is `typed` (one JSON value) or `own` (one flat JSON object, up to 300 characters and eight fields). The response contains the case ID, lock code, queue place, and one-time cancellation secret. Confirm with `{"test":"settle_total"}`, and cancel with `{"secret":"<cancellation secret>"}`. Poll with the most recent event sequence as `since`. Proof and the lock reveal become available when the case ends.

To verify a reveal, serialize its four fields as JSON with keys sorted alphabetically, no indentation or separator whitespace, and non-ASCII characters escaped. The SHA-256 of those UTF-8 bytes equals the original lock code. The app stores the raw typed string so the check also commits to its spelling and whitespace.

The browser does not choose a verdict. Each result follows three independent runs on a clean checkpoint and a verified recording. Missing recordings produce unknown. The detached worker and scoped lifecycle use one probe at a time. An interrupted worker's successor deletes its probe and starts the case again once. A second interruption closes the case. An in-flight probe operation has a bounded timeout, so cancellation may wait for it to return.

The current tab keeps its active case and resumes from the saved events after a refresh or dropped connection. A Gate 3 recording plays its stored event gaps at 1× or 8×. A Gate 2 recording shows the finished result and its real duration. Live write requests must use the exact public HTTPS origin saved by setup.

## Live PowerShell commands for a later authorized run

```powershell
.\.venv-gate2\Scripts\python.exe -m gate3.run setup --ttl-hours 6 --cap-usd 0.30 --cases-per-day 4
.\.venv-gate2\Scripts\python.exe -m gate3.run status
.\.venv-gate2\Scripts\python.exe -m gate3.run open
.\.venv-gate2\Scripts\python.exe -m gate3.run close
.\.venv-gate2\Scripts\python.exe -m gate3.run export --case-id '<finished live case ID>'
.\.venv-gate2\Scripts\python.exe -m gate3.run ask-ai
.\.venv-gate2\Scripts\python.exe -m gate3.run teardown
```

Setup verifies the Gate 2 owner and the three complete case copies before retiring those Sprites. It seeds the recorded view from an archived Gate 2 live case when available. A subsequent export updates that view from a finished Gate 3 live case. The operator commands use the existing PowerShell credential and provision only the scoped worker credential through the private Gate 2 transfer path. The setup and evidence directories are ignored by Git.

Fly precreates the default `http` service and rejects deleting it. Setup replaces it with the versioned PUT endpoint. `open` and `close` use separate URL-settings updates with `public` and `sprite`. [Replace a service](https://docs.fly.io/sprites/api/2026-12-01/services/create-or-replace-a-service) · [Sprite URL access](https://docs.fly.io/sprites/concepts/services)

## Looking ahead and remembering

When today's copy passes, the worker keeps that verdict and tries three possible replies on today's copy. Replies that fail are tried on the oldest copy. If the oldest copy accepts one, a binary search finds the first copy that does not. A failure or time limit while looking ahead leaves the verdict as it was and makes no claim about later replies.

A proven adapter is saved in the Box folder under a name made from the failure and the changed field types. It contains no reply values. A later case with the same shape downloads it, checks the code against the same rules, and tests it as its first attempt. A missing, damaged or failing note falls back to the AI.

`terminal` events carry the steps shown on the page. They name the temporary computer and the reply's hash, and leave out the reply, file paths and checkpoint names. Looking ahead, remembering a fix and the `terminal` steps each ran on Fly on 30 December.

## Putting a fix in and taking it out

`POST /api/cases/<id>/apply` queues one more computer for a finished case with a proven fix. Only the visitor who ran the case can do this, up to three times. The worker forks today's copy, runs the failing reply, writes the one change, and runs both replies again. The visitor then has 45 seconds, or 15 while someone else waits, to send `{"secret": "...", "choice": "undo"}` or `"keep"` to `/decide`. Undo restarts the fork, which returns it to its saved copy, and compares a hash of every app and library file with the one taken before the change. Keep, or no answer, leaves the fix in and tests three possible replies on the new version. The fork is deleted at the end, and the shared demo app never changes. Each use reserves $0.025495 and does not use up a case.

A renamed field is repaired only when its value moved unchanged to exactly one new name. The adapter may write only the renamed fields and the reference, and the checks try a second made-up rate so a copied constant cannot pass.

Approve with undo, approve with keep, the guard and a renamed field in a visitor's own reply each ran on Fly on 31 December.

## Breaking it on purpose

```powershell
.\.venv-gate2\Scripts\python.exe -m gate3.tough
```

This breaks each outside call once, for good, and by killing the worker there, then sends a crowd and random requests at the web server. It writes `gate3/tough.json`, which `gate3.measured` copies onto the page. It uses stand-in computers, so it costs nothing.

## Estimated spend and latency

Judging runs 4–7 January. Setup accepts a lifetime of 1–240 hours, a cumulative estimate cap up to $5.00, and 1–40 cases per UTC day. The defaults are six hours, $0.30, and four cases per day. The reservation ledger carries spend estimates across setup attempts. A six-hour deployment with the default cap and no prior spend can reserve three cases at $0.034492 each after reserving $0.066 for setup, $0.087126 for idle time, and $0.015 for cleanup. A four-day deployment uses 96 hours and an idle allowance of $1.394016. Setup refuses to create anything when the remaining cap cannot cover one case.

The idle estimate reserves both persistent 20 GB disks at $0.000027 per GB-hour for every hour, plus 5% of the two-Sprite full awake compute and hot storage rate. Using the project rates, that is $0.001080 + 0.05 × $0.268820 = $0.014521 per hour. Case reservations cover case activity separately. The ledger charges the full idle allowance when settling a deployment, including one ended early. The provider spend limits on the persistent Sprites bound sustained incidental traffic under the allocated allowances. This is a planning estimate, and traffic above the idle assumption can exhaust a Sprite's provider limit sooner.

Before creating the patient, setup checks the requested lifetime using a read-only temporary grant, then revokes it. The final child grant has a 24-probe allowance for each whole case the remaining cap can fit. Status reads and caches queue counters only while the controller is running. When it is asleep, status reports the last saved numbers and the UTC access end without waking it.

SQLite resets the daily limit in UTC, retains the total budget across days, and refunds cases that close before starting. Test selection has a separate limit of 40 requests per UTC day. Failed probe cleanup backs off and stops admissions after five failures. Operator cleanup remains available. A probe denied for credit or plan limits leaves the verdict unverified and offers the recorded case.

`ask-ai` runs the difference-only comparison through the controller connector. It asks once per case in `eval/cases.json`, waits between questions, asks again only when Groq reports its rate limit, and does not create probes. It takes about five minutes. The synthetic offline evaluation is available with `python -m eval.run`.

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

The start page reads `gate3/measured.json`. Rebuild it after a new evaluation run, or a test will report that the numbers no longer match. The live record is typed by hand in `gate3/measured.py`.

```powershell
.\.venv-gate2\Scripts\python.exe -m gate3.measured
```

## Recordings on the live page

Copy finished exports to `recorded-monday.json`, `recorded-early-warning.json` and `recorded-tuesday.json` in `.gate3-evidence`. Setup checks each one before it spends anything, then puts them on the page so a visitor can pick one. A later export replaces them on the page. Without these files, setup uses the archived Gate 2 case.

## Recorded backup

Export a finished Gate 3 live case first, then build the backup folder.

```powershell
python -m gate3.static --out backup --recording .gate3-evidence/recorded.json
```

Repeat `--recording` for up to four distinct exports. The builder verifies the choice lock and rejects files that would change under the privacy scrub. Use `--live-url` with an HTTPS address to add a link. Upload the contents of the output directory together. The same files also work under a subfolder.

The static page uses a meta Content Security Policy for its local assets, data, and disabled form actions. Browsers only accept frame-ancestor restrictions in an HTTP header. A static host can set `frame-ancestors 'none'` in its Content Security Policy header to retain the live page's embedding restriction.

[Synthetic evaluation results](../eval/RESULTS.md) · [Gate 3 operator guide](README.md)
