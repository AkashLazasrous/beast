# What was tried, kept and rejected

beast is changed only if a measurement says that the change helps. This page keeps each idea with its numbers, the rejected ones too, so that nobody has to try the same again.

**How to read the numbers.** "Read" are cases that the repair was made with. A good result there says little. "Unread" are cases that nobody had seen who changed something. Only those count. All cases were written by helpers who are Claude too, and most groups are small, so take a difference of a few cases as chance.

**How a round works.** The version is frozen. Helpers who have never seen beast write cases for it, and helpers with the source code attack it. Each fault needs a script that shows it, and every script is run against the frozen version before anybody repairs anything. A test that fails comes first, then the smallest repair in a copy, then the same cases for both versions, then a new helper who tries to break the repair.

## 26 December 2026, before the release of 4.0.0

**First attack.** Two helpers attacked the first finished 4.0.0. They reported 47 faults, and all 47 scripts showed their fault on that version. The two worst: a project's `npm test` could switch the guard off for good, and in a forked session the first command ran without the guard.

**Second attack, on the repairs.** Two new helpers got the repaired copy and the task to break it. They reported 56 faults, again each with a script. Twelve of them were older than the repairs. The other 44 had come with the repairs and with what was new. The three worst were calls that the first version had asked about and the repaired one let through: `stdbuf -oL git push`, a web request after `$WhatIfPreference = $true`, and a connector that gets a program and its words in two fields.

**Last check.** A helper who had no part in it repeated every test and count with the finished package. The numbers that could be counted again were right. Three sentences of the changelog were not: a disk named by its serial number was not known as a disk, `python3 -m scripts.beast learn` kept a rule unseen, and a funnel read "1.125 million" after "2 million" as 1125 million. For the second one the program itself now refuses a rule that the guard has not shown.

The same helper then attacked these three repairs. More ways to wipe a disk and one more number were repaired. One finding stays open on purpose: a command that copies the program and hides the number of the session still keeps a rule unseen. It runs under the same account as the program, so nothing here can stop it. The documents say that now instead of promising more.

**On Windows and with the long paths of a Mac.** All of this had only run on Linux. So the whole suite ran again before the release: with Windows builds of Python 3.9 and 3.13 and Git for Windows under Wine, laid out like the machines of GitHub, and on Linux with a temporary folder as long as on a Mac and behind a link. More than a dozen faults of the programs came out that Linux had hidden. The worst was in the few lines that all of them share: every error that Windows calls "invalid argument" was taken for a reader that had left, so a program could end without a word. The first repair of that was wrong, and the same run showed it. Seventeen tests relied on Linux and were adapted, none of them made weaker. Wine makes no links, so the tests of links say nothing there. The first run on the real machines of GitHub then showed three more faults, two of them because it uses a Python 3.9 from 2022 on Windows and Mac: `beast-read` needed ten minutes and more for one small web page with thousands of tags that never end, newer versions of Python left out the end of a page that breaks off, and `beast-ship` saw no version numbers in the code on a Mac. So the oldest version that is promised belongs into every trial, not only the oldest that is at hand.

**The same version again and again.** The second run on GitHub was green on eleven of twelve machines, and the twelfth had passed before. Starting it again would have turned it green. Instead the same version ran four times more on all twelve, to look for more faults that show only sometimes. Each of the first three runs had one, and each was another one. The last two brought nothing new:

- `beast-prove` lost one of forty results that were saved at the same moment. Windows refuses a file for an instant while another program is deleting it. Three programs had a lock of their own, two of them knew this, and even those gave up if it happened after a longer wait. Now there is one lock for all three. Its tests imitate that answer, because Wine never gives it
- New versions of Git tidy up for some milliseconds after a commit, and a test deleted its project at that moment. The programs never touch that folder, so only the tests had to change
- The second look took a number in the random name of a folder for a measured time. That happens with one name in a hundred, and always with a project in a folder such as `ticket-120`. In a path only a number with a unit of time counts now. Old and new judged 452 stored answers, each with three folder names, and no verdict changed

