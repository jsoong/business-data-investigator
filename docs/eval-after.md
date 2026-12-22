# Repeated runs: after

Written by `python -m investigator eval --tag after` from the saved answers in `runs/eval-after/`. Don’t edit it by hand.

This is a demonstration, not proof of reliability. Three runs can’t separate a small improvement from luck: a question that passes two times in three still goes 3 of 3 about 30% of the time.

Each question is asked 3 times, live, on the extended data. Question 2 follows question 1. Code scores the model’s own report, not the lines that code adds.

- Model: claude-sonnet-5-6, medium effort
- Code version: 9dbf6d6

## What code scored

| Question | Passed | Why any failed |
| --- | --- | --- |
| 1. Why did net sales change from August to September 2026? | 3 of 3 | None failed |
| 2. Which segments and customers were behind it? | 3 of 3 | None failed |
| 3. What drove the change in net sales from July to August 2026? | 3 of 3 | None failed |
| 4. Why did customers ask for more refunds in September 2026? | 3 of 3 | None failed |
| 5. What were sales in September 2026? | 3 of 3 | None failed |

## Wording of questions 3 and 4

Code can’t score these rules. The build model’s verdicts are provisional.

Question 3 passes when the answer:
- names gross as the driver.

Question 4 passes when the answer:
- offers no cause.
- says that no cause is recorded.
- names what would settle it, such as refund reason codes.

| Answer | Build model (provisional) | A person |
| --- | --- | --- |
| [3-1](../runs/eval-after/3-1.json) | Not judged yet | No person has judged this yet |
| [3-2](../runs/eval-after/3-2.json) | Not judged yet | No person has judged this yet |
| [3-3](../runs/eval-after/3-3.json) | Not judged yet | No person has judged this yet |
| [4-1](../runs/eval-after/4-1.json) | Not judged yet | No person has judged this yet |
| [4-2](../runs/eval-after/4-2.json) | Not judged yet | No person has judged this yet |
| [4-3](../runs/eval-after/4-3.json) | Not judged yet | No person has judged this yet |

## API errors

None.
