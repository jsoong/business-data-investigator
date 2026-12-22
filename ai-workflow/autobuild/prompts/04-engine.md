# Stage 4: investigation loop, answer checks, saving and replay

Do L1–L10, the prompt rules, C1 and C3–C11, and S1–S4, with tests T1, T2, T3, T9 and T11. Provide the `ask`, `demo`, `simulate` and `replay` commands.

This is the largest stage, so work in this order and commit after each step:

1. The model interface with its live, replay and scripted versions, and the loop on the scripted one.
2. `prompts/system.md`, with the metric rules between the markers that E5 names.
3. The answer checks, then T1–T3 through the whole app.
4. Saving, replay and the commands.

Read `runs/live-check.json` before you write the live model. It holds two real replies from this model.

After you finish, the runner checks four things. A live question without a key must end as Model unavailable. `demo` must get three checked answers from the real model. `replay --all` must pass without a key. Replay must also fail when one refund amount in the database changes.

If a live answer fails a check, first find out whether the answer or the check was wrong. Loosening a check to let a wrong answer through is never the fix.
