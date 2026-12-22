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

## Stage 4: investigation loop, answer checks, saving and replay

- **A run is a plain dict and the only state.** A follow-up rebuilds its conversation and query log from the saved runs before it, so it works the same after a restart, from a command and in a replay.
- **A run's ID is its path under `runs/`, such as `demo/1-net-sales`.** Evaluation sets repeat file names, so a bare name could find the wrong parent.
- **Follow-ups and replays send the settings of the saved request, not today's.** The API rejects a changed prompt in mid-conversation, and a later prompt change can't alter how an old run replays.
- **A follow-up needs a parent that ended with a report.** After a refusal or an outage there is no finished conversation to continue. It borrows totals only from a parent that ended as Checked.
- **The one extra chance covers both kinds of bad report.** A failed format followed by missing totals ends as Incomplete, not in a third try.
- **An empty list of periods, or one that doesn't end after it starts, counts as a failed format.** The schema can't say either.
- **A request the API rejects ends as Incomplete with exit code 1.** It is a mistake in the app, and Model unavailable would tell the runner to wait and try again.
- **If the database file changes while a question runs, the question ends as Incomplete.** Its queries may have read two versions.
- **Match accepts a zero from any complete query that has the named column.** A grouped query often returns August but no September row for a group, and Match can't tell which row is which month. Recalculate still has to get zero.
- **“Counts and rates” is a fourth check, listed only when a report has some.** The other three always run.
- **A failed answer holds back all of the model's sentences, not only the explanation.** What to check next could rest on the wrong figure too.
- **The headline compares the first and last period that hold records.** If periods overlap, it states each one and gives no change.
- **A customer is named only when it moved in the same direction as the total.** If it moved further than the total did, both changes are given. The order line appears only when refunds moved most.
- **A period longer than a day gets a warning when all its records fall on one day.** That covers October and leaves the seed's September alone. Every period also states its first and last recorded date.
- **A four-digit number counts as a year only within a year of the records, or if a period with nothing recorded starts in it.** The audit narrowed this. On the seed, “refunds rose by 2000” is an amount. “14 orders” after a month is a count, not a day.
- **The prompt adds three rules of its own.** A question that says something changed but names one period is compared with the period before it. A “why” question looks at least one level below the total. A question about which groups moved net sales reports gross and refunds for each.
- **Replay compares statuses, rows, the report, figures, checks, the table, the database hash and the number of model calls.** It ignores times, SQLite's error texts, which differ between versions, and the wording of lines that code writes. Since the audit, it compares the amounts in those lines. A listed difference also covers the parts of its field.
- **`replay --all` fails when there is nothing to replay.** An empty folder proves nothing.
- **`demo` keeps the last answers until it has a new one.** Running it without a key would otherwise delete the saved demo.
- **`code_version` is the last commit that changed `investigator/` or `prompts/`.** Commits that only save runs don't change it.
- **`answer.py` and `simulate.py` aren't in the spec's layout.** What code writes from checked figures is separate from the checks, and the prepared replies serve both `simulate` and the tests.

At the end of this stage, `investigator/` had about 1,550 lines, over the 1,200-line aim. Stage 5 says where it stands now.

## Stage 5: page, statuses, export and evaluation

**The page**

- **Opening a saved answer replays it.** The label then says Replayed, and every query and check has just run on the data here. Only the page that follows a new question shows the saved file as it is, labeled Live.
- **A replay of a simulated run says that it was simulated.** “Replayed” alone would hide that no model wrote the replies.
- **An export keeps the label of the saved answer, with the date it was asked.** The export is of that answer, not of the replay.
- **The step chart counts a rise in refunds as a minus.** That is how it moves net, and the caption says so.
- **A dash in the breakdown means the model didn't report that amount.** Showing $0.00 would claim something nobody checked.
- **A suggested question sets the data switch too.** July is only in the extended data.
- **An answer without a report offers “ask again” in place of the follow-up box.** There is no conversation to continue.
- **The page refuses a form sent from another site, and any address except this computer's.** Listening on `127.0.0.1` alone wouldn't stop another open tab from spending the owner's credit.
- **The page opens only what is under `runs/`.** A command can still name any path.
- **The JSON export leaves out the raw report and the API messages.** They hold the model's sentences before their numbers were removed, and the explanation of a failed answer. Since the audit, it leaves out the raw labels of counts for the same reason. The saved run keeps both.
- **Queries start closed, and a link to one opens it.** That needs a few lines of script. Without it, the link still goes to the right query.

**The evaluation**

