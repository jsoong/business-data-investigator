# Decisions

One line for each choice the spec didn't settle, with the reason.

## Stage 1: added rows, answer key and pass rules

- **The build script replaces `data/extended.sqlite` with a fresh copy of the seed each time.** Rerunning it can't add rows twice. It also turns on foreign keys, so a bad link stops the build.
- **The hash test also fails if a file is added to `data/seed/` or missing from it.** Comparing only the listed files would miss an addition.
- **The key covers each month that has an order or a refund.** A month with no records has nothing to work out.
- **Every group appears in every month of its dataset, with 0 where it has no records.** This covers segments, customers and orders, so a test can check the zeros too.
- **Pass rules are split into one short statement each.** Those that start with “Wording:” need a judge (E7), and code can score the rest.
- **For question 3, naming gross as the driver is a wording rule, and breaking gross down is not.** Code can see a breakdown in the report's figures, but not what a sentence credits.
- **Tests also compare the key with the rows, the owner's totals and the supplied seed results.** The stage asked for the comparison once, and a test keeps it true.

### What the comparison found

The key matches all 24 of the owner's sums, all 16 groups in the spec's table and the supplied seed results. There was no difference to explain. A second calculation with SQL sums gave the same gross and refunds for every customer and month.

A throwaway script confirmed that all 12 wrong queries give wrong figures on the extended data when they split August and September by segment. So do the 12 single-month date errors, as totals and for the small segment alone.

One date error can't be seen from refunds alone: a range shifted a day at both ends in August. It drops RF5 and picks up RF6, and both are 400. Gross catches it, which is why T2 shifts orders and refunds together.

## Stage 2: load checks, recalculation and live check

- **The load stops at the first broken rule.** Later checks can then rely on earlier ones, such as adding up refunds only once every amount is a number.
- **`metrics.figure` loads and checks the rows on every call.** No figure can come from bad data, and the files are small enough that it costs almost nothing.
- **A figure for an unknown group, measure or period is an error, not 0.** Otherwise a zero for a made-up segment would be confirmed as correct.
- **The tool definition and report schema live in `investigator/schemas.py`, a file the spec's layout doesn't list.** The loop, the checks and the live check all need them, and `model.py` still has two more versions to hold.
- **The code that checks a report's format is written by hand.** The packages are fixed, and it covers only the few schema keywords used here. A test stops the schema from using others.
- **`reading.metric` is `net`, `gross` or `refunds`, and so is the measure of an explanation.** The table asks for both without listing values. `figures` still allows only gross and refunds.
- **Each assumption is a sentence followed by a short topic.** A plain list of sentences would break the rule that list items end with a short field.
- **An empty list stands for “none”, so only `group` allows null.**
- **The live check answers the model's query with totals from `metrics.py`, and doesn't run its SQL.** The query tool is built in the next stage, and this check is about what the API accepts.
- **The live check fails if the model reports without calling the tool.** The tool can't be forced, and a skipped call would leave it untested. The third model call is only for a failed format or an extra query.
- **`LiveModel` raises `ModelUnavailable` for an outage, a rate limit, a rejected key, a billing problem or no key, and `RequestRejected` for other API errors.** The first exits with 3. The second is a mistake in the app, so it exits with 1 and prints the API's words.

## Stage 3: read-only query tool

- **The attempt counter is the length of the log.** An attempt is logged before it runs, so no error can give one back, and there is no second counter to drift.
- **An attempt over the limit gets a query ID too.** It is logged and answered like any other, so a follow-up's numbers continue after it.
- **`tool.log` holds the whole conversation, and `tool.record()` returns only the current question.** A follow-up can cite an earlier query, but each question is saved in its own file. `record()` also works out the hash afterwards, so call it when the question ends, however it ended.
- **A second statement is recognised by Python's words, “one statement”.** Python gives that error no code, and raises the same type for a `?` placeholder, which is a mistake and counts as failed. A frozen test fails if the words ever change. Refusals by the allow-list still come from its flag.
- **The reason for a cut-off goes in `error`.** The fixed result has no other field for it, and both the model and the page read that one.
- **A result's size is counted as JSON, with its column names.** That is how it's saved, and close to what the model is sent. If the first row alone is too large, the result is cut off with no rows. If the column names alone are too large, the query fails.
- **SQLite checks the time every 10 of its own steps.** It can't stop in the middle of one step, and at 1,000 a deliberately slow `LIKE` ran for 83 seconds. At 10 it stopped after about 2, so one very slow step can still pass the 1-second limit.
- **Waiting for a locked file is limited to the same 1 second.** Python's default is 5, and the time limit doesn't cover waiting.
- **`EXPLAIN SELECT` is allowed.** It reads nothing outside the three tables, and refusing it would need a rule of its own.
