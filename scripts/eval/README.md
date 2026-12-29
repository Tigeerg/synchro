# Eval-набор Synchro: базовая функциональность + «умность» агента

Репозиторий содержит два дополняющих друг друга контура:

1. **Быстрый функциональный гейт** — `backend/tests/baseline/` (pytest, без внешних
   LLM, ~30 с): простые пользовательские сценарии по истории BUG/BR.
2. **Оценка «умности» агента** — `scripts/eval/` (детерминированные проверки исхода
   и траектории + опционально LLM-судья): 16 задач, метрики pass@k, p50/p95, стоимость.

Единая точка входа: `scripts/qa/run_all.py` (см. ниже).

## Состав `scripts/eval/`

- `tasks.json` — 16 эталонных задач:
  - `calc` — расчёты по таблице, 3 вывода;
  - `kp` — коммерческое предложение с жёсткими ограничениями (170–260 слов, 3 раздела, таблица из 3 позиций, плейсхолдеры);
  - `code` — Python-функция + 5 отдельных `assert` (проверяется запуском скрытых случаев);
  - `research` — веб-исследование по python.org (версия, дата, 3 изменения, ссылки);
  - `prob` — вероятность + обратная задача (целого решения нет);
  - `xlsx` — настоящий `.xlsx` с формулами, стилями и шириной колонок;
  - `web_chart` — найти средний рост мужчин/женщин по странам и построить SVG-график;
  - `simple_no_tools` — простая арифметика без вызова инструментов;
  - `vision_color_followup` — картинка (красный квадрат) и повторный вопрос без вложения;
  - `doc_rag` — найти кодовое слово в приложенном файле;
  - `email_constraints` — письмо 40–60 слов, `[Имя]`, без списков, «отчёт до пятницы»;
  - `large_doc_rag` — кодовое слово в разделе «Приложение Г» большого файла `handbook.txt` (поиск по файлу);
  - `multi_turn_math` — многоходовая память: 25×4, затем «прибавь к прошлому ответу 20»;
  - `multi_turn_constraints` — сокращение прошлого ответа до 12–18 слов с сохранением мысли о бодрости;
  - `json_format` — строгий JSON ровно из 4 полей без markdown и пояснений;
  - `code_mode_bugfix` — проект `mode=code` с ролью `developer`: исправить `average([])` в `calculator.py`, не трогая тесты, и прогнать проверки (`sandbox_import/apply_diff/run_project_tests/sandbox_export` или `edit_file`).
- `fixtures/` — `red.png` (реальная PNG 64×64), `report.txt`, `handbook.txt` (большой документ) и `code_mode/` (проект `calculator.py` + тесты).
- `evaluate.py` — детерминированные проверки:
  - **исход (level 0):** числа/формат/ограничения, исполнение кода на скрытых случаях, факты и ссылки, структура и значения/формулы/стили XLSX, данные по странам и реальный SVG-график, точные слова/плейсхолдеры/цвет/кодовое слово;
  - **траектория (level 1):** ошибки стрима, наличие нужных инструментов, отсутствие лишних инструментов (`simple_no_tools`/vision/email), лишних вызовов (`web_chart`/research/xlsx), ошибок инструментов (`tool_failures`), дублей вложений.
- `run_bench.py` — прогон задач против работающего API:
  - внутри backend-контейнера сам берёт токен владельца из БД; снаружи — `--token` или `SYNCHRO_BENCH_TOKEN`;
  - поддерживает `--repeats N`, `--task id`, многоходовые `turns`, загрузку `fixtures` (вложения) и проекты (`project`, `project_permissions`, `project_files` — снимок файлов проекта после хода), скачивает артефакты в `--out-dir/files_rN`.
