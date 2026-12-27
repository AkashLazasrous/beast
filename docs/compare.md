# Beast and other skills

You use one of these collections already? This page says what beast does of it, and when to keep it.

On 26 December 2026 we went through twenty skills, plugins and collections that many people use, entry by entry: each skill, each kind of drawing, each kind of file. That makes 307 entries. Ours were tried on small examples. Theirs were read, and run only where this needs no account and no server. So this first part is what their files say. How well they work is the [second part](#side-by-side). The whole list, with what is missing in each case, is in [evidence/compare.csv](../evidence/compare.csv).

| Is it covered? | Entries |
|---|---:|
| Yes | 65 |
| In part: beast does the job, but something is missing that you may notice | 122 |
| No | 80 |
| Only of use for that project itself, such as its installer | 40 |

**You need not choose.** `/beast` also looks through the skills you have installed and takes the one that fits best. Switch an original off only if you miss nothing in the last column.

| If you use | beast does it with | Keep it if you want |
|---|---|---|
| [Superpowers](https://github.com/obra/superpowers): systematic-debugging, verification-before-completion | `debug`, `prove`, and a second look at claims | Skills that start by themselves. For beast this takes [one line in CLAUDE.md](../README.md#more-details) |
| [Ponytail](https://github.com/DietrichGebert/ponytail) | `lean`, `build`, `review` | Short code in every session without a command, and rounds of review that push and answer by themselves |
| [Matt Pocock's skills](https://github.com/mattpocock/skills) | `plan` with its long interview, `build`, `debug`, `review`, `research`, `recall`, `decide` | Lessons on a subject, sorting incoming issues, writing articles, scripts that lead through a setup |
| [gstack](https://github.com/garrytan/gstack) | `plan`, `review`, `ship`, `prove`, `brief`, `coach`, `lean` and the guard | A real browser, tests on an iPhone, page designs, PDF, a watch over the live site, the opinion of another company's model |
| [claude-mem](https://github.com/thedotmack/claude-mem) | `recall` | Notes that are added to every session without asking, search by meaning, notes older than the session logs, several computers |
| [Context7](https://github.com/upstash/context7) | `docs` | Help that starts by itself, and examples from its index for packages that you have not installed |
| [BuildPartner](https://github.com/austinmarchese/buildpartner-plugin) | `coach`, `research`, `brief`, `doctor` | Social networks, video transcripts, pages that block robots, courses, a team page |
| [Elephant-Goldfish Model](https://github.com/google/elephant-goldfish-model) | `plan` with fresh readers, and the project audit of `/beast` | Long design documents, written and approved section by section |
| [i-have-adhd](https://github.com/ayghri/i-have-adhd) | `focus`, also as an output style | Nothing that we know of |
| [Humanizer](https://github.com/blader/humanizer) | `humanize` | Its longer list of signs |
| [diagram-design](https://github.com/cathrynlavery/diagram-design) | `draw` | Charts of numbers (Claude Code brings `dataviz` for those), clickable or animated pictures, draw.io and Excalidraw files, special signs of a trade |
| Brand skill of [UI UX Pro Max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) | `brand` | Its forms for mission and pitch, and rules for picture files |
| [MarkItDown](https://github.com/microsoft/markitdown) | `read` | Speech and video, web addresses, text recognition in a cloud, formulas as LaTeX |
| architecture-decision-records | `decide` | Nothing that we know of |
| skill-creator of Anthropic | `skill` | Its page for judging results side by side, and the tuning of descriptions |
| deep-research, morning and import-memory of Anthropic | `research`, `brief`, `recall` | A broad survey by several researchers, a drawn page, entries in Claude's own memory |
| google-workspace of Anthropic | nothing | All of it: careful changes in Google documents, tables and slides |

## Side by side

Fifteen of these jobs could be compared directly. On 26 December 2026 helpers who knew neither skill wrote two new tasks for each job. Claude Sonnet 5.6 solved every task once with beast and once with the original, under the same rules. Judges who did not know which answer was whose gave marks from 0 to 10 for the whole result, from the wish to what the user has in hand, and put one answer first.

| Job | beast | Original | Its mark | Put first |
|---|---:|---|---:|---|
| `read` | 8.5 | markitdown-convert | 6.8 | 1 to 1 |
| `plan` * | 9.0 | [Elephant-Goldfish Model: egm-lite](https://github.com/google/elephant-goldfish-model) | 7.5 | 2 to 0 |
| `review` | 8.5 | [gstack: review](https://github.com/garrytan/gstack) | 7.0 | 2 to 0 |
| `humanize` | 8.5 | [Humanizer](https://github.com/blader/humanizer) | 7.5 | 1 to 1 |
| `brief` * | 8.5 | Anthropic: morning | 7.8 | 2 to 0 |
| `draw` | 8.0 | [diagram-design](https://github.com/cathrynlavery/diagram-design) | 7.3 | 1 to 1 |
| `lean` | 8.8 | [Ponytail](https://github.com/DietrichGebert/ponytail) | 8.0 | 2 to 0 |
| `ship` | 9.0 | [gstack: ship](https://github.com/garrytan/gstack) | 8.3 | 2 to 0 |
| `skill` | 9.0 | Anthropic: skill-creator | 8.3 | 2 to 0 |
| `debug` | 8.8 | [Superpowers: systematic-debugging](https://github.com/obra/superpowers) | 8.3 | 2 to 0 |
| `decide` * | 8.5 | architecture-decision-records | 8.0 | 2 to 0 |
| `build` | 8.3 | [Matt Pocock: tdd](https://github.com/mattpocock/skills) | 8.0 | 1 to 1 |
| `focus` | 8.0 | [i-have-adhd](https://github.com/ayghri/i-have-adhd) | 7.8 | 1 to 0, once even |
| `brand` * | 7.5 | [UI UX Pro Max: brand](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) | 7.5 | 1 to 1 |
| `prove` * | 8.5 | [Superpowers: verification-before-completion](https://github.com/obra/superpowers) | 8.5 | 1 to 1 |
| **Average** | **8.5** | | **7.8** | 23 to 6, once even |

A star marks a second round. In the first one these five were behind or level: `brief` (7.3 against 8.3), `brand` (7.5 against 8.3), `prove` (8.0 against 8.5), `decide` (7.5 against 7.8) and `plan` (7.8 against 8.0). Their texts were corrected with what the judges had written, and compared again on tasks that were new to both sides.

**Read it with care.** Two tasks for a job are few, and a gap of less than half a point means nothing. The makers of beast ordered the tasks and the marks, and helpers that are Claude too did both. Both sides worked without helper agents, the web and accounts, and several originals can do more than such a task shows. After the marks seven of our texts got small corrections, which were tried on the first tasks but not judged again. Not compared, because they need a server, an account or the open web: Context7, claude-mem, BuildPartner, deep-research, import-memory and google-workspace. Every mark is in [evidence/duels.csv](../evidence/duels.csv).

## What beast leaves out on purpose

- **Starting by itself.** It says nothing until you call it. Who wants it always on writes one line into CLAUDE.md, or creates the file `~/.beast/always-on` for the guard alone.
- **Everything that needs a server, an account or your sign-ins,** such as social networks, cloud memory, paid models or a browser of its own.
- **Commits, pushes, merges and messages without a question.** Some collections do all of this in one run after a single yes.
- **Numbers that nobody measured,** such as a health score from 0 to 10.

Something here is wrong or out of date? Please [open an issue](https://github.com/AkashLazasrous/beast/issues). These projects change quickly, and beast would not exist without them.
