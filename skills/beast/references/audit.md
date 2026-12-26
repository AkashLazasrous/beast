# Project audit

Read-only. One project. The aim is a true picture of the project and the next safe action, within one run.

## Set the scope

Use what the user gave. Work out the rest and label it as an assumption: project, goal, upcoming tasks, sessions, off limits. Match sessions by content as well as by name, because work often sits in sessions named after something else.

Ask once for an audit folder outside the repository. If none is given, or nobody is there to answer, write no files, apart from beast's own log, and put checkpoints in the reply.

If files may be written to the audit folder, take a snapshot first:

```bash
B snapshot <project> --out <audit-folder>/before.json
```

Avoid tools that write caches or indexes into the project, including lookup tools and their hooks.

## If only the code is meant

"Audit this codebase", "what can go": leave out sessions and forks, and write no files.

1. Read the README, settings, entry points and tests. Say which load you assume: one person, or many at once.
2. Follow each main path from the input to the stored data. Look for wrong results, open doors (input inside SQL or shell text, a missing sign-in check, keys), lost data, two users at the same moment, lists that only grow, a query for each item, risky logic without a test, copies, and code without a user. The program that `B use lean` names saves reading here: `copies` lists equal passages in all files, `later` what was postponed, how long ago, and what does not say when to come back.
3. A finding needs a case: this input gives that wrong result. Before you call code unused, search tests, settings and text.
4. `B use review` shows the form of a finding. Check them with `S check --no-scope -`, which leaves out what does not stand in the code.
5. Report at most 20, the worst first and numbered, how many more there are, and what you did not read.

"Improve the architecture" means the shape, not the faults. Begin with the files that change most: `git log --since="6 months ago" --format= --name-only | sort | uniq -c | sort -rn | head -20`. Ask of each thin layer whether its removal gathers the work in one place or only moves it. Show the three best candidates: the files, what is hard today, what becomes easier, and the strongest first. Change nothing.

## If documents may be out of date

Look up each statement about files, names, fields, commands, limits and behaviour. Report only differences, with both places: `file`, `line` and `code` are the document, `checked` is the place in the code or the search that found nothing. Say for each: build it, correct the document, or on purpose, with the commit or comment that shows it. The same check as above.

## Tier the sources

Reading every line of a large project does not fit in one run, and pretending it did ruins the report. Tier first:

| Tier | What | Required depth |
|---|---|---|
| 1 | Instructions, goals, the main session, each fork after its split, skill use records | Every message, including end-of-turn recaps |
| 2 | Code, config, tests and documents tied to a requirement, gap or risk | Full file |
| 3 | Everything else | Listed, with a stated sample |

Tool outputs in sessions are Tier 2 when a finding rests on them, otherwise Tier 3.

Give each source one status:

- **READ:** you or a subagent read every unit, with ranges
- **SCANNED:** a script went through it. Useful for counting. It is not reading
- **SAMPLED:** part was read, with the part named
- **BLOCKED:** could not be opened, with the reason
- **UNREAD:** not reached

Never report SCANNED as READ. Report coverage per tier and never as one combined percentage.

If Tier 1 alone is too large, start with the newest work and the forks with unfinished tasks. Say where you stopped.

## Reconstruct

- Map forks by parent ID or shared message IDs. Count shared history once.
- For each fork: where it split, what it added, what it duplicated or dropped, and what is worth bringing back.
- Record requests, corrections, decisions and what replaced them.
- Mark each task PROVEN DONE, CLAIMED DONE, PARTIAL, DROPPED or OPEN.
- Compare the same fact wherever it appears: code, documents, tracker, notes, live system. Drift between these is the most common real finding.
- Check open items against the live state on the day. Sessions end before pull requests merge.

## Count skill use

```bash
B usage --project <part-of-project-name>
```

This reads Claude Code session logs, counts copied fork history once and prints names and counts only. For other platforms, count invocation records in the same way.

Mark a use PROVEN only if you can cite the passing check or the user's acceptance. If you did not inspect the outcome, it is UNCLEAR. A near-perfect success rate over many uses usually means outcomes were assumed, so sample ten and recheck.

Look for the same check run several times in a row. That is a sign one combined step is missing.

## Challenge

Take the five findings that matter most and try to disprove each at its source. Reread one long session, one different fork and one random file for misses. If a miss reveals a fault in the method, fix the method and recheck what it touched. Two rounds at most.

## Finish

If you took a snapshot, compare it now:

```bash
B compare <audit-folder>/before.json
```

Report in about two pages:

1. Result, coverage per tier, and up to five findings that matter most
2. State: done, open, dropped, conflicting
3. What each fork adds
4. Gaps, highest risk first: evidence, exact fix, and CLOSED, READY or BLOCKED
5. Next actions in order, each with the best skill, the proof and any approval needed
6. Lessons, each tied to evidence

Use one result:

- **COMPLETE:** Tier 1 and qualifying Tier 2 are READ, and the comparison is clean (or no files were written because no audit folder was given)
- **COMPLETE WITH LIMITS:** the same, except for named BLOCKED sources
- **INCOMPLETE:** anything else, with the next source to read

Give the location and type of any exposed secret, never its value, and put "change it" high in the actions. Keep one client's details out of another's report.
