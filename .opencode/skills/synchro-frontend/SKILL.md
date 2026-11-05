---
name: Synchro Frontend
description: Build Synchro React/TypeScript/PWA screens that match the frozen API contract
---

# Synchro Frontend

1. Read `docs/api-contract.md`, `docs/process/standards.md` section 4 and `AGENTS.md`.
2. Keep API types in `src/api/types.ts` and network code in `src/api/client.ts`; no `any`.
3. Streaming uses `fetch` + `ReadableStream`. Check `response.ok` before parsing SSE.
4. Components: keyboard access, visible focus, aria labels, mobile layout, `100dvh`.
5. Errors are short Russian messages, never stack traces. No secrets in the bundle.
6. Run `npm.cmd run typecheck` and `npm.cmd run build` from `frontend/`.
7. Report files changed, commands with exit codes, flows checked, open risks.
