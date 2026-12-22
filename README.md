# Business Data Investigator

## What changed in September 2026

**Net sales fell by $20.00, from $90.00 in August to $70.00 in September.** Customers bought as much as before. More money went back as refunds.

| | August 2026 | September 2026 | Change |
| --- | --- | --- | --- |
| Gross sales | $100.00 | $100.00 | $0.00 |
| Refunds | $10.00 | $30.00 | +$20.00 |
| **Net sales** | **$90.00** | **$70.00** | **−$20.00** |

- **Where it came from:** one customer, C1, in the small segment. All $30.00 of September's refunds were on their order O3, in two parts: $20.00 and $10.00. The large segment had no refunds in either month.
- **What the records can't show:** why the customer was refunded. They hold amounts and dates, not reasons. They also stop on 21 September, so the month may not be complete.
- **What to check next:** the return or support notes for order O3.

These figures come from the small, made-up data supplied with the exercise. A Claude model found them, and code checked each one against the raw records. The saved answers are [1-net-sales](runs/demo/1-net-sales.json) and [3-refunds](runs/demo/3-refunds.json).

## What this project is

A local app where a person asks why sales changed. A Claude model investigates through a read-only SQL tool. Code then checks every figure before the page shows it.

| To see | Read |
| --- | --- |
| A five-minute tour | [docs/walkthrough.md](docs/walkthrough.md) |
| Expected and observed results, and the live runs before and after one change | [docs/results.md](docs/results.md) |
| How AI was used, and what the owner did | [docs/usage-note.md](docs/usage-note.md) |
| Each choice the build made alone | [docs/decisions.md](docs/decisions.md) |
| The AI setup | [ai-workflow/README.md](ai-workflow/README.md) |

## Set up

You need Git and Python 3.11 or later. The steps below were run in clean clones on Windows with Python 3.13 and on Ubuntu with Python 3.14. They haven't been tried on macOS. Run every command from the repository's folder.

**Windows, in PowerShell**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

If PowerShell blocks the second line, run `Set-ExecutionPolicy -Scope Process RemoteSigned` and try again.

**macOS or Linux**

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

**The API key.** Only new questions need one. Everything else works without it. The app reads the key from the environment and doesn't load a `.env` file.

```powershell
$env:ANTHROPIC_API_KEY = "<your-key>"
```

```sh
export ANTHROPIC_API_KEY="<your-key>"
```

## Run

**Without a key**

| Command | What it does |
| --- | --- |
| `python -m investigator serve` | Opens the page at <http://127.0.0.1:8000>. Saved answers work without a key. Stop it with Ctrl+C |
| `python -m investigator replay --all` | Replays every saved run, and reports any difference |
| `python -m investigator replay demo/2-segments` | Replays one run, after the run it follows |
| `python -m investigator export demo/3-refunds --out reports` | Writes a saved answer as an HTML and a JSON report |
| `python -m investigator simulate` | Writes `runs/simulated/` again: a write attempt, a seventh query, two planted mistakes and an outage |
| `python -m investigator review --tag after` | Lets a person judge the wording of saved answers |
| `python -m pytest -q` | Runs the tests |

**With a key.** These call the API, which costs money.

| Command | What it does |
| --- | --- |
| `python -m investigator ask "What were sales in September 2026?"` | Asks one question. Add `--data extended` for the larger data, or `--parent RUN` for a follow-up |
| `python -m investigator demo` | Asks the three demo questions again, and replaces `runs/demo/` |
| `python -m investigator eval --tag mine` | Asks the five test questions three times each |
| `python -m investigator.live_check` | Checks that the API accepts the app's settings |

A command exits with 0 if it worked, 1 if something didn't match, 2 if it was called wrongly and 3 if the model was unavailable.

## How it works

