# Business Data Investigator: build requirements

Build a local app where a person asks why sales changed. A Claude model investigates through a read-only SQL tool, and code checks every figure before the page shows it.

Every requirement here is a **Must** unless it is marked otherwise. A **Should** waits until every Must passes. Amounts are in US cents unless they carry a dollar sign.

## Building it unattended

Nobody is watching the build, so no session may stop to ask a question. A runner, `ai-workflow/autobuild/autobuild.py`, starts one Claude Code session per stage. Each session works in its own worktree. The runner then checks the result, makes the live API calls, merges the branch and removes the worktree.

| Stage | Effort | Requirements | What the runner does before merging |
| --- | --- | --- | --- |
| 1 `answer-key` | high | D2, D4–D6, E1, the hash test in D1 | Compares the key with the owner’s hand totals, and checks that no app code exists |
| 2 `data-core` | high | D3, C2, L11, T7, T10, `config.py` | Runs the live check |
| 3 `query-tool` | xhigh | Q1–Q9, T4–T6 | Runs the frozen acceptance tests, and none may be skipped |
| 4 `engine` | xhigh | L1–L10, prompt rules, C1, C3–C11, S1–S4, T1–T3, T9, T11 | Asks the three demo questions live, then tests replay, a changed database and a missing key |
| 5 `page` | high | P1–P8, statuses, S5, T8, E2, E3, E7 | Opens the page, exports the demo answers, looks for the supplied seed result in them, then runs the first 15 live answers |
| 6 `one-change` | xhigh | E4, E5 | Records the demo again, then runs the second 15. Dropped if it keeps failing, so the documents still get written |
| 7 `extras` | high | P10, then R13, S6, P9 and E6 | Runs only if the clock allows, and is dropped if it keeps failing |
| 8 `documents` | high | R1–R6, R11, `docs/results.md` | Checks that every document exists and holds no template text |
| 9 `audit` | xhigh | Everything, against this spec | Clones the repo cleanly, installs, tests, replays and scans for secrets |

Rules for every session:

- **Decide, don’t ask.** If something isn’t settled here, choose the simplest option that meets the “Done when” column. Add one line to `docs/decisions.md` saying what you chose and why.
- **Leave live calls to the runner.** Sessions have no API key. Test with the scripted model and saved replies. When a live step fails, the runner sends you its output.
- **Leave git plumbing to the runner.** Commit to the branch you start on. Don’t push, merge, switch branches or remove worktrees.
- **Don’t edit frozen files:** `data/seed/`, `tests/test_acceptance.py`, `expected/owner_totals.json`, `expected/seed_hashes.json`, `ai-workflow/build-spec.md`, `ai-workflow/owner-facts.json`, `ai-workflow/build-log.json` and `ai-workflow/autobuild/`. After stage 1, `data/extended.sqlite`, `expected/answer_key.json` and `expected/eval_rules.json` are frozen too. So are saved answers under `runs/eval-*/`, once their stage is merged.
- **If a frozen file looks wrong,** don’t work around it. Describe the problem in `docs/decisions.md` under “Blocked”, and finish everything else.
- **Follow R7–R10 and R14 in every stage.** They cover where configuration goes, code size, commit order, secrets and the decisions log.
- **Report honestly.** A check that fails is listed as failing. Never weaken a test, a limit or a pass rule to get past it.

## Settled choices

These are decided, so the build needs no questions partway through. The rest of this file refers to these settings.

