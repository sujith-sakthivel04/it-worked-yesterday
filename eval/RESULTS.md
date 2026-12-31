# Evaluation results

**20/20 correct · 0 misses · 0 confidently wrong · 4 not sure · 8 fixes proved**

These are synthetic cases run on a local computer with a stand-in for the AI. They do not represent Fly runs or real-world proof.

Held-out file SHA-256: f41394e01b5c3a17d9be2b797e61fadffd7506dac1e19e2070080c7486a1f07b

- Full rollback to the newest copy that worked with its own reply. The current reply worked in 6, failed in 11, and was unknown or had no such copy in 3.
- Newest copy that accepted today's reply. Found in 10; no verified copy in 10.
- App history only. 3 right, 5 wrong, 12 unable to answer.

Per-case rollback losses and measured outcomes are in [results.json](results.json).

The missing middle observation put the beginning of the failure at checkpoints 5–6.

## Misses

None.

## AI reading only the difference

Run 2 is the comparison. 1 right, 6 not sure when an answer was expected, 13 confidently wrong, and 0 without an answer.

Run 1 was not a fair test. The six answers were not defined for the model, and questions were sent without waiting. The cause of the nine missing answers was not recorded. Its counts were 1 right, 10 confidently wrong, and 9 without an answer.

One small model (`openai/gpt-oss-20b`) got one scored attempt per case. It saw only the differences and could not run anything.
Some cases cannot be solved from the differences alone. Guessing from a diff offers weaker evidence than running the copies.
These results apply to this model and test setup.

[Saved AI comparison](ai-comparison.json)

## Held-out local cases

8 of 8 correct, 3 fixes proved. This used the same local setup and a stand-in for the AI.
The cases were written before the evaluation code existed. Their hash was recorded before they were run.

[Held-out cases](held-out-cases.json) · [Saved held-out results](held-out-results.json)

## Live runs on Fly

The operator counted these runs from their records.

- Fifteen cases started between 29 and 31 December. Fourteen reached the expected result. Thirteen of those also proved a fix.
- In one of the fourteen, the AI-written fix did not pass.
- The first Tuesday case stopped after 15 seconds because a saved reply in Box could not be verified. No test computer was opened. The reason was not recorded. A Box check passed minutes later, and a retry has since been added.
- Live results cover Monday with a number reply, Monday with an unchanged reply, Tuesday with a number reply, and one whole reply with a renamed field. The other choices ran only on a local computer.
- One Gate 3 setup failed at the Box check before any case ran.