```mermaid
flowchart LR
    Q["Question"] --> L["Investigation loop<br/>six queries at most"]
    L <--> M["Model<br/>live, replayed or simulated"]
    L <--> T["Read-only query tool"]
    D[("SQLite file")] --> T
    L -- "report" --> C["Answer checks"]
    D -- "raw rows" --> R["Recalculation<br/>in plain Python"] --> C
    C --> P["Page, saved run and reports"]
```

1. The model runs one query, reads the result and decides what to ask next.
2. It sends a structured report that names the query behind each figure.
3. **Match** finds each figure in that query's result. **Recalculate** works it out again from the raw rows. **Add up** compares each breakdown with its total. A count or rate is only traced to its query, so an amount of money listed as one fails.
4. Code writes the headline, net sales and every change. If a check fails, the page shows both figures and holds back the explanation.

`investigator/` has 1,598 lines of Python in 19 files, and the longest has 153. Limits are in `config.py`, definitions in `metrics.py`, checks in `checks.py`, and the model's rules in `prompts/system.md`.

### What the model is trusted with

**Trusted with:** choosing which queries to run, deciding what to look at next, and explaining in words what moved.

**Not trusted with:** the final word on any figure, working out net or a change, writing to the data, or giving a reason for refunds. Numbers in its sentences are removed.

| Layer | What it stops |
| --- | --- |
| The allow-list | Anything but reading the three tables. It refuses writes, attached files, temporary tables and SQLite's own tables |
| The one-statement limit | A second statement after a harmless one, such as `SELECT 1; DELETE FROM refunds` |
| The read-only connection | A write to the database file, even if the allow-list missed it |
| The attempt counter | A seventh query. Failed and refused queries count too |
| Time and size limits | A query that runs too long or returns too much |
| The answer checks | An amount that is wrong, untraceable or missing a group |

### Model settings

| Setting | Value |
| --- | --- |
| Model | `claude-sonnet-5-6`. Set `MODEL_ID` in the environment to use another |
| Effort | `medium` |
| Output limit | 16,000 tokens |
| Timeout | 180 seconds for each try |
| Calls for one question | Nine at most, plus one more chance at a bad report |
| Temperature | Not set, because the SDK no longer accepts it |

The answers are labeled Live, Replayed or Simulated. If a live call fails, the app says so and never shows a saved answer instead.

## Data and assumptions

- **Seed data:** the starter pack's `tasks/data/` files, kept unchanged in `data/seed/`. It covers August and September 2026. The app uses this by default.
- **Extended data:** `data/extended.sqlite` adds three customers, nine orders and five refunds, so that date and grouping mistakes show up. `data/build_extended.py` makes it.
- **Answer key:** `expected/answer_key.json`, worked out separately and committed before the app code. The project owner added up 24 of its totals by hand, and they match. The [usage note](docs/usage-note.md) says how.
- **The rules** are in `data/seed/domain.md`. Gross counts an order on its order date. A refund counts on its own date, so it can fall in a later month than its order. Net is gross minus refunds, and can be negative.
- Amounts are kept in whole US cents and shown in dollars. Dates are UTC.

### Open rules

`data/seed/domain.md` leaves four things open. This is the reading chosen for each.

| What the rules don't say | Reading chosen |
| --- | --- |
| What “reported sales” or plain “sales” means | Net sales, with gross always shown beside it |
| Whether a customer's segment can change | It is fixed, because the table holds one value |
| Whether a refund can be dated before its order | The load warns and continues. No supplied or added row does this |
| How to treat a month the data only partly covers | Show it, and say which dates are covered |

## Before a finance team uses this

**Agree the measure.** Finance should confirm that “sales” means net sales, and that refunds are counted by refund date. A September refund on an August order then lowers September, not August. If the finance reports do it differently, the two won't match.

**Agree when it is ready.** We suggest all of these:

- A test of 20–50 questions that finance writes and approves, each with a known answer, asked several times.
- No wrong figure shown as checked. One is enough to stop the launch.
- A person in finance has judged the wording, and no answer gives a cause that the records don't hold.
- The totals match the finance system for at least one closed month.

