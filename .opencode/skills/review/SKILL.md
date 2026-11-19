---
name: Review
description: Independently verify changes, security and release gates
---

# Review

1. Read gates G4–G7 in `docs/09-process/workflow.md` and all of
   `docs/09-process/standards.md`.
2. Run the checks yourself; report the actual exit codes. `ENV` is not `PASS`.
3. Verify owner scoping on every object, secret handling, token lifetimes, input limits,
   SSRF/path traversal and data leakage into logs or external providers. For the full pass
   load the `security` skill (threat model, differential review, third-party skills).
4. For FastAPI code, also check (reference: awesome-skills code-review-skill):
   - No blocking calls (`requests`, `time.sleep`, sync DB drivers) inside `async def`.
   - No `asyncio.run`/manual event loops/manual threads inside routes.
   - `dependency_overrides` settled correctness by reproduction, not by guessing.
   - Owner-scoping actually restricts queries (a missing `user_id` filter is a blocker).
5. Confirm a new test fails on the previous behavior and passes on the fix.
6. Do not edit the author's code. Return findings by severity with file and line.
7. Verdict: `accepted` or `returned`, followed by residual risks.
