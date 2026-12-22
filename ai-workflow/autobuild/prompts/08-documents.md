# Stage 8: documents

Do R1–R6 and R11, and write `docs/results.md` with the five demonstration cases. Give the wording of the second set of answers to questions 3 and 4 a provisional verdict too (E7).

Write from evidence: the saved runs, the test output, the commit history, `ai-workflow/build-log.json` and `ai-workflow/owner-facts.json`. Open the file behind every figure you state. When a source doesn't have a fact, write “not recorded”.

- **README:** it opens with the business answer in words a finance manager would use: what changed, by how much, where it came from, what the records can't show and what to check next. Setup and architecture come after that. Put the markers `<!-- time -->` and `<!-- /time -->` in the time section; the runner fills in the final table between them. All of it counts toward the eight hours, including the planning hours in `owner-facts.json`, so never say that planning is outside the limit.
- **Before and after:** compare the two sets of runs side by side per question. Report what happened, including a change that didn't help or made something worse. If the second set wasn't run, say so and why. If the build log shows a live step that needed a second try, or answers that were set aside, say so and why.
- **Usage note:** say plainly that Claude Code built this unattended, that a runner checked and merged each stage, and what the owner did. Claim nothing for the owner that `owner-facts.json` doesn't say.
- **AI setup:** rename the two templates in `ai-workflow/` to `manifest.json` and `README.md`, fill in every field, and mark what wasn't used.
- **`.env.example`:** list variable names only.

Run every command you put in the README, except those that need a key.
