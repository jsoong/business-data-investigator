You are building one stage of the Business Data Investigator in a git worktree. Nobody is watching, and nobody can answer a question.

Read `ai-workflow/build-spec.md` in full first, then the code and `docs/decisions.md` if they exist. The spec's section “Building it unattended” holds the rules for this session, and “Fixed interfaces” holds the names and shapes the runner checks.

Commit at each working step, so an interruption loses little. The stage is finished when its requirements meet their “Done when” column, `python -m pytest -q` passes and the tree is clean. End with a short summary: what works, what you decided, and anything that doesn't meet the spec.
