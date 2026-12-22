# AI workflow used during this exercise

Two separate uses of AI are described here. Claude Code built the project. A Claude model also answers questions inside the finished app. [manifest.json](manifest.json) lists every file that configured either one.

## Tools and models

### Building the project

| What | Setting |
| --- | --- |
| Tool | Claude Code 2.1.355, started by a script with nobody watching |
| Model | `claude-opus-5-6` |
| Effort | `high` for most stages, and `xhigh` for the query tool, the engine, the one change and the audit |
| Tools allowed | PowerShell, Bash, Read, Edit, Write, Grep, Glob |
| Settings loaded | This project's only. No personal settings, no MCP server, and auto memory off |
| Plugins, skills, subagents, Claude Code hooks | `not-used` |

This is the command for stage 1. The other stages differ only in the effort and the worktree's name, and [build-log.json](build-log.json) has each one with its time.

```text
claude -p --model claude-opus-5-6 --effort high --permission-mode auto --permission-prompts none --tools PowerShell,Bash,Read,Edit,Write,Grep,Glob --strict-mcp-config --autocompact 700k --setting-sources project --output-format stream-json --verbose --worktree bdi-01-answer-key
```

Claude Opus 5.6 and Gemini 4 Neon helped to plan the project before the build. Claude Opus 5.6 also analyzed the first live answers and checked the finished repository. Their versions and settings are not recorded, and those chats are `not-exportable`: they took place outside this repository.

### Inside the app

| What | Setting |
| --- | --- |
| Model | `claude-sonnet-5-6`, or whatever `MODEL_ID` names |
| SDK | `anthropic` 2.24.0 |
| Output limit | 16,000 tokens (`max_tokens`) |
| Effort | `medium`, set explicitly |
| Report format | A JSON schema, which the API enforces |
| Tool use | One tool, `run_query`, one call at a time. The model chooses when to call it |
| Timeout | 180 seconds for each try |
| Temperature | Not set, because this SDK version no longer accepts it. `messages.create()` has no `temperature`, `top_p` or `top_k` |

## Configuration files

Every file is at the path where its tool looks for it, so a clone restores the setup. Nothing needs copying.

| File | What it does |
| --- | --- |
| [CLAUDE.md](../CLAUDE.md) | The project's rules. Claude Code reads it at the start of a session |
| [.claude/settings.json](../.claude/settings.json) | Permissions: no pushing, and no edits to the frozen files |
| [build-spec.md](build-spec.md) | The requirements, written before the build |
| [autobuild/prompts/](autobuild/prompts/_every-stage.md) | What each stage was asked to do |
| [autobuild/autobuild.py](autobuild/autobuild.py) | The build runner |
| [prompts/system.md](../prompts/system.md) | The app's own prompt |
| [run_query_tool.json](../investigator/run_query_tool.json), [report_schema.json](../investigator/report_schema.json) | The app's tool and the shape of its report |
| [.env.example](../.env.example) | The names of the two environment variables |

Git holds the earlier versions. `prompts/system.md` changed once between the two sets of live answers, in commit `9dbf6d6`.

Left out: the API key, the session logs and a notification topic. The runner keeps them in a folder outside this repository.

## One workflow example

**The instruction.** After the first 15 live answers, the owner sent this note, which Claude had drafted in a chat. It is saved as [owner-change.md](../runs/eval-before/owner-change.md):

> 8 of the 15 answers failed, all because the explanation had more than four items. The app enforces that limit, but the prompt never mentions it. Change: tell the model in prompts/system.md to give at most four explanation items. Keep the limit in the code as it is. Ask all five questions again so I can compare before and after.

**The configuration that affected it.** The [stage 6 prompt](autobuild/prompts/06-one-change.md) allowed one change only, so its effect could be measured. The runner checked that neither the pass rules nor any saved answer was altered.

**How the result was checked.** The session read all 15 saved runs before it changed anything, and found the same cause. The runner then asked the same five questions three times each, and code scored them by rules written before the app.

**The correction.** One line was added to `prompts/system.md`:

```text
- Give at most four items in `explanation`.
```

**Its measured effect.**

| Question | Passed before | Passed after | First reports over the limit, before | After |
| --- | --- | --- | --- | --- |
| 1. Why net sales fell, August to September | 1 of 3 | 3 of 3 | 2 of 3 | 0 of 3 |
| 2. Which segments and customers | 1 of 3 | 3 of 3 | 3 of 3 | 0 of 3 |
| 3. What drove July to August | 0 of 3 | 3 of 3 | 3 of 3 | 0 of 3 |
| 4. Why customers asked for refunds | 2 of 3 | 3 of 3 | 2 of 3 | 0 of 3 |
| 5. Sales in September | 3 of 3 | 3 of 3 | 0 of 3 | 0 of 3 |

Three answers per question can't prove reliability. [docs/results.md](../docs/results.md) says what else changed, including two things that didn't improve.

## Reproduce or replay

Replaying needs Python 3.11 or later and the three packages in [requirements.txt](../requirements.txt). It needs no key and no network:

```text
python -m investigator replay --all
```

This feeds the saved replies back in, runs every query again and repeats every check. The main [README](../README.md) has the setup steps.

**What the runner does.** `autobuild.py` starts a Claude Code session for a stage and waits for it to finish. It then runs the tests and that stage's own checks, makes the live API calls, merges the branch and writes the log. If a check fails, it sends the output back to the session. It isn't a hook: nothing starts it when you open this repository.

**It can't be run from here.** The copy in this repository is for reading. It expects files from its original folder, such as the starter pack and its saved state. It also starts Claude Code sessions that act without asking, so read it before you adapt it.

**To run a stage's prompt yourself,** open Claude Code in a clone. It loads `CLAUDE.md` and `.claude/settings.json` by itself. Then paste `_every-stage.md`, followed by the stage's prompt. A new session won't write the same code.

## Decisions and limitations

- **One session per stage suited the task.** Each stage had a clear result that a script could check before the next one began.
- **The sessions had no API key.** Only the runner made live calls, so a session couldn't tune the app against the live model or write an answer itself.
- **The answer key came before the app code.** The commit order shows it, so the key wasn't fitted to what the app returned.
- **No skill, subagent, hook or MCP server was added.** None was needed.
- **The same model family wrote the spec, the tests and the code.** A mistake they share could pass every check. The supplied seed results and the owner's hand sums are the checks from outside it, and Claude listed the amounts for those sums.
- **What to change next:** have someone in finance judge the wording of the answers, and use more questions, before anyone relies on the results.
