# Tashan (他山)

Reusable skills and instructions for coding agents.

> 他山之石，可以攻玉 — Stones from another hill can polish jade.

Tashan supplies the stones. Its sister project, [Gongyu](https://github.com/kangmingxuan/gongyu) (攻玉), coordinates the agents that do the polishing. Each project works without the other.

This is a small personal collection. I add a skill after I have used it on real projects.

## Skills

| Skill | Purpose | Status |
|---|---|---|
| [`converge-ci`](skills/converge-ci/SKILL.md) | Fit a project's CI to what the project requires: remove checks that serve no requirement, add missing ones, and speed up the rest. | Trial |

## Install

With the [`skills`](https://github.com/vercel-labs/skills) installer, which needs Node.js:

```bash
npx skills add kangmingxuan/tashan --skill converge-ci --global
```

Or copy `skills/converge-ci/` into the skills directory of your agent, such as `~/.claude/skills/` for Claude Code.

A skill gives instructions to an agent that acts with your access. Read a skill before you install it.

## Use `converge-ci`

Open your agent in the project's checkout and call the skill by name:

- Claude Code: `/converge-ci`
- Codex: `$converge-ci`

The skill starts with a read-only audit and stops for your decisions. Its instructions tell the agent to get your approval before it pushes, opens a pull request, reruns a workflow, or changes a setting.

The skill is for a person who can decide about the project's CI. It is set to start only when you call it by name in Claude Code and Codex. Other agents can ignore that setting.

**Requirements:** Git. For GitHub Actions, also the [GitHub CLI](https://cli.github.com/) with a login, and Python 3.9 or later.

**Status:** This is a trial version. It supports GitHub Actions only. On other platforms, the skill stops after the audit.

## License

[MIT](LICENSE)
