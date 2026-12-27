# Getting a new skill

A skill runs with the user's permissions, so a popular one can still do harm. Suggest one only when it would make a real difference, and never install in the middle of client work because of its stars.

1. Prefer the vendor's own skill, then the sources below. Otherwise search on GitHub or skills.sh, and treat results as adverts. `npx skills find <topic>` downloads and runs a package first, so it needs a yes.
2. Check the licence, the last update and open security issues.
3. Download it to a separate empty folder without running anything. Read SKILL.md and every script.
4. Run `B vet <folder>`. It is a quick filter, and a clean result does not prove safety. For anything with scripts, hooks or network access, also use a full scanner such as NVIDIA SkillSpector.
5. Show the name, source, commit, what it can access and what you found. Install only after a yes, at that commit.

## Known sources

Licences and commands were read on 24 December 2026. Check both again before you install. Popularity is left out on purpose: it changes daily and does not measure quality. The commands below are for Claude Code plugins (`claude plugin ...` in a terminal or `/plugin ...` inside Claude Code). For other assistants, copy the skill folder from the repository after vetting.

| Repository | Licence | Install in Claude Code |
|---|---|---|
| mattpocock/skills | MIT | `claude plugin install mattpocock-skills@claude-plugins-official` |
| obra/superpowers | MIT | `/plugin install superpowers@claude-plugins-official` |
| DietrichGebert/ponytail | MIT | `/plugin marketplace add DietrichGebert/ponytail`, `/plugin install ponytail@ponytail` |
| anthropics/skills | Set per skill | `/plugin marketplace add anthropics/skills`, `/plugin install document-skills@anthropic-agent-skills` |
| JuliusBrussee/caveman | Apache-2.0 | See its README |
| addyosmani/agent-skills | MIT | `/plugin marketplace add addyosmani/agent-skills`, `/plugin install agent-skills@addy-agent-skills` |
| cloudflare/security-audit-skill | MIT | See its README |
| blader/humanizer | MIT | `/plugin marketplace add blader/humanizer`, `/plugin install humanizer@humanizer` |
| cathrynlavery/diagram-design | MIT | `/plugin marketplace add cathrynlavery/diagram-design`, `/plugin install diagram-design@diagram-design` |
| ayghri/i-have-adhd | MIT | See its README |
| vercel-labs/skills | MIT | See its README |
| NVIDIA/SkillSpector | Apache-2.0 | Scanner. See its README |
| google/elephant-goldfish-model | Apache-2.0 | `claude plugin marketplace add google/elephant-goldfish-model`, `claude plugin install egm@egm` |
| microsoft/skills | MIT | `/plugin marketplace add microsoft/skills`, `/plugin install azure@skills` |
| MicrosoftDocs/mcp | MIT for code, CC BY 4.0 for texts | `/plugin install microsoft-docs@claude-plugins-official` |
| hashicorp/agent-skills | MPL-2.0 | `claude plugin marketplace add hashicorp/agent-skills`, `claude plugin install terraform@hashicorp` |

These commands install the latest version. To pin a commit, copy the vetted folder instead.
