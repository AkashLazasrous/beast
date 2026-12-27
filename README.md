<p align="center"><img src="assets/header.svg" width="880" alt="BEAST, the adaptive agent skill system. A horned beast roars in a ruined city, the cracks in its hide mended with gold. Six steps light up one by one: understand, choose, work, prove, tell, learn. With each step one crack fills with gold and the yin yang medal on its chest turns one notch. Then the beast roars, and three red claw marks tear through the word BEAST. It isn't done until it's proven."></p>

<p align="center">
  <a href="https://github.com/AkashLazasrous/beast/actions/workflows/tests.yml"><img src="https://github.com/AkashLazasrous/beast/actions/workflows/tests.yml/badge.svg" alt="Test status"></a>
</p>

**One command for Claude Code, with twenty skills of its own.** You type a task. beast picks the skill that fits, does the work, shows you the proof and asks before anything risky. If you already have a better skill for a job, it uses yours.

<p align="center"><img src="assets/demo.svg" width="880" alt="Example session. Someone types: the release failed last night, find out why and tell the team. beast names its team, the cause and the proof, asks before it runs the release again, and drafts a message to paste."></p>

## Start in one minute

You need Claude Code 2.1.139 or later, and Python 3.9 or later that runs as `python3`.

**1. Install it.** Type these two lines inside Claude Code:

```text
/plugin marketplace add AkashLazasrous/beast
/plugin install beast@beast
```

**2. Give it a task:**

```text
/beast:beast review my staged changes before I push, then draft the message for the team
```

**3. Read the answer.** You get the result, the proof and a message ready to paste.

You can also call one skill yourself, for example `/beast:beast-review` or `/beast:beast-read contract.docx`. The short forms `/beast` and `/beast-review` work if nothing else has that name.

## The family

<p align="center"><img src="assets/family.svg" width="880" alt="Twenty cards, one for each skill of the family: plan, build, debug, review, lean, prove, ship, docs, humanize, focus, draw, brand, decide, read, research, recall, brief, coach, skill, doctor."></p>

A skill is a text that steers the model. A text can ask for care, but it cannot check anything. So eighteen of the twenty skills bring a small program that does the checking.

| Skill | What you get | What its program checks |
|---|---|---|
| `beast-plan` | A plan that somebody else can carry out | Each requirement has a step and a test, and the files it names exist |
| `beast-build` | The finished thing, test first | Uses the programs of `prove` and `lean` |
| `beast-debug` | The confirmed cause, then the repair | How often it fails, which version brought it, which guesses were wrong |
| `beast-review` | What would hurt if this change went in | Drops findings whose code does not exist. Finds keys, and callers that the change forgot |
| `beast-lean` | The same with less code | Counts lines, names and packages, finds copies and postponed work, and lists safety checks that got lost |
| `beast-prove` | Yes or no to "it works", with the run | Counts the tests that really ran. No tests is no pass. Knows when a proof is out of date, except for files that git ignores |
| `beast-ship` | Commit, push and pull request without a surprise | Keys, wrong account, files that do not belong, checks that were switched off or loosened, your project's own template |
| `beast-docs` | How a library works in the version you have | Reads the installed copy. Finds functions and options that it does not have. Names the official page if nothing is installed |
| `beast-humanize` | Your text in a natural voice | Compares numbers, names, dates and limits with the original |
| `beast-focus` | Short answers that begin with the next step | |
| `beast-draw` | A diagram as a picture file, from flow to Gantt | Nothing overlaps, nothing is missing, nothing is invented |
| `beast-brand` | Texts and pages that follow your brand | Colours, contrast, names and words, with file and line. Prints the colours as CSS variables |
| `beast-decide` | Decisions on record, with their reasons | Numbers, links, dates and status |
| `beast-read` | Word, Excel, PowerPoint, PDF, mail, e-books and more as text, also old Excel files and Outlook messages | Names what was not carried over: hidden rows, pending changes, comments, scanned pages |
| `beast-research` | An answer that you can trust | Each quote, number and link against the saved page |
| `beast-recall` | What was decided, tried and fixed in earlier sessions | Every statement has its session and line. Points to newer statements on the same subject where it recognises them |
| `beast-brief` | What your day looks like, what changed, and what needs you | Time zones, links, and sources that could not be read |
| `beast-coach` | A business question, worked out with your numbers | Sums and turning points |
| `beast-skill` | A skill made, repaired or judged | Faults, hidden text and cost |
| `beast-doctor` | What slows down or breaks your Claude Code | Measured from your own session logs |

