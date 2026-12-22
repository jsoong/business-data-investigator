# Business Data Investigator

## Open rules

`data/seed/domain.md` leaves four things open. This is the reading chosen for each.

| What the rules don't say | Reading chosen |
| --- | --- |
| What “reported sales” or plain “sales” means | Net sales, with gross always shown beside it |
| Whether a customer's segment can change | It is fixed, because the table holds one value |
| Whether a refund can be dated before its order | The load warns and continues. No supplied or added row does this |
| How to treat a month the data only partly covers | Show it, and say which dates are covered |
