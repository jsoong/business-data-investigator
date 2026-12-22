# Walkthrough

This is a written walkthrough to read aloud. It takes under five minutes. The answer comes from the supplied data, and each figure is in a saved run named beside it.

## The business answer

Net sales fell by $20 in September 2026, from $90 to $70. Customers ordered just as much as before: gross sales were $100 in both months. The difference is refunds, which rose from $10 to $30.

All of the rise came from one customer, C1, in the small segment. All of September's refunds were on one order, O3. The large segment had no refunds in either month.

The records can't say why that customer wanted the money back. They hold amounts and dates, not reasons. So the next step is to find the return or support notes for order O3.

*Saved run: `runs/demo/1-net-sales.json`*

## One investigation

The question was, “Why did net sales change from August to September 2026?” The model could only look at the data through one read-only tool, with six attempts.

Its first query added up gross sales and refunds for each month, in total and by segment. Gross hadn't moved and refunds had, so its second query looked for the orders behind the refunds. That led to O3. Then it wrote its report. The whole answer took about 19 seconds.

The follow-up was, “Which segments were behind it?” It didn't repeat the months, and the model kept them. It reused the first answer's query, so it didn't need a new one. The small segment's net sales fell from $40 to $20. The large segment stayed at $50.

*Saved runs: `runs/demo/1-net-sales.json` and `runs/demo/2-segments.json`*

## One check

The model never has the last word on a number. Code finds each figure in the query the model cites, then works it out again from the raw rows. It also checks that the groups add up to the total.

Here is why that matters. Order O3 was refunded twice. If you join orders to refunds and add up the result, O3 counts twice. The query runs without an error, and the answer looks fine.

A simulated run makes that mistake on purpose, on a larger set of test data. It reported September gross as $187. Code worked out $137. The page showed both figures, marked the answer as failed and held back the explanation.

*Saved run: `runs/simulated/raw-join.json`*

## One failure, and what changed

Five test questions were asked three times each. The first time, 8 of the 15 answers failed. None of them had a wrong figure. The app rejects an explanation with more than four points, and nobody had told the model.

Claude traced all 8 failures to that rule and suggested ways to fix it. The owner chose one: a line in the prompt that states the limit. The limit itself stayed. All 15 were asked again, and none failed.

That is encouraging, but it isn't proof. Three tries at a question can go well by luck. Two of the new answers also suggest checking for a duplicate refund, which comes close to guessing at a reason. The owner judged the wording of those answers, with suggestions from Claude: 6 of 6 passed.

*Saved runs: `runs/eval-before/` and `runs/eval-after/`*

## The limits

The checks cover numbers, not reasoning. A right total can still come with a wrong explanation, so read the explanation as a lead to follow, not a finding.

The data is made up and very small. September's records also stop on the 21st, so the month may not be complete.

Before a finance team relies on this, three things need to happen. Finance should agree that a refund counts in the month it was made, not the month of the order. It should approve a longer list of test questions. And the business should start to record why each refund was given, because that is the one question this data can't answer.
