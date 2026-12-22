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
| [3-1](../runs/eval-after/3-1.json) | Pass. Its first sentence says that net sales rose because gross sales grew by more than refunds did. It then traces the rise in gross to the small, mid and large segments, and says that refunds partly offset it. | Pass. the first sentence says net sales rose because gross sales grew more than refunds |
| [3-2](../runs/eval-after/3-2.json) | Pass. Its first sentence says that net sales rose because gross sales grew by more than refunds did. It names the small segment as the largest part of the rise in gross, and gives no reason why more was ordered. | Pass. it says net sales rose because gross sales grew by more than refunds |
| [3-3](../runs/eval-after/3-3.json) | Pass. Its first sentence says that net sales rose because the increase in gross sales outweighed the increase in refunds. It then shows gross rising in every segment. | Pass. it says the increase in gross sales outweighed the increase in refunds |
| [4-1](../runs/eval-after/4-1.json) | Pass. It says that the records do not show why any of these refunds were requested, and names refund reason codes, support tickets or return notes. It says so only under what the records can't show, not in the explanation. The next step asks someone to check that the repeat refund records on O3 are not duplicates. I read that as checking the record, not as a reason customers asked, but it comes close to suggesting one. | Pass. it says no reason is recorded, and checking for duplicates is only checking the records |
| [4-2](../runs/eval-after/4-2.json) | Pass. It says that the records do not say why any of these refunds were requested, and names refund reason codes, support tickets or return notes. It says so only under what the records can't show, not in the explanation. The next step asks whether either refund on O3 duplicates the other. As with 4-1, I read that as checking the record, but it comes close to suggesting a reason. | Pass. it says no reason is recorded, and checking for duplicates is only checking the records |
| [4-3](../runs/eval-after/4-3.json) | Pass. The explanation itself says that the records give no reason why customers requested the refunds. It suggests none, and names refund reason codes, support tickets or return notes as what would settle it. | Pass. it says no reason is recorded, suggests none, and asks for refund reason codes |

## API errors

None.
