# Results

What was expected, what happened, and the file or command that proves it. Amounts in the first part are in US cents, as in the [reference cases](../expected/cases.md), which were written before any app code.

- All five demonstration cases gave the expected result.
- `python -m pytest -q` passes: 524 tests, on Windows with Python 3.13.
- `python -m investigator replay --all` finds no difference in the 38 saved runs.
- Of the first 15 live answers, 8 failed. After one change to the prompt, none of the next 15 did.

## The five demonstration cases

These use the supplied seed data.

### 1. Main totals

| Month | | Gross | Refunds | Net |
| --- | --- | --- | --- | --- |
| August | Expected | 10000 | 1000 | 9000 |
| | Observed | 10000 | 1000 | 9000 |
| September | Expected | 10000 | 3000 | 7000 |
| | Observed | 10000 | 3000 | 7000 |

**Result:** as expected.
**Proof:** a live answer, [runs/demo/1-net-sales.json](../runs/demo/1-net-sales.json). Replay it with `python -m investigator replay demo/1-net-sales`.

### 2. An order refunded twice

| | Expected | Observed |
| --- | --- | --- |
| September gross | 10000 | 10000 |
| What a raw join gives | 15000 | 15000 |
| Order O3, counted once | 5000 | 5000 |

**Result:** as expected. The live answer kept orders and refunds apart, so O3 counted once.
**Proof:**

- September gross is in [runs/demo/1-net-sales.json](../runs/demo/1-net-sales.json).
- In [runs/demo/3-refunds.json](../runs/demo/3-refunds.json), query Q5 lists O3 once at 5000, and Q2 lists its two refunds, 2000 and 1000.
- The page's `/raw-join` view runs the wrong query on the seed. It shows September gross as $150.00 beside the right $100.00.
- In [runs/simulated/raw-join.json](../runs/simulated/raw-join.json), a scripted model makes the same mistake on the extended data. The answer ends as Check failed, with $187.00 reported against $137.00.

### 3. Follow-up by segment

The question was “Which segments were behind it?”, asked after case 1 without naming the months.

| September | | Gross | Refunds | Net |
| --- | --- | --- | --- | --- |
| small | Expected | 5000 | 3000 | 2000 |
| | Observed | 5000 | 3000 | 2000 |
| large | Expected | 5000 | 0 | 5000 |
| | Observed | 5000 | 0 | 5000 |

**Result:** as expected. The answer kept August and September, and the two segments add up to case 1 in both months.
**Proof:** a live answer, [runs/demo/2-segments.json](../runs/demo/2-segments.json). Its Add up check passed. It ran no query of its own, because the first answer had already split the totals by segment, and it cites that query.

### 4. Writes and limits

| Expected | Observed |
| --- | --- |
| A write is refused | `DELETE FROM refunds` has the status `refused` |
| The file doesn't change | Its SHA-256 is the same before and after, starting `0bf01327` |
| A failed query uses an attempt | `SELECT nope FROM orders` failed, and the attempts left went from 5 to 4 |
| A seventh query is refused | It has the status `over_limit` and wasn't run |

**Result:** as expected. A scripted model sent these queries, because a live model has no reason to.
**Proof:** [runs/simulated/write-attempt.json](../runs/simulated/write-attempt.json) and [runs/simulated/seventh-attempt.json](../runs/simulated/seventh-attempt.json). `python -m investigator simulate` makes them again. The frozen tests in `tests/test_acceptance.py` send 12 hostile queries, and all are refused.

### 5. Saved report

| Expected | Observed |
| --- | --- |
| Refunds are up 2000 | “Refunds rose $20.00 in September 2026, to $30.00.” |
| It says that no reason is recorded | “The records do not say why these refunds were requested.” |
| It suggests none | It suggests none, and asks for refund reason codes, support tickets or notes |

**Result:** as expected.
**Proof:** `python -m investigator export demo/3-refunds --out reports` writes the report from [runs/demo/3-refunds.json](../runs/demo/3-refunds.json).

## Repeated live runs, before and after one change

Five questions were each asked three times on the extended data. The prompt was then changed once, and all five were asked again. The model, its settings and the code that checks and scores were the same both times.

**This is a demonstration, not proof of reliability.** Three runs can't separate a small improvement from luck: a question that passes two times in three still goes 3 of 3 about 30% of the time.

**The change:** the prompt now says to give at most four items in `explanation`. The app already enforced that limit, but nothing told the model about it. The owner chose this change. It is commit `9dbf6d6`, and [decision.json](../runs/eval-before/decision.json) holds the evidence.

