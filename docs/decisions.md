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
