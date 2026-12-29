# Evaluation results

**20/20 correct · 0 misses · 0 confidently wrong · 4 not sure · 7 fixes proved**

These are synthetic cases run on a local computer with a stand-in for the AI. They do not represent Fly runs or real-world proof.

Held-out file SHA-256: f41394e01b5c3a17d9be2b797e61fadffd7506dac1e19e2070080c7486a1f07b

- Full rollback to the newest copy that worked with its own reply. The current reply worked in 6, failed in 11, and was unknown or had no such copy in 3.
- Newest copy that accepted today's reply. Found in 10; no verified copy in 10.
- App history only. 3 right, 5 wrong, 12 unable to answer.
- AI reading only the difference. not run yet

Per-case rollback losses and measured outcomes are in [results.json](results.json).

The missing middle observation put the beginning of the failure at checkpoints 5–6.

## Misses

None.