- **Three workers each ask every question once, with question 2 last.** That gives three at once, and the first answers are ready before a follow-up needs one.
- **A follow-up takes the same repeat of question 1, or another repeat if that one has no report.** If none has one, question 2 can't be asked and the command exits with 1.
- **A run's ID is worked out from the text of its path, without asking Windows about the file.** `Path.resolve()` sometimes returned the long `\\?\` form while another worker was saving, about once in 1,400 saves. The run then had a full path as its ID, which no other computer could replay. The runner's tests found it.
- **An API error is saved as `4-1-error-1.json` and doesn't count as an answer.** The command stops, and running it again asks only what is missing. With no key, nothing is saved.
- **A request the API rejects makes `eval` exit with 1.** It is a mistake in the app, so counting it as a wrong answer would blame the model.
- **“Shows net” means that the report gives both gross and refunds as the answer key has them.** Net follows from those two, and the model never reports it.
- **“Names customer C1” needs C1 in the explanation.** A row in a table of every customer doesn't say who was behind the change.
- **“Says which one it means by sales” needs an assumption that says “net”.** The page always states the meaning, but code writes that line.
- **`review` doesn't show the build model's verdict.** A person should judge the answer first.

**Making room**

- **The report schema, the tool and the simulated replies are JSON files beside the code.** They are data. What the API is sent is the same, byte for byte.
- **The sentences that code writes are in `templates/wording.txt`.** All the wording is then in one folder. The saved runs give the same answers as before.
- **`files.py` holds the one way to read and write a file.** It isn't in the spec's layout.
- **The live check now answers with the real query tool.** Stage 2 worked the totals out in code because the tool didn't exist yet. It hasn't run against the API since this change, though its tests pass. Its prompt moved to `prompts/live-check.md`.

### Known issues

- `investigator/` has 1,599 lines of Python, over the 1,200-line aim and just under the runner's limit of 1,600. No file is over 170. The templates and JSON files come on top: about 750 lines. Any later stage that adds code has to remove some first.
- The page doesn't show that a question is running, and a double click asks twice. That is P9, which is marked Should.

## Stage 6: one change after the first live answers

- **The change is one line in `prompts/system.md`: give at most four items in `explanation`.** The owner chose it in `runs/eval-before/owner-change.md`. `runs/eval-before/decision.json` holds the evidence, and the commit is `9dbf6d6`.
- **My reading of the 15 runs agrees with the owner's.** All 8 failures have that one cause. Two more answers, 2-2 and 4-1, also broke the limit in their first report, then met it in the second. So 10 of the 12 answers to questions 1 to 4 ran into it.
- **The rejected reports were run through the checks afterwards, to look for a second cause.** All 18 pass every check and every rule that code scores, so the item limit was hiding no other failure. A throwaway script did this, and nothing from it was saved as an answer.
- **An answer that ended without a report fails the wording rules.** The reader saw no explanation, so it can't name a driver or say that no cause is recorded. This covers 3-1, 3-2, 3-3 and 4-3. Each reason says what the rejected reports held, because their wording was sound.
- **A test checks that the prompt states the same limit as `config.py`.** The number is now in both places, and this mismatch is what caused the failures.
- **The saved simulated runs keep the earlier prompt.** Their replies are prepared, so the prompt can't affect them, and they still replay.

### Known issues

These came up while reading the runs. None was changed, so that the effect of the one change can be measured.

- After a failed format, the model gets the same request again and isn't told what was wrong. L10 asks for that. Of the 10 answers that broke the item limit, only 2 met it on the second try.
- All three answers to question 2 follow answer 1-1, because 1-2 and 1-3 ended without a report. They share one first answer, so they are less independent than three separate conversations. If the second set has more first answers to follow, its question 2 isn't an exact match for this one.
- Answer 5-1 lists something under “what the records can't show” that they can: which September refunds belong to earlier orders. No check covers that.
- Answer 4-2 suggests checking that a refund on O3 isn't a duplicate. The prompt says not to suggest a possible reason, and this comes close.
- Answer 4-1 says that O3 has “more than one refund”. The prompt rules out counts in words, and the number filter only finds digits.

## Stage 7: optional extras

**P10, the raw join beside the right totals**

- **It has a page of its own at `/raw-join`, linked from the first page.** Wrong figures then never share a page with an answer. The page is labeled “Deliberate mistake”, and the wrong side of the table says “wrong on purpose”.
- **The wrong query really runs, on the seed, each time the page opens.** It goes through the same limits and allow-list as the model's queries. The right totals come from `metrics.py`, so neither side is typed in.
- **It uses the seed, because the $30 rise and the $20 fall are the seed's figures.** The simulated raw join is on the extended data, where September gross is $187.00 against $137.00. The page links to it, to show the check catching the mistake.
- **The query is in `investigator/raw_join.sql`, and the function that runs it is in `simulate.py`.** That module already holds what is prepared to show a failure. A test sends the same query as an answer, and it ends as Check failed.

**Making room**

- **Room was made before anything was added, because the code was one line under the runner's limit.** The reasons for a cut-off reply moved to `templates/wording.txt`, and one function now writes every amount. The rest is small repetition. All 115 pages and exports of the saved runs stayed the same, byte for byte.

**Tests**