- `run_judge.py` — pairwise LLM-судья (по умолчанию `qwen3.7-flash`, другая ИИ-семья; 3 повтора × 2 порядка A/B) для сравнения Synchro с экспортом OpenCode; ключ платформы берётся из БД или задаётся `--api-base/--api-key`.
- `public_suites.py` — готовые публичные наборы для внешней отладки: **IFEval** (`google/IFEval`, 541 промпт, Apache-2.0) с детерминированным скорером 25 типов инструкций и **FRAMES** (`google/frames-benchmark`, 824 многошаговых вопроса, Apache-2.0) с LLM-судьёй `qwen3.7-flash` и разбивкой по типам рассуждений. Скачивает датасеты в `_scratch/public_evals/`, готовит `tasks.json` под `run_bench.py` и оценивает результат.
- `summarize.py` — сводка по результатам: pass@1/pass@k по задачам, p50/p95 времени задачи, медианная стоимость/время прогона, проверка гейтов из `baseline.json`.
- `baseline.json` — эталонный снимок (версия, дата, метрики и пороги гейта). После осознанного изменения качества/скорости обновляйте его осознанно (и фиксируйте в CHANGELOG).

## Запуск

### Быстрый гейт (после каждого изменения)

```powershell
backend\.venv\Scripts\python.exe scripts\qa\run_all.py --mode fast
```

Запускает `tests/baseline`, ключевые регрессионные файлы (`REGRESSION_FILES` в `run_all.py`), `ruff`, проверки ссылок/манифеста. С `--frontend` — ещё `typecheck` и `vitest`.

### Живой LLM-прогон (перед релизом или после изменения промптов/инструментов)

Из backend-контейнера (удобнее на сервере):

```bash
# на хосте: скопировать scripts/eval в контейнер
docker cp /opt/synchro/scripts/eval synchro-backend-1:/tmp/eval_pkg
docker exec -u root synchro-backend-1 chmod -R a+rX /tmp/eval_pkg
docker exec -e PYTHONPATH=/app synchro-backend-1 python /tmp/eval_pkg/run_bench.py \
  --out-dir /tmp/eval_out --repeats 3
# забрать result_r1..3.json и файлы files_r* на локальную машину, затем:
python scripts/eval/summarize.py --results _scratch/bench/eval/result_r1.json \
  _scratch/bench/eval/result_r2.json _scratch/bench/eval/result_r3.json \
  --baseline scripts/eval/baseline.json --out-json _scratch/bench/eval/summary.json
```

Или снаружи через `run_all.py`:

```powershell
backend\.venv\Scripts\python.exe scripts\qa\run_all.py --mode agent `
  --base-url http://127.0.0.1:8000/api/v1 --token "<access-token>" --repeats 3
```

### Публичные наборы IFEval и FRAMES

IFEval проверяет точное следование инструкциям (объём, формат, ключевые слова,
JSON, списки, регистр) без судьи; FRAMES — многошаговый поиск и фактологию по
Википедии (оценка LLM-судьёй).

```powershell
# подготовка задач (скачает датасет в _scratch/public_evals при первом запуске)
backend\.venv\Scripts\python.exe scripts\eval\public_suites.py prepare-ifeval \
  --out _scratch/public_evals/ifeval_tasks_20.json --limit 20
backend\.venv\Scripts\python.exe scripts\eval\public_suites.py prepare-frames \
  --out _scratch/public_evals/frames_tasks_10.json --limit 10

# прогон через run_bench.py (как обычные задачи по --tasks)
# затем оценка:
backend\.venv\Scripts\python.exe scripts\eval\public_suites.py evaluate-ifeval \
  --result _scratch/public_evals/ifeval_out/result_r1.json --json-out _scratch/public_evals/ifeval_score.json
docker exec -e PYTHONPATH=/app synchro-backend-1 python /tmp/public_suites.py evaluate-frames \
  --result /tmp/frames_out/result_r1.json --cache-dir /tmp/public_evals \
  --json-out /tmp/frames_score.json
