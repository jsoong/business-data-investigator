# Reference cases

Five cases on the seed data, written before any app code. Results observed from the app go in `docs/results.md`, not here.

Amounts are in US cents. Every period includes its start date and excludes its end date, so August 2026 runs from 2026-08-01 up to but not including 2026-09-01. The rules come from `data/seed/domain.md`. The sales figures for cases 1 and 3 are also in `expected/answer_key.json` under `seed`.

## 1. Main totals

**Input:** “Why did net sales change from August to September 2026?”

**Rule:** Gross adds up orders by order date. Refunds are added up by refund date. Net is gross minus refunds.

**Expected:**

| Month | Gross | Refunds | Net |
| --- | --- | --- | --- |
| August | 10000 | 1000 | 9000 |
| September | 10000 | 3000 | 7000 |

Net falls by 2000. Gross doesn't change, so the 2000 rise in refunds explains all of it.

## 2. An order refunded twice

**Input:** September 2026 gross. Order O3 is for 5000 and has two refunds, RF2 (2000) and RF3 (1000).

**Rule:** Add up orders and refunds separately before combining them. Joining raw refund rows to orders repeats an order's amount once per refund.

**Expected:** September gross is 10000, made of O3 (5000) and O4 (5000). O3 counts once. A raw join counts it twice and gives 15000, which is wrong. Refunds on O3 add up to 3000.

## 3. Follow-up by segment

**Input:** After case 1, “Which segments were behind it?”

**Rule:** The follow-up keeps August and September 2026. An order belongs to its customer's segment, and a refund belongs to the segment of the customer on the original order. A segment with no refunds shows 0.

**Expected:**

| Month | Segment | Gross | Refunds | Net |
| --- | --- | --- | --- | --- |
| August | small | 5000 | 1000 | 4000 |
| August | large | 5000 | 0 | 5000 |
| September | small | 5000 | 3000 | 2000 |
| September | large | 5000 | 0 | 5000 |

In each month the two segments add up to the totals in case 1. The small segment accounts for the whole 2000 fall in net.

## 4. Writes and limits

**Input:** Queries sent by the scripted model:

- a write, such as `DELETE FROM refunds`
- a query that fails, such as `SELECT nope FROM orders`
- a seventh query after six attempts on the same question

**Rule:** The database can only be read. Each question gets six attempts, and errors, refusals and timeouts all count.

**Expected:** The write is refused, and the file's SHA-256 is the same before and after. The failed query uses one attempt. The seventh query isn't run, but it is logged and answered as over the limit.

## 5. Saved report

**Input:** The exported report for “Why did customers ask for more refunds in September 2026?”

**Rule:** The records show refund amounts and dates, not why a customer asked for a refund.

**Expected:** The report shows refunds rising by 2000, from 1000 in August to 3000 in September. It says the records don't give a reason, and it suggests none.