**What it isn't for.** Don't use it for statutory reporting, forecasts, or decisions about a single customer. It can say where a change came from. It can't say why customers acted as they did.

**Collect this next:**

- Refund reason codes. They would answer the question this data can't.
- The date a refund was requested, as well as the date it was made.
- Segment history, if customers can move between segments.
- A marker for when a month is closed and complete.

## Time spent

All of this counts toward the eight hours allowed, planning included. The figures come from [build-log.json](ai-workflow/build-log.json) and [owner-facts.json](ai-workflow/owner-facts.json).

<!-- time -->
| Time | Spent |
| --- | --- |
| Planning with AI help: the build spec, the frozen tests, the stage prompts and the build runner | 4 h 30 min |
| Owner’s own work on the data | 10 min |
| The build: Claude Code sessions, checks and live runs | 1 h 54 min |
| Owner’s review: choosing the change, judging answers and checking the documents | not recorded |
| **Total, of the 8 hours allowed** | **6 h 34 min** |
| Not counted: waiting for usage limits and outages | 0 min |
<!-- /time -->

The planning figure was first saved as 6.5 hours, and changed to 4.5 before the first stage ran. The reason is not recorded.

## Known limits

**Four kinds of error still get through the checks:**

- The model drops a segment and calls the answer partial.
- The totals are right but the explanation is wrong, including amounts written as words.
- The figures are right, but for other dates or another measure than you asked about. The page states both, so check them.
- A count matches its query, but the query asked the wrong question.

**Replay has two limits:**

- It shows that the saved figures match the database. It can't show that the model wrote them.
- You can continue a saved run with your own key, but the API drops the model's original reasoning in a different account.

**Others:**

- Fifteen live answers per set is a demonstration, not proof of reliability.
- Two of the latest answers suggest checking for a duplicate refund, which comes close to guessing at a reason. [docs/results.md](docs/results.md) has the details.
- One very slow step inside SQLite can run past the 1-second limit. A deliberately slow query took about 2 seconds.
- When a report's format is wrong, the model gets one more try but isn't told what was wrong.
- The page doesn't show that a question is running, and a double click asks twice.
- No live question has been asked since the final audit, which changed the checks and how a damaged reply is handled. Every saved answer was judged again by the new checks, with the same result.

## Failing checks

None. All 524 tests pass, and all 38 saved runs replay without a difference. Of the first 15 live answers, 8 failed. After one change to the prompt, none of the next 15 did.

## What doesn't meet the spec, and unfinished work

- **The code is longer than planned.** The spec asks for under 1,200 lines in `investigator/`, and it has 1,598.
- **No person has judged the wording** of the answers to questions 3 and 4. The verdicts so far are the build model's, and provisional.
- **The GitHub workflow hasn't been seen to run.** Its commands passed in clean clones on Windows and Ubuntu.
- **Not built, all optional:** a `verify` command for exported reports (S6), a sign that a question is running (P9), and tokens, cost and time in the evaluation reports (E6).
- **Nobody new to the project has followed this README yet** (R12).
- **The live check hasn't run again since it changed.** It now answers the model through the real query tool.

In the spec's definition of done, one box is still open. The total time isn't final, because the owner's review time is not recorded.

## Left out on purpose

These were ruled out to keep the project small enough for one person to explain and check in eight hours.

| Left out | Why |
| --- | --- |
| Cloud hosting and sign-in | It is a local demo for one person, and the data is made up |
| Other databases | One small SQLite file is enough to show the checks |
| Forecasting | The app explains what happened. A forecast can't be checked against the records |
| Several agents, or an MCP server | One model with one tool answers the questions |
| Streaming | An answer isn't shown until it has been checked |

**What would come next:** refund reason codes in the data, then the test questions that finance approves. After that, a read-only connection to the real sales records, with sign-in before anyone shares it.
