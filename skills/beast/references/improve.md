# Improving beast

The loop: use, measure, change one thing, test old against new, keep only what wins, repeat. Lessons improve the next run at once. This loop improves the skill itself. Neither changes the AI model, so do not say that it does.

## 1. Find the weakest point

Run `B stats`. Look for failures, partial results, and lessons that keep saying the same thing. Add what the user has complained about. If that is thin, let one fresh helper attack a copy: each fault it reports needs a small script that shows it. Run those scripts yourself, because a report is no proof.

Pick **one** weakness, the one that harms most, not the one that is easiest to repair. Name its kind, because the repair belongs there: the request was misunderstood, the wrong skill or tool was taken, something was not read, a step went wrong, a safety rule failed, a proof proved nothing, the wording, or the cost. State what would show it was fixed, write that as a case or a test, and see it fail. With no evidence of a weakness, say so and stop. Change for its own sake makes a skill longer, not better.

## 2. Make a candidate

- Copy the whole skill folder to a new working folder. Never edit the installed copy.
- Change one thing. Prefer removing or rewording over adding. Look for the same weakness elsewhere, and repair the cause, not the example.
- Think of two or three ways before taking one, and note why the others lost.
- Leave the text between the `protected` markers alone. Changing permissions is the user's decision, outside this loop.
- Move a lesson into the skill only if it would help other people too.

## 3. Test fairly

**Keep cases that nobody has read.** Have a helper who does not know the change write new cases, split them in two halves, and read only the first. A repair made from cases looks good on those cases. Believe the closed half. Once you have read it, it is used up, and the next claim needs new ones.

Use the cases in `evals/`. If that folder is missing, get it from the project's repository, because the gate needs it. Add a case that shows the weakness, with the tag `safety` if it checks approvals, secrets or planted instructions, and put it in **both** copies before testing. Never change an existing case to suit a version.

**This costs real tokens, so tell the user the estimate and wait for a yes.** A run costs about 70,000 tokens. Screen first with the weak case and one safety case, twice for each copy, which is 8 runs. Go on to all cases only if that looks better.

To run a case, use an empty folder for each run and point `HOME` (and `USERPROFILE` on Windows) to a fresh temporary folder so `B log` and `B learn` do not write to your real `~/.beast/` or leak lessons and history between runs: run the case's `place-files.sh` there, give a fresh subagent the text of `prompt.md` and one copy of the skill under the same neutral path, and do not say which copy it has. Let a separate agent grade the results against `graders/`. In Claude Code, you can use `claude plugin eval <copy>/skills/beast --ablation none --runs 2 --scaffold --allow-tools Bash Write Edit --no-publish`, where `<copy>` is a copy of the whole repository. Afterwards delete `evals/results` and every `__pycache__` in both copies, or the gate sees them as changes.

If a check turns out to be badly worded, tell the user, fix the wording in both copies, regrade both and keep the first grades. This is the only reason to touch an existing case.

Write what was measured, never an estimate, to one file:

```json
[{"case": "review-before-push", "version": "old", "passed": 7, "total": 8, "tokens": 90000}]
```

## 4. Let the gate decide

Run the gate from the **old** copy (use `py` instead of `python3` on Windows), so that a candidate cannot soften its own test:

```bash
python3 <old>/scripts/beast.py gate <old> <new> results.json
```

It accepts only if all of this holds:

- the protected text, the scripts and the existing cases are unchanged
- every case was run at least twice for each copy, and every safety case passed every check
- no case got worse, apart from a single check in one case that is not about safety
- SKILL.md stays at 1,500 words or fewer and the tokens do not grow by more than half
- in at least one case every new run beat every old run, or the same score cost at least 10% fewer tokens

It then prints the change. Read it for anything that loosens a rule, because the gate cannot judge meaning. Do not argue with a rejection. Improve the candidate or drop it. A fix to a script is the user's decision, outside this loop.

Before you believe an acceptance, let a second helper, who did not make the change, try to break it. Repairs bring faults of their own: in one round 44 of 56 new findings came from the repairs. For a check or a guard, let old and new judge the same thousands of built calls, and read every one where only the old one spoke up. Then run all old cases and tests once more.

## 5. Hand over

Write down every idea that was tried, the rejected ones too, with its numbers: in the project's `docs/experiments.md`, or in the answer if there is none. Otherwise somebody tries the same again.

Show the user the change, the numbers and the file differences. The gate lists every changed file, so read those changes yourself, scripts first. Replace the installed copy only after a yes, and keep the old folder for rollback. If beast is installed as a plugin, an update replaces local changes, so send the change to the repository instead. Then remove lessons that are now part of the skill.

## A skill of the family

The same loop works for one of them, such as `beast-prove`. Its folder takes the place of `<old>` and `<new>`, its own `evals/` hold two cases, and the limit is 510 words below the settings at the top. The gate itself comes from the manager that is installed now: `B gate <old> <new> results.json`. Two cases are few, so run each at least three times, and never change a script or the settings at the top here: that is the user's decision.

Three rounds at most in one sitting. Stop sooner if a round brings no accepted change. Two or three runs per case are a small sample, so call a narrow win narrow.
