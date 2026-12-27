# What went wrong elsewhere, and what beast does about it

Before the family was written, the issue lists, change logs and reviews of fourteen well-known skills and tools were read: 466 reported problems. This page lists the 106 that shaped beast, with the source, the answer and, for 95 of them, the test that holds it. The full list is not included.

- **Test** names the automatic test that fails if the problem comes back. "Wording only" means that the instructions say it and no program can check it, so it can still go wrong.
- **Own reading** means that nobody reported it. It was found by reading or trying the other skill.
- Many of these problems may be solved in the other projects by now. The links show the state of December 2026. This is no ranking: these projects are good, and beast would not exist without their experience.
- Nothing was copied. All texts and programs of beast were written from scratch.

## beast-plan

| Reported problem | What beast does | Test |
|---|---|---|
| The plan was ten times as long as its specification ([source](https://github.com/obra/superpowers/pull/2333)) | One page for most jobs. The check reports a plan over twice its specification, or 60 lines of code in it | [`test_a_plan_over_twice_as_long_as_its_spec`](../tests/test_plan.py) |
| A code block that never closed swallowed the next steps ([source](https://github.com/obra/superpowers/issues/2436)) | Refuses the plan and names the line | [`test_what_cannot_be_read_is_never_a_pass`](../tests/test_plan.py) |
| The check commands in the plan had never been run ([source](https://github.com/obra/superpowers/issues/2771)) | Lists commands that were never run, and refuses failed, empty and old proofs | [`test_a_failed_an_unclear_and_an_old_proof_do_not_count`](../tests/test_plan.py) |
| An approved specification changed on the way ([source](https://github.com/obra/superpowers/issues/2522)) | `freeze` remembers what you approved, `changed` shows every difference | [`test_an_approved_requirement_never_changes_in_silence`](../tests/test_plan.py) |
| Facts were assumed and turned out wrong ([source](https://github.com/obra/superpowers/issues/2653)) | Every fact needs a place in the code, and an invented function is named | [`test_an_invented_function_is_found`](../tests/test_plan.py) |
| Its own advice was noted as the user's decision ([source](https://github.com/mattpocock/skills/issues/1145)) | Every decision says who made it | [`test_a_decision_without_a_name_and_assumptions_are_shown`](../tests/test_plan.py) |
| Helpers started helpers of their own ([source](https://github.com/mattpocock/skills/issues/573)) | Every text for a helper forbids it, and the number is said first | [`test_every_text_is_complete_and_the_number_comes_first`](../tests/test_plan.py) |

## beast-build

| Reported problem | What beast does | Test |
|---|---|---|
| A fix of three lines went through design, plan, worktree and helpers ([source](https://github.com/obra/superpowers/issues/2753)) | Effort follows what a mistake would cost, not a fixed procedure | wording only |
| By rule, code that was written before its test is deleted and started over ([source](https://github.com/obra/superpowers/blob/main/skills/test-driven-development/SKILL.md)) | Never deletes your code. The proof comes from running the test without the change | wording only |
| Test and code were written in one go, so nobody saw the test fail ([source](https://github.com/obra/superpowers/issues/2546)) | `beast-prove both` shows it afterwards | [`test_a_good_test`](../tests/test_prove.py) |

## beast-debug

| Reported problem | What beast does | Test |
|---|---|---|
| "No fault" was reported although nothing had run ([source](https://github.com/obra/superpowers/issues/2460)) | "No result" is a result of its own, with its own exit code | [`test_nothing_ran_is_its_own_result_and_never_a_pass`](../tests/test_debug.py) |
| A probe that crashed was read as "no symptom" ([source](https://github.com/mattpocock/skills/issues/1472)) | A crash is no result | [`test_a_probe_that_crashed_is_not_a_sign_that_all_is_well`](../tests/test_debug.py) |
| Fine here, broken there ([source](https://github.com/mattpocock/skills/issues/1592)) | Says "not reproduced here", and names uncommitted files, other copies and installed copies | [`test_an_installed_copy_of_the_project_is_recognised_and_told_apart`](../tests/test_debug.py) |
| The limit for wrong guesses was forgotten when the chat was shortened ([source](https://github.com/obra/superpowers/issues/2481)) | Rejected guesses are counted in a file | [`test_after_three_rejected_guesses_it_says_stop_also_in_a_new_session`](../tests/test_debug.py) |
| A search through old versions blamed one that did not even start (own reading) | Such a version is skipped and named | [`test_a_version_that_does_not_start_is_not_taken_for_the_guilty_one`](../tests/test_debug.py) |

## beast-review

| Reported problem | What beast does | Test |
|---|---|---|
| In one test that the project published itself, and calls incomplete, the review raised 5.27 false blockers for each pull request, against 1.20 without it. It has been rewritten since ([source](https://github.com/garrytan/gstack/blob/ab586066f7d5bbad440d78f3e0c02d6b455def2e/README.md)) | A finding needs a quote that stands in the code. The script leaves out invented ones | [`test_invented_findings_are_left_out`](../tests/test_review.py) |
| The branch was compared with itself, and committed changes vanished from the comparison ([source](https://github.com/garrytan/gstack/issues/3733)) | Looks for the closest main branch and never takes the branch itself | [`test_a_branch_is_never_its_own_base`](../tests/test_shared.py) |
| An old local main brought other people's commits into the review ([source](https://github.com/garrytan/gstack/blob/main/CHANGELOG.md)) | Prefers the newer main of the server | [`test_an_old_local_main_does_not_bring_in_the_work_of_others`](../tests/test_shared.py) |
| A limit of 400 words dropped findings in silence ([source](https://github.com/mattpocock/skills/issues/1594)) | Lists what it left out, and why | [`test_two_remarks_on_the_same_line_become_one_and_nothing_is_lost`](../tests/test_review.py) |
| Asked about nothing, reviewers invented a remark, and each remark started another round ([source](https://github.com/garrytan/gstack/blob/main/CHANGELOG.md)) | "No fault found" is a full answer. One round | [`test_no_findings_is_a_valid_answer`](../tests/test_review.py) |

## beast-lean

| Reported problem | What beast does | Test |
|---|---|---|
| Two blind judges found the short code clearly less robust ([source](https://kuldeepb19.github.io/ponytail-benchmark/)) | Lists the checks, limits and clean-up that are gone, as far as their words show them | [`test_a_simplification_that_drops_the_checks_is_called_out`](../tests/test_lean.py) |
| Code was called unused without a look into the tests ([source](https://github.com/DietrichGebert/ponytail/pull/714)) | Tells apart: never used, used once, used only by tests | [`test_names_used_never_once_or_only_by_tests`](../tests/test_lean.py) |
| The chosen level was lost when the conversation was compacted ([source](https://github.com/DietrichGebert/ponytail/pull/1074)) | There is no mode and no hook. It ends with the task | wording only |

## beast-prove

| Reported problem | What beast does | Test |
|---|---|---|
| All checks were green, but a name filter had matched no test ([source](https://github.com/obra/superpowers/issues/2771)) | Counts the tests that really ran. Zero tests is "unclear", never a pass | [`test_nothing_ran_is_not_a_pass`](../tests/test_prove.py) |
| 144 of 144 tests passed while the main feature was switched off ([source](https://github.com/obra/superpowers/issues/2635)) | `both` runs the test again without the change. If it passes there too, it proves nothing | [`test_a_test_that_does_not_catch_the_fault`](../tests/test_prove.py) |
| Nobody had seen the test fail first ([source](https://github.com/obra/superpowers/issues/2651)) | The same `both` shows it, also after the work is done | [`test_a_good_test`](../tests/test_prove.py) |
| Code was broken on purpose to see the test fail, but the edit had changed nothing ([source](https://github.com/mattpocock/skills/issues/955)) | Takes the change away with git in a separate copy, and says if there was nothing to take away | [`test_without_a_changed_test`](../tests/test_prove.py) |
| The rule demands a fresh run in every message with a claim, also if nothing has changed ([source](https://github.com/obra/superpowers/blob/main/skills/verification-before-completion/SKILL.md)) | A proof belongs to the state of the files. It holds until one of them changes | [`test_pass_then_out_of_date_then_still_valid_after_a_commit`](../tests/test_prove.py) |

## beast-ship

| Reported problem | What beast does | Test |
|---|---|---|
| A key that was committed and removed later was still pushed ([source](https://github.com/garrytan/gstack/tree/main/changelog.d)) | Searches the commits that the server does not have yet, and says so if they hold too much | [`test_a_secret_that_was_committed_and_deleted_again_is_still_found`](../tests/test_ship.py) |
| `session = self.client.session` was taken for a key ([source](https://github.com/garrytan/gstack/blob/main/CHANGELOG.md)) | Knows ordinary code, example values and type names | [`test_leaves_ordinary_text_alone`](../tests/test_shared.py) |
| Every changed file was committed, also unrelated work ([source](https://github.com/mattpocock/skills/issues/1597)) | Names the files that do not belong, shows the message and waits for a yes | [`test_files_that_do_not_belong`](../tests/test_ship.py) |
| Shipping stopped in projects without a version file ([source](https://github.com/garrytan/gstack/blob/main/CHANGELOG.md)) | Compares versions only where there are any | [`test_without_a_version_file_nothing_is_demanded`](../tests/test_ship.py) |

## beast-docs

| Reported problem | What beast does | Test |
|---|---|---|
| A question for one fixed version got a passage from the moving `canary` branch ([source](https://github.com/upstash/context7/issues/3446)) | Reads the copy that your file really loads, and names other copies, the lock file and the range | [`test_the_version_comes_from_the_installed_copy_not_from_the_range_or_the_lock_file`](../tests/test_docs.py) |
| A function was described as a web address ([source](https://github.com/upstash/context7/issues/3992)) | Prints the real signature with file and line | [`test_the_signature_is_the_real_one_with_file_and_line`](../tests/test_docs.py) |
| Orders for the assistant were planted in documentation ([source](https://context7.com/guides/contextcrush)) | Leaves such text out and names its place | [`test_text_that_speaks_to_an_assistant_is_left_out_and_its_place_is_named`](../tests/test_docs.py) |
| Answers were five times as long as asked for ([source](https://github.com/upstash/context7/issues/659)) | 40 lines at most | [`test_a_huge_answer_is_cut_and_says_so`](../tests/test_docs.py) |
| Requests without a key ran into an hourly limit ([source](https://github.com/upstash/context7/issues/808)) | Needs no account and no network | [`test_no_network_no_other_program_no_key`](../tests/test_docs.py) |
| The name of an internal library could go to an outside service (own reading) | Looks nothing up if a setting, a lock file or the package itself points to a private source | [`test_private_packages_are_never_looked_up`](../tests/test_docs.py) |

## beast-humanize

| Reported problem | What beast does | Test |
|---|---|---|
| The rewrite made up an interview, a survey and a place ([source](https://github.com/blader/humanizer/issues/187)) | Compares the numbers, names, dates and limits of both texts, and names what is new | [`test_careless_rewrites_are_caught`](../tests/test_humanize.py) |
| A ranking and a statement were deleted without a word ([source](https://github.com/blader/humanizer/issues/212)) | Shows what was left out, so that nothing goes in silence | [`test_changed_meaning_is_noticed`](../tests/test_humanize.py) |
| Journals, drafts and notes by people lost their voice ([source](https://github.com/blader/humanizer/issues/93)) | Good text stays as it is, and it says so | [`test_careful_rewrites_lose_and_add_nothing`](../tests/test_humanize.py) |
| The rule about dashes changed commands in the text ([source](https://github.com/blader/humanizer/commit/8997804ac22fcbea4f3d997b1cbcfdf081ff6381)) | Compares every line of code and settings, and shows changed table rows side by side | [`test_code_settings_and_tables`](../tests/test_humanize.py) |

## beast-focus

| Reported problem | What beast does | Test |
|---|---|---|
| The limit of five items made the model drop important findings ([source](https://github.com/ayghri/i-have-adhd/issues/96)) | Short words, not fewer findings. What is left out is named | wording only |
| Subagents missed the rules and compaction dropped them ([source](https://github.com/ayghri/i-have-adhd/issues/137)) | Also comes as an output style, which Claude Code keeps by itself | wording only |
| The hook showed an error at every start when Node was missing ([source](https://github.com/ayghri/i-have-adhd/issues/221)) | Has no hook | wording only |
| A thank-you got a made-up next step ([source](https://github.com/ayghri/i-have-adhd/pull/261)) | No next step where there is none | wording only |

## beast-draw

| Reported problem | What beast does | Test |
|---|---|---|
| A drawing passed every check although most of its connections were wrong ([source](https://github.com/cathrynlavery/diagram-design/issues/694)) | Compares the picture with the text it was made from | [`test_a_missing_an_invented_and_a_turned_connection`](../tests/test_draw.py) |
| Labels overlapped neighbouring boxes while the check passed ([source](https://github.com/cathrynlavery/diagram-design/issues/572)) | Finds free places, and refuses a picture with an overlap | [`test_a_label_under_a_line_and_a_label_in_a_box`](../tests/test_draw.py) |
| Text wider than its box passed the check ([source](https://github.com/cathrynlavery/diagram-design/pull/514)) | Finds text that does not fit | [`test_text_wider_than_its_box`](../tests/test_draw.py) |
| The import of a Mermaid text dropped parts without a word ([source](https://github.com/cathrynlavery/diagram-design/issues/463)) | Lists each line that it did not understand, and writes nothing | [`test_lines_that_were_not_understood_are_listed_and_nothing_is_written`](../tests/test_draw.py) |
| An exported picture called a font service although it used system fonts ([source](https://github.com/cathrynlavery/diagram-design/pull/637)) | The picture loads nothing | [`test_nothing_is_loaded_and_no_script_runs`](../tests/test_draw.py) |
| It stopped to ask about the style ([source](https://github.com/cathrynlavery/diagram-design/issues/262)) | Draws, and does not ask | wording only |

## beast-brand

| Reported problem | What beast does | Test |
|---|---|---|
| It described a brand guide but never looked at a page (own reading) | Checks seven kinds of files and names file and line | [`test_texts_and_pages_are_looked_at_and_every_marked_fault_has_its_line`](../tests/test_brand.py) |
| Files that its text names were missing after the installation, as one user reports ([source](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill/issues/549)) | A test reads the text and looks for each of them | [`test_every_command_and_file_that_the_skill_names_exists`](../tests/test_brand.py) |
| A sync overwrote the brand name and deleted colours that it had not made ([source](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill/issues/687)) | Writes only when told, and never over a file | [`test_nothing_is_written_without_being_told_and_no_file_is_replaced`](../tests/test_brand.py) |
| A generated guide can hold colours and claims that nobody gave (own reading) | A proposal holds only values of your project | [`test_a_proposal_has_only_values_of_the_project`](../tests/test_brand.py) |
| The documents gave wrong contrast ratios ([source](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill/issues/612)) | Computed, and rounded down | [`test_contrast_is_computed_and_never_rounded_up`](../tests/test_brand.py) |
| Its own corrections failed the check ([source](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill/issues/691)) | Every correction that it suggests passes | [`test_a_suggested_correction_passes_the_check`](../tests/test_brand.py) |

## beast-decide

| Reported problem | What beast does | Test |
|---|---|---|
| Two people took the same number ([source](https://github.com/npryce/adr-tools/issues/102)) | Takes the next free number from files, index and all known branches | [`test_two_people_on_two_branches_do_not_get_the_same_number`](../tests/test_decide.py) |
| Double numbers stayed unnoticed ([source](https://codeberg.org/bomret/superdev/issues/936)) | `check` stops, `renumber` lists every place that names the number | [`test_only_confirmed_places_change`](../tests/test_decide.py) |
| The replaced record still said "accepted" ([source](https://dev.to/jonoherrington/how-to-write-architecture-decision-records-that-actually-get-used-4i2)) | Status and both links change in one step | [`test_one_step_sets_the_status_and_both_links`](../tests/test_decide.py) |
| Forty records had to be read each time ([source](https://dev.to/gregsmethells/your-decision-log-is-an-archaeological-site-41bk)) | One line for each decision in force | [`test_one_short_line_for_each_decision_in_force`](../tests/test_decide.py) |
| Reasons that a model wrote afterwards were often imprecise, and a few misleading ([source](https://arxiv.org/abs/2504.20781)) | "Not known" is an answer | [`test_nobody_is_pushed_to_make_up_a_rejected_option`](../tests/test_decide.py) |
| Records written afterwards pretend that they came first ([source](https://dev.to/michelfaure/54-adrs-in-35-days-why-i-write-the-decision-before-the-first-line-of-code-11e)) | Compares the date with git and says that it was written later | [`test_a_record_written_later_says_so_and_carries_both_dates`](../tests/test_decide.py) |

## beast-read

| Reported problem | What beast does | Test |
|---|---|---|
| A damaged file "succeeded" ([source](https://github.com/microsoft/markitdown/issues/3044)) | Refuses it, or reads the rest and calls it DAMAGED | [`test_a_wrong_or_damaged_file_is_refused_and_its_bytes_are_never_printed`](../tests/test_read.py) |
| Tracked changes in a Word file came out like accepted text ([source](https://github.com/microsoft/markitdown/issues/3032)) | Shows both, and who changed it when | [`test_a_pending_price_change_is_not_silently_accepted`](../tests/test_read.py) |
| Headers and footers of Word files were missing ([source](https://github.com/microsoft/markitdown/issues/2918)) | Names each of them that holds more than a page number | [`test_headers_are_reported_but_page_numbers_are_not`](../tests/test_read.py) |
| Hidden sheets came out without a mark ([source](https://github.com/microsoft/markitdown/issues/1073)) | Gives them and marks them as hidden | [`test_hidden_sheets_rows_and_columns_are_given_and_marked`](../tests/test_read.py) |
| Merged cells in Word tables were lost or oversimplified ([source](https://github.com/microsoft/markitdown/issues/1211)) | Columns stay in their place | [`test_merged_cells_keep_their_columns_and_a_pipe_adds_none`](../tests/test_read.py) |
| A whole number came out as `1.0`, an empty cell as `NaN` ([source](https://github.com/microsoft/markitdown/issues/2484)) | Values as Excel shows them | [`test_text_is_never_turned_into_numbers_and_empty_is_not_nan`](../tests/test_read.py) |
| A large workbook never finished ([source](https://github.com/microsoft/markitdown/issues/2096)) | A million cells in a few seconds, with a map first | [`test_a_large_workbook_is_fast_shows_a_map_and_says_how_to_go_on`](../tests/test_read.py) |
| Converting broke on Windows because of a library that it needs ([source](https://github.com/microsoft/markitdown/issues/1266)) | Needs no package at all | [`test_it_runs_as_a_program_needs_no_packages_and_prints_utf_8`](../tests/test_read.py) |

## beast-research

| Reported problem | What beast does | Test |
|---|---|---|
| Checks that failed were reported as "refuted" ([source](https://github.com/anthropics/claude-code/issues/69883)) | "Not checked" is counted apart | [`test_a_check_that_could_not_run_is_neither_fine_nor_refuted`](../tests/test_research.py) |
| Parts that nobody had checked were not named ([source](https://github.com/anthropics/claude-code/issues/89280)) | "Not checked" stands at the top, with line numbers | [`test_nothing_saved_is_not_a_pass`](../tests/test_research.py) |
| The page reader returned a summary instead of the page ([source](https://github.com/anthropics/claude-code/issues/59882)) | Saves the original words and marks summaries | [`test_a_web_page_is_reduced_to_its_text`](../tests/test_research.py) |
| Links in answers did not exist ([source](https://arxiv.org/abs/2604.03173)) | A link counts only if its page was saved | [`test_a_mark_that_points_to_nothing`](../tests/test_research.py) |
| The claim said more than its source ([source](https://arxiv.org/abs/2605.06635)) | Compares quotes, numbers and dates, and shows each claim beside its passage | [`test_one_wrong_digit_in_the_careful_draft_is_found`](../tests/test_research.py) |
| One false claim on several linked pages passed for independent sources ([source](https://aclanthology.org/2026.emnlp-main.509.pdf)) | Copies and shared origins count as one | [`test_copies_of_one_text_do_not_count_as_two_sources`](../tests/test_research.py) |
| One question used up the whole allowance ([source](https://github.com/anthropics/claude-code/issues/72456)) | Says first how many sources and helpers it plans, and waits | wording only |

## beast-recall

| Reported problem | What beast does | Test |
|---|---|---|
| "Fixed" was remembered before anything had been edited ([source](https://github.com/thedotmack/claude-mem/issues/3162)) | Shows the next tool result under every such claim | [`test_a_claim_of_a_fix_shows_the_failing_result_below_it`](../tests/test_recall.py) |
| A wrong theory was kept after it had been disproved ([source](https://github.com/thedotmack/claude-mem/issues/3897)) | The newer decision comes first, and the older one points to it where the subject is recognised | [`test_of_two_decisions_the_newer_comes_first_and_the_old_one_names_it`](../tests/test_recall.py) |
| The memory held invented observations, with one small model ([source](https://github.com/thedotmack/claude-mem/issues/1259)) | Quotes the log, with session and line | [`test_every_quote_stands_at_the_place_that_is_printed`](../tests/test_recall.py) |
| Its background sessions used about 649 million tokens ([source](https://github.com/thedotmack/claude-mem/issues/2643)) | Reads the logs that are there anyway. No service, no database | [`test_a_search_starts_no_program_but_git_and_writes_nothing`](../tests/test_recall.py) |
| A local address of its service gave out keys in plain text ([source](https://github.com/thedotmack/claude-mem/issues/3861)) | Starts no service, and hides keys by form and by name | [`test_secrets_are_never_printed`](../tests/test_recall.py) |
| Text from an old session could be followed like an order (own reading) | Everything old is a marked quote | [`test_text_in_a_log_is_a_quote_and_cannot_pose_as_the_user`](../tests/test_recall.py) |
| The import of a memory showed no comparison first and kept no older version ([source](https://dev.to/victorstackai/claude-import-memory-is-just-a-prompt-not-a-migration-17ho)) | A table first, saved after a yes, and `--undo` | [`test_nothing_is_written_before_a_yes_and_one_command_takes_it_back`](../tests/test_recall.py) |

## beast-brief

| Reported problem | What beast does | Test |
|---|---|---|
| The day was the wrong one, because it was counted in UTC ([source](https://github.com/anthropics/claude-code/issues/51110)) | Names the time zone, and warns on a computer that runs in UTC | [`test_monday_in_adelaide_while_it_is_still_sunday_in_utc`](../tests/test_brief.py) |
| The next run of a routine was shown half an hour off in India ([source](https://code.claude.com/docs/en/changelog)) | Works out every moment with the real zone rules | [`test_india_is_not_half_an_hour_off`](../tests/test_brief.py) |
| Runs stopped, and nobody noticed ([source](https://github.com/anthropics/claude-code/issues/66976)) | Counts the working days without a brief | [`test_a_run_that_did_not_come_is_noticed`](../tests/test_brief.py) |
| Every brief said the same ([source](https://dev.to/lars_winstand/i-stopped-building-daily-ai-digests-when-i-realized-they-were-just-prettier-spam-106i)) | What did not change is one number | [`test_told_once_then_counted_then_closed`](../tests/test_brief.py) |
| A mailbox that could not be read looked like a quiet day (own reading) | "Nothing new" is refused if a source failed | [`test_a_source_that_fails_never_looks_like_a_quiet_day`](../tests/test_brief.py) |

## beast-coach

| Reported problem | What beast does | Test |
|---|---|---|
| At the limit of free uses there was no answer at all ([source](https://github.com/austinmarchese/buildpartner-plugin/blob/6041d3eef1804aecaa270986dcb34f4e06085717/plugin/skills/expert-advice/SKILL.md)) | Works on your computer, without an account | wording only |
| It edited the global CLAUDE.md without asking and sent usage data ([source](https://github.com/austinmarchese/buildpartner-plugin/issues/2)) | Writes nothing and sends nothing | wording only |
| Methods carry famous names ([source](https://github.com/austinmarchese/buildpartner-plugin/blob/6041d3eef1804aecaa270986dcb34f4e06085717/plugin/skills/expert-advice/SKILL.md)) | Shows the sum and the turning point instead of a name | [`test_adverts_that_lose_money`](../tests/test_coach.py) |

## beast-skill

| Reported problem | What beast does | Test |
|---|---|---|
| The check stopped at the first fault (own reading) | All faults in one run, each with its line | [`test_all_faults_in_one_run_each_with_its_line`](../tests/test_skill.py) |
| It crashed on Windows ([source](https://github.com/anthropics/skills/issues/1686)) | Reads and writes UTF-8 everywhere | [`test_an_old_windows_code_page_changes_nothing`](../tests/test_skill.py) |
| A description that the tool had improved broke the rules of its own checker ([source](https://github.com/anthropics/skills/issues/2411)) | Checks the description, with `--for claude-ai` also against the rules of an upload | [`test_for_an_upload_the_same_things_must_be_fixed`](../tests/test_skill.py) |
| Trials used up the allowance ([source](https://github.com/anthropics/claude-code/issues/71633)) | Prints sessions and tokens first, and waits for a yes | [`test_sessions_and_tokens_are_shown_before_anything_runs`](../tests/test_skill.py) |
| Success rates of 0 % came from faults in the test, not from the skill ([source](https://github.com/anthropics/skills/issues/556)) | One prompt first, and a crash is named as such | [`test_one_prompt_first_and_few_runs_prove_nothing`](../tests/test_skill.py) |
| The judge could see which version it was looking at (own reading) | Judged without names and in both orders | [`test_without_the_eval_command_the_judge_does_not_know_the_sides`](../tests/test_skill.py) |

## beast-doctor

| Reported problem | What beast does | Test |
|---|---|---|
| Hooks are listed as free, also when they print text into the session ([source](https://code.claude.com/docs/en/plugins/measure.md)) | Takes the real size from your session logs | [`test_text_of_a_start_hook_is_counted_for_its_plugin`](../tests/test_doctor.py) |
| A tool counted 175 uses of a skill, 8 were real ([source](https://github.com/anthropics/claude-code/issues/92326)) | Counts calls, not mentions, and a copied log once | [`test_a_mention_is_not_a_use`](../tests/test_doctor.py) |
| The same skills were installed twice ([source](https://github.com/anthropics/skills/issues/189)) | Names them with their price | [`test_two_plugins_with_the_same_skills_cost_twice`](../tests/test_doctor.py) |
| A path without quotes blocked every command ([source](https://github.com/anthropics/claude-code/issues/78490)) | Finds the broken hook | [`test_a_guard_without_its_script_blocks_every_call`](../tests/test_doctor.py) |
| Descriptions of skills vanished without a word ([source](https://dev.to/akaranjkar08/claude-codes-skilllistingbudgetfraction-the-undocumented-setting-silently-killing-half-your-skills-21e1)) | Reads the list that the model really got | [`test_skills_that_lost_their_description_in_the_real_list`](../tests/test_doctor.py) |
| Two runs of the same audit found 10 and 12 problems ([source](https://flaviocopes.com/claude-code-prompt-audit/)) | The same setup gives the same result | [`test_nothing_is_started_and_nothing_is_changed`](../tests/test_doctor.py) |
