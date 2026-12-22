# Decisions

One line for each choice the spec didn't settle, with the reason.

## Stage 1: added rows, answer key and pass rules

- **The build script replaces `data/extended.sqlite` with a fresh copy of the seed each time.** Rerunning it can't add rows twice. It also turns on foreign keys, so a bad link stops the build.
- **The hash test also fails if a file is added to `data/seed/` or missing from it.** Comparing only the listed files would miss an addition.
