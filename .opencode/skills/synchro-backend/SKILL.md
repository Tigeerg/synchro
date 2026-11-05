---
name: Synchro Backend
description: Build and test Synchro FastAPI backend changes with the project standards
---

# Synchro Backend

1. Read `docs/process/standards.md` sections 2, 3, 5, 6, 7, 8 and the frozen API contract.
2. Write a failing test for the agreed behavior before production code.
3. Keep routes thin: validate input, call a service, return a schema. No SQL in routes.
4. Scope every query by the current `user_id`. A missing owner filter is a blocker.
5. Use Pydantic v2 at boundaries and never return ORM objects directly.
6. Change the schema only through a new Alembic migration; never edit an applied one.
7. Run, from `backend/`:
   - `python -m pytest -q`
   - `python -m ruff check .`
   - `python -m ruff format --check .`
   - `python -m alembic upgrade head` on a clean DB
8. Report files changed, commands with exit codes, and contract deviations.
