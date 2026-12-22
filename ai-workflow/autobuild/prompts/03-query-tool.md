# Stage 3: read-only query tool and its limits

Do Q1–Q9, with tests T4, T5 and T6.

`tests/test_acceptance.py` already tests this module through the fixed interface. Make it pass without editing it, then add the tests it leaves out: the statuses as they're logged, the reason for a cut-off, the hash before and after, and saving a run whose result was refused.

The allow-list, the one-statement limit and the read-only connection do different jobs. Keep the code clear enough that a reader can say which layer stops which query.
