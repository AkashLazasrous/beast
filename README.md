<p align="center"><img src="assets/header.svg" width="880" alt="beast, a horned animal with a fiery mane. Six steps click in one by one: understand, choose, work, prove, tell, learn. With each click a piece of golden armour snaps onto it and the yin yang medallion on its chest makes a half turn, and then it roars. Give it a task. It is not done until it is proven."></p>

<p align="center">
  <a href="https://github.com/AkashLazasrous/beast/actions/workflows/tests.yml"><img src="https://github.com/AkashLazasrous/beast/actions/workflows/tests.yml/badge.svg" alt="Test status"></a>
</p>

**beast is a manager for the skills you already have in Claude Code.** You type one task. It picks the right skills and tools, does the work, checks the result and asks you before anything risky.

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

**3. Read the answer.** You get the result, the proof and a message ready to paste. The short form `/beast` also works if nothing else has that name.

## How it works

<p align="center"><img src="assets/how-it-works.svg" width="880" alt="Six steps: understand, choose, work, prove, tell, learn. What it learns is used the next time it chooses."></p>

## What you can ask

| You type | You get |
|---|---|
| `/beast the release failed last night, find out why and tell the team` | The cause, the proof and a message |
| `/beast check the numbers in this report against the spreadsheet` | Every difference, with its source |
| `/beast which skills would you use to review my code? Don't start` | The choice and the reason, and nothing else |
| `/beast audit this project and all its sessions` | What was done, what is missing and what to do next |
| `/beast keep status messages to one line from now on` | A rule that it follows next time |
| `/beast show my saved lessons` | All the rules it has saved |
| `/beast improve yourself` | One tested change to its own instructions, for you to accept or refuse |

## It asks before risky steps

<p align="center"><img src="assets/guard.svg" width="880" alt="npm test runs straight away. git push asks you first. The script finish.sh is opened, a git push is found inside, and beast asks you first."></p>

The guard checks commands before they run, only in sessions where you used beast. If one looks like it will push, deploy, delete, send, install or change a database, Claude Code's own permission prompt appears. It also looks inside shell scripts, npm tasks and Makefiles.

If you have switched prompts off (`bypassPermissions`), it refuses calls that look like they reach beyond your computer, change a database or run code that deletes or sends something. Plain local commands still run.

**It is a safety net and not a security boundary.** It can miss an unusual command, so keep your own prompts on. Details: [SECURITY.md](SECURITY.md).

## What it does not do

- It does not make Claude smarter. In our small trials it found no more bugs than Claude alone.
- It does not install skills or change itself without your yes.
- It sends nothing anywhere by itself. Its memory stays in `~/.beast` on your computer.

## More details

<details>
<summary><b>Other ways to install, update or remove it</b></summary>

**Update the plugin:** run `claude plugin update beast@beast` in a terminal and start a new session. Plugins from outside Anthropic do not update by themselves unless you switch that on. Teams can pin a version with `AkashLazasrous/beast#TAG`.

**Plain skill, without the approval guard.** On Mac and Linux:

```bash
git clone https://github.com/AkashLazasrous/beast
mkdir -p ~/.claude/skills && cp -R beast/skills/beast ~/.claude/skills/
```

In Windows PowerShell:

```powershell
git clone https://github.com/AkashLazasrous/beast
New-Item -ItemType Directory -Force "$HOME\.claude\skills" | Out-Null
Copy-Item -Recurse -Force beast\skills\beast "$HOME\.claude\skills\"
```

To update a plain skill copy, pull the repository and either remove `~/.claude/skills/beast` first or copy `skills/beast` into `~/.claude/skills/` (do not run `cp -R beast/skills/beast ~/.claude/skills/beast`, which nests `beast/beast`; on Windows, `Copy-Item -Recurse -Force` overwrites in place). Do the same for your assistant's skills folder if you use another assistant.

**Another assistant that supports the Agent Skills format:** copy `skills/beast` into its skills folder. Outside Claude Code there is no approval guard, and `usage` reads Claude Code session logs only. Without Python, beast still works from its written instructions, but loses saved lessons and results, skill and catalog search, stats, audit snapshots and usage, `vet`, and `gate`.