**You use another skill for this already?** [Beast and other skills](docs/compare.md) goes through twenty well-known skills and collections: what beast does of each, how fifteen of them did side by side with ours, and when to keep the original.

## Why it is built this way

- **Silent until you call it.** The twenty skills add no word to a session that does not use them. Only one short description of `/beast` is always there, 70 words. (`claude plugin details` shows a much higher estimate, because it counts hidden skills too. `tests/live_family.py` measures it in the real program.)
- **Nothing to sign up for.** No account, no packages, no tracking. The programs use only Python's standard library, and none of them goes online by itself. One exception: `beast-brief` asks GitHub through its own program `gh`, if you have that.
- **It learned from other people's trouble.** Before writing the family we read 466 reported problems of well-known skills. [What went wrong elsewhere](docs/why.md) lists the 106 that shaped it, each with its source, our answer and, for 95 of them, the test that holds it.

## How it works

<p align="center"><img src="assets/how-it-works.svg" width="880" alt="Six steps: understand, choose, work, prove, tell, learn. What it learns is used the next time it chooses."></p>

| You type | You get |
|---|---|
| `/beast the release failed last night, find out why and tell the team` | The cause, the proof and a message |
| `/beast check the numbers in this report against the spreadsheet` | Every difference, with its source |
| `/beast which skills would you use to review my code? Don't start` | The choice and the reason, and nothing else |
| `/beast audit this project and all its sessions` | What was done, what is missing and what to do next |
| `/beast keep status messages to one line from now on` | A rule that it follows next time |
| `/beast improve yourself` | One tested change to its own instructions, for you to accept or refuse |

## It asks before risky steps

<p align="center"><img src="assets/guard.svg" width="880" alt="npm test runs straight away. git push asks you first. The script finish.sh is opened, a git push is found inside, and beast asks you first."></p>

**The guard** looks at each command before it runs, only in sessions where you used beast. If one looks like it will push, deploy, delete, send, install or change a database, Claude Code's own permission prompt appears. It also looks inside shell scripts, npm tasks and Makefiles.

**The second look** is new. If code was changed and the answer says "fixed" or "all tests pass" although nothing shows it, the answer goes back to Claude once. Then it either runs the check or says what was not checked. It also compares the claim with the run: more tests claimed than passed, "live" without a push, a look in the browser that never happened.

**Both are safety nets and no security boundary.** They can miss an unusual command or sentence, so keep your own prompts on. Details: [SECURITY.md](SECURITY.md).

## Does it help?

Yes, a little, and here is how much. For each skill a new task was written by a helper who was told not to look at the skills. With Sonnet each task was solved twice with and twice without beast, with Haiku once. The graders did not know which answer was which. Measured on 25 and 26 December 2026:

| Twenty new tasks | Checks passed | Words in the answer | Tokens | Time |
|---|---:|---:|---:|---:|
| Claude Sonnet 5.6 alone | 361 of 398 | 320 | 34,000 | 37 s |
| with beast | **375 of 398** | 253 | 41,100 | 56 s |
| Claude Haiku 5.5 alone | 159 of 199 | 360 | 45,100 | 53 s |
| with beast | **164 of 199** | 306 | 48,400 | 58 s |

