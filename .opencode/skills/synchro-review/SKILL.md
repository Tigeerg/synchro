---
name: Synchro Review
description: Independently verify Synchro changes, security and release gates
---

# Synchro Review

1. Read gates G4–G7 in `docs/process/workflow.md` and all of
   `docs/process/standards.md`.
2. Run the checks yourself; report the actual exit codes. `ENV` is not `PASS`.
3. Verify owner scoping on every object, secret handling, token lifetimes, input limits,
   SSRF/path traversal and data leakage into logs or external providers.
4. Confirm a new test fails on the previous behavior and passes on the fix.
5. Do not edit the author's code. Return findings by severity with file and line.
6. Verdict: `accepted` or `returned`, followed by residual risks.