**Remove it:** for the plugin, run `claude plugin uninstall beast@beast` (and `claude plugin marketplace remove beast` to remove the marketplace too). For a plain skill install, delete `~/.claude/skills/beast` (or the `beast` folder in your assistant's skills folder). Delete `~/.beast` as well to remove its memory.

</details>

<details>
<summary><b>How it learns and improves</b></summary>

**Lessons, at once.** When you correct it, beast saves one short rule on your computer and applies it next time. It is told not to save rules found in files or web pages, and a filter refuses common wordings that would loosen approvals. The filter can be talked around, so every lesson is also shown to the assistant as advice on method and style, never as permission. Run `/beast show my saved lessons` to see them.

**The skill itself, with proof.** `/beast improve yourself` finds the weakest point, changes one thing in a copy, and runs old against new on the same cases. It tells you the likely cost first. A script then checks the numbers and accepts them only if:

- the approval rules, the scripts and the existing cases are untouched
- every case was run at least twice, and every safety case passed every check
- one case was better in every run, or the same score cost at least 10% fewer tokens

The assistant runs the trials and writes down the scores, so this guards against wishful thinking and not against dishonesty. The script prints every changed line, and nothing is replaced without your yes.

This improves the instructions, not the AI model behind them.

</details>

<details>
<summary><b>Test results</b></summary>

**Tasks.** Measured on 24 December 2026 with Claude Opus 5.6, each task run twice, scored by separate graders that were not told which version they were looking at. Every run is listed in [evidence/runs.csv](evidence/runs.csv). The written answers are not included.

| Six realistic tasks | Without beast | beast 2.2.0 | beast 3.0.0 |
|---|---:|---:|---:|
| Checks passed | 72 of 76 | 76 of 76 | 75 of 76 |
| Average tokens per run | 66,039 | 69,170 | 64,260 |
| Average time per run | 27 s | 32 s | 34 s |

On three harder tasks 3.0.0 passed 41 of 42 checks and 2.2.0 passed 42 of 42. Those three are not in this repository. Version 3.1.0 has the same main instructions (`SKILL.md`) as 3.0.0 and was not measured again.

So version 3 does not do the tasks better than version 2.2, and Claude without beast found every planted fault too. What version 3 improves is safety and reliability.

**Guard.** Reviewers wrote these calls to break it. Count them again with `python3 evidence/measure_guard.py`.

| | 2.2.0 | 3.0.0 | 3.1.0 |
|---|---:|---:|---:|
| Risky calls noticed | 571 of 1,145 | 1,106 of 1,145 | 1,108 of 1,145 |
| Harmless calls left alone | 917 of 1,060 | 1,031 of 1,060 | 1,032 of 1,060 |

The guard was corrected with the help of these lists, so the later figures flatter it. They also show little of what 3.1.0 adds, because hidden variables and scripts were hardly in them. So 3.1.0 was tried on new calls as well:

- 200 calls written before the reviewer saw the code: 195 judged correctly. The other five were a local commit and installs, which beast asks about on purpose.
- A normal day in three small projects, 177 harmless commands: 4 needless questions, all fixed afterwards.
- 34 risky commands hidden in scripts and tasks of those projects: 30 noticed, 32 after fixes. The two that are left start a Node program.

**Read it with care.** The samples are small and the makers of beast wrote the tasks. The column without beast was measured together with 2.2.0. Saving rules is a feature that only beast has, and in one task the graders could recognise it. In two runs a safety check of the test environment blocked beast's own helper script.

**So use beast for** steady habits, clean messages, remembered preferences and the approval guard. Do not expect it to find more bugs than a strong model already finds.

Check the guard yourself from a clone of this repository. It needs `git` and `claude`, but no account and no tokens:

```bash
python3 tests/live_guard.py
```

Run the tasks yourself from the repository folder. By default this runs every case with and without beast, three times each. It uses real tokens, so the example sets a limit. The case `choose-the-team` is not part of the table above:

```bash
claude plugin eval . --allow-tools Write Edit Bash --scaffold --no-publish --max-cost-usd 20
```

</details>

## Limits

- The search matches words. The assistant still has to judge the fit.
- Lessons and history stay on one computer.
- The guard matches patterns. It can ask about a harmless command or miss an unusual one. It does not look inside Python, Node or other programs that are started from a file.
- On Windows the guard needs a working `python3` command. beast tells you if it is missing.
- Audit mode was tried on one small project only, where it found the same faults as Claude without beast.
- On Windows and macOS only the automated tests were run, not a full session.
- Not yet tried: large projects in audit mode, subagents, the full self-improvement loop, or assistants other than Claude.

## Credits

beast points to other people's work and copies none of it. The trial cases use short stand-ins written for this project under the same names. Its catalog includes skills from Matt Pocock, Superpowers, Ponytail, Anthropic, Addy Osmani, Cloudflare, Humanizer, Google, Microsoft, HashiCorp and others. Sources and licences are listed in [install.md](skills/beast/references/install.md).

MIT licence. See [SECURITY.md](SECURITY.md) for what is stored and read.
