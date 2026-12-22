# Stage 1: added rows, answer key and pass rules

Do D2, D4, D5, D6 and E1, and the hash test in D1.

The first commit already holds the starter files in `data/seed/`, the frozen tests, `expected/owner_totals.json` and `expected/seed_hashes.json`. The hash test compares the starter files with `expected/seed_hashes.json`.

Commit twice, in this order:

1. `data/build_extended.py`, `data/extended.sqlite` and the hash test.
2. `expected/make_key.py`, `expected/answer_key.json`, `expected/cases.md`, `expected/eval_rules.json`, and a `README.md` that holds only a short “Open rules” section for D6.

Calculate the key from the rows. Then compare it with the spec's table and with the owner's totals, and look into any difference.

Create nothing under `investigator/` yet. The commit history has to show that the key came first.
