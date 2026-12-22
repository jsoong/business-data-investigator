# How AI was used

Claude Code built this project unattended. It wrote the app, the tests and the documents, including most of this one. A script ran it one stage at a time, checked each result and merged it. The owner's part is listed below, taken from [owner-facts.json](../ai-workflow/owner-facts.json) and the build log.

## Tools and models

| Tool or model | What it did |
| --- | --- |
| Claude Opus 5.6, before the build | Wrote the build spec, the frozen tests and the build runner, and tested them |
| Gemini 4 Neon, before the build | Wrote a competing draft of the spec, and reviewed each version |
| Claude Code 2.1.355 with Claude Opus 5.6 | Built every stage |
| Claude Opus 5.6, in a chat during and after the build | Analyzed the first 15 live answers, drafted the note on what to change, suggested verdicts on wording, checked the finished repository and wrote the corrections to this note |
| Claude Sonnet 5.6, through the API | Answers questions inside the app. It wrote the saved live answers |

No other assistant is recorded. The settings are in [ai-workflow/README.md](../ai-workflow/README.md).

## What AI generated

- The build spec, the stage prompts, the runner, `CLAUDE.md` and the permissions
- The extra data: three customers, nine orders and five refunds, which the spec lists
- The answer key and the script that makes it
- The test cases, the pass rules and all of the tests
- All of the app's code, its page and its prompts
- The documents, and the provisional verdicts on wording

The starter files in `data/seed/` came with the exercise and are unchanged.

## What the owner did

- **Hand sums.** “Claude listed the amounts that go into each total; I checked them against the rows and did the sums.”
- **The one change.** Claude read the first 15 live answers, found the cause, set out three options and recommended one. The owner chose it and sent the note Claude had drafted. The build log records `change_chosen_by` as `owner`.
- **Wording.** The owner judged the answers to questions 3 and 4. Claude explained each one and suggested a verdict, and the owner decided. First set: 2 of 6 passed. They failed 3-1, 3-2, 3-3 and 4-3. Second set: 6 of 6 passed.
- **Time.** 4.5 hours of planning, 10 minutes on the data, and the review time in the [README](../README.md#time-spent).

The planning figure was first saved as 6.5 hours. The owner corrected it to 4.5 in commit `11805af`, before the first stage ran.

The owner read the README, the usage note and the walkthrough before submitting. They had not yet read all of the app's code.

## Prototypes

The owner's note says: “During the planning hours, AI assistants tested the rules in the spec on throwaway code. None of it was reused in the build.” The frozen tests were also checked against a throwaway query tool and recalculation, which weren't reused either.

## Who checked the answer key

The key was checked in three ways, and all of them agreed:

1. **By the owner.** They added up gross and refunds for each segment in four months, which makes 24 sums. The key matches all 24.
2. **Against the supplied results.** The key's seed totals match the file that came with the exercise.
3. **By the runner,** which made both comparisons again before it merged the key.

The hand check has a limit. The setup script shows the rows and asks for each sum, and it doesn't accept one that differs from its own. How many tries it took is not recorded.

The commit order shows that the key (`7cfe070`) came before this repository's app code, which starts at `e5a5dc4`.

## One instruction

After the first live answers, the owner sent this note. Claude drafted it, and the owner chose the change:

> 8 of the 15 answers failed, all because the explanation had more than four items. The app enforces that limit, but the prompt never mentions it. Change: tell the model in prompts/system.md to give at most four explanation items. Keep the limit in the code as it is. Ask all five questions again so I can compare before and after.

## One correction

The mistake was the build's own. The code rejected a fifth explanation item, and the prompt never said so. The fix was one line in the prompt, in commit `9dbf6d6`. A test now checks that the prompt and the code give the same limit.

In the first set, 8 of 15 answers failed. In the second, none did. [results.md](results.md) compares them question by question, and lists what didn't improve.

The runner also sent one stage back. Its checks led to a bug in how a saved run got its ID on Windows, and commit `0e6770a` fixed it.

## How the unattended build worked

The runner made every live call, so the build sessions never had the API key. For each stage it ran the tests, applied that stage's own checks and merged the branch. [build-log.json](../ai-workflow/build-log.json) holds each stage's command, time and result. Choices the build made alone are in [decisions.md](decisions.md).
