# Stage 9: audit against the spec

You didn't write this project. Check it as a skeptical reviewer who will run it, not read about it.

1. Go through every requirement ID in the spec. Find the code, test or file that meets it, and run it where you can. A claim in a document isn't proof.
2. Read each file in `investigator/` for bugs, dead code and anything a person would struggle to explain. Simplify where that's safe.
3. Check every figure in the README, `docs/` and `ai-workflow/` against the saved run or command it came from.
4. Try to break the main claims: get a wrong figure past the checks, get a write past the query tool, and make a live failure look like a saved success.

Fix what you find and commit each fix with its reason. Keep `replay --all` clean; if a fix changes how an old run is judged, record it as S3 describes. If something can't be fixed here, list it in the README under known limits. Correct any document that a fix made untrue.

After you finish, the runner clones the repo into an empty folder, installs it, runs the tests, replays every run and scans the history for secrets.
