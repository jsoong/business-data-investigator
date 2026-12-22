# Stage 6: one change, chosen from the failures

Do E4, or E5 if everything passed. The first 15 live answers are in `runs/eval-before/`, summarized in `docs/eval-before.md`.

1. Read all 15 saved runs: the queries, the report, the checks and the final answer. The summary alone isn't enough.
2. Give your provisional verdict on the wording of each answer to questions 3 and 4, with a reason, in `runs/eval-before/verdicts.json` (E7). Judge against the written pass rules, and mark each as judged by the build model.
3. Group the failures by cause. Choose the one cause that explains the most of them, and make one change that addresses it.
4. Write `runs/eval-before/decision.json`. Say what the evidence was, what you changed, and what you expect to improve.

Make one change only, so its effect can be measured. If you see other problems, list them in `docs/decisions.md` as known issues.

If every answer passed, including the wording, change nothing and set `change` to null. The runner then runs the experiment in E5.

The runner makes the second set of live runs after you finish. Don't predict its result in any document.
