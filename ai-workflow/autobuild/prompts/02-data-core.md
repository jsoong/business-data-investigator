# Stage 2: load checks, recalculation and live check

Do D3, C2 and L11, with tests T7 and T10. Create `investigator/config.py` with every setting and limit the spec names, so later stages only read it.

The recalculation in `metrics.py` is the app's reference for every answer. It shares no code with `expected/make_key.py`, and it does its sums in Python from the raw rows.

After you finish, the runner calls `python -m investigator.live_check` with a real key. That call is the first proof that the tool definition, the report schema and the effort setting are accepted together, so build the real schema now and put it where the loop will import it. If the API rejects something, you'll get the exact error back.