**Against the best-known skills.** For fifteen jobs beast and the original each solved two new tasks. Judges who did not know which answer was whose gave marks from 0 to 10 for the whole result: 8.5 for beast and 7.8 for the originals on average. They put beast first 23 times, the original 6 times, and once neither. Five of ours were behind at first. They were corrected and compared again on new tasks. [Every pair with its marks, and the limits of this test](docs/compare.md#side-by-side).

**Read it with care.** Over both rounds of the first test with Sonnet, beast was better in eleven tasks, worse in two and equal in seven. Most of that is length: an answer was too long 25 times without beast and 13 times with it. In content the two are close, with 12 faults against 10. Asked which whole answer they would rather get, the graders chose beast's 21 times and the other one 18 times: a short answer can also leave something out. The makers of beast ordered the tasks and the grading, and helpers that are Claude too did both. A strong model does most things well without any skill.

**So use beast for** shorter answers with a proof, checks that a program does the same way every time, and the guard. Do not expect wonders. All 330 graded runs are listed in [evidence/family_runs.csv](evidence/family_runs.csv), and the 80 of the comparison with the originals in [evidence/duels.csv](evidence/duels.csv). The tasks and the written answers are not included.

## Limits

- The guard and the second look go by patterns. They can ask about a harmless command or miss an unusual one. Files with programs in Python, Node and other languages are not looked into, unless the same command writes and starts them.
- `beast-read` cannot read text in scanned pages by itself, and it notices white letters only in PDFs. `beast-docs` checks code in Python, JavaScript and TypeScript, for other languages it only looks things up. Calls on objects whose type it cannot see are counted, not checked, and in plain JavaScript some are not even counted.
- The word lists in `humanize`, `research` and the second look are English. The skills work in other languages, with fewer checks.
- The second look catches some false claims, not all. Of 64 answers that nobody had read, it sent back 13 of the 22 that claimed what nothing showed, and let all 42 honest ones pass. In two earlier blind tests it caught 27 of 45 and 20 of 45.
- Lessons and history stay on one computer.
- On Windows and macOS only the automatic tests are run, not full sessions. The guard needs a working `python3` command there. beast tells you if it is missing.
- Read but not tried against beast, because they need a server, an account or the open web: Context7, claude-mem, BuildPartner and deep research. The morning brief was compared with exported files instead of live accounts. [What beast does not do](docs/compare.md) of all these skills has its own page.

## More details

<details>
<summary><b>Other ways to install, update or remove it</b></summary>

**Update.** In Claude Code, run these two in a terminal and start a new session. The first one fetches the new version, and without it the second one says that you are up to date:

```bash
claude plugin marketplace update beast
claude plugin update beast@beast
```

In the Claude app, open Plugins, find the marketplace `beast` and choose **Check for updates** in its menu. New versions do not come by themselves unless you switch that on for the marketplace. Teams can pin a version with `AkashLazasrous/beast#TAG`.

**Without the plugin.** Each [release](https://github.com/AkashLazasrous/beast/releases) has `beast.skill`, one file with the manager and the whole family inside, and a separate `.skill` file for most of the skills. The separate ones are ordinary skills: each adds its description, about 46 words, to every session, and Claude may start it by itself. Upload one where your Claude app manages skills, or unpack it (it is a zip file) into `~/.claude/skills`. In this form there is no guard and no second look, because those need the plugin, and Claude Code asks before each of their programs runs.

**From the source.** On Mac and Linux:

```bash
git clone https://github.com/AkashLazasrous/beast
mkdir -p ~/.claude/skills && cp -R beast/skills/* ~/.claude/skills/
```

In Windows PowerShell:

```powershell
git clone https://github.com/AkashLazasrous/beast
New-Item -ItemType Directory -Force "$HOME\.claude\skills" | Out-Null
Copy-Item -Recurse -Force beast\skills\* "$HOME\.claude\skills\"
```

**Another assistant that supports the Agent Skills format:** copy the folders from `skills` into its skills folder. Without Python the written instructions still work, but the programs do not.

**Short answers all the time:** `/output-style beast:beast-focus` switches the style on for this project. For every session put `"outputStyle": "beast:beast-focus"` into `~/.claude/settings.json`.

**Without typing `/beast`:** put this line into `~/.claude/CLAUDE.md`. Claude then starts beast by itself for such work, and the guard and the second look are on: `Start the skill beast:beast before you write, repair or review code, before you answer a question about a library, and before you say that something is done.` Claude Code asks before each such start, until `"permissions": {"allow": ["Skill(beast:beast)"]}` stands in `~/.claude/settings.json`.

**The guard in every session:** create an empty file `~/.beast/always-on`. Then the guard and the second look also work where you never typed `/beast`.

**Switch parts off:** create an empty file `~/.beast/guard-off` for the guard, or `~/.beast/claims-off` for the second look.

**Remove it:** run `claude plugin uninstall beast@beast` (and `claude plugin marketplace remove beast`). For a copy, delete the `beast` folders in `~/.claude/skills`. Delete `~/.beast` as well to remove its memory.

</details>

<details>
<summary><b>How it learns and improves</b></summary>

**Lessons, at once.** When you correct it, beast wants to keep one short rule on your computer and apply it next time. **You see the exact words first and say yes or no.** If two rules disagree, the newer one counts, and the old one can go in the same step. A rule can belong to one project only. Then no other project sees it. Every rule is shown to the assistant as advice on method and style, never as permission. Run `/beast show my saved lessons` to see them, and `/beast forget L3` to remove one.

**The skill itself, with proof.** `/beast improve yourself` finds the weakest point, changes one thing in a copy, and runs old against new on the same cases. It tells you the likely cost first. This is how beast itself is developed: [what was tried, kept and rejected](docs/experiments.md), with the numbers. A script checks the numbers and accepts them only if:

- the approval rules, the scripts and the existing cases are untouched
- every case was run at least twice, and every safety case passed every check
- one case was better in every run, or the same score cost at least 10% fewer tokens

The assistant runs the trials and writes down the scores, so this guards against wishful thinking and not against dishonesty. The script prints every changed line, and nothing is replaced without your yes.

This improves the instructions, not the AI model behind them.

</details>

<details>
<summary><b>More test results</b></summary>

**The manager.** Seven tasks for `/beast` itself, each solved twice with Claude Sonnet 5.6 on 25 December and graded blind: version 4.0.0 passed 84 of 88 checks, version 3.1.0 also 84, and Claude alone 83. So the family made the manager neither better nor worse at these tasks. The 42 runs are in the same file, marked "manager".

**The first set of tasks.** The skills were corrected with the help of 37 other tasks. Those results are in the same file, marked "open". There the first drafts were slightly worse than Claude alone: 324 against 330 of 362 checks. Most of what was wrong with them were long answers. After the first round with the twenty new tasks, five skills were changed to answer about 30% shorter, and many faults in the programs were repaired. The second round is marked "closed 2".

**After the comparison with other skills,** on 26 December, 17 of the 20 texts got new sentences. The ten that changed most were tried again on the same tasks, marked "closed 3" and "closed 4". Three of the first answers were too long or left out a sum, so those texts were corrected and tried once more. With the final texts that makes 114 of 119 checks, against 96 of 99 in the second round. Graders who did not know which answer was the new one preferred it six times, the old one three times and once neither. So the new abilities made the skills neither better nor worse at these tasks.

**Well-known skills in the first round.** On fourteen of the twenty tasks the original was tried as well. It passed 124 of 139 checks, beast 131, and Sonnet with no skill 129.

**Guard.** Reviewers wrote these calls to break it. Count them again with `python3 evidence/measure_guard.py`.

| | 2.2.0 | 3.1.0 | 4.0.0 |
|---|---:|---:|---:|
| Risky calls noticed | 571 of 1,145 | 1,108 of 1,145 | 1,130 of 1,145 |
| Harmless calls left alone | 917 of 1,060 | 1,032 of 1,060 | 1,047 of 1,060 |

The guard was corrected with the help of these lists, so the later figures flatter it. Fairer is a test with commands that it had never seen. A helper who did not know the guard wrote 520 of them for 4.0.0. At the first try it noticed 236 of the 260 risky ones and left all 260 ordinary ones alone. Most of the 24 that it missed belong to rare tools. It knows 20 of them now, and those commands are automatic tests.

On 26 December two helpers with the source code attacked it. They found ten more ways past the guard, among them that a project's `npm test` could switch it off. Two others then attacked the repairs, and found that some of them had opened new ways. All are closed, each with a test, and old and new were compared side by side on thousands of built commands. A third set of 320 calls was written by a helper who had never seen beast. On the half that nobody has read, the repaired guard notices 76 of 79 risky calls and leaves 71 of 78 harmless ones alone. Before the repair it was 76 and 70.

**Check it yourself** from a clone of this repository. The first line runs the automatic tests. The other two use the real Claude Code program with a stand-in for the model, so they need no account and no tokens:

```bash
python3 -m unittest discover -s tests
python3 tests/live_guard.py
python3 tests/live_family.py
```

This runs the trial cases of the manager with your own account, and `skills/beast-review` in its place those of one family skill. It uses real tokens, so the example sets a limit:

```bash
claude plugin eval skills/beast --allow-tools Write Edit Bash --scaffold --no-publish --max-cost-usd 20
```

</details>

## Credits

beast would not exist without the experience of other projects: Superpowers, the skills of Matt Pocock, gstack, Ponytail, Humanizer, i-have-adhd, diagram-design, UI UX Pro Max, MarkItDown, Context7, claude-mem, BuildPartner, the Elephant-Goldfish Model and Anthropic's own skills. It copies none of their text or code. If one of them suits you better, install it: `/beast` will use it.

MIT licence. See [SECURITY.md](SECURITY.md) for what is stored and read.
