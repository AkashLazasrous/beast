# Catalog

`beast.py find` prints the two best rows, so there is no need to read this file during a task. Names and sources were checked on 24 December 2026. The skills were not benchmarked, so "first choice" is a judgement about fit. Installed names may carry a plugin prefix.

| Task | First choice | Second or different angle | Notes |
|---|---|---|---|
| Review code diff before commit or push | `ponytail-review` | `code-review` when there is a spec or ticket | A project's own pre-commit skill comes first |
| Review pull request or branch before merge by several lenses | `code-review-and-quality` | `requesting-code-review` | Pick one |
| Security vulnerability review of code | `security-audit` | `security-and-hardening` | Authorised code only |
| Review design document or specification | `egm-review` | `doubt-driven-development` | USER ONLY. Not for code |
| Shape an unclear idea, brainstorm | `brainstorming` | `grill-me`, `egm-brainstorm` | |
| Plan work in several steps | `writing-plans` | `planning-and-task-breakdown` | |
| Debug bug, root cause, failed test, failed deployment or pipeline | `systematic-debugging` | `diagnosing-bugs` | Load before proposing a fix |
| Write code test first | `test-driven-development` | `tdd` | Not for notes or messages |
| Simplify code, remove complexity | `ponytail` | `code-simplification`, `ponytail-audit` | |
| Challenge a risky decision or migration | `doubt-driven-development` | A fresh subagent | |
| Follow current official documentation | `source-driven-development` | `microsoft-docs` | |
| Verify work complete, fixed or deployed | `verification-before-completion` | A project's own check | |
| Azure fault in a running service, function or app | `azure-diagnostics` | `azure-messaging` for Service Bus and Event Hubs | Microsoft |
| Azure validate before deployment, Bicep | `azure-validate` | `azure-compliance` | Microsoft |
| Entra app registration | `entra-app-registration` | | Microsoft |
| KQL log queries | `kql` | | Microsoft |
| Terraform style, test, module | `terraform-style-guide`, `terraform-test` | `azure-verified-modules` | HashiCorp |
| CI CD pipeline build | `ci-cd-and-automation` | | |
| Record architecture decision, ADR | `documentation-and-adrs` | An installed ADR skill | |
| Architecture or flow diagram | `diagram-design` | | |
| Web interface design, frontend | `frontend-design` | `frontend-ui-engineering` | |
| Test web page in browser | `webapp-testing` | `browser-testing-with-devtools` | |
| Word, Excel, PowerPoint or PDF file | `docx`, `xlsx`, `pptx`, `pdf` | | |
| Message, email, chat, prose rewrite | The user's own message skill, then `humanizer` | `i-have-adhd` for action-first replies | Check facts before and after |
| Shorter replies, fewer tokens | `caveman` | | For the assistant's replies, not for text others read |
| Hand off work to a new session | `handoff` | | |
| Create or test a skill | `skill-creator` | `writing-skills` | |
| Find or install a skill | `find-skills` | GitHub search | Then `references/install.md` |
