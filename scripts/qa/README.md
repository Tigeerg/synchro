# QA: единая точка входа

`run_all.py` — один скрипт для автоматической проверки после нового функционала или
исправления бага.

| Режим | Что делает | Когда |
|---|---|---|
| `--mode fast` | `backend/tests/baseline` (13 сценариев), критические регрессионные файлы по истории BUG/BR, `ruff`, проверки ссылок/манифеста | после каждой правки кода |
| `--mode fast --frontend` | то же + `npm run typecheck` и `vitest` | после правок фронтенда |
| `--mode agent` | `run_bench.py` против живого API + `summarize.py` (pass@k, p50/p95, стоимость, гейты `scripts/eval/baseline.json`) | перед релизом / после промптов и инструментов |
| `--mode full` | `fast` + `agent` | полный прогон |

Примеры:

```powershell
backend\.venv\Scripts\python.exe scripts\qa\run_all.py --mode fast
backend\.venv\Scripts\python.exe scripts\qa\run_all.py --mode fast --frontend
backend\.venv\Scripts\python.exe scripts\qa\run_all.py --mode agent --base-url http://127.0.0.1:8000/api/v1 --token "<token>" --repeats 3
```

Важно: `--mode agent` тратит реальные токены (16 задач × число повторов). Быстрый
гейт бесплатный и занимает ~1–3 минуты; его стоит запускать перед каждым коммитом.

Подробно про набор задач и оценку — `scripts/eval/README.md` и
`docs/08-quality/testing-baseline.md`.