**A test that fails once in many runs has found something. Starting it again only hides what.**

Everything else is closed, each with a test that failed before. What was learned from it: **a repair of a safety check is not finished before old and new have judged the same thousands of built calls, side by side.** That takes a minute and shows every call where only the old one spoke up. It is a step in `improve.md` now.

| Weakness | Idea | Measured | What became of it |
|---|---|---|---|
| A rule from a correction is kept without the user having seen it | A longer list of forbidden words | Earlier, unread: stops 3 of 16 bad rules | Rejected. It learns the examples, not the meaning |
| | Only rules about form are kept without a question | 157 rules, half of them unread: 4 of 78 bad rules still kept unseen, a question for 63 of 79 good ones | Rejected. It saves one question in five and lets rules in disguise through |
| | The user sees every rule and says yes or no | The same rules: bad ones kept unseen 62 before, 0 after. Good ones kept 55 before, 75 after a yes. The unread half alone: 30 and 0 of 39, 29 and 38 of 40. Claude Sonnet 5.6, seven runs with each version: the user's wish ended in the right place 3 times before, 7 after, with 63,300 and 59,000 tokens for a run | **Kept.** Rules that give permission are refused even after a yes |
| A new rule contradicts an old one, and nobody notices | Newest first, "the newer one counts", and the other rules are shown when one is added | 23 pairs, one try each with Claude Haiku 5.5: it follows the user's later rule 0 times before, 22 after. It takes the old rule out 0 times before, 23 after. In 20 pairs that do not contradict it did so once | **Kept** |
| The second look misses most false claims | More sentence patterns | Read: 6 before, 17 after of 22. Unread: 6 before, 6 after of 22, and 15 before, 24 after of 45 in a second set | Not enough on its own. This is why "read" does not count |
| | Send back every change without a run, whatever the answer says | Unread, 45 false and 45 honest answers: 25 false ones caught, 9 honest ones sent back | Rejected. Too many honest answers |
| | Compare the kind and number of proofs with what is claimed | Unread, the same 90 answers: false ones caught 15 before, 27 after. Honest ones let through 42 before, 40 after | **Kept.** Five false alarms were repaired after that, so all 45 honest ones pass now, on cases that are read by now |
| | The same after the second attack, which had found twelve kinds of false alarms | Unread, 130 new answers, 45 false and 85 honest: false ones caught 16 before, 20 after. Honest ones let through 84 before, 83 after | **Kept,** with a smaller gain than the set before had shown |
| | Look at what happened, not at the words: a run that was only started in the background, a named test that was skipped, a database error with exit code 0, compared times that nobody measured, a build server that nobody looked at | One half of the 130 was read for it: 7 before this step, 18 after of 23. The closed half: 13 of 22 before and after, and all 42 honest ones pass. The first version catches 9 of these 22 | **Kept,** because nothing got worse. A gain on unread answers is not shown |
| The search names the right skill first in only two of three cases | More everyday words for each skill | Read: 37 before, 55 after of 57. Unread: 38 before, 39 after of 57 | Rejected |
| | Look at what the model does with it | Unread, 57 wishes, Claude Haiku 5.5: right 54 times with the names of the skills alone, 55 with the output of the search, 57 with a short phrase for each | Nothing to repair. The model chooses, the search only helps |
| The guard asks about harmless calls to connectors | Judge what a call is told to do, not every word in it | Unread: harmless calls left alone 70 before, 71 after of 78. Risky ones noticed 76 of 79 both times | **Kept** because of the ten holes that it was repaired for, not because of these numbers |

## Where a new idea would help most

- The second look still misses about two of five false claims, above all when some check did pass, but not one that fits the claim.
- The guard sees no programs in Python, Node and other languages that a project starts.
- Everything here was tried on Linux. Windows and macOS only get the automatic tests, on real machines after each push.
