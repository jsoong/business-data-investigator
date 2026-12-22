# Business Data Investigator

A local app where a person asks why sales changed. A Claude model investigates through a read-only SQL tool, and code checks every figure before the page shows it.

`ai-workflow/build-spec.md` is the source of truth. `data/seed/domain.md` holds the business rules. Read the spec before changing code.

## Commands

- Tests: `python -m pytest -q`. They need no key and no network.
- Replay every saved run: `python -m investigator replay --all`.
- Start the page: `python -m investigator serve`.

The build runs in a prepared virtual environment, so `python` already has the packages.

## Rules for every change

- The packages are `anthropic`, `flask` and `pytest`, at the pinned versions. Add no others.
- Each limit lives in `config.py`, each metric definition in `metrics.py`, each check in `checks.py`, and each prompt rule in `prompts/system.md`. Change it there and nowhere else.
- Keep amounts in whole cents until they reach the screen.
- Keep modules small enough for one person to explain. Aim for 250 lines a file and 1,200 in all of `investigator/`.
- Write plainly: clear names, short functions, and a comment only where the reason isn't obvious.
- Commit at each working step, with a message that says what changed and why.
- In tests and documents, write a made-up key as `<your-key>`. Text that starts like a real key fails the secret scan, even after a later commit removes it.
- The frozen files are listed in the spec under “Building it unattended”.
