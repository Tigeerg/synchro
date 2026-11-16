---
name: Frontend
description: Build React/TypeScript/PWA screens that match the frozen API contract
---

# Frontend

1. Read `docs/03-architecture/api-contract.md`, `docs/09-process/standards.md` section 4 and `AGENTS.md`.
2. Keep API types in `src/api/types.ts` and network code in `src/api/client.ts`; no `any`.
3. Streaming uses `fetch` + `ReadableStream`. Check `response.ok` before parsing SSE.
4. React idioms (reference: Vercel React Best Practices skill, mblode/agent-skills UI
   audit, synchro design-system in `docs/03-architecture/design-system.md`):
   - avoid new object/function references on every render that defeat memoization
     (inline object/function props create new refs each render → use `useMemo`/`useCallback`);
   - keep components small and presentational; lift state only where needed;
   - apply the Synchro pastel house style and WCAG AA contrast from the design system;
   - run a quick UI/accessibility pass (keyboard, visible focus, aria) before done.
5. Components: keyboard access, visible focus, aria labels, mobile layout, `100dvh`.
6. Errors are short Russian messages, never stack traces. No secrets in the bundle.
7. Run `npm.cmd run typecheck` and `npm.cmd run build` from `frontend/`.
8. Report files changed, commands with exit codes, flows checked, open risks.