- **Two export tests quoted the first recording of the demo, and failed after it was recorded again.** They now compare the export with the saved run. They still need a sentence that says no reason is recorded.
- **The test for a path outside `runs/` follows redirects.** On Linux such a path starts with `/`, and Flask redirects `//` to `/` before the page answers 404. The page never opened the file. Running the tests on Ubuntu found this.

**R13, the workflow**

- **It runs on every push and pull request, with Python 3.13 and read-only access.** One system's failure doesn't stop the other, and the replay runs even if a test fails.

### Known issues

- The workflow hasn't run on GitHub, because sessions don't push. Its test and replay commands were run from clean clones on Windows and on Ubuntu under WSL, each with a new Python 3.13 environment and no key. The workflow file itself wasn't linted.
- S6, P9 and E6 aren't built. `investigator/` has 1,598 lines of Python, over the 1,200-line aim and just under the runner's limit of 1,600. The stage says to do P10 and R13 only when it is that close. So there is no `verify` command, a double click still asks twice, and tokens and time are in the saved runs but not on the page.

## Stage 8: documents

- **The README's business answer uses the seed.** Its totals are the ones supplied with the exercise, so a reviewer can check them without trusting this project's own data or key.
- **The time table holds what is known so far, until the runner replaces it.** It covers stages 1 to 7. The owner's review time is marked “not recorded”.
- **The change in the planning figure is stated.** `owner-facts.json` went from 6.5 hours to 4.5 in commit `11805af`, before the first stage. It matters to the eight-hour limit, and no source gives the reason.
- **The usage note says that the setup script checks the owner's sums as they are typed.** “Checked by hand” alone would suggest a fully blind check.
- **The manifest holds a copy of each stage's command, model, effort, version and time.** It has one more field than the template, `build_stages`. The documents and audit stages are only in the build log, because the runner logs a stage after merging it.
- **`.env.example` says that the app doesn't load a `.env` file.** Someone could otherwise fill one in and wonder why the key isn't found.
- **An answer that hints at a duplicate refund still passes the wording rules, provisionally.** That is how 4-2 was judged in the first set, so 4-1 and 4-2 in the second are judged the same way. A stricter reader could fail them.
- **The walkthrough's example of a failed check uses the extended data.** Its figures then match a saved run. The seed's raw join is only on the `/raw-join` page.

## Stage 9: audit

**What the audit broke, and the fix.** Each has a test that fails on the code before it.

- **An edited copy of a run replayed as “Same”.** `replay` looked the run up by the ID saved inside the file, so it replayed the original. A run's ID now comes from where the file is.
- **An edited headline replayed as “Same” too.** Replay now compares the amounts in the lines that code writes.
- **A run whose parent was missing stopped `replay --all`.** It is now a difference, and the rest still replay.
- **Money listed as a count was shown under Checked.** Counts are only traced, so a raw join's $150.00 passed. A count now fails if its unit or its column names money. The label decides only when there is no unit, because “orders in gross sales” is a real count.
- **Any text in `partial_levels` excused a gap.** The groups it names must now hold exactly the missing amount. All the saved reports that use the field name each order, so none is judged differently.
- **A very long period switched the number filter off.** Every year between the first and last period was kept, so a period from 0001 kept any whole number.
- **A reply that wasn't the API's crashed the question.** A proxy's sign-in page is one example. Nothing was saved, and the page showed a server error. It now ends as Model unavailable.
- **`/run/x.json` could open a saved run outside `runs/`,** from the folder the server was started in. The page now opens the path it checked.
- **A count for one group didn't say which group.** The page now names it.

**What held.** 68 writes, odd statements and reads of internal tables, each sent to copies of both databases, changed nothing. The commit order, the secret scan, the hand totals and every figure in the evaluation tables matched their sources.

**Choices**

- **`runs/known-differences.json` stays empty.** All 38 saved runs replay the same under the stricter checks.
- **The prompt wasn't changed.** The second set of live answers measured it as it is, and sessions can't ask new ones.
- **Room came from simplifying.** Recalculate no longer needs its own function, because the format check already rules out every error but an unknown group. `investigator/` is still 1,598 lines.
- **S6, P9 and E6 stay unbuilt.** All three are marked Should, and the code is two lines under the runner's limit.

## After the build

- **The owner added their verdicts on wording, their review time and what they had read.** The stage notes above were written before that, so where they say something isn't recorded, the usage note is newer.
- **The usage note now says that Claude analyzed the first 15 answers and drafted the note on the change.** The build could only see the note, and credited the owner with both. The owner's part was the choice.
- **The live check ran again and passed.** It had not called the API since stage 5 changed it, and the audit had since changed how replies are read. Its replies are in `runs/live-check.json`.
- **The GitHub workflow ran for the first time and passed on Windows and Ubuntu.** The stage 7 note that it hasn't run is older.
- **No code, prompt, test or saved answer changed.**