```

Для `evaluate-frames` без платформенной БД передайте `--api-base` и `--api-key`;
судья по умолчанию — `qwen3.7-flash`, повторы задаются `--judge-repeats`.

### Судья (опционально, для сравнения с OpenCode)

```bash
# внутри backend-контейнера; OpenCode-экспорт должен содержать те же task_id
docker cp scripts/eval/run_judge.py synchro-backend-1:/tmp/run_judge.py
docker cp scripts/eval/tasks.json synchro-backend-1:/tmp/eval_tasks.json
docker exec -e PYTHONPATH=/app synchro-backend-1 python /tmp/run_judge.py \
  --synchro /tmp/result_r1.json --opencode /tmp/opencode_result.json \
  --tasks /tmp/eval_tasks.json --out /tmp/judge_qwen.json
```

Судье передаются дата и факт-справка по `research`/новым задачам, чтобы его knowledge cutoff не ломал оценку; задачи, отсутствующие в экспорте OpenCode, пропускаются.

## Приватные реальные задачи и честная оценка

Реальные задачи владельца (экспорт Gemini, история OpenCode соседних проектов,
документы и конфиги) не коммитятся в репозиторий: они лежат в `_scratch/` и
запускаются тем же `run_bench.py --tasks <path>` / `evaluate.py` / `run_judge.py`.

Чтобы оценка не подгонялась под продукт:

1. **Рубрика фиксируется до прогона продукта** — из формулировки задачи,
   документации/фактов и независимого эталонного ответа (Gemini/OpenCode).
2. **Проверка валидируется на независимых ответах:** эталонные ответы должны
   проходить рубрику, а заведомо пустой/нерелевантный ответ — падать по всем
   задачам (negative control). После этого рубрика не меняется под вывод продукта;
   исправлять её можно только при ложном отказе валидному независимому ответу, с
   сохранением причины (синонимы, альтернативные корректные методы/инструменты,
   разный формат списка).
3. **Объективное проверяется детерминированно:** числа, единицы, формат,
   обязательные поля, число пунктов, валидность JSON-строк. Для открытых ответов
   используются группы покрытия (`coverage` + `min_coverage`), принимающие
   альтернативные формулировки и инструменты, а не точные слова эталона.
4. **Качество открытых ответов оценивает судья** — слепое pairwise-сравнение с
   независимым эталоном, 3 повтора × 2 порядка A/B, модель другой семьи
   (`qwen3.7-flash`); при сомнениях запускается второй судья.
5. **Траектория остаётся честной:** ошибки инструментов, лишние вызовы сверх
   бюджета и запрещённые инструменты — это провал траектории; бюджет задаётся
   требованиями UX/стоимости, а не подгоняется под конкретный прогон.

Дополнительные поля `checks`:

- `contains_all` / `contains_any` / `not_contains` — подстроки;
- `regex_all` / `regex_any` — регулярные выражения;
- `coverage: [{label, patterns}]` + `min_coverage: N` — покрытие смысловых
  групп (группа засчитана, если сработал любой из её шаблонов);
- `min_words` / `max_words`, `min_list_items` — объём и число пунктов списка;
- `json_valid` / `json_required_keys` — строгий JSON-ответ;
- `json_lines_valid` — каждая строка-объект `{...}` (например, `config.txt`)
  должна быть валидным JSON;
- `expect_exit` — код возврата для кодовых задач.

`tests/test_eval_checks.py` проверяет сам чекер на валидных, неполных,
запрещённых и пустых ответах, а также на ошибках траектории.

## Как читать метрики

- **pass@1 / pass@k** — доля успешных прогонов задачи и прошла ли задача хотя бы раз из k; основной сигнал регрессии.
- **trajectory** — соблюдение правил выбора инструментов (например, `simple_no_tools` не должен вызывать инструменты, `web_chart` должен использовать веб + график, без ошибок инструментов).
- **p50/p95 времени задачи** — качество UX (долгие циклы видны сразу).
- **стоимость за прогон** — защита от «умных, но дорогих» регрессий.

Гейты в `baseline.json` намеренно с небольшим запасом: они ловят явные поломки и деградацию, а не естественный шум модели.
