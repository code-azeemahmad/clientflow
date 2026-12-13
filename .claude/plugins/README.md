# Project plugins

None yet. The project's skills, subagents and hooks live directly in `.claude/skills/`, `.claude/agents/` and `.claude/settings.json`, which Claude Code loads automatically — a plugin adds nothing for a single repository.

Create a plugin here only if you want to reuse this setup across projects (e.g. a "fastapi-nextjs-saas" plugin bundling `implement-task`, `add-endpoint`, `db-migration`, the reviewers and the hooks). Layout:

```text
.claude/plugins/<plugin-name>/
├── .claude-plugin/plugin.json
├── skills/  agents/  hooks/hooks.json  .mcp.json
```

This folder is not auto-loaded: load a plugin for development with Claude Code's plugin-directory option, or install it through a plugin marketplace (see the Claude Code plugins docs).
