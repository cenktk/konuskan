# Anthropic terms check (2026-11-21)

Source: researcher subagent read of official docs; not legal advice. Re-check before any sharing.

## What the docs say

- Agent SDK overview (https://code.claude.com/docs/en/agent-sdk/overview):
  "Unless previously approved, Anthropic does not allow third party developers to offer claude.ai login or rate limits for their products, including agents built on the Claude Agent SDK."
- Legal and compliance (https://code.claude.com/docs/en/legal-and-compliance): third-party developers may not offer Claude.ai login in their own apps, and may not collect, store or intermediate Claude.ai credentials or session tokens. Subscription OAuth is for ordinary use of Claude Code and native Anthropic apps.
- The SDK quickstart sets up `ANTHROPIC_API_KEY`.
- The product name must not be "Claude Code" or look like an Anthropic product.

## What it means for this PRD

The PRD assumes "the user's own Claude Code login, no API key" (PRD §1, 6.3, 10).

| Case | Reading |
|---|---|
| Owner runs it on his own machine | Not explicitly forbidden, not explicitly allowed. Grey. |
| Source shared with a community, each member runs it on their own login | Grey, the text leans against it. |
| Packaged product distributed to others | Forbidden without Anthropic approval. |

## How the code handles it

- The app never shows a login screen and never reads, stores or forwards credentials. It starts the Claude Code CLI, which uses whatever auth that CLI already has.
- If `ANTHROPIC_API_KEY` is set in the environment, Claude Code uses it (CLI behaviour). This is the documented path and the one to use for anything shared.
- Before sharing with others: decide API-key-only for shared builds, or ask Anthropic for approval.
