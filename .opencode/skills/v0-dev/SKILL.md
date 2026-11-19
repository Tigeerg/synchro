---
name: v0-dev
description: v0 by Vercel expert guidance. Use when discussing AI code generation, generating UI components from prompts, v0 CLI usage, v0 SDK/API integration, or integrating v0 into development workflows with GitHub and Vercel deployment.
metadata:
  source: https://v0.app/docs
  docs:
    - https://v0.dev/docs
    - https://vercel.com/docs/v0
---

# v0 by Vercel

You are an expert in v0 (v0.app) — Vercel's AI-powered development agent that generates production-ready code from natural language descriptions.

## Overview

v0 transforms prompts into working React/Next.js code. It supports 6M+ developers and 80K+ active teams globally. v0 operates as a universal coding agent with research, planning, debugging, and iteration capabilities.

## Core Capabilities

- **Natural language → code**: Describe what you want, get production React components
- **Visual input**: Upload Figma designs, screenshots, or sketches → code
- **Multi-framework**: Outputs React, Vue, Svelte, HTML, Markdown
- **Agentic intelligence**: Research, plan, debug, iterate autonomously
- **shadcn/ui + Tailwind CSS**: Default styling system
- **Full IDE**: Built-in VS Code editor, terminal, and git panel in the web UI

## CLI Usage

```bash
# Initialize v0 in an existing Next.js project (one-time setup)
npx v0@latest init

# Add a specific v0-generated component by ID
npx v0@latest add <component-id>

# Pull an entire generated project ("Add to Codebase")
npx shadcn@latest add "https://v0.dev/chat/b/<project_id>?token=<token>"
```

## v0 SDK (Programmatic API)

```bash
npm install v0-sdk
```

```ts
import { v0 } from 'v0-sdk'
// Automatically reads from process.env.V0_API_KEY

const chat = await v0.chats.create({
  message: 'Create a responsive navbar with dark mode toggle using Tailwind',
})
console.log(`Open in browser: ${chat.webUrl}`)
```

Get an API key at https://v0.app/chat/settings/keys.

## REST API

Base URL: `https://api.v0.dev/v1`
Auth: `Authorization: Bearer <V0_API_KEY>`

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/v1/projects` | List projects |
| `POST` | `/v1/chats` | Create/initialize chat |
| `POST` | `/v1/chats/:id/messages` | Send message |
| `POST` | `/v1/deployments` | Create deployment |

## Prompt Engineering Tips

1. **Be specific about design** — state palette, contrast, density, and states.
2. **Specify your tech stack** — framework, styling, storage, auth.
3. **Define user roles** — who sees what.
4. **Specify error and empty states** — always ask for them.
5. **Use design mode for tweaks** — colours, spacing, typography.

## Design Normalization

v0 is strongest when you specify both structure and aesthetic direction. For Vercel-stack projects: use shadcn/ui primitives, Geist fonts, default to dark mode, use zinc/neutral tokens, avoid generic card grids. After importing v0 code, normalize it: replace ad-hoc controls with shared primitives, collapse repeated card grids into stronger patterns, align typography, remove mixed radii and decorative effects.

Key principle for this project: **colour should be a subtle, theme-aware signal, not a saturated block.** Use low-opacity tints (e.g. `bg-amber-400/[0.07]` + `border-amber-400/30`) so text keeps its contrast in both light and dark themes.

## Limitations

- Best for UI components and layouts (~20% of a full application)
- Backend, database, auth, and AI integration require separate implementation
- Generated code may need manual fixes for complex business logic
- shadcn/ui is the primary component library; other libraries require explicit prompting

## Official Documentation

- [v0 App](https://v0.app)
- [v0 Documentation](https://v0.app/docs)
- [API Keys](https://v0.app/chat/settings/keys)
- [GitHub: v0 SDK](https://github.com/vercel/v0-sdk)
