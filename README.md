# Tashan (他山)

Skills and AGENTS.md files for coding agents in everyday development.

> 他山之石，可以攻玉 — Stones from another hill can polish jade.

Tashan supplies the stones. Its sister project, [Gongyu](https://github.com/kangmingxuan/gongyu) (攻玉), coordinates the agents that do the polishing. Each project works without the other.

This is a small personal collection. I add a skill or an AGENTS.md file after I have used it on real projects.

## Skills

| Skill | Purpose | Status |
|---|---|---|
| [`converge-ci`](skills/converge-ci/SKILL.md) | Fit a project's CI to what the project requires: remove checks that serve no requirement, add missing ones, and speed up the rest. | Trial |
| [`maintain-ai-tools`](skills/maintain-ai-tools/SKILL.md) | Inventory, update, and verify installed AI assistant CLIs, AI editor extensions, and their companion services. | Trial |

## Install skills

With the [`skills`](https://github.com/vercel-labs/skills) installer, which needs Node.js, install either skill or both:

```bash
npx skills add kangmingxuan/tashan --skill converge-ci --global
npx skills add kangmingxuan/tashan --skill maintain-ai-tools --global
```

Or copy `skills/converge-ci/` or `skills/maintain-ai-tools/` into the skills directory of your agent, such as `~/.claude/skills/` for Claude Code.

A skill gives instructions to an agent that acts with your access. Read a skill before you install it.

## AGENTS.md files

| File | Scope | Status |
|---|---|---|
| [`global.md`](instructions/global.md) | Defaults for everyday development across projects: writing, evidence, design, execution scope, and Git. | Trial |

An AGENTS.md file sets defaults for every task, so read it before you use it. To use `global.md`, copy it to the user-level instruction file of your agent, or merge the parts you want into your file:

- Codex: `~/.codex/AGENTS.md`
- Claude Code: `~/.claude/CLAUDE.md`. You can also keep the copy elsewhere and import it there with a line such as `@~/.agents/AGENTS.md`.
- Other agents: the location that the agent documents for user-level instructions.

The skills installer does not install these files. The `AGENTS.md` at the root of this repository covers work on Tashan only.

## Use `converge-ci`

Open your agent in the project's checkout and call the skill by name:

- Claude Code: `/converge-ci`
- Codex: `$converge-ci`

The skill starts with a read-only audit and stops for your decisions. Its instructions tell the agent to get your approval before it pushes, opens a pull request, reruns a workflow, or changes a setting.

The skill is for a person who can decide about the project's CI. It is set to start only when you call it by name in Claude Code and Codex. Other agents can ignore that setting.

**Requirements:** Git. For GitHub Actions, also the [GitHub CLI](https://cli.github.com/) with a login, and Python 3.9 or later.

**Status:** This is a trial version. It supports GitHub Actions only. On other platforms, the skill stops after the audit.

## Use `maintain-ai-tools`

The skill can start without being called by name when you ask your agent to check or update installed AI tools. You can also call it by name:

- Claude Code: `/maintain-ai-tools`
- Codex: `$maintain-ai-tools`

Audits stay read-only. Skill invocation alone does not authorize updates. An update request covers only in-channel updates through each tool's installation owner, required dependencies, and the tool's own configuration migration. Privilege elevation, stopping a companion service, and rollback need your explicit authorization.

**Status:** This is a trial version.

## License

[MIT](LICENSE)
