# Catalog

`beast.py find` prints the two best rows, so there is no need to read this file during a task. The `beast-*` skills come with beast, the others only if they are installed. Names and sources were checked on 25 December 2026. The skills were not benchmarked, so "first choice" is a judgement about fit. Installed names may carry a plugin prefix.

| Task | First choice | Second or different angle | Notes |
|---|---|---|---|
| Review code diff, branch or pull request before commit, push or merge | `beast-review` | `code-review`, `ponytail-review` | A project's own pre-commit skill comes first |
| Audit a whole project or codebase, improve its architecture, dead code, bloat, documents that no longer match the code | `beast-review` after `references/audit.md` | `ponytail-audit`, `egm-drift-report` | |
| Security vulnerability review of code | `beast-review`, then the built-in `/security-review` | `security-audit` of Cloudflare, `security-and-hardening` | Authorised code only. BuildPartner has a skill of the same name that takes its steps from a server |
| Review design document or specification | `beast-plan` with its fresh readers | `egm-review`, `doubt-driven-development` | EGM is for large designs |
| Shape an unclear idea, plan work in several steps, interview about a plan | `beast-plan` | `brainstorming`, `grill-me`, `writing-plans` | For a long interview say so: it finds more when much is open |
| Throwaway prototype or mockup, glossary of the project's words, questionnaire for a colleague who knows the answer | `beast-plan` with its `references/interview.md` | `prototype`, `domain-modeling`, `to-questionnaire` | |
| Debug bug, root cause, failed test, failed deployment or pipeline | `beast-debug` | `systematic-debugging`, `diagnosing-bugs` | Load before proposing a fix |
| Write code test first, implement a feature | `beast-build` | `test-driven-development`, `tdd` | Not for notes or messages |
| Simplify code, remove complexity | `beast-lean` | `ponytail`, `code-simplification` | |
| Challenge a risky decision or migration | `doubt-driven-development` | A fresh subagent | |
| Library or API usage in the installed version | `beast-docs` | `find-docs` of Context7, `source-driven-development`, `microsoft-docs` | |
| Reference and docs of Microsoft: Azure SDK, Service Bus, Bicep, Logic Apps, .NET, C# | `microsoft-docs` | `beast-docs`: its `online` prints the official address | Microsoft, free, no account |
| Verify work complete, fixed or deployed | `beast-prove` | `verification-before-completion` | A project's own check comes first |
| Commit, push, pull request, merge, release, deploy | `beast-ship` | `finishing-a-development-branch` | Every step needs a yes |
| Azure fault in a running service, function or app | `azure-diagnostics` | `azure-messaging` for Service Bus and Event Hubs | Microsoft |
| Azure validate before deployment, Bicep | `azure-validate` | `azure-compliance` | Microsoft |
| Entra app registration | `entra-app-registration` | | Microsoft |
| KQL log queries | `kql` | | Microsoft |
| Terraform style, test, module | `terraform-style-guide`, `terraform-test` | `azure-verified-modules` | HashiCorp |
| CI CD pipeline build | `ci-cd-and-automation` | | |
| Record architecture decision, ADR | `beast-decide` | `documentation-and-adrs`, `architecture-decision-records` | |
| Architecture or flow diagram, org chart, timeline, gantt, quadrant, funnel, venn | `beast-draw` | `diagram-design` | |
| Bar chart, pie chart, scatter plot, heatmap | `dataviz` | Built-in ability | Comes with Claude Code: look in the session's skill list. `beast-draw` has none of these |
| Web interface design, frontend | `frontend-design` | `frontend-ui-engineering` | |
| Test web page in browser | `webapp-testing` | `browser-testing-with-devtools` | |
| Read or convert Word, Excel, PowerPoint, PDF, Outlook message, web page, e-book or feed to Markdown | `beast-read` | `markitdown-convert` | |
| Create or change a Word, Excel, PowerPoint or PDF file | `docx`, `xlsx`, `pptx`, `pdf` | | |
| Create or change a Google Doc, Google Sheet or Google Slides file in Drive | `google-workspace` | The Google Drive connector alone | Needs that connector |
| Message, email, chat, prose rewrite | The user's own message skill, then `beast-humanize` | `humanizer` | |
| Short, step by step answers | `beast-focus` | `i-have-adhd`, `caveman` | For the assistant's replies, not for text others read |
| Already solved, decided or tried before in an earlier session, what was done this week, where work stopped, continue, handoff, import memory from another assistant | `beast-recall` | `mem-search`, `handoff`, `import-memory` | |
| Research a question in several sources | `beast-research` | `deep-research` | The built-in one for broad surveys |
| Brand colours, names, tone | `beast-brand` | `brand` | |
| Start of day, what changed since yesterday, weekly review or retro of what shipped | `beast-brief` | `morning` | |
| Write documentation, README or tutorial for a project | Built-in ability with `references/write.md`, then `beast-prove` for each command in it | `beast-review`, which names documents with old names | |
| Restrict or freeze edits to one folder or directory | Built-in setting `permissions.blockWritesOutsideWorkingDirectories` | | Claude Code 2.1.314 or later, started in that folder. It does not hold back shell commands |
| Claude Code setup slow, large or broken | `/doctor`, then `beast-doctor` | | |
| Price, growth or business question, is an idea worth building | `beast-coach` | `expert-advice` of BuildPartner | |
| Create, check or test a skill | `beast-skill` | `skill-creator`, `writing-skills` | |
| Find or install a skill | `find-skills` | GitHub search | Then `references/install.md` |