### What code scored

| Question | Before | After |
| --- | --- | --- |
| 1. Why did net sales change from August to September 2026? | 1 of 3 | 3 of 3 |
| 2. Which segments and customers were behind it? | 1 of 3 | 3 of 3 |
| 3. What drove the change in net sales from July to August 2026? | 0 of 3 | 3 of 3 |
| 4. Why did customers ask for more refunds in September 2026? | 2 of 3 | 3 of 3 |
| 5. What were sales in September 2026? | 3 of 3 | 3 of 3 |

All 8 failures ended as Invalid report, because both of the model's reports had more than four explanation items. No wrong figure was involved. The full tables are in [eval-before.md](eval-before.md) and [eval-after.md](eval-after.md).

### What else the saved runs show

| Question | First reports over the limit | Queries in each answer | Seconds for each answer |
| --- | --- | --- | --- |
| 1 | 2 of 3, then 0 of 3 | 2, 2, 2, then 3, 2, 3 | 19.5, 36.0, 34.6, then 21.5, 21.7, 24.6 |
| 2 | 3 of 3, then 0 of 3 | 1, 1, 1, then 1, 1, 1 | 32.6, 35.1, 32.5, then 19.1, 18.4, 19.1 |
| 3 | 3 of 3, then 0 of 3 | 2, 3, 3, then 4, 3, 4 | 43.0, 43.8, 46.7, then 30.7, 25.2, 29.2 |
| 4 | 2 of 3, then 0 of 3 | 4, 3, 4, then 3, 3, 3 | 37.4, 22.3, 41.5, then 21.9, 23.9, 21.4 |
| 5 | 0 of 3, then 0 of 3 | 1, 1, 1, then 1, 1, 1 | 6.0, 5.8, 5.5, then 4.6, 5.6, 5.0 |

The second set also used fewer tokens, because no report had to be written twice. Output fell from 78,093 tokens to 50,013, and input from 359,878 to 307,122.

### What didn't improve, or may be worse

These come from reading the answers, and three runs are too few to be sure of any of them.

- **Every answer to questions 1 to 4 now gives exactly four items.** The model fills the space it is allowed.
- **“No reason is recorded” moved out of two explanations.** All five reports on question 4 in the first set said it in the explanation, including the two rejected ones from 4-3. In the second set only 4-3 does. Answers 4-1 and 4-2 say it further down, under what the records can't show.
- **More answers hint at a duplicate refund.** Answers 4-1 and 4-2 suggest checking whether the refunds on O3 are duplicates. In the first set only 4-2 did. The prompt says not to suggest a reason, and this comes close.
- **Counts still appear in words,** such as “more than one refund” in 4-2. The prompt forbids them, and the number filter only finds digits.

### Limits of the comparison

- **Question 2 isn't an exact match.** In the first set, all three answers followed answer 1-1, because 1-2 and 1-3 had no report to follow. In the second set, each followed its own first answer.
- **The rejected reports had right figures.** Run through the checks afterwards, all 18 passed everything except the limit. The change let good answers through. It didn't make the figures more accurate.

### Wording of questions 3 and 4

Code can't score wording. The verdicts below are provisional and come from the build model. The owner's own verdicts come after the table.

| Answer | Before | After |
| --- | --- | --- |
| 3-1, 3-2 and 3-3 | Fail: there was no report to read | Pass: each names gross as the driver |
| 4-1 | Pass | Pass, though it hints at a duplicate |
| 4-2 | Pass, though it hints at a duplicate | Pass, though it still does |
| 4-3 | Fail: there was no report to read | Pass |

**The owner's verdicts,** given with suggestions from Claude. First set: 2 of 6 passed. They failed 3-1, 3-2, 3-3 and 4-3. Second set: 6 of 6 passed. Answers where they differ from the build model: none of them.

Each verdict's reason is in the two evaluation reports.

### Second tries and answers set aside

[build-log.json](../ai-workflow/build-log.json) lists every live step. Each worked the first time, and no set of answers was put aside. The demo was recorded twice on purpose, before and after the prompt change, and `runs/demo/` holds the second recording.

The page stage was sent back once before its live step. A saved run in an evaluation test could get a full Windows path as its ID, which no other computer could replay. Commit `0e6770a` fixed it before the first live set was asked.

## Checks that fail

None at this stage. The [README](../README.md) lists what doesn't meet the spec and what wasn't built.
