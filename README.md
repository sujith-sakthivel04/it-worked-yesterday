# It Worked Yesterday

**Don't roll back your day. Replay it.**

Two small changes can break an app together, even when each one is fine alone. It Worked Yesterday is a personal agent that reopens earlier copies of a project on Fly.io Sprites. It finds out whether your change, an outside change or both broke it, then tests a small fix that keeps today's work. This first version works on one demo app.

[demo clip goes here]

## Try it

- [live link]
- [recorded backup link]

Allow 2 to 3 minutes for the main live case. The number of live cases is limited.

The start page needs no live case:

- Drag the day back through six sheets of glass, one for each saved copy, and watch what a rollback costs you.
- Shine yesterday's and today's reply through all six copies. Where the app breaks, the glass cracks. These results were measured earlier.
- Be the agent: clear five suspects with three tests, using the same measured results.
- Paste an old and a new reply from your own app. The page finds what changed and writes a small adapter in Python or JavaScript, without sending anything.
- Guess what broke five days, with the same clues we gave an AI.

Press T for a 45-second tour, M for the menu, or the arrow keys to move through the day.

After a case you can copy a link to it, save a report or a picture, or move through the recording with a slider.

## The idea

Pick Monday and a number reply. The older app accepts either reply, and today's app still works with the old reply. Only today's app with the new reply fails.

| App | Old reply | New reply |
|---|---|---|
| Before your change | Works | Works |
| After your change | Works | Fails |
| After the fix | Works | Works |

The first two rows show why it took both changes. The last row shows what the repair test verifies.

## How a case runs

1. Pick a day and a reply, then describe what stopped working. A lock code records your choices before the case begins.
2. Confirm the suggested settle-up test. The worker checks the saved replies before using them.
3. Run the test on today's copy. If it fails consistently, work back through older copies with their own replies and today's reply.
4. Test the older and current app with both replies. Code compares the outcomes and reports when evidence is missing.
5. Try a small fix when the cause allows one. Test both replies, check that today's work is still there, and remove the fix to see whether the failure returns.
6. If today's app still works, look ahead. The agent tries replies the service could send later, finds the change that made the app fragile, and proves a fix before it is needed. It always tries the reference as a number, and the AI picks two more from a fixed list.
7. Open the proof to see the runs, the checks, and the original choices.

## Why Fly.io Sprites

A checkpoint saves a copy of the app. A fork opens that copy for testing. The worker starts from a clean fork or resets it before the next test, so earlier tests do not change the result.

## Connectors

- **Box** keeps the saved service replies and the finished case record. It also keeps each proven fix, so a later case with the same break tests that fix again before asking the AI.
- **Groq** runs `openai/gpt-oss-20b` to choose a test for the complaint, suggest a small fix, and pick replies to try when looking ahead.

Code uses the test results to decide the cause and whether a fix passes.

During a case, the page shows the steps, output and timings from each temporary computer.

## Results

| Evaluation | Result |
|---|---|
| Synthetic local cases | 20 of 20 correct, including 4 expected “not sure” results. 7 fixes passed. |
| Held-out local cases | 8 of 8 correct. 3 fixes passed. Both local sets used a stand-in for the AI. |
| Live cases on Fly | 10 of 11 reached the expected result. 9 cases ended with a proven fix, 1 found the cause but no working fix, and 1 stopped before testing when a Box reply could not be verified. A separate setup stopped at the Box check. |
| Rollback to the latest copy that worked with its own reply | Today's reply worked in 6, failed in 11, and was unknown or had no qualifying copy in 3. A copy that accepted today's reply was found in 10 cases. |
| App history only | 3 right, 5 wrong, 12 unable to answer. |
| AI reading only the difference, run 2 | 1 right, 6 unsure when an answer was expected, 13 confidently wrong, 0 without an answer. |

The first seven live cases ran on 29 December. All of their verdicts came from Monday with a number reply. Four more ran on 30 December with the current version:

- **Early warning, 2:10.** Monday still worked. The agent found that a number in the reply would break it, traced that to the 11:30 library upgrade and proved a fix.
- **Remembered fix, 1:40 and 1:53.** Monday broke with a number reply in two cases. Both times the agent found the fix from the early warning case in Box, and it passed every check again.
- **Tuesday, 2:01.** The visitor's own change was the cause. The first fix failed and was rejected. The second passed every check.

These are only a few runs, so the times are examples. [Full evaluation, including the first AI run](eval/RESULTS.md)

## What is simulated

The exchange-rate service is simulated. Trip Kitty is a demo app with two prepared days. The computers, library versions, tests, and measured results are real.

## Limits

The project supports one small demo app, one kind of test, and a small set of fixes. It runs one case at a time. It cannot investigate your own app yet.

## Safety

The worker uses a short-lived child token limited to `iwy-lab-`. Case reservations count against a spending limit. Deployment keys stay out of the repository.

## Developer setup

Use Python 3.12. Create the two pinned environments from the repository root in PowerShell.

```powershell
py -3.12 -m venv .venv-gate2
py -3.12 -m venv .venv-gate2-v1
.\.venv-gate2\Scripts\python.exe -m pip install -r patient/trip_kitty/requirements.txt pydantic==2.14.4 pytest
.\.venv-gate2-v1\Scripts\python.exe -m pip install -r patient/trip_kitty/requirements.txt pydantic==1.10.27 pytest
.\.venv-gate2\Scripts\python.exe -m gate3.local
```

Open the [local test page](http://127.0.0.1:8080). The local server uses stand-ins for Fly, Box, and Groq.

[Gate 1 checks](gate1/README.md) · [Gate 2 case runner](gate2/README.md) · [Gate 3 deployment and recorded backup](gate3/README.md) · [Decision logic](docs/DECISION_LOGIC.md) · [MIT license](LICENSE) · [Font license](gate3/FONTS.txt)

## AI tools

Built with help from ChatGPT Codex and Claude. Claude also wrote the evaluation cases.