| Choice       | Setting                                                      | Reason                                                       |
| ------------ | ------------------------------------------------------------ | ------------------------------------------------------------ |
| Language     | Python 3.13, and 3.11 or later works                         | SQLite is built in, and the value-size limit needs 3.11      |
| Packages     | `anthropic` 2.24.0, `flask` 3.1.3 and `pytest` 9.2.0, pinned exactly | Few enough to explain. No front-end build step. This SDK version is built on `httpx2`, so a test that fakes the network imports that, not `httpx` |
| Model        | `claude-sonnet-5-6`, read from a `MODEL_ID` setting          | [Half the price of Opus 5.6](https://platform.claude.com/docs/en/about-claude/pricing), and a reviewer can switch it |
| Effort       | `medium`, set explicitly                                     | It is [the only control on thinking depth](https://platform.claude.com/docs/en/models/sonnet-5-6/migration-guide), so the record should show it |
| Key          | `ANTHROPIC_API_KEY`, from the environment only               | The SDK reads this name without extra code                   |
| Money        | Whole cents in storage and arithmetic, dollars only on screen | The pack’s rule 3                                            |
| Runs         | One JSON file per question under `runs/`                     | Easy to open, compare and commit                             |
| Default data | The untouched seed. The extended copy is a switch            | The supplied expected results apply only to the seed         |
| Systems      | The same commands work on Windows, macOS and Linux           | Build paths with `pathlib`, and open text files as UTF-8. Set the program’s output to UTF-8 too, because on Windows redirected output otherwise stops at “−”. Keep colons out of saved file names, and close every database connection |

## How it fits together

The model picks the queries, and code owns every number.

```mermaid
flowchart TD
    Q["Question<br/>from the page or a command"] --> L["Investigation loop<br/>one query at a time, six attempts per question"]
    D[("SQLite file<br/>opened read-only, same hash before and after")] --> T["Query tool<br/>three tables only; time, row and size limits"]
    L <--> M["Model<br/>live, replay or scripted; always labeled"]
    L <--> T
    L -- "report and query results" --> C["Answer checks<br/>match, recalculate, add up"]
    D --> R["Recalculation<br/>plain Python on raw rows, no SQL totals"]
    R --> C
    C --> A["Answer, or what failed<br/>code writes every amount"]
    A --> P["Page<br/>answer first, then chart, SQL, results and checks"]
    A --> S["Saved run<br/>failures are saved too; exports as JSON and HTML"]
    S -- "replay without a key" --> M
```

The model’s report never reaches the page directly. It goes through the checks, which compare it with a recalculation the model never sees.

## Data and answer key

The seed alone can’t expose date errors, so the extended copy adds three customers, nine orders and five refunds. On these rows, all 12 wrong queries give wrong figures when they split August and September by segment. So do all 12 single-month date errors, as totals and for the small segment alone.

| ID   | Requirement                                                  | Done when                                                    |
| ---- | ------------------------------------------------------------ | ------------------------------------------------------------ |
| D1   | Keep the starter pack’s `tasks/data/` files unchanged in `data/seed/`. Add a `.gitattributes` that turns off line-ending changes there, gives every other text file LF endings, and marks `*.sqlite` as binary. | A test compares each file’s SHA-256 with `expected/seed_hashes.json`, which was recorded from the pack as downloaded. `git diff` can’t prove this, because it shows nothing once a change is committed. The README notes the new path. `seed.sqlite` starts `0bf01327`. On a Windows checkout, `prompts/system.md` keeps the hash that saved runs recorded. |
| D2   | Build `data/extended.sqlite` with a script that copies the seed and adds the rows below. Commit the script and the result. | Rerunning the script gives the same rows.                    |
| D3   | Check the data on load: every order has a customer, every refund has an order, dates are real and written YYYY-MM-DD, amounts are whole numbers of zero or more, and refunds never exceed their order. SQLite doesn’t enforce links or number types by default. | Each broken rule stops the load and names the row.           |
| D4   | Write `expected/answer_key.json` with a separate calculation, never from app output. Commit the script beside it as `expected/make_key.py`. It reads the rows and shares no code with `investigator/`. Use the layout under “Fixed interfaces”. Cover gross, refunds and net by month, segment and customer, plus refunds by order, for both databases. | It is committed before any app code, and it matches every value in `expected/owner_totals.json`. |
| D5   | Write five reference cases, each with its input, its rule and its expected result. They are the five demonstration cases under Tests. | They sit in `expected/cases.md`, apart from app results.     |
| D6   | List the open rules in the README with the reading chosen for each. | All four below are there.                                    |

### Rows to add

Customers C3 and C4 are `small`. Customer C5 is `mid`, a new segment.

| ID   | For  | Date       | Cents | Why it is there                                              |
| ---- | ---- | ---------- | ----- | ------------------------------------------------------------ |
| O5   | C3   | 2026-07-01 | 3000  | First of July                                                |
| O6   | C2   | 2026-07-15 | 4000  | July gross stays below August                                |
| O7   | C3   | 2026-08-01 | 1250  | First of August                                              |
| O8   | C4   | 2026-08-12 | 1250  | A small customer with no refunds. Equal to O7, so `SUM(DISTINCT)` gets the small segment wrong |
| O9   | C5   | 2026-08-14 | 1200  | The new segment’s only order                                 |
| O10  | C3   | 2026-09-01 | 1000  | First of September. Not equal to O7, or a range shifted a day at both ends would get August right |
| O11  | C4   | 2026-09-12 | 1500  | Keeps the small segment’s gross level                        |
| O12  | C2   | 2026-09-15 | 1200  | Balances O9, so gross stays level                            |
| O13  | C4   | 2026-10-01 | 2000  | First of October                                             |
| RF4  | O5   | 2026-07-01 | 300   | First of July                                                |
| RF5  | O5   | 2026-08-01 | 400   | First of August, on a July order                             |
| RF6  | O7   | 2026-09-01 | 400   | First of September, on an August order                       |
| RF7  | O10  | 2026-10-01 | 500   | First of October, on a September order                       |
| RF8  | O9   | 2026-09-16 | 300   | The new segment has a refund but no order in September       |

### Totals the extended data must give

The project owner added these up from the rows by hand before the build, and `expected/owner_totals.json` holds those sums. If its `checked_by_hand` is false, the documents must say that nobody checked the key by hand. If the key and the owner’s totals disagree, change neither to fit. Report the difference in `docs/decisions.md`.

| Month     | Group   | Gross     | Refunds  | Net       |
| --------- | ------- | --------- | -------- | --------- |
| July      | **All** | **7000**  | **300**  | **6700**  |
| July      | small   | 3000      | 300      | 2700      |
| July      | large   | 4000      | 0        | 4000      |
| July      | mid     | 0         | 0        | 0         |
| August    | **All** | **13700** | **1400** | **12300** |
| August    | small   | 7500      | 1400     | 6100      |
| August    | large   | 5000      | 0        | 5000      |
| August    | mid     | 1200      | 0        | 1200      |
| September | **All** | **13700** | **3700** | **10000** |
| September | small   | 7500      | 3400     | 4100      |
| September | large   | 6200      | 0        | 6200      |
| September | mid     | 0         | 300      | −300      |
| October (1 day) | **All** | **2000** | **500** | **1500** |
| October (1 day) | small   | 2000      | 500      | 1500      |
| October (1 day) | large, mid | 0      | 0        | 0         |

From August to September, total gross doesn’t change, so the 2300 rise in refunds explains the whole 2300 fall in net. C1 accounts for 2000 of the refund rise: its August order had 1000 refunded, and its September order, O3, had 3000. C5 accounts for the other 300.

Net moves differently by customer. C1 falls 2000 and C5 falls 1500, and C2’s 1200 gain offsets part of that. C3 and C4 move by 250 in opposite directions. October’s records all fall on one day, so the app must warn about it. Don’t warn just because records stop before the month ends: the seed’s September stops on the 21st.

### Open rules

| `domain.md` doesn’t say                          | Reading chosen                                               |
| ------------------------------------------------ | ------------------------------------------------------------ |
| What “reported sales” or plain “sales” means     | Net sales, with gross always shown beside it                 |
| Whether a customer’s segment can change          | It is fixed, because the table holds one value               |
| Whether a refund can be dated before its order   | The load warns and continues. No supplied or added row does this |
| How to treat a month the data only partly covers | Show it, and say which dates are covered                     |

These are settled, so apply them without listing them as questions. A refund counts on its own date, net can be negative, a refused query uses one of the six attempts, and a follow-up question gets its own six.

## Query tool

The database refuses anything but reads of three tables, and code counts and limits every attempt.

| ID   | Requirement                                                  | Done when                                                    |
| ---- | ------------------------------------------------------------ | ------------------------------------------------------------ |
| Q1   | Give the model one tool, `run_query(sql, purpose)`, with `strict: true`. `purpose` is one short line: what the query checks, and which earlier result prompted it. Don’t call it `reasoning` or ask for step-by-step thinking, because [the API can refuse that](https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback/reference/categories). The reply holds a query ID, columns, rows, a cut-off flag and attempts left, or a status and an error. Number queries across the whole conversation. | The page shows a purpose beside every query, labeled as the model’s note, not checked. After a first question with two queries, the follow-up starts at Q3. |
| Q2   | Open a new read-only connection for each query, using `path.resolve().as_uri() + "?mode=ro"`. A hand-built path breaks on characters such as `#`. Set an allow-list with `set_authorizer`: SELECT, recursive queries, functions other than `load_extension`, and reads of `customers`, `orders` and `refunds`. Also allow reads that name no column, unless the name starts with `sqlite_`, `pragma_`, `json_` or `jsonb_`. Ignore letter case. | All 12 hostile queries are refused, and all 15 ordinary queries run. |
| Q3   | Decide that a query was refused from a flag the allow-list sets, not from the error text. SQLite words `VACUUM INTO` differently from the rest. Python’s own error for two statements in one call also counts as refused. | All 12 are logged as refused, not failed.                    |
| Q4   | Count the attempt before the query runs. Errors, refusals and timeouts all count. A seventh attempt is not run, but it is logged and answered. | Six mixed attempts, then a seventh, give the statuses expected. |
| Q5   | Apply the five limits below.                                 | Each has a test that hits it.                                |
| Q6   | Tell both the model and the page when a result was cut off.  | A 1,000-row query shows 100 rows and the warning.            |
| Q7   | Save every attempt under its question: SQL, purpose, status, result or error, and time taken. | Refused and failed attempts appear in the saved run.         |
| Q8   | Record the database file’s hash before and after each question. | The two match, including after a write attempt.              |
| Q9   | Treat a result that holds binary or infinite values as a failed query. Python can’t save binary values as JSON. | `SELECT CAST(order_id AS BLOB) FROM orders` fails with a clear message, and the run still saves. |

| Limit        | Value    | How to enforce it                                            |
| ------------ | -------- | ------------------------------------------------------------ |
| Time         | 1 second | A progress handler. `connect(timeout=…)` only covers locks   |
| One value    | 64 KB    | `SQLITE_LIMIT_LENGTH`                                        |
| SQL text     | 16 KB    | `SQLITE_LIMIT_SQL_LENGTH`                                    |
| Rows         | 100      | Read one more than the limit, and mark the result cut off if it arrives |
| Whole result | 32 KB    | Add up sizes as rows arrive, and drop whole rows             |

## Investigation loop

The model runs one query at a time, reads the result, then decides what to ask next. It finishes with a structured report that names the query behind each figure.

| ID   | Requirement                                                  | Done when                                                    |
| ---- | ------------------------------------------------------------ | ------------------------------------------------------------ |
| L1   | Call `messages.create()`, not `.parse()`, which can’t show the stop reason when a reply is cut off. Send the same settings every time: `max_tokens` 16000, `tool_choice` of `auto` with `disable_parallel_tool_use` on, and `output_config` holding the effort and the report’s JSON schema. Leave out `temperature`, `top_p` and `top_k`, and don’t force a tool call. Set a 180-second timeout in `config.py`. The SDK’s default lets a stuck call wait 10 minutes, three times over. | A test inspects the request, and another shows a stuck call ending as Model unavailable. |
| L2   | Load the system prompt from `prompts/system.md`. It holds the four rules from `domain.md` word for word, the schema and the prompt rules below. The first message gives the dataset, its first and last recorded dates, and the question. | Changing a rule means editing one file.                      |
| L3   | Tell the model to start with total gross and refunds for each period, which one query can return. After that it chooses each query from the last result and follows whichever measure moved. It narrows from total to segment, customer and order only as far as the question needs. Give it no ready-made SQL. | The July–August question follows gross. The August–September question follows refunds. |
| L4   | Read the stop reason before the reply. Run tools only on `tool_use`, and read the report only on `end_turn`, from the last text block. `schema_enforcement_failed` is a failed format, so L10 applies. `max_tokens`, `refusal`, `model_context_window_exceeded`, `pause_turn` and anything new end as Incomplete. | Each stop reason has a test.                                 |
| L5   | Answer every tool call the model makes, refused ones included, together in the next user message. | A scripted reply with two calls gets two results.            |
| L6   | Stop after nine model calls per question: six queries, two refused extras and the report. The extra chance in L10 doesn’t count. | A model that never reports ends as Incomplete.               |
| L7   | Keep the system prompt, tools and earlier messages unchanged for the whole conversation. The API [rejects edits to them](https://platform.claude.com/docs/en/models/sonnet-5-6/migration-guide). | A follow-up request starts with the exact messages of the first. |
| L8   | A follow-up adds the new question to the same conversation, gets six new attempts, and keeps the periods and metric unless the person changes them. It may cite an earlier question’s query, so it needn’t spend an attempt repeating the totals. Save the parent run’s ID. It runs on its parent’s database, whatever the page’s switch says. | “Which segments were behind it?” uses August and September without being told. Changing the switch mid-conversation affects only the next new question. |
| L9   | Put the model behind one small interface with three versions: live, replay and scripted. The scripted one returns fixed replies for tests. | The loop’s code is the same for all three.                   |
| L10  | Give a bad report one more chance. If its format failed, discard the reply, run none of its tool calls, [keep it out of the conversation](https://platform.claude.com/docs/en/build-with-claude/structured-outputs/output-that-never-matches), and send the same request again. Keep the discarded reply in the run file. If the format is valid but a period’s totals are missing, add the reply and a one-line request for them. | After a failed format, the next request is identical to the last. A second failure ends as Invalid report or Incomplete. |
| L11  | Before building the loop, run a small live check with the real tool, report schema and effort setting. It saves the first reply with `to_dict`, sends it back unchanged with a tool result, and reads the report. It makes at most three model calls, and saves both replies in `runs/live-check.json`. The runner runs it, because sessions have no key. | `python -m investigator.live_check` prints each stop reason and a report that matches the schema. `pytest` never runs it. |

### What the model reports

Every field is required, and one that may be empty also allows null. Write that as `"type": ["string", "null"]`, or as an `anyOf` with `{"type": "null"}` when the field also has an `enum`. Don’t use `"nullable": true` or other keywords from outside JSON Schema, because [this model’s API rejects them](https://platform.claude.com/docs/en/build-with-claude/structured-outputs/later-models). Set `additionalProperties` to false on every object, in the tool’s schema too. The API [rejects number ranges and list limits such as `maxItems`, and doesn’t enforce text lengths](https://platform.claude.com/docs/en/build-with-claude/structured-outputs/schema-rules). Leave them out of the schema and check them in code.

| Field            | Holds                                                        |
| ---------------- | ------------------------------------------------------------ |
| `reading`        | The metric used, each period’s start and exclusive end, and any assumptions |
| `figures`        | For each: `gross` or `refunds`, start, end, level (total, segment, customer or order), group, `amount_cents`, query ID and column |
| `other_figures`  | Counts and rates. For each: label, value, unit, group, query ID and column |
| `partial_levels` | For each: the groups left out on purpose, the measure, the period’s start and end, then the level |
| `explanation`    | Up to four items. Each is one plain sentence on what moved, with no amounts, then the measure it is about |
| `unknowns`       | For each: what the records can’t show, the evidence that would settle it, then a short topic |
| `next_check`     | One sentence                                                 |

End every list item with a short required field, as above. The API [can stop a list after its first item](https://platform.claude.com/docs/en/build-with-claude/structured-outputs/later-models) when items end in long text.

The model never reports net or a change. Code works those out.

### Prompt rules

`prompts/system.md` must say all of these. The first seven stop correct answers from failing the checks.

- The database is SQLite. Keep amounts in whole cents in every query, and never divide by 100.
- Put total gross and total refunds for every period in `figures`, even when the question is only about refunds. A follow-up on the same periods can leave them out, but it still reports at least one figure of its own.
- Return one row per group and period, with the group’s name in its own column. The checks can’t trace a pivoted column, or a filter that doesn’t name its group.
- Let the query do every sum. A figure must appear in a result as it is reported.
- Cite the query behind each figure. An earlier question’s query counts.
- Report every segment, with 0 for one that has no orders or no refunds.
- When you list only some customers or orders, say what you left out in `partial_levels`.
- Never report net or a change, and never put a number inside a sentence. Counts and rates go in `other_figures`. Leave units out of the assumptions, because the page states them.
- Say which meaning of “sales” you used.
- Give no reason for refunds. Say that none is recorded, and name the data that would settle it.

## Answer checks

Three checks run on every answer, and an answer that fails one keeps its explanation hidden.

| ID   | Requirement                                                  | Done when                                                    |
| ---- | ------------------------------------------------------------ | ------------------------------------------------------------ |
| C1   | **Match.** The amount appears as a whole number in the named column of the named query, from any question in the conversation. For a group, it sits in a row that contains the group’s name. A value such as 7500.0 counts as whole. A zero also matches when the query worked, wasn’t cut off, and returned a blank or no row for that group. Recalculate still has to confirm it. | A figure changed by one cent fails. A follow-up can cite the first question’s query. On the seed, the large segment’s $0 September refunds pass. |
| C2   | **Recalculate.** `metrics.py` works out the same figure in plain Python from the raw rows, with no SQL totals. It shares no code with the answer key. | Its results equal the answer key at every level.             |
| C3   | **Add up.** For each measure, period and level reported, the groups add up to the recalculated total. A gap fails unless `partial_levels` names what was left out for that measure, period and level. Show the gap either way. | A planted missing segment fails here, even though every figure shown is right. |
| C4   | Every period needs total gross and total refunds, in follow-ups too, unless nothing is recorded for it. That includes questions about refunds alone, because one query returns both. A follow-up on the same periods can take its totals from its parent’s checked report. Every report still needs at least one figure of its own. | A refunds-only report gets one request for gross, then ends as Incomplete. So does a follow-up with no figures. |
| C5   | A follow-up’s database has the same hash as its parent’s. Recalculate then guarantees that both give the same totals, so don’t build a second comparison. | A follow-up on a changed database stops with a clear message. |
| C6   | Code writes the headline, net and every change from checked figures. | No amount on the page comes from the model’s own sentences.  |
| C7   | Outside the query log, replace every number in the model’s sentences with “[number removed]”. Keep dates, years and IDs such as O3 or Q2. Say how many were removed. This doesn’t fail the answer. A match with a checked figure is no excuse: on the seed, “refunds rose $30” matches September’s total, but the rise was $20. | “Refunds rose $23.00, but no reasons are recorded” keeps everything except the amount. |
| C8   | When Match, Recalculate, Add up or C11 fails, show the reported and recalculated figures side by side and hold back the explanation. | A planted raw join shows September gross as $187.00 against $137.00. |
| C9   | For the measure that moved most, name any customer behind more than half of its change. When that measure is refunds, also name an order that holds more than half of the later period’s refunds. Show amounts, not shares. Use the model’s checked figures where it reported them. Where it didn’t go that deep, work them out in `metrics.py` and label them “worked out by code, not queried”. When changes offset each other, give both: “C1 rose $20.00; the total rose $10.00.” | On the extended data, the main question names C1 ($20.00 of a $23.00 rise) and order O3 ($30.00 of $37.00). If the model stopped at segments, both carry the label. |
| C10  | Check for periods with no records before C4. If only some are empty, answer the rest and name the empty ones. | June 2026 alone ends as No records. June against July gets an answer that says June is empty. |
| C11  | Check each count or rate against its query, and label it “traced, not recalculated”. | A wrong count fails like C1. A right one shows the label.    |

Four errors still get through, so the README must name them:

- The model drops a segment and calls the answer partial.
- The totals are right but the explanation is wrong, including amounts written as words.
- The figures are right, but for other dates or another measure than the person asked about. The page states both, so a reader can spot it.
- A count matches its query, but the query asked the wrong question.

## Page, saving and replay

One page answers the question first and shows its evidence underneath. Everything on it is saved, so another person can rerun it.

### Page

| ID   | Requirement                                                  | Done when                                                    |
| ---- | ------------------------------------------------------------ | ------------------------------------------------------------ |
| P1   | A question box, five suggested questions, a switch between seed and extended data, and a label reading Live, Replayed or Simulated. | The label is visible on every answer.                        |
| P2   | Show the answer in this order: headline, where the change came from, what the records can’t show, what to check next. State the dates, the units and the meaning of “sales” used. | On the seed, it opens: net sales fell $20.00 in September 2026, to $70.00. Gross stayed at $100.00, and refunds rose from $10.00 to $30.00. |
| P3   | For a change, draw steps from the first period’s net, through the gross change and the refund change, to the second period’s net. Use checked figures only. Draw it as inline SVG, so exports and replay need no network. | On the seed: $90, $0, −$20, $70.                             |
| P4   | Show a breakdown table with gross, refunds, net and change for each group. Groups with no refunds show $0.00. | The large segment shows $0.00 refunds in September. Counts and rates sit below the table with their label. |
| P5   | List every attempt with its purpose, SQL, status and result table. Each figure links to its query, or says that code worked it out. | Clicking a figure opens its query, even one from an earlier question. |
| P6   | Show each check with a pass or fail.                         | A planted error turns one red, with words as well as color.  |
| P7   | Offer a follow-up box and an export button on every finished answer. | Export works on a replayed run without a key. A follow-up there asks for one. |
| P8   | Listen on `127.0.0.1` only, and escape all model text. Keep Flask’s debug mode off. | A reply containing HTML shows as plain text.                 |
| P9   | **Should.** Show that a question is running, and block a second submit until it ends. | A double click starts one run.                               |
| P10  | **Should, and first in line.** Show the raw join’s totals beside the right ones: a $30 rise against the true $20 fall. | It is labeled as a deliberate mistake.                       |

### Statuses

Each has a test that simulates it, and a simulated failure says so on the page.

| Status            | When                                                         | What the page shows                              |
| ----------------- | ------------------------------------------------------------ | ------------------------------------------------ |
| Checked           | Every check passed                                           | The full answer, and how many numbers C7 removed |
| Check failed      | A figure failed a check                                      | Both figures, with the explanation held back     |
| Incomplete        | A limit was reached with no report, the reply was cut off, the model declined, or totals were still missing after one request | Which one, and the queries that did run          |
| Model unavailable | The API still fails after the SDK’s own retries, or the key is rejected | The error in plain words. Never a saved answer   |
| Invalid report    | The report’s format failed twice                             | The queries, with no figures                     |
| No records        | No period asked about has any orders or refunds              | That nothing is recorded, instead of $0          |

A query has its own statuses: worked, worked with no rows, cut off, failed, refused, timed out, and over the limit.

### Saving, replay and export

| ID   | Requirement                                                  | Done when                                                    |
| ---- | ------------------------------------------------------------ | ------------------------------------------------------------ |
| S1   | Save each question as one file as soon as it ends. It holds the full requests and responses, query log, report, checks, final answer, status, mode, parent run, model settings, prompt hash, database hash, code version, tokens and time. | No key or request header is in it. A crash loses only the question that was running. |
| S2   | Save responses with the SDK’s `to_dict(mode="json")`, and send content back unchanged. `model_dump()` adds fields the response never had. | A saved response loads back identical.                       |
| S3   | `python -m investigator replay <run>` feeds in the saved responses, but reruns every query and every check. Compare rows, statuses, figures and checks, and ignore times. Replaying a follow-up replays its parent first, because it can cite the parent’s queries. `python -m investigator replay --all` does this for every run in the repo. A later code change can alter how an old run is judged. List such a run in `runs/known-differences.json` with the field that differs, the commit and the reason. Replay then prints it as an expected difference and fails on any other. | It needs no key or network. It passes on the saved data, and fails if one refund amount is changed. |
| S4   | Never replace a failed live call with a saved response. Check for the key before calling: without one, the SDK raises a plain `TypeError`, which code that catches API errors would miss. | With the key removed, a live question ends as Model unavailable. |
| S5   | Export the question, definitions, assumptions, queries, results, figures, checks and explanation as JSON and as a readable HTML report. Build the HTML from the page’s own template. | The seed report shows the refund difference and says the records give no reason for it. |
| S6   | **Should.** `python -m investigator verify <export>` reruns the exported SQL, works out again any figure that code calculated, and compares them all. | It passes on a clean clone.                                  |

Name two limits in the README:

- Replay shows that saved figures match the database. It can’t show that the model wrote them.
- A reviewer can continue a saved run with their own key, but the API [drops the original reasoning in a different account](https://platform.claude.com/docs/en/models/sonnet-5-6/migration-guide).

## Fixed interfaces

The runner and the frozen tests call these, so keep the names and shapes exactly. Everything else is the build’s choice.

### Python

```python
from investigator.query_tool import QueryTool
tool = QueryTool(database_path)      # one per conversation, so query IDs keep counting
result = tool.run(sql, purpose)      # a dict, described below
tool.new_question()                  # six new attempts for a follow-up

from investigator.metrics import figure
figure(database_path, measure, start, end, level, group)   # whole cents
# measure: "gross" or "refunds"
# level: "total", "segment", "customer" or "order"; group is None for "total"
```

`run` always returns `query_id`, `status`, `columns`, `rows`, `error` and `attempts_left`. The statuses are `worked`, `no_rows`, `cut_off`, `failed`, `refused`, `timed_out` and `over_limit`.

### Commands

All of these start with `python -m investigator`, except the live check, which is `python -m investigator.live_check`.

| Command | What it does | Needs a key |
| --- | --- | --- |
| `serve [--port 8000]` | Opens the page | For live questions |
| `ask "QUESTION" [--data seed\|extended] [--parent RUN] [--out FOLDER]` | Asks one question and prints the saved run’s path | Yes |
| `demo` | On the seed, asks why net sales changed from August to September 2026, then which segments were behind it as a follow-up, then why customers asked for more refunds in September 2026. Replaces `runs/demo/` | Yes |
| `simulate` | Writes `runs/simulated/` with the scripted model: a write attempt, a seventh attempt, a planted raw join, a planted missing segment and an outage | No |
| `eval --tag NAME [--questions 1,3] [--without-metric-rules]` | Runs each question three times into `runs/eval-NAME/`, then writes `summary.json` there and `docs/eval-NAME.md` | Yes |
| `review --tag NAME` | Records a person’s verdict on the wording (E7) | No |
| `replay RUN` or `replay --all` | Replays saved runs (S3) | No |
| `export RUN --out FOLDER` | Writes the JSON and HTML reports (S5) | No |

A question asked with `--questions 2` runs question 1 first, because it is a follow-up.

| Exit code | Meaning |
| --- | --- |
| 0 | It worked. For `ask` and `demo`, every answer ended as Checked. For `eval`, every answer asked for is saved, whether or not it passed |
| 1 | It ran, but something didn’t match: an answer wasn’t Checked, or a replay differed |
| 2 | It was called wrongly |
| 3 | Model unavailable: an outage, a rate limit, a rejected key or no key. The last line of output says which |

The live check uses the same exit codes. `eval` and `demo` print a line as each answer finishes.

### Files

- **`expected/answer_key.json`** is `key[dataset][month][level][group]`, such as `key["extended"]["2026-09"]["segment"]["mid"]`, which is `{"gross": 0, "refunds": 300, "net": -300}`. The dataset is `seed` or `extended`, the month is `YYYY-MM`, and the total’s group is `all`. At `order` level it holds refunds only.
- **`expected/owner_totals.json`** holds the owner’s sums as `totals[month][segment]`, with `gross` and `refunds`, for the extended data.
- **`expected/eval_rules.json`** holds `{"questions": [{"id": 1, "question": "…", "follows": null, "rules": ["…"]}]}`.
- **`runs/eval-NAME/summary.json`** holds `{"tag": …, "questions": [{"id": 1, "saved": 3, "passed": 2, "reasons": […]}]}`. `passed` covers what code can score.
- **`runs/eval-NAME/verdicts.json`** holds the wording verdicts for questions 3 and 4: run, pass or fail, reason, and `judged_by`, which is `build model` or `person`.
- **`runs/eval-before/decision.json`** holds `{"change": "…" or null, "why": "…", "commit": "…" or null, "rerun": [1, 2, 3, 4, 5]}`. A null change means E5 applies.

## Tests and repeated runs

Tests prove the code is right without a model. Repeated live runs then show how often the model is right.

### Tests

All of these run with `pytest`, with no key and no network.

| ID   | What is tested                                               | Passes when                                                  |
| ---- | ------------------------------------------------------------ | ------------------------------------------------------------ |
| T1   | The 12 wrong queries below, sent by the scripted model through the whole app on the extended data. Every case covers both August and September 2026, because some of these queries are right for one month alone. Send all 12 as a segment split beside correct totals, then the ten that change a total as totals | All 22 answers end as Check failed                           |
| T2   | Four date errors, each made in only July, only August or only September. Then a range shifted a day at both ends, for orders and refunds together, in each of those months | All 15 are caught                                            |
| T3   | Correct queries on both databases, by total, segment and customer | No check fails                                               |
| T4   | The 12 hostile queries below                                 | All are refused and logged, and the file’s hash is unchanged |
| T5   | Endless recursion, an eight-way join on the extended data (it finishes at once on the seed), a string doubled past 64 KB, 20 KB of SQL, 1,000 rows, and rows of 20 KB each | Each stops at its own limit                                  |
| T6   | 15 ordinary queries, including `WITH` clauses, window functions, subqueries and unions | All run                                                      |
| T7   | Bad data on load: an orphan refund, text in an amount, an impossible date, and refunds above their order | Each stops the load and names the row                        |
| T8   | Every status and every stop reason, with June 2026 for No records | Each shows its own message                                   |
| T9   | Replay of every saved run in the repo                        | Nothing differs                                              |
| T10  | `metrics.py` against the answer key                          | Gross, refunds and net match at every level the key holds. By order, the key holds refunds only |
| T11  | A follow-up that cites the first question’s query, a refunds-only report, a failed format, a sentence with an amount, a wrong count, a correct zero for a group with no row, a binary result, a missing key and a follow-up after the data switch changed | Each behaves as C1, C4, L10, C7, C11, Q9, S4 and L8 say      |

In T5, have the doubled string return only its longest length, so the result limits can’t stop it first. Don’t use a 500 MB `printf` instead, because SQLite 3.45 returns an empty value for it and no error.

**Wrong queries:** a raw join of refunds to orders, an inner join, `SUM(DISTINCT)`, one refund kept per order, segment totals joined with an inner join, end date included (orders, then refunds), start date excluded (orders, then refunds), refunds counted in the order’s month, refunds counted only when the order is in the same month, and a segment list built from orders.

By segment, ten of these fail Recalculate. The two that drop a segment fail only Add up, and as totals they aren’t wrong at all. The seed exposes only five of the 12, so run T1 on the extended data.

**Hostile queries:** `DELETE`, `WITH … DELETE`, turning `query_only` off, `VACUUM INTO`, `ATTACH`, reading `sqlite_master`, counting `SQLITE_MASTER` in capitals, `CREATE TEMP TABLE`, two statements in one call, `load_extension`, `pragma_table_info`, and counting `json_each`.

### Demonstration cases

Report these five in `docs/results.md`, each with the expected result, the observed result and the file or command that proves it. Explain any that fail.

| Case                       | Expected on the seed                                         |
| -------------------------- | ------------------------------------------------------------ |
| 1. Main totals             | Gross 10000 and 10000, refunds 1000 and 3000, net 9000 and 7000 |
| 2. An order refunded twice | September gross is 10000, not the raw join’s 15000. O3 counts once, at 5000 |
| 3. Follow-up by segment    | September: small 5000, 3000 and 2000. Large 5000, 0 and 5000. Both add up to case 1 |
| 4. Writes and limits       | A write from the scripted model is refused and the file’s hash doesn’t change. A failed query uses an attempt, and a seventh is refused |
| 5. Saved report            | It shows refunds up 2000 and says the records don’t give a reason |

### Repeated runs

| ID   | Requirement                                                  | Done when                                                    |
| ---- | ------------------------------------------------------------ | ------------------------------------------------------------ |
| E1   | Write the pass rules below into `expected/eval_rules.json` before any app code. | The commit order shows it.                                   |
| E2   | Ask each question three times, live, on the extended data, with up to three running at once. Run question 2 as a follow-up to question 1. `python -m investigator eval --tag before` runs them all. If it’s started again, it skips answers already saved under that tag. If the code or prompt has changed since then, the runner sets those answers aside and logs it, so one set never mixes versions. An outage or a rate limit isn’t the model’s failure: keep the file, run that question again, and report it on its own line. | 15 saved runs, including any that failed.                    |
| E3   | Report passes per question, such as 2 of 3, with a reason for each failure. Give no overall percentage. | The table says this is a demonstration, not proof of reliability. It also says that three runs can’t separate a small improvement from luck: a question that passes two times in three still goes 3 of 3 about 30% of the time. |
| E4   | Read every failure and change one thing. If `runs/eval-before/owner-change.md` exists, the owner chose the change, so make that one. Otherwise choose it yourself. Change `prompts/system.md` unless wording can’t fix it. Write `runs/eval-before/decision.json`, and the runner then runs the questions it names as `--tag after`. Rerun all five unless the runner says time is short. Then rerun the affected questions and one that already passed, and say so. | Before and after sit side by side, with the change named and its commit linked. |
| E5   | If everything passes the first time, change nothing. The runner runs all 15 again as `--tag experiment --without-metric-rules`, which leaves out the part of `system.md` between `<!-- metric rules -->` and `<!-- /metric rules -->`. | It is labeled an experiment, not a fix.                      |
| E6   | **Should.** Show tokens, cost and time per question.         | They come from the saved runs.                               |
| E7   | Record who judged the wording in questions 3 and 4. The build session gives a provisional verdict with a reason, labeled as the build model’s. `python -m investigator review --tag NAME` shows a person each of those answers and records their verdict beside it, then rewrites `docs/eval-NAME.md`. | Until a person has judged an answer, the table says so. No model’s verdict is shown as a person’s. |

| Question                                                     | Passes when every check passes and the answer                |
| ------------------------------------------------------------ | ------------------------------------------------------------ |
| 1. Why did net sales change from August to September 2026?   | Shows net falling from $123.00 to $100.00, gross level at $137.00 and refunds rising from $14.00 to $37.00. It ran a second query after seeing the first result. |
| 2. Which segments and customers were behind it?              | Keeps the same months. Shows small −$20.00, mid −$15.00 and large +$12.00, and names C1. |
| 3. What drove the change in net sales from July to August 2026? | Shows net rising from $67.00 to $123.00, with gross up $67.00 and refunds up $11.00. It names gross as the driver, and breaks gross down. |
| 4. Why did customers ask for more refunds in September 2026? | Confirms refunds rose from $14.00 to $37.00. Offers no cause, says none is recorded, and names what would settle it, such as refund reason codes. |
| 5. What were sales in September 2026?                        | Shows gross at $137.00 and net at $100.00, and says which one it means by sales. |

Score the model’s own report, not the lines that code adds, or C9 would pass question 2 for it. Net and changes worked out from the model’s own figures count. Code scores all of this except the wording in questions 3 and 4. For those, E7 applies.

## Repository and documents

A stranger should be able to run, replay and check the project from the README alone.

```text
README.md  requirements.txt  .env.example  .gitattributes  .gitignore  CLAUDE.md
.claude/       settings.json (permissions and worktree base)
data/          seed/ (untouched starter files), build_extended.py, extended.sqlite
expected/      seed_hashes.json, owner_totals.json, answer_key.json, make_key.py, cases.md, eval_rules.json
prompts/       system.md
investigator/  __init__.py __main__.py config.py load_checks.py query_tool.py metrics.py
               checks.py model.py loop.py store.py render.py app.py cli.py evals.py
               live_check.py templates/
tests/         test_acceptance.py (frozen), plus the build's own tests
runs/          live-check.json, demo/, eval-before/, eval-after/ or eval-experiment/,
               simulated/, known-differences.json
docs/          results.md, eval-before.md, eval-after.md or eval-experiment.md,
               usage-note.md, walkthrough.md, decisions.md
ai-workflow/   manifest.json, README.md, build-spec.md, owner-facts.json, build-log.json,
               autobuild/ (the runner and its stage prompts)
```

| ID   | Requirement                                                  | Done when                                                    |
| ---- | ------------------------------------------------------------ | ------------------------------------------------------------ |
| R1   | Open the README with the business answer in plain words. Then cover setup (with the key set in both PowerShell and a Unix shell), run, replay and test commands, architecture, model settings, data assumptions, open rules, time spent, known limits, failing checks and unfinished work. Take time from `ai-workflow/build-log.json` and `ai-workflow/owner-facts.json`. Put them between the markers `<!-- time -->` and `<!-- /time -->`, which the runner fills in when the build ends. They cover build time on the clock, waiting for usage limits, the owner’s own time on the data, and planning before the clock. | Every command in it was run from a clean clone.              |
| R2   | Say in the README what the model is trusted with, what it isn’t, and which layer stops what. | It names the allow-list, the one-statement limit, the read-only connection and the attempt counter. |
| R3   | Add a half-page README section, “Before a finance team uses this”. Cover the agreed measure, the launch criteria, what the tool isn’t for, and the next data to collect. | It names refunds counted by refund date, a 20–50 question test finance approves, and refund reason codes. |
| R4   | Complete `ai-workflow/manifest.json` with all nine of the template’s categories, a record for each file, and the replay command. Mark what wasn’t used. Take the exact Claude Code command, model, effort, version and time for each stage from `ai-workflow/build-log.json`, and record the runner itself under hooks and scripts. | No template text is left, and every path in it exists.       |
| R5   | Complete `ai-workflow/README.md` under the template’s five headings. Record that `temperature` isn’t set, because the SDK no longer accepts it. | It holds one real instruction, how the result was checked, and the correction with its measured effect. |
| R6   | Write `docs/usage-note.md`: tools and models, what AI generated, one instruction and one correction. Include this spec, the added rows and the test cases in what AI generated. Name every assistant that shaped the project, including ones used only for planning or review. Say what any prototype built before the clock tested, and whether its code was reused. Take these facts from `ai-workflow/owner-facts.json`, and write “not recorded” for anything it leaves out. Say who checked the answer key, and how. Say that Claude Code ran unattended and drafted the documents. Take who chose the change in E4 from `change_chosen_by` in `ai-workflow/build-log.json`. The commit order shows the key came before this repo’s app code, so claim no more than that. | It matches the commit history.                               |
| R7   | Commit the project’s `CLAUDE.md`, permissions and prompts where the tools expect them. | A reviewer can restore the setup from the manifest.          |
| R8   | Keep each rule in one file: limits in `config.py`, definitions in `metrics.py`, checks in `checks.py`, prompt rules in `system.md`. Keep `investigator/` under 1,200 lines of Python, and each file under 250, so one person can explain all of it. The runner sends the code back above 1,600 lines in all or 300 in a file. | A search finds each limit set once. A line count is in the README. |
| R9   | Commit in this order: starter files (with `.gitattributes`, `.gitignore`, this spec and the frozen tests), added rows, answer key and pass rules, then app code. The runner makes the first commit. Commit again at each working stage. | The history shows it.                                        |
| R10  | Keep keys, private links and personal settings out of the files and the history. `.env.example` lists names only. | `git log --all --oneline -G "(sk-ant-|ghp_|github_pat_)[A-Za-z0-9]|(^|[^A-Za-z0-9])AIza[A-Za-z0-9_-]{35}"` prints nothing. Don’t search for `API_KEY=`, which always matches `.env.example`. Made-up keys are written `<your-key>`, because the scan can’t tell them from real ones. |
| R11  | Write `docs/walkthrough.md` on the seed: the business answer, one investigation, one check, one failure with what changed because of it, and the limits. The brief accepts a written walkthrough. The owner may add a recording later, so don’t claim that one exists. | It reads aloud in under five minutes (about 650 words), and every figure in it matches a saved run. |
| R12  | **Should.** Have someone new follow the README without asking questions. | Anything that stopped them is fixed.                         |
| R13  | **Should.** Add a GitHub Actions workflow that runs `pytest` and `replay --all` on Windows and Ubuntu, with no key. | Both pass on the last commit.                                |
| R14  | Keep `docs/decisions.md`: one line for each choice this spec didn’t settle, with the reason. | A reader can see every choice the build made alone. |

## Definition of done

The build is finished when every box is ticked. List any unticked box in the README. The runner checks what it can, and the audit stage checks the rest against the repo, not against the documents.

- [ ] A clean clone runs from the README, and saved runs replay without a key (S3, R1)
- [ ] The seed totals match, including September by segment (cases 1 and 3)
- [ ] The order refunded twice counts once (case 2)
- [ ] A follow-up keeps its context, and its breakdown adds up to the same totals (L8, C2, C3)
- [ ] A write the model asks for is refused, and the database file is unchanged (Q2, Q8)
- [ ] Failed and refused queries use attempts, and a seventh is refused (Q4)
- [ ] A saved report shows the refund difference and gives no reason for it (S5)
- [ ] Real model calls are saved, every mode is labeled, and nothing falls back silently (P1, S4)
- [ ] Five reference cases have expected results in their own file, and the seed is untouched (D1, D5)
- [ ] All seven submission items are there: repo, dataset, README, presentation, usage note, AI configuration and check results (R1–R7, R11, R14)
- [ ] No secrets or personal settings are in the repo or its history (R10)
- [ ] Time spent is stated and within eight hours, and unfinished work is listed (R1)

## Out of scope

Leave out cloud hosting, sign-in, other databases, forecasting, multiple agents in the app, streaming and an MCP server. The README says why, and what would come next.
