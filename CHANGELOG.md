# Changelog

Формат — [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/),
версии — [SemVer](https://semver.org/lang/ru/).

## [Unreleased]

### Документация

- Добавлен разбор OpenJarvis (Stanford): локальный персональный ИИ-агент, пять примитивов,
  learning loop по трассам и локальная модель как исполнитель — `docs/analysis/openjarvis.md`.
  В план записаны идея 7.22 «Улучшение скиллов, ролей и промптов по трассам» (этапы L0–L3:
  платформенные пресеты — сервер/офлайн/ревью владельца, личные — per-user с diff,
  локальные — на устройстве) и идея 5.4 «Локальная модель как исполнитель `llm.local`
  через локальный MCP» (задачи LM1–LM3 в `TODO.md`). Версия не повышается: изменены
  только документы.
- Запланирован этап H «Облачная устойчивость» (после функциональных этапов 4–13, до деплоя):
  черновик `docs/06-contracts/cloud-hardening-design.md`, задачи H1–H4 в `TODO.md` и
  `docs/05-roadmap/roadmap.md` (семафор/лимиты воркеров, parser-контейнер без секретов,
  SSRF DNS pinning, наблюдаемость). Версия не повышается: изменены только документы.
- Зафиксирована согласованная лестница уровней проекта (2026-12-18): уровни контейнера
  Flow → Тема → Проект → Автопроект и параллельный слой «Личный ассистент» с доступом из
  любого чата по правилам; чаты — контексты задач, роли — на уровне проекта; реализация
  позже, после определения сценариев проверки. Обновлены §13.1
  `docs/06-contracts/project-workspace-design.md` и `docs/05-roadmap/roadmap.md`. Версия не
  повышается: изменены только документы.
- Запланированы отложенные задачи после текущего плана и добавлены в `TODO.md`/`roadmap.md`:
  блок C «Подтверждения» (C1–C5: «разрешить для проекта/чата», правила для тем и
  Ассистента, меньше карточек, человеческие формулировки, ревизия `confirm`) и поиск по
  маркетплейсам — черновик `docs/06-contracts/marketplace-search-design.md` (M1–M4: только
  чтение, официальные API в приоритете, браузер пользователя как фолбэк, лимиты, честные
  ошибки антибота). Версия не повышается: изменены только документы.
- Записаны в планы: идея 7.20 «Шаблоны проектов и „Аналитик проекта“» (стандарты Diátaxis,
  arc42-lite/C4, ADR, Good Docs Project, WBS/Kanban/DoD, GTD; будущий разбор подробно) и
  импорт из OpenCode (идея 7.21 + раздел 13 `step-2.9.1-design.md`: файлы проекта, сессии
  через `opencode serve`/папку/экспорт, конфигурация с подтверждением; задачи S1–S3 и
  OC0–OC2 в `TODO.md`). Версия не повышается: изменены только документы.

### Тесты

- Ужесточены детерминированные проверки `scripts/eval/evaluate.py`: `kp` требует
  170–260 реальных слов и ровно 3 раздела с заголовками; `code` — ровно один
  ```python-блок с 5 `assert`. После переоценки Synchro 2.7.3 — 4/6 исхода
  (kp/code нарушали формат), OpenCode CLI — 6/6.
- Комбинированный pairwise-судья: основной — независимая ИИ-семья
  `qwen3.7-flash` (рубрика, 3 повтора × 2 порядка A/B = 36 вызовов), контрольный —
  `deepseek-v4.1-flash-1214` (та же семья, что у участников). Qwen-судья: Synchro
  выиграл 1/6 (`xlsx`), OpenCode — 5/6 (`calc`, `kp`, `code`, `research`, `prob`);
  DeepSeek-судья: OpenCode 6/6 (по `xlsx` 3 голоса за OpenCode и 3 ничьи). Основной
  провал Synchro — соблюдение ограничений (`code`: instructions 2.83/10, `kp`:
  5.67/10). Версия продукта не повышается: изменён только оценочный скрипт.

## [2.7.4] - 2026-12-24

### Исправлено

- **Дубли проектов при повторной отправке формы.** 19.12 у владельца появились
  три одинаковых проекта «VPN-сервис на VDS» (два пустых созданы с разницей 11 с).
  Удалены две пустые копии через API (остался проект с чатом). В
  `ProjectFormDialog` добавлен синхронный ref-замок от двойного submit/Enter, а
  `create_project` возвращает уже созданный проект при повторном одинаковом
  запросе в течение 120 секунд (тот же пользователь, имя, описание, цель,
  инструкции и пресет).
- **Ускорена загрузка после старта backend.** Каталог лимитов models.dev
  прогревается в фоне при запуске (`warm_models_catalog`), чтобы первый запрос
  `/context` или чата не ждал холодного внешнего HTTP-запроса до 5–7 с. Тяжёлые
  диагностические выгрузки логов на сервере с 2 vCPU больше не запускаются без
  необходимости: именно такая выгрузка в момент проверки заняла CPU и сделала
  страницу недоступной на десятки секунд.

## [2.7.3] - 2026-12-23

### Исправлено

- **Повторный вопрос к картинке больше не теряет изображение.** В Flow-чате
  пользователь ответил «что это за икра? фото выше»: новый вопрос не имел
  вложения, а `_load_message_images` читал только текущее сообщение. Модель
  вызвала `list_files`, увидела `image.png` со статусом `unsupported` и
  ответила, что не может прочитать картинку. Теперь при отсутствии вложений в
  текущем ходе `prepare_chat` подхватывает изображения последних 4 сообщений
  пользователя (`_load_recent_images`, дедупликация по файлу, лимиты 6 файлов
  и 8 МБ на файл); свежее вложение нового хода имеет приоритет.

## [2.7.2] - 2026-12-23

### Исправлено

- **Зацикленный вывод и утечка рассуждений в ответ (инцидент Flow «икра»).**
  В `_stream_reply_impl` добавлен `RepetitionGuard` (`services/stream_guard.py`):
  он следит за потоком ответа и размышлений, ловит длинные периодические повторы
  (одна фраза/строка 4+ раза) и обрывает поток провайдера, не давая залить чат
  сотнями повторов. Уже отправленный фрагмент заменяется событием `replace`,
  затем следует одна повторная попытка с требованием дать короткий итоговый ответ
  без рассуждений и повторов; если модель снова зациклилась, сохраняется только
  чистый префикс (или возвращается ошибка `degenerate_repetition`). В
  `ANSWER_QUALITY_INSTRUCTION` добавлен запрет выводить внутренние рассуждения,
  черновые планы и служебные инструкции.
- **Flow-чат больше не застревает на старой не-vision модели.** Причина инцидента:
  у личного профиля AITunnel и Flow-чата владельца по умолчанию оставалась
  устаревшая `deepseek-v4-flash-0731` (не входит в модели платформы и не
  поддерживает изображения); старая модель к тому же начала выводить внутренние
  рассуждения и зациклилась. Профиль и Flow-чаты переведены на
  `deepseek-v4.1-flash-1214`; устаревшая модель удалена из списка профиля. Живая
  проверка PNG через личный профиль: ответ «Синий». Если в старом Flow-чате всё же
  останется не-vision модель, при прикреплении картинки чат автоматически
  переключается на разрешённую vision-модель (`flow_vision_model_fallback`).
  Добавлены регрессии: зацикливание в `reasoning`-потоке, зацикливание в ответе
  (включая повторный цикл), автоматический фолбэк устаревшей модели чата,
  передача картинки в vision-модель и предупреждение для текстовой модели через
  полный `prepare_chat`; отдельный `tests/test_stream_guard.py` покрывает границы
  повторов, разбиение на токены и постоянный цикл. Исправлены два устаревших теста:
  проверка цепочки миграций (0089 входит в head-цепочку) и monkeypatch извлечения
  через актуальный `_extract_local`.

## [2.7.1] - 2026-12-23

### Исправлено

- **Модель `deepseek-v4.1-flash-1214` снова видит изображения (BR-0035, BR-0036).**
  После перевода платформенного провайдера на `1214` в `SYNCHRO_VISION_MODELS`
  оставались только `deepseek-v4.1-flash` и `qwen3.7-flash`, поэтому сервер считал
  новую модель не-мультимодальной и добавлял примечание «картинки не вижу» в обычных
  и Flow-чатах. Список vision-моделей на сервере дополнен `1214`; в коде
  `is_vision_model` и разметка discovery теперь наследуют vision для версионных
  чекпоинтов указанного семейства (`deepseek-v4.1-flash` → `deepseek-v4.1-flash-1214`),
  чтобы смена чекпоинта не ломала зрение снова. Проверено живым запросом с PNG:
  модель ответила «Красный».

## [2.7.0] - 2026-12-23

### Улучшено по итогам сравнения с OpenCode и клиентских паттернов

- **`fetch_url` умеет несколько URL за один вызов.** Параметр `urls` (1–5 адресов)
  загружает страницы параллельно и возвращает `{results: [...]}` с индивидуальными
  ошибками; одиночный `url` сохраняет прежний формат ответа. В описаниях инструментов
  прописано: при наличии конкретного домена/URL не вызывать `web_search`/`research`,
  а открывать страницы через `fetch_url` (несколько — одним вызовом). Таймаут
  `web_search_timeout_seconds` снижен с 20 до 12 с, чтобы сбой поиска не задерживал
  ответ.
- **Чистые ответы без служебных хвостов.** В `ANSWER_QUALITY_INSTRUCTION` добавлен
  запрет мета-комментариев после ответа («Объём — N слов», «Формулы пересчитает
  Excel» и т.п.) — только результат.
- **Excel в один вызов и без дублей вложений.** Описание `spreadsheet_edit` требует
  объединять данные, формулы, стили, ширины и переименование листа в один вызов;
  при создании новой версии файла старые **несвязанные** вложения этой же группы
  удаляются (`supersede_unbound_version_attachments`), поэтому пользователь видит
  один актуальный файл (история версий сохраняется).
- **Математика в Markdown.** Веб-клиент подключил `remark-math` + `rehype-katex`
  (+ CSS KaTeX): формулы `$...$`/`$$...$$` в ответах Synchro рендерятся, а не
  показываются сырым LaTeX.
- **Улучшенный eval-набор:** `scripts/eval/tasks.json`, `scripts/eval/evaluate.py`,
  `scripts/eval/README.md` — детерминированные проверки исхода (числа, ограничения,
  скрытые тесты кода, факты/ссылки, XLSX-ячейки/формулы/стили) и траектории (ошибки,
  нужные инструменты, дубли вложений, лишние вызовы). Добавлены тесты на batch
  `fetch_url`, дедупликацию вложений и рендер KaTeX.

## [2.6.0] - 2026-12-23

### Изменено (скорость и надёжность по итогам бенчмарка и чатов клиентов)

- **Компактный набор инструментов для модели.** В каждом чате по-прежнему доступны
  все разрешённые роли инструменты, но провайдеру теперь отправляются только
  релевантные текущему ходу: ядро (`update_plan`, `list_files`, `get_chat_settings`,
  `send_file` и др.) плюс группы по ключевым словам последних сообщений
  (файлы/код, документы/Excel, веб, SSH/сервер, пресеты, управление чатом/проектом,
  схемы/картинки); ролевые инструменты добавляются всегда. Описания и описания
  параметров в payload сжимаются до первого предложения. Базовый payload для
  простого вопроса упал с ~51 тыс. символов схем (~17 тыс. токенов) до ~3 тыс.
  символов.
- **`fetch_url` доступен в обычных чатах** при включённом веб-поиске и описан как
  быстрый путь для известных URL (официальные страницы, документация); `browser_read`
  оставлен для JS-страниц. Сетевые ошибки `fetch_url` теперь возвращаются понятным
  `SkillError` («не удалось загрузить страницу…»), а не общим «не удалось выполнить
  инструмент» (17 таких ошибок в клиентских чатах).
- **Excel одним вызовом.** Для новой/однолистовой книги `spreadsheet_edit` принимает
  угаданное имя листа (`Sheet`/`Лист1`) и корректно переименовывает лист в рамках того
  же вызова; описание напоминает, что файл уже прикреплён (лишний `send_file` не нужен).
- **Поиск файлов чата.** `_find_chat_file` понимает регистр, слэши, префикс
  `chat-<id>/` и вложенные пути; ошибка «файл не найден» теперь перечисляет реальные
  файлы чата (34 ошибки такого рода в клиентских чатах).
- **Пресеты по человеческим названиям.** `set_chat_preset` принимает точный ключ,
  русское название пресета и частые алиасы (`research`, `learning`,
  `исследование и обучение` → `research_learning`), а при ошибке перечисляет доступные
  ключи.
- **Прогресс-подсказки короче:** промежуточный текст ограничен одним предложением,
  чтобы не тратить вывод и время на длинные «рассуждения вслух» между шагами.

### Добавлено

- **Анализ клиентских чатов и регрессионные тесты паттернов:**
  `backend/tests/test_client_patterns.py` (12 тестов) покрывает расчёты без
  инструментов, исследование по официальным источникам, Excel-бюджет и формат дат
  `DD.MM.YYYY`, продолжение «продолжай», пресеты по русскому названию, варианты имён
  файлов и понятные ошибки `fetch_url`; сводка паттернов — в
  `docs/08-quality/manual-qa-checklist.md`.
- **Закрыты оставшиеся обращения:** BR-2026-0004…0010, 0012 переведены в `fixed`
  (проверены по коду/тестам), BR-0014 — в `rejected` (идея, не баг); в
  `docs/10-changelog/bugs.md` зафиксировано сопоставление.

## [2.5.0] - 2026-12-23

### Исправлено

- **Ответ обрывался после хода размышлений/шагов (BR-0033, BR-0034).** В 2.2.0
  лимит `agent_turn_max_tokens` (120 000 суммарных input+output за ход) исчерпывался
  уже после двух раундов инструментов при большом контексте, и ход завершался без
  финального ответа — пользователь видел только промежуточный текст «что делаю
  дальше». Теперь: дефолт поднят до 400 000 токенов; при исчерпании бюджета шагов
  модель получает один финальный вызов без инструментов и отвечает по собранным
  данным; если и он не дал текста, к сообщению добавляется явное предупреждение
  «Ответ не завершён… напишите „продолжи“» вместо тихого обрыва.
- **Разбор обращений BR-2026-0032…0034** добавлен в `docs/10-changelog/bugs.md`;
  статусы обращений в админ-панели приведены в соответствие с разбором.

## [2.4.0] - 2026-12-23

### Добавлено

- **Редактор ресурсов навыка.** В окне создания/редактирования пользовательского скилла
  можно добавлять, изменять и удалять файлы `references/...`, `scripts/...`,
  `assets/...`; пути и содержимое проверяются на клиенте и сервере, пустой список
  очищает ресурсы при сохранении.
- **Eval-цикл навыка (в духе `skill-creator`).** `POST /user-skills/{id}/eval` прогоняет
  тестовые запросы дважды — с навыком и без него, проверяет ожидаемые/запрещённые фразы
  и возвращает pass rate, разницу, токены и стоимость; расход учитывается в леджере
  (`skill_eval`). В окне навыка появился блок «Проверка навыка» с тест-кейсами,
  необязательным черновиком инструкций (используется только для прогона) и явной
  кнопкой «Применить черновик инструкций» после просмотра результата.

### Изменено

- **Проверка сгенерированных документов.** `doc_generate` после сборки повторно
  открывает DOCX/XLSX/PDF и проверяет целостность zip/структуры/страниц; битый файл
  не сохраняется как вложение. В XLSX текст, начинающийся с `=`, сохраняется как
  литеральная строка (а не формула), управляющие символы вычищаются.

## [2.3.0] - 2026-12-23

### Добавлено

- **Progressive disclosure для пользовательских навыков.** `user_skills.resources`
  (миграция `0094`) хранит текстовые ресурсы `references/...`, `scripts/...`,
  `assets/...` (до 20 файлов, ограничения путей/размера); API создания/импорта/чтения
  поддерживает `resources`. В системный overlay попадает тело `SKILL.md` и только
  список ресурсов, а содержимое читается по требованию новым safe-скиллом
  `read_skill_resource(skill, path)` — по образцу формата папки Anthropic Skills.
- **Скилл `ui_interaction_design`** (доступен в каждом чате): краткая методика и
  чек-лист для UI-взаимодействий и анимаций (state, layout, motion, доступность,
  reduced-motion, устойчивость к прерыванию/повтору, спецификация до кода). Основан
  на принципах Open UI, без копирования чужих видео/ассетов.

## [2.2.0] - 2026-12-23

### Добавлено

- **Секрет-гард во входе чата.** `services/secret_guard.py` находит PEM-ключи,
  `password=...`, Bearer/API-токены и подсказки `host/username/port`. Эндпоинт
  `POST /secrets/scan` возвращает только позиции и метки (сам секрет не эхоится).
  Фронтенд перед отправкой показывает окно «Похоже, в сообщении есть секрет»:
  можно сохранить SSH-профиль в зашифрованную ключницу и отправить сообщение с
  `[SSH-профиль: name]` или замаскировать (`[секрет скрыт]`). Сервер дополнительно
  маскирует найденные секреты в `stream`, `turns` и ветках до сохранения/отправки
  модели.
- **Серверные лимиты экономии на ход.** Новые настройки:
  `agent_turn_max_tokens` (120 000), `agent_turn_max_cost_rub` (30),
  `agent_max_tool_calls_per_turn` (80), `agent_max_subagents_per_turn` (2).
  Плюс системная инструкция максимальной экономии. При исчерпании лимита
  инструмент/раунд не выполняется, пользователь получает `budget_exhausted` или
  итог по собранным данным; `run_subagent` сверх лимита возвращает ошибку.
- **Явное улучшение агента с откатом.** Таблица `agent_tunings` (миграция `0093`),
  API `/agent/tuning` (`GET`, `POST /analyze`, `POST /apply`, `DELETE /{kind}`) и
  секция «Улучшение агента» в настройках: «Улучшить выдачу» и «Улучшить скиллы».
  Анализ запускается только по кнопке, использует недавние обезличенные трассы
  пользователя, показывает условия и предложение до применения; активные правила
  подмешиваются в системный контекст его чатов; «Вернуть стандартные» откатывает
  поведение к стоковому, старые версии остаются в истории.

## [2.1.0] - 2026-12-23

### Добавлено

- **Упорядоченные части сообщения (OpenCode-style parts).** `tool_runs` получили
  `message_id`, `summary`, `detail` (миграция `0091_tool_run_message_parts`), а `messages`
  — JSON-колонку `parts` (миграция `0092_message_parts`): промежуточный текст и шаги
  инструментов сохраняются в хронологическом порядке, возвращаются в
  `MessageRead.parts`/`steps` и восстанавливаются в истории после перезагрузки. Фронтенд
  рендерит части по порядку (текст → шаги → текст) и в живом стриме, поэтому после
  завершения ответ не перестраивается; legacy-сообщения fallback на прежний вид. В SSE-событиях `tool` добавлен `call_id`, повторные вызовы одного скилла —
  отдельные шаги (`buildSteps` группирует по `callId`).
- **Гигиена контекста в длинном цикле.** При приближении к окну модели старые результаты
  инструментов сокращаются (последние 4 остаются целиком, путь `tool-output/...`
  сохраняется), затем выполняется проактивная компакция истории с сохранением текущих
  сообщений хода; восстановление после «слишком длинного контекста» тоже больше не теряет
  накопленные шаги текущего хода.
- **План многошаговых задач.** `update_plan` теперь доступен в каждом чате (не только в
  Plan/Act) и агент получает подсказку вести план (pending/in_progress/done) для задач из
  3+ шагов; план хранится в чате и виден в `PlanPanel`.
- **Субагент-инструмент.** Новый safe-скилл `run_subagent` (аналог `task` в OpenCode):
  запускает одну роль с изолированным контекстом, видит только `task`, не пишет лишние
  сообщения в текущий чат, расход учитывается как `subagent`, а результат возвращается
  модели как текст (до 8000 символов). Доступен в каждом чате; рекурсивный вызов из
  субагента запрещён allowlist ролей.

### Изменено

- Лимит раундов инструментов поднят до 200 (исследовательский — 250) как страховочный
  потолок; при исчерпании по-прежнему даётся финальный ответ без инструментов.

## [2.0.2] - 2026-12-23

### Исправлено

- **Зависание загрузки и извлечения (BR-0026, BR-0027, BR-0024).** Регулярка email в
  `services/anonymize.py` ограничена длинами RFC и линейна на длинных токенах (50 тыс.
  букв: 4 с → 0,02 с). Парсер, конспект и эмбеддинги выполняются без удержания сессии/пула
  БД (короткая сессия на claim, работа без сессии, короткая сессия на запись); пул
  PostgreSQL увеличен до `10+20` с таймаутом 20 с; discovery цен картинок не держит
  транзакцию. Загрузка вложения запускает `schedule_file_extraction` (а не `BackgroundTasks`),
  сверка подхватывает зависшие `extracting`, у вложения появился
  `POST .../retry-extract`; стартовая сверка зависших файлов выполняется в фоне и не
  блокирует `/health` (иначе деплой падал по healthcheck на большом бэклоге); фронтенд не
  дублирует drop, показывает ошибку загрузки и умеет повторить подготовку.
- **Обрыв агента после 8 шагов (BR-0028–0031).** Лимиты раундов инструментов — 60/80;
  при исчерпании даётся один финальный ответ без инструментов; `truncated` определяется по
  последнему раунду/finish_reason, а не по reasoning прошлых шагов; ошибка
  `tool_rounds_exhausted` честно объясняет причину.
- **Большие Excel (BR-0017–0020).** `_extract_xlsx` отдаёт манифест листов и делит бюджет
  символов между всеми вкладками с подсказкой `spreadsheet_read`; чтение таблицы — до 5000
  ячеек и 2000 строк за вызов.
- **Таблицы в Word/PDF (BR-0015).** `_build_docx` и `_build_pdf` преобразуют
  Markdown-таблицы в настоящие таблицы.

### Изменено

- **Меньше подтверждений.** Рутинные инструменты (`run_python`, `write_file`, `edit_file`,
  `apply_diff`, `doc_edit`, `spreadsheet_edit`, обновление задач/событий/заметок) входят в
  `auto_approve_skills` по умолчанию; удаление, SSH, git-коммит и платные операции остаются
  подтверждаемыми, явные правила `ask`/`deny` по-прежнему главнее.
- **Агент отчитывается между шагами.** После каждого результата инструмента модель получает
  подсказку написать 1–2 предложения о сделанном и следующем шаге; промежуточные отчёты
  стримятся и сохраняются в том же сообщении, что и финальный ответ.
- **Текст в чате больше не «прыгает».** Живой ответ рендерится тем же Markdown-компонентом,
  что и сохранённый (блоки мемоизируются), без переключения «простой текст → разметка»;
  `StepsProgress` раскрыт по умолчанию и показывает сводки шагов.

## [2.0.1] - 2026-12-20

### Исправлено

- **Скорость разбора таблиц и документов.** Пакет `app.services` импортировал при
  старте все сервисы (FastAPI, SQLAlchemy, чат и т.д.), поэтому каждый воркер
  `spreadsheet.py`/`document_tools.py`/`document_extract.py` тратил 3–4 секунды
  только на импорт пакета, а один запрос чтения таблицы занимал 4–6 секунд при
  файле в 24 КБ. Публичные экспорты `app.services` переведены на ленивую загрузку
  (PEP 562): воркер импортирует только нужный модуль, разбор снова занимает доли
  секунды. Ускорены просмотр таблиц (`/sheet`), `spreadsheet_read`/`spreadsheet_edit`,
  `doc_read`/`doc_edit` и извлечение текста при загрузке.

## [2.0.0] - 2026-12-19

Итоговый релиз 2.0: завершены этапы 1.100.0–1.111.0. Ниже — сводка; подробные записи
по каждому этапу остаются в разделах `[1.111.0]`…`[1.100.0]` ниже.

### Добавлено

- **Работа с таблицами и документами:** просмотр XLSX/CSV (`/sheet`, `SheetViewer`),
  скиллы `spreadsheet_read`/`spreadsheet_edit`, `doc_read`/`doc_edit` для DOCX/PDF,
  версии файлов и история, экспорт и предпросмотр.
- **RAG и цитаты:** фрагменты документов, эмбеддинги, поиск по файлам, кликабельные
  цитаты в ответах и просмотр источника.
- **Окно контекста:** индикатор заполнения, автоматическое и ручное сжатие сессии.
- **Plan/Act:** режим планирования `plan_mode`, read-only гейт до утверждения и кнопка
  «Утвердить план и выполнить».
- **Модельный роутинг:** правила сложности, каскад cheap→strong, опция «Авто» и
  прозрачность выбранной модели.
- **Качество ответов и критик:** серверная инструкция против шаблонных ответов и
  выдумок, второй проход `critic_mode` с заменой ответа и учётом расхода.
- **Браузер read-only:** отдельный контейнер `browser` (Playwright/Chromium) и скилл
  `browser_read` (рендер JS-страниц, текст, ошибки консоли, опциональный скриншот,
  SSRF-проверки).
- **Облачная устойчивость H1–H4:** общий семафор и лимиты воркеров с диагностикой,
  изолированный parser-контейнер с HTTP API и fallback-ом, SSRF pinning по публичному
  IP и персональный rate limit `fetch_url`/`research`.
- **UX подтверждений C1–C5:** правила allow/ask/deny уровня проекта и чата, кнопки
  «Разрешить для проекта/чата/в этом ходе» (TTL 30 мин), читаемые аргументы в карточке
  и ревизия confirm-списка (`generate_image` → `confirm`).
- **Инфраструктура:** миграции до `0090`, контейнеры `sandbox`/`parser`/`browser`,
  обновлённые диагностика, compose-лимиты и эксплуатационная документация.

### Исправлено

- `backend/alembic/env.py` не отключает существующие логгеры при программном запуске
  миграций (`disable_existing_loggers=False`, важно для `caplog`) и на PostgreSQL
  расширяет `alembic_version.version_num` до `VARCHAR(64)` перед длинными revision id
  (например, `0090_conversation_tool_permissions`); проверки длины head в тестах
  приведены к лимиту PostgreSQL 63 символа.

## [1.111.0] - 2026-12-19

### Добавлено

- **Подтверждения C3–C5 (13b): «разрешить в этом ходе», читаемые аргументы и ревизия confirm.**
  - C3: `confirm_temp_allow_minutes` (env `SYNCHRO_CONFIRM_TEMP_ALLOW_MINUTES`, 1–240,
    default 30); `PendingToolResolve.remember` расширен значением `"turn"`; для него
    создаётся/обновляется `ConversationToolPermission` с `decision="allow"`,
    `resource_pattern=""` и `expires_at = now + minutes`. Правило пишется только при
    реально одобренном действии (без дублей при повторном resolve и без создания при
    отказе), истёкшее правило игнорируется `evaluate`, после TTL навык снова спрашивает.
  - Frontend C3: `ToolRememberScope` включает `'turn'`; `ToolConfirmDialog` получил
    `onApproveTurn`/`tempAllowMinutes` и кнопку «Разрешить в этом ходе» с подсказкой
    `chat.toolConfirmAllowTurnHint` (`{{minutes}}`), disabled при loading/remembering;
    `ChatPage` и `AssistantChat` передают кнопку и TTL 30 мин; `resolvePendingTool` и
    `useToolConfirmations.resolve` пробрасывают `remember: 'turn'`.
  - C4: новый `frontend/src/lib/toolConfirmArgs.ts` — `describeToolArguments(arguments, t)`:
    словарь известных ключей (`path`/`filename` → «Файл», `folder` → «Папка», `url` →
    «Адрес», `query` → «Запрос», `sheet` → «Лист», `cell_range`/`range` → «Диапазон»,
    `operation`/`action` → «Операция», `ops` → «Изменения», `prompt`/`description` →
    «Описание», `title` → «Заголовок», `command` → «Команда», `content`/`body`/`text` →
    «Текст», `due*` → «Срок», `status` → «Статус», `amount`/`value` → «Значение»,
    `project*` → «Проект» и др.), humanize неизвестных ключей, обрезка длинных строк до
    ~180 символов с «…», компактный JSON для массивов/объектов; `confirm` и `__*`
    скрываются. Карточка показывает человеческие строки в `<dl>`, сырой JSON — в
    сворачиваемом `<details>` «Подробнее» (`chat.toolConfirmDetails`); при пустых
    аргументах блоков нет. i18n RU/EN `chat.toolArg*`.
  - C5: `generate_image` переведён в `danger: confirm` (платная операция; описание
    дополнено предупреждением; квоты сохранены), `update_task`/`update_note`/
    `update_event` оставлены `confirm`, `create_task`/`create_note` — `safe`. В
    `docs/04-agents/skills-internals.md` добавлен раздел «Почему скиллы требуют
    подтверждения» с таблицей всех 33 confirm-скиллов и обоснованием; отмечено, что
    `critical` в каталоге пуст и зарезервирован.
  - Env/compose: `SYNCHRO_CONFIRM_TEMP_ALLOW_MINUTES` в `.env.production.example`,
    `backend/.env.example`, `docker-compose.yml`.
  - Тесты: `test_confirmations_ux.py` — `remember="turn"` создаёт правило с
    `expires_at ≈ now+minutes`, `evaluate` → allow, после истечения → ask, повторный
    resolve не дублирует, отказ правило не создаёт; `generate_image` — `confirm`,
    `evaluate` ask → allow по правилу чата, `critical` остаётся deny. Обновлены
    `test_skills.py` (набор confirm включает `generate_image`) и
    `test_image_generate.py` (проверка `danger == "confirm"`). Frontend: новый
    `toolConfirmArgs.test.ts`, дополнены `ToolConfirmDialog.test.tsx` (человеческие
    строки, JSON в закрытом `<details>`, кнопка «в этом ходе») и
    `useToolConfirmations.test.tsx` (`remember: 'turn'`).

### Документация

- `docs/03-architecture/api-contract.md` — `remember: "turn"` и читаемая карточка;
  `docs/06-contracts/tool-confirmation-lifecycle-design.md` — раздел C3–C5;
  `docs/06-contracts/step-2.2.2-image-generate-design.md` — `generate_image` теперь
  `confirm`; `docs/04-agents/skills-internals.md` — раздел с таблицей confirm-скиллов;
  `docs/07-operations/operations.md` — `SYNCHRO_CONFIRM_TEMP_ALLOW_MINUTES`; `TODO.md` —
  C3/C4/C5 `[x]`, блок C закрыт; `docs/05-roadmap/roadmap.md` — состояние 1.111.0.

## [1.110.0] - 2026-12-19

### Добавлено

- **Подтверждения C1+C2 (13a): «Разрешить для проекта/чата» и правила чата.**
  - Новый `models/conversation_permission.py` (`ConversationToolPermission`) и миграция
    `0090_conversation_tool_permissions` (down_revision `0089_conversation_critic_mode`):
    `conversation_tool_permissions` с `conversation_id`/`user_id`/`skill_key`/
    `resource_pattern`/`decision`/`expires_at`/`revoked_at`, уникальностью
    `(conversation_id, skill_key, resource_pattern)` и индексом
    `(conversation_id, skill_key, revoked_at)`.
  - `services/agent_permissions.py`: `conversation_decision` (активные правила, не
    истёкшие и не отозванные, самый длинный `resource_pattern`), `source="conversation"`,
    `evaluate`: `critical` deny → project rule → conversation rule → `auto_approve_skills`
    → catalog; `deny` с любого уровня побеждает, `allow` чата не расширяет `critical`;
    `list_conversation_permissions`, `set_conversation_permission` (upsert,
    `expires_at`, `revoked_at=None`), `revoke_conversation_permission`.
  - API `conversations.py` (владелец чата, чужой чат `404`):
    `GET /conversations/{id}/permissions` (активные правила), `PUT` (upsert; проверка
    `skill_key` по каталогу, `decision` allow/ask/deny, `expires_at` необязателен),
    `DELETE` (идемпотентно `204`). `ToolPermissionRead`/`ToolPermissionSet` получили
    `expires_at`.
  - `PendingToolResolve.remember: "project" | "conversation" | null`: при `approve=true`
    и успешном CAS-захвате создаётся/обновляется `allow`-правило на весь навык —
    `ProjectToolPermission` для проекта (без проекта `ValidationError`/`422`) или
    `ConversationToolPermission` текущего чата (тема, скрытый чат Ассистента, проектный
    чат); при отказе/повторе/конфликте правило не дублируется; без `remember` поведение
    прежнее. Следующий вызов того же навыка проходит по `evaluate` как `allow`.
  - Frontend: `PendingToolResolveInput`/`ToolRememberScope`, `resolvePendingTool` с
    `options.remember`, `useToolConfirmations.resolve(approve, options)`;
    `ToolConfirmDialog` получил `rememberScope`/`onApproveRemember`/`remembering` и
    кнопку «Разрешить для проекта»/«Разрешить для этого чата» в `pending` (disabled при
    загрузке/запоминании, скрыта без области и в терминальных статусах); `ChatPage` и
    `AssistantChat` передают область по `conversation.project_id`; i18n RU/EN
    `chat.toolConfirmAllowProject`/`chat.toolConfirmAllowChat`.
  - Тесты: новый `tests/test_confirmations_ux.py` (evaluate/приоритеты/истечение/отзыв,
    API permissions owner-only/валидация/upsert/DELETE, resolve `remember` project и
    conversation, отсутствие дублей и правил при отказе/ошибке без проекта); frontend
    `ToolConfirmDialog.test.tsx` и `useToolConfirmations.test.tsx` дополнены проверками
    кнопок и передачи `remember`; обновлён ожидаемый alembic head (`0090`), убрана
    устаревшая проверка точного head в `test_doc_embeddings.py`.

### Документация

- `docs/03-architecture/api-contract.md` — эндпоинты `/conversations/{id}/permissions`,
  `remember` в resolve, приоритет правил;
  `docs/06-contracts/tool-confirmation-lifecycle-design.md` — раздел C1+C2 (правила чата,
  приоритет, кнопка в карточке); `TODO.md` — C1/C2 `[x]`; `docs/05-roadmap/roadmap.md` —
  состояние 1.110.0.

## [1.109.0] - 2026-12-19

### Добавлено

- **Облачная устойчивость H3 (12c): SSRF pinning и персональный rate limit веб-загрузок.**
  - `core/config.py`: `fetch_rate_limit_requests` (1–600, default 30) и
    `fetch_rate_limit_window_seconds` (1–3600, default 60), env
    `SYNCHRO_FETCH_RATE_LIMIT_REQUESTS`/`SYNCHRO_FETCH_RATE_LIMIT_WINDOW_SECONDS`.
  - `services/url_fetch.py`: `resolve_public_host(url) -> (hostname, pinned_ip, port)` —
    только http/https без credentials, порты только 80 (http) / 443 (https), один резолв
    через `loop.getaddrinfo`, все адреса публичные (`is_global`), первый IP закрепляется.
    `_ensure_safe_url` теперь использует ту же проверку и сохраняет прежние сообщения.
    `PinnedNetworkBackend` (наследник `httpcore.AnyIOBackend`) в `connect_tcp` подменяет
    TCP-цель на закреплённый IP; `PinnedHTTPTransport` (httpx) сохраняет исходный URL,
    Host-заголовок и TLS SNI/проверку сертификата (`extensions={"sni_hostname": ...}`);
    повторного DNS-резолва нет. На каждом редиректе (≤3, 301/302/303/307/308) новая
    проверка и новый pinned-транспорт; приватные цели и недопустимые порты отклоняются.
    Явный `transport` (MockTransport в тестах) используется как раньше, но валидация
    каждого хопа сохранена.
  - Новый `services/fetch_rate_limit.py`: ленивый процессный `InMemoryRateLimiter` из
    `Settings`, `SCOPE_FETCH`, `FetchRateLimitError` («слишком много запросов на загрузку
    страниц, повторите через N с»), `enforce_fetch_rate_limit(user, settings)` с ключом
    `fetch:<user_id>`, `reset_fetch_rate_limiter()` и `set_fetch_rate_limiter_clock()`.
  - `skills/handlers.py`: `fetch_url` и `research` вызывают `enforce_fetch_rate_limit`
    до сети/поиска, ошибка преобразуется в `SkillError` (ход не падает, сетевые функции
    не вызываются); внутренние `fetch_url` внутри `research` повторно не лимитируются,
    `browser_read` не затронут.
  - Env: `SYNCHRO_FETCH_RATE_LIMIT_*` в `.env.production.example` и `backend/.env.example`.
  - Тесты: `tests/test_fetch_url.py` дополнен проверками портов 80/443/8080/8443/22,
    резолва/пиннинга (первый ответ публичный, второй приватный не используется),
    `PinnedNetworkBackend.connect_tcp` → закреплённый IP, сохранения Host/SNI и
    отсутствия второго DNS-резолва, перепроверки редиректов; новый
    `tests/test_fetch_rate_limit.py` — лимит 2/60 с на пользователя, независимость
    пользователей, сброс окна инъекцией часов, тот же лимит для `research`, отсутствие
    сетевых вызовов при отказе.

### Документация

- `docs/06-contracts/cloud-hardening-design.md` — H3 выполнен (12c, 1.109.0), этап H
  (12a–12c) закрыт; `TODO.md` — H3 `[x]`, раздел H отмечен закрытым;
  `docs/07-operations/operations.md` — `SYNCHRO_FETCH_RATE_LIMIT_*`, поведение лимита,
  порты 80/443 и DNS pinning; `docs/03-architecture/architecture.md` — pinning и лимит;
  `docs/05-roadmap/roadmap.md` — состояние 1.109.0 и завершение этапа H;
  `docs/06-contracts/README.md` — статус контракта `cloud-hardening-design.md`
  обновлён генератором.

## [1.108.0] - 2026-12-19

### Добавлено

- **Облачная устойчивость H2a/H2b (12b): изолированный parser-сервис и перевод разбора.**
  - `core/config.py`: `parser_url: str = ""` (env `SYNCHRO_PARSER_URL`, свойство
    `parser_ready`); пусто — локальный подпроцесс (dev/тесты).
  - Новый `services/parser_service.py` (FastAPI для контейнера `parser`): `GET /health`,
    `POST /sheet`, `/spreadsheet` (`read`/`edit`), `/document` (`read`/`edit`),
    `/extract`; вход — `base64` байтов (лимит 25 МБ, 413; невалидный base64/режим — 400),
    временные файлы только в `tempfile` и удаляются в `finally`, никаких путей от клиента;
    ошибки воркеров (`SpreadsheetProcessError`/`SpreadsheetTooLargeError`/
    `DocumentProcessError`/`DocumentToolError`/`DocumentTooLargeError`/`WorkerBusyError`)
    маппятся в 400/413/503 без stacktrace. Внутренний семафор
    `PARSER_INTERNAL_CONCURRENCY` (default 2), настройки `PARSER_TIMEOUT`,
    `PARSER_MEM_LIMIT` (default 512 МБ), `PARSER_FSIZE_LIMIT`; вызов существующих
    воркеров с rlimits (`_posix_preexec`).
  - Новый `services/parser_client.py`: `ParserUnavailableError` («сервис обработки файлов
    недоступен» или detail парсера) и `call_parser(path, payload, settings, retry=...,
    transport=...)` — POST на `SYNCHRO_PARSER_URL`, таймаут `extract_timeout + 10`; один
    повтор для идемпотентных чтений при таймауте/сети/502–504, правки не повторяются.
  - `spreadsheet_runner`/`document_runner`: при `parser_ready` чтение/правка идут через
    `/sheet`, `/spreadsheet`, `/document` (вход читается в `to_thread`, общий
    `worker_slot`/`run_worker` и счётчики работают для обоих путей), `build_sheet_view`
    использует parser при включённом URL; при пустом URL — прежние локальные воркеры.
    `worker_limits.run_worker` умеет выполнять и async-функции удалённого пути.
  - `workspace_extract._process_extraction`: при `parser_ready` извлечение идёт через
    `/extract` (байты файла), ошибка парсера даёт `ExtractResult("failed", error=...)`
    без падения фоновой задачи; при пустом URL — прежний `_run_subprocess`.
  - `backend/Dockerfile.parser`: `python:3.12-slim`, `antiword`/`catdoc`, зависимости
    backend, копируются только `pyproject.toml` и `app/`, non-root пользователь, без
    `.env`/тестов/`alembic`; `CMD uvicorn app.services.parser_service:app --port 8200`.
  - `docker-compose.yml`: сервис `parser` (`read_only`, tmpfs `/tmp` 128m,
    `no-new-privileges`, `cap_drop: ALL`, 512 МБ / 1 CPU / 128 pids, окружение только
    `PARSER_*`/`TMPDIR`, healthcheck `/health`, сеть `parser_internal`); сеть
    `parser_internal: {internal: true}` только для `backend` и `parser`; backend получил
    сеть, `depends_on: parser`, `SYNCHRO_PARSER_URL`.
  - Тесты: новые `backend/tests/test_parser_service.py` (health, extract, `/sheet` CSV,
    `/spreadsheet` read/edit XLSX, `/document` read/edit DOCX, невалидный base64/413,
    плохой режим/мусор без stacktrace, удаление временных файлов) и
    `backend/tests/test_parser_client.py` (маршрутизация, retry/без retry, ошибки,
    fallback без URL, `/sheet` через `build_sheet_view`, извлечение через parser и
    фиксация ошибки); ручной `scripts/parser_load_test.py`.
  - Env: `SYNCHRO_PARSER_URL` в `.env.production.example` и `backend/.env.example`.

### Документация

- `docs/06-contracts/cloud-hardening-design.md` — H2a/H2b выполнены (12b, 1.108.0),
  H3 запланирован (12c); `docs/03-architecture/architecture.md` — parser-сервис и
  fallback; `docs/07-operations/operations.md` — раздел «Parser (таблицы и документы)»;
  `docs/07-operations/performance.md` — нагрузочный сценарий; `TODO.md` — H2a/H2b `[x]`;
  `docs/05-roadmap/roadmap.md` — состояние 1.108.0.

## [1.107.0] - 2026-12-19

### Добавлено

- **Облачная устойчивость H1/H4 (12a): общий семафор воркеров и диагностика.**
  - `core/config.py`: `parser_max_concurrency` (1–16, default 2),
    `parser_queue_timeout_seconds` (1–120, default 10.0), `parser_mem_limit`
    (768 МиБ, env `SYNCHRO_PARSER_*`); `extract_mem_limit` остаётся для извлечения.
  - Новый `services/worker_limits.py`: `WorkerBusyError` («сервер занят обработкой файлов,
    повторите позже»), `worker_slot` с общим на процесс/event loop `asyncio.Semaphore`,
    ограниченным ожиданием, счётчиками waiting/active/peak/rejected и warning-логом
    `parser_worker_busy` без путей; `run_worker` через `anyio.to_thread.run_sync` с
    `total`/`failed`, длительностью и `parser_worker_done`; `get_worker_stats` и
    `reset_worker_stats`.
  - Воркеры: `spreadsheet_runner` — `run_parse_sheet_async`/`run_edit_sheet_async`,
    `build_sheet_view` через общий лимит; `document_runner` — `run_read_document_async`/
    `run_edit_document_async`; `_run_worker` обоих использует `parser_mem_limit` в
    `_posix_preexec` и логирует `returncode`/`duration_ms`/`bytes` без путей;
    `workspace_extract._process_extraction` оборачивает извлечение в
    `run_worker(kind="extract")` и при `WorkerBusyError` помечает файл `failed` с
    понятной ошибкой (можно переизвлечь позже), логирует размер/код/длительность.
    Скиллы `spreadsheet_read`/`spreadsheet_edit`/`doc_edit` переведены на async-обёртки,
    `WorkerBusyError` преобразуется в `SpreadsheetProcessError`/`DocumentProcessError` →
    `SkillError`.
  - Диагностика H4: `DiagnosticsWorkers` (счётчики, лимиты, `at`, `warning`),
    `build_worker_warning`, owner-only `GET /admin/diagnostics/workers`; блок «Воркеры
    обработки файлов» в `AdminDiagnosticsView` (активные/лимит, ожидающие, пик, отказы,
    лимит памяти/очереди, предупреждение, обновление вместе с диагностикой), типы,
    `adminApi.diagnosticsWorkers`, i18n RU/EN.
  - Compose/примеры env: `backend` получил `mem_limit: ${BACKEND_MEM_LIMIT:-1536m}`,
    `cpus: ${BACKEND_CPUS:-2.0}`, `pids_limit: 512` и проброс `SYNCHRO_PARSER_*`.
  - Тесты: новый `backend/tests/test_worker_limits.py` (6 параллельных задач при limit=2,
    таймаут очереди/`WorkerBusyError`, `run_worker` total/failed/peak, сброс статистики,
    `_posix_preexec` с `parser_mem_limit` и default `extract_mem_limit`, преобразование
    занятости в process-ошибки, `_process_extraction` busy → failed); в
    `test_diagnostics.py` — owner-only workers endpoint, снимок/предупреждение,
    `build_worker_warning`; новый `AdminDiagnosticsView.test.tsx`.

### Документация

- `docs/06-contracts/cloud-hardening-design.md` — H1/H4 выполнены (12a, 1.107.0),
  H2a/H2b/H3 запланированы (12b/12c); `docs/07-operations/operations.md` — переменные
  `SYNCHRO_PARSER_*`, лимиты `backend`, `/admin/diagnostics/workers`, рекомендации для
  VPS 2 vCPU; `docs/07-operations/performance.md` — лимиты и нагрузочный сценарий;
  `docs/03-architecture/architecture.md` — общий лимитер и диагностика; `TODO.md` —
  H1/H4 отмечены `[x]`; `docs/05-roadmap/roadmap.md` — состояние 1.107.0.

## [1.106.0] - 2026-12-19

### Добавлено

- **Браузер read-only: сервис `browser/` и скилл `browser_read` (11):**
  - Новый сервис `browser/` (Python 3.12-slim, FastAPI, uvicorn, pydantic, Playwright):
    `app.py` с `GET /health` и `POST /render` (`{url, timeout_seconds, max_text_chars,
    want_screenshot}` → финальный `url`, `title`, `text`, `console_errors`,
    `screenshot_base64`, `http_status`), лимиты 20/60 с и 6000/20000 символов, до 20
    ошибок консоли по 500 символов, `inner_text("body")`, `accept_downloads=False`,
    без кликов/ввода/форм, закрытие контекста/браузера в `finally`, семафор
    `BROWSER_MAX_CONCURRENCY` (при занятости 503), lazy import Playwright и SSRF-проверки
    `is_public_url_host`/`validate_render_request` (http/https, без userinfo, DNS и все
    адреса публичные; блок `file://`/`chrome://`/`javascript:`; `page.route` пропускает
    только публичные http/https и `data:`). `Dockerfile` ставит Chromium с зависимостями,
    non-root, `--no-sandbox`; `requirements.txt` и `.dockerignore`.
  - `docker-compose.yml`: сервис `browser` (`read_only`, tmpfs `/tmp` 256 МБ,
    `no-new-privileges`, `cap_drop: ALL`, 512 МБ / 1 CPU / 256 pids, только bridge-сеть
    `browser_net`, healthcheck `/health`); backend в `browser_net`, env
    `SYNCHRO_BROWSER_URL`/`SYNCHRO_BROWSER_TIMEOUT_SECONDS`, `depends_on: browser
    service_started`.
  - Конфигурация: `browser_url: str = ""`, `browser_timeout_seconds: int = 20` (5–60),
    свойство `browser_ready`; env в `.env.production.example`/`backend/.env.example`.
  - `services/browser_render.py`: `BrowserError` и `render_page` — SSRF-проверка через
    `url_fetch._ensure_safe_url`, HTTP-клиент к `{browser_url}/render`, понятные ошибки
    (не подключён/недоступен/таймаут/503/400), обрезка текста, `truncated`,
    `console_errors`, опциональный `screenshot_base64`.
  - Скилл `browser_read` (`danger: safe`, `tier: base`) в `skills/catalog.yaml` и
    `skills/handlers.py`: аргументы `url`/`max_chars`/`screenshot`, текстовый payload,
    ошибки консоли, `truncated`; скриншот декодируется (лимит 3 МБ, PNG-сигнатура) и
    сохраняется вложением `browser-{host}.png` (`image/png`), в payload —
    `attachment_id`/`filename`/`screenshot`. Зарегистрирован в `HANDLERS`, добавлен в
    `PLAN_MODE_READ_ONLY_SKILLS`; `_resolve_skills` предлагает его в каждом чате при
    `settings.browser_ready`; при недоступном сервисе — `SkillError` без падения хода.
  - Тесты: новый `backend/tests/test_browser_read.py` (MockTransport успех/обрезка/
    ошибки/таймаут/сеть/пустой URL/приватный URL; скилл с текстом, ошибками и
    скриншотом; каталог/регистрация; `_resolve_skills` и plan-mode; импорт `browser/app.py`
    без Playwright и проверки `is_public_url_host`/`validate_render_request`); обновлены
    ожидания `test_skills.py` (101 скилл).

### Документация

- `docs/03-architecture/architecture.md` — сервис `browser` и `browser_read`;
  `docs/07-operations/operations.md` — раздел «Браузер (Playwright)» (compose, env,
  лимиты, проверка `/health`, поведение без сервиса); `docs/04-agents/skills-internals.md`
  — строка про `browser_read`; `docs/analysis/agent-mechanisms.md` §4.13 и таблица —
  браузер read-only реализован (11, 1.106.0); `docs/05-roadmap/roadmap.md` — состояние
  1.106.0.

## [1.105.0] - 2026-12-19

### Добавлено

- **Критик ответа — второй проход проверки и исправление (10b):**
  - БД: `conversations.critic_mode` (bool, default `false`), миграция
    `0089_conversation_critic_mode` (`down_revision = "0088_conversation_plan_mode"`);
    поле в `ConversationRead`/`ConversationUpdate` и `PATCH /conversations/{id}`.
  - Конфигурация: `critic_model: str = ""` (`SYNCHRO_CRITIC_MODEL`; пусто — модель,
    ответившая на вопрос), проброс в `.env.production.example`, `backend/.env.example` и
    `docker-compose.yml`.
  - Новый сервис `services/answer_critic.py`: `CRITIC_SYSTEM_PROMPT` (независимый
    рецензент: факты, противоречия, расчёты, код, неполнота; строгий JSON
    `{verdict: "ok"|"issues", issues: [...], revised_answer: "..."}`),
    `CriticOutcome` с `replaces`, устойчивый `parse_critic_response` (fenced JSON,
    текст вокруг, проверка типов; пустой/неизменившийся `revised_answer` — только
    замечания; мусор → `None`) и `critique_answer` с возвратом outcome и usage.
  - `_stream_reply_impl`: при `conversation.critic_mode` (не ветка, содержательный
    ответ, не заглушки подтверждения/файлов, не пустой/ошибочный ход) вызывает
    `provider.complete` критика с вопросом из сообщения пользователя и готовым ответом;
    модель — `settings.critic_model or response_model`. Ошибка/невалидный JSON —
    fail-open с warning-логом `answer_critic_failed` без `error`. Расход критика
    прибавляется к итоговым счётчикам (`Message`, `done.usage`, журнал, учёт). При
    `outcome.replaces` итоговый текст заменяется, отдаётся SSE-событие `replace
    {"text": ...}` до `done`; `Message.content` — исправленный текст, `Message.model` —
    модель ответа. Durable-очередь использует тот же путь автоматически.
  - Frontend: типы `ConversationRead/Update.critic_mode`; `StreamHandlers.onReplace` и
    разбор `event: replace` в `api/stream.ts`; `useChatStream` заменяет накопленный
    текст на новый; тумблер «Проверка ответа» (`CriticModeToggle`) в
    `ChatSettingsModal` с `onPatch({critic_mode})`; i18n RU/EN
    (`chat.criticModeEnabled`, `chat.criticModeHint`, `chat.criticModeToggle`).
  - Тесты: новый `backend/tests/test_answer_critic.py` (parse-варианты, `critique_answer`,
    интеграция замены/`ok`/сбоя/выключенного флага, пропуск ветки/подтверждения/пустого
    ответа, PATCH персистентности, голова Alembic `0089`); frontend — `replace` в
    `stream.test.ts`, замена текста в `useChatStream.test.ts`, тумблер в
    `ChatSettingsModal.test.tsx`.

### Документация

- `docs/03-architecture/api-contract.md` — `critic_mode` в чате и SSE `replace`;
  `docs/03-architecture/architecture.md` — `answer_critic` и интеграция;
  `docs/07-operations/operations.md` — `SYNCHRO_CRITIC_MODEL` и работа «Проверки ответа»
  (доп. расход); `docs/analysis/optimization-layers.md` §3.4 — reflection/критик
  реализован точечно (10b, 1.105.0); `docs/05-roadmap/roadmap.md` — состояние 1.105.0.

## [1.104.0] - 2026-12-19

### Добавлено

- **Серверные правила качества ответа (10a):** в `core/config.py` добавлен флаг
  `answer_quality_hint: bool = True` (env `SYNCHRO_ANSWER_QUALITY_HINT`). В
  `services/chat.py` добавлены `ANSWER_QUALITY_HEADER = "Качество ответа:"` и
  `ANSWER_QUALITY_INSTRUCTION` (6 коротких пунктов: отвечать сразу по существу без
  шаблонных вступлений/пересказа/повторов; не выдумывать факты, числа, даты, имена и
  ссылки; структура по необходимости; язык/единицы/точность и явные допущения; для кода —
  минимальный рабочий фрагмент и короткое пояснение; честно сообщать об ошибках или пустом
  результате инструментов).
- `_append_platform_hints(context, settings=None)` после пресетов и проектов добавляет
  системный блок `Качество ответа:` (если `settings is None` или
  `settings.answer_quality_hint`). Вызов в `_append_thread_tail` передаёт `settings`,
  поэтому инструкция попадает в обычные, проектные, плановые, исследовательские чаты,
  ветки и durable-очередь (через `prepare_chat`), а также восстанавливается после сжатия
  (`_rebuild_chat_context`) ровно один раз за запрос.
- Тесты: новый `backend/tests/test_answer_quality.py` — наличие блока ровно один раз по
  умолчанию, отсутствие при `answer_quality_hint=False`, восстановление после
  `_rebuild_chat_context`, поведение `_append_platform_hints` без настроек/с флагом,
  наличие в режимах плана и исследования.
- Конфигурация: `SYNCHRO_ANSWER_QUALITY_HINT=true` добавлен в `.env.production.example`,
  `backend/.env.example` и `docker-compose.yml`.

### Документация

- `docs/03-architecture/architecture.md` — серверные правила качества ответа;
  `docs/07-operations/operations.md` — переменная `SYNCHRO_ANSWER_QUALITY_HINT` и
  поведение инструкции; `docs/analysis/optimization-layers.md` §3.4 — анти-«вода» (10a),
  критик — 10b; `docs/05-roadmap/roadmap.md` — состояние 1.104.0.

## [1.103.0] - 2026-12-19

### Добавлено

- **Опция «Авто» в интерфейсе и сохранение `auto` за чатом (9b):**
  - `services/routing.py`: `auto_model_allowed(settings, allowed_models, default_model?)`
    возвращает `True`, только когда `auto_routing` включён и для scope резолвится валидная
    сильная модель (не `"auto"`, непустая, входит в `allowed_models`, если он задан); при
    `allowed_models=None` учитываются `routing_strong_model`/`default_model`/`model_list`.
    `route_model` больше не считает `"auto"` допустимым конкретным выбором и перебирает
    допустимые модели из `allowed_models`.
  - `ModelList.auto_routing` (по умолчанию `false`): `GET /models` сообщает доступность
    «Авто» для глобального провайдера, выбранного профиля, профиля по умолчанию и
    платформенного провайдера.
  - Создание чата и `PATCH /conversations/{id}` (включая смену провайдера/роли и
    `model_preferences`-фолбэк): `model: "auto"` сохраняется без `validate_model`, если
    `auto_model_allowed` true для scope; при выключенном роутинге — прежняя ошибка или
    фолбэк на модель по умолчанию. Смена провайдера сохраняет `auto`, если новый scope его
    допускает, иначе откатывается на его default.
  - `prepare_chat`: при сработавшем `routing_decision` `conversation.model` остаётся
    `"auto"` (каждый ход роутится заново), конкретная модель идёт в `PreparedChat.model`,
    `Message.model`, `meta`/`done` и эскалацию; эскалация больше не меняет
    `conversation.model`. Ветка от «Авто»-чата резолвит конкретную модель через
    `route_model` (без эскалации), оставляя чат на `auto`.
  - Frontend: `ModelList.auto_routing`, `useModels.autoRouting` (сбрасывается при загрузке и
    ошибке), проброс через `WorkspaceContext`/`ChatPage` в `ChatSettingsModal` →
    `ModelSelect`; при `autoRouting` первым пунктом показывается «Авто — по сложности
    задачи» с подсказкой и без legacy-строки `auto`, выбор отправляет `PATCH {model:
    "auto"}`; при выключенном роутинге пункта нет. i18n RU/EN: `chat.modelAuto`,
    `chat.modelAutoHint`.
  - Тесты: новый `backend/tests/test_conversations.py` (правила `auto_model_allowed`,
    `GET /models.auto_routing`, создание/PATCH с `auto` при включённом и выключенном
    роутинге, `model_preferences`, смена провайдера); обновлены
    `test_routing.py`/`test_routing_escalation.py` (чат остаётся на `auto`, ветка от
    «Авто»-чата получает конкретную модель). Frontend: новые `ModelSelect.test.tsx`,
    `useModels.test.ts`, дополнен `ChatSettingsModal.test.tsx`.

### Документация

- `docs/05-roadmap/ideas.md` 1.6 — роутинг отмечен завершённым (11a/9a/9b);
  `docs/analysis/optimization-layers.md` §3.2 — опция «Авто»; `docs/03-architecture/
  api-contract.md` — `auto_routing` в `GET /models` и `model: "auto"` в чатах;
  `docs/03-architecture/architecture.md` — устройство 9b; `docs/07-operations/operations.md`
  — как включить роутинг и выбрать «Авто»; `docs/05-roadmap/roadmap.md` — состояние 1.103.0.

## [1.102.0] - 2026-12-18

### Добавлено

- **Каскад роутинга cheap → strong (9a):** `RouteDecision` дополнен
  `fallback_model: str | None = None`; для класса `cheap` это валидная сильная модель по
  тем же правилам (`routing_strong_model` → `default_model` → первый допустимый из
  `allowed_models` → текущая модель, с учётом `allowed_models`), для `strong`/`None` —
  `None`. `PreparedChat.routing_fallback_model` заполняется из решения роутинга.
- `_stream_reply_impl`: введён `active_model` для всех обращений к провайдеру и пересборки
  контекста; если ход направлен на `cheap`, есть `routing_fallback_model`, `ProviderError`
  случился до начала контента/вывода инструментов этого раунда, это не ошибка «слишком
  длинный контекст» и ход не ветка — один раз за ход выполняется повтор того же раунда на
  сильной модели без лишнего шага журнала (`chat_escalated_to_strong`, без текста
  сообщения). После эскалации все последующие раунды и инструменты идут на сильной модели;
  `meta` (откладывается до фактического ответа), `done` и `Message.model` содержат
  реально ответившую модель; сильная тоже упала, ошибка после начала контента, контекстное
  сжатие, явная модель, выключенный роутинг, класс `strong` и ветки ведут себя как раньше.
- Тесты: новый `backend/tests/test_routing_escalation.py` — `fallback_model` для
  cheap/strong и ограничения `allowed_models`; успешная эскалация (вызовы cheap→strong,
  meta/done/`Message.model` = strong, лог); падение обеих моделей (без зацикливания);
  ошибка после начала контента; «слишком длинный контекст» через прежнее сжатие без
  эскалации; отсутствие эскалации для явной модели/выключенного роутинга/strong/ветки;
  следующие tool-раунды после эскалации идут на strong. Обновлены ожидания
  `test_routing.py`.

### Документация

- `docs/05-roadmap/ideas.md` 1.6 — каскад эскалации (9a, 1.102.0), UI «Авто» — 9b;
  `docs/analysis/optimization-layers.md` §3.2 — отметка о каскаде;
  `docs/03-architecture/architecture.md` — каскад 9a; `docs/07-operations/operations.md` —
  поведение каскада; `docs/05-roadmap/roadmap.md` — состояние 1.102.0.

## [1.101.0] - 2026-12-18

### Добавлено

- **Модельный роутинг: правила сложности и прозрачность (11a):** новый сервис
  `backend/app/services/routing.py` (чистые функции без БД): `RouteDecision`,
  `classify_task(conversation, content, *, has_attachments, settings)` и
  `route_model(...)` (алиас `choose_model`). Порядок правил зафиксирован:
  `research_mode` → `plan_mode` → `long_message` (`len(content) > routing_long_chars`) →
  `has_attachments` → `code_block` (блок в тройных обратных кавычках или inline-признаки
  `def `, `SELECT `, `{"`) → `default_cheap`.
- `route_model` срабатывает только при `auto_routing=true` и запрошенной модели ровно
  `"auto"` (иначе `None`, поведение прежнее). Сильная модель:
  `routing_strong_model` (если допустима в `allowed_models`) → `default_model` → первый
  доступный из `allowed_models` → текущая модель чата; дешёвая — `routing_cheap_model`
  (если допустима), иначе сильная; модель вне `allowed_models` никогда не выбирается.
- `core/config.py`: `routing_long_chars: int = Field(default=1500, ge=100)` рядом с
  `auto_routing`/`routing_cheap_model`/`routing_strong_model`; проброс в
  `docker-compose.yml`, `backend/.env.example`, `.env.production.example`, `operations.md`.
- `services/chat.py::prepare_chat`: встроенный блок роутинга заменён вызовом
  `routing.route_model`; `has_attachments` определяется по `attachment_ids` текущего хода
  или существующим вложениям чата (`ConversationAttachment`, ошибки поиска не ломают чат);
  `PreparedChat` получил опциональные `routing_class`/`routing_reason` (по умолчанию
  `None`); решение логируется `logger.info("model_routing", extra=...)` без текста
  сообщения; `Message.model` ответа ассистента хранит реально выбранную модель, а не
  `auto` (провайдерский эхо-алиас `"auto"` игнорируется); ветки и выключенный роутинг
  работают как раньше.
- Тесты: новый `backend/tests/test_routing.py` — каждое правило классификации и приоритет,
  fallback-цепочка и `allowed_models`, `allowed_models=None`, `prepare_chat` с вложениями
  (`attachment_ids` и вложения чата), лог/поля маршрутизации, выключенный роутинг,
  `Message.model` ассистента; расширен `test_chat.py::test_auto_routing_picks_cheap_or_strong`.

### Документация

- `docs/05-roadmap/ideas.md` 1.6 — частично (11a, 1.101.0), каскад и UI «Авто» — 11b;
  `docs/analysis/optimization-layers.md` §3.2 — отметка о 11a;
  `docs/07-operations/operations.md` — `SYNCHRO_ROUTING_LONG_CHARS` и правила;
  `docs/03-architecture/architecture.md` — `services/routing.py`;
  `docs/05-roadmap/roadmap.md` — состояние 1.101.0.

## [1.100.0] - 2026-12-18

### Добавлено

- **Plan/Act — режим «Сначала план» (этап 9):** новое поле
  `conversations.plan_mode` (bool, default false), миграция
  `0088_conversation_plan_mode`; `ConversationRead`/`ConversationUpdate` и
  `PATCH /conversations/{id}` как у `research_mode`; сервер сам режим не выключает.
- При `plan_mode=true` в системный контекст (`prepare_chat` и `_rebuild_chat_context`
  через `_append_thread_tail`) добавляется `PLAN_MODE_HEADER`/`PLAN_MODE_INSTRUCTION`
  («только чтением», пошаговый план, `update_plan`, остановиться до утверждения); в plan
  mode `update_plan` предлагается модели в любом чате.
- Жёсткий гейт в общем `_execute_tool_call` (до подтверждений и политики allow/ask/deny,
  поэтому работает и в обычном стриме, и в durable-очереди): разрешены только read-only
  скиллы из `PLAN_MODE_READ_ONLY_SKILLS` + `update_plan`; изменяющие вызовы
  (`doc_edit`, `spreadsheet_edit`, `create_task`, `create_note`, `doc_generate`,
  `run_python`, `generate_image` и др.) возвращают ошибку «Режим планирования: действие
  «X» доступно после утверждения плана. Составь план через update_plan и дождись
  утверждения», пишутся в `tool_runs`/журнал/SSE как `status="error"`, не создают
  `PendingTool`, не роняют ход и не дают побочных эффектов.
- Frontend: `PlanModeToggle` в `ChatSettingsModal` рядом с «Исследователем»; в
  `PlanPanel` кнопка «Утвердить план и выполнить» и подпись «До утверждения доступно
  только чтение» (скрыты в read-only split view); хук `usePlanApproval` делает
  `PATCH {plan_mode: false}` и только затем отправляет обычным send-путём сообщение
  «План утверждён — выполняй»; ошибка PATCH показывается, сообщение не отправляется.
  Типы `Conversation.plan_mode`, i18n RU/EN, план в read-only split view без кнопки.
- Тесты: `backend/tests/test_plan_mode.py` — PATCH/чтение флага, инструкция в контексте,
  `update_plan` в plan mode, read-only вызовы и блокировка изменяющих без побочных
  эффектов и `pending_tool`, обычный confirm-путь после `plan_mode=false`, гейт в стриме и
  durable-очереди; `PlanPanel.test.tsx`, `ChatSettingsModal.test.tsx` — видимость кнопки,
  PATCH + отправка, ошибка PATCH, тумблер.

### Документация

- `docs/06-contracts/agent-execution-core-design.md` — раздел «Plan/Act (этап 9,
  1.100.0)» и строка в таблице требований; `docs/03-architecture/api-contract.md` —
  `plan_mode` в `Conversation`/PATCH и описание гейта; `docs/03-architecture/architecture.md`
  — Plan/Act; `docs/03-architecture/design-system.md` — тумблер/кнопка;
  `docs/analysis/agent-mechanisms.md` 4.3/5.13/6/7/8 — Plan/Act реализован;
  `docs/05-roadmap/roadmap.md` — состояние 1.100.0.

## [1.99.0] - 2026-12-18

### Исправлено

- **Единая цепочка окна контекста модели (этап 8):** `core/config.py` —
  `resolve_configured_context_window`, `configured_context_window_for_model`,
  `profile_context_window_for_model`; приоритет профиль → глобальный конфиг (точное имя →
  префикс) → models.dev → `default_context_window`; явное значение, совпадающее с дефолтом,
  больше не уходит в models.dev (убрана проверка `limit == default_context_window`), а
  неположительные/невалидные окна игнорируются и передают ход следующему источнику.
- `services/context_window.py`: единый асинхронный резолвер
  `resolve_conversation_context_limit` / `resolve_context_limit`; индикатор
  `/conversations/{id}/context` и авто-сжатие используют один и тот же `limit_tokens`;
  процент не делит на ноль при нулевом/отрицательном окне.
- `services/models_catalog.py`: успешный пустой ответ каталога тоже кешируется; жёсткий
  таймаут `asyncio.wait_for` поверх HTTP-таймаута; при сбое обновления отдаётся устаревший
  кеш, негативный кеш 60 с предотвращает сетевой шторм.
- `services/context_compaction.py`: окно меньше `context_buffer_min_tokens` сжимает только
  непустой контекст (нулевой `used_tokens` не считается переполнением), `limit <= 0` — без
  сжатия и без деления на ноль.
- Тесты расширены: `test_context_resolver.py`, `test_context_window.py`,
  `test_context_compaction.py`, `test_models_catalog.py` — приоритеты профиля/глобального
  конфига/models.dev/32768, смена и снятие окна в профиле (discovery), недоступный каталог
  и неизвестная модель, кеш/негативный кеш/таймаут, согласованность индикатора и
  `should_compact`, малые/нулевые окна.

### Документация

- `docs/analysis/context-management.md` §6/§7 — этап 8 закрыт в 1.99.0 (цепочка
  источников, где используется, тесты); `docs/03-architecture/architecture.md` — единый
  резолвер окна; `docs/05-roadmap/roadmap.md` — состояние 1.99.0.

## [1.98.0] - 2026-12-18

### Добавлено

- **Итеративные правки таблиц как версии файла (7c, 3.5.1 T4):** `spreadsheet_edit` с
  `source` без `filename` или с тем же именем создаёт новую версию того же логического
  `.xlsx` через `workspace.create_file_version`: та же группа `file_group_id`,
  `version = source.version + 1`, `replaces_id = source.id`, тот же `path`/`name`/папка;
  старые строки, байты, вложения и сообщения не меняются (`_drop_previous_generated` и
  снимок в ветке версии не вызываются). Новый файл прикрепляется вложением к чату, в
  фоне запускаются извлечение/индексация; `spreadsheet_read`/`spreadsheet_edit` по имени
  видят актуальную версию (`_chat_files`/`_find_chat_file`), цикл «прочитать → изменить →
  снова прочитать» работает. `source` с другим `filename` — «сохранить как» (новый файл
  `v1` в своей группе), без `source` — новая книга `v1`.
- Payload `spreadsheet_edit` дополнен `version`, `file_group_id`, `replaces_id`,
  `source_version_id`; summary содержит `vN` (`… (v2, листов: …)`). Ошибки лимитов/
  валидации возвращаются `SkillError` без новой строки и вложения; квоты считают байты
  всех версий, а число логических файлов — по актуальным; списки/поиск/материалы видят
  только актуальную версию.
- `backend/app/services/workspace.py`: `create_file_version` (всегда новая версия, без
  дедупликации по хешу) и общий `_persist_file_version` с `replace_file_version` (HTTP 7.6
  без изменения поведения); `backend/app/skills/catalog.yaml` — описание
  `spreadsheet_edit` (версии, «сохранить как», итеративный цикл).
- Тесты: новый `backend/tests/test_spreadsheet_versions.py` — v1→v2→v3 и метаданные,
  неизменность старых вложений/сообщений/байтов и скачивание старых версий, «сохранить
  как» и создание без источника, лимиты без новой строки, чужой/отсутствующий источник в
  проектном и проектном без проекта чатах, индексация и поиск/список только по актуальной
  версии.

### Документация

- `docs/06-contracts/step-3.5.1-tables-design.md` §4.2/§6/§8/§9 — T4 реализован в 1.98.0,
  версии и payload; `docs/03-architecture/architecture.md` — `create_file_version` и
  индексация версии; `docs/04-agents/skills-internals.md`, `docs/04-agents/presets-and-team.md`,
  `docs/06-contracts/step-2.7-design.md` §6.1 — статус 7b/7c; `docs/05-roadmap/ideas.md`
  7.14/7.6 и `docs/05-roadmap/roadmap.md` — состояние 1.98.0; `docs/analysis/agent-skills.md`
  — таблицы T1–T4 закрыты.

## [1.97.0] - 2026-12-18

### Добавлено

- **Версии файлов проекта — UI (7.6b):** `WorkspaceFile` дополнен опциональными
  `version`/`file_group_id`/`replaces_id`, добавлен тип `WorkspaceFileVersion`;
  `workspaceApi.replaceFile(projectId, fileId, file)` (multipart `POST …/replace`) и
  `workspaceApi.fileVersions(projectId, fileId)` (`GET …/versions`).
- `useWorkspaceFiles`: `upload` возвращает результат с файлом ответа, добавлен
  `replaceFile` (API + reload, признак «не изменился», ошибка в `actionError`/
  `lastWriteError`); общий хук `useWorkspaceFileActions` и компоненты
  `WorkspaceFileVersionActions`/`WorkspaceFileVersionsDialog` переиспользуются в
  `ProjectFilesManager` и `ChatFilesPanel` (проектный режим).
- В строке файла: кнопка «Заменить» (иконка + aria-label, скрытый `input[type=file]`,
  компактный `ConfirmDialog` о сохранении текущей версии в истории) и «Версии» (диалог
  истории: `vN`, размер, дата, бейдж «текущая», скачивание любой версии через
  `workspaceApi.download` + `triggerBlobDownload`, закрытие по Esc/крестику/фону,
  `role=dialog`/aria); бейдж `vN` показывается при `version > 1`.
- Уведомления `role=status`: новая версия «Сохранено как новая версия (vN)» (версия из
  ответа), тот же хеш — «Файл не изменился»; после обычной загрузки — «Сохранено как „…“»
  при суффиксе и «Этот файл уже есть» при дубле (сверка с текущим списком). Ошибки — через
  `role=alert`/`actionError`. В чате без проекта (вложения) версии не показываются.
- i18n RU/EN для всех новых кнопок, диалога, подтверждения и уведомлений; новые иконки
  `ReplaceIcon`/`HistoryIcon`.
- Тесты: `ProjectFilesManager.test.tsx` (подтверждение замены и уведомление о новой версии
  `vN`, отмена без вызова API, «Файл не изменился», ошибка API, суффикс и дубль загрузки),
  новый `WorkspaceFileVersionsDialog.test.tsx` (список, «текущая», скачивание нужной
  версии, закрытие, ошибка загрузки), `WorkspaceFileRow.test.tsx` (бейдж версии),
  `ChatFilesPanel.test.tsx` (замена и история в проектном режиме).

### Документация

- `docs/05-roadmap/ideas.md` 7.6 — «сделано (1.97.0): бэкенд 1.96.0, UI 1.97.0»;
  `docs/06-contracts/step-2.7-design.md` §8 — статус UI (без изменения §6.1);
  `docs/03-architecture/design-system.md` — бейдж версии, диалог и уведомления;
  `docs/05-roadmap/roadmap.md` — состояние 1.97.0.

## [1.96.0] - 2026-12-18

### Добавлено

- **Версии файлов проекта (7.6a, бэкенд):** миграция `0087_workspace_file_versions` —
  `workspace_files.version` (default 1), `file_group_id` (существующим строкам = `id`),
  `replaces_id` (FK на `workspace_files.id`, `ON DELETE SET NULL`); уникальный индекс
  `(project_id, path, version)` вместо `(project_id, path)` и индекс
  `(project_id, file_group_id)`.
- `services/workspace.py`: обычная загрузка (проект и чат) при совпадении актуального
  `path`+`sha256` возвращает существующий файл (дубль не тратит квоту), при занятом имени
  и другом хеше создаёт суффикс `имя (2).ext` (далее `(3)`…, до расширения, с учётом
  занятых путей/папок и длины); `409` остаётся для гонки и конфликта с папкой. Новые файлы
  получают `version=1`, `file_group_id=id`, `replaces_id=None`.
- Явная замена `replace_file_version`: только `POST /projects/{id}/files/{file_id}/replace`
  (multipart `file`) — новая версия `version+1`, `replaces_id` = текущей, тот же
  `file_group_id`/`path`/`name`; тот же хеш возвращает текущую строку `200` без новой
  версии; после создания в фоне запускается `auto_extract` (новый текст/фрагменты); лимиты
  размера → `413`. Авто-замены по имени нет.
- `GET /projects/{id}/files/{file_id}/versions` → `{items: [{id, version, size_bytes,
  sha256, mime, created_at, is_current}], total}` (новее первыми, работает для любого `id`
  группы, чужой проект/файл → `404`). `WorkspaceFileRead` и ответы получили `version`,
  `file_group_id`, `replaces_id`; `WorkspaceFileVersionList`/`WorkspaceFileVersionRead`.
- Актуальные версии: хелпер `current_version_condition()`; списки файлов, материалы,
  обзор/материалы, поиск и индексация документов (`doc_search`, `doc_retrieval`,
  `reindex_documents`), git-зеркало, инструкции, файлы чата, навыки и миграция чата в
  проект видят только макс. `version` группы. Старые доступны по своему `id` для
  скачивания/просмотра текста/таблицы и `/versions`; старые вложения/сообщения работают.
- Удаление `DELETE /projects/{id}/files/{file_id}` (любой id группы) удаляет всю группу:
  строки, файлы на диске, вложения и чанки. Квоты: `used_bytes` считает все версии на
  диске, лимит числа файлов — по актуальным; одинаковый хеш место не тратит.
- Экспорт/импорт переносит `version`/`file_group_id`/`replaces_id`; старые архивы читаются
  с дефолтами (`version=1`, `file_group_id=id`).
- Тесты: новый `backend/tests/test_workspace_versions.py` (создание v1, дедуп по хешу,
  суффиксы `(2)`/`(3)` и занятые папки, чат-загрузка, явная замена и сохранение старой
  версии/вложения, `200` при том же хеше, `/versions`, `413`/лимиты, `404` для чужих,
  удаление группы с диском/вложениями/чанками, материалы и поиск только по актуальной
  версии, миграция `0087` вверх/вниз), обновлён `test_workspace.py` (повторная загрузка
  того же файла больше не `409`).

### Документация

- `docs/06-contracts/step-2.7-design.md` §4/§6/§6.1: решения по версиям зафиксированы как
  реализованные (бэкенд 1.96.0; UI — 7b), новые эндпоинты и поля; обновлены
  `docs/03-architecture/api-contract.md`, `docs/03-architecture/architecture.md`,
  `docs/05-roadmap/ideas.md` (7.6), `docs/05-roadmap/roadmap.md`.

## [1.95.0] - 2026-12-18

### Добавлено

- **Таблицы T3: превью значений формул (лёгкий вычислитель, «≈»).** Новый модуль
  `backend/app/services/sheet_formulas.py` — собственный ограниченный вычислитель без
  `eval`/exec, сети, макросов и новых зависимостей (библиотека `formulas` не добавляется):
  числа, строки, булевы, ссылки `A1` и диапазоны в пределах листа, `+ - * / ^`, скобки,
  сравнения `= <> > < >= <=`, функции `SUM/AVERAGE/COUNT/COUNTA/MIN/MAX/IF/ROUND`
  (ленивый `IF`), разделители `,`/`;`; текст в `SUM`/`AVERAGE` игнорируется, пустая ячейка
  в арифметике = 0; межлистовые ссылки/неподдерживаемые функции/синтаксис/деление на 0/
  циклы/лимиты дают `computed_value: null` без падения разбора.
- `spreadsheet.py` и `schemas/sheet.py`: `_parse_worksheet` считает формулы по всему листу
  (≤2000 формул, глубина/ссылки ≤50, ≤50 000 шагов на лист) и добавляет в формульные ячейки
  `computed_value` и `computed_status` (`ok|unsupported|error`, `value` остаётся `null`,
  `formula` — текст); `SheetCellRead` получил поля со значениями по умолчанию; ответ
  `spreadsheet_read` (и контекст модели) содержит приблизительные значения.
- Frontend: `SheetCell` — опциональные `computed_value`/`computed_status`; `SheetViewer`
  показывает рядом с формулой `≈ <значение>` (пастельный акцент, title/aria-label «≈
  приблизительное значение; точное считает Excel») и title «значение не рассчитано» для
  `unsupported/error`; i18n RU/EN `attach.sheetFormulaApprox`/`attach.sheetFormulaUnknown`.
- Тесты `backend/tests/test_sheet_formulas.py` (арифметика/сравнения/строки/булевы, ссылки,
  диапазоны, все функции, `;`/`,`, ленивый `IF`, пустые/текстовые ячейки, деление на 0,
  циклы, неподдерживаемые функции, межлистовые ссылки, лимиты формул/глубины/шагов),
  расширены `tests/test_spreadsheet.py` (parse и `spreadsheet_read` с computed-полями,
  CSV не затронут) и `SheetViewer.test.tsx`.

### Документация

- `docs/06-contracts/step-3.5.1-tables-design.md` §5 — T3 «реализовано в 1.95.0», решение
  о собственном вычислителе и лимиты, T4 — следующий; `docs/03-architecture/architecture.md`,
  `docs/03-architecture/design-system.md`, `docs/05-roadmap/roadmap.md` — состояние 1.95.0.

## [1.94.0] - 2026-12-18

### Добавлено

- **RAG шаг 5.5c: переход к цитируемым строкам во вьювере.** `AttachmentViewerDialog` при
  переданном `initialLines` автоматически открывает вкладку «Текст» для документов с
  вкладкой (вызывает `onRequestText` как при ручном открытии), для `preview.kind === 'none'`
  подсвечивает основной текст, для картинок игнорирует диапазон; при смене файла/закрытии
  вкладка и подсветка сбрасываются.
- `TextSheet`: при наличии `highlight` текст разбивается на строки с `data-line` (1-based),
  номерами строк и `data-cited="true"`/`aria-current="true"` + пастельным янтарным фоном для
  диапазона (с зажимом по границам); первая подсвеченная строка прокручивается
  `scrollIntoView({block:'center'})` (с безопасной проверкой метода). Без `highlight`
  сохраняется прежний `<pre>`.
- Длинные документы: при `hasMore`/`onLoadMore` и цитируемом диапазоне дальше загруженной
  страницы автоматически догружаются следующие страницы (не более 5 попыток), затем
  выполняется подсветка/прокрутка; если строки так и не дошли — показывается загруженное без
  ошибки. Добавлены i18n-строки RU/EN `attach.viewerCitedLines` и бейдж в текстовой вкладке.
- Тесты `AttachmentViewerDialog.test.tsx`: открытие вкладки «Текст», подсветка диапазона,
  `scrollIntoView`, отсутствие подсветки вне диапазона, отсутствие `initialLines`, режим
  `preview.kind === 'none'`, картинки, сброс при смене файла, автодогрузка и лимит попыток.

### Документация

- `docs/analysis/optimization-layers.md` §3.1 — шаг 5.5c отмечен, RAG-этап 5.5 закрыт
  (pgvector-индекс — позже); `docs/03-architecture/design-system.md` — подсветка цитируемых
  строк; `docs/05-roadmap/roadmap.md` — состояние 1.94.0.

## [1.93.0] - 2026-12-18

### Добавлено

- **RAG шаг 5.5b: кликабельные цитаты «файл, строки N–M» в ответах чата.** `Markdown.tsx`:
  `FileMention.onOpen(range?)`, `remarkFileMentions` распознаёт сразу за именем файла
  диапазон строк (`строки 12–18`, `строка 7`, `стр.`, `lines 12-18`, `line 12`; дефис/тире/
  минус) и делает фрагмент ссылкой `synchro-file://<encoded name>?from=…&to=…` с исходным
  текстом; рендер разбирает имя/`from`/`to`, вызывает `onOpen({start,end})` (для одной строки
  `start == end`), неизвестное имя выводит обычным текстом (`span`), а не внешней ссылкой;
  inline-code упоминания и обычные имена работают как раньше.
- `MessageBubble.tsx` / `MessageList.tsx`: пропсы `workspaceFiles`, `onOpenWorkspaceFile`,
  `onViewAttachment(attachment, range?)`; `fileMentions` объединяет файлы проекта и вложения
  чата без дублей имён (файл проекта приоритетнее при совпадении); диапазон передаётся в
  выбранный обработчик.
- `ChatPage.tsx`: для проектного чата список файлов проекта загружается через
  `useWorkspaceFiles` (пустой project id не делает запросов, обновление после reload/стрима),
  клик по цитате файла проекта открывает `WorkspaceFilePreviewer` со списком файлов, клик по
  цитате вложения — `AttachmentViewer`; `initialLines` прокинут через
  `AttachmentViewer`/`WorkspaceFilePreviewer` → `FilePreviewController` →
  `AttachmentViewerDialog` (переход к строкам — 5.5c).
- Тесты: `Markdown.test.tsx` (диапазоны и одиночная строка, имя без строк, неизвестное имя
  не `<a>`, inline-code), `MessageBubble.test.tsx` (проектный файл с диапазоном,
  вложение с диапазоном), `AttachmentViewer.test.tsx`, `FilePreviewController.test.tsx`,
  `WorkspaceFilePreviewer.test.tsx` (проброс `initialLines`).

### Документация

- `docs/analysis/optimization-layers.md` §3.1 — шаг 5.5b отмечен, переход к строкам — 5.5c;
  `docs/03-architecture/design-system.md` — цитаты файлов/строк как ссылки-кнопки;
  `docs/05-roadmap/roadmap.md` — состояние 1.93.0.

## [1.92.0] - 2026-12-18

### Добавлено

- **RAG шаг 5.5a: авто-подстановка релевантных фрагментов документов в контекст чата и
  правило цитирования.** Настройки `Settings`: `doc_retrieval_enabled` (default `True`),
  `doc_retrieval_max_fragments` (default 4, 1..10), `doc_retrieval_max_chars` (default 4000,
  500..20000); проброшены в `docker-compose.yml` и примеры `.env`.
- Сервис `backend/app/services/doc_retrieval.py::build_documents_retrieval_context`:
  для проектного чата доступны файлы пользователя в проекте, для чата без проекта — только
  файлы, привязанные к нему через `ConversationAttachment` (владелец — пользователь чата);
  вызов `search_chunks(..., settings=settings)` (гибрид/лексика), фильтр `score > 0`, лимиты
  числа фрагментов и суммарных символов с обрезкой длинного текста, удаление служебного
  префикса `chat-<id>/` в путях; возвращается системный блок «Найдено в ваших документах…» с
  путём, строками, текстом и правилом цитировать файл/строки; при ошибке логируется warning
  без текстов/ключей и возвращается `None`.
- Блок встроен в `services/chat.py::prepare_chat` после вложений и правил (для обычных и
  ветвящихся чатов); user-запись загружается один раз. Ошибки retrieval не ломают ответ,
  при выключенном флаге/коротком запросе/нет файлов или совпадений блок не добавляется.
- Тесты `backend/tests/test_doc_retrieval.py`: проектный чат (`prepare_chat` с блоком,
  путём, строками, текстом и правилом; чужой проект не попадает), чат без проекта (только
  свои вложения), выключенный флаг/короткий запрос/нет файлов/совпадений, лимиты фрагментов
  и символов, ошибка `search_chunks` не ломает `prepare_chat`, ветка получает блок, настройки
  и диапазоны.

### Документация

- `docs/analysis/optimization-layers.md` §3.1 — шаг 5.5a отмечен, кликабельные ссылки — 5.5b;
  `docs/03-architecture/architecture.md`, `docs/05-roadmap/roadmap.md`,
  `docs/07-operations/operations.md` (`SYNCHRO_DOC_RETRIEVAL_*`) — состояние 1.92.0.

## [1.91.0] - 2026-12-18

### Добавлено

- **RAG шаг 5.4c: гибридный поиск (лексика + вектор) и авто-эмбеддинги после индексации.**
  `services/doc_search.py::search_chunks(..., settings=None)`: при `settings is None` поведение
  прежнее (лексика); при настроенных эмбеддингах и фрагментах текущей модели получает
  `embed_query`, считает косинусное сходство на Python по кандидатам ≤5000 (валидные векторы
  нужной длины/модели, битые/чужие пропускаются), объединяет с лексикой по `chunk.id`,
  нормализует лексический score и считает `0.5 * lexical_norm + 0.5 * max(0, cosine)` с
  порогом `cosine ≥ 0.2`; сортировка по score, лексике, `file_id`, `chunk_no`; при
  `EmbeddingError`/выключенных эмбеддингах — warning без текстов/ключей и чистый лексический
  результат. Скилл `search_documents` передаёт `settings`, описание в `catalog.yaml`
  обновлено (скиллов по-прежнему 100).
- Авто-эмбеддинги: `services/doc_embeddings.py::schedule_file_embedding` (если эмбеддинги
  готовы, запускает `embed_file_chunks` фоновой задачей в отдельной сессии; сильные ссылки
  на задачи, ошибки логируются и глотаются; при выключенных эмбеддингах — `False`),
  `wait_for_scheduled_embeddings`, `cancel_scheduled_embeddings`; вызов после успешной
  переиндексации (>0 фрагментов) в `workspace_extract._process_extraction`, `edit_file` и
  `sandbox_export` (перезапись); отмена при shutdown в `main.py`, ожидание — в тестовой
  фикстуре `app`.
- Тесты: `tests/test_doc_search.py` (семантический поиск без общих слов, гибридный рейтинг,
  `file_ids`/чужой пользователь, чужая модель/битая размерность, fallback при ошибке и
  выключенных эмбеддингах, передача настроек скиллом); `tests/test_doc_embeddings.py`
  (авто-эмбеддинги после `auto_extract`/`edit_file`/`sandbox_export`, повторная переиндексация,
  ошибка провайдера не ломает извлечение, `schedule_file_embedding` вкл/выкл).

### Документация

- `docs/analysis/optimization-layers.md` §3.1 — шаг 5.4c отмечен, pgvector-индекс — позже,
  дальше 5.5; `docs/03-architecture/architecture.md`, `docs/05-roadmap/roadmap.md`,
  `docs/07-operations/operations.md` (авто-эмбеддинги + CLI бэкфилл) — состояние 1.91.0.

## [1.90.0] - 2026-12-18

### Добавлено

- **RAG шаг 5.4b: хранение векторов фрагментов и бэкфилл эмбеддингов.** Модель `DocChunk`
  и миграция `0086_doc_chunk_embeddings` (`down_revision = "0085_doc_chunks"`) добавляют
  nullable-колонки `embedding` (JSON-список float, работает в SQLite и PostgreSQL),
  `embedding_model` (String(120)), `embedded_at` (DateTime(timezone=True)); downgrade удаляет
  колонки, одна голова Alembic.
- Сервис `backend/app/services/doc_embeddings.py`: `EmbedResult` (`chunks_found`, `embedded`,
  `failed`, `batches`, `errors`), `embed_pending_chunks` (принимает `Database` и
  `AsyncSession`; выбирает фрагменты без вектора или с устаревшей моделью, фильтры
  `file_ids`/`user_id`, стабильный порядок, `limit`; батчи по `embeddings_batch_size`,
  коммит после каждого батча; при `EmbeddingError` логирует безопасно, добавляет сообщение в
  `errors` и останавливает проход; повторный запуск идемпотентен, смена модели пересчитывает)
  и `embed_file_chunks`.
- CLI `backend/app/embed_documents.py`: `python -m app.embed_documents [--limit N]` и
  тестируемая `embed_documents(db, settings, limit=None)`; печатает
  `found=... embedded=... failed=... batches=...`, при ненастроенных эмбеддингах выводит
  понятное сообщение и завершается успешно.
- Тесты `backend/tests/test_doc_embeddings.py`: миграция 0086 вверх/вниз, батчи/векторы/
  модель/время, идемпотентность и смена модели, `limit`, фильтры и `AsyncSession`, ошибка
  провайдера на втором батче с сохранением первого, `embed_file_chunks`, CLI.

### Документация

- `docs/analysis/optimization-layers.md` §3.1 — шаг 5.4b отмечен, дальше 5.4c/5.5;
  `docs/03-architecture/architecture.md`, `docs/05-roadmap/roadmap.md`,
  `docs/07-operations/operations.md` (команда бэкфилла эмбеддингов) — состояние 1.90.0.

## [1.89.0] - 2026-12-18

### Добавлено

- **RAG шаг 5.4a: клиент эмбеддингов (OpenAI-compatible) и настройки.** В `Settings`
  (`backend/app/core/config.py`) добавлены `embeddings_model` (пусто — выключено),
  `embeddings_base_url` (фоллбэк на `ai_base_url`), `embeddings_api_key` (фоллбэк на ключ AI,
  пустой ключ допустим), `embeddings_dimensions=1536`, `embeddings_timeout_seconds=30.0`,
  `embeddings_batch_size=32` (1..128), `embeddings_max_texts=256`; переменные
  `SYNCHRO_EMBEDDINGS_*` проброшены в `docker-compose.yml` и примеры `.env`.
- Сервис `backend/app/services/embeddings.py`: `EmbeddingError`, `embeddings_ready`,
  `embed_texts` и `embed_query`. Шлёт `POST {base_url}/embeddings` с `{model, input}` через
  `httpx` с таймаутом, режет длинные тексты до 8000 символов, обрабатывает батчи, разбирает
  `data[].embedding` в порядке `index`, проверяет число/размерность/конечность векторов; при
  отсутствии настроек — `EmbeddingError("эмбеддинги не настроены")`, ошибки HTTP/таймаута/
  битого JSON/пустого ответа — короткие безопасные сообщения без ключа, текстов и тела ответа.
- Тесты `backend/tests/test_embeddings.py` (без сети, `httpx.MockTransport`): настройки и
  env, готовность/ошибка настроек, payload/порядок/батчи/обрезка, ключ и заголовок
  `Authorization`, ошибки ответа и таймаута.

### Документация

- `docs/03-architecture/architecture.md` — клиент эмбеддингов 5.4a;
  `docs/analysis/optimization-layers.md` §3.1 — 5.4a отмечен, дальше 5.4b/5.4c;
  `docs/07-operations/operations.md` — переменные `SYNCHRO_EMBEDDINGS_*`;
  `docs/05-roadmap/roadmap.md` — состояние 1.89.0.

## [1.88.0] - 2026-12-18

### Добавлено

- **RAG шаг 5.3: фоновая индексация генерируемых файлов и бэкфилл существующих
  документов.** `services/workspace_extract.py::schedule_file_extraction(session, settings,
  user_id, project_id, file_id) -> bool`: проверяет, что файл извлекаемый и ещё не `ready`,
  и запускает `auto_extract` фоновой задачей с отдельной сессией из bind/фабрики (сильные
  ссылки на задачи, ошибки логируются и не ломают создание файла), затем снимает задачи при
  остановке приложения.
- Хук подключён в `_store_generated_attachment` (все генераторы: `doc_generate`, `doc_edit`,
  `spreadsheet_edit`, диаграммы, `render_svg`, `webapp_generate`, `generate_image` и др.) и в
  `sandbox_export` (новая выгрузка — фоновая экстракция; перезапись готового текста —
  немедленная переиндексация). Сгенерированные DOCX/XLSX/PDF/MD/HTML становятся `ready` и
  находятся через `search_documents`; замена файла с тем же именем (`_drop_previous_generated`)
  удаляет старые фрагменты, новая версия индексируется заново.
- CLI `backend/app/reindex_documents.py`: `python -m app.reindex_documents [--limit N]` и
  тестируемая `backfill_documents(db, settings, limit=None)` — обходит `WorkspaceFile` всех
  пользователей: `pending`/`failed` извлекает через `auto_extract` и переиндексирует,
  `ready` переиндексирует, `unsupported`/неизвлекаемые/`extracting` пропускает; лимит
  ограничивает число обработанных за проход, ошибка одного файла не прерывает проход,
  счётчики логируются, повторный запуск идемпотентен.
- Тесты: `backend/tests/test_doc_backfill.py` (хук и фоновые задачи, индексация и поиск
  сгенерированных DOCX/XLSX, `doc_edit`/`spreadsheet_edit`, замена файла, `sandbox_export`,
  бэкфилл `pending`/`failed`/`ready`/пропуски/идемпотентность/лимит/другие пользователи/
  ошибки).

### Документация

- `docs/analysis/optimization-layers.md` §3.1 — шаг 5.3 отмечен, дальше 5.4/5.5;
  `docs/03-architecture/architecture.md`, `docs/05-roadmap/roadmap.md`,
  `docs/07-operations/operations.md` — состояние и команда бэкфилла 1.88.0.

## [1.87.0] - 2026-12-17

### Добавлено

- **RAG шаг 5.2: лексический поиск по фрагментам + скилл `search_documents`.** Сервис
  `backend/app/services/doc_search.py`: разбор Unicode-слов запроса (регистр не важен,
  кириллица поддерживается), поиск только по своим `doc_chunks` (`user_id`), опциональный
  фильтр `file_ids`; PostgreSQL — FTS `to_tsvector('simple', ...)`/`ts_rank` с
  параметризованными терминами, SQLite/фоллбэк — регистронезависимый поиск по словам и
  ранжирование по числу совпадений со стабильным порядком `(file_id, chunk_no)`.
  Результаты содержат `file_id`, `path`, `name`, `start_line`, `end_line`, `text`
  (≤800 символов с многоточием), `score`, `chunk_no`; суммарный текст ≤6000 символов.
- Скилл `search_documents` (`danger: safe`, всегда в чате): `query` (1..500), `file`
  (подстрока имени/пути), `scope` (`current` — файлы текущего чата/проекта, по умолчанию;
  `all` — все свои файлы), `limit` (1..10, default 5); payload `query`, `terms`, `scope`,
  `items [{path, name, start_line, end_line, text, score}]`, `total`; summary «Найдено
  фрагментов: N»; при отсутствии совпадений — пустой список.

### Документация

- `docs/analysis/optimization-layers.md` §3.1 — шаг 5.2 отмечен, дальше 5.3/5.4;
  `architecture.md`, `roadmap.md` — состояние 1.87.0; счётчики каталога 99 → 100.

## [1.86.0] - 2026-12-17

### Добавлено

- **RAG шаг 5.1: фрагменты документов `doc_chunks`.** Модель `DocChunk` (`user_id`,
  `file_id` с `ON DELETE CASCADE`, `chunk_no`, `text`, `start_line`/`end_line`, `created_at`,
  уникальный индекс `(file_id, chunk_no)`) и миграция `0085_doc_chunks` (up/down, одна
  голова).
- Сервис `backend/app/services/doc_chunks.py`: `split_into_chunks` (~1500 символов,
  перекрытие ~200, лимит 2000 фрагментов на файл; резка по строкам/границам слов,
  жёсткий разрез длинной строки, 1-based номера строк, детерминированно) и
  `reindex_file_chunks` в отдельной сессии (удаляет старые фрагменты, строит новые из
  обезличенного текста с fallback на сырой извлечённый; ошибка индексации логируется и не
  ломает извлечение/сохранение).
- Хуки актуальности: переиндексация после извлечения в `workspace_extract`
  (включая reconcile и неуспешное/пустое извлечение — старые фрагменты очищаются) и после
  `edit_file`; явная очистка фрагментов в `workspace.delete_file` (+ FK cascade).

### Документация

- `docs/analysis/optimization-layers.md` §3.1 — шаг 5.1 отмечен реализованным, дальше
  5.2+; `architecture.md`, `roadmap.md` — фактическое состояние 1.86.0.

## [1.85.0] - 2026-12-17

### Изменено

- **Режим «Исследователь» 2.0 (задача 4.3).** Обновлена серверная инструкция
  `RESEARCH_INSTRUCTION` (добавляется только при `research_mode=true`): 2–4 разные
  поисковые формулировки; сбор источников через скилл `research` (основной запрос + до 3
  доп.) и/или несколько `web_search`; чтение ключевых и первичных источников через
  `fetch_url` с дочитыванием длинных страниц по `offset`/`next_offset`; опора на факты из
  источников с датой/автором; сравнение источников и явные расхождения/неподтверждённое;
  запрет выдумывать факты и ссылки; честный ответ, если поиск не настроен или ничего не
  найдено; итоговый отчёт на языке диалога фиксированной структуры (краткий вывод, разбор
  по подвопросам со ссылками, расхождения и что не подтверждено, нумерованный список
  источников-URL).
- Лимиты раундов не менялись: `research_max_tool_rounds=12`; в контракте зафиксированы
  фактические `max_tool_rounds=8` и `research_max_tool_rounds=12`.
- Подсказка тумблера «Исследователь» обновлена (RU/EN): несколько запросов, чтение
  страниц, сравнение источников и отчёт со ссылками.

### Документация

- Контракт `step-2.2.3-research-mode-design.md` — статус «реализовано (1.85.0)»,
  инструкция и структура отчёта 4.3, фактические лимиты; `ideas.md` 1.2 — сделано,
  `agent-skills.md` §8 — пробел №3 закрыт, `roadmap.md` — фактическое состояние 1.85.0.

## [1.84.0] - 2026-12-17

### Добавлено

- **Скилл `research` (задача 4.2).** `danger: safe`, всегда предлагается при настроенном
  веб-поиске (`settings.web_search_ready`) рядом с `web_search`: выполняет основной
  запрос и до 3 дополнительных формулировок, дедуплицирует нормализованные `http(s)`-
  источники (≤12), параллельно загружает читаемый текст первых `max_sources` страниц
  (1–5, по умолчанию 3; ≤2500 символов с каждой, суммарно ≤12000, общий таймаут ~30 с) и
  возвращает `queries`, `sources [{title, url, snippet, fetched, excerpt, truncated,
  error}]`, `pages_fetched`, `total_chars`. Ошибка отдельной страницы не ломает результат;
  приватные/локальные адреса не загружаются; при ненастроенном поиске — понятная ошибка.
- Сервис `backend/app/services/research.py` — чистая логика без БД (поиск/загрузка через
  переданные функции), нормализация URL (схема/хост в нижнем регистре, без `#fragment` и
  завершающего `/`), лимиты запросов/источников/символов и таймаута.

### Документация

- Контракт `step-2.2.3-research-mode-design.md` обновлён разделом о скилле `research`
  (1.84.0); статус — «реализовано»; доводка инструкции режима «Исследователь» — 4.3.

## [1.83.0] - 2026-12-17

### Добавлено

- **Читаемый `fetch_url` (задача 4.1).** Для HTML-страниц (`text/html`,
  `application/xhtml+xml`) возвращается заголовок `<title>` и основной текст без
  `<script>`, `<style>`, `<noscript>`, `<template>`, `<svg>`, навигации и подвала; при
  наличии `<article>`/`<main>` с содержательным текстом берётся он. Пробелы и пустые
  строки схлопываются; для JSON/XML/plain текст остаётся сырым.
- Кодировки ответа определяются из `Content-Type`, затем `<meta charset>`/`http-equiv`
  и XML-декларации, иначе UTF-8 с заменой; поддержаны UTF-8, windows-1251, koi8-r и
  другие кодеки стандартной библиотеки.
- Пагинация: `max_chars` 500–20000 (по умолчанию 6000) и `offset`; ответ скилла содержит
  `url` (итоговый после редиректов), `title`, `content_type`, `content`, `offset`,
  `truncated`, `next_offset`; длинный документ дочитывается по `next_offset`.
- Лимит ответа увеличен до ~3 МБ; SSRF-защита (только http/https, публичные IP, без
  credentials, редиректы ≤3, таймаут 15 с) и отказ для бинарных типов сохранены.

### Изменено

- `lxml==6.1.3` закреплён явной зависимостью бэкенда: на нём держится читаемое
  извлечение HTML в `fetch_url` (раньше ставился только транзитивно вместе с python-docx).

### Безопасность

- `fetch_url` по-прежнему отклоняет приватные/локальные адреса, `file:`/`ftp:`, URL с
  логином/паролем, редиректы на приватные адреса, слишком большие ответы и бинарные
  content-type; сеть в тестах не используется (MockTransport/чистые функции).

## [1.82.0] - 2026-12-17

### Добавлено

- **Чтение документов `doc_read` (2.2.1).** `danger: safe`, всегда доступен в чате:
  для DOCX возвращает абзацы с 0-based индексами, стилями и `start`/`limit`, таблицы с
  координатами ячеек, `sha256` и флаг обрезки; для PDF — список страниц с числом
  символов или текст выбранной страницы. Таблицы `.xlsx` получают подсказку
  использовать `spreadsheet_read`/`spreadsheet_edit`.
- **Правка документов `doc_edit` (2.2.1).** `danger: confirm`: правит **копию**
  существующего DOCX/PDF и сохраняет новый файл вложением в чат (исходник не меняется).
  DOCX: `replace_text` (абзацы, таблицы, колонтитулы, в т.ч. через несколько runs,
  `expected_count`), `set_paragraph`, `insert_paragraph`/`append_paragraph` с безопасными
  стилями, `delete_paragraph`, `set_table_cell`. PDF: только страницы —
  `delete_pages`, `rotate_pages`, `reorder_pages`, `merge_pdf`; попытка заменить текст в
  PDF даёт понятную ошибку с подсказкой править DOCX или пересоздать через
  `doc_generate`.
- Разбор и правка документов идут в отдельном подпроцессе с таймаутом и rlimits, без
  сети; `.docm`/`.dotm`/`.doc`/`.odt`/`.rtf`, ZIP-бомбы и `vbaProject.bin`, а также
  зашифрованные PDF отклоняются с понятными ошибками.

### Безопасность

- `doc_read`/`doc_edit` работают только с файлами текущего чата/проекта; макросы/VBA не
  создаются и не исполняются; правка применяется к копии в памяти — при ошибке любой
  операции ничего не сохраняется; лимиты размеров/абзацев/таблиц/страниц/операций.
- Контракт `step-2.2.1-doc-generate-design.md` расширен разделами `doc_read`/`doc_edit`
  (решения, лимиты, ограничения python-docx/pypdf, делегирование XLSX).

## [1.81.0] - 2026-12-17

### Добавлено

- **Вьювер таблиц (3.5.1 T1).** Серверный `GET .../sheet` для вложений чата и файлов
  проекта отдаёт JSON со структурой XLSX/CSV: листы, адреса A1, значения, формулы
  текстом, объединения, примечания, ширину колонок, стили (жирный/курсив/выравнивание/
  формат числа) и флаг обрезки. Новый компонент `SheetViewer` (вкладки листов, закреплённая
  шапка A1, объединённые ячейки, формулы, tooltip примечаний, уведомление об обрезке)
  встроен в просмотр вложений и файлов проекта; при ошибке `/sheet` для XLSX/CSV остаётся
  прежний клиентский просмотр, ODS/XLS не затронуты.
- **Скиллы таблиц (3.5.1 T2).** `spreadsheet_read` (`danger: safe`) читает лист/диапазон
  XLSX/CSV по A1 (до 2000 ячеек, `sha256` файла); `spreadsheet_edit` (`danger: confirm`)
  создаёт новый `.xlsx` или правит копию существующего операциями `set_cell`,
  `set_formula`, `merge_cells`, `set_style`, `add_sheet`, `rename_sheet`,
  `set_column_width` (1–50 операций), результат — новое вложение чата, исходник не
  меняется. Оба скилла всегда доступны в чате, в каталоге — `trust: platform`,
  `review_status: reviewed`.
- Разбор и правка таблиц идут в отдельном подпроцессе с таймаутом и rlimits, без сети;
  ZIP-бомбы и `vbaProject.bin` отклоняются, макросы не создаются/не исполняются,
  внешние ссылки не вычисляются и отбрасываются при правке; лимиты размеров, листов,
  строк/колонок/ячеек и операций возвращают понятные ошибки (`422`/`413`).

### Безопасность

- `/sheet` и скиллы работают только со своими вложениями/файлами (чужие — `404`), с
  rate limit документов; ячейки рендерятся React без вставки HTML; `.xlsm`/`.xlsb`
  отклоняются («макросы не поддерживаем»).
- Контракт `step-3.5.1-tables-design.md` фиксирует T1–T2 и решения (JSON API, лимиты,
  семантика нового файла); T3 (превью `formulas`) и T4 (версии 7.6) — следующие этапы.

## [Unreleased]

### Документация

- Добавлен контракт «Рабочее пространство проекта» (`docs/06-contracts/project-workspace-design.md`):
  четыре раздела (обзор/план/материалы/команда), план задач проекта, материалы с версиями,
  команда и первая версия оркестрации на агентном ядре; макет и таблица требований.
  Версия не повышается: изменены только документы.

### Тесты

- `test_sandbox_import.py`: расширен набор разрешённых dot-файлов (`.zshrc`, `.profile`,
  `.gitconfig`) и добавлен отказ для `.psd`. Версия не повышается: поведение не изменено.

### Документация

- В единый план переноса работы добавлена графическая последовательность четырёх кейсов
  и всех 20 шагов. Отмечены первый полезный результат и необязательный шаг внешнего хранилища.
  Версия не повышается: изменены только документы.
- Подробно описаны четыре кейса владельца: ведение проекта Synchro, управление VDS,
  календари/напоминания и безопасная обработка почты. Описания кейсов, задания
  разработчику и приёмка собраны в одном плане. Уточнено отключение правил у
  почтового провайдера после отзыва доступа.
  Версия не повышается: изменены только документы.
- Подготовлено предложение по переносу повседневной работы владельца в Synchro:
  последовательные задания разработчику и пошаговая пользовательская приёмка
  для GitHub/документации, графического плана, внешних хранилищ, VDS, календаря
  и тестовой почты. План не замораживает контракты и не запускает реализацию.
  Версия не повышается: поведение продукта не изменено.

## [1.80.0] - 2026-12-04

### Изменено

- Рабочее пространство проекта использует ширину окна. Из обзора убраны дубли карты
  ролей и технических разрешений; задачи открываются по нажатию, номер задачи больше
  не называется этапом. Видны принятые результаты, готовые задачи и препятствия.
- План: поиск, фильтры, сохраняемый приоритет, перестановка задач и вид зависимостей
  с независимыми ветками. Фактическое исполнение остаётся последовательным.
- Материалы организованы по задачам: исходные документы и результаты, привязка без
  перемещения файлов, библиотека документов с поиском по полному пути. Код и настройки
  остаются в файловом менеджере.
- Команда: сохраняемые названия ролей, ответственность, подчинённость и выбранные
  важные возможности с понятными описаниями. Убрана вымышленная передача по порядку
  ролей. Разрешения действий перенесены в раскрываемые настройки команды.
- Обсуждения проекта отделены от рабочих диалогов задач; карточка задачи ведёт в
  связанный диалог после запуска.

### Исправлено

- Проверяются принадлежность и циклы зависимостей; используемую предпосылку нельзя
  удалить. При редактировании сохраняются роли связанных материалов.
- Добавлена миграция `0084_workspace_team_priority`: приоритет задач и описание
  структуры команды; она не выдаёт агентам новых прав.

## [1.79.1] - 2026-12-04

### Исправлено (по ревью А3)

- Отмена активного запуска не дублирует событие `run_cancelled` (его пишет только
  `cancel_work_item_run`) и фиксирует `run.cancel_requested_at`; узкое окно «отмена во время
  финальной записи запуска» закрыто повторной проверкой статуса элемента очереди после
  `finish_run`.
- Заголовок контракта `project-workspace-design.md` приведён к статусу (без «черновик»).

## [1.79.0] - 2026-12-04

### Добавлено

- **Локальный стенд и идемпотентный сид тестового проекта (поставка А4).**
  `python -m app.seed_workspace` создаёт проект «Переработка документации Synchro» с
  предложенным планом (8 шагов) и владельцем; повторный запуск не дублирует задачи и не
  перезаписывает правки. `scripts/local_stand.ps1` поднимает API на SQLite с mock-провайдером
  (флаги журнала/очереди/рабочего пространства включены), служебные файлы — в `_scratch/`.
  Инструкция — в контракте §9.1. Сквозной прогон на стенде (вход → запуск задачи →
  «Проверка» → приёмка → перезагрузка) пройден без платных вызовов модели.

### Тесты

- `test_project_workspace.py`: сид идемпотентен — повтор не дублирует план, владелец есть в
  `project_members`.

### Исправлено (по ревью А3)

- **Отмена действительно останавливает исполнение.** `run_role_chain` принимает `should_stop`
  и проверяет его между ролями; отменённый запуск задачи завершается на границе роли, задача
  возвращается в «Готово к работе» с меткой «отменено», очередь — `cancelled`. Раньше отмена
  лишь помечала строку, а цепочка доигрывала и переводила задачу в «Проверку».

## [1.78.0] - 2026-12-04

### Добавлено

- **Исполнение поручений командой (поставка А3, флаг `project_workspace_enabled`).** Кнопка
  «Запустить» ставит задачу проекта в **единственный** durable-исполнитель
  (`agent_message_queue.kind="work_item"` + `work_item_id`, миграция `0083`): запускается
  цепочка «исполнитель → независимый проверяющий» в отдельном чате задачи, результат и
  замечания сохраняются в истории, задача переходит в «Проверка». Владелец принимает результат
  или возвращает на доработку. Остановка — «Остановить»/`POST .../cancel`; повторный запуск
  идемпотентен, пока запуск активен; перед цепочкой проверяется квота; второй писатель в тот
  же материал (`role=output`) отклоняется. Формат ответа агента задан в промпте поручения
  (результат → что изменилось → следующий шаг → нужно ли решение).

### Тесты

- `test_project_workspace.py`: запуск требует агента-исполнителя; цепочка переводит задачу в
  «Проверка», владелец принимает; идемпотентность активного запуска; конфликт по материалу.
- Фронтенд: тесты кнопок «Запустить»/«Остановить» и перехода в «Проверка».

### Исправлено (по ревью А2)

- **Редактирование задачи может очищать поля** (цель, ожидаемый результат, ответственный,
  проверяющий) — `exclude_unset` отличает «не прислано» от явного `null`.
- **Материалы задачи меняются через PATCH** (список заменяется целиком).
- **Классификация материалов доступна:** `PATCH /projects/{id}/materials/{file_id}`
  (`source|working|result|archive`) — иначе «Черновики/Результаты/Архив» были недостижимы.
- Владелец заводится в `project_members` при чтении команды; фильтр владельца во входящих
  приведён к общему. Тесты: очистка полей, замена материалов, смена `material_kind`,
  404 на чужую задачу/контекст.

## [1.77.0] - 2026-12-04

### Добавлено

- **Рабочее пространство проекта (поставка А2, флаг `project_workspace_enabled`, по умолчанию
  выключен).** Четыре раздела страницы проекта: «Обзор» (состояние вычисляется из задач и
  запусков, рукописной сводки нет), «План» (рабочие задачи `project_work_items` со статусами
  `proposed → ready → in_progress → review → accepted` и ортогональными метками
  `waiting_user/blocked/error/cancelled`; карточка с целью, проверяемым результатом,
  ответственным, проверяющим, материалами, зависимостями и историей), «Материалы»
  (исходники/черновики/результаты/архив, оглавление, связи материал↔задача, версии),
  «Команда» (карточки ИИ-ролей из каталога и владельца; приглашение людей — позже). Принятие
  результата — только явным действием владельца; предложения из чата сохраняются во входящих
  и не меняют утверждённый план автоматически. API `/projects/{id}/workspace|work-items|team|
  materials|inbox`, миграция `0082`. Контракт —
  `docs/06-contracts/project-workspace-design.md`.

### Тесты

- `test_project_workspace.py`: разделы, переходы статусов, принятие/возврат, обзор, команда,
  материалы и связи, входящие, изоляция владельца, сохранение после перезагрузки.
- Фронтенд: компонентные тесты разделов (обзор/план/материалы/команда) и `ProjectPage`.

## [1.76.0] - 2026-12-03

### Исправлено

- **`sandbox_export`: снова можно создавать частые dot-файлы и `.env*`** (`.bashrc`,
  `.zshrc`, `.profile`, `.gitignore`, `.gitconfig`, `.env.local` и подобные) — fail-closed
  для бинарных и неизвестных расширений при этом не ослаблен (по ревью 1.75.0).

### Документация

- `docs/05-roadmap/roadmap.md`: замороженная сводка фактического состояния обновлена с
  `1.51.9` на `1.76.0` — добавлено агентное ядро Э1–Э7 и автоматизации.

### Тесты

- `test_sandbox_import.py`: `.bashrc`, `.env.local`, `Makefile` создаются; `.xlsm`/неизвестное
  расширение — отклоняются.

## [1.75.0] - 2026-12-03

### Изменено

- **`sandbox_export`: fail-closed по формату назначения (по ревью 1.74.0).** Новый файл
  создаётся только под известным текстовым расширением (белый список: `.md`, `.txt`, `.py`,
  `.json`, `.yaml`, `.csv`, `.html`, `.sh` и др.); расширение, которого нет в списке,
  отклоняется (раньше чёрный список не покрывал `.xlsm`, `.docm`, `.psd` и подобные).
  Чёрный список бинарных расширений расширен. Существующий файл по-прежнему проверяется по
  содержимому (UTF-8) и требует `overwrite: true`.

### Тесты

- `test_sandbox_import.py`: отказ для `.xlsm` и неизвестного расширения, приём `.md`.

## [1.74.0] - 2026-12-03

### Исправлено

- **`sandbox_export` больше не портит документы.** Запись текста под бинарным или
  документным расширением (`.docx`, `.pdf`, `.xlsx`, изображения, архивы и др.) запрещена —
  и для нового файла, и для существующего; существующий бинарный файл никогда не
  перезаписывается текстом; существующий текстовый файл заменяется только с
  `overwrite: true` (по умолчанию результат сохраняется под новым именем). Раньше экспорт
  мог записать обычный текст поверх `report.docx`, оставив расширение Word, и документ
  становился нечитаемым.

### Тесты

- `test_sandbox_import.py`: отказ от `.docx`/`.pdf`, защита существующего текстового файла
  (нужен `overwrite`) и защита бинарного файла (.txt с бинарными байтами).

## [1.73.0] - 2026-12-03

### Исправлено (по ревью 1.72.0)

- Регрессионный тест повторного включения сделан детерминированным: просроченное время
  берётся от исходного срабатывания (сдвиг на секунду назад), а не от «сейчас», поэтому
  ключ идемпотентности гарантированно отличается (раньше тест падал примерно в 1 случае
  из 20 на границе секунды).
- Доступность автоматизаций кэшируется на сессию для обоих исходов: при включённой функции
  переключение чатов больше не повторяет пробный запрос.

### Тесты

- `AutomationsLauncher.test.tsx`: кнопка, открытие панели, скрытие при `404` без повторных
  запросов, кэш доступности между чатами.

### Документация

- Счётчик продуктовых скилов в `docs/analysis/agent-skills.md` приведён к 94.

## [1.72.0] - 2026-12-03

### Добавлено

- **Интерфейс автоматизаций (этап Э7).** Кнопка «Поручения» в шапке чата открывает панель:
  список отложенных и повторяющихся поручений с переключением вкл/выкл и удалением и форма
  создания (название, текст, дата-время, повтор с интервалом). Локальное время переводится
  в UTC перед отправкой; при выключенной функции (`404`) панель и кнопка мягко скрываются
  без лишних запросов. Локализация RU/EN.

### Исправлено (по ревью 1.71.0)

- Повторное включение сработавшего поручения без нового `run_at` получает новое время
  запуска: иначе ключ идемпотентности (`auto-<id>-<epoch>`) совпадал с уже исполненным
  элементом очереди, и ход молча не создавался.

### Тесты

- `AutomationsPanel.test.tsx`: список, создание, переключение, удаление, скрытие при `404`.
- `test_automations.py`: повторное включение сдвигает `next_run_at` и запускает новый ход.

## [1.71.0] - 2026-12-03

### Добавлено

- **Автоматизации по времени (этап Э7).** `scheduled_prompts` (миграция `0081`): отложенные
  и повторяющиеся поручения в чате. Фоновый планировщик кладёт наступившее поручение в
  durable-очередь как обычный ход (`Idempotency-Key = auto-<id>-<epoch>`), поэтому оно
  исполняется даже без открытого браузера; одноразовые отключаются после запуска,
  повторяющиеся сдвигают `next_run_at`. API `/automations` (создать/список/изменить/удалить,
  owner-scoped), флаги `automation_enabled` (по умолчанию выключен, требует очереди);
  скилы секретаря `schedule_prompt`/`list_automations`/`cancel_automation`.

### Тесты

- `test_automations.py`: CRUD, owner-scoping, срабатывание и отключение одноразового,
  повтор и сдвиг `next_run_at`, `enabled` требует очереди, скил создаёт запись.

## [1.70.0] - 2026-12-03

### Исправлено (по ревью 1.69.0)

- `BranchCard` не «молчит», если принятый durable-ход ветки так и не получил запуск в
  отведённое окно — показывается причина (раньше тихо прекращался опрос только в watch-фазе).
- В записи 1.69.0 уточнено, что правки идут по ревью 1.67.0 и 1.68.0.

### Тесты

- `BranchCard.test.tsx`: у принятого хода без запуска показывается ошибка.
- `test_sandbox_import.py`: отказ `sandbox_export` в чате без проекта проверяет, что файл
  нигде не записан.

## [1.69.0] - 2026-12-03

### Исправлено (по ревью 1.67.0 и 1.68.0)

- Уточнён список кодовых ролей в описании `sandbox_import` (`developer`, `architect`,
  `tester`).
- **`sandbox_export` больше не трогает чат без проекта** (общий скрытый проект «Вложения»
  разделяется между чатами — иначе ломалась изоляция и появлялись сиротские файлы);
  при обновлении файла сбрасывается старая ошибка извлечения.
- `BranchCard` показывает причину, если durable-ветка не завершилась за отведённое время,
  вместо молчаливой остановки опроса.

### Тесты

- `test_sandbox_import.py`: покрыты пропуск `.keep`-маркера папки и слишком большого файла,
  а также отказ `sandbox_export` в чате без проекта.

## [1.68.0] - 2026-12-03

### Добавлено

- **Гидратация песочница → проект (этап Э5.1).** Скил `sandbox_export` записывает файл из
  рабочей папки песочницы обратно в проект: создаёт новый файл или обновляет существующий
  по тому же пути (`target` позволяет задать путь проекта). Только из песочницы в проект,
  с подтверждением и лимитом на размер; доступен кодовым ролям вместе с `sandbox_import`.
  Вместе они закрывают цикл «загрузить проект → прогнать тесты/правки → закрепить результат».

### Тесты

- `test_sandbox_import.py`: экспорт обновляет существующий файл проекта и создаёт новый.

## [1.67.0] - 2026-12-03

### Добавлено

- **Гидратация проект → песочница (этап Э5.1).** Скил `sandbox_import` копирует текстовые
  файлы текущего проекта чата в рабочую папку песочницы, чтобы прогнать тесты, сборку и
  `run_python` против реальных исходников. Только чтение из проекта; бинарные и слишком
  большие файлы пропускаются с отчётом; песочница по-прежнему применяет свои квоты. Доступен
  кодовым ролям (`developer`, `architect`, `tester`) вместе с `run_python`/`write_file`/`read_file`.

### Тесты

- `test_sandbox_import.py`: текстовые файлы копируются, бинарный пропускается, чат без
  проекта получает понятную ошибку.

### Исправлено (по ревью 1.66.0)

- **Ошибка durable-ветки теперь видна:** `BranchCard` рисует `sendState.error` и не
  затирает его при перечитывании ветки.
- **Идемпотентность учитывает ветку:** тот же `Idempotency-Key` в другой ветке того же
  чата — конфликт, а не повторное использование.
- Убран несуществующий эндпоинт `branchesApi.cancelTurn` на фронте; опрос ветки ограничен
  по времени, чтобы зависший запуск не опрашивался вечно.
- Тест-фикс предсуществующего дата-флейка `test_agenda_today` (событие ставится в середину
  сегодняшнего дня, а не «сейчас + 1 час», которое уходило на завтра ближе к концу суток UTC).

## [1.66.0] - 2026-12-03

### Добавлено

- **Ветка через durable-очередь (этап Э3).** `POST /branches/{id}/turns` принимает сообщение
  ветки (с вложениями) и исполняет его в контексте ветки независимо от браузера;
  исполнитель ведёт `ConversationBranch.run_status` (`running` → `done`/`failed`), поэтому
  индикатор в других вкладках честный. Клиент `BranchCard` при включённой очереди
  отправляет через `turns`, следит за `partial_text` и перечитывает ветку; при выключенном
  флаге или `404/422/405` — прежний interactive-стрим.

### Исправлено (по ревью 1.65.0)

- Отмена запуска на подтверждении закрывает запись журнала через общий путь
  (`mark_call_from_pending`) и не отзывает уже `executing`-действие.
- Убран молча игнорируемый `attachment_ids` из конструктора `ChatRequest` в очереди
  (привязка идёт явным аргументом `prepare_chat`).

### Тесты

- `test_branches.py`: durable-ход ветки доходит до `done` и оставляет ответ в ветке.
- `test_agent_runs.py`: отмена ожидающего запуска закрывает вызов с причиной, `executing`
  не отзывается.
- `BranchCard.test.tsx`: durable-путь, откат на legacy при `404`, отсутствие запроса при
  выключенном флаге.
- `useChatStream.test.ts`: другой набор вложений при повторе даёт новый ключ.

## [1.65.0] - 2026-12-03

### Добавлено

- **Вложения и «Флоу» через durable-очередь (этап Э3).** `POST /conversations/{id}/turns`
  принимает `attachment_ids` и чаты в режиме «Флоу»: очередь привязывает к сообщению
  ровно переданные вложения (или все свободные, если список пуст, как в интерактивном
  пути) и после ответа запускает по-чатовые задачи — скользящую память, сжатие «Флоу» в
  заметки и авто-название чата, поэтому ответ достраивается даже без браузера.
- **Клиент отправляет вложения в durable-путь** и разрешает «Флоу» в очереди; ключ
  идемпотентности учитывает набор вложений, чтобы повтор с другими файлами был новой
  задачей.

### Изменено

- Починен порядок `CHANGELOG.md`: блок `1.57.0` стоял выше `1.64.x` и дублировался пустым
  заголовком; возвращён на своё место.

### Тесты

- `test_agent_queue.py`: вложения привязываются к сообщению очереди; «Флоу» исполняется
  через durable-очередь.
- `useChatStream.test.ts`: `attachment_ids` уходят в durable-запрос.

### Исправлено (по ревью 1.64.0)

- **Отмена запуска, стоящего на подтверждении,** отклоняет связанное pending-действие,
  закрывает запись журнала с причиной и завершает запуск как `cancelled` — чат больше не
  зависает. Уже `executing`-действие не отзывается (отмена тогда — no-op), чтобы не
  затирать побочный эффект.
- **Меньше лишних запросов:** `stop()` вызывает `cancelTurn` только когда `run_id`
  неизвестен (обычно достаточно `cancelRun`).
- Тесты отмены: терминальный запуск — no-op (`cancelled=false`), чужой запуск — `404`,
  ожидающий — отклоняет pending, закрывает вызов и освобождает очередь.

## [1.64.1] - 2026-12-03

### Исправлено

- **Продолжение после подтверждения сохраняет ветку.** Очередь исполняет элемент в его ветке
  (`prepare_chat`/`_stream_reply_impl` получают `branch`), а продолжение наследует
  `branch_id` подтверждённого запуска — оставшиеся шаги не теряют контекст ветки.
- **Служебное сообщение продолжения скрыто** в ленте (`[система] …`), чтобы инструкция
  возобновления не выглядела как сообщение пользователя.

### Тесты

- `test_agent_resume.py`: продолжение наследует `branch_id`.

## [1.64.0] - 2026-12-03

### Добавлено

- **Отмена запуска на сервере (этап Э3).** `POST /agent-runs/{id}/cancel` — owner-scoped:
  ставит `cancel_requested_at` и переводит связанный элемент очереди в `cancelled`; клиент
  вызывает его из `stop()`, в том числе для запуска, восстановленного без локального
  состояния.
- **Ключ отправки переживает потерянный ответ.** `Idempotency-Key` сохраняется в
  localStorage до запроса и переиспользуется при повторе/перезагрузке, поэтому повтор не
  создаёт вторую задачу; ключ очищается, когда задача принята.

### Тесты

- `test_agent_runs.py`: отмена запуска переводит его элемент очереди в `cancelled`.
- `useChatStream.test.ts`: потерянный ответ → повтор с тем же ключом не создаёт вторую
  задачу; `stop()` восстановленного запуска зовёт серверную отмену.

## [1.63.1] - 2026-12-03

### Исправлено (по ревью 1.63.0)

- **`edit_file` не обрезает аргументы.** Удаление строки (пустой `replace`) и сохранение
  пробелов/отступов работают; `expected_sha256` теперь можно взять из `read_lines`/`list_files`
  (sha добавлен в ответ); добавлен лимит размера файла.
- **Атомарный учёт расхода.** `finish_run` фиксирует `usage_recorded` условным `UPDATE … WHERE
  usage_recorded=false`; два параллельных финишёра не удвоят начисление.
- **Терминальный SSE-поток** дочитывает сохранённые события перед закрытием — узкая гонка
  потери события устранена.

## [1.63.0] - 2026-12-03

### Добавлено

- **Точная правка файла (этап Э5.2).** Скил `edit_file`: замена одной уникальной строки в
  текстовом файле чата/проекта; необязательный `expected_sha256` из предыдущего чтения
  отклоняет правку, если файл изменился извне (конфликт не затирается молча); бинарные файлы
  отклоняются. Изменение сразу видно `read_lines`/`search_files`. Требует подтверждения.
- **Обнаружение активного запуска (этап Э3).** `GET /conversations/{id}/active-run` отдаёт
  текущий запуск/элемент очереди чата; второе устройство/браузер находит активную задачу без
  локального состояния.

### Тесты

- `test_file_search.py`: правка меняет содержимое и `sha256`, устаревший `expected_sha256`
  отклоняется, `find` должен быть уникальным, бинарный файл отклоняется.
- `test_skills.py`: каталог 89 ключей, `edit_file` — `confirm`.

### Исправлено (независимое ревью исполнения)

- **Неизвестный исход не повторяется.** Восстановление очереди больше не ставит в `queued`
  задачу, чей запуск/вызов помечен `unknown`; такой элемент переводится в `unknown`.
- **Ожидание подтверждения блокирует следующую задачу.** `claim_next` не берёт элементы
  чата, где есть активный запуск (`running`/`awaiting_confirmation`/`awaiting_input`).
- **Полный догон событий.** Replay и drain SSE идут страницами до конца, а не одной
  страницей из 1000.
- **Итоговые данные запуска в очереди.** Фоновый исполнитель сохраняет
  `assistant_message_id` и фактические токены/стоимость запуска.
- **Атомарность расхода.** Флаг «учтено» и начисление выполняются одной транзакцией в
  `finish_run`; сбой между ними не теряет расход и не даёт двойного начисления.
- **Требования и статусы:** в контракт добавлена единая таблица требований Э1–Э7.

### Тесты

- `test_execution_review.py`: четыре воспроизведения ревью + атомарность расхода.

## [1.62.0] - 2026-12-03

### Добавлено

- **Субагенты в журнале и потоке событий (этап Э7, частично).** Запуск субагента создаёт
  `AgentRun` (`kind=subagent`) со своим потоком событий (`role`), а `meta`-событие отдаёт
  `run_id`. Родитель и второй клиент видят ход и результат субагента через
  `GET /agent-runs/{id}` и `/events` без ручного опроса; ветка по-прежнему хранит
  сообщения и `run_status`.

### Тесты

- `test_agent_runs.py`: запуск субагента журналируется (`kind=subagent`, статус `done`,
  события `role`, привязка к ветке).

## [1.61.0] - 2026-12-03

### Добавлено

- **Обнаружение инструкций проекта (этап Э6.3).** Файлы `AGENTS.md`/`CLAUDE.md` из проекта
  подмешиваются в контекст вместе с полем «Правила проекта», с меткой области (папки);
  вложенные области работают, бюджет — общий с правилами проекта.
- **Единый хвост сборки запроса (этап Э6.1).** История инструментов, план, режим
  исследования, платформенные подсказки и оверлеи пользовательских скилов собираются одним
  помощником для обычного запроса и повтора после сжатия — логика больше не расходится.

### Тесты

- `test_project_instructions.py`: `AGENTS.md` в корне и в папке, отсутствие без правил,
  бюджет.
- Регрессия сборки контекста: `test_context_compaction.py`, `test_context_window.py`,
  `test_chat.py`.

### Исправлено

- **Продолжение после подтверждения теперь срабатывает.** Ход останавливается на
  подтверждении: запуск остаётся `awaiting_confirmation`, очередь-элемент завершается, а
  после approve создаётся продолжение (сквозной тест реального стрима с confirm-скилом).
  Ранее цикл продолжался и помечал запуск завершённым.
- **Политика:** `critical` остаётся запрещённым даже при проектном `allow`; область правила
  больше не совпадает по неполному префиксу (`src` не открывает `src_backup`).
- **SSE запусков** больше не держит сессию запроса на всё время стрима.

## [1.60.0] - 2026-12-03

### Добавлено

- **Единое рабочее пространство: поиск и чтение (этап Э5.2).** Новые инструменты
  `find_files` (поиск по glob-шаблону), `search_files` (поиск по содержимому извлечённого
  текста с номерами строк и контекстом) и `read_lines` (диапазон строк). Доступны в любом
  чате в пределах своих файлов чата/проекта.
- **Дедупликация инструментов (этап Э6.2).** Один ToolSpec на ключ: инструмент роли,
  который также «всегда доступен», больше не дублируется в запросе к провайдеру.

### Безопасность

- **Локальная песочница: защита от symlink (этап Э5).** Чтение и запись проверяют realpath
  и отказывают, если путь уходит за пределы рабочей папки (контейнерный раннер уже
  проверял; теперь и локальный фолбэк).

### Тесты

- `test_file_search.py`: glob, поиск по содержимому с номером строки, диапазон строк,
  отсутствующий файл, изоляция по пользователю, отказ symlink-выходу.
- `test_chat_skills.py`: у разрешённых инструментов нет дублей ключей.

## [1.59.0] - 2026-12-03

### Добавлено

- **Единая политика разрешений (этап Э4.1).** Сервер до действия решает allow/ask/deny:
  проектные разрешения (инструмент + область-префикс) переопределяют каталог; иначе
  `safe` → allow, `confirm` → ask, `critical` → deny; глобальный `auto_approve_skills`
  сохраняется. Модельный `confirm: true` согласием не является.
- **Проектные разрешения с отзывом (этап Э4.2, backend).** Таблица
  `project_tool_permissions` (миграция `0080`) и `GET/PUT/DELETE
  /projects/{id}/permissions`; отзыв сохраняет запись в аудите и исключает её из решения.
- **Продолжение после подтверждения (этап Э4.3).** Подтверждённый инструмент закрывает
  ожидающий запуск и при включённой очереди ставит продолжение, чтобы агент доделал
  оставшиеся шаги; отказ переводит запуск в `failed`.

### Тесты

- `test_agent_permissions.py`: приоритет каталога, проектные allow/deny, область-префикс,
  самый специфичный паттерн, `confirm:true` не обходит запрет, отзыв, auto-approve, API.
- `test_agent_resume.py`: подтверждение → продолжение, отказ → `failed`.

## [1.58.0] - 2026-12-03

### Добавлено

- **Частичный ответ и единый учёт расхода (этап Э2.2).** Журнал сохраняет черновик ответа
  на границах раундов (не каждый токен) и до отдачи клиенту; при завершении черновик
  очищается. Начисление токенов и стоимости идемпотентно по запуску (`usage_recorded`) —
  повторное исполнение не удваивает расход. Миграция `0078_agent_run_checkpoints`.
- **Очередь: попытки и защита.** Claim увеличивает `attempts`; зависший элемент после
  исчерпания попыток переводится в `failed`. Ошибка подготовки запроса помечает элемент
  `failed`, а не оставляет навсегда в `claimed`. Ключ идемпотентности привязан к чату
  (повтор в другом чате — `409`), длина заголовка ограничена; многопроцессный запуск с
  включённой очередью отклоняется на старте.
- **Состояние запуска и события (этап Э3.1).** Таблица `agent_events` с монотонным `seq`;
  `GET /agent-runs/{id}`, `GET /agent-runs/{id}/events?after=`, SSE
  `GET /agent-runs/{id}/stream` с `Last-Event-ID`. Сначала отдаются сохранённые события,
  затем живые; потерянное клиент догоняет по `seq`, база — источник истины. Миграция
  `0079_agent_events`.

### Тесты

- `test_agent_journal.py`: + черновик ответа при обрыве и очистка при завершении, единичное
  начисление расхода.
- `test_agent_queue.py`: + попытки растут при claim; ключ идемпотентности привязан к чату.
- `test_agent_runs.py`: состояние запуска, порядок событий и досрочная отдача, доступ только
  владельцу, SSE с отдачей сохранённых событий.

## [1.57.0] - 2026-12-03

### Добавлено

- **Сохраняемая очередь хода (этап Э2.1, флаг `agent_message_queue_enabled`, по умолчанию
  выключен; требует журнала).** `POST /conversations/{id}/turns` принимает сообщение и
  сразу возвращает `queue_item_id`; фоновый исполнитель в отдельной сессии БД выполняет
  ход независимо от HTTP-соединения. Повторный запрос с тем же `Idempotency-Key` не создаёт
  вторую задачу; claim — compare-and-set, поэтому две задачи не исполняются дважды.
- **Управление очередью:** `GET /conversations/{id}/turns` (список), `POST
  /conversations/{id}/turns/{item_id}/cancel` (durable-отмена). Восстановление после
  рестарта: зависшие `claimed`/`running` возвращаются в очередь или переводятся в `failed`
  после исчерпания попыток.
- **Миграция `0077_agent_message_queue`:** аддитивная таблица `agent_message_queue`.

### Ограничения

- Вложения через очередь пока не передаются (`422`), чтобы не терять их молча; флоу-чаты
  очередью не пользуются.

### Исправлено

- **Журнал закрывает вызов после подтверждения.** Approve/reject действия из `pending_tools`
  обновляет строку `agent_tool_calls` (`ok`/`error`/`rejected`), поэтому история больше не
  показывает вечное «ожидает решения». Текст ошибки запуска различает сбой провайдера и
  потерянный результат; журнал пропускается, если нет независимой сессии.
- **PostgreSQL-набор включает журнальные и очередь-тесты** (`test_agent_journal.py`,
  `test_agent_queue.py`), проверки двойной записи, порядка «намерение → результат» и
  перехода запуска в `unknown` при обрыве стрима.

### Тесты

- `test_agent_queue.py`: идемпотентный приём, эксклюзивный claim, исполнение и сохранение
  ответа, отмена до запуска, возврат в очередь зависшего claim.
- `test_agent_journal.py`: + закрытие вызова при отказе, ровно одна строка на вызов,
  `unknown` при досрочном закрытии стрима.

## [1.56.0] - 2026-12-03

### Добавлено

- **Журнал исполнения агента (этап Э1, флаг `agent_journal_enabled`, по умолчанию
  выключен).** Сервер сохраняет запуск, шаги модели и каждый вызов инструмента с
  аргументами, результатом, ошибкой и состоянием; крупные результаты хранятся отдельно и
  читаются диапазонами. Намерение пишется до побочного действия, результат — после;
  прерванный при рестарте вызов помечается `unknown` и не повторяется автоматически.
- **Структурированная история в контекст модели.** При включённом журнале следующий ход
  получает реальные вызовы и результаты этого треда (с фильтром ветки), а не краткую
  выдержку из `tool_runs`; прежний блок остаётся запасным.
- **Миграция `0076_agent_execution_journal`:** аддитивные таблицы `agent_runs`,
  `agent_steps`, `agent_tool_calls`, `agent_tool_results`.
- **PostgreSQL-проверки (инфраструктурный этап Э0).** Тестовая БД задаётся
  `SYNCHRO_TEST_DATABASE_URL`; защита `assert_test_database` принимает только имя `*_test`
  и только при `SYNCHRO_ENVIRONMENT=test` (иначе отказ, без fallback на продуктовую БД).
  Добавлены маркер `postgres`, миграционный round-trip `test_migrations_postgres.py`,
  dev-override `docker-compose.test.yml` и advisory-job в CI. Локальный прогон на
  PostgreSQL 16: `86 passed`.

### Тесты

- `test_agent_journal.py`: запись запуска/шага/вызова, отсутствие записи при выключенном
  флаге, изоляция истории по ветке, `unknown` при рестарте, крупный результат по ссылке,
  история в контексте.
- `test_migrations.py`: подъём и откат миграции `0076`.

### Совместимость

- Старые чаты, `tool_runs` и `pending_tools` не меняются; без флага поведение прежнее.

## [1.55.0] - 2026-12-03

### Добавлено

- **Выбор судьбы файлов при ручном переносе в проект.** Диалог «В проект» в настройках
  чата спрашивает, что сделать с вложениями, если в проекте уже есть файлы: положить в
  корень, сохранить отдельной папкой чата или разложить по файлам (папка для каждого).
  Массовое «Добавить чаты» предлагает корень или отдельную папку; пофайловая раскладка
  доступна при переносе одного чата.
- **API:** `PATCH /conversations/{id}` принимает необязательные `chat_files`
  (`root`/`chat_folder`/`sort`) и `chat_file_map`; без них действует прежнее поведение
  `root`. Сервер проверяет стратегию, полноту карты и существование папок — иначе `422`
  без изменений.
- **`GET /conversations/{id}/move-preview`** сообщает, какие файлы чата реально перенесутся
  и есть ли файлы в проекте. Диалог не спрашивает зря: у чата из другого проекта список
  пуст, его файлы остаются на месте.
- **Служебный проект «Вложения» нельзя выбрать целью** ни через `PATCH`, ни через
  `move-preview` — ответ `422`.

### Тесты

- Диалоги: вопрос только при конфликте, выбранная стратегия, пофайловая карта,
  недоступность раскладки для нескольких чатов.
- API: `chat_files` в PATCH и отказ на неизвестную стратегию.

## [1.54.0] - 2026-12-03

### Добавлено

- **Вложения при переносе чата в непустой проект.** Если в проекте уже есть файлы или
  папки, а в чате есть вложения, агент не переносит молча: задаёт один вопрос и предлагает
  разложить по папкам проекта (со схемой), положить в корень или сохранить отдельной
  папкой чата. До ответа ничего не перемещается.
- **Стратегии `files` у `move_chat_to_project`:** `auto` (по умолчанию), `root`,
  `chat_folder`, `sort` с `mapping` (файл → папка проекта). Сервер проверяет стратегию,
  полноту схемы, промежуточные папки, коллизии «файл против папки» и длину пути до
  изменения; имя папки чата не конфликтует с существующей папкой или корневым файлом;
  служебный проект «Вложения» как цель отклоняется.
- **Инструкции агента:** при конфликте вложений сначала спросить, затем переносить; в
  вопросе есть вариант «предложить свой».

### Изменено

- Ручной перенос в веб-интерфейсе пока использует прежнее поведение (`root`); диалог с
  теми же вариантами — следующий шаг слайса Б1 (Б1-UI).

### Тесты

- `test_move_chat_files.py`: вопрос без изменений, три стратегии, промежуточные папки,
  коллизии имени папки/файла, несуществующая папка, служебный проект, пустой проект,
  проект со структурой без вложений чата.

## [1.53.0] - 2026-12-03

### Добавлено

- **`list_projects` — агент видит реальные проекты.** Read-only инструмент возвращает
  только проекты текущего пользователя: `id`, название, краткое описание, число чатов;
  поддерживает поиск и лимит. Доступен в любом чате, включая чат без роли.
- **Поиск проектов по названию.** Регистр, `ё/е`, пробелы и пунктуация не важны;
  небольшой общий набор альтернативных имён (`синхро`/`синхрон`/`синхра` → `synchro`).
  Точное совпадение можно использовать, частичное — только кандидат; при нескольких
  кандидатах агент задаёт один вопрос. Неудачный поиск не создаёт проект.

### Изменено

- **Перенос чата в проект — без диалога подтверждения.** Действие не удаляет данные,
  цель проверяется до изменения (существование, владелец, допустимость); файлы чата
  переходят в проект. Повторный перенос идемпотентен. Предпочтителен `project_id` из
  `list_projects`.
- **Инструкции агента:** искать проекты инструментом, а не в истории; не путать файлы
  текущего чата с целевым проектом; простую команду выполнять сразу; об успехе говорить
  только после результата инструмента. Блок добавляется при сборке контекста, поэтому
  действует и на старые чаты со снимком `system_prompt`, в том числе после авто-сжатия
  (общий помощник для обычного запроса и повтора).
- **Уточнения после ревью:** пустой или состоящий из пунктуации запрос не считается
  совпадением (список без `query` возвращает все проекты с `match: "all"` и
  `ambiguous: false`); `ambiguous` считается по полному набору точных совпадений, а не по
  срезу `limit`; `query` ограничен 120 символами и на сервере.

### Тесты

- `test_project_lookup.py`: alias, несколько кандидатов, частичное совпадение, чужой
  проект, отсутствие побочного создания, идемпотентность, перенос без подтверждения.
- `test_skills.py`/`test_chat_skills.py`: новый ключ каталога и доступность в обычном чате.

## [1.52.1] - 2026-12-03

### Исправлено

- **Лишний «режим проекта» убран из настроек (BUG-050).** Выбор `files/code/rules` больше
  не отображается и не отправляется; новые проекты используют `files`. Поле в API/БД
  сохранено для совместимости и экспорта старых данных.
- **Курс RUB/USD показывается только при ценах в долларах (BUG-051).** Discovery
  возвращает `price_currency`: AITunnel — `RUB`, OpenRouter — `USD`. Для AITunnel поле
  курса скрыто и значение очищается; для OpenRouter остаётся.

### Тесты

- Backend: `price_currency` для AITunnel/OpenRouter/обычного провайдера.
- Frontend: форма проекта без режима; скрытие/показ курса по base URL и результату
  discovery.

## [1.52.0] - 2026-12-02

### Добавлено

- **Надёжный жизненный цикл подтверждений инструментов (BUG-049).**
  - Состояния действия: `pending`, `executing`, `approved`, `rejected`, `failed`,
    `unknown`; `started_at` и `detail` (миграция `0075`).
  - `GET /conversations/{id}/pending-tools` и `.../{pid}` — список и одно действие для
    восстановления после перезагрузки и получения сохранённого результата.
  - `resolve` идемпотентен: первый запрос исполняет ровно один раз, повтор отдаёт
    сохранённый результат (`already_resolved`), конфликт решения — `conflict=true`,
    `executing` — `202` для опроса.
  - `executing` старше `pending_tool_stale_seconds` (30 мин) или оставшийся после
    перезапуска сервера становится `unknown`: результат неизвестен, автоматического
    повтора нет.
  - Фронтенд: очередь подтверждений вместо одного слота, восстановление при открытии
    чата, опрос `executing`, видимая ошибка подтверждения и фактический результат.
    Восстановление повторяется после временного сетевого сбоя с задержкой до 30 с,
    закрытые предупреждения не возвращаются в текущем просмотре, а локальные `pending`,
    исчезнувшие из списка, перечитываются через `GET`.

### Тесты

- `useToolConfirmations` (очередь, восстановление, потерянный ответ, ошибка, опрос),
  `ToolConfirmDialog` (статусы, результат, ошибка, `unknown`), `AssistantChat`
  (восстановление после открытия), backend: список/чужой доступ, повторный и конкурентный
  resolve, stale→unknown, ошибка в результате.

## [1.51.11] - 2026-12-02

### Исправлено

- **Начальная загрузка сессии больше не удаляет refresh-токен (BUG-048).** Если
  access-токен истёк, а обновление не удалось из-за сети, приложение показывает экран
  входа, но сохраняет токены для следующей попытки. Отозванный refresh-токен по-прежнему
  очищает сессию. Воспроизводящий тест перенесён в основной набор и покрывает офлайн,
  успешное обновление, отказ и отсутствие токенов.

### Документация

- **PostgreSQL-план уточнён** в `docs/05-roadmap/refactoring-plan.md`: отдельная тестовая
  БД `synchro_test`, сервис `pgvector/pgvector:pg16`, `SYNCHRO_TEST_DATABASE_URL`,
  `TRUNCATE ... RESTART IDENTITY CASCADE`, маркер `postgres`, первый набор из 9 файлов,
  проверка `alembic upgrade/downgrade`, advisory-режим до трёх зелёных прогонов. Для
  локальной проверки есть dev-override с портом БД, test-only URL миграций и гейт
  `SYNCHRO_ENVIRONMENT=test`; `assert_test_database` не допускает fallback на production,
  а `SYNCHRO_REQUIRE_POSTGRES=1` не даёт PG-джобу стать зелёным без PG-тестов.

## [1.51.10] - 2026-12-02

### Безопасность

- **Подтверждение инструментов больше не доверяет модели (BUG-046).** Аргумент
  `confirm: true`, который присылает модель, больше не считается согласием пользователя.
  Разрешение — серверный объект `ToolApproval`, привязанный к пользователю, чату,
  инструменту и отпечатку аргументов; его выдаёт только подтверждение в интерфейсе.
  Строка `pending_tools` занимается атомарно (одно исполнение), изменение аргументов при
  подтверждении возвращает `409`, повторное подтверждение — `404`, устройство не получает
  задачу до одобрения, а после одобрения `resolve` передаёт живые device-подключения.
  Явная политика `auto_approve_skills` сохранена и, как и раньше,
  обходит диалог; сервер сам добавляет `confirm` для локальной проверки обработчика.

### Исправлено

- **Сетевой сбой refresh больше не разлогинивает (BUG-047).** Обновление сессии различает
  «токен недействителен» и «сервер недоступен»; при обрыве сети токены сохраняются.

### Добавлено

- **План технической переработки** — `docs/05-roadmap/refactoring-plan.md`: измеренное
  состояние, минимальные границы модулей, семь этапов с тестами и откатом, правила
  последующей переработки и независимая приёмка понятности. Связан с дорожной картой.

### Тесты

- Страховка критичных сценариев: модельный `confirm` и повторное подтверждение
  (`test_tool_approval.py`), просроченный access-токен на уровне API, чужое вложение
  `/text`, refresh/expire и `useMessages` на фронтенде.

## [1.51.9] - 2026-12-02

### Добавлено

- **Страница проекта — повседневная работа с материалами (вкладки «Обзор» и «Файлы»).**
  - Адрес проекта прежний (`/projects/:id`); сверху две вкладки, справа — кнопка
    **«Настройки»** (форма проекта). Удаление проекта переехало в «Настройки» и требует
    явного второго подтверждения — из рабочей области убрано.
  - Вкладка **«Файлы»** — полноширинный файловый менеджер на всю доступную ширину
    (телефон/планшет/ПК): дерево папок любой вложенности (включая пустые), поиск по
    названию, загрузка в выбранную папку (в т.ч. кнопка «загрузить сюда» у папки).
  - Операции: создать папку, открыть файл существующим просмотрщиком, скачать,
    переименовать файл и папку, переместить файл или папку (включая возврат в корень),
    удалить файл/папку. Для папки с содержимым подтверждение показывает число файлов
    и суммарный размер; перемещение папки в саму себя/потомка запрещено.
  - Действия доступны на телефоне (кнопки, а не только drag&drop), вкладки и шапка
    не «уезжают».

### Изменено

- **Один файловый менеджер вместо двух.** Панель «Файлы чата» и страница проекта читают
  одно хранилище (`workspace_files`); логика папок/переноса/переименования/удаления
  вынесена в общий сервис `services/workspace.py` и вызывается из обоих API. Дерево,
  строка файла и диалог перемещения — общие компоненты; устаревшая секция файлов на
  странице проекта и отдельная форма загрузки удалены.
- `GET /projects/{id}/files` дополнительно возвращает `folders` — все пути папок (включая
  пустые), чтобы интерфейс рисовал полное дерево.

### Добавлено

- **Извлечение текста из исходного кода (BUG-044).** Файлы репозитория (`.py .pyw .ts .tsx
  .js .jsx .mjs .cjs .rs .go .java .kt .c .h .cpp .hpp .cs .rb .php .sh .bash .ps1 .bat .cmd
  .sql .toml .css .scss .vue .svelte .r`) теперь читаются как текст: агент видит содержимое
  через `list_files`/`read_chat_file`. Файлы без расширения (`.gitignore`, `.editorconfig`,
  `.env*`, `Dockerfile`, `Makefile`) — тоже текст. Чтение ограничено по объёму
  (`(max_chars + 1) * 4` байт), обрезка помечается в `extract_meta`.

### Исправлено

- **BUG-045: цвет кода, ссылки между файлами и просмотр исходников.** Блоки кода в
  Markdown теперь подсвечиваются для всех языков (раньше ```powershell``` и подобные
  получали тёмный фон без цветных токенов). Относительные ссылки внутри документа
  открывают соответствующий файл проекта в том же просмотрщике, а не уводят браузер на
  несуществующий адрес. Исходники (`.py`, `.ts`, `.rs`, `Dockerfile` и др.) открываются
  на тёмном листе с подсветкой: язык берётся из расширения, при его отсутствии —
  авто-определение по содержимому.
- **BUG-041/042/043: Markdown-вьювер.** Картинки в документах отображаются (относительные
  пути резолвятся в файлы проекта, blob получает правильный MIME); код оформлен тёмными
  карточками с палитрой GitHub Dark и автоподсветкой блоков без языка; ссылки снова
  показывают свой текст (были пустыми из-за нерендеренных `children`).
- **BUG-038/039/040: просмотрщик и дерево файлов.** Прозрачные SVG показываются на белом
  листе (не просвечивает тёмный фон), свёрнутые папки запоминаются между обновлениями
  страницы (по проекту, отдельно для панели чата), а код в Markdown-просмотрщике получил
  читаемую палитру и метрики (GitHub-light: разные цвета токенов, `#f6f8fa`-блоки,
  инлайн-код без «пилюли»).
- **BUG-037: просмотрщик файлов.** Кнопка открытия больше не зависит от статуса извлечения:
  изображения (SVG/PNG и т.п.) открываются всегда, а текстовые файлы при
  `failed`/`pending`/`unsupported` показывают **свой сырой текст** с пометкой статуса вместо
  блокировки. `.md`/`.markdown` рендерятся как Markdown (существующий рендерер чата и его
  санитизация) на светлом листе; лист выровнен по верху и прокручивается целиком (не
  обрезается сверху/снизу), с полями как у страницы.
- **Извлечение текста при запуске не из `backend/`:** дочерний процесс запускается с
  `cwd`/`PYTHONPATH` каталога backend, поэтому локальный сервер из корня репозитория больше
  не получает «extraction process exited unexpectedly» для всех файлов.
- **BUG-036: дерево файлов на странице проекта.** Список прокручивается внутри скруглённой
  панели (строки больше не выходят за рамку), а вложенность видна по накопленному отступу и
  направляющим линиям каждого уровня.
- **BUG-033 (блокер): удаление/переименование папки задевало соседние папки.**
  `Column.startswith(...)` в SQLAlchemy компилируется в `LIKE` без экранирования, поэтому
  `_` и `%` в имени работали как шаблон: удаление `report_2026` удаляло файлы `reportX2026`,
  переименование `a_1` переносило содержимое `ab1`. Добавлен `path_starts_with()` —
  буквальное сравнение префикса через `substr`; используется при поиске, переносе и удалении
  папок в проектных файлах, файлах чата (`chat-<id>`) и скиллах.
- **BUG-034: файл и папка могли занимать один путь.** Теперь до изменения строк проверяются
  лимит полного пути (500), занятость пути файлом и папкой и все родительские сегменты;
  переименование папки проверяет длину всего поддерева. Конфликт уникального индекса при
  одновременной записи переводится в `409` вместо `500`.
- **BUG-035: ошибки и устаревшие состояния в файловом менеджере.** Ошибка
  переименования/переноса показывается внутри открытого диалога, назначение загрузки
  сбрасывается, если папки больше нет, а панель «Файлы» проектного чата показывает пустые
  папки так же, как страница проекта.
- **Переименование/перенос не создаёт копий и не теряет связи.** У файла меняется только
  путь, идентификатор сохраняется, поэтому вложения чатов остаются валидными
  (проверено тестом). Совпадение имён возвращает понятную ошибку вместо тихого
  перезаписывания/слияния папок.
- Служебный маркер пустых папок (`.keep`) не показывается как документ пользователя
  и не учитывается в занятом месте.

## [1.51.8] - 2026-12-01

### Добавлено

- **SSH-модуль (Этап 3.7, S1) — управление своими серверами из Synchro.**
  - Профили соединений: таблица `server_connections` (миграция `0074`), ключи/пароли
    хранятся Fernet-шифром (2.4), наружу — только `has_auth` и подсказка.
  - API `/server-connections` (CRUD + `test` — проба `echo ok`) и раздел
    **«Настройки → Серверы (SSH)»**: добавить профиль (ключ PEM/пароль), проверить
    подключение, удалить. Секреты вводятся только здесь — в чат не попадают.
  - Скиллы (в каждом чате): `ssh_list` (safe), `ssh_run` (одна команда, таймаут ≤ 120 с,
    лимит вывода 64 КБ), `ssh_write_file` (запись файла по SFTP), `ssh_daemon`
    (nohup или systemd-юнит: daemon-reload + enable --now). Все — `confirm`.
  - Безопасность: paramiko, секреты в выводе маскируются, опасные паттерны
    (reboot/shutdown, rm -rf, systemctl stop, ufw/iptables, docker rm -f) подсвечиваются
    карточкой подтверждения как критичные, журнал `tool_runs`; чужой профиль → 404.

## [1.51.7] - 2026-12-01

### Добавлено

- **Новый продуктовый скилл `server_setup` — «Настройка сервера».** Адаптирован из практик
  настройки VDS и доступен в каждом чате (safe, локально, без SSH и сети):
  `kind=docker` — `docker-compose.yml` + `.env.example` + `deploy.sh`;
  `kind=nginx` — reverse-proxy с WebSocket/SSE и TLS (certbot);
  `kind=systemd` — unit-файл; `kind=harden` — `harden.sh` (UFW + fail2ban + sysctl) и
  `sshd_config.hardening`. К каждому набору — runbook. Все файлы приходят скачиваемыми
  вложениями.

### Уточнено

- **`set_role_skills` умеет несколько скилов за раз:** `extra_skills` — это массив, можно
  передавать сразу набор (например `["web_search", "doc_generate"]`), а с `all_roles=true` —
  этот набор всем ролям одним подтверждением.

## [1.51.6] - 2026-12-01

### Изменено

- **Подтверждение инструмента — встроенная карточка над полем ввода**, а не модалка
  поверх всего экрана с затемнением (как в OpenCode/Cline). Карточка живёт в ленте чата:
  имя инструмента, краткое действие, аргументы JSON (раскрываются), кнопки
  «Подтвердить/Отклонить». Работает и в основном чате, и в «Ассистенте».

### Исправлено

- **`set_role_skills` применяется после подтверждения.** Модель часто передаёт несколько
  идентификаторов роли сразу (`role_key` + `position`) — раньше это роняло навык с ошибкой
  «ровно один идентификатор», и после подтверждения ничего не менялось. Теперь идентификатор
  выбирается по приоритету (лишние игнорируются). Добавлен режим `all_roles=true` — задать
  один набор скилов **всем ролям пресета одним подтверждением**, без серии окон по роли.
- **CI снова зелёный:** отформатирован `app/services/conversations.py` (ruff format) и убраны
  неиспользуемые i18n-ключи (`common.confirm`, `chat.toolConfirmIntro/Tool`).

## [1.51.5] - 2026-12-01

### Изменено

- **Окно подтверждения инструмента — как в OpenCode/Cline.** Вместо общего «Удалить/
  Отмена» с одной строкой теперь показывается имя инструмента, краткое действие и его
  аргументы в виде отформатированного JSON (как будет выполнено), с кнопками
  «Подтвердить»/«Отклонить». Бэкенд передаёт аргументы в pending-событии. Один компонент
  `ToolConfirmDialog` используется и в основном чате, и в «Ассистенте».

## [1.51.4] - 2026-12-01

### Исправлено

- **OpenRouter: у image-моделей снова есть цена за генерацию.** Раньше цена за
  изображение бралась только из токен-полей `pricing.prompt/completion`, поэтому все
  OpenRouter image-модели (и выбранная `google/gemini-nano-banana-2.1`, и другие) были
  **без цены** в селекторе. Теперь discovery читает `pricing.image` (USD за штуку) и
  конвертирует в рубли за изображение по вашему курсу. Модели без опубликованной цены
  остаются без цены (не выдумываем).

## [1.51.3] - 2026-12-01

### Исправлено

- **Окна подтверждения инструментов теперь появляются.** Парсер SSE принимал только
  статусы `running/ok/error`, а pending-инструмент приходит со `status: "pending"` — событие
  отбрасывалось, и `pending_tool_id` не доходил до UI, поэтому окно «Подтвердить/Отмена»
  не рисовалось ни в основном чате, ни во встроенном чате «Ассистента». Теперь `pending`
  принимается (`StreamToolStatus`/`ToolStepStatus`), и диалог открывается. Это корень
  «пресет/скилы не применились — окна не отработали».

## [1.51.2] - 2026-12-01

### Исправлено

- **Селектор «Модель изображений» больше не показывает чужие модели.** Раньше он
  перечислял ВСЕ обнаруженные image-модели провайдера (например, у OpenRouter —
  recraft/muse/gpt-image/gemini-image), даже если вы их не выбирали. Теперь в списке
  только **выбранные вами** image-модели профиля (плюс глобальные по умолчанию / каталог
  AITunnel); валидация `image_model` выровнена с этим.

## [1.51.1] - 2026-12-01

### Исправлено

- **Курс OpenRouter — теперь в диалоге провайдера** (поле «Курс, руб. за $»), рядом с прокси;
  сохраняется в профиле и применяется при загрузке моделей. Секция из админ-панели убрана
  (была не на месте).
- **Встроенный чат «Ассистента» показывает подтверждения инструментов** (pending): модель
  создаёт проект/пресет (confirm) — теперь появляется окно «Подтвердить/Отмена», как в
  основном чате; раньше кнопок не было.
- **OpenRouter reasoning-модели (`deepseek/…` и др.) больше не обрываются** на лимите
  вывода: к per-model лимитам добавлены префиксы провайдеров OpenRouter (`deepseek/`,
  `google/`, `openai/` …) — размышление не съедает финальный ответ.

## [1.51.0] - 2026-12-01

### Добавлено

- **Создание проекта и перенос чата из чата (по замечанию).** Скиллы `create_project`
  (название + описание) и `move_chat_to_project` (по id или названию) — модель теперь может
  завести проект и перенести в него текущий чат; оба с подтверждением, доступны в каждом чате.
- **Курс OpenRouter в настройках (7.18).** Поле «Курс OpenRouter (руб. за $)» в админ-панели →
  «Настройки» → «Провайдеры и курсы» (хранится в БД; пусто = `SYNCHRO_OPENROUTER_RUB_PER_USD`).
- **Image-модели OpenRouter.** Discovery распознаёт `modalities.output: image` и помещает
  такие модели в категорию «изображения» (а не в чат).

### Исправлено

- OpenRouter-цены: курс больше не зашит в env — редактируется в интерфейсе и применяется при
  загрузке моделей. Модели без цены/бесплатные показывают 0 ₽ по факту (это free-модели OpenRouter).

## [1.50.0] - 2026-12-01

### Добавлено

- **Прокси на профиль провайдера (7.19).** Поле «Прокси» в диалоге провайдера
  (`http://логин:пароль@хост:порт`): трафик конкретного провайдера идёт через прокси/VPN
  (например, OpenRouter через свой зарубежный узел). Сохраняется зашифрованным (`secrets_key`,
  как API-ключ), возвращается только `has_proxy` + хинт; очистка — пустой строкой. Прокси также
  применяется к загрузке списка моделей (discovery), чтобы она проходила через VPN.
- **Каталог цен OpenRouter в рублях (7.18).** При загрузке моделей из
  `openrouter.ai` цены `pricing` ($/токен) конвертируются в RUB за 1M токенов по курсу
  `SYNCHRO_OPENROUTER_RUB_PER_USD` (курс покупки владельца) и подставляются в модели —
  без ручного ввода.

## [1.49.9] - 2026-12-01

### Исправлено

- **CI: дата-зависимый тест `AssistantPage` больше не падает.** Тест «switches between
  sections» мокал событие фиксированной датой (2026-11-16), а календарь открывается на
  реальном текущем месяце — после смены месяца событие исчезало и CI краснел. Теперь дата
  события берётся в текущем месяце; заодно синхронизирован фолбэк версии в `config.py`
  (был 1.37.0 при фактической 1.49.x).

## [1.49.8] - 2026-11-20

### Исправлено

- **Ответ не теряется при уходе со страницы чата (BR-2026-0009).** Раньше при размонтировании
  страницы чата все стримы абортились; закрытие SSE-соединения заставляло сервер прервать
  генерацию и не сохранить ответ. Теперь стримы не абортятся при навигации — сервер дописывает
  и сохраняет ответ, и он появляется при возврате в чат (кнопка «Стоп» по-прежнему прерывает).
- **Новый проект сразу появляется в сайдбаре (BR-2026-0008, п.1).** После создания проекта
  список проектов в боковой панели обновляется без перезагрузки страницы.

### Изменено (версия)

- Версия 1.49.8.

## [1.49.7] - 2026-11-20

### Добавлено

- **Вложения во «Флоу».** Во «Флоу» можно прикреплять файлы и картинки: скрепка в поле
  ввода, перетаскивание в область чата и вставка из буфера. Вложения идут в скрытый проект
  «Вложения»; модели передаётся извлечённый текст/изображение, как в обычном чате.
  (BR-2026-0012, п.1.)

### Изменено (версия)

- Версия 1.49.7.

## [1.49.6] - 2026-11-20

### Добавлено

- **«Мои обращения» в диалоге «Сообщить о проблеме»** (BR-2026-0013): пользователь видит
  список своих обращений с номером, заголовком и статусом; список подгружается через
  `GET /bug-reports` (бэкенд уже поддерживал, не было UI).

### Изменено (версия)

- Версия 1.49.6.

## [1.49.5] - 2026-11-19

### Исправлено

- **История чата ассистента сохраняется после обновления страницы.** При открытии чат
  подгружает сохранённые сообщения разговора с сервера (а не только текущую сессию);
  служебная строка «Раздел: …» у сообщений пользователя при показе убирается. Загрузка
  истории не затирает сообщение, отправленное в момент подгрузки (слияние).

### Изменено (версия)

- Версия 1.49.5.

## [1.49.4] - 2026-11-19

### Исправлено

- **Фон на вкладке «Чат» ассистента совпадает с обычным чатом.** Развёрнутый чат
  использовал панельный фон (`bg-surface`), а обычный чат — фон рабочей области (`bg-app`);
  теперь у обоих одинаковый фон.

### Изменено (версия)

- Версия 1.49.4.

## [1.49.3] - 2026-11-19

### Изменено

- **Вкладка «Чат» личного ассистента — нормальный чат, не «растворённый».** Развёрнутый
  режим теперь занимает всю область: непрозрачный фон, обычный список сообщений без
  градиентного «растворения», прокрутка на всю высоту, поле ввода закреплено снизу.
  Плавающий с эффектом затухания вид остался только на остальных вкладках.

### Изменено (версия)

- Версия 1.49.3.

## [1.49.2] - 2026-11-19

### Исправлено

- **Чат личного ассистента (внизу экрана) не прокручивался.** Ограничение высоты и
  `overflow` были на внешнем контейнере, а сам список сообщений — без ограничения, поэтому
  длинные ответы просто обрезались. Теперь список сообщений — сам скролл-контейнер с
  ограничением высоты (свёрнутый и развёрнутый режимы), текст прокручивается.

### Изменено (версия)

- Версия 1.49.2.

## [1.49.1] - 2026-11-19

### Изменено

- **Заметки — почти как Google Keep.** Композер «Создать заметку…» сверху, карточки в
  masonry-сетке на всю ширину экрана (1–4 колонки по брейкпоинтам), отдельный блок
  «Закреплённые». Действия на карточке — компактные иконки (палитра, изменить, закрепить,
  архив, корзина), появляются при наведении; палитра раскрывается прямо на карточке.
  Закрепление — иконка булавки.
- **Окно редактирования заметки переделано:** заголовок и текст без рамок (как в Keep),
  компактная нижняя панель (тип: текст/список, цвета, теги), кнопки уменьшены.
- **Задачи показываются на календаре:** в месячной сетке — чипами с датой, в дне — со
  списком и отметкой выполнения.
- Вкладка «Заметки» использует всю ширину контента.

### Изменено (версия)

- Версия 1.49.1.

## [1.49.0] - 2026-11-19

### Добавлено

- **Трекер задач как в Яндекс Трекере:** вкладка «Дела» теперь — **Kanban-доска** с колонками
  «Открыт», «В работе», «Требуется информация», «Закрыт». Карточки перетаскиваются между
  колонками (смена статуса), есть быстрое добавление в колонку, фильтр по спискам, метки,
  приоритет и сроки. В диалоге задачи появился выбор статуса.
- **Новый статус задачи `needs_info`** («Требуется информация») — без миграции (строковое поле).
- **Редактирование заметок:** заметку можно открыть и изменить (заголовок, текст/чек-лист,
  теги, цвет), а не только создать.
- Скилл `v0-dev` (Vercel v0) установлен в `.opencode/skills/` для UI-оценок и генерации.

### Изменено

- **Цвета заметок переработаны** (по гайдам `v0-dev`): вместо «вырвиглазных» насыщенных
  фонов — мягкие тёмно- и свето-адаптивные тона (низкая непрозрачность + рамка). Легаси-цвета
  (CSS-имена и старые пастельные hex) автоматически приводятся к новым тонам.
- **Вкладка «Планы» убрана** — непонятна по назначению; цели остаются в API.

### Изменено (версия)

- Версия 1.49.0.

## [1.48.3] - 2026-11-19

### Добавлено

- **Нормальные модальные окна вместо браузерных** в «Файлах чата»: создание папки,
  переименование файла и папки идут через единый диалог с полем ввода (Enter — применить,
  Escape — закрыть), удаление — через диалог подтверждения. Встроенные `window.prompt`/
  `window.confirm` больше не используются.

### Исправлено

- **Нижняя линия заголовка панели «Файлы чата» выровнена** по высоте с шапкой чата.

### Изменено

- Версия 1.48.3.

## [1.48.2] - 2026-11-19

### Добавлено

- **Переименование файлов и папок** в «Файлах чата» (карандаш): имя файла меняется
  с сохранением текущей папки (`PATCH .../files/{id}` с `name`); папка переименовывается
  вместе с файлами и маркером (`PATCH .../folders` с `old`/`new`).

### Исправлено

- **Корень** в дереве теперь обозначен иконкой дома (было слово «Корень»).
- **Высота строк** папки и корня выровнена с файлами (единый ритм дерева).
- **`.keep` больше не появляется в композере** (служебный маркер пустой папки скрыт из
  вложений композера; в панели он и так не показывался).
- Переименование файла больше не переносит его в корень (если `folder` не передан,
  файл остаётся в своей папке; `folder: ''` — явный перенос в корень).

### Изменено

- Версия 1.48.2.

## [1.48.1] - 2026-11-19

### Исправлено

- **«Файлы чата»: возврат из папки в корень.** Добавлена видимая **корневая зона**
  («Корень» / «Перетащите сюда, чтобы убрать из папки»): перетаскивание файла или папки
  на неё возвращает файлы в корень (drop работает и на пустом месте списка).
- **Линии дерева:** у файлов внутри папок появились горизонтальные «палочки»,
  соединяющие их с вертикальной линией (в панели чата и на странице проекта).

### Изменено

- Версия 1.48.1.

## [1.48.0] - 2026-11-19

### Добавлено

- **Пять продуктовых скилов для бизнес-ролей** (каталог `backend/app/skills/catalog.yaml`,
  обработчики `handlers.py`, привязка к ролям `agents.yaml`):
  - `unit_economics` — юнит-экономика: contribution, маржа, точка безубыточности, выручка и
    прибыль при заданном объёме (роли `accountant`, `strategist`, `marketer`);
  - `reconcile_lists` — сверка двух списков «ключ: сумма»: совпадения, расхождения и записи
    только с одной стороны (роль `accountant`);
  - `doc_diff` — построчное сравнение двух текстов: unified diff и счётчики строк (роли
    `documentalist`, `lawyer`);
  - `positioning_statement` — позиционирование «для кого — проблема — почему мы — отличие»
    (роли `marketer`, `strategist`);
  - `competency_matrix` — матрица критериев с весами и ранжированием кандидатов (роль
    `documentalist`).
  Все — `danger: safe`, `tier: base`, детерминированные, без новых зависимостей.
- Каталог скилов: 72 → 77.

### Исправлено

- **Перенос файлов в папку** (drag&drop) наконец работает: drop всплывал до корневой
  зоны, которая отправляла второй запрос с `folder=''` и возвращала файл в корень; теперь
  обработчики папки/файла останавливают всплытие.
- **Кнопка «Создать папку»** — компактная иконка внутри списка файлов (было отдельной
  громоздкой панелью).
- **Удаление файла** отдельной кнопкой (корзина) с подтверждением; удаление папки —
  подтверждение (как и было). Бэкенд: `DELETE /conversations/{id}/files/{file_id}`.
- **Перетаскиваемая сортировка** файлов и папок: `workspace_files.sort_order` (миграция
  `0071`), `POST /conversations/{id}/files/reorder`; порядок сохраняется.
- **`/models` для managed/trial** отдаёт модели **подписки** (платформенного провайдера),
  а не env/«mock». Серверный `.env` очищен от тестового `SYNCHRO_AI_PROVIDER=mock` и
  фейковых `SYNCHRO_AVAILABLE_MODELS`/`DEFAULT_MODEL`.

### Изменено

- Промпты: блок «Метод» добавлен в инструкции 12 пресетов и `system_prompt` 16 ролей
  (`backend/app/catalog/presets.yaml`, `agents.yaml`).
- Агентные скилы разработки `.opencode/skills/`: добавлены `security`, `product`,
  `prompt-engineering`; усилены `review`, `lead`, `business-strategy`.
- Версия 1.48.0.

### Документация

- Добавлен `docs/analysis/skills-audit.md` — аудит скилов и пресетов и разведка внешних
  наборов (GitHub) по категориям.
- Актуализированы `docs/04-agents/README.md`, `docs/04-agents/presets-and-team.md`,
  `docs/assets/presets.catalog-map.svg` (счёт скилов), дополнен `docs/analysis/agent-skills.md`.
- **Страница «Версии» на сайте:** `scripts/docs/changelog_sync.py` копирует корневой
  `CHANGELOG.md` в `frontend/public/changelog.md` (её читает `/changelog`); CI-docs
  проверяет `--check`; шаг добавлен в `docs/09-process/versioning.md`.

## [1.47.0] - 2026-11-19

### Добавлено

- **Управление папками в панели «Файлы чата»:** кнопка **«Создать папку»**, удаление
  папки (с подтверждением; удаляет файлы внутри) и **drag&drop** файлов/папок в папки и
  обратно в корень. Бэкенд: `POST /conversations/{id}/folders`,
  `PATCH /conversations/{id}/files/{file_id}`, `DELETE /conversations/{id}/folders`.
  Пустая папка хранится неявным маркером `.keep` (скрыт в списках).

### Исправлено

- Плейсхолдер поиска в «Файлах» — «Поиск по файлам» вместо некорректного «Фильтровать файлы».

### Документация

- Опрос «Опыт работы с ИИ»: результаты добавлены в `docs/analysis/ai-experience-survey.md`
  (раздел «Результаты опроса», n=11 — распределения, сегменты, цитаты, проверка гипотез).
  Выводы: фикс-подписка 82%, цена — не топ-приоритет, топ-ценности — все модели/приватность/
  экспорт/документы; полезность 3.36 → нужен trial+демо.
- Фокус финального пилота: `docs/05-roadmap/beta-readiness-plan.md` актуализирован
  (сверено с кодом 1.47.0): разделы 4–7 — разрывы P0/P1, сценарии, метрики, чек-лист.
- `business-model.md` §2.2 (данные опроса и приоритеты пилота, приоритет пакета «Схемы и
  регламенты»), `product-overview.md` и `go-to-market.md` дополнены данными опроса;
  `MANIFEST.yaml` обновлён.
- Версия продукта не поднимается — изменения только в документации.

### Изменено

- Версия 1.47.0.

## [1.46.0] - 2026-11-19

### Исправлено

- **BUG-031 (блокер): чат без проекта — `list_files` падал на PostgreSQL.** Список файлов
  строился через `SELECT DISTINCT` по `WorkspaceFile`, у которого есть `json`-колонка
  `diagram_model` (у `json` в PostgreSQL нет оператора равенства) → транзакция
  «отравлялась», поток обрывался («Соединение прервалось»). Теперь — подзапрос по id без
  DISTINCT; при ошибке инструмента сессия откатывается, а поток завершается штатно.
- **BUG-030: PDF «битый».** Бэкенд принимает и `fmt`, и `format` (alias), фронт шлёт `fmt` —
  PNG-байты больше не сохраняются как `.pdf`.
- **BUG-029: «Ассистент».** Композеру добавлен нижний отступ и `safe-area` (как в чате).
- **BUG-028 (частично): файлы чата.** «Файлы чата»/скилы берут всё из `chat-<id>/` — detach
  (×) больше не скрывает файл; композер показывает только вложения текущей сессии.

### Изменено

- Версия 1.46.0.

## [1.45.1] - 2026-11-19

### Исправлено

- **Гонка в учёте STT:** фоновое распознавание начисляет `STTUsage` **до** статуса
  `done` (раньше клиент, опрашивающий статус, мог увидеть «done» раньше строки
  леджера — флейки `test_task_meters_stt_usage` в CI).

### Изменено

- Версия 1.45.1.

## [1.45.0] - 2026-11-18

### Добавлено

- **Интерактивное подтверждение инструментов.** Вызов `confirm`-скила без
  `confirm: true` больше не отклоняется: сервер записывает «ожидающий инструмент»
  (`pending_tools`, миграция `0070`), а поток отдаёт событие `tool` с
  `pending_tool_id`. В чате появляется диалог подтверждения
  (`POST /conversations/{id}/pending-tools/{pid}/resolve`), по «Подтвердить»
  действие выполняется и в чат добавляется короткое сообщение-итог, по «Отмена» —
  отбрасывается. Права проверяются (404 для чужих/уже решённых).
- **Выпадающий список папок** в форме загрузки файла проекта (существующие папки +
  свободный ввод).

### Исправлено

- 1.44.0 (изоляция файлов чата, загрузки в `chat-<id>/`, перенос файлов чата в
  проект, безопасный `move_file`, дерево папок в панели без проекта, строки файлов
  без «БЕЗ ТЕКСТА» и с ровными метаданными) — деплой 1.44.0 прервался сетевым
  сбоем, поэтому вошёл в этот релиз.

### Изменено

- Версия 1.45.0.

## [1.44.0] - 2026-11-18

### Исправлено

- **Файлы чата: изоляция, папки, перенос в проект (BUG-023).**
  - чат без проекта: файловые скилы видят и меняют **только свои** файлы
    (по вложениям), а не весь общий скрытый проект «Вложения»; чужие чаты недоступны;
  - загрузки кладутся в `chat-<id>/` (не сталкиваются между чатами), пути в API — без
    служебного префикса;
  - удаление чата удаляет его файлы; перенос чата в проект переносит файлы в проект
    (префикс снят, файлы на диске перемещены, пути дедуплицированы) — дальше проект общий;
  - `move_file` стал безопасным (без неработавшего подтверждения); `delete_file` остаётся
    с подтверждением и принимает `confirm: true`;
  - панель «Файлы» в чате без проекта показывает дерево папок;
  - в строках файлов убраны «БЕЗ ТЕКСТА»/статусы — только значок, имя, размер и «скачать»;
    метаданные выровнены (кнопки оверлеем, размер — фиксированная колонка).

### Изменено

- Версия 1.44.0.

## [1.43.0] - 2026-11-18

### Исправлено

- **Полный учёт токенов (BUG-025 p2).**
  - Anthropic: `input_tokens` дополняется `cache_read_input_tokens` +
    `cache_creation_input_tokens` — провайдер их биллит, а в `input_tokens` их нет
    (был недоучёт при prompt-кэше);
  - Gemini: `thoughtsTokenCount` добавлен к выводу (reasoning биллится как output);
  - все внетайловые LLM-вызовы теперь пишутся в леджер `llm_aux_usage` (квоты +
    итоги): classifier (mid-turn), сводки памяти/компакции, role-chain/субагент без
    persist, компрессия «Флоу» и сводка переноса «Флоу».
- **Скилы папок/файлов доступны в любом чате (BUG-023):** `list_files`,
  `create_folder`, `move_file`, `read_chat_file`, `delete_file` добавлены в
  `CHAT_MANAGEMENT_SKILL_KEYS` — раньше они были только у ролей curator/
  documentalist/developer/architect. Работают и для чата без проекта (скрытый
  «Вложения»), и для чата в проекте.

### Изменено

- Версия 1.43.0.

## [1.42.0] - 2026-11-18

### Добавлено

- **Watchdog первого токена (BUG-027).** Если провайдер не прислал ни reasoning,
  ни контент за `SYNCHRO_AI_FIRST_TOKEN_TIMEOUT_SECONDS` (по умолчанию 75 с),
  стрим прерывается понятной ошибкой «провайдер не начал отвечать за N с —
  повторите запрос» вместо бесконечного «модель печатает ответ». Задержка первого
  токена логируется (`chat first token latency`).
- **Сверка расхода с провайдером (BUG-025 p6).** `GET /admin/provider-billing/reconcile`
  (только владелец): наш расход против последнего снимка `ProviderBilling` за тот
  же период — итог, разница и разбивка по моделям (`services/billing_reconcile.py`).

### Исправлено

- **Квоты учитывают вспомогательные LLM-вызовы (BUG-025 p1).** Новый леджер
  `llm_aux_usage` (миграция `0069`) с `created_at`; заголовок чата и конспект файла
  пишут строку и входят в `month_usage`/`list_quotas` (токены + стоимость) —
  квоты больше не занижены относительно `/usage/summary`.

### Изменено

- Версия 1.42.0.

## [1.41.0] - 2026-11-18

### Исправлено

- **Excel (.xlsx) не извлекался (BUG-026, из обращения BR-2026-0003).** Загрузка
  проходила (201), но разбор текста падал с «the file could not be parsed»:
  `openpyxl.load_workbook` получал путь к файлу без расширения (хранилище — UUID)
  и отклонял его по расширению. Теперь байты читаются в `BytesIO` (формат по
  содержимому); добавлен тест на blob без расширения. Существующие «failed»
  xlsx переизвлекаются после деплоя.
- Обращения обработаны: BR-2026-0001 (Word к обращению) и BR-2026-0002
  (скриншоты в чате) закрыты ранее (BUG-021/BUG-020 + vision); BR-2026-0004
  (медленный старт размышления) заведён как BUG-027 (открыт, нужны логи запроса).

### Изменено

- Версия 1.41.0.

## [1.40.0] - 2026-11-18

### Изменено

- **Учёт расхода (BUG-025, п. 3):** начисляются вспомогательные LLM-вызовы.
  - заголовок чата: `generate_title_from_message` получил `on_meter`
    (токены/стоимость вызова `provider.complete`); фоновая задача
    `refine_title_after_first_reply` начисляет их владельцу чата через
    `accrue_user_totals`;
  - конспект файла: `summarize_text`/`_summarize_once` собирают фактический
    расход всех раундов в `usage_out`; `summarize_workspace_file` начисляет
    его владельцу. Итоги `usage_summary` и аналитика больше не занижены;
  - помесячный базис квот эти вызовы пока не включает (нет таймстампа),
    остальные пункты аудита (кэш/reasoning в оценке, автосверка с
    провайдером, тарифы из данных) — в `docs/10-changelog/bugs.md`.

### Изменено

- Версия 1.40.0.

## [1.39.0] - 2026-11-18

### Добавлено

- **Папки/файлы в чате (расширение BUG-023):**
  - скил `read_chat_file` — метаданные и обезличенный текст/конспект файла чата
    (усекается до 12000 символов) для работы модели с содержимым;
  - скил `delete_file` — удаление файла чата/проекта (хранилище + вложения по FK,
    `danger: confirm`);
  - `move_file` получил `new_name` — переименование без смены папки;
  - `list_files` возвращает `extract_status`; ролям `curator`/`documentalist`/
    `developer`/`architect` добавлены `read_chat_file`/`delete_file` (каталог: 72 скила).
- **Серверный экспорт схем в PNG/PDF (BUG-022):**
  - новый эндпоинт `GET /conversations/{id}/attachments/{aid}/export?format=png|pdf`
    (PNG с `scale`, по умолчанию 2.0); владение — как у диаграмм (404 для чужих);
  - рендер `cairosvg` (внешние ресурсы отключены), в образ добавлены `libcairo2` +
    шрифт `fonts-dejavu-core` (кириллица в подписях);
  - скрытый TTL-кэш (`export_cache_dir`, `/data/exports`) с дедупликацией по
    `sha256(SVG+format+scale)`, per-hash lock и оппортунистической уборкой 24 ч;
    не в workspace, не в квотах, не бэкапится;
  - просмотрщик схемы: кнопки PNG/PDF идут через сервер, клиентский рендер — фолбэк.

### Изменено

- Версия 1.39.0.

## [1.38.0] - 2026-11-18

### Добавлено

- **Папки в файлах (BUG-023):**
  - скилы `list_files` (файлы и папки чата/проекта), `create_folder` (валидация пути;
    папки неявные, появляются с первым файлом), `move_file` (перенос/переименование через
    `path`, проверка коллизий и `..`-эскейпа, `danger: confirm`);
  - у генераторов (`create_diagram`, `create_drawio`, `render_svg`, `doc_generate`,
    `generate_image`, `webapp_generate`, `create_chart`) единый аргумент `folder` через
    `SkillContext.arguments`; для чата без проекта — подпапка внутри `chat-<id>`;
  - ролям `curator`/`documentalist`/`developer`/`architect` добавлены новые скилы.
- **Учёт расхода (BUG-025):**
  - наценка `price_markup` применяется и к фактической стоимости провайдера: платформенный
    ключ в чате (`ProviderConfig.charge_markup` → `OpenAICompatibleProvider.price_markup`) и в
    картинках (`exact × markup`) начисляются не по себестоимости; BYOK — без наценки;
  - async-STT (`stt_tasks._meter`) начисляет с наценкой — паритет с синхронным путём;
  - квоты (`month_usage`/`list_quotas`) учитывают изображения, TTS и STT за месяц — единый
    базис с `/usage/summary`.

### Изменено

- Версия 1.38.0.

## [1.37.0] - 2026-11-18

### Изменено (ревью 1.23.0, P2)

- Удалены низкокардинальные индексы `ix_conversations_hidden` и `ix_bug_reports_status`
  (миграция `0068`); композитный `ix_bug_reports_status_created` остаётся.
- Alembic autogenerate игнорирует `messages.content_tsv` и его GIN-индекс (колонка создаётся
  миграцией `0066` на PostgreSQL и намеренно не объявлена в ORM-модели) — больше нет дрейфа.
- Хардкод id Google-формы убран: `FORM_ID` берётся из Script Properties.
- Черновые `scripts/survey/build_google_form_short.gs` и `gsplit/` вынесены в `_scratch/`
  и удалены из репозитория.
- Удалены неиспользуемые клиенты API (`bugReportsApi.list/remove`, `goals.update`,
  `events.update/remove`).

### Изменено

- Версия 1.37.0.

## [1.36.0] - 2026-11-18

### Изменено (ревью 1.23.0, блокер Б2 — финальный вариант)

- Принят вариант **B2**: изоляция воркспейсов по UID внутри закалённой песочницы.
  - раннер стартует root только для `chown`/`setuid` (капы SETUID/SETGID/CHOWN/
    DAC_OVERRIDE/FOWNER, `no-new-privileges`);
  - каждый чат — свой UID из id воркспейса, папка `0700`; код и `/exec`-команды — после
    `setuid`; чужой воркспейс даёт `EACCES`;
  - корень воркспейсов `0711` (traverse без листинга), снимки `0700`; `restore` возвращает
    файлам владельца;
  - `/health` песочницы: `isolation: uid|degraded`.
- Убран `bubblewrap` (на хосте запрещены unprivileged userns); вариант B2 не требует их.

### Изменено

- Версия 1.36.0.

## [1.35.0] - 2026-11-18

### Изменено (ревью 1.23.0, блокер Б2)

- **Изоляция воркспейсов песочницы (per-uid, вариант B2).** Каждый чат получает свой UID
  (детерминированно из id воркспейса); папка `0700` принадлежит этому UID, код и команды
  исполняются после `setuid`. Чужой воркспейс недоступен даже по абсолютному пути
  (`EACCES`). Раннер стартует root только ради `chown`/`setuid` (капы SETUID/SETGID/CHOWN/
  DAC_OVERRIDE/FOWNER), весь пользовательский код — непривилегированный. `/health` песочницы
  сообщает `isolation: uid|degraded`; восстановление чекпоинта возвращает владельца файлам.

### Изменено

- Версия 1.35.0.

## [1.34.2] - 2026-11-18

### Исправлено (CI)

- `pytest-timeout` и `--timeout=120` в CI: зависший тест падает, а не блокирует прогон.
- In-process WebSocket-тесты агента скипаются в CI и на Windows (в песочнице GitHub Actions
  они зависают); handshake покрыт живым e2e-прогоном.

### Изменено

- Версия 1.34.2.

## [1.34.0] - 2026-11-18

### Добавлено

- **Админ-настройки (параллельная работа):** секции регистрации/квот/пробного режима с
  независимым сохранением и подтверждением; источник провайдера в `/health`; связанные тесты.
- **Опросник AI-опыта:** документ `docs/analysis/ai-experience-survey.md` и скрипты
  `scripts/survey/`.

### Исправлено

- **CI:** тест `exportApi` больше не зависит от реализации `Blob` в среде; i18n-тесты
  учитывают динамически собираемые ключи (`admin.settings.save*`) — полный `vitest`
  зелёный (896).
- Возвращены ключи `admin.settings.saveRegistration|saveQuota|saveTrial` (нужны компоненту).

### Изменено

- Версия 1.34.0.

## [1.33.0] - 2026-11-18

### Исправлено (ревью 1.23.0, шаги 11–12)

- Фронтенд: защита от `setState` после размонтирования в `NewsPanel`, `AssistantPage`,
  `AdminBugReportsView` (флаг `alive`).
- Песочница: аргументы `pytest` ограничены allowlist-флагами и относительными путями
  (нельзя `--pdb` или путь вне воркспейса).
- i18n: удалены осиротевшие ключи (`sidebar.presets*`, `admin.settings.save*`), тесты
  `locales.usage`/`translation-keys` зелёные.
- Тест `exportApi` больше не зависит от реализации `Blob` в среде (jsdom/undici) — CI
  перестанет падать на этом.

### Изменено

- Версия 1.33.0.

## [1.32.0] - 2026-11-18

### Исправлено (ревью 1.23.0, P1/P2 фронтенд и дубли)

- `RoleChainDialog`: `delta` больше не помечает шаг «готово» — статус остаётся «работает»
  до `role_done`.
- `MonthCalendar`: форматтеры дат (`weekday`/`full`/`month`) создаются один раз через
  `useMemo`, а не в цикле по 42 ячейкам.
- Убран мёртвый тип `AssistantDialogEntity` (и неиспользуемые импорты).
- Бэкенд: единый источник `_VISION_ID_HINTS` (chat импортирует из provider_models, дубль
  удалён).

### Изменено

- Версия 1.32.0.

## [1.31.0] - 2026-11-18

### Исправлено (ревью 1.23.0, P1 расход/кэш)

- Классификатор mid-turn начисляет токены/стоимость в общий расход.
- Цепочка ролей начисляет расход по каждой завершённой роли сразу — при обрыве клиента
  потраченное не теряется.
- models.dev: негативный кэш (60 с) при недоступности каталога — запросы не висят по 5 с.

### Изменено

- Версия 1.31.0.

## [1.30.0] - 2026-11-18

### Исправлено (ревью 1.23.0, P1 песочница/assistant)

- Раннер реализует `/cleanup` (алиас `/reset`) и удаляет снимки воркспейса — воркспейсы в
  проде больше не копятся.
- Снимки ограничены по размеру: один ≤32 МБ, суммарно ≤48 МБ на воркспейс (защита tmpfs);
  слишком большой воркспейс не снимается.
- `docker-compose`: убран дефолт `SYNCHRO_AI_PROVIDER=mock` (теперь `openai_compatible`).
- Задача проверяет владение `project_id`/`conversation_id` (чужой id → 404).

### Изменено

- Версия 1.30.0.

## [1.29.0] - 2026-11-18

### Исправлено (ревью 1.23.0, P1 news)

- Дедуп записей ленты — через SAVEPOINT (`begin_nested`): дубликат откатывает только свою
  вставку, а не всю пачку и обновление `last_fetched_at`.
- Фильтр по теме применяется до пагинации; `total` считается по отфильтрованному набору.

### Изменено

- Версия 1.29.0.

## [1.28.0] - 2026-11-18

### Исправлено (ревью 1.23.0, P1 bug_reports)

- Файловый I/O отчётов (context/logs/report, скриншоты/документы) вынесен в threadpool —
  создание обращения не блокирует event loop.
- Загрузка файла читается с потолком 26 МБ и отклоняется до загрузки целиком в память.
- `public_id` больше не падает 500 при гонке: при конфликте номера — до 5 повторов.

### Изменено

- Версия 1.28.0.

## [1.27.0] - 2026-11-18

### Исправлено (ревью 1.23.0)

- **Б1 (P0):** удалён мёртвый `PresetSection.tsx` (+ `lib/presetSidebar.ts` и тест);
  `vitest run` снова зелёный.
- **Б3 (P0):** git-операции зеркала проекта вынесены в threadpool (`run_git_async`, запись
  дерева в воркере) — API не блокируется на время `git status/commit/push`.
- **P1, безопасность:** SSRF-проверка переведена на `ipaddress.is_global` (блокирует и
  shared CGNAT `100.64.0.0/10`) в `url_fetch`, `news`, `images`.
- **P1, безопасность:** `apply_diff` переведён в `danger: confirm` — правка применяется
  после согласия, как требует контракт 3.4.

### Документация

- Записка Архитектора по Б2 (изоляция песочницы): `docs/06-contracts/step-3.2.1-sandbox-isolation-design.md`
  (bwrap на чат, явная деградация, критерии и риски). Реализация — после ворот Безопасности.

### Изменено

- Версия 1.27.0.

## [1.26.0] - 2026-11-18

### Добавлено

- **Модель сама может запустить цепочку ролей** (скил `run_role_chain`, доступен в каждом
  чате): по контексту (сложная многоэтапная задача, нужна независимая проверка) модель
  формирует задачу и список ролей (до 5, по умолчанию — роли проекта) и запускает прогон
  с изолированными контекстами. Требует подтверждения; задача и итог пишутся в чат,
  расход метрится; недоступен во «Флоу». Обработчик переиспользует штатный
  `run_role_chain` и tool-dispatch.

### Изменено

- Каталог скиллов: 66 → 67 (добавлен `run_role_chain`); тесты каталога обновлены.

## [1.25.1] - 2026-11-18

### Добавлено

- **UI заметок Keep**: переключатель «Текст/Список», палитра цветов, чек-лист (пункты
  отмечаются прямо в карточке), фильтры «Заметки/Архив/Корзина», действия
  закрепить/в архив/в корзину/восстановить.
- **Метки задач в форме**: поле «Метки» (через запятую) при создании и редактировании задачи.

### Изменено

- Версия 1.25.1.

## [1.25.0] - 2026-11-18

### Добавлено

- **Задачи (4.5.2)**: метки (`#label`), подзадачи в один уровень, напоминание, фильтр по метке,
  быстрый ввод `/tasks/quick-add` (детерминированный разбор `#метка`, `!p1`, `@Список`,
  «сегодня/завтра/послезавтра», `HH:MM`), выборки `/tasks/today|upcoming|inbox`.
- **Заметки в стиле Google Keep (4.5.2)**: тип `text|checklist`, цвет, закрепление, архив,
  корзина (мягкое удаление + восстановление), чек-листы. UI: плитки с цветом, фильтры
  «Заметки/Архив/Корзина», pin/archive/trash/restore, отметка пунктов чек-листа.

### Исправлено

- **Осиротевшие сгенерированные вложения (hardening):** если скил сохранил файл, а ответ
  модели упал/оказался пустым, файл больше не висит свободным чипом — создаётся короткая
  заметка ассистента, и вложения привязываются к ней.
- **`finish_reason` в сжатии памяти:** `None` и `content_filter` теперь так же не двигают
  cutoff, как `length` (неполное резюме не «съедает» историю).

### Инфраструктура

- **CI** (`.github/workflows/ci.yml`): backend (ruff + pytest), frontend (typecheck, vitest,
  build), docs (проверка ссылок) на каждый PR/push.

### Изменено

- Версия 1.25.0.

## [1.24.0] - 2026-11-18

### Добавлено

- **Модель сама может запустить цепочку ролей** (скил `run_role_chain`, доступен в каждом
  чате): по контексту (сложная многоэтапная задача, нужна независимая проверка) модель
  формирует задачу и список ролей (до 5, по умолчанию — роли проекта) и запускает прогон
  с изолированными контекстами. Требует подтверждения; задача и итог пишутся в чат,
  расход метрится; недоступен во «Флоу». Обработчик переиспользует штатный
  `run_role_chain` и tool-dispatch.

### Изменено

- Каталог скиллов: 66 → 67 (добавлен `run_role_chain`); тесты каталога обновлены.

## [1.23.0] - 2026-11-18

### Изменено

- **Rate limit просмотрщика документов (P1.1).** `/attachments/{id}/download|text` и
  `/projects/{id}/files/{id}|text` ограничены персональным бюджетом
  (`SYNCHRO_DOC_RATE_LIMIT_ATTEMPTS`, по умолчанию 120 за 60 с); при превышении — 429 с
  `Retry-After`.
- **Полнотекстовый поиск PostgreSQL.** Сообщения получают сгенерированную колонку
  `content_tsv` и GIN-индекс (миграция `0066`); поиск на PostgreSQL идёт через
  `plainto_tsquery`/`ts_rank` (ранжирование), а не `ILIKE`. SQLite (dev/тесты) остаётся на
  ILIKE.

### Изменено также

- Версия 1.23.0.

## [1.22.0] - 2026-11-18

### Добавлено

- **Git проектов в хабе (A).** Проект получает git-зеркало (`<workspace>/<user>/<project>/_git`):
  логическое дерево файлов материализуется в рабочий каталог и версионируется. Эндпоинты
  `GET /projects/{id}/git/status`, `GET …/git/log`, `POST …/git/commit`. Git добавлен в образ
  backend. Разработка/тяжёлая сборка остаются на ПК — на сервере только версии проекта.
- **GitHub как хранилище — опция проекта (B).** `PUT/DELETE /projects/{id}/git/remote`
  (только https github.com, токен шифруется, в ответах не возвращается) и
  `POST …/git/push` (коммит зеркала + push; токен передаётся через env-конфиг git, не в argv).
  По умолчанию не подключено; без remote push отвечает ошибкой.
- **Хуки v1 (C).** Встроенный хук «тесты перед commit»: при
  `SYNCHRO_HOOKS_TESTS_BEFORE_COMMIT=true` вызов `git_commit` сначала запускает
  `run_project_tests`, и если тесты не прошли — коммит отменяется.

### Изменено

- Миграция `0065` (git-поля проекта). Версия 1.22.0.

## [1.21.0] - 2026-11-18

### Добавлено

- **Субагенты (результат в отдельную ветку).** `POST /conversations/{id}/subagents/stream`
  запускает одну роль с изолированным контекстом и пишет задачу/итог в новую ветку
  (основная нить не меняется). В диалоге «Цепочка ролей» появилась галочка «Выполнить как
  субагента в отдельной ветке».
- **Каталог models.dev**: лимиты контекста неизвестных моделей берутся из публичного каталога
  (кэш 24 ч, безопасный фолбэк). Используется, когда ни профиль, ни глобальные окна не дали
  размер.
- **Маршрутизация моделей (опционально):** при `SYNCHRO_AUTO_ROUTING=true` и модели чата
  `auto` выбирается сильная модель для исследования/длинных запросов и дешёвая иначе.

### Изменено

- Версия 1.21.0.

## [1.20.0] - 2026-11-18

### Добавлено

- **Уведомление «ветка завершена» (3.3 B3):** когда mid-turn ветка закончила стрим, в чате
  на несколько секунд показывается плашка с названием ветки — понятно, что фоновая задача
  отработала, не прерывая основной поток.

### Изменено

- Версия 1.20.0.

## [1.19.0] - 2026-11-18

### Добавлено

- **Auto-approve подтверждаемых инструментов.** Настройка `SYNCHRO_AUTO_APPROVE_SKILLS`
  (список id, через запятую или JSON) позволяет владельцу заранее доверять конкретным
  `confirm`-скилам (например, `git_commit` в песочнице) — они выполняются без запроса
  подтверждения; по умолчанию список пуст.
- **`run_project_build`**: проверка сборки рабочей папки — Python (`compileall`) или
  `npm run build` (`kind='npm'`); вывод в «Ход выполнения». Раннер принимает только точный
  allowlist-вектор аргументов.
- **Авто-чекпоинт перед `apply_diff`**: каждая правка сначала снимает shadow-снимок
  (возвращается в `checkpoint`), поэтому шаг можно откатить. История снимков ограничена
  20 на рабочую папку.

### Изменено

- Версия 1.19.0.

## [1.18.0] - 2026-11-18

### Добавлено

- **Mid-turn input (3.3, B3): выбор при низкой уверенности.** Если классификатор не уверен
  (<0.6), сообщение не уходит молча ни в очередь, ни в ветку — показывается вопрос
  «В очередь (продолжение)» / «В отдельную ветку». Уверенная новая задача по-прежнему
  автоматически открывает ветку.

### Изменено

- Версия 1.18.0.

## [1.17.0] - 2026-11-18

### Добавлено

- **Кодовый режим (3.4, C1): git-цикл и запуск тестов.** В образ песочницы добавлены `git`
  и `pytest`; раннер получил строгий `/exec` (без shell, только allowlist `git`-подкоманд и
  `pytest`, с CPU/памятью/FSIZE-лимитами). Новые скилы ролям разработки:
  `git_status` (safe), `git_commit` (confirm; init при необходимости, add -A, commit),
  `run_project_tests` (pytest -q, вывод в «Ход выполнения»). Доступ согласован и локально,
  и в раннере.

### Изменено

- Версия 1.17.0.

## [1.16.1] - 2026-11-18

### Исправлено

- **Эндпоинты снимков песочницы подключены к диспетчеру раннера.** В 1.16.0 функции
  `snapshot_workspace`/`list_snapshots`/`restore_snapshot` были добавлены, но маршруты
  `/snapshot`, `/snapshots`, `/restore-snapshot` не были зарегистрированы — они отвечали
  `404`. Теперь чекпоинты рабочей папки работают.

### Изменено

- Версия 1.16.1.

## [1.16.0] - 2026-11-18

### Добавлено

- **Кодовый режим (3.4, C1): shadow-чекпоинты рабочей папки.** Без git: снимок рабочей
  папки чата по имени (`create_checkpoint`), список (`list_checkpoints`) и откат
  (`restore_checkpoint`, с подтверждением). Раннер песочницы получил эндпоинты
  `/snapshot`, `/snapshots`, `/restore-snapshot`; локальный режим работает через копию
  каталога. Доступно ролям разработки.

### Изменено

- Версия 1.16.0.

## [1.15.0] - 2026-11-17

### Добавлено

- **Mid-turn input (3.3, B2): состояние исполнения ветки и отмена.** У ветки появились
  `run_status` (idle/running/done/failed), `started_at`/`finished_at` (миграция `0064`).
  Стрим ветки помечает её `running` и по завершении — `done` (или `failed` при обрыве);
  появился эндпоинт `POST /branches/{id}/cancel`. В списке веток показывается метка
  «в работе».

### Изменено

- Версия 1.15.0.

## [1.14.0] - 2026-11-17

### Добавлено

- **Кодовый режим (Этап 3.4, C1 — первый шаг): инструмент `apply_diff`.** Точечная правка
  файла в песочнице чата: заменяет ровно один уникальный фрагмент, возвращает unified diff
  (+/− строки) для «Хода выполнения». Если фрагмент не найден или встречается несколько раз —
  понятная ошибка, модель просит больше контекста. Доступен ролям разработки (Разработчик,
  Архитектор, Тестировщик, Инженер CAD).

### Изменено

- Версия 1.14.0.

## [1.13.0] - 2026-11-17

### Добавлено

- **Mid-turn input (Этап 3.3, B1)**: пока ответ стримится, входящее сообщение
  классифицируется дешёвой моделью (`POST /conversations/{id}/classify-message`) —
  «продолжение» уходит в прежнюю очередь (2.6.7), а «новая задача» автоматически
  запускается в отдельной ветке с собственным контекстом, не прерывая основной поток.
  Ошибка/таймаут классификатора → безопасная очередь. Фронт: при активном стриме
  сообщение с уверенностью ≥0.6 создаёт ветку и стартует её стрим.

### Изменено

- Версия 1.13.0.

## [1.12.0] - 2026-11-17

### Изменено

- **Демо-провайдер `mock` убран из продукта.** Дефолт конфига — `openai_compatible`;
  типы `ProviderKind`/`PlatformProviderKind` и схемы больше не принимают `mock`;
  удалены спец-пути «без ключа» в профилях, платформенных провайдерах, биллинге,
  генерации картинок, экспорте/импорте и названиях чатов. Без настроенного провайдера
  чат сообщает «API не настроен: настройте провайдера» вместо молчаливого демо-ответа;
  аккаунт с выданным ключом платформы (managed) использует его по умолчанию (порядок
  «чат → проект → профиль → платформенный ключ → глобальный» сохранён). `mock`
  остаётся только внутренним тестовым инструментом: фоновые задачи (конспекты файлов)
  под тестовым mock пропускаются, чтобы не писать демо-вывод.

### Добавлено

- **`docs/analysis/agent-mechanisms.md`** — технический разбор агентных механизмов
  (tool loop, права, контекст/компакция, ветвление, checkpoints, песочница, MCP, LSP,
  оркестрация, стриминг, роутинг моделей, хранилище): 4 схемы архитектуры
  (`docs/assets/agent-mechanisms.*.svg`), 20 механизмов с файлами/символами, словарь
  терминов, сводная таблица и приоритеты.
- **`docs/06-contracts/step-3.3-mid-turn-branch-design.md`** — черновик Этапа 3.3:
  параллельные ветки во время исполнения (входящее сообщение не прерывает агента,
  авто-классификация LLM «продолжение/новая задача»); идея 7.8 в роадмапе.

## [1.11.0] - 2026-11-17

### Добавлено

- **Прогоны цепочки ролей сохраняются в чат**: задача и итог цепочки пишутся как обычные
  сообщения (учёт токенов/стоимости — в общие итоги, квота проверяется до запуска), UI
  обновляет ленту после завершения.
- **Роли цепочки могут вызывать инструменты**: в шаге роли доступен безопасный серверный набор
  (`web_search`, `fetch_url`, `get_current_time`, `list_models`, `list_presets`, `list_skills`,
  `search_history`, `get_chat_settings`, `list_news`, `news_digest`) с коротким tool-loop (до
  3 раундов) — переиспользуется проверенная диспетчеризация инструментов чата.

### Изменено

- Разбор паритета из `docs/analysis/agent-parity.md` сведён в `agents-landscape.md`
  (раздел 10) — один дом вместо дублей; `agent-parity.md` удалён.
- Версия 1.11.0.

## [1.10.1] - 2026-11-17

### Добавлено

- **UI цепочки ролей**: кнопка в композере открывает диалог «Цепочка ролей» — задача, при
  желании список ролей, прогресс по шагам (кто работает / готово) и итоговая рекомендация.
  Поток событий идёт через `POST /conversations/{id}/chain/stream`.

### Изменено

- Версия 1.10.1.

## [1.10.0] - 2026-11-17

### Добавлено

- **Оркестрация ролей (бэкенд)**: `POST /conversations/{id}/chain/stream` прогоняет задачу по
  цепочке ролей (Куратор → Исполнитель → Ревьюер и др.). Каждая роль работает в **изолированном
  контексте** — видит только задачу и результат предыдущей роли — и на своей модели из
  `agent_models` проекта. События шагов идут в SSE (`role_start`/`delta`/`role_done`/`error`/
  `done`), роли ограничены пятью. UI-кнопка цепочки — следующим шагом.

### Изменено

- Версия 1.10.0.

## [1.9.1] - 2026-11-17

### Добавлено

- **UI истории версий файлов**: у сообщения с сгенерированным файлом появилась кнопка
  «История версий» — она открывает список сохранённых версий и позволяет вернуть прежнюю
  (восстановленная версия приходит новым вложением).

### Изменено

- Версия 1.9.1.

## [1.9.0] - 2026-11-17

### Добавлено

- **Чекпоинты сгенерированных файлов (откат)**: когда скил пересоздаёт файл с тем же именем
  («пересоздай отчёт»), прежняя версия больше не удаляется безвозвратно — она копируется в
  хранилище версий (`workspace_file_versions`, миграция `0063`, до 30 версий на чат). Новые
  эндпоинты: `GET /conversations/{id}/attachments/versions` и
  `POST /conversations/{id}/attachments/versions/{vid}/restore` — восстановить версию как новое
  вложение. Клиент API — `attachmentsApi.versions/restoreVersion`.

### Изменено

- Версия 1.9.0.

## [1.8.2] - 2026-11-17

### Исправлено

- **`SYNCHRO_VISION_MODELS`/`SYNCHRO_IMAGE_MODELS` принимают список через запятую.** Раньше
  pydantic-settings пытался разобрать значение как JSON и при строке через запятую сервис не
  стартовал. Теперь оба формата (запятая и JSON-массив) принимаются — как и задумывал валидатор.

### Изменено

- Версия 1.8.2.

## [1.8.1] - 2026-11-17

### Исправлено

- **Vision-модели определяются по данным провайдера, а не по имени.** Возможности моделей
  (`text`/`image`/… ) теперь берутся из публичного каталога AITunnel (`modalities`) — это
  официальный источник; подсказки по id остаются лишь запасным вариантом. Проверено каталогом
  и запросами: `deepseek-v4.1-flash` и `qwen3.7-flash` принимают изображения, `mistral-nemo` —
  нет.
- **`SYNCHRO_VISION_MODELS` доходит до контейнера.** Переменная добавлена в `docker-compose.yml`;
  без неё список был пуст и картинки не отправлялись, несмотря на поддержку моделью.

### Изменено

- Версия 1.8.1.

## [1.8.0] - 2026-11-17

### Добавлено

- **Картинки в чате доходят до модели (vision)**: скриншоты и изображения, прикреплённые к
  сообщению (в т.ч. через Ctrl+V), передаются мультимодальной модели как изображения —
  OpenAI-compatible (`image_url`), Gemini (`inline_data`), Anthropic (`image/base64`). Модель
  определяется по `SYNCHRO_VISION_MODELS` или подсказке в id (`vision`/`-vl`/`omni`/`multimodal`).
  Для текстовой модели — честная заметка «картинки прикреплены, но не видны» вместо «вложение
  не дошло». Картинки сохраняются и после сжатия контекста (BR-2026-0002).
- **Документы в обращениях о проблемах**: к баг-репорту теперь можно приложить не только
  скриншот, но и файл (pdf/doc(x)/xls(x)/ppt(x)/rtf/txt/md/csv/json/zip/odt/ods/odp, до 25 МБ) —
  сохранённый диалог или отчёт в Word (BR-2026-0001).

### Изменено

- Версия 1.8.0.

## [1.7.0] - 2026-11-17

### Добавлено

- **Вставка из буфера обмена в чате**: Ctrl+V / Cmd+V в поле ввода загружает файлы и
  скриншоты как вложения (как в форме баг-репорта) — направления файлов и скриншоты из
  буфера можно прикреплять прямо в чат, через drag&drop тоже.

### Изменено

- Версия 1.7.0.

## [1.6.0] - 2026-11-17

### Добавлено

- **Focus Chain — постоянный план чата**: агент ведёт список шагов со статусами
  (pending/in_progress/done), хранящийся прямо на чате (`conversations.plan`). Он переживает
  сжатие контекста и виден пользователю в панели «План шагов» над сообщениями. Новый
  безопасный скил `update_plan` доступен агентным ролям (Куратор, Секретарь, Архитектор и др.).

### Изменено

- Версия 1.6.0.

## [1.5.0] - 2026-11-17

### Добавлено

- **Продолжение обрезанного ответа (Claude-style continuation)**: если модель остановилась
  по лимиту вывода с непустым текстом, сервер просит продолжить с места обрыва (до 2 раз) и
  склеивает части — вместо ошибки «ответ обрезан».
- **Оффлоад больших выводов инструментов**: результат >8k символов сохраняется в рабочую папку
  чата (`tool-output/…`), а модель получает head/tail и путь для `read_file`. Данные из
  `fetch_url`/`web_search`/`run_python` больше не теряются на жёстком лимите 4k.

### Изменено

- Версия 1.5.0.

## [1.4.0] - 2026-11-17

### Добавлено

- **Индикатор активности ответа**: во время генерации над текстом видно, что процесс идёт, —
  пульсирующая точка, текущая фаза («Размышляет…», «Выполняется: web_search», «Пишет ответ…»)
  и счётчик секунд. Помогает понять, что запрос не завис, даже когда модель долго молчит
  (reasoning или долгий инструмент).

## [1.3.2] - 2026-11-17

### Исправлено

- **SVG со «второго раза»**: безобидные HTML-комментарии (`<!-- gridlines -->`) больше не
  приводят к ошибке санитайзера — они вырезаются, а не отклоняют весь SVG.
- **Честная подпись вложений**: после ошибки инструмента файла модель получает явное указание
  «файл НЕ создан, не пиши, что прикреплён» и должна повторить вызов или сообщить об ошибке;
  в системной подсказке сказано, что вложения показываются **ниже** текста (не «выше»).
- **Переиспользование данных**: результаты успешных инструментов предыдущих ходов этого чата
  снова попадают в контекст (до 4 последних, ≤6k символов) — как в OpenCode. На «пересоздай»
  модель берёт уже полученные данные и дозапрашивает только недостающее, а не ищет заново.

## [1.3.1] - 2026-11-17

### Исправлено

- **Одинаковый вид ответа в чате**: потоковый ответ больше не показывается в «пилюле»
  (`rounded-2xl border bg`) — и во время генерации, и после неё ответ выглядит одинаково
  (плоский текст, как готовое сообщение). Блок «Размышление» тоже без рамки/фона.

## [1.3.0] - 2026-11-17

### Добавлено

- **Инструменты как в OpenCode**: `fetch_url` — безопасная загрузка публичного http(s)
  (JSON/XML/текст) с SSRF-защитой, лимитами и редиректами; `create_chart` — серверный рендер
  линейного/столбчатого SVG из компактного числового набора (модель передаёт только
  заголовок/подписи/ряды, а не рисует огромный SVG вручную). Скилы выданы ролям «Куратор»,
  «Исследователь», «Бухгалтер», «Маркетолог», «Инженер САПР», «Дизайнер», «Документалист»,
  «Секретарь» и др.
- **Таблицы прямо в чате (как в OpenCode)**: системная подсказка требует показывать небольшие
  таблицы/списки Markdown-таблицей (GFM) в ответе; файл (`doc_generate`) — только по явной
  просьбе или для больших данных. Описание `doc_generate` уточнено так же.

### Изменено

- Версия 1.3.0.
- Лимиты вывода приведены к значениям models.dev (как в OpenCode): DeepSeek‑V4 — до 131072,
  Gemini — 65536; лимит шагов инструментов — 8 (исследование 12).

### Исправлено

- **Генерация схем «со второго раза»**: если ответ модели обрезан по лимиту вывода и аргументы
  вызова инструмента (`create_diagram` и др.) приходят неполным JSON, сервер больше не
  исполняет битый вызов, а один раз просит модель повторить компактнее. После сохранения файла
  модель получает указание **не рисовать повторно**; если рассуждение всё же съело лимит,
  готовый файл отдаётся с подписью «Готово. Сохранено: …» вместо ошибки.
- **«Сообщить о проблеме» на сервере**: каталог `/data/bug_reports` создавался от `root` и
  backend (`appuser`) не мог писать → 500. Каталог теперь создаётся и отдаётся `appuser`.
- **Версия в `/health`**: читается из `VERSION`/`SYNCHRO_VERSION` вместо зашитых `1.1.0`.

## [1.2.0] - 2026-11-17

### Добавлено

- **«Сообщить о проблеме» (Этап 2.11.1)**: меню профиля → диалог с описанием, шагами,
  ожидаемым/фактическим и важностью; **скриншоты вставляются из буфера по Ctrl+V** или
  выбираются файлом (png/jpeg/webp, ≤10 МБ, ≤5 штук; EXIF вырезается). Автоконтекст (версия,
  браузер, URL, `X-Request-ID`) прикладывается при отправке; по согласию — **замаскированные**
  логи сервера. На сервере создаётся `BR-YYYY-NNNN` и артефакты `report.md` / `context.json` /
  `logs.txt` / `screenshots/` (том `bug_reports_data`, не в git, хранение 30 дней). Автор видит
  свои обращения; админ-панель получила вкладку **«Обращения»** с фильтрами, сменой
  статуса/важности и выгрузкой **ZIP**. Миграция `0061`.
- **Каталог пресетов-должностей (идея 2.1)**: страница `/presets` — карточки пресетов с ролями
  и типовыми задачами (`sample_tasks`), запуск чата в один клик; список пресетов убран из
  бокового меню (одна ссылка «Каталог пресетов»), «Мои пресеты» — в каталоге.
- **Сводка дня с новостями (Э4)**: `daily_digest` включает непрочитанные новости; на вкладке
  «Сегодня» — блок новостей.
- **Детектор обещаний (Э4)**: скил `extract_promises` (правила, без LLM/сети).

### Изменено

- Версия 1.2.0.

## [1.1.0] - 2026-11-16

### Добавлено

- **Новости, Э2**: источники RSS/Atom (`news_sources`), дедуплицированная лента `news_items`
  (уникальный `dedup_hash` на пользователя), миграция `0060`; безопасная загрузка лент
  (SSRF-проверка, ограничение размера/редиректов), парсер RSS 2.0/Atom; API `/news/sources`,
  `/news/items`, `/news/digest`, `/news/fetch`; вкладка «Новости» — источники, «Собрать»,
  лента/дайджест по темам, отметка прочитанным; скилы роли «Секретарь» `list_news`/
  `news_digest`/`add_news_source`/`remove_news_source`.
- **Личный ассистент, Э0 — дела и планы (Шаг 4.5.1)**: таблицы `tasks`, `goals`, `events`,
  `notes` (миграция `0057`), CRUD-API `/tasks`, `/goals`, `/events`, `/notes` со скоупом
  по `user_id` (чужое — `404`) и сводка `GET /agenda/today` (дела на сегодня, просроченные,
  события дня). Дело поддерживает точный срок или примерное окно (`week/month/quarter`).
- **Ассистент, Э1 — скилы в чате**: роль «Секретарь» получила инструменты `create_task`,
  `list_tasks`, `get_task`, `update_task`, `complete_task`, `delete_task`, `create_goal`,
  `list_goals`, `create_event`, `list_events`, `update_event`, `delete_event`,
  `create_note`, `search_notes`, `update_note`, `delete_note`, `daily_digest`.
  Чтение/создание — `safe`, изменение/удаление/завершение — `confirm` (по 2.2.1), все
  действия пишутся в `tool_runs`.
- **Списки дел**: `task_lists` (тема, описание) + пункты `tasks`
  (`kind` = `item`/`heading`, `list_id`, `position`), миграция `0058`; API `/task-lists`,
  фильтр `/tasks?list_id=`; заголовки списков не попадают в сводку. UI — как в Google Keep:
  один общий контейнер на список (без пузырьков на строках), роли «пункт/заголовок»,
  инлайн-правка по клику на текст, добавление нового пункта всегда с пустой строки,
  drag-сортировка с сохранением `position`.
- **Календарь — сетка месяца и день целиком**: классический вид (ПН–ВС, 6 недель), события по
  дням, выделение сегодня, «Сегодня», переключение месяцев; **национальные праздники**
  подсвечиваются другим цветом ячейки с короткой подписью; клик по дню открывает **день
  целиком** с расписанием (все события дня по времени) и «Новое событие» на дату.
- **Скилы списков**: `create_task_list`, `list_task_lists`; `create_task` принимает `kind`/`list_id` —
  ассистент в чате ведёт тематические списки (заголовки и пункты).
- **Встроенный чат ассистента**: на каждой вкладке «Ассистента» внизу — чат без разделителя
  секций, сообщения без пузырьков (плоский текст), поле ввода плавает над рабочим полем,
  верхние строки уходят в прозрачность; одна общая беседа, текущий раздел передаётся
  контекстом; ответы стримятся, есть «Стоп». Беседа помечается `hidden` и **не показывается
  в общем списке чатов** (живёт только внутри раздела; миграция `0059`).
- **Ассистент, Э2 — раздел «Ассистент»**: страница `/assistant` с вкладками «Сегодня, Дела,
  Планы, Календарь, Почта, Новости, Заметки, Чат»; создание и правка дел/планов/событий/
  заметок, чекбокс завершения и удаление; кнопка «Ассистент» между «Флоу» и «Новый чат» в
  сайдбаре. Почта/Новости/Чат — заготовки под следующие этапы. RU/EN. `/tasks` → редирект.

### Исправлено

- Подпись национального праздника в календаре теперь показывает **сам праздник** («Новый год»,
  «День Победы», «День единства» …), а не дату; используется читаемый в обеих темах токен
  `warning`, полное название — во всплывающей подсказке и в карточке дня. Добавлен регресс-тест
  `MonthCalendar`.
- Загрузка разделов «Ассистента» и новостей стала устойчивой к частичным сбоям (`allSettled`):
  единичный оборванный запрос больше не прячет уже полученные данные и не показывает общий
  баннер «Сервер временно недоступен», когда всё остальное загрузилось.
- `vite preview` получил прокси `/api` — production-сборку можно открывать локально как
  обычное приложение (`npm run build && npx vite preview`).

### Изменено

- Версия 1.1.0; каталог скилов — 54 записи. Контракт ассистента —
  `docs/06-contracts/step-4.5-secretary-design.md` (этапы Э0–Э6).

## [1.0.0] - 2026-11-16

Первый стабильный релиз платформы. Фиксирует функциональность, накопленную в `0.2`–`0.144`,
и перестроенную документацию.

### Продукт

- Хаб чатов: мультипровайдерность (OpenAI-compatible, Gemini/Anthropic), стриминг, память,
  ветвление, поиск, учёт расхода в рублях и квоты.
- Проекты, 12 пресетов и 16 ролей, модель по роли; скилы и вызов инструментов (tool loop),
  журнал `tool_runs`.
- Файлы и документы: загрузка, извлечение, обезличивание, просмотр, экспорт/импорт.
- Голос (STT/TTS, локально и в облаке), веб-поиск, режим исследования.
- Настольный агент (Rust) и клиент, MCP, задачи на устройстве, песочница `run_python`.
- Аналитика бета-тестов, диагностика сервера, админ-панель, self-host.

### Документация

- Перестроена в 11 канонических веток (`docs/00-…11-…`), карта `docs/README.md` и машинный
  `docs/MANIFEST.yaml`.
- Единый стиль (`docs/09-process/docs-style.md`) и CI-гейты: ссылки, манифест, схемы.
- PDF всех веток и крупных документов; контракты шагов — в `docs/06-contracts`,
  реализованные — в `docs/archive/contracts`.
- Бизнес-модель: hosted-тарифы и единый тарифный пул (`docs/01-business/business-model.md`).

### Изменено

- Версия продукта поднята до `1.0.0`.

## [0.144.1] - 2026-11-15

### Исправлено (аудит кода 2026-11-15, средние)

- **Блокирующие вызовы в `async def`**: `run_python`/`write_file`/`read_file` и Piper-TTS
  вынесены в `asyncio.to_thread`, чтобы не блокировать единственный event loop.
- **Owner-scoping задач агента**: `apply_task_ack/log/result` проверяют `device_id`; WS-роут
  передаёт устройство, поэтому одно устройство не может менять задачи другого.
- **SSRF при скачивании картинок**: только `https`, ручные редиректы (≤3) с повторной
  проверкой, блок приватных/loopback/link-local/reserved адресов, стриминг с лимитом.
- **Песочница**: квоты на файл (512 КБ) и рабочую папку (8 МБ); `cleanup_workspace`
  удаляет папку чата при удалении чата.
- **`_sanitize_svg` ужесточён**: блок `<style>`/`@import`/`data:`/`javascript:`/протокол-
  относительных ссылок и `on*`-обработчиков; `url(#gradient)` разрешён.

### Изменено (аудит кода 2026-11-15, мелочи)

- Удалены 9 мёртвых компонентов, `catalogModelsApi`, тип `CatalogModelList`, `mammoth` и
  `src/types/mammoth.d.ts`.
- Удалён мёртвый код бэкенда: `run_extraction`, `_chat_title`, `now_utc_iso`,
  `REASON_NOT_LINKED`, `NODE_STYLE`, `diagram_block_width`/`round_up_10`, поля `app_name`,
  `sandbox_timeout`.
- `list_branches` — один групповой запрос вместо N+1.
- `rate_limit._attempts` периодически чистит устаревшие ключи (память не растёт).
- Тесты больше не пишут в реальную `backend/workspace/` (изоляция в `conftest.py`).
- Добавлен `tests/test_security_hardening.py` (22 теста).
- Сведены дубли: `_prettify` → `services/model_names.py`; health-ответ →
  `services/health_status.py`; начисление токенов → `services/usage_accrual.py`; валидация
  узлов/рёбер диаграмм → общие `_parse_diagram_nodes`/`_parse_diagram_edges`.
- `MessageList` мемоизирован: ввод в композере не перерисовывает весь список сообщений.
- i18n: добавлен обратный тест «все ключи используются» (`locales.usage.test.ts`) и
  вычищены 114 неиспользуемых ключей из RU/EN.

## [0.144.0] - 2026-11-15

### Исправлено (выход ветки из грани + точный путь в draw.io)

- **Ветка обходит блок, выходя из БОКОВОЙ грани ромба, а не снизу.** В 0.143 блокированное
  ребро стартовало из низа-центра ромба (стрелка торчала из нижней грани). Теперь старт/финиш
  берутся из боковых граней (как у обратных рёбер).
- **draw.io рисует ровно наш путь.** Помимо `exit/entry` теперь передаём промежуточные
  изгибы как явные waypoints (`<Array as="points">`) — это штатный формат draw.io для
  «разведённых вручную» рёбер. Поэтому дорожка «нет» в draw.io идёт с тем же отступом,
  что и в SVG, а не прижимается к блокам. (Раньше waypoints «не работали» из-за параметра
  `layout:verticalFlow`, убранного в 0.138.)

## [0.143.0] - 2026-11-15

### Исправлено (баг генерации: пропадающая ветка «нет»)

- **Прямое ребро, прыгающее через слой, больше не режет промежуточный блок.** Ребро
  `addq → serve 'нет'` шло прямой вертикалью **сквозь** блок «Добавить добавки» (в SVG
  пряталось за блоком → ветка «пропадала», в draw.io — накладывалась). Теперь такой
  «блокированный» проход уводится боковой дорожкой в обход блока (справа/слева в
  зависимости от колонки) — как и обратные рёбра.
- **Левая дорожка обратной ветки сдвинута левее** (`leftmost-20` → `leftmost-40`), чтобы
  верхнее ветвление «нет» не липло к блокам.

## [0.142.0] - 2026-11-15

### Исправлено (слипание веток в draw.io)

- **Ветки из ромба больше не сливаются.** draw.io, оставленный сам себе, цепляет все
  рёбра к низу-центру фигуры, поэтому обе ветки из одного ромба («да» вниз и «нет» вбок)
  накладывались на одну вертикаль. Теперь мы передаём в draw.io **наши** точки выхода/входа
  (`exitX/exitY/entryX/entryY`), взятые из общего `plan_edges` — те же, что SVG уже
  использует для разведения веток по боковым граням. Сам маршрут по-прежнему рисует
  нативный роутер draw.io (`orthogonalEdgeStyle`), закреплены только концы.
- Это документированный случай «конкретного геометрического намерения», где ручные
  `exit/entry` оправданы (без waypoints).

## [0.141.0] - 2026-11-15

### Исправлено (аудит против официального справочника draw.io)

- **`perimeter=rhombusPerimeter` для ромбов (решений).** Явно задан периметр по
  документации draw.io, чтобы выводы стрелок попадали на границу ромба, а не на
  ограничивающий прямоугольник.
- Подтверждено автопроверкой реального XML: все 13 пунктов официального чек-листа —
  обязательные ячейки `id="0"`/`id="1"`, развёрнутое `<mxGeometry relative="1">` у рёбер,
  `html=1` во всех стилях, `&#xa;` вместо переносов, без waypoints/exit-entry, без XML-комментариев,
  фон подписи рёбер, уникальные id, единая ширина блоков у SVG и draw.io.

## [0.140.0] - 2026-11-15

### Исправлено

- **Переводы строк в подписях `.drawio`** кодируются как `&#xa;` (по документации draw.io;
  литеральный `\n` рисуется как текст). Для узлов и подписей рёбер.

## [0.139.0] - 2026-11-15

### Изменено (по официальной документации draw.io)

- **Рёбра draw.io — нативный роутинг.** Убрал ручные `waypoints`/`exitX/entryX` (документация
  draw.io прямо не рекомендует ручную маршрутизацию — draw.io их может переигрывать/рисовать
  странно). Теперь `edgeStyle=orthogonalEdgeStyle;rounded=1` + фон подписи
  (`labelBackgroundColor=default`). Позиции узлов — из общего `compute_layout`, поэтому стороны
  ветвей совпадают с SVG; сами провода рисует draw.io штатно.
- Вместе с 0.138 (убран `layout:"verticalFlow"`) draw.io больше **не делает собственную
  пере-раскладку** при открытии.

> Итог: структурно/по позициям схема совпадает с SVG; точная пиксельная идентичность путей
> между нашим SVG-рендером и draw.io недостижима (разные движки маршрутизации). Нативный
> роутинг — рекомендованный и самый предсказуемый вариант.

## [0.138.0] - 2026-11-15

### Исправлено (draw.io полностью перестраивал схему) — корневая причина

- **Убран `layout: "verticalFlow"` из `#create`-ссылки.** Фронт при «В draw.io» передавал
  параметр `layout`, который **заставлял draw.io выполнить свою авто-раскладку при открытии** —
  он переставлял блоки и пере-роутил рёбра, игнорируя наши координаты/waypoints. Это и было
  главной причиной «схема каждый раз другая». Теперь draw.io открывает ровно наш XML.
- Вместе с 0.137 (`edgeStyle=none`) и 0.134 (общий `compute_layout`) раскладка, стороны ветвей
  и точки входа/выхода должны совпадать с SVG.

## [0.137.0] - 2026-11-15

### Исправлено (draw.io пере-роутил рёбра)

- **`edgeStyle=none` для рёбер draw.io.** `orthogonalEdgeStyle` заставлял draw.io **сам
  перестраивать** маршрут и точки, игнорируя наши waypoints/exit-entry — отсюда «пути не те,
  стрелки не в те точки». Теперь draw.io идёт **строго по нашим waypoints** + зафиксированные
  `exitX/exitY/entryX/entryY` → путь и точки совпадают с SVG (ценой скругления углов в
  редакторе: оно было побочкой пере-роутинга).
- Проверено раскодированием реального `#create`-файла: в нём были waypoints/exit/arcSize/shadow,
  т.е. расхождение давал именно пере-роутинг draw.io.

## [0.136.0] - 2026-11-15

### Исправлено (стрелки приходят в правильные точки блока)

- **Явные точки подключения рёбер в draw.io** (`exitX/exitY/entryX/entryY`), вычисленные из
  нашей геометрии. Раньше draw.io сам выбирал точку на периметре блока (для ромба/ветвлений —
  не там), из-за чего стрелки при ветвлении приходили не в те места. Теперь:
  - обычный шаг — выход из низа, вход в верх по центру;
  - петля «да/нет» — выход/вход в бок (левый или правый) по нашей дорожке;
  - ромб-решение — касание снизу/сбоку ровно там, где у нас.

## [0.135.0] - 2026-11-15

### Изменено (перенос текста, радиус, тень, наконечник — паритет SVG/drawio)

- **Перенос строк по ширине блока** (а не по фиксированным 24 символам): SVG теперь ломает
  текст как draw.io (в 240px та же строка влезает целиком), блоки не «расширяются» в редакторе.
- **Радиус скругления**: у процессов в drawio `arcSize=17%` (≈12px при высоте 70) — как `rx=12`
  в SVG.
- **Тень убрана в drawio** (`shadow="0"`) — под наш SVG (там тени почти нет), чтобы не было
  расхождения.
- **Наконечник** drawio приближен к SVG (`endSize=10;endWidth=8`).

## [0.134.0] - 2026-11-15

### Исправлено (раньше расходились позиции/стороны/точки касания)

- **Единая геометрия для SVG и .drawio.** Добавлен `compute_layout(...)` — считает ширину/высоту,
  боксы узлов, стороны ветвлений и маршрут рёбер **один раз**, в одном пространстве. Оба
  рендера теперь берут **одни и те же** координаты и точки. Раньше каждый считал в своём
  пространстве (SVG — с полосой заголовка и резервом под петли, drawio — без), из-за чего
  «да/нет» уходили в разные стороны, блоки стояли иначе, а точка касания ромба была в другом
  месте.
- Проверено: `drawio` `mxGeometry` у узлов **равны** боксам SVG (a=(210,96)…), waypoints рёбер —
  те же точки.

## [0.133.0] - 2026-11-15

### Изменено (стиль draw.io ближе к SVG)

- **Тени** в `.drawio`: у холста `shadow="1"` (как `feDropShadow` в SVG).
- **Скругление изгибов рёбер**: `edgeStyle=orthogonalEdgeStyle;rounded=1` (waypoints
  сохраняются, поэтому маршрут остаётся наш, но углы скругляются как в SVG).
- Толщина линии рёбер выровнена (`strokeWidth=1.5`).

> Замечание: draw.io — чужой рендерер; полного пиксель-в-пиксель не гарантирую. Если
> `orthogonalEdgeStyle` начнёт добавлять лишние изгибы — верну `edgeStyle=none`
> (тогда углы будут острые, но маршрут строго наш).

## [0.132.0] - 2026-11-15

### Изменено (стрелки)

- **Стрелки чуть крупнее** и **упираются в рамку блока**: SVG-маркер увеличен
  (`13×8`, `refX=13`), концы рёбер доведены до края блока (убраны отступы −4/−2 px);
  в `.drawio` — `endSize=8; endWidth=8`.
- Правка в общем `plan_edges`/маркере — значит действует на SVG и .drawio одинаково.

## [0.131.0] - 2026-11-15

### Изменено (единый источник стиля и геометрии — под будущие улучшения)

- **Палитра из одного места.** Стили draw.io (`ROLE_STYLE`) теперь **выводятся из `ROLE_COLORS`**
  (как в SVG). Меняешь цвет/шрифт в одном месте — применяется к обоим форматам.
- **Маршрут рёбер из одного места.** Добавлен общий `plan_edges(...)`: считает ортогональные
  пути (прямые/доглеги/петли) один раз; **SVG** рисует их как `rounded_path`, **`.drawio`**
  запекает те же точки как waypoints. Раньше алгоритм был продублирован в двух рендерах.
- Итог: будущие улучшения стиля (цвета, формы, изгибы, отступы, шрифты) правятся **в одном
  месте** и автоматически действуют на SVG и .drawio.

### Тесты

- 72 теста диаграмм/каталога/dual-format зелёные; ruff чист.

## [0.130.0] - 2026-11-15

### Исправлено

- **Round-trip правки не портит SVG-вложение.** `POST /diagram/replace` раньше всегда
  перезаписывал байты файла как `.drawio` XML — даже если вложение было `.svg` (имя `.svg`,
  а содержимое drawio → сломанный просмотр/скачивание). Теперь формат сохраняется по
  расширению: `.svg`-вложение перегенерируется в **свежий SVG** из модели, `.drawio` —
  в drawio XML. Превью SVG и так строится на лету из модели (`GET /diagram/svg`).

### Тесты

- `test_replace_on_svg_attachment_keeps_valid_svg_bytes`: после `replace` SVG-вложение
  остаётся валидным SVG (нет `<mxfile`).

## [0.129.0] - 2026-11-15

### Изменено

- **`create_diagram` умеет выдавать SVG и `.drawio` из ОДНОГО вызова** (`formats: [svg, drawio]`).
  Раньше модель генерировала две схемы отдельными вызовами — отсюда расхождения (структура,
  стороны ветвлений «да/нет»). Теперь оба файла строятся из одной модели: одинаковые узлы,
  связи, изгибы. `formats` по умолчанию `[svg]`.
- **Авто-упоминание файлов в ответе.** Если модель сгенерировала файлы, но не назвала их в
  тексте (писал «два файла выше» без имён), сервер дописывает строку `Файлы: \`имя1\`, \`имя2\``
  — клиентский линковщик делает их кликабельными (предпросмотр по клику).

### Тесты

- `test_diagram_formats.py`: dual-format из одной модели, дефолт svg, сбор `files` для
  привязки вложений. Плюс 35 тестов doc/attachments/tool_loop зелёные.

## [0.128.0] - 2026-11-15

### Изменено (паритет изгибов SVG ↔ .drawio)

- **Запекание маршрута рёбер в `.drawio`.** Теперь `render_drawio_xml` считает те же
  ортогональные пути (прямая вертикаль/доглег, петли — короткой дорожкой со стороны
  источника), что и SVG, и записывает их как явные `waypoints` (`<Array as="points">`) со
  стилем `edgeStyle=none`. Раньше draw.io сам пере-роутил рёбра при открытии — отсюда
  расхождение изгибов в редакторе. Теперь редактор рисует **наши** изгибы.
- Прямые вертикальные связи остаются без лишних точек (viewBox чистый).

### Тесты

- `test_diagrams.py`/`test_create_drawio.py`/`test_diagram_model.py`/`test_skill_golden.py`
  — 47 passed; round-trip парсер `.drawio` не затронут.

## [0.127.0] - 2026-11-15

### Изменено (паритет SVG ↔ .drawio)

- **`create_drawio` принимает и сохраняет `group`** (как `create_diagram`) — устранено
  расхождение в данных: у SVG-модели были группы (Подготовка/Вода/…), у .drawio — нет.
- **Шрифт в стилях .drawio** (`fontFamily=Inter, Helvetica, sans-serif`) — текст в редакторе
  draw.io ближе к нашему SVG.

### Замечание

- Сверка двух локально сгенерированных файлов: структура **идентична** (19 узлов/20 связей,
  те же подписи и метки). Остающиеся визуальные отличия в редакторе draw.io — это его
  собственный роутер рёбер/шрифты. Точный паритет — через **запекание наших waypoints** в
  `.drawio` (следующий шаг, отдельная доработка `render_drawio_xml`).

## [0.126.0] - 2026-11-15

### Исправлено (обрыв reasoning-моделей по лимиту вывода)

- **Per-model лимит вывода** (как `limit.output` в OpenCode). Раньше все модели
  использовали один глобальный `SYNCHRO_AI_MAX_OUTPUT_TOKENS`; reasoning-модель (DeepSeek)
  тратила его на размышление и обрывалась (`finish_reason=length`). Теперь
  `model_output_tokens` задаёт лимит по семейству (deepseek/gemini — 32768, claude/gpt-oss/
  qwen3/mistral — 16384), точное совпадение/длиннейший префикс, иначе — глобальный дефолт.
  Переопределяется `SYNCHRO_MODEL_OUTPUT_TOKENS` (JSON). Провайдер `openai_compatible`
  берёт `max_tokens` из этой карты.
- Разведены два разных лимита: **контекстное окно** (~1M, индикатор/сжатие) и **лимит
  генерации** (`max_tokens`, reasoning+ответ).

### Тесты

- `test_provider_output_tokens.py`: резолв по префиксу, точному ключу, дефолту; `_payload`
  использует per-model `max_tokens`.

## [0.125.0] - 2026-11-15

### Исправлено

- **Экспорт PNG/PDF из `.svg` (модельного) теперь работает.** Модельные SVG часто несут
  только `viewBox` без `width/height` → при растеризации `naturalWidth=0`, и экспорт молча
  падал. Добавлена нормализация: размеры берутся из `viewBox` и подставляются перед
  растеризацией.
- **Пилюля-терминатор у старых `.drawio`.** Признак «пилюли» теперь не только по синему
  цвету, но и по `arcSize≥40`, поэтому терминаторы старых файлов рисуются пилюлей, как в
  SVG.

## [0.124.0] - 2026-11-15

### Исправлено (превью и экспорт схем)

- **Корень проблем — размеры SVG.** Превью `.drawio` и `.svg` отдавали `width="100%"`,
  из-за чего SVG не имел собственных размеров: ломался экспорт (`naturalWidth=0` → «ничего
  не происходит»/обрезка), а зум клипал. Теперь SVG имеет **явные `width`/`height` + viewBox**,
  а подгонка под окно делается CSS. Экспорт рендерит **полную** схему, а не видимый кусок.
- **Единый масштаб для `.svg` и `.drawio`.** Оба превью масштабируются одинаково: дефолт —
  вписывание по ширине, зум кнопками − / % / + расширяет область прокрутки (без клиппинга),
  а не растягивает поверх (раньше был `transform: scale`, который обрезал).
- **Экспорт PNG/PDF из `.svg` теперь работает** — для image-превью SVG-текст берётся из
  blob и растеризуется (раньше для `.svg` экспорт молча ничего не делал).
- **Полосы прокрутки** для больших схем появляются корректно при увеличении.

## [0.123.0] - 2026-11-15

### Исправлено (ощущение «зависания» в чате)

- **«Отправляется…» больше не висит весь ответ.** Раньше индикатор отправки под
  сообщением пользователя снимался только при завершении стрима — на «рассуждающей» модели
  с несколькими раундами инструментов это выглядело как зависание. Теперь, как только сервер
  подтвердил сообщение (`meta`-событие с `user_message_id`), «Отправляется…» снимается;
  дальше виден обычный прогресс шагов. Диагностика показа: прогон не завис — модель сделала
  `create_drawio` → ошибку `render_svg` → повтор `render_svg` (успех), ~90 с.

## [0.122.0] - 2026-11-15

### Исправлено (визуал диаграмм)

- **Формы блоков совпадают между SVG и `.drawio`**: терминатор — «пилюля» (в SVG теперь
  `rx=h/2`, как `arcSize=50` в drawio), решение — **ромб** (в SVG `<polygon>`, в drawio
  `rhombus`), обычный шаг — скруглённый прямоугольник. Раньше decision был прямоугольником
  в обоих, отсюда расхождение и «квадратные» схемы.
- **Петли (back-edge) больше не дают «лишнюю линию в никуда»**: возвратное ребро идёт по
  дорожке со стороны блока-источника (левый блок → левая дорожка), коротким путём, не
  пересекая соседние блоки.
- **Превью `.drawio` не «раздуто»**: SVG-превью (`drawioToSvg`) отдаётся с `width=100%`
  (fit-to-width) и `preserveAspectRatio`, как компактное превью `.svg`; добавлены
  **кнопки масштаба** (внизу по центру: − / процент / +), как в OpenCode.
- **Фронт-рендер `.drawio`** узнаёт фигуры: рисует `rhombus` как `<polygon>`, `ellipse`
  как `<ellipse>`, терминатор как пилюлю — превью после правки в draw.io соответствует
  бэкенд-генерации.
- **Компактные кнопки превью**: подписи сокращены («В draw.io», «Загрузить», «.drawio»,
  «PNG», «PDF»); полные подсказки остались в `title`.

### Закреплено (идея, не реализовано)

- В план (`skills-platform-plan.md`, часть K) закреплена идея скилла **`create_bpmn`**
  (BPMN 2.0): модель с типизированными узлами → SVG + валидный `.bpmn`; реализация — позже.

## [0.121.0] - 2026-11-15

### Улучшено (аудит скиллов по лучшим практикам)

- Прошёлся по каталогу скиллов и привёл описания/параметры к задаче-центричному виду
  (чек-лист `skills-internals.md` §9): теперь `description` говорит **когда** применять,
  **что возвращает** и **чего НЕ делает**, а параметры имеют `description` с форматом и
  источником. Затронуты: `search_history`, `list_project_chats`, `get_current_time`,
  `list_presets`, `list_models`. Каталог валиден (31 скилл), golden/registration-тесты
  зелёные.

## [0.120.0] - 2026-11-15

### Новое (S6: паритет-харнесс с OpenCode)

- **`scripts/skills_parity.py`** — командный харнесс: прогоняет один и тот же набор промптов
  через чат-стрим Synchro (с пресетом/ролью/моделью) и пишет JSON-отчёт: какой промпт →
  какие скиллы вызваны (`tool_calls`) + финальный ответ. То же самое можно прогнать в
  OpenCode CLI и сравнить результат по качеству (выбор инструмента, стиль ответа). Это
  инструмент для команды при курировании пула, не клиентский код.
- Критерии паритета и порядок сравнения — в `docs/04-agents/skills-platform-plan.md` (S6).

## [0.119.0] - 2026-11-15

### Новое (S5: курирование пула доверенных скиллов)

- **Поля курирования у `Skill`**: `trust` (platform|user|community), `version`
  (`X.Y.Z`), `review_status` (draft|reviewed|published) с валидацией в парсере каталога;
  детерминированным platform-скиллам (`create_diagram`, `create_drawio`, `doc_generate`,
  `render_svg`, `webapp_generate`) явно проставлено `trust: platform`, `version: 1.0.0`,
  `review_status: reviewed`.
- **Golden-тесты** `tests/test_skill_golden.py`: замороженные входы → ожидаемое содержимое
  (пастельные роли и экранирование SVG, корневые ячейки mxGraph, markdown/html-билдеры,
  docx/pdf-валидность, санитизация render_svg) — страхуют пул от тихого дрейфа.
- **Сервис курирования** `services/skill_curation.py`: `check_catalog_integrity`
  (каталог ↔ обработчики) и `skill_failure_rates` (агрегат отказов по `tool_runs`,
  scoped по владельцу/периоду, ранжирован по доле ошибок).
- **Admin-эндпоинты** (owner-only): `GET /admin/skills/integrity` и
  `GET /admin/skills/coverage`.

### Проверено

- Backend полный **1255 passed** (3 skip — предсуществующие WS-флейки). Ruff чист.

## [0.118.0] - 2026-11-15

### Новое (S4: исполнение кода user/community-скиллов на устройстве)

- **Capability `skill.run`** (device-only) — локальная песочница пользовательских скиллов.
- **Новый вид задачи устройства `skill_run`**: `AgentTaskCreate.kind` допускает
  `run|mcp|skill_run`; фрейм WS несёт `tool`+`arguments`; `dispatch_and_wait` параметризован
  (`kind=...`) — speech по-прежнему `mcp`.
- **Направление кода на устройство**: если привязанный к чату user-скилл помечает код
  device-only (исполняется на устройстве, а не на сервере), вызов `run_python/write_file/
  read_file` уходит в локальную песочницу устройства через `skill_run` (нет серверного
  фолбэка по умолчанию). Platform-роли без такого маркера по-прежнему исполняют код на
  сервере.
- **User-skill `executors`**: у пользовательских скиллов появилось поле `executors`
  (миграция `0056`); `is_device_code_skill`/`user_skill_runs_on_device` решают, куда уходит
  код.
- **Надёжность**: таймаут/тишина устройства превращаются в аккуратную ошибку
  «устройство не ответило» в чате, а не в обрыв стрима.
- **Десктоп (Rust)**: новый вид задачи + `run_skill_run_task` — исполнение скрипта в
  локальной песочнице (sanitized env, свежий temp-workdir, таймаут+kill, усечение вывода,
  best-effort RLIMIT, интерпретатор `python -I` с fail-fast; допуск только известных
  user-скиллов). Изоляция — defense-in-depth, не контейнер (честно задокументировано).

### Проверено

- Backend полный **1242 passed** (3 skip — предсуществующие WS-флейки).
- Desktop `cargo fmt/clippy/test/build` зелёные (57 тестов).
- Production-shape тест: реальный каталоговый `run_python` + device-marked user-скилл
  действительно уходят на устройство (device > server).

## [0.117.0] - 2026-11-15

### Новое (S3: синхронизация пользовательских скиллов между устройствами)

- **Уведомления устройств.** Новый хелпер `push_to_user_devices` рассылает `skills_changed`
  онлайн-устройствам владельца после create/update/delete/import скилла (best-effort,
  сбой не роняет запрос).
- **WS-путь для устройства.** Десктоп-агент по `skills_changed` шлёт `get_diff`; сервер
  отвечает `skills_diff` (added/updated/removed/server_time) — прямо по существующему
  авторизованному WS, без нового HTTP-пути. Ответ без `instruction_body`.
- **HTTP для фронта:** `GET /user-skills/summary` (`{items:[{key,updated_at}]}`) и
  `GET /user-skills/diff?since=` (`{added,updated,removed,server_time}`), строго скоуп по
  `user_id`.
- **Десктоп (Rust):** кэш `user_skills-cache.json` (key+version) в `state_dir`, армы
  `skills_changed`/`skills_diff` + merge/prune, полный refetch при подключении. Код —
  только в `desktop/agent/src/main.rs`.
- **Фронт:** «Мои скиллы» автообновляются каждые 5 с и при возврате на вкладку
  (`visibilitychange`), с in-flight guard; изменения с другого устройства подхватываются
  без ручного обновления.

### Проверено

- Backend полный **1231 passed** (3 skip — предсуществующие WS-флейки Windows).
- Desktop `cargo fmt/clippy/test/build` зелёные (44 теста).
- Frontend typecheck + vitest зелёные.

## [0.116.0] - 2026-11-15

### Новое (S2: пользовательские скиллы из SKILL.md)

- **«Мои скиллы»** — пользователь/владелец импортирует `SKILL.md` (вставкой текста или по
  GitHub-ссылке) как пользовательский скилл: имя, тело-инструкция, привязка к роли,
  белый список инструментов, вкл/выкл.
- Таблица `user_skills` (миграция `0055`), CRUD `/user-skills` и `/user-skills/import`.
  Парсер YAML-фронтматтера; загрузка по URL — SSRF-safe (https-only, allowlist
  github/raw.githubusercontent, лимит размера и редиректов).
- **Серверный белый список**: у привязанного скилла с непустым `tool_allowlist` вызов
  инструмента вне списка блокируется в tool loop до обработчика (модель не может обойти),
  чат без скилла — no-op.
- **Оверлей инструкции в промпт**: тело привязанного скилла добавляется отдельным
  `system`-блоком «[Пользовательский скилл: <name>]» на пути стрима и сжатия; базовые
  промпты не раскрываются, `instruction_body` клиенту не отдаётся.
- Фронт: секция «Мои скиллы» на вкладке «Данные» + редактор импорта (вставка/URL), выбор
  роли и белого списка; при правке существующего скила тело не перезагружается (read-only
  заметка), PATCH не шлёт тело.
- Исправление контракта: `instruction_body` опционален в read-типе (бэкенд его не
  отдаёт), обязателен в write; удалены ложные моки в тестах.

### Тесты

- Бэкенд `test_user_skills.py` (parser, SSRF-safe fetch, CRUD, allowlist-gate, overlay,
  ownership/422). Фронтенд: `userSkillsApi`, `UserSkillEditorModal`, i18n-parity.
- Полный бэкенд-прогон **1221 passed**; фронт typecheck + vitest.

## [0.115.0] - 2026-11-14

### Изменено (диаграммы: каноническая модель + round-trip, D2/D3/D5)

- **Каноническая модель диаграммы.** У сгенерированных схем (SVG и `.drawio`) теперь
  хранится единый источник истины — JSON-модель `{title, direction, nodes, edges}` в
  столбце `workspace_files.diagram_model` (миграция `0054`). SVG и `.drawio` всегда
  пересобираются из неё заново — не расходятся между форматами.
- **Round-trip редактирования.** Новые эндпоинты: `GET …/diagram` (модель),
  `GET …/diagram/svg` (свежий SVG), `GET …/diagram/drawio` (редактируемый файл),
  `POST …/diagram/replace` (приём отредактированного `.drawio` или `model` → обновление
  модели на месте). Парсер `services/diagram_roundtrip.py` загружает обратно
  отредактированный `.drawio` идемпотентно.
- **UI правки/экспорта** в просмотрщике: «Редактировать в draw.io» (сжатый `#create` URL
  с автолейаутом), «Загрузить правку» (`.drawio` → `replace` → обновить превью),
  «Скачать .drawio», «Экспорт PNG» (нативный canvas) и «Экспорт PDF» (`jspdf`).
- **Исправление**: URL замены — теперь `…/diagram/replace` (без `.json`), что совпадает
  с роутом бэкенда; кнопка «Загрузить правку» снова работает.

### Тесты

- `test_diagram_model.py` (6): хранение модели, round-trip идемпотентность, HTTP-эндпоинты,
  владение (cross-user 404), валидация (422).
- Фронтенд: `diagramApi.test.ts`, `AttachmentViewerDialog.test.tsx`, расширения
  `documentPreview.test.ts`.

## [0.114.0] - 2026-11-14

### Изменено (S1: тиры скиллов)

- **Исполнители скиллов.** `Skill` получил поля `executors` (по умолчанию `("server",)`) и
  `resource_class` (по умолчанию `"light"`); валидация каталога проверяет исполнителей из
  `{server,cloud,device}`. `run_python/write_file/read_file` помечены
  `executors: [server]` + `resource_class: heavy` (переходный шаг, детали — часть G.4 плана).
- **Гейт «требуется устройство»** в tool loop: для скилла без `server` в executors и при
  недоступном исполнителе (нет онлайн-устройства/облака) чат возвращает
  «инструмент … недоступен: требуется устройство» и пишет запись в `tool_runs`. Для всех
  существующих серверных скиллов гейт — no-op (поведение не меняется).
- **Хелпер доступности** `services/skills_executors.py`: использует существующие
  capabilities/онлайн-устройства, изоляция по `user_id`.

### Документация

- `skills-internals.md` §3 обновлён под S1 (поля `executors`/`resource_class`); добавлены
  разделы «как создаются/развиваются скиллы, харнесс, кто верифицирует» (§6), простые
  примеры (§7), интеграции ассистента: сервер vs MCP/десктоп (§8).
- `skills-platform-plan.md`: часть G (контракт S1) отмечена реализованной; часть H —
  конспект готовых draw.io-инструментов. Удалён отдельный `research-drawio-skills.md`
  (содержимое влито в план).

## [0.113.0] - 2026-11-14

### Изменено (диаграммы)

- **Единый модуль диаграмм** `backend/app/skills/diagrams.py`: общий лейаут
  (`layered_layout`), роли и палитра, оба рендера (SVG `render_svg_diagram` и draw.io
  `render_drawio_xml`) строятся из **одного источника** (общие константы геометрии) — SVG и
  `.drawio` всегда согласованы. `create_diagram`/`create_drawio`/`render_svg` сохранены без
  изменения сигнатур; старые приватные имена оставлены как алиасы для совместимости.
- **Тесты качества** `backend/tests/test_diagrams.py`: слои, ветвления, циклы, отсутствие
  пересечений блоков, согласованность геометрии SVG/drawio, детерминизм, экранирование,
  роли.
- **Качественный рендер `.drawio→SVG`** во фронтенде: ортогональные рёбра (доглеги от
  боков/низа блоков), подписи рёбер с ореолом, скругления и «пилюля» терминатора, общая
  тень, анти-алиасинг стрелки; сжатые `.drawio` (base64+deflate) декодируются.
- **Документация по скиллам расширена**: `skills-internals.md` получает разделы «как
  создаются/развиваются скиллы, харнесс, кто верифицирует», простые примеры и каталог
  интеграций (сервер vs MCP/десктоп); в `skills-platform-plan.md` добавлена часть H
  (готовые draw.io-инструменты: гайд AI-генерации, `#create` автолейаут, drawio-skill) и
  часть G (контракт S1).

## [0.112.1] - 2026-11-14

### Исправлено

- **Регистрация по инвайту снова работает.** `register_user` при
  `SYNCHRO_ALLOW_REGISTRATION=false` (значение по умолчанию) отклонял регистрацию с `403`
  ещё до проверки кода приглашения — поэтому валидный инвайт не срабатывал. Теперь
  **валидный инвайт всегда разрешает регистрацию**, даже когда открытая регистрация
  выключена; невалидный код фатален только в режиме «только по инвайтам».
- **Коды приглашений без неоднозначных символов.** Новые коды — 12 символов из алфавита
  без `I`, `O`, `0`, `1` (плюс `l`/`1` не путаются), чтобы владелец мог прочитать и ввести
  код без ошибок. Старые инвайты работают как раньше.

### Изменено

- Убран дубль `create_diagram` в наборе тестового каталога скиллов (чистый `ruff`).

## [0.112.0] - 2026-11-14

### Исправлено

- **Упоминания файлов в ответе всегда кликабельны.** Имя файла в инлайн-коде
  (`` `файл.svg` ``) тоже превращается в ссылку на просмотр; ссылка работает, даже если
  файл привязан к другому сообщению чата (упоминания берутся из всех вложений чата).
- **Файлы чатов изолированы.** Сгенерированные файлы чата без проекта лежат в
  подпапке `chat-<id>` скрытого проекта, поэтому нумерация `(2)`, `(6)` между разными
  чатами больше не возникает.
- **Удаление чата удаляет его файлы** из скрытого проекта (и с диска), чтобы не
  копились «сироты».

### Изменено

- **`docs/04-agents/skills-internals.md` дополнен схемами**: уровни опасности, песочница,
  пресет→роль→скилл, слои защиты при импорте скиллов (`docs/assets/skills.*.svg`).
- **`docs/04-agents/skills-platform-plan.md`** — план: диаграммы с редактированием (единая
  модель → SVG/.drawio/PDF) и пул доверенных скиллов (тиры platform/user/community,
  маршрутизация, паритет с OpenCode); схемы `skills.tiers.svg`, `diagrams.pipeline.svg`.
  Части C–F добавлены: надстройка пользователя над нашими скиллами без утечки,
  гейт исполнения по устройству/MCP, классификация «сервер / десктоп-MCP / нельзя»
  (`skills.executors.svg`) и совместимость с OpenCode.

## [0.111.0] - 2026-11-14

### Изменено

- **`create_diagram` выровнен с `create_drawio`.** Оба используют одни размеры/отступы
  (240×70, gap 60/50) и один алгоритм слоёв; `create_diagram` теперь принимает явные
  `x`/`y`/`w`/`h`. При одинаковых входных данных блоки располагаются одинаково.
  Точное совпадение «пиксель в пиксель» между SVG и `.drawio` невозможно (разные
  рендеры: наш SVG vs движок draw.io), но **геометрия совпадает**.
- **В `docs/04-agents/skills-internals.md` схемы перерисованы в аккуратные SVG**
  (`docs/assets/skills.two-worlds.svg`, `skills.opencode-flow.svg`,
  `skills.synchro-flow.svg`) вместо ASCII-блоков — пастельный стиль, тени, стрелки.

## [0.110.0] - 2026-11-14

### Добавлено

- **Документ `docs/04-agents/skills-internals.md`** — подробное объяснение механизма
  скиллов в OpenCode и в Synchro: термины, progressive disclosure, tool loop,
  пресеты/роли, песочница, схемы (ASCII/mermaid), сравнительная таблица и анализ
  безопасности пользовательских скиллов из GitHub.

### Исправлено

- **Повторная генерация больше не плодит копии файлов.** При совпадении имени
  сгенерированного файла в том же чате прежний (привязанный к ответу ассистента или
  ещё не привязанный) удаляется и заменяется новым — вместо файлов `(2)`, `(3)`, `(4)`.
  Пользовательские загрузки с тем же именем не затрагиваются.

## [0.109.0] - 2026-11-14

### Исправлено

- **Вложение, созданное инструментом, теперь сразу видно под ответом.** После
  завершения стрима список вложений перечитывался только при совпадении id чата,
  и при создании/переключении чата файл мог «не появиться» до ручного обновления.
  Теперь сообщения и вложения перечитываются всегда (они привязаны к текущему
  чату), поэтому SVG/`.drawio`, созданные `create_diagram`/`render_svg`, сразу
  показываются под ответом.

## [0.108.0] - 2026-11-13

### Добавлено

- **Скил `render_svg`** — модель рисует SVG сама (точные координаты блоков, линий,
  подписей), сервер санитизирует (без `<script>`, `<foreignObject>`, `<image>` и
  внешних ссылок) и сохраняет как картинку-вложение. Это даёт «ручную» аккуратную
  вёрстку, недоступную авто-генератору.
- **`create_drawio` принимает явные координаты** (`x`,`y`,`w`,`h` у узла): модель
  может задать точную геометрию, а файл остаётся редактируемым в draw.io. Без
  координат работает прежняя авто-раскладка.
- **Скил `list_skills`** — ассистент видит каталог скиллов (ключи, названия,
  описания, уровень опасности, tier). Решает проблему «не вижу ключ скилла схем»:
  теперь можно узнать точный ключ для настройки пресета/роли.

## [0.107.0] - 2026-11-13

### Исправлено

- **Кривые петли в `create_diagram`.** Обратные рёбра («нет → назад») рисовались
  длинными сплайнами через всё полотно. Теперь они идут **ортогональными дорожками
  сбоку** (прямые + короткие скругления), у каждой петли своя полоса, чтобы не
  накладывались, и добавлен запас по ширине холста, чтобы петли не выходили за
  границы. Прямые переходы стали ровными (без «гуляющих» кривых).

## [0.106.0] - 2026-11-13

### Добавлено

- **Упоминания файлов в ответе стали кликабельными.** Если ассистент пишет имя
  файла (например `borsch.svg` или `borsch-final.drawio`), которое есть среди
  вложений сообщения, это имя становится ссылкой: клик открывает файл во вьювере.
  Ссылки `javascript:` и прочие схемы по-прежнему вычищаются.

### Исправлено

- **SVG открывается во вьювере.** `buildDocumentPreview` собирал Blob без типа,
  поэтому `<img>` не рисовал SVG (пустой экран). Теперь Blob получает корректный
  `mime` по расширению.
- **Вложение не «пропадает», если картинку не отрисовать.** При ошибке загрузки
  изображения показывается обычный чип файла (кликабельный), а не битая картинка.

Тесты: фронтенд 837 passed, typecheck/build зелёные.

## [0.105.0] - 2026-11-13

### Изменено

- **`create_diagram` переписан в слоистый house-style SVG.** Раньше он умел только
  линейный столбец — ветвления (кастрюля/сковорода) не раскладывал и выглядел «плоско».
  Теперь: раскладка по слоям вдоль потока (параллельные ветки — рядом), ролевые
  пастельные цвета (начало/решение/шаг), перенос длинных подписей, тень карточек,
  стрелки с наконечником, заголовок. Похоже на ручную редакционную схему.
- **SVG-схемы снова показываются миниатюрой в чате.** Эндпоинт скачивания отдаёт
  `application/octet-stream`, и превью-картинка не рендерилась. Теперь блоб
  переупаковывается с настоящим `mime` вложения (`image/svg+xml`), и SVG/PNG
  показываются как изображение.

### Как использовать
- Для красивой схемы — скил `create_diagram` (SVG, доступен во всех чатах).
- Для редактируемого файла — `create_drawio` (.drawio, слоистый layout).

## [0.104.0] - 2026-11-13

### Добавлено

- **Полный итеративный цикл агента (A4): рабочая папка песочницы и файлы.**
  - Раннер `sandbox` получил per-chat рабочую папку (`/tmp/ws/<chat>`) и операции
    `write`/`read`/`reset`; `run` исполняет код в этой папке (cwd в `sys.path`, так
    что `import` видит записанные модули). Лимиты: ≤50 файлов, ≤512 КБ/файл, ≤4 МБ
    на папку, чтение ≤64 КБ; пути относительные, выход за папку запрещён.
  - Новые продуктовые скилы `write_file` (confirm) и `read_file` (safe); `run_python`
    пробрасывает папку чата. Назначены ролям `developer`, `architect`, `tester`.
    Так модель может: записать файл → выполнить → прочитать вывод/файл → поправить
    → перезапустить в одном ответе.
- **`create_diagram` (красивая SVG-схема) доступна во всех чатах** (добавлена в
  всегда-доступные скилы): раньше она была только у роли `documentalist`, из-за чего
  ассистент в обычном чате не мог нарисовать схему и описывал её словами.
- **`create_drawio`: настоящий слоистый layout.** Блоки раскладываются по слоям
  вдоль потока (а не матрицей 4×4), параллельные ветки — в одном слое, обратные
  рёбра-циклы («нет → ещё раз») не поднимают целевой блок наверх; блоки шире
  (240×70), текст не обрезается.

### Исправлено

- В раннере защита путей сделана кросс-платформенной (`realpath`+`commonpath`);
  размер файла выводится корректно в т.ч. на Windows.

Тесты: новые на слоистый layout (циклы, параллельные ветки) и на запись/чтение
каталога; полный бэкенд-набор и `ruff` зелёные.

## [0.103.0] - 2026-11-13

### Добавлено

- **Песочница показывает вывод кода в чате (полировка этапа 3.2).** В раскрытом
  «Ходе выполнения» под шагом `run_python` теперь виден stdout/stderr монофонтом
  (обрезанный, до 1500 символов). Backend прокидывает `detail` в tool-событие
  (`_detail_from_payload` в `app/services/chat.py`), фронтенд — тип
  `StreamToolEvent.detail` + рендер `<pre>` в `StepsProgress`. Раньше вывод видел
  только модель; теперь его видит и человек. Тесты: бэкенд (detail в событии) и
  фронтенд (сборка шагов + рендер). 835 фронтенд-тестов зелёные, `typecheck` чист.

### Исправлено

- **Версия приложения синхронизирована с `VERSION`.** `/health` показывал устаревшую
  `0.99.16`, потому что версия была захардкожена в `app/core/config.py` и
  `backend/pyproject.toml` отдельно от файла `VERSION`. Все три источника и
  `frontend/package.json` приведены к `0.103.0`.

## [0.102.0] - 2026-11-13

### Добавлено

- **Агентный режим, шаги A2 и A4 (завершение этапа 3.2).**
  - **A2** — в ленте «Ход выполнения» шаг `run_python` помечается бейджем
    «песочница» (RU/EN); подтверждение запуска идёт через `confirm: true`
    (пользователь соглашается в чате, модель передаёт флаг) — скил `danger: confirm`.
  - **A4** — итеративный цикл подтверждён тестом: модель вызывает `run_python`,
    читает вывод и вызывает снова в рамках одного ответа (до `max_tool_rounds`),
    каждый шаг пишется в `tool_runs`. Это и есть режим «как в OpenCode».
  Затронуто: `frontend/src/components/chat/StepsProgress.tsx` (+бейдж, +тест),
  локали RU/EN (`tool.sandbox`), `backend/tests/test_tool_loop.py`
  (+тест многораундовой итерации). `typecheck`, сборка и 834 фронтенд-теста
  зелёные; бэкенд-тесты — 1166+ зелёные (см. 0.101.0). Контракт и этапы —
  `docs/06-contracts/step-3.2-agent-mode-design.md` (A1–A4 готовы).

## [0.101.0] - 2026-11-13

### Добавлено

- **Агентный режим, шаг A3: изолированный раннер-контейнер для песочницы.** Новый
  сервис `sandbox` (образ `synchro-sandbox`, `sandbox/Dockerfile`, stdlib
  `sandbox/server.py`) исполняет код из скила `run_python` в отдельном
  контейнере с жёсткой изоляцией: собственная внутренняя сеть `sandbox_internal`
  (`internal: true` — без выхода в интернет), read-only rootfs, non-root,
  `cap_drop: ALL`, `no-new-privileges`, `mem_limit 256m`, `cpus 1.0`,
  `pids_limit 64`, `tmpfs /tmp`. Backend обращается к раннеру по HTTP
  (`SYNCHRO_SANDBOX_URL`); при отсутствии URL — фолбэк на локальный подпроцесс
  (dev/тесты). Теперь сбой/утечка исполняемого кода убивает только раннер, а не
  backend/БД; лимит памяти стал железным на уровне Docker. `build_images.ps1`
  собирает и выкладывает образ sandbox вместе с backend/web. Тесты — httpx-мок
  удалённого раннера; полный набор зелёный, `ruff` чист.
  Контракт и этапы — `docs/06-contracts/step-3.2-agent-mode-design.md`.

## [0.100.0] - 2026-11-13

### Добавлено

- **Агентный режим, шаг A1: скил `run_python` (серверная песочница).** Ассистент
  в чате выполняет короткий Python-скрипт в изолированном подпроцессе и получает
  stdout/stderr/код возврата — чтобы считать, проверять и итерировать (основа
  режима «как в OpenCode»). Изоляция: интерпретатор `-I -X utf8`, очищенное
  окружение (без `SYNCHRO_*`/токенов/БД), временная рабочая папка, таймаут
  (1–30 с), лимиты POSIX (CPU/память/размер файла/процессы), обрезка вывода 16 КБ.
  `danger: confirm`; назначен роли `developer`. Реализация —
  `backend/app/services/code_sandbox.py` и обработчик `run_python` в
  `backend/app/skills/handlers.py`; каталог — `backend/app/skills/catalog.yaml`.
  Контракт и этапы A1–A4 — `docs/06-contracts/step-3.2-agent-mode-design.md`.
  Тесты — `backend/tests/test_code_sandbox.py`; полный набор зелёный, `ruff` чист.
  Ограничение (честно): полной изоляции сети/ФС нет — это этап A3 (отдельный
  раннер-контейнер); ПК-агента у пользователей пока нет, поэтому первый
  исполнитель — серверная песочница.

## [0.99.16] - 2026-11-13

### Исправлено

- **Превью больше не обрезает ширину**: убран фиксированный лимит ширины листа для таблиц и
  диаграмм; лист занимает всю доступную ширину, а SVG-диаграмма масштабируется под экран
  (`max-width: 100%`, сохраняя пропорции), вместо горизонтальной прокрутки.

## [0.99.15] - 2026-11-13

### Добавлено

- **Превью таблиц и drawio в чате и файлах проекта**: CSV-файлы открываются как
  таблица (как XLSX/XLS/ODS), а диаграммы `.drawio`/`.dio` конвертируются в SVG и
  показываются прямо в окне просмотра. Поддержаны и обычные, и **сжатые** `.drawio`
  (формат draw.io по умолчанию: base64 + raw-deflate, декодируется через `pako`),
  несколько страниц диаграммы выводятся подряд.

### Изменено

- Таблицы и диаграммы показываются на чистом белом листе без тяжёлой рамки; широкие
  таблицы и диаграммы прокручиваются, SVG центрируется.

## [0.99.14] - 2026-11-13

### Изменено

- **Превью DOCX — чистый лист на тёмном фоне**: убрана серая подложка `docx-preview`
  (`.docx-wrapper`), вокруг страницы больше нет рамок — белый лист лежит на размытом фоне.
- **`.doc` — быстро, без тяжёлого рендера**: legacy Word показывается как обезличенный
  текст на белом листе + скачивание. Из образа убраны LibreOffice и `wvHtml`.

### Оптимизация нагрузки (план `docs/archive/contracts/viewer-load-plan.md`)

- **Обезличивание один раз**: текст и число замен предвычисляются при извлечении
  (`anonymized_text`, `anonymized_redactions`, миграция `0053`); `/text` и контекст чата
  больше не запускают `anonymize` на пути запроса.
- **HTTP-кэш `/text`**: `ETag` + `Cache-Control: private, max-age=60`, ответ `304`.
- **Постраничный текст**: `/text?offset&limit`; UI грузит по 20 000 символов («Показать ещё»).
- **Клиентский кэш**: байты и текст файла кэшируются по id на сессию; повторное открытие
  не делает новых запросов; текст грузится лениво (только по вкладке «Текст»).
- **CSP `img-src`** ужесточён до `'self' data: blob:` — без внешних доменов.

## [0.99.13] - 2026-11-13

### Изменено

- **Превью DOCX — без рамки вокруг листа**: убран белый блок с закруглением и тенью по
  периметру; белый лист документа теперь лежит прямо на тёмном фоне (как превью картинки).

## [0.99.12] - 2026-11-13

### Добавлено

- **Честный рендер `.doc` (точная вёрстка)**: старый бинарный Word-документ сервер
  конвертирует в `.docx` (LibreOffice), а браузер рисует документ через `docx-preview` —
  со шрифтами, размерами, отступами, табуляцией и таблицами, как в оригинале. Без PDF.
  Эндпоинты `/preview-docx` для вложений чата и файлов проекта; `wvHtml` остаётся резервом.

### Изменено

- **Единое окно превью**: файлы проекта теперь открываются в том же богатом просмотрщике,
  что и вложения чата (DOCX/PDF/картинки/таблицы/drawio + вкладка «Текст»), вместо простого
  текстового просмотра.
- **Файлы проекта — имя папки и дерево**: над списком файлов показывается имя проекта как
  корневая папка, папки/подпапки раскрываются деревом.
- **Превью DOCX ближе к экрану**: контейнер шире, отступы от рамки меньше.

## [0.99.11] - 2026-11-13

### Изменено

- **Word-документы в превью — честный рендер**: `.docx` теперь рисуется через `docx-preview`
  прямо в интерфейсе — со шрифтами, размерами, отступами, табуляцией и таблицами, как в
  оригинале (вместо упрощённого HTML). `.doc` — по-прежнему серверный HTML (`wvHtml`).

## [0.99.10] - 2026-11-13

### Изменено

- **Тёмная тема — основной фон чуть светлее**: `#0c1014` → `#12181e`, чтобы меньше уставали
  глаза. Панели (`#1d2630`) остаются заметно светлее фона, интерфейс не сливается.

## [0.99.9] - 2026-11-13

### Исправлено

- **Старый `.doc` в превью**: backend конвертирует `.doc` в HTML через `wvHtml` (таблицы и
  разметка сохраняются), клиент показывает результат в просмотрщике. Для прочих форматов
  без форматированного превью показывается извлечённый текст.

## [0.99.8] - 2026-11-13

### Добавлено

- **Превью документов** во вложениях и файлах: Word (DOCX → HTML с форматированием),
  Excel (XLSX/XLS/ODS → таблицы по листам), PDF (встроенный просмотрщик), **draw.io**
  (mxGraph XML → SVG), картинки. Скачивание оригинала сохранено.

## [0.99.7] - 2026-11-13

### Документация

- **Бизнес-план (`business-model.md`) переработан** вокруг **10 кейсов/сегментов** (A–G +
  новые H·I·J): главная мысль, боли → фичи → тарифы, сводная матрица кейсов (§2.1), что
  покупает каждый сегмент и как расширяется, единый тарифный пул **T0–T5**, решение по выбору
  модели (умный роутинг по умолчанию + свобода выбора), чувствительность (§11.1: токены ×2,
  дешёвое смешение), VRIO и pre-mortem.
- **Пакет «Бизнес-документы»** — спека `design/package-business-documents-design.md`
  (пресет `business_documents`, роль `account_reviewer`, шаблоны, критерии приёмки);
  `packages.md` обновлён (генерация XLSX закрыта скиллом `doc_generate`).
- **Каталог пакетов с ценами** (`packages.md`) — 7 пакетов-результатов (Бизнес-документы,
  Юр.документы, Сайт, Магазин, Карточки, Контент-план, Аналитика) как надстройка слоя 2
  к тарифному пулу (T2–T5).
- **Новые сегменты кейсов** (§1.1): усилены D (научная верификация), E (приватный семейный
  секретарь), F (агентный контент-пайплайн); добавлены H (фрилансер/solopreneur — ядро),
  I (финансист МСБ), J (юрист для МСБ/не-юриста); приоритетная тройка **C · H · B**.

### Добавлено

- **Приложение «Synchro Node»** (эволюция настольного клиента из `desktop/`): переименовано,
  добавлена иконка (окно, панель задач, ярлыки), кастомный фреймлесс titlebar с кнопками
  «свернуть/развернуть/закрыть» **справа** (в стиле OpenCode) и перетаскиванием окна.
- **Локальный синтез Qwen3-TTS** в `synchro-mcp` через **llama.cpp** (`llama-tts`, GGUF) —
  нативно на Windows и Linux, без WSL: при заданных `SYNCHRO_QWEN3_TTS_BIN`, `_MODEL`, `_MMPROJ`
  инструмент `speech.tts` вызывает `llama-tts -m … -mm … --tts-lang ru --tts-speaker-file …`,
  иначе — прежний Piper. Проверено вживую на Windows: 1.7B Q4_K_M + mmproj Q8 ≈ 1.5 ГБ,
  RTF ~1.9x, 24 кГц.
- **Экран «Пакеты и настройки»** в Synchro Node: пакет «Голос на этом ПК» (Piper + whisper.cpp)
  и пакет «Qwen3-TTS» (нативно на Windows и Linux через llama.cpp).
- **Установка Qwen3-TTS из приложения**: кнопка «Установить Qwen3-TTS» скачивает движок
  llama.cpp (`llama-tts` + DLL, ~24 МБ) и модель 1.7B (Q4 + mmproj, ~1.5 ГБ) с прогрессом,
  кладёт в `%LOCALAPPDATA%\Synchro\qwen3` и прописывает пути агенту. Движок выбирается
  автоматически: Qwen3-TTS, если установлен, иначе Piper. При наличии NVIDIA GPU ставится
  **CUDA-сборка** llama.cpp (+ cudart), синтез идёт с `-ngl 99` (расчёт на GPU).
- **Silero скрыт по умолчанию** (`silero-enabled = false`): движок и рантайм остаются,
  включается одной строкой. Выбран Qwen3-TTS как основной.
- **Естественные русские голоса-образцы** для Qwen3-TTS: встроенный референс заменён на
  натуральный (LibriSpeech RU), в `qwen3/voices` добавлены 5 образцов — выбор на вкладке
  «Пакеты». Синтетический референс давал «отвратительное» звучание — натуральный заметно лучше.
- **Проверка синтеза в приложении**: текст, выбор модели (Qwen3/Piper), выбор голоса,
  воспроизведение внутри приложения (Win32 `PlaySound`, без внешнего плеера).
- **Голоса Piper для сравнения**: Ирина и Руслан (в списке при выборе модели Piper);
  Денис и Дмитрий в текущей сборке Piper падают на фонемах — исключены. Дефолтный голос — Ирина.
- **Silero TTS (пилот)**: третий движок в «Проверке синтеза» — 5 русских голосов
  (aidar, baya, eugene, kseniya, xenia), ONNX-рантайм на Python в
  `%LOCALAPPDATA%\Synchro\silero` (~0.6 ГБ). ⚠️ Лицензия CC BY-NC-SA 4.0 — только для
  тестов/пилота, не для коммерческого релиза. В чате/агенте пока не используется.
  Постоянный Python-воркер держит модели в памяти: **первый синтез ~1.8 с, далее ~0.3 с**.
  Silero — **только русский** текст (в UI подсказка; для английского — Qwen3-TTS).
- **A5.3 — настройки сервера и аудит**: редактируемые настройки в БД (`server_settings`:
  «только по инвайтам», тир и квоты по умолчанию, пробный период) и журнал админ-действий
  (`audit_log`). Эндпоинты `GET/PATCH /admin/settings`, `GET /admin/audit` (только владелец);
  `invite_only` из БД переопределяет `.env`; дефолты применяются при регистрации; опасные
  админ-действия пишутся в аудит. Миграция `0052`. UI: вкладки «Настройки» и «Аудит».
- **B — кастомизация пресетов агентом (2.3.1)**: скилы `list_user_presets`,
  `get_user_preset` (safe) и `create_user_preset`, `update_user_preset`, `add_user_role`,
  `set_role_skills`, `set_preset_overrides`, `apply_preset_to_chat` (confirm). Подтверждение —
  в чате: `confirm`-скил выполняется только с `confirm: true` после согласия пользователя;
  журнал `tool_runs`; базовые промпты не отдаются. Подсказка агенту в системном промпте.

### Исправлено

- **Шапка Synchro Node**: кнопки «свернуть/развернуть/закрыть» теперь нарисованы геометрией
  (ровные, без шрифтовых глифов), иконка в шапке — прозрачный знак без тёмной плашки;
  иконка встроена в `.exe`, ярлыки «Synchro Node» создаются на Рабочем столе и в Пуске.
- **Повторная установка Piper/Qwen3**: вход (`save_session`) больше не стирает пути голоса,
  whisper и Qwen3; установка Qwen3 и «Включить голос» стали **идемпотентными** — если файлы уже
  есть, повторно не скачиваются. Добавлена **проверка размера** модели Qwen3: обрезанный файл
  перекачивается (был случай `model is corrupted or incomplete`).
- **Буфер обмена в поле фразы**: Ctrl+V/Ctrl+C работают и на **русской раскладке**
  (`м`/`с`) и с латиницей; добавлены кнопки «Вставить из буфера»/«Очистить».

### Изменено

- **Окно настроек разбито на вкладки**: «Статус», «Подключение», «Функции», «Пакеты».
- **Список функций** — компактный обычный список без собственной прокрутки (прокручивается
  вместе с вкладкой, без наложений).
- **Кнопка «развернуть» убрана**: фреймлесс-окно не масштабировалось корректно; размер окна
  меняется перетаскиванием краёв.
- **Вкладка «Пакеты»**: добавлены «Проверить синтез» (Qwen3-TTS) и поле голоса-образца (WAV).

## [0.99.6] - 2026-11-13

### Изменено

- **Тёмная тема: заметнее иерархия поверхностей.** Подняты ступени `bg`→`surface`→
  `surface-muted` (`surface/bg` 1.12→1.25, `surface-muted/surface` 1.13→1.23) и граница
  `line`, поэтому панели, карточки и вложенные блоки больше не сливаются с фоном.
  Токены: `bg #0c1014`, `surface #1d2630`, `surface-muted #2b3540`, `line #414c58`.
  Контраст текста/акцентов сохранён (WCAG AA), `lib/themeContrast.ts` обновлён.
- **Выпадающие списки**: нативные `<select>` получают тему (`color-scheme`) и читаемые
  опции; в сплит-виде («Чат справа») — свой `Dropdown` со скруглённым попапом без
  системной стрелки.
- **Кнопка сплита** теперь открывает и закрывает панель (toggle).

## [0.99.5] - 2026-11-13

### Изменено

- **Кнопка «+Чат»** — возвращён прежний вид: общий primary-градиент `accent→mint`
  (как в 0.99.3). Кнопка «Начать новый диалог» на главной использует тот же primary —
  теперь снова с градиентом в обеих темах.
- **Чат: поле ввода «парит» над окном** — убран разделитель над композером; карточка
  ввода плавает с тенью.
- **Микрофон** — кнопка кликабельна и при неподдерживаемом браузере: по клику всплывает
  уведомление над полем ввода (жёлто-янтарный фон, читаемый текст), плавно выезжает снизу
  и само скрывается через 4 с.
- **Превью вложений** — лёгкий лайтбокс: компактная «пилюля» (имя, размер, скачать,
  закрыть) поверх размытого фона, содержимое без рамки. Редактирование — отдельный режим.
- **Файлы** — открытие превью больше не сворачивает правую панель (её состояние
  запоминается), панель с перетаскиваемой шириной, папки сворачиваются.
- **Инвайты** — карточка перерисована: шапка (статус-точка, код, статус-пилюля,
  примечание, кнопки «Изменить»/«Отозвать»/удалить), ниже — код и ссылка в две колонки с
  копированием и компактная строка мета-данных. Добавлено **редактирование инвайта**
  (примечание, срок действия, лимит использований) — новый `PATCH /admin/invites/{id}`.
- **Светлая тема** — `accent-soft` читаемый (`#0891b2`), убран «вырвиглазный» текст.
- **Кнопки** — `subtle` с границей; убраны «вырвиглазные» заливки.
- **Быстрая смена темы** — кнопка солнце/луна в шапке сайдбара; язык — в настройках/входе.
- **Устройства** — кнопка primary, без переноса на две строки.
- **Админка, «Здоровье сервера»** — тона на токенах `mint`/`warning`/`danger`.
- **Ключи платформы** — «Пользователей»/«Израсходовано» (`assigned_users`, `spent_rub`);
  бейджи приглушены.
- **Иконки возможностей моделей** — «вход → выход»; текстовые бейджи категорий убраны;
  бэкенд корректно размечает модальности (чат/картинки/видео/транскрипция/синтез).

## [0.99.4] - 2026-11-12

### Добавлено

- **Playground-песочница UI** — dev-страница `/_playground` (без авторизации, вне
  навигации) с mock-данными: сцены «Чат», «Файлы», «Чаты», «Пресеты», «Токены» и
  переключатель темы. Позволяет пробовать палитру и раскладки до переноса в прод.

### Изменено

- **Тёмная тема стала контрастнее**: подняты `surface`, `surface-muted`, `line`,
  `content-muted`, чтобы панели, карточки и поля не сливались с фоном (например,
  `border/bg` с ~1.5 до 2.59). Токены — `src/index.css`, эталон — `lib/themeContrast.ts`.
- **Светлая тема приглушена**: убран чистый белый (`surface` → `#f7f8fa`, `bg` →
  `#eceef1`), поверхности глубже, меньше слепящей белизны. Цвет **ссылок и инлайн-кода
  в чате** в светлой теме — глубокий бирюзовый `#0e7490` (иконки не тронуты).
- **Компактная лента сообщений** (`MessageBubble.tsx`): ответы ассистента — без
  пузыря-рамки, в потоке; сообщения пользователя — в компактном пузыре, чтобы
  отличаться от потока. Меньше вертикальных отступов.
- **Фокус-кольцо** переведено на токен `--accent` вместо захардкоженного `#22d3ee`
  (было почти невидимо в светлой теме).
- Автотест контраста (`themeContrast.test.ts`) переведён на новые токены; светлая тема
  (`LIGHT_THEME`) сохранена в прежнем объёме и не ломает WCAG AA.

## [агентные скилы] - 2026-11-12

### Изменено

- **Агентные скилы в `.opencode/skills/` переименованы без бренда «Synchro»**, чтобы
  не путать их с продуктовыми пресетами/скилами. Переименованы папки и `name:` в
  SKILL.md: `synchro-backend`→`backend`, `synchro-frontend`→`frontend`,
  `synchro-lead`→`lead`, `synchro-review`→`review`, `synchro-drawio`→`drawio`,
  `synchro-rust`→`rust`, `synchro-docs`→`docs`, `business-strategy` (имя без бренда).
  Обновлены перекрёстные ссылки (`docs/README.md`, `docs/analysis/agent-skills.md`,
  `docs/05-roadmap/beta-readiness-plan.md`, `docs/05-roadmap/ideas.md`, `AGENTS.md`). Внутренние
  ссылки внутри скилов обновлены; история CHANGELOG не переписывается.
  Версия не поднимается — чисто внутреннее изменение агентских скилов без кода продукта.

## [документация] - 2026-11-12

### Изменено

- **`docs/01-business/business-model.md`, раздел 2** — переписан как расчёт стоимости разработки ПО
  на примере этого проекта: срок 05–12.11.2026 (~1 неделя), 152 релиза (`0.2.0` →
  `0.88.1`), расход на модели ≈5–8 тыс. ₽ (оценка по фильтру кабинета; ~33–53 ₽ на релиз).
  Ошибочная привязка проекта к сентябрю устранена; расходы «за всё время» (51 870,43 ₽)
  и разбивка по моделям удалены из раздела как не относящиеся к проекту.
  Версия не поднимается — чисто внутренний бизнес-документ без изменения поведения.

### Добавлено

- **`docs/01-business/business-model.md`, раздел 12 — hosted-модель (мы — провайдер сервера).** Тарифы
  0–4 (BYOK 490/990 ₽; Личный 990; Малый бизнес 4 900; Бизнес-аналитика 14 900; **Сайты и
  мелкая разработка для не-программистов 9 900**), себестоимость токенов по сценариям,
  структура цены и валовая маржа (57–75%), расчёт сценария «сайты» на реальных данных
  проекта, точка безубыточности (**≈25** клиентов на смешанном портфеле; 1–2 в lean-режиме)
  и P&L на 25/40/60 клиентах. Плюс резюме в разделе 0, отсылки из §5/§6 и 3 новые схемы
  `assets/business.hosted.*.svg` (тарифы, структура цены, точка безубыточности), PDF
  пересобран.
- **Позиционирование:** профи-разработчики **не** целевая аудитория (знают ИИ лучше, сами
  настраивают скилы и покупают подписки на закрытые модели). T4 — для не-программистов с
  мелкими задачами (сайт/лендинг). Отражено в §1, §12.2, §12.5 и §13.
  Версия не поднимается — внутренний бизнес-документ без изменения поведения.

### Добавлено (аналитика)

- **`docs/analysis/dev-gateway.md`** — записка о смежном продукте для dev-команд:
  OpenAI-совместимый шлюз под инструментом разработчика (`opencode`/Cursor/Aider),
  ключница/failover, прозрачный учёт токенов и ₽, квоты, self-host, аудит. Вывод: профи-
  разработчики — не ЦА, соло-разработчику с CLI предлагать нечего, но dev-командам — есть.
  Схема `assets/dev-gateway.overview.svg`; идея 1.4 в `ideas.md` (P2); подраздел
  **§12.10** в `business-model.md` (сегмент, экономика BYOK per-seat 990–2 490 ₽/место,
  готовность и триггер P1). PDF бизнес-модели пересобран.
  Версия не поднимается — аналитика и документация без изменения поведения.

### Исправлено

- **`docs/01-business/business-model.md`: тарифы отсортированы по цене, убран дубль цены.** В §5 и §12
  таблицы и схемы приведены к порядку по возрастанию цены (T0 490 → T1 990 → T2 4 900 →
  T4 9 900 → T3 14 900). Устранён старый дубль «Ассистент 9 900 / Сайты 9 900» (одна цена,
  разные лимиты): T0 BYOK теперь 490 ₽ (с поддержкой до 990). Пересчитаны маржа T0 (~58%),
  смешанный портфель, точка безубыточности (**≈26** клиентов) и P&L (26/40/60); схемы
  `business.hosted.*` и PDF пересобраны.

### Добавлено

- **Локальные скиллы `synchro-docs` и `business-strategy`.** Адаптированы из открытых
  источников: `anthropics/skills` → `doc-coauthoring` (Apache-2.0) для ведения документации
  (структура, единый источник правды, ссылки, CHANGELOG/VERSION, схемы, PDF, проверки) и
  `eterdis/strategy-skills` (CC BY 4.0) для бизнес-стратегии (единый тарифный пул,
  юнит-экономика, безубыточность, pre-mortem). Лежат в `.opencode/skills/`.

- **`docs/01-business/business-model.md` переработан и структурирован.** Единая структура: резюме →
  рынок → себестоимость → **единый тарифный пул** → юнит-экономика → безубыточность/P&L →
  сценарии → распространение → смежные продукты → запуск → риски → открытые вопросы →
  приложения. Тарифы сведены в **один канонический пул**, ID по возрастанию цены
  (T0 490 → T1 990 → T2 4 900 → T3 9 900 → T4 14 900); остальные разделы ссылаются на него,
  дубли таблиц устранены. Схемы `business.hosted.*` и PDF пересобраны.
  Версия не поднимается — документация и конфигурация агента без изменения поведения.

### Добавлено (стратегия)

- **`docs/01-business/business-model.md`, раздел 12 — стратегический разбор.** VRIO: устойчивое
  преимущество — агент на ПК + self-host + петля основателя; паритет/временное —
  мультипровайдерность и учёт; слабость — экосистема и биллинг. Pre-mortem: 9 сценариев
  провала с ранними триггерами и действиями. «Открытые вопросы» сдвинуты на §13.
  Плюс исправлены устаревшие ссылки на разделы `business-model.md` после реструктуризации
  (`ideas.md`, `packages.md`, `analysis/dev-gateway.md`, контракты 2.3 и 2.10.1).
  Версия не поднимается — документация без изменения поведения.

## [0.99.3] - 2026-11-12

### Изменено

- **Точная стоимость запросов AITunnel**: у провайдера есть `GET /v1/aitunnel/requests/{id}`
  → `cost_rub`. После ответа модели (и генерации картинки) для AITunnel теперь записывается
  **фактическая стоимость запроса** (id из ответа/стрима; для картинок — из заголовка
  `x-request-id`), переопределяя оценку. Наценка по умолчанию **отключена** (`price_markup=1.0`),
  так что расход сходится с провайдером. Переключатель `SYNCHRO_EXACT_PROVIDER_COST` (можно
  выключить, тогда — оценка). BYOK не меняется; при сбое запроса стоимости — плавный откат на оценку.

## [0.99.2] - 2026-11-12

### Изменено

- **Цены: факт каталога AITunnel + наценка** (чтобы не уходить в минус). Для `managed`/`trial`
  (на ключе платформы) стоимость сообщений считается по **реальным ценам каталога AITunnel**
  (`prompt_cost`/`completion_cost`), изображений — по средней из диапазона, всё **× наценка**
  `SYNCHRO_PRICE_MARKUP` (по умолчанию 1.15). Синтез и распознавание речи (наш серверный ключ) —
  тоже × наценка. `byok` — по ценам своего профиля, без наценки (информационно).
- Пользователь видит свою «цену» (с наценкой для платформенного ключа), админ — факт
  провайдера (снапшот) и разницу. Для картинок добавлен диапазон цен каталога (min/max).

## [0.99.1] - 2026-11-12

### Добавлено

- **Аналитика — расход по типу ключа**: под баннером «факт AITunnel vs оценка» — «Ключи
  платформы: X ₽» и «Ключи пользователей: Y ₽» (приблизительно по текущему тиру).
- **«Расход» в настройках — учёт речи**: карточки «Синтез речи (TTS)» (символы, ₽) и
  «Распознавание речи (STT)» (секунды, ₽), показываются при наличии расхода.

## [0.99.0] - 2026-11-12

### Добавлено

- **Учёт речи в расходе**: синтез (TTS) и **распознавание (STT)** теперь входят в общий расход —
  и в личную статистику (`/usage/summary`: `tts_cost_rub`/`tts_characters`,
  `stt_cost_rub`/`stt_seconds`), и в админ-аналитику (итог/по дням/по пользователям). Добавлен
  учёт STT (таблица `stt_usage`, миграция `0051`; метрится браузерный, облачный и асинхронный STT;
  цена по `SYNCHRO_YANDEX_STT_PRICE_PER_MINUTE`, по умолчанию 0 — секунды пишутся всегда).
- **Разбивка расхода по типу ключа**: в аналитике — «ключи платформы» (`managed`/`trial`) vs
  «ключи пользователя» (`byok`), приблизительно по текущему тиру пользователя (`by_tier`).
- **Модели из ключа платформы в чате**: `managed`/`trial` видят в настройках чата модели
  изображений/категорий выданного ключа платформы (`/image-models`, `/catalog-models`).

### Изменено

- **Карточка инвайта — две колонки**: копирование кода/ссылки иконками **слева** от значений,
  блок с кодом/ссылкой уже; «Использовано/Срок/Создано» — справа.

## [0.98.4] - 2026-11-12

### Изменено

- **Карточка инвайта — аккуратнее**: копирование кода и ссылки — маленькими иконками **рядом
  с полями**, убраны дублирующие верхние иконки и крупные кнопки «Скопировать код/ссылку».
  Один статус, использовано/лимит, срок и создание — как были; «Отозвать»/«Удалить» внизу.

## [0.98.3] - 2026-11-12

### Исправлено

- **«Загрузить список моделей» для ключа платформы — HTTP-метод**: запрос к
  `/admin/platform-providers/{id}/discover-models` уходил **GET** без метода, а маршрут — POST
  → 405 и общая ошибка «Не удалось выполнить действие». Теперь отправляется POST. Правка в
  `adminApi.platformProviders.discoverModels` (проверены и остальные admin-эндпоинты — методы
  на месте).

## [0.98.2] - 2026-11-12

### Исправлено

- **Ключи платформы — редактирование**: диалог открывается полностью предзаполненным
  (имя, тип, base URL, ключ замаскирован `••••hint`, пустое поле = «оставить без изменений»,
  дефолты по категориям, активность). Эффект инициализации перезапускается при смене
  провайдера/открытии. Сброс «устаревших» дефолтов (пустых или не входящих в выбранный
  список) больше не блокирует сохранение; пустой ключ не отправляется на сервер
  (`PATCH` без `api_key`). Добавлены тесты.

- **Настройки — «Серверный (по умолчанию)»**: пункт скрыт, когда у пользователя нет
  назначенного ключа платформы (`platform_provider_id == null`); весь блок «Провайдер по
  умолчанию» скрыт, если нет ни своих профилей, ни ключа платформы. Тип `User` дополнен
  полем `platform_provider_id`.

### Изменено

- **Вкладки настроек**: панель вкладок вынесена на всю ширину под шапку (как в админ-панели,
  единый компонент `Tabs` с подчёркиванием активной вкладки), контент остаётся в колонке
  `max-w-3xl`. Клавиатурная навигация/доступность не менялись.

- **Админ-аналитика**: блок «Квоты» в обзоре убран как дубль вкладки «Пользователи»
  (квоты редактируются там).

- **Баннер «факт AITunnel vs оценка»**: стоимость из снапшота приходит строкой (Decimal) —
  теперь корректно приводится к числу (раньше показывалось «0 ₽»), а «разница» отображается
  со знаком (`+… ₽` / `−… ₽`). `formatRub` принимает строковые деньги; тип снапшота поправлен.

## [0.98.1] - 2026-11-12

### Исправлено

- **Ключ платформы — «Загрузить модели»**: добавлен эндпоинт
  `POST /admin/platform-providers/{id}/discover-models` (использует сохранённый ключ платформы),
  поэтому загрузка моделей работает и при пустом поле ключа при редактировании. Ошибки
  загрузки показываются в блоке моделей, а не как «проверьте поля».

### Изменено

- **Админ-статистика: факт провайдера vs наша оценка**: «Расходы» в обзоре и баннер в аналитике
  показывают **фактический расход AITunnel** (через снапшот по периоду) как главную цифру, рядом —
  нашу оценку и разницу. Итог и «по моделям» — по факту AITunnel; атрибуция по
  пользователям/проектам — оценка (с пометкой). Раньше общая статистика занижала факт
  (например 28,7 ₽ против 133,3 ₽).

## [0.98.0] - 2026-11-12

### Добавлено

- **Ключи платформы — как профиль пользователя**: у ключа платформы теперь есть наборы
  моделей по категориям (текст/изображения/видео/звук) и дефолт по каждой категории
  (миграция `0048`); редактор — тот же `ModelDiscovery` (цены, категории, сортировка,
  «Выбрать/Снять все»), дефолты из выбранных. Для `managed` модель изображений берётся из
  дефолта ключа платформы.
- **Фактический биллинг AITunnel**: найден API `GET /v1/aitunnel/usage` (по ключу, суммы ₽
  по дням/моделям/запросам). Добавлены снапшоты `provider_billing` (миграция `0049`) и
  owner-эндпоинты `GET /admin/provider-billing`, `POST /admin/provider-billing/refresh`. В
  админ-обзоре — карточка «Биллинг провайдера (AITunnel)» (фактический расход и топ моделей,
  кнопка «Обновить»). Задача — `docs/06-contracts/task-aitunnel-billing.md`.

### Изменено

- **Инвайты**: создание без выбора тира и квот (все `byok`, уровень/квоты — в «Пользователях»);
  добавлено **удаление** инвайта; код хранится обратимо (Fernet, миграция `0050`) и его можно
  **копировать** позже (вместе со ссылкой `/register?invite=`); на карточке остаётся один статус.

## [0.97.1] - 2026-11-12

### Исправлено

- **Аналитика не учитывала генерацию изображений**: «Расходы», «По моделям», график по дням,
  «Пользователи», «Проекты»/«Пресеты» теперь включают стоимость из `image_usage`
  (ранее считались только токены сообщений — отсюда недоучёт, например AITunnel 133 ₽ против
  ~23 ₽ на сайте). Остаточная разница возможна из-за оценки цены за картинку по каталогу.
- **Ключ платформы — выбор моделей как в профиле пользователя**: «Загрузить модели» →
  чекбоксы (какие разрешены) → «Модель по умолчанию» из выбранных (раньше была одна модель).

## [0.97.0] - 2026-11-12

### Добавлено

- **Доступ к пресетам по пользователю (A4)**: таблица `user_preset_access` (миграция `0047`);
  `GET/PUT /admin/users/{id}/preset-access` (owner-only; пустой список = без ограничения,
  неизвестный ключ → 422). `GET /presets` теперь отдаёт пользователю только разрешённые
  пресеты (владелец и пользователи без ограничений — все). В «Пользователях» — действие
  «Доступ к пресетам» (переключатель «ограничить» + чекбоксы).

## [0.96.1] - 2026-11-12

### Исправлено

- **Админ-панель, «Пользователи»**: бейдж «Уровень» больше не переносится на две строки;
  колонка «Квота» аккуратно показывает `использовано / лимит` (или `∞`) с тонкой полосой
  только при числовом лимите.
- **«Изменить доступ»** переделан: ключ платформы необязателен; без него пользователь
  работает **только со своими ключами**; дата «Пробный до» — только для тира `trial`.

### Изменено

- **Свои ключи при любом тарифе** — собственный профиль пользователя всегда приоритетнее.
- **Глобальный `.env`-провайдер — только владельцу**: обычный пользователь без своего ключа
  и без назначенного ключа платформы получает понятную ошибку («API не настроен…»), а не
  тихий фолбэк на общий ключ (касается чата, фоновых задач и генерации изображений).

## [0.96.0] - 2026-11-12

### Добавлено

- **Работа на ключе платформы (A2.2)**: пользователи `managed`/`trial` с назначенным
  включённым ключом платформы и без своего профиля работают на нём — порядок разрешения:
  профиль чата → профиль проекта → профиль пользователя → **ключ платформы** → глобальный
  `.env`. Модели по умолчанию/допустимые берутся из ключа платформы; генерация изображений
  тоже использует его base URL/ключ. Квоты по-прежнему проверяются до вызова. `byok` не
  затрагивается.

## [0.95.0] - 2026-11-12

### Добавлено

- **Пользователи и доступ (A2.3)**: `users.platform_provider_id` + `users.trial_until` (миграция
  `0046`); `GET /admin/users` (тир, назначенный ключ, квоты и расход за месяц, активность) и
  `PATCH /admin/users/{id}/access` (тир `byok/managed/trial`, назначение ключа платформы,
  `trial_until`, пауза/возобновление; назначить можно только включённый ключ). Вкладка
  **«Пользователи»** в админ-панели: таблица, поиск/фильтр по тиру, редактирование доступа,
  квоты, сброс пароля.

## [0.94.0] - 2026-11-12

### Добавлено

- **Ключи платформы (A2.1)**: таблица `platform_providers` (наши ключи провайдеров,
  шифрование Fernet, наружу — только маска/`has_key`), CRUD в админке
  (`GET/POST /admin/platform-providers`, `PATCH/DELETE /…/{id}`, только владелец; миграция
  `0045`). Вкладка **«Ключи платформы»** в админ-панели: список карточек, создание/редактирование
  (пустой ключ = не менять), загрузка моделей, включение/выключение, удаление с подтверждением.
  Подключение этих ключей к чату (разрешение провайдера и квоты `managed`/`trial`) — следующим
  шагом (A2.2).

## [0.93.0] - 2026-11-12

### Исправлено

- **BUG-018** — картинки в сообщениях на телефоне: CSP разрешает `https:` для `img-src`
  (внешние картинки из ответов), у markdown-картинок есть фолбэк «Открыть картинку», у
  вложений-картинок — ошибка загрузки с кнопкой «Повторить» вместо тихого чипа.
- **BUG-017** — мобильная панель «Файлы чата»: непрозрачный фон, без автофокуса поиска на
  тач-устройствах, панель закрывается при открытии просмотрщика (модалка сверху, кликабельна).
- **BUG-019** — вложения больше не застревают в «Готовится»: реконсиляция зависших
  `pending` (атомарный захват, покрыты и извлечение, и сводка) на старте и по обращению +
  опрос статусов в UI с порогом и «Повторить».
- **BUG-015** — сгенерированная схема теперь сохраняется как **SVG-вложение** и показывается
  картинкой под ответом (можно переслать через `send_file`).
- **BUG-014** — закрыт (скорость серверного синтеза реализована в `0.81.0`).

## [0.92.0] - 2026-11-12

### Добавлено

- **Инвайты и закрытая регистрация** (2.10.1, A1): таблица `invites` (код хранится хэшем +
  подсказка из 4 символов; тир `byok`/`managed`, `max_uses` (`0` — без лимита), срок, квота
  по умолчанию, заметка; миграция `0044`). При `SYNCHRO_INVITE_ONLY=true` регистрация только
  по коду; списание использования атомарно и откатывается при неудачной регистрации.
- **Вкладка «Инвайты» в админ-панели**: список (маска, тир, `использовано/лимит`, срок,
  статус), создание (код и ссылка `/register?invite=…` показываются один раз, с копированием),
  отзыв. Поле «Код приглашения» на регистрации + предзаполнение из `?invite=`.

## [0.91.0] - 2026-11-12

### Добавлено

- **Единая админ-панель** (`/admin`, A5.1): один пункт «Админ-панель» в меню владельца вместо
  отдельных «Аналитика»/«Диагностика». Вкладки (состояние в `?tab=`): Обзор · Аналитика ·
  Сервер + заготовки Пользователи / Ключи платформы / Инвайты / Настройки / Аудит («скоро»).
  Обзор — пульт (расход/токены/сообщения/пользователи, здоровье CPU/память/диск, контейнеры,
  топ-5 моделей и пользователей). Старые роуты `/admin/analytics` и `/admin/diagnostics`
  редиректят на нужные вкладки. Единый стиль вкладок.

## [0.90.0] - 2026-11-12

### Добавлено

- **Скилл `send_file`**: ассистент по имени файла находит существующий файл проекта/чата
  (например ранее сгенерированную картинку) и прикрепляет его вложением к ответу.
- **Вложения у сообщений ассистента**: сгенерированные картинки и файлы теперь отображаются
  под ответом ассистента (раньше — только у сообщений пользователя; отсюда «картинка не
  помещается в чат»).

## [0.89.0] - 2026-11-12

### Добавлено

- **Расход на изображения по чату в шапке**: в шапке чата рядом с расходом токенов —
  отдельная иконка с количеством и стоимостью сгенерированных картинок (только когда они
  есть). `image_usage` теперь привязан к чату (`conversation_id`, миграция `0043`),
  `/conversations/{id}/usage` отдаёт `image_count`/`image_cost_rub`. Общий учёт по аккаунту —
  как раньше (карточка «Генерация изображений» в «Расходе»).

## [0.88.1] - 2026-11-12

### Исправлено

- **Картинки в чате не отображались (битые превью/миниатюры)**: политика CSP (`img-src`)
  не разрешала `blob:`, а превью и миниатюры используют object URL — браузер их блокировал.
  Добавлены `img-src ... blob:` и `media-src ... blob:`. Теперь сгенерированные изображения
  видны как превью в сообщении и в просмотрщике.

## [0.88.0] - 2026-11-12

### Добавлено

- **Картинки в чате показываются превью**: сгенерированное изображение (и любой вложенный
  `image/*`) отображается миниатюрой прямо в сообщении (клик — просмотрщик), а не только
  файл-чипом. `AttachmentRead` теперь отдаёт `mime`.
- **Учёт генерации изображений**: каждое успешное изображение записывается в `image_usage`
  (провайдер, модель, число, стоимость ₽ по цене каталога: обнаруженная `price_from` →
  `SYNCHRO_AI_PRICES` → каталог AITunnel). В «Расходе» (настройки → Данные) — карточка
  «Генерация изображений» (количество и ₽); `/usage/summary` отдаёт `image_count`/`image_cost_rub`.
  Миграция `0042`.

## [0.87.1] - 2026-11-12

### Исправлено

- **Генерация изображений падала с HTTP 400 из-за размера**: схема скилла предлагала
  неподдерживаемые размеры (256×256/512×512 и др.), провайдер их отклонял. Теперь размер
  валидируется (неподдерживаемые отбрасываются → размер провайдера), а при ошибке 400 запрос
  автоматически повторяется без `size`. Схема скилла предлагает только валидные размеры
  (1024×1024, 1536×1024, 1024×1536, auto) без дефолта.

## [0.87.0] - 2026-11-12

### Исправлено

- **Генерация изображений учитывает модель из профиля/аккаунта**: `generate_image` теперь берёт
  модель в порядке: явная → `image_model` чата → `default_image_model` профиля провайдера →
  `default_image_model` аккаунта → глобальный дефолт. Раньше выставленная в профиле модель
  игнорировалась, и генерация падала («модель не выбрана/недоступна»).
- **Артефакт в панели вкладок** (настройки/админ): убран видимый скроллбар горизонтальной ленты
  вкладок (скролл на телефоне сохранён).
- Приведён к ruff закоммиченный `tests/test_webapp_generate.py` (гейт).

## [0.86.0] - 2026-11-12

### Изменено

- **Профиль провайдера — единый набор из 5 категорий**: в «Модели API» фильтр и группировка
  приведены к категориям Текст · Изображения · Видео · Мультимодальные · Звук; у модели один
  ярлык категории (убраны дубли «Изображения»/«Генерация изображений»), мультимодальные — это
  текстовые модели, видящие картинки. Кнопки в секции («Только чат-модели/Все модели», фильтр
  категорий, «Выбрать/Снять все», «Загрузить список моделей», сортировка) — единый стиль.
- Текстовое поле «Цены за токен (JSON)» скрыто (цены подтягиваются автоматически из «Загрузить
  список моделей»).
- Из настроек убрана секция «Модель изображений по умолчанию» (дефолт изображений теперь в
  профиле провайдера).

## [0.85.0] - 2026-11-12

### Добавлено

- **Новый продуктовый скилл `webapp_generate`** — этап W1 (из плана интеграции
  готовых скиллов в продукт). Ассистент строит самодостаточную HTML-страницу
  интерфейса (inline CSS, пастельный стиль Synchro, адаптивные карточки-секции) и
  отдаёт её как скачиваемое вложение в чате. Работает на сервере, без внешних
  исполнителей. Реализация — `backend/app/skills/handlers.py` (`_build_webapp_html`),
  каталог — `backend/app/skills/catalog.yaml`, скил доступен во всех чатах (в списке
  всегда-доступных в `backend/app/services/chat.py`) и назначен роли `layout_designer`
  (`backend/app/catalog/agents.yaml`). Тесты — `tests/test_webapp_generate.py`; полный
  набор зелёный, `ruff` чист. Это первый шаг; далее по плану — React-код с превью
  (W2) и полный v0-флоу (W3), см. `docs/analysis/agent-skills.md`.

## [0.84.0] - 2026-11-12

### Изменено

- **Профиль провайдера — модели по категориям (доработка)**: под «Модель по умолчанию»
  добавлены дефолты по категориям — «Изображения по умолчанию», «Видео по умолчанию»,
  «Звук по умолчанию» (в каждом списке только выбранные модели этой категории). Пул
  выбирается чекбоксами из «Загрузить список моделей»: Текст, Изображения, Видео, Звук
  (мультимодальные — это текстовые модели, видящие картинки, с иконкой «глаз»). Поле API-ключа
  при редактировании показывает маску сохранённого ключа `••••<последние 4>`. Профиль хранит
  `default_image_model`/`default_video_model`/`default_audio_model` (миграция `0041`).

## [0.83.0] - 2026-11-12

### Добавлено

- **Вкладки в админ-панели**: Обзор (метрики, графики, квоты) · Пользователи · Проекты ·
  Пресеты · Модели (+ ссылка «Диагностика»). Активная вкладка сохраняется в `?tab=`.
- **Вкладки в настройках**: Аккаунт · Провайдеры · Голос · Устройства · Данные · Прочее.
  Активная вкладка сохраняется в `?tab=`.
- Переиспользуемый доступный компонент `Tabs` (role=tablist/tab/tabpanel, клавиатурная
  навигация, горизонтальная прокрутка на телефоне).

## [0.82.0] - 2026-11-12

### Добавлено

- **Скилы разработки платформы усилены готовыми приёмами** (.opencode/skills/*):
  - `synchro-backend` — FastAPI-идиомы (async без блокировок, `Annotated`-зависимости,
    `dependency_overrides`, верификация воспроизведением) по microsoft/skills,
    fastapi и code-review-skill;
  - `synchro-frontend` — React Best Practices (Vercel) и UI/адаптивность + дизайн-система;
  - `synchro-review` — чек-лист ревью FastAPI;
  - `synchro-lead` — паттерн «grill-me» (интервью по плану до заморозки контракта);
  - **новый `synchro-rust`** — идиоматичный Rust для `desktop/` по BeautifulRust + clippy.
- **Задокументированы форматы Markdown/HTML скила `doc_generate`** (правка уже была в
  `backend/app/skills/handlers.py` и `catalog.yaml`): новые значения `markdown`/`html`
  создают документы, которые открываются с оформлением прямо в браузере.

## [0.81.0] - 2026-11-12

### Добавлено

- **Наборы моделей по категориям в профиле провайдера**: в диалоге «Изменить профиль API»
  — чекбоксы по 4 категориям задач (Текст, Изображения, Видео, Речь) из «Загрузить список
  моделей» с ценами; текстовый список моделей убран; «Модель по умолчанию» — из выбранных
  текстовых. Профиль хранит `image_models`/`video_models`/`speech_models` (миграция `0040`);
  `GET /image-models` учитывает выбранные image-модели профиля. Глобальный раздел «Модели по
  умолчанию» убран, ограничение чата по глобальным предпочтениям снято.

### Исправлено

- **BUG-014** — скорость озвучки теперь действует и на серверном синтезе: Яндекс `speed`
  (0.1–3.0) и Piper `length_scale`; скорость входит в ключ кэша (смена скорости не отдаёт
  старое аудио). Слайдер «Тон» скрыт для серверного движка с подсказкой (у Яндекса нет pitch).
- Форматирование `handlers.py`/`test_doc_generate.py` приведено к ruff (гейт).

## [0.80.1] - 2026-11-12

### Исправлено

- **Пометка «зрение» у текстовых моделей** определялась неверно (почти всегда «без зрения»):
  каталог AITunnel отдаёт модальности словарём `modalities.input`, а детектор читал только
  плоский список. Теперь модели с картинкой на входе (gpt-4o, gemini и т.п.) корректно
  помечаются как видящие изображения.

## [0.80.0] - 2026-11-12

### Добавлено

- **Модели по категориям (глобальные настройки)**: раздел «Модели по умолчанию» — текст,
  изображения, видео (скоро), распознавание речи (скоро), синтез речи (скоро). Для каждой
  категории — выбор доступных моделей из каталога AITunnel с ценами и значение по умолчанию
  (`users.model_preferences`, миграция `0039`; каталог `GET /catalog-models`). В настройках чата
  текст и модель изображений выбираются только из выбранного в глобальных настройках; у текстовых
  моделей без «зрения» — пометка. Новые чаты берут модель по умолчанию.
- **Схема как изображение и вложение в чат** (BUG-015): сгенерированная схема показывается
  картинкой (превью) и прикрепляется к сообщению.

## [0.79.2] - 2026-11-11

### Исправлено

- **В профиле API «Генерация изображений» показывало «Ничего не найдено»**: фильтр по
  возможностям применялся к списку, уже урезанному переключателем «Только чат-модели»
  (картиночные модели невыбираемы для чата и отсекались). Теперь при выборе конкретной
  возможности («Генерация изображений» / «Текст + картинка») поиск идёт по всем найденным
  моделям, и они видны (с ценами).

## [0.79.1] - 2026-11-11

### Исправлено

- **Каталог моделей изображений без параметра провайдера** теперь берётся из профиля
  **по умолчанию** пользователя (а не только глобальные `gpt-image-1`/`dall-e-3`). Это чинит
  «нет картиночных моделей» в селекторе даже у клиентов, которые запрашивают `/image-models`
  без `provider_profile_id` (старый бандл/вкладка): для AITunnel вернутся все ~44 модели с
  ценами.

## [0.79.0] - 2026-11-11

### Добавлено

- **Модель изображений по умолчанию** (глобальные настройки): селектор в настройках аккаунта —
  как «провайдер по умолчанию». Новые чаты наследуют выбранную image-модель; в настройках
  конкретного чата её можно переопределить. Список — из каталога провайдера с ценами за картинку.
  Бэкенд: `users.default_image_model` (миграция `0038`), `PATCH /auth/profile`, наследование в
  `create_conversation`.

## [0.78.2] - 2026-11-11

### Исправлено

- **BUG-016** — выбор модели изображений в настройках чата падал с «модель недоступна»:
  серверная валидация `image_model` принимала только глобальные `gpt-image-1`/`dall-e-3`, а не
  модели каталога профиля/провайдера (AITunnel). Теперь принимается любая модель, которую
  предлагает `GET /image-models`.

## [0.78.1] - 2026-11-11

### Исправлено

- **BUG-012** — каталог моделей изображений показывает ВСЕ картиночные модели каталога
  провайдера (для AITunnel — из публичного каталога), а не только `gpt-image-1`/`dall-e-3`;
  цены за изображение подтягиваются из каталога (`min_price_per_image`) с TTL-кэшем и коротким
  таймаутом, при сбое — плавная деградация (без цен, без ошибки).
- **BUG-013** — поля в настройках чата приведены к единому компактному виду («Модель
  изображений» и «Пресет» теперь как «API чата»/«Модель»); у модели изображений видна цена за
  картинку (в списке и в выбранном значении).

## [0.78.0] - 2026-11-11

### Исправлено

- **BUG-008** — «Модель изображений» теперь следует выбранному API-провайдеру: `/image-models`
  принимает `provider_profile_id` и отдаёт модели изображений этого профиля (каталог
  `category=images`), а не только глобальный список. Список/цены соответствуют провайдеру чата.
- **BUG-009** — цены за изображение берутся из каталога провайдера (`price_from`), падая на
  `SYNCHRO_AI_PRICES`; реальные цены видны в селекторе. Снапшот каталога сохраняется в профиль
  (`provider_profiles.discovered_models`, миграция `0037`).
- **BUG-011** — добавлен период «За всё время» в аналитику и расход проекта (`days=0`).
- **BUG-003** — новый чат создаётся с провайдером/моделью по умолчанию из настроек: фронтенд
  больше не шлёт устаревшую глобальную модель, сервер берёт `default_model` профиля; после смены
  провайдера по умолчанию каталог моделей обновляется.
- **BUG-010** — модели размечены по возможностям (`inputs`/`outputs`): текст / текст+картинка
  (мультимодальные, `vision_models` + эвристика) / генерация изображений; в списке моделей —
  фильтр и бейджи по типу.
- Безопасность: `GET /image-models` стал авторизованным, профиль резолвится owner-scoped
  (чужой профиль → 404).

## [0.77.0] - 2026-11-11

### Добавлено

- **Визуальная карта проекта** (идея 6.2): на странице проекта блок «Карта проекта» —
  применяемый пресет (публичные поля, без промптов), роли проекта с моделями (заданной или
  «как у проекта») и наборами скилов (чипы), связь «пресет → роли» простой SVG-схемой;
  адаптивно, read-only, пустые состояния. Контракт —
  `docs/06-contracts/step-2.6.10-project-map-design.md`.

## [0.76.0] - 2026-11-11

### Добавлено

- **draw.io в проектах** (идея 6.1): скил `create_drawio` — по описанию (узлы/связи) создаёт
  настоящий `.drawio`-файл (mxGraph XML) и сохраняет его как файл проекта (или вложение чата
  без проекта); скачивается и открывается в draw.io. Валидация (узлы/рёбра/лимиты),
  XML-экранирование, изоляция по пользователю. Контракт —
  `docs/06-contracts/step-2.6.9-drawio-projects-design.md`.

## [0.75.0] - 2026-11-11

### Добавлено

- **Режим «Исследователь»** (идея 1.2): тумблер в настройках чата (`conversations.research_mode`,
  миграция `0036`). Когда включён — ассистент ведёт многошаговое исследование: несколько
  `web_search`, сравнение источников, структурированный отчёт со ссылками; лимит раундов
  вызова инструментов повышен (`research_max_tool_rounds` = 10 вместо 5). Выключен — прежнее
  поведение. Контракт — `docs/06-contracts/step-2.2.3-research-mode-design.md`.

## [0.74.0] - 2026-11-11

### Добавлено

- **Генерация изображений** (идея 1.3): скил `generate_image` — по описанию создаёт изображение
  через OpenAI-совместимый `/images/generations` профиля провайдера и отдаёт его скачиваемым
  вложением чата. Модель по умолчанию: выбранная в чате → глобальная.
- **Выбор модели изображений в настройках чата**: список из `GET /image-models`,
  отсортирован по цене (дешёвые выше, без цены — в конце), рядом цена `· ₽/img`; сохраняется
  per-chat (`conversations.image_model`, миграция `0035`). Цены — из `SYNCHRO_AI_PRICES`
  (для image-моделей первое число = цена за изображение).
- Контракт — `docs/06-contracts/step-2.2.2-image-generate-design.md`.

## [0.73.0] - 2026-11-11

### Изменено

- **Продуктовый скилл `create_diagram` приведён к стилю `synchro-drawio`.** Блок-схемы
  (SVG) в чате теперь используют: наконечники стрелок с выемкой (notched, а не
  треугольник) с геометрией `userSpaceOnUse`, плавные кривые Безье для обходных
  рёбер вместо ломаных прямых углов, и мягкую тень на карточках. Реализация в
  `backend/app/skills/handlers.py`; палитра и клиренс — по `synchro-drawio`. Тесты
  (`tests/test_create_diagram.py`) обновлены и зелёные, `ruff` чист.

### Исправлено

- **`docs/05-roadmap/ideas.md`: нумерация идей — по схеме «раздел.номер»** (`1.1`, `1.2`, `2.1`, `2.2`, …)
  вместо плоской 1–20. Разделы остаются `1.`–`6.`, идеи внутри — `N.M`. Таблица «Порядок
  выполнения» и «Ближайшие три шага» пересчитаны на новую схему. Ссылки обновлены:
  `step-2.3-user-presets-design.md` (§6 → §2.3), `step-4.5.1-design.md` (№17 → №5.2),
  `AGENTS.md` (№6 → №2.3).

## [0.72.2] - 2026-11-11

### Изменено

- **`docs/05-roadmap/ideas.md` приведён в порядок.** Сквозная нумерация идей **1–20** (было «пляшущее»
  1, 5, 20, 3, … и «Пакеты» без номера); идеи внутри разделов отсортированы по приоритету
  (P0 → P1 → P2); у каждой — единый формат «Что / Зачем / Статус / Связано·план» и явный
  приоритет; таблица «Порядок выполнения» пересобрана строго по приоритету. Эмодзи-статусы
  заменены текстом («сделано» / «частично» / «не начато») по правилу репозитория.
- **Обновлены ссылки на номера идей:** `step-2.3-user-presets-design.md` (§16 → §6),
  `step-4.5.1-design.md` (Web Push №9 → №17), `AGENTS.md` (№16 → №6).

## [0.72.1] - 2026-11-11

### Исправлено

- **Стрелки на схемах больше не наезжают на блоки.** Наконечник маркера выступает на 9px
  за конец пути, а концы путей стояли на краю блоков. Поправлены схемы
  `assets/presets.*.svg`, `assets/charter.vision.svg`, `assets/operations.topology.svg`,
  `assets/packages.structure.svg` (конец пути теперь ≤ `boxEdge − 12px`); PDF пересобраны.
- **Скил рисования схем (`synchro-drawio`)** усилен: в разделе «Соединения» исправлена
  арифметика клиренса и добавлено жёсткое правило «наконечник не заезжает в блок»;
  добавлен переиспользуемый чекер `scripts/audit_arrows.py` (ищет такие пересечения,
  нужен `TOTAL: 0` перед сдачей) и пункт в чек-лист приёмки.

## [0.72.0] - 2026-11-11

### Исправлено

- **Размер контекстного окна моделей** (по `docs/analysis/context-management.md` §6.3):
  реальные лимиты вместо консервативных — `deepseek-` и `gemini-` → 1 000 000 токенов,
  `claude-` → 200 000, `gpt-oss-`/`qwen3-`/`mistral-` → 131 072, неизвестные → 32 768.
  Размер окна теперь можно брать из профиля провайдера (`provider_profiles.model_context_windows`,
  миграция `0034`) и из обнаруженных моделей (`context_length`); приоритет: профиль (точная
  модель) → глобальный конфиг → префикс → фолбэк. Индикатор заполнения и авто-компакция
  используют одно и то же разрешённое значение — контекст больше не сжимается раньше времени,
  а индикатор показывает корректный лимит.

## [0.71.2] - 2026-11-11

### Добавлено

- **Документ «Пресеты и их команда»** (`docs/04-agents/presets-and-team.md`) — простыми словами,
  как устроены пресеты, роли, скилы и вызов инструментов; разведены два уровня «скилов»
  (продуктовые vs. `.opencode/skills`); объяснено, что роль активна в одном чате, а «команда» —
  это набор ролей проекта. 4 новые пастельные схемы в `docs/assets/presets.*.svg` (команда
  пресета, цикл вызова инструмента, путь пользователя, карта каталога 12×16×14) и PDF
  `docs/pdf/presets-and-team.pdf`. Раздел про пресеты дополнен в `docs/00-overview/product-overview.md`
  (схема + ссылка); `docs/README.md` и `AGENTS.md` обновлены.

## [0.71.1] - 2026-11-11

### Исправлено

- **Телефон лагал, пока сайт/PWA просто открыт (даже свёрнутый)** (BUG-007): при скрытии
  вкладки/PWA глобально приостанавливаются все CSS-анимации (`html.app-hidden`), а опросы
  (проверка обновления PWA, файлы при извлечении, задачи устройства) больше не тикают в фоне —
  освежаются один раз при возврате. На простое не остаётся постоянных анимаций; активные
  индикаторы (стрим, задачи, загрузка) работают как раньше.

## [0.71.0] - 2026-11-11

### Исправлено

- **На телефоне интерфейс подтупливал во время ответа** (BUG-006): пока идёт стрим, ответ
  показывается лёгким plain-text без переразбора Markdown на каждом кадре — полный
  `react-markdown` рендер один раз по завершении (итог визуально тот же). Длинный список
  сообщений получил `content-visibility: auto` + `contain-intrinsic-size` (меньше работы
  браузеру, прокрутка не ломается); на мобильных уменьшены `backdrop-blur` и пауза
  непрерывных анимаций, уважается `prefers-reduced-motion`; кэш чатов на телефоне ограничен
  (3 вместо 12).
- **Старые сообщения «Флоу» удаляются и без новых ходов** (BUG-005): добавлена фоновая
  периодическая уборка (`run_flow_cleanup_loop`, включается в `lifespan`, по умолчанию раз в
  сутки), которая вызывает существующий безопасный `compress_flow_if_needed` для
  «Флоу»-чатов сверх окна. Правило «провайдер упал — история не теряется» сохранено; задача
  корректно отменяется при остановке. Конфиг: `flow_cleanup_enabled/interval/initial_delay`.

## [0.70.0] - 2026-11-11

### Добавлено (скил `doc_generate`, Шаг 2.2)

- **Скил `doc_generate` — ассистент создаёт настоящие файлы** DOCX/XLSX/PDF прямо в чате,
  а не текст: `catalog.yaml` (danger: `safe`, tier: `base`), обработчик в `handlers.py`
  (python-docx / openpyxl / reportlab), файл сохраняется вложением к сообщению и
  скачивается существующим эндпоинтом. Роль добавлена в список управления чатом
  (`CHAT_MANAGEMENT_SKILL_KEYS`).
- Скил доступен ролям `documentalist`, `layout_designer` и пресетам `documents`,
  `accounting`, `legal`, `engineering_cad` (по дизайн-доку 2.2.1).
- Безопасность: лимиты размера контента (200 КБ), строк/колонок XLSX (2000×50), размера
  файла (5 МБ); имя файла санитизируется (запрет путей, принудительное расширение);
  XLSX-ячейки остаются строками (не теряются ведущие нули у артикулов/телефонов).
- Новая зависимость `reportlab==5.1.0`; тесты — `tests/test_doc_generate.py` (валидация,
  билдеры, имя файла, сквозной путь «создать → скачать», изоляция по чату).
- Контракт — `docs/06-contracts/step-2.2.1-doc-generate-design.md`.

## [0.69.1] - 2026-11-11

### Исправлено

- **Смена пресета в настройках чата** (BUG-004): теперь `PATCH /conversations/{id}` принимает
  `preset_key` и реально меняет пресет чата (built-in или `user:<id>`), переназначает роль и
  пересобирает промпт на сервере; для чатов проекта — понятная ошибка 422 (пресет из проекта),
  неизвестный пресет — 422.
- **Новый чат использует провайдера/модель по умолчанию из настроек** (BUG-003):
  `GET /models` без параметра отдаёт модель профиля по умолчанию пользователя, а
  `create_conversation` фиксирует (снапшот) профиль по умолчанию в чате. Приоритет:
  явный профиль → профиль проекта → профиль пользователя по умолчанию → глобальный.

## [0.69.0] - 2026-11-11

### Добавлено (Шаг 2.3, идея №16)

- **Пользовательские пресеты и роли** (бэкенд): `user_presets`, `user_preset_roles`,
  `user_roles`, миграция `0033`. Пользователь дублирует встроенный пресет (или создаёт
  с нуля), меняет состав ролей, добавляет скилы из каталога, пишет оверрайд-инструкции,
  сохраняет; назначение чату через ссылку `user:<uuid>`.
- **Промпт собирается на сервере при каждом ответе**: база (скрытая) + оверрайд +
  роль (база или своя) + скилы + заметки; чат хранит ссылку, а не запечённый промпт.
- **Закрыта утечка контента**: `GET /presets` и `PresetRead` больше не отдают базовые
  `instructions` (коммерческий контент) — только `key/name/description/default_agent_keys`
  (по образцу `/agents`). В системный промпт добавлен недисклозёр-хинт.
- **Промпт скрыт и в ответах по чату**: `GET /conversations` (список/чтение/создание/правка)
  и экспорт возвращают `system_prompt = null` для чатов с пресетом или проектом (там всегда
  базовый/составной промпт); пользовательский `system_prompt` остаётся только у обычного
  ассистент-чата. Сборка запроса к модели по-прежнему использует полный промпт из БД.
  Добавлены тесты отсутствия утечки (чаты, список, экспорт, импорт).
- Лимиты на число пресетов/ролей на аккаунт; скоуп по `user_id`; тесты миграций.
- Контракт — `docs/06-contracts/step-2.3-user-presets-design.md`. Фронтенд (Этап C): менеджер
  пресетов (дублирование встроенных, «Мои пресеты», создать с нуля), редактор (роли из
  каталога, модели, доп. скилы, оверрайды), свои роли, выбор пользовательского пресета в
  чате/сайдбаре.

### Документация

- `docs/05-roadmap/ideas.md`: идея №16 дополнена утверждённым паттерном (путь «чат без пресета →
  присвоить → править» и «чат с нуля → сохранить как пресет»); добавлены идеи №17
  (командный проект: права и «предложить изменения», git для людей), №18 (GitHub как
  хранилище проекта, двусторонняя синхронизация), №19 (изолированные React-превью на
  сервере, оценка нагрузки); таблица «Порядок выполнения» обновлена.

## [0.67.2] - 2026-11-10

### Добавлено

- **Схемы и PDF к шести документам** в едином пастельном «house style»: устав
  (`charter.md`), протокол и ворота (`process/workflow.md`), роли (`process/roles.md`),
  эксплуатация и топология (`ops/operations.md`), дизайн-система (`ops/design-system.md`),
  каталог пакетов (`packages.md`). Новые SVG — в `docs/assets/`, печатные версии — в
  `docs/pdf/` (собраны `build_pdf3.py`, схемы встроены). `docs/README.md` обновлён:
  перечни графики и PDF.

## [0.67.1] - 2026-11-10

### Добавлено

- **Скил `create_diagram` — ассистент рисует блок-схемы.** По структурированному описанию
  (заголовок, блоки `id/label/group`, связи `from/to/label`, раскладка vertical/horizontal)
  детерминированно строит пастельную SVG-схему в стиле документации (`catalog.yaml` +
  `handlers.py`, `danger: safe`, `tier: base`). Назначен роли `documentalist`. XML-экранирование,
  валидация входа и защита от транспортной обрезки (большая схема → понятная ошибка, а не
  битый SVG). Тесты — `tests/test_create_diagram.py`.

## [0.68.1] - 2026-11-10

### Исправлено

- **Значок «близко к лимиту» в квотах** показывался у любого пользователя с заданным лимитом
  независимо от расхода (BUG-002). Теперь он появляется только при расходе ≥80% (near) и
  ≥100% (exceeded); при уровне «ok» и без лимита его нет. Добавлен тест.

## [0.68.0] - 2026-11-10

### Добавлено

- **Авто-компакция контекста (как в OpenCode)** — защита от потери контекста и сбоев на
  длинных диалогах:
  - при приближении к лимиту окна модели (буфер: 15% окна, но не меньше 16k токенов) старая
    переписка заменяется **структурированным резюме** (цель, решения, сделано, в работе,
    блокеры, следующие шаги, важные файлы), недавние ~15k токенов остаются рядом;
  - резюме **инкрементальное** (по новым «старым» сообщениям с прошлого чекпоинта),
    переиспользует модель чата (или `compaction_model`), метрится в расход — **без перерасхода
    токенов**;
  - если провайдер отклонил запрос как «слишком длинный» — однократное сжатие и повтор
    (ветки не ретраятся с чужим контекстом; второй отказ — нормальная ошибка);
  - история **не теряется**: резюме засчитывается только при корректном ответе модели
    (пустое/усечённое/ошибка — не двигает чекпоинт).
  Контракт — `docs/06-contracts/step-2.7.4-large-context-design.md`.

## [0.67.0] - 2026-11-10

### Добавлено

- **Индикатор контекстного окна в шапке чата** (как в OpenCode): кольцо заполнения и подпись
  `12K / 128K` — сколько токенов уже занято тем, что уходит модели, из лимита её окна, в
  процентах. Цвет по порогам (зелёный <60%, янтарный 60–85%, красный >85%), подсказка/aria с
  процентом. Обновляется при открытии/переключении чата, после ответа и при смене модели;
  работает и в обычных чатах, и во «Флоу». Ошибки/нулевой лимит — индикатор скрыт.
- **Лимиты контекста моделей** (`model_context_windows`, `default_context_window`) и эндпоинт
  `GET /api/v1/conversations/{id}/context` (`{model, used_tokens, limit_tokens, percent,
  parts}`), считающий занятое по реальным сборщикам контекста (system/память/недавние/
  вложения/правила). Контракт — `docs/06-contracts/step-2.6.8-context-window-design.md`.
- Заложен дизайн надёжной работы с большим контекстом и файлами (OpenCode-style compaction,
  с экономией токенов) — `docs/06-contracts/step-2.7.4-large-context-design.md` (реализация далее).

### Документация

- **`business-model.md` проиллюстрирован тремя схемами** (пастельный house-style) и собран в PDF:
  экономика (выручка/затраты/прибыль по 20–40 клиентам, точка безубыточности), монетизационная
  лестница (слои 0→3) и продуктовая матрица (где сервер × готовность). Файлы —
  `docs/assets/business.{economics,ladder,matrix}.svg`; печать — `docs/pdf/business-model.pdf`.
- **`roadmap.md` и `go-to-market.md` проиллюстрированы и собраны в PDF.** Карта этапов
  (статусы + под-шаги, `assets/roadmap.stages.svg`) и «три лагеря рынка и где место Synchro»
  (`assets/gtm.market.svg`); печать — `docs/pdf/roadmap.pdf`, `docs/pdf/go-to-market.pdf`.

## [0.66.2] - 2026-11-10

### Изменено

- **README «План» расписан по всем этапам** (1 → 1.1–1.3 → 2 → 2.9.1 → 3 → 3.1 → 3.5 →
  4 → 4.5 → 4.5.1 → 5 → 6) со статусами; убран расплывчатый пункт «Дальше».
- **Исправлен порядок этапов в обзорной таблице `roadmap.md`** (2.9.1 и 3.1 стояли не по
  возрастанию; теперь 2.9.1 — под Этапом 2, 3.1 — под Этапом 3).
- **Документация консолидирована: −4 файла.** Объединены связанные документы без потери
  содержания:
  - четыре контракта Этапа 3.1 (`async-stt`, `device-routing`, `device-settings-ui`,
    `voice-mcp`) → один [`docs/06-contracts/step-3.1-voice-design.md`](docs/06-contracts/step-3.1-voice-design.md)
    с разделами A/Б/Г/Д;
  - `competitive-analysis.md` + `marketing-usps.md` → один
    [`docs/02-marketing/go-to-market.md`](docs/02-marketing/go-to-market.md) (рынок, конкуренты, позиционирование и
    маркетинговая упаковка).
  Ссылки во всех документах обновлены; блок-схема актуализирована.
- **Блок-схема документации переименована** `docs-map.svg` → `documentation-map.svg`. Причина:
  GitHub кэширует картинки по URL, и старая схема показывалась из кэша даже после обновления;
  смена имени гарантирует свежий рендер. Ссылки в `README.md` и `docs/README.md` обновлены.
- **README, таблица «Статус» приведена в порядок.** Убраны дубли и разнобой (смешение этапов
  с не-этапами, покрытие лишь части этапов): теперь это операционное состояние (деплой,
  проверки, провайдер, документация), а статусы этапов — в разделе «План» и `roadmap.md`.

### Исправлено

- **Ctrl+V в настольном клиенте.** В поля (ключ подключения, вход) теперь реально вставляется
  текст по `Ctrl+V` (и `Ctrl+Shift+V`) — перехват на фазе захвата в Slint + чтение системного
  буфера через `arboard`; обычный ввод не затронут. Кнопка «Вставить» остаётся как запасной путь.
- **Установщик больше не мигает консолью.** `taskkill`/`wscript` запускаются с
  `CREATE_NO_WINDOW` — три окна командной строки при установке убраны.
- **Повторный запуск установщика мгновенный.** Если бинарники уже те же — ничего не
  перезаписывается, запущенные процессы не убиваются, окно успеха не показывается. Ярлыки
  создаются и на рабочем столе, и в меню «Пуск» и ведут на приложение (`synchro-desktop.exe`),
  а не на установщик.

## [0.66.1] - 2026-11-10

### Исправлено

- **Вставка ключа подключения в настольном клиенте.** В поле «Ключ подключения» не работала
  вставка (ни ПКМ → «Вставить», ни `Ctrl+V` — встроенный буфер Slint в этой сборке не
  подхватывался). Добавлена кнопка **«Вставить»**, которая читает системный буфер обмена
  напрямую (`arboard`) и подставляет ключ; ошибки (пустой буфер и т.п.) — понятным текстом.
  Установщик `Synchro-Setup.exe` пересобран с исправлением.

## [0.66.0] - 2026-11-10

### Добавлено

- **Установщик «в один клик» `Synchro-Setup.exe`** (самораспаковывающийся, ~22 МБ): кладёт
  `synchro-desktop`/`synchro-agent`/`synchro-mcp` в `%LOCALAPPDATA%\Synchro`, создаёт ярлык
  на рабочем столе, сеет дефолтный конфиг (не затирая существующий) и запускает окно. Перед
  копированием останавливает запущенные процессы Synchro (обход `os error 32` при
  переустановке), сообщения — через `MessageBoxW` (UTF-16, без «кракозябр»).
- **«Включить голос» в окне клиента**: дозагружает локальные Piper (русский голос) и
  whisper.cpp (`ggml-base`) в `%LOCALAPPDATA%\Synchro` с прогрессом, безопасно распаковывает
  (защита от zip-slip) и прописывает пути в `agent-config.json`; агент пробрасывает
  `SYNCHRO_*` в MCP.
- **Упрощённое окно клиента**: это панель локального агента/MCP, а не клиент чатов. Статус —
  три честных состояния (офлайн / процесс запущен без связи / подключено; «онлайн» только
  при реальной связи с сервером). Убраны нерелевантные разделы «Устройства» и «Активные
  задачи»; управление устройствами и чаты — в веб-версии.
- **Блок-схема структуры документации** (`docs/assets/docs-map.svg`): наглядно показывает,
  с чего начать и за что отвечает каждый файл/папка; встроена в `README.md` и `docs/README.md`.

### Изменено

- **Терминология этапов унифицирована.** Во всей человекочитаемой документации
  (`README`, `roadmap`, `architecture`, `charter`, `ideas`, `AGENTS`) один термин — «Этап»;
  убраны смешения «Stage/Этап/Шаг» и ярлык «Этап 1.5» (хаб — это «Этап 1»).
- **Под-шаги Этапа 1 перенумерованы непрерывно.** Бывшие «1.6 / 1.7 / 1.8» (вход, прямые
  API, язык) не имели предшественников 1.1–1.5 — это было артефактом старого ярлыка «1.5».
  Теперь это **1.1 / 1.2 / 1.3**; файл контракта — `design/step-1.1-design.md`. Ряд логичен:
  Этап 1 → 1.1 → 1.2 → 1.3 → Этап 2 → Этап 3. Правило «целое — этап, с точкой — под-шаг»
  записано в `roadmap` и `README`.

### Исправлено

- `kind=mcp`: кадры JSON-RPC к `synchro-mcp` завершаются `\n` (иначе обмен зависал до
  таймаута); агент пробрасывает голосовые `SYNCHRO_*` env в MCP-субпроцесс.

## [0.65.9] - 2026-11-10

### Изменено

- **Временные файлы — в `_scratch/`.** Заведена папка `_scratch/` для тестового мусора
  (аудио, дампы STT/TTS, скриншоты, черновые JSON). Она не попадает в git (`.gitignore`)
  и исключена из деплоя (`scripts/deploy.ps1`). Правило записано в `AGENTS.md` и в
  профили агентов (`.opencode/agents/`), чтобы агенты не сыпали мусор в корень репозитория.
- **`.gitignore` и деплой** чистят артефакты сборки настольного клиента
  (`desktop/Synchro-Setup.exe`, `target/`, тестовые `*.wav`).
- **`README.md` обновлён под текущее состояние (0.65.9):** актуальные возможности, структура,
  ссылки на витрину `docs/00-overview/product-overview.md`, карту `docs/README.md` и PDF.

## [0.65.8] - 2026-11-10

### Изменено

- **PDF-файлы вынесены в `docs/pdf/`.** Печатные версии документов больше не лежат в корне
  `docs/` рядом с markdown и SVG. Обновлены путь сборки PDF и навигационная карта
  `docs/README.md`.

## [0.65.7] - 2026-11-10

### Добавлено

- **Графика документов в `docs/assets/`.** Все SVG-схемы вынесены в отдельную папку
  `docs/assets/`; ссылки в документах обновлены.
- **`architecture.md` переработан и проиллюстрирован тремя схемами** (пастельный
  house-style): компоненты и связи (заменяет ASCII-схему), три главных сценария
  (чат/ПК/документ), технологический стек (готовое/расширяем/своё). Обновлён раздел
  «Что уже есть и что дальше» (актуальные шаги, ссылки на roadmap/design/ideas).

## [0.65.6] - 2026-11-10

### Изменено

- **Документация разложена по подпапкам.** Контракты шагов (`step-*.md`) перенесены в
  `docs/06-contracts/` (27 файлов), эксплуатационные документы (`operations`, `performance`,
  `design-system`) — в `docs/07-operations/` (3 файла). В корне `docs/` остались человеко-ориентированные
  документы. Ссылки во всех файлах обновлены, добавлен навигационный индекс `docs/README.md`
  (карта раздела по ролям: владелец, бизнес, разработка, процесс, история).
- **`docs/05-roadmap/ideas.md` переструктурирован** по разделам продукта (чат и модели, проекты/роли,
  файлы, воронка, агент, визуализация); у каждой идеи статус (✅/🟡/⬜), в конце — порядок
  выполнения с обоснованием. Планы реализации вынесены в контракты `step-*`, а не в бэклог.

## [0.65.5] - 2026-11-10

### Исправлено

- **Маршрутизация речи на устройство перестала зависать** (агент `kind=mcp`, Задача Д1).
  Агент писал MCP-запросы без завершающего `\n`, а `synchro-mcp` читает line-delimited
  JSON — из-за этого обмен ждал конца строки вечно и сервер отвечал 503 по таймауту.
  Теперь каждый кадр JSON-RPC завершается переводом строки (`frame_line`), добавлен
  unit-тест формата. Найдено живым тестом на устройстве (unit-тесты не покрывали реальный
  субпроцесс); после фикса ответ приходит за ~0.8 c с чистой ошибкой «piper binary not
  configured» вместо таймаута.

## [0.65.4] - 2026-11-10

### Добавлено

- **Документация для человека и бизнеса**: новый `docs/00-overview/product-overview.md` — витрина
  продукта простыми словами (что это, возможности, конкуренты, кейсы, термины,
  позиционирование). К нему — три наглядные блок-схемы `.drawio`
  (структура/архитектура/сценарий с голосом). Добавлен скилл рисования схем
  `.opencode/skills/synchro-drawio/`. Исправлены неверные пути `agent/` → `desktop/`
  в `README.md` и `docs/03-architecture/architecture.md`.
- **Маршрутизация речи на устройство** (Шаг 3, Задача Д; `speech.stt`/`speech.tts`):
  сервер может выполнить распознавание/синтез на подключённом ПК (локально, whisper.cpp/
  Piper), когда он онлайн и объявил возможность, по политике `prefer_device_then_cloud`
  (иначе — облако), иначе — понятная ошибка.
  - Агент (`synchro-agent`) умеет задачи `kind=mcp`: запускает локальный `synchro-mcp`
    по stdio, вызывает инструмент, возвращает результат (STT — текст, TTS — путь к файлу
    в sandbox-корне, без бинарного аудио по WebSocket). Контракт —
    `docs/step-3.1-device-routing-design.md`, Д1.
  - Бэкенд: выбор онлайн-устройства с нужной возможностью, создание/диспатч `kind=mcp`-задачи
    (`agent_tasks.tool`/`arguments`, миграция `0032`), поллинг результата, облачный фолбэк.
    Эндпоинты `POST /api/v1/speech/device/stt`, `/speech/device/tts`. Д2.
  - Исправлен HIGH-баг поллинга: чтение статуса учитывает запись из другой сессии
    (`populate_existing`), добавлен non-mocked тест реального пути задача→результат.

## [0.65.3] - 2026-11-10

### Исправлено

- При анализе больших файлов размышляющая модель больше не показывает ошибочное
  «модель вернула пустой ответ», когда оно на самом деле упёрлось в лимит вывода:
  стриминговый путь теперь передаёт `finish_reason` из провайдера и отличает обрыв
  (`length`) от честно пустого ответа. В обоих случаях выполняется одна повторная
  попытка с запросом «дай краткий ответ без рассуждений»; если и она не даёт
  результата, при обрыве по лимиту показывается понятное сообщение «ответ прерван:
  размышление упёрлось в лимит вывода», а не «пустой ответ».

## [0.65.2] - 2026-11-10

### Добавлено

- **Голосовой ввод во Флоу: «завершить и отправить».** Пока записываете речь, Enter или
  кнопка «Отправить» останавливают запись, дожидаются расшифровки и сразу отправляют
  сообщение. Клик по микрофону во время записи по-прежнему просто останавливает запись.
  Пустая расшифровка не отправляется.
- **Компактный «Что Флоу помнит»:** кнопка перенесена из отдельной строки в основную
  строку шапки чата как компактная иконка (освобождает вертикальное место). Индикатор
  «отвечает…» и доступный статус сохранены.

### Проверено

- Настройки стиля и поведения Флоу (`style` / `style_prompt`) корректно сохраняются и
  попадают в системный контекст модели; живая проверка их применения требует
  ключа реального провайдера (прод сейчас на `mock`).

## [0.65.1] - 2026-11-10

### Исправлено

- Голосовой ввод в Opera и других браузерах с «заглушечным» `webkitSpeechRecognition`:
  раньше код уходил на нативный путь, который в Opera не работает (нет сервиса
  распознавания) — ни текста, ни ошибки. Теперь нативный распознаватель признаётся
  рабочим только там, где он действительно работает (Chrome/Edge/Safari); в остальных
  браузерах голосовой ввод идёт через серверный STT (Яндекс), который уже проверен вживую.

## [0.65.0] - 2026-11-10

### Добавлено

- **Асинхронный серверный STT** (Шаг 3, Задача Б; FastAPI): длинные/большие аудиозаписи
  распознаются в фоне без блокировки и без упора в лимит Yandex short-audio. Endpoint'ы
  `POST/GET/DELETE /api/v1/speech/stt/tasks`, статусы `pending→processing→done|failed`,
  нарезка на куски с абсолютными смещениями сегментов, таймауты и лимиты, учёт расхода.
  Хранение — в БД (`stt_tasks`, миграция `0031`). Текущий чат-STT `/speech/stt` не изменён.
  Контракт — `docs/step-3.1-async-stt-design.md`.
- **Экран «Настройки устройства»** в десктоп-клиенте (Шаг 3, Задача Г; Rust/Slint): ввод
  ключа подключения / выпуск нового ключа, выбор функционала ПК (capabilities) чекбоксами
  из каталога возможностей, запуск агента и live-статус. Агент читает выбранные возможности
  из `agent-config.json` и объявляет их в `hello`. Контракт —
  `docs/step-3.1-device-settings-ui-design.md`.

## [0.64.0] - 2026-11-10

### Добавлено

- **Локальный голос в MCP-агенте** (Шаг 3, Э7a; `desktop/mcp`, Rust): инструменты
  `audio.preprocess` (декод в 16k mono, обрезка тишины, нормализация громкости, счёт
  речевых сегментов), `speech.stt` (whisper.cpp) и `speech.tts` (Piper). Локально, без
  облака; бинарники/модели задаются конфигом/окружением; файлы — внутри sandbox-корня;
  субпроцессы с таймаутом и без секретов окружения; чистая ошибка при отсутствии
  бинарника/модели/пути. Контракт — `docs/step-3.1-voice-mcp-design.md`. Прод-веб не
  затрагивается (выкат агента — отдельно).

## [0.63.7] - 2026-11-10

### Исправлено

- Позиция прокрутки по чату восстанавливается точно: сохраняется смещение верхнего
  видимого сообщения относительно кромки, поэтому возврат в чат ставит список ровно туда,
  где вы остановились, а не «прыгает» на высоту одного сообщения (это и было «случайная
  середина»).
- При переключении чата больше не срабатывает принудительный скролл вниз: восстановление
  управляет «следовать за дном» само, поэтому позиция не перезаписывается дном.

## [0.63.6] - 2026-11-10

### Исправлено

- Позиция прокрутки по каждому чату теперь запоминается корректно: при переключении
  контейнер больше не перезаписывает сохранённую позицию нового чата «случайным» значением
  из предыдущего (позиция сохраняется только когда список уже показывает нужный чат).

## [0.63.5] - 2026-11-10

### Исправлено

- Переключение между чатами больше не сбрасывает прокрутку на случайное место: позиция
  восстанавливается только когда список уже принадлежит открываемому чату, и при каждом
  заходе (раньше могло «залипнуть» на промежуточной позиции).

## [0.63.4] - 2026-11-10

### Исправлено

- Страница «Версии и изменения» теперь прокручивается до конца (собственный скролл-контейнер;
  раньше длинный журнал обрезался).

## [0.63.3] - 2026-11-10

### Добавлено

- Страница **«Версии и изменения»** (`/changelog`): полный журнал версий — что добавлено и
  что исправлено. Открывается по клику на номер версии в подвале сайдбара. При сборке
  `CHANGELOG.md` копируется в веб-ассеты, поэтому страница всегда актуальна.

## [0.63.2] - 2026-11-09

### Изменено

- Скрепка теперь сразу открывает **системный выбор файла с устройства** (а не отдельное окно
  со списком): выбранный файл сразу загружается в чат.

### Исправлено

- Скролл: позиция восстанавливается при открытии чата и после выхода из настроек, даже если
  контент догружается/перерисовывается (повторное применение после раскладки).

## [0.63.1] - 2026-11-09

### Исправлено

- Открытие настроек больше не сбрасывает прокрутку чата к первому сообщению: точная позиция
  запоминается в момент открытия и восстанавливается при закрытии, даже если список
  перемонтировался.

## [0.63.0] - 2026-11-09

### Добавлено

- **Размышление модели отдельно от ответа** (как в OpenCode): поток reasoning показывается
  в сворачиваемом блоке «Размышление», а в историю сохраняется только финальный ответ.
- Если после длинного рассуждения финальный ответ пустой (в т.ч. на больших файлах), один
  автоповтор просит модель дать ответ без длинных рассуждений.

## [0.62.2] - 2026-11-09

### Изменено

- Если вложения ещё загружаются/извлекаются, сообщение больше не уходит сразу «без
  контекста»: оно ставится в ожидание и отправляется автоматически, когда файлы обработаны
  (с подсказкой «Ждём обработки файлов»).
- Разбор файлов по умолчанию выполняет отдельный «аналитик» (subagent): свой промпт и модель
  профиля (а не дешёвая title-модель), по одному файлу в фоне.

## [0.62.1] - 2026-11-09

### Добавлено

- **Просмотр документов с оформлением**: DOCX рендерится в HTML (mammoth, с санитизацией),
  PDF и картинки — нативно; вкладки «Документ» и «Текст ИИ» в просмотрщике вложения.
- Кнопка **«Файлы чата»** в шапке — все вложения чата с открытием и скачиванием.
- Скрепка открывает файлы **по папкам** (проводник), а для чата без проекта показывает
  только файлы этого чата (раньше — все файлы из всех чатов).

### Исправлено

- Открытие настроек больше не сбрасывает прокрутку чата к первому сообщению.

## [0.62.0] - 2026-11-09

### Изменено

- Нарезка больших файлов: части с перекрытием 300 символов (фраза не рвётся на стыке),
  итоговое сведение стало **итеративным** (без потери хвоста), а для крупных документов
  (> 8000 символов) используется модель профиля, а не дешёвая title-модель.

## [0.61.9] - 2026-11-09

### Добавлено

- Номер версии виден в подвале боковой панели (`vX.Y.Z`); в «Настройках» он тоже остаётся.

## [0.61.8] - 2026-11-09

### Исправлено

- Повторная загрузка того же файла в чат снова работает: файл можно прикрепить к новому
  сообщению (свободный дубль не создаётся; миграция `0030` снимает старое ограничение).
- Пустой ответ модели: один автоматический повтор перед показом ошибки.
- При отправке вложенные файлы **сразу переходят к сообщению** и исчезают из поля ввода,
  а не висят в нём, пока модель печатает.

## [0.61.7] - 2026-11-09

### Исправлено

- Удаление чата больше не уменьшает общий расход и токены: введены накопительные счётчики
  пользователя, которые не зависят от истории чатов (миграция `0029` с бэкфиллом текущих
  значений). `/usage/summary` теперь считает по ним.

## [0.61.6] - 2026-11-09

### Исправлено

- Ответы больше не обрываются на полуслове из-за лимита вывода: `max_tokens` поднят с 4096
  до 8192 (длинные рассуждения не упираются в потолок). Настраивается
  `SYNCHRO_AI_MAX_OUTPUT_TOKENS`.

## [0.61.5] - 2026-11-09

### Добавлено

- «Флоу»: свободный **промпт стиля и поведения** — в настройках, раздел «Стиль ответов».
  Описываете тон/манеру/правила, текст добавляется к системной инструкции Флоу.
- Поле `conversations.style_prompt` (миграция `0028`).

## [0.61.4] - 2026-11-09

### Добавлено

- Файлы у отправленного сообщения: клик по чипу открывает просмотрщик в окне — показывает
  **обезличенный текст** (именно его получает ИИ), число замаскированных фрагментов и кнопку
  «Скачать оригинал».
- Эндпоинт `GET /conversations/{id}/attachments/{aid}/text` (обезличенный текст; работает и
  для чатов без проекта).

## [0.61.3] - 2026-11-09

### Изменено

- Очередь сообщений (пока модель отвечает) показывается прямо в ленте чата — полупрозрачные
  пузыри «В очереди» с кнопкой «Убрать»; отправленное сообщение сразу уходит в чат, а не
  висит в поле ввода. В поле остаётся только компактный счётчик очереди.

## [0.61.2] - 2026-11-09

### Исправлено

- Стрелка «вниз» в чате снова работает: слушатель прокрутки перепривязывается при смене
  чата/контента (раньше залипала после первого срабатывания).
- Ветка использует модель текущего чата и не меняет настройки чата (раньше могла подставить
  другой фолбэк-модель).

## [0.61.1] - 2026-11-09

### Исправлено

- Скачивание вложения в чате без проекта: новый эндпоинт по id вложения (раньше кнопка
  ничего не делала, если у чата нет проекта).
- Сплит-панель больше не открывается сама: выбор второго чата сохраняется только пока
  панель открыта, поэтому после закрытия/перезагрузки она не всплывает.

## [0.61.0] - 2026-11-09

### Добавлено (крупные файлы — «сессия по файлу»)

- Каждый файл один раз суммируется (последовательно, по частям, из **обезличенного** текста)
  дешёвой моделью; в контекст чата подмешивается **конспект**, а не весь документ — лимиты
  токенов не «складываются» разом и длинные чаты не дорожают. Если провайдер не настроен —
  безопасный фолбэк на усечённый текст.
- Поля `workspace_files.summary` / `summary_status` / `summary_updated_at` (миграция `0027`).

## [0.60.2] - 2026-11-09

### Исправлено

- Синтез речи: чанки теперь воспроизводятся с паузами — короткая между предложениями,
  длинная между абзацами, мини-пауза при вынужденном разрезе длинного предложения.
  Абзацы сохраняются (раньше склеивались), текст не «сливается в одно» и не появляется
  пауз посреди фразы.

## [0.60.1] - 2026-11-09

### Исправлено

- Вложения в чате: контекст больше не съедает бюджет первым крупным файлом — общий лимит
  делится между всеми файлами, поэтому модель видит каждый приложенный документ (баги 1/3
  от клиента).
- Расход в шапке чата — теперь просто текст (не кнопка); настройки открываются отдельной
  кнопкой-шестерёнкой (баг 10).

## [0.60.0] - 2026-11-09

### Добавлено (Шаг 3.1, Э5 — каталог возможностей)

- `GET /api/v1/capabilities`: возможности аккаунта с доступностью и исполнителями
  (`server`/`cloud`/`device`) и подсказкой, если недоступно.
- Каталог возможностей (`backend/app/capabilities/catalog.yaml`): чат, файлы, документы,
  веб-поиск, речь (STT/TTS), компиляция, MCP, локальная модель, деплой/предпросмотр.
- Устройство объявляет возможности при `hello` (`capabilities`); сервер хранит их в
  `device_keys.capabilities` (миграция `0026`). Возможность доступна, если устройство онлайн
  и объявило её.
- Агент объявляет `code.compile` (настраивается `--capability` / `SYNCHRO_AGENT_CAPABILITIES`).

## [0.59.0] - 2026-11-09

### Добавлено (архитектурный задел; поведение беты не меняется)

- Режим издания `SYNCHRO_EDITION = community | starter | business` (по умолчанию `business`)
  и свойства набора функций: разрешённые тиры скилов, применение квот, право серверного
  провайдера. DIY-издания — только базовые скилы и свои ключи; business — всё.
- В каталоге скилов поле `tier: base | pro` (все текущие — base); фильтрация по изданию
  в чате и в `GET /skills`.
- Квоты применяются только для `business` (DIY/BYOK не блокируются).

## [0.58.0] - 2026-11-09

### Изменено (архитектура, бета)

- Десктоп: выбран **Tauri** — оболочка с системным WebView вокруг веб-UI (веб — эталон
  вида). Агент — отдельный локальный сервис, управляется из браузера; Slint-окно — переходный
  вариант. Зафиксировано в `docs/step-3-design.md` (разделы 1–2, 8, 16–17).
- Продуктовая модель — две оси (где сервер × насколько готово): Community / Cloud Starter /
  Cloud Business / On-prem. DIY — только свои ключи (BYOK), «коробка» — наши ключи за
  лимитами, self-host — сторонние провайдеры; Community — лицензия source-available
  non-commercial. `docs/01-business/business-model.md` §11.6.
- Заложен задел под биллинг без реализации платежей: режим издания (feature set), деление
  скилов на `base/pro`, существующие лимиты. `docs/step-3-design.md` §17.

## [0.57.3] - 2026-11-09

### Исправлено

- Настольные `synchro-desktop` и `synchro-agent` больше не открывают окно консоли на Windows
  (`windows_subsystem = "windows"`).
- В основном окне клиента добавлена подсказка, что чаты и запуск задач выполняются в
  веб-версии.

## [0.57.2] - 2026-11-09

### Исправлено

- Настольный клиент: поля входа были связаны в одну сторону, из-за чего введённые email и
  пароль не доходили до состояния и вход отклонялся («Введите email и пароль»). Теперь связь
  двусторонняя (`<=>`); текст в поле выровнен по центру.

## [0.57.1] - 2026-11-09

### Исправлено

- Настольный клиент: запросы уходили без префикса `/api/v1` (nginx отвечал `405` на вход) —
  теперь база API нормализуется до `.../api/v1`; refresh-токен парсится из плоского ответа
  `/auth/refresh`.
- Окно настольного клиента оформлено в фирменном тёмном стиле сайта (акцент #22d3ee,
  фон #05080b, карточки #0b1118).
- Тесты `auth` больше не делят один временный каталог (устранён флейк).

## [0.57.0] - 2026-11-09

### Добавлено (настольный клиент, Шаг 3)

- Вход в настольный клиент как в вебе: email/пароль, авто-провижн устройства, безопасное
  хранение сессии (refresh-токен: keyring + файл 0600), авто-обновление токена.
- Список «Устройства» с кнопкой «Отключить» (revoke); отзыв текущего устройства
  останавливает агент и возвращает на экран входа.
- Агент запускается без ручного `--device-key`: читает `agent-config.json`, который готовит
  клиент. Вход через Яндекс — следующий шаг.

## [0.56.1] - 2026-11-09

### Исправлено

- Мобильная клавиатура: Enter в поле ввода теперь переносит строку, а не отправляет
  сообщение (отправка — кнопкой). На десктопе Enter по-прежнему отправляет; Shift+Enter —
  перенос.

## [0.56.0] - 2026-11-09

### Добавлено (настольный агент, Шаг 3)

- Связка окна (Slint) с демоном через локальный IPC (127.0.0.1 + случайный порт +
  одноразовый токен): живой статус подключения, id устройства, список активных задач.
- Кнопка «Стоп-кран» в окне останавливает все задачи демона (через IPC, с фолбэком на
  файл-флаг); демон сообщает серверу `task_result status=cancelled`.
- Автозапуск демона: Windows — HKCU `Run` (без админа), Linux — systemd user unit.
- Новый крейт `synchro-ipc` (протокол, сервер, клиент) с тестами.

### Не сделано

- Системный трей — отдельной задачей с feature-флагом `tray` (на Linux тянет GTK).

## [0.55.0] - 2026-11-09

### Добавлено

- Голосовой ввод теперь работает в браузерах без Web Speech API (например, Opera):
  запись с микрофона конвертируется в браузере в 16 кГц моно PCM и отправляется на
  серверный STT (Yandex SpeechKit), распознанный текст подставляется в поле ввода.
  Браузерный Web Speech API остаётся основным путём, серверный — фолбэк.
- Эндпоинты `GET /speech/stt` (доступность) и `POST /speech/stt` (распознавание lpcm).

## [0.54.1] - 2026-11-09

### Добавлено

- Экспорт одного чата в Markdown из меню «⋯» шапки открытого чата: подгружает всю
  историю (с пагинацией), собирает роль/модель/дату/содержимое и вложения, скачивает
  файлом `название-чата.md`.

### Тесты

- Проверка, что `web_search` предлагается во «Флоу» при готовом провайдере и скрыт при `none`.

## [0.54.0] - 2026-11-09

### Добавлено

- Веб-поиск для ассистента (скил `web_search`), доступный во всех чатах, включая «Флоу».
  Провайдер переключаемый (`SYNCHRO_WEB_SEARCH_PROVIDER`): `searxng` — свой контейнер,
  бесплатно и без ключей (по умолчанию); `yandex` — Yandex Search API (по гранту Yandex
  Cloud); `none` — выключено.
- Контейнер SearXNG в `docker-compose.yml` (внутренний, JSON API) и конфиг
  `deploy/searxng/settings.yml`.

## [0.53.0] - 2026-11-09

### Изменено

- Piper выключен по умолчанию (`tts_piper_enabled=false`): локальный синтез больше не
  нагружает CPU/RAM сервера; его голоса скрыты и синтез недоступен. Остаётся локальным
  резервом, при необходимости включается обратно.
- Серверная озвучка (Яндекс SpeechKit) доступна **только владельцу аккаунта**: обычные
  пользователи не видят Яндекс-голоса и не могут их использовать (отсутствуют в списке,
  при запросе — 503), у них озвучка уходит в браузерный синтез. Учёт расхода идёт только
  по аккаунту владельца.
- В `docker-compose.yml` добавлен проброс `SYNCHRO_TTS_PIPER_ENABLED` и `SYNCHRO_TTS_PROVIDER`.

## [0.52.0] - 2026-11-09

### Добавлено

- Учёт расхода на серверный синтез речи (Яндекс SpeechKit): каждая реальная (не из кэша)
  озвучка пишется в таблицу `tts_usage` (провайдер, голос, символы, стоимость в ₽ по цене
  1342 ₽/млн симв.). Кэш-хиты не тарифицируются.
- Эндпоинт `GET /speech/usage` — суммарный расход по символам и рублям (за месяц и всего).
- В настройках голоса карточка «Расход на синтез (Яндекс)» с суммой за месяц и за всё время.

## [0.51.0] - 2026-11-09

### Исправлено

- Серверный голос больше не «молчит» и не сваливается в браузерный: воспроизведение переведено
  на Web Audio (AudioContext разблокируется по клику), поэтому autoplay-политика не блокирует
  звук после асинхронного запроса. Если браузер всё же блокирует — подсказка «Нажмите ещё раз».
- Из голосов Яндекса убран `dasha` (API её не поддерживает).

## [0.50.1] - 2026-11-09

### Исправлено

- Синтез речи: запрос к серверу ограничен 20 секундами — при зависании/сбое сразу
  переключается на браузерный голос, а не ждёт десятки секунд.

## [0.50.0] - 2026-11-09

### Изменено

- Серверный синтез воспроизводится по фразам: текст режется на чанки, аудио стартует через
  1–2 с, следующий чанк предзагружается во время проигрывания; кэш повторов.
- Yandex SpeechKit включён на сервере (ключ и Folder ID в `.env`, passthrough в
  `docker-compose.yml`); голоса Яндекса доступны в настройках голоса.

## [0.49.1] - 2026-11-09

### Исправлено

- Настройки голоса: если список серверных голосов не загрузился (например, во время
  деплоя), появилась кнопка «Обновить» и повторная загрузка; подпись Piper-голоса стала
  понятной («Русский — Дмитрий (Piper)»).

## [0.49.0] - 2026-11-09

### Добавлено

- Второй провайдер синтеза — **Yandex SpeechKit** по API-ключу: голоса `yandex:ermil`,
  `yandex:filipp`, `yandex:alena`, `yandex:jane`, `yandex:omazh`, `yandex:zahar`,
  `yandex:dasha`; выбирается в настройках голоса, при ошибке — откат. Ключ и Folder ID
  задаются только в `.env` на сервере (`SYNCHRO_YANDEX_TTS_API_KEY`,
  `SYNCHRO_YANDEX_TTS_FOLDER_ID`). Без ключа голоса Яндекса не показываются.

## [0.48.0] - 2026-11-09

### Добавлено

- Серверный нейроголос Piper (русский `ru_RU-dmitri-medium`): `GET /speech/voices`,
  `POST /speech/tts` (audio/wav), кэш повторов; бинарник и голос в образе.
- Настройки голоса: движок «Браузерный / Нейроголос (сервер)», выбор серверного голоса,
  проверка голоса; при ошибке сервера — откат на браузерный синтез.
- Кнопка «Озвучить» у ответов ассистента во всех чатах (повторный клик — стоп).

## [0.47.0] - 2026-11-08

### Исправлено

- Переключение на другой диалог во время ответа больше не сбрасывает генерацию: у каждого
  чата свой поток и очередь. Ответ продолжается в фоне, при возврате виден прогресс;
  «Остановить» и отмена очереди действуют только на активный чат.

## [0.46.1] - 2026-11-08

### Изменено

- В проекте кнопки переименованы, чтобы не путались: «Новый чат в проекте» (создать) и
  «Добавить существующие чаты» (прикрепить уже имеющиеся).

## [0.46.0] - 2026-11-08

### Изменено

- Проект — папка/группа чатов: пресет, роль и состав команды выбираются в чате (настройки
  чата), а не в проекте. У проекта убраны выбор пресета и роли; `projects.preset_key`/
  `default_agent_key` стали необязательными (миграция `0024`). Существующие чаты со своим
  пресетом не меняются.
- Промоушен из Флоу в проект без пресета создаёт обычный чат.

### Добавлено

- Сброс пароля владельцем из админ-аналитики: `POST /admin/users/{id}/password`
  (сгенерировать или задать свой), пароль показывается один раз; на странице входа —
  пояснение «сброс выполняет владелец» (почтовая отправка не используется).

## [0.45.0] - 2026-11-08

### Добавлено

- Провайдер по умолчанию в настройках (`users.default_provider_profile_id`): применяется к
  чатам без явного провайдера и без проекта; явный выбор и проект важнее.
- Флоу: настройка стиля ответов (кратко / обычно / подробно) и голосового вывода
  (вкл/выкл и выбор голоса) в настройках Флоу; стиль влияет на системный промпт.

### Исправлено

- Убрана задвоенная кнопка «Что Флоу помнит».

## [0.44.0] - 2026-11-08

### Добавлено

- Ассистент видит каталог: read-only скилы `list_presets` (ключи и названия пресетов) и
  `list_models` (доступные модели и текущая) — теперь может сам выбрать `preset_key`/модель
  без вопросов к пользователю.

## [0.43.0] - 2026-11-08

### Добавлено

- Старые бинарные Office-форматы: `.doc` (antiword), `.xls` (xls2csv), `.ppt` (catppt)
  читаются моделью. Конвертеры ставятся в образ и запускаются как короткоживущие
  подпроцессы с таймаутом; если конвертер недоступен — статус «Без текста».

## [0.42.0] - 2026-11-08

### Добавлено

- Больше форматов для чтения моделью: PPTX, ODT/ODS/ODP, EPUB, RTF, HTML, а также
  JSON/XML/YAML/INI/CONF/CFG/LOG (текстом). Для архивных форматов действуют лимиты размера.
- Уже загруженный файл можно прикрепить к сообщению и в чате без проекта: новый
  `GET /conversations/{id}/attachments/files` показывает файлы скрытого проекта «Вложения».

### Исправлено

- Неподдерживаемые форматы (например, старый `.doc`) больше не висят «в обработке»:
  помечаются «Без текста» — файл хранится и скачивается, но модель его не читает.

## [0.41.0] - 2026-11-08

### Добавлено

- Квоты пользователя (2.10, этап 1): месячные лимиты токенов и/или рублей
  (`users.monthly_token_limit`, `monthly_cost_limit`, миграция `0022_user_quotas`);
  превышение блокирует запросы модели `429 quota_exceeded` с цифрами. Владелец управляет
  лимитами в админ-аналитике (блок «Квоты»), пусто — без ограничения.

## [0.40.0] - 2026-11-08

### Безопасность

- Смена пароля: `POST /auth/password` (текущий + новый), отзыв refresh-сессий и выдача
  новой пары токенов; секция «Безопасность» в настройках.
- Проверка энтропии JWT-секрета в production (длина, уникальные символы, Шеннон);
  `"A"*32` больше не проходит.
- Очистка истёкших и давно отозванных `refresh_sessions` при входе.

## [0.39.0] - 2026-11-08

### Добавлено

- Сплит-вид (2.6.2): кнопка «Сплит» в шапке открывает второй чат рядом (только просмотр,
  на широких экранах); выбор сохраняется по пользователю; на узких экранах скрыт.
  Постоянная часть 2.6.2 закрыта (компактный режим — при необходимости позже).

## [0.38.1] - 2026-11-08

### Исправлено

- Лимиты nginx: тело запроса до 30 МБ для файлов и до 512 МБ для `/api/v1/import`
  (раньше 10 МБ блокировало загрузку до 25 МБ и импорт архива).

## [0.38.0] - 2026-11-08

### Исправлено

- WebSocket агента (`/api/v1/agent/ws`) теперь проксируется nginx с Upgrade — без этого
  настольный агент получал `404`.
- Rust-агент: явный rustls CryptoProvider (ring) и TLS для `wss://`.

## [0.37.0] - 2026-11-08

### Добавлено

- Настройки «Устройства и задачи» (Шаг 3): добавить устройство и один раз получить ключ,
  отозвать; выбрать устройство и запускать разрешённые команды (argv, cwd, таймаут),
  смотреть статус/вывод/exit-код, отменять задачи, автообновление активных.

## [0.36.0] - 2026-11-08

### Добавлено

- Серверная сторона протокола настольного агента (Шаг 3): WebSocket `/agent/ws` с
  аутентификацией по ключу устройства, пинг/идл-таймаут, реестр подключений; задачи
  `agent_tasks` (создание, список, отмена), миграция `0021_agent_tasks`.
- Исполнение задач в Rust-агенте (Э2): `run` без shell, allowlist команд, изоляция cwd в
  корне агента, очистка окружения, таймаут и отмена с kill, потоковые `task_log`,
  обрезка вывода; unit-тесты валидации.

## [0.35.0] - 2026-11-08

### Добавлено

- Вложения привязываются к отправленному сообщению: после отправки чипы уходят из поля
  ввода и показываются у сообщения в истории (`conversation_attachments.message_id`,
  миграция `0020_attachment_message`).
- Бот управляет своим чатом: скилы `get_chat_settings`, `rename_chat`, `set_chat_preset`,
  `set_chat_model`, `set_chat_pinned`, `set_chat_archived` — доступны во всех чатах,
  включая обычные и «Флоу» (без агента).
- Расход чата вынесен в шапку компактным чипом (токены и рубли, детали в подсказке;
  клик открывает настройки); из настроек блок убран.

### Исправлено

- Ответ больше не прокручивает ленту вниз: после отправки показывается своё сообщение без
  «прилипания» к низу во время стрима.
- Иконка «Перенести в проект» показывается только в режиме «Флоу».

## [0.34.2] - 2026-11-08

### Исправлено

- Флоу: кнопка «В проект» убрана из шапки — перенос доступен иконкой у конкретного
  сообщения (вопрос/ответ).
- Перетаскивание файлов работает во всей области чата, а не только над полем ввода.
- Повторная загрузка того же файла после открепления больше не падает с ошибкой: файл
  переиспользуется из проекта.
- Голосовой ввод: если браузер не поддерживает распознавание (или нет HTTPS), показывается
  понятная подсказка вместо молча неактивной кнопки.

## [0.34.1] - 2026-11-08

### Исправлено

- Удаление чата закрывало все вкладки: теперь закрывается только эта вкладка и открывается
  соседняя (как при обычном закрытии вкладки); если вкладок не осталось — главный экран.

## [0.34.0] - 2026-11-08

### Добавлено

- Расход по проекту (2.7.2): `GET /projects/{id}/usage?days=` (итоги и разбивка по чатам)
  и блок «Расход проекта» в обзоре проекта (период 1/7/30/90, токены, стоимость, топ чатов).

## [0.33.0] - 2026-11-08

### Добавлено

- Правила проекта (2.7.2): поле `projects.instructions` (до 8000 символов), редактирование в
  форме проекта, превью в обзоре; текст добавляется в системный контекст модели
  (`SYNCHRO_PROJECT_RULES_CHARS`). Миграция `0019_project_rules`.
- Ручное сжатие сессии: `POST /conversations/{id}/compress` и кнопка «Сжать сессию» в
  настройках чата (summary обновляется по запросу; flow не сжимается).

## [0.32.0] - 2026-11-08

### Добавлено

- LSP-транспорт (Шаг 3): Rust-крейт `synchro-lsp` — фрейминг `Content-Length`, инкрементальный
  декодер, запуск языкового сервера подпроцессом, запросы/уведомления. Языковые серверы
  (pyright/clangd/rust-analyzer) подключаются как внешние процессы — Python в приложении нет.
- Связка агент ↔ окно (Шаг 3): агент пишет файл статуса (подключено/нет связи/остановлено),
  нативное окно его читает; «стоп-кран» создаёт стоп-флаг, который агент обрабатывает.

## [0.31.0] - 2026-11-08

### Безопасность

- Ограничение попыток входа/регистрации/refresh (rate limit, in-memory): окно и лимит
  настраиваются (`SYNCHRO_AUTH_RATE_LIMIT_ATTEMPTS`, `SYNCHRO_AUTH_RATE_LIMIT_WINDOW_SECONDS`),
  превышение → `429` с `Retry-After`; успешный вход сбрасывает счётчик. IP берётся из
  доверенного прокси (Caddy). Ограничение: на процесс (при нескольких воркерах нужен Redis).

## [0.30.0] - 2026-11-08

### Добавлено

- Скрываемый сайдбар (2.6.2): кнопка свернуть/развернуть на десктопе, состояние
  сохраняется по пользователю; мобильный режим прежний.
- MCP-инструменты (Шаг 3): безопасные read-only `sys_info`, `fs_list`, `fs_read`
  с изоляцией корня (`SYNCHRO_MCP_ROOT`), лимитом чтения и защитой от выхода за пределы
  папки; JSON-RPC stdio.

## [0.29.0] - 2026-11-07

### Добавлено

- Экспорт и импорт всех данных (2.9): скачать архив `.synchro` со всеми проектами, чатами,
  сообщениями, ветками, тезисами Флоу и файлами; импорт в аккаунт с пересборкой связей.
  API-ключи не экспортируются — профили провайдеров требуют повторного ввода.
- «Ход выполнения» (2.8): свёрнутый блок структурных шагов инструментов во время ответа
  (статусы, краткий результат; без сырых рассуждений модели).
- Каркас Шага 3 на Rust: workspace `desktop/` с `synchro-agent` (WebSocket hello/ping,
  переподключение, приём задач, стоп-кран) и `synchro-mcp` (JSON-RPC stdio). Собирается
  и проходит fmt/clippy/test; UI и исполнение задач — следующие этапы.
- Анализ перехода сервера с Python на Rust/C/Go (`docs/analysis/python-to-rust-go.md`).

## [0.28.0] - 2026-11-07

### Добавлено

- Прикрепление файлов прямо из чата: кнопка «Загрузить файл» в диалоге вложений и
  перетаскивание файлов (drag&drop) в поле ввода.
- Вложения для чатов без проекта: файлы хранятся в скрытом системном проекте «Вложения»
  (`projects.is_system`, миграция `0018_projects_system`); чат остаётся без проекта.
- Эндпоинт `POST /conversations/{id}/attachments/upload` (multipart).

### Изменено

- Прикрепление доступно во всех обычных чатах, а не только в чатах проекта; во «Флоу»
  по-прежнему нет.

## [0.27.0] - 2026-11-07

### Добавлено

- Ветвление диалога (2.8): ветка от сообщения как дочерняя лента со спойлером «Ветка: …»,
  собственной нумерацией и контекстом (основная лента до родителя + ветка). Действия:
  свернуть/развернуть, перенести вывод в основную, удалить. Миграция `0017_branches`.
- Скачивание прикреплённого файла прямо из чата (у чипа вложения).

### Исправлено

- При удалении чата его вкладка теперь закрывается автоматически.
- Ветки недоступны во «Флоу» (сервер отвечает `409`): политика памяти/переноса работает
  по одной основной ленте.
- Счётчик сообщений в карточке чата учитывает только основную ленту, без сообщений веток.

## [0.26.0] - 2026-11-07

### Добавлено

- Во «Флоу» можно выбрать модель и провайдера: шестерёнка в шапке открывает настройки
  (модель, провайдер, расход, автоскролл).
- Перенос в проект конкретного обмена: иконка «В проект» у сообщения (вопрос + ответ,
  ответ + вопрос; без соседа — само сообщение).
- «Флоу» нельзя привязать к проекту: сервер отвечает `409`, в интерфейсе такой привязки
  нет.

## [0.25.0] - 2026-11-07

### Добавлено

- Светлая тема (2.6.1): семантические CSS-переменные, палитра по дизайн-системе,
  переключатель «Системная / Тёмная / Светлая» с сохранением по пользователю, без
  перезагрузки; контраст проверяется тестом (WCAG AA). Тёмная тема визуально не изменилась.
- Вложения файлов в чате (2.7.2): прикрепить файл проекта к чату, модель учитывает
  извлечённый текст (лимит `SYNCHRO_ATTACHMENT_CONTEXT_CHARS`, по умолчанию 20000);
  скрепка в композере, диалог выбора, чипы вложений, открепление.
- Режим проекта `files / code / rules` (`projects.mode`, по умолчанию `files`) — выбор
  в форме проекта.
- Миграция `0016_attachments_project_mode`.

## [0.24.0] - 2026-11-07

### Добавлено

- Дешёвая модель для названий чатов (`title_model`, по умолчанию `gpt-oss-20b`, ~0.001 ₽
  за заголовок) с запасной цепочкой (`mistral-nemo` → `qwen3.7-flash` → модель чата).
- Сохранение черновика сообщения по каждому чату: текст не пропадает при переключении
  вкладок и возврате.

### Исправлено

- Пункты «В проект» и «Удалить чат» в меню чата не срабатывали: выпадающее меню пряталось
  под лентой сообщений. Шапка поднята над лентой.
- Названия чатов на слабой модели (например `llama-3.2-1b`) получались бессмысленными
  («Привет»); теперь название генерирует сильная дешёвая модель, приветствия отсекаются.
- В настройках чата провайдер теперь идёт перед моделью.

## [0.23.0] - 2026-11-07

### Добавлено

- Цвет проекта: миграция `0015_project_color`, поле `color` в API, выбор цвета в форме
  проекта, цветная отрисовка в сайдбаре, карточке и пилюле чата.
- Авто-название новых чатов по контексту первого сообщения через LLM (в фоне, после
  ответа, чтобы не задерживать первый токен); сразу ставится заглушка из первых слов.
- Восстановление позиции скролла при открытии чата (там, где остановился).
- «Мягкий» фокус на отправленном сообщении: ответ и начало генерации видны, можно
  свободно прокручивать.
- Вкладки чатов выделены: активная — контрастная подложка и accent-нить, неактивные —
  различимы.

### Удалено

- Теги убраны из интерфейса (бэкенд и данные тегов не тронуты; разделение чатов —
  через цвет проекта).

## [0.22.0] - 2026-11-07

### Добавлено

- Очередь отправки (2.6.7): сообщения можно набирать и отправлять во время стрима — они
  встают в очередь и уходят по одному (FIFO) после завершения текущего ответа.
- Показ очереди в композере: счётчик «N», строка с превью и кнопка отмены каждого
  элемента; «Остановить» прерывает ответ и очищает всю очередь.
- sequence захватывается при постановке в очередь (строго возрастает, без дублей).
- Очередь живёт в клиенте и сбрасывается при смене чата; бэкенд и API не менялись.

## [0.21.0] - 2026-11-07

### Добавлено

- Фактическая загрузка CPU в процентах: host-снимок читает `/proc/stat`, история и пики
  несут `cpu_percent`; график «Загрузка CPU» 0–100 с линией 100% вместо трёх линий
  load average (тот остался вторичной подписью).
- Цветовая подсветка значений нагрузки в верхних карточках: CPU <60 зелёный,
  60–85 жёлтый, >85 красный; память/диск <70/70–90/>90. Рядом текстовая метка
  «норма / высокая / критическая» (не только цвет).
- Локальная сборка образов: `scripts/build_images.ps1` собирает на ПК, загружает на
  сервер и проверяет `/health`; инструкция — `docs/operations.md` 6.1.

### Исправлено

- `scripts/deploy.ps1` и `docs/operations.md`: адрес сервера `YOUR_SERVER_IP`, SSH-порт `22`
  (вместо старого `OLD_SERVER_IP:37313`).
- `deploy.ps1`/`build_images.ps1`: ожидание `/health` с повторными попытками и проверка
  `.env` вместо фиксированной паузы.

## [0.20.0] - 2026-11-07

### Добавлено

- В форме проекта у каждой роли можно выбрать модель: «Как у проекта» или модель
  провайдера/глобального списка.
- Карточка проекта показывает модель роли; снятие всех переопределений очищает их.
- При смене провайдера/пресета и при редактировании недоступные модели сбрасываются,
  сохранение не падает с `422`.

### Изменено

- Смена роли проекта пересчитывает модель переназначенных чатов на модель новой роли.

## [0.19.0] - 2026-11-07

### Добавлено

- Аналитика за период в часах (1/6/24/168) и рейтинг клиентов по расходу и токенам
  в диагностике.
- Графики диагностики: вертикальная линия наведения с подсказкой времени и значений,
  разреженные метки, нагрузка в процентах от CPU с линией 100%.
- Бэкенд моделей по ролям проекта: `projects.agent_models`, миграция `0014`; создание
  чата и смена роли учитывают модель роли. Интерфейс — следующим шагом.

### Исправлено

- Логи диагностики: честное разделение «ещё не собраны» и ошибки, автоповтор, кнопка
  «Обновить логи», автообновление.
- Адаптивные шапки чата, диагностики и аналитики: заголовок не наезжает на кнопки.
- При смене ролей проекта переназначенные чаты получают модель новой роли.

## [0.18.0] - 2026-11-07

### Добавлено

- История метрик и графики диагностики: нагрузка 1/5/15, память и swap, диск,
  максимальный CPU контейнера; периоды 1 ч / 6 ч / 24 ч / 7 дней; пики за период.
- `history.jsonl` в host-снимке, прореживание с сохранением всплесков.
- Автообновление диагностики каждые 30 секунд с паузой на скрытой вкладке, число vCPU
  и пояснение к нагрузке.

### Исправлено

- Аналитика бета-тестов на PostgreSQL: `GROUP BY` больше не использует `coalesce` с
  bind-параметром; эндпоинт отдаёт `200` вместо `500`.
- Ротация логов диагностики: свежие `backend.log`/`web.log`/`caddy.log` больше не уезжают
  сразу в `previous/`.

## [0.17.0] - 2026-11-07

### Добавлено

- Диагностика сервера для владельца: нагрузка, память, диск, uptime, контейнеры,
  версия и миграция, размер БД и счётчики.
- Просмотр логов backend/web/caddy с маскированием секретов и выгрузка ZIP-пакета.
- Host-скрипт снимка раз в минуту, read-only монтирование, ротация логов.
- Страница `/admin/diagnostics` и пункт «Диагностика» в меню владельца.

### Безопасность

- Доступ только `is_owner`; Docker socket не монтируется; путь фиксирован; path traversal
  исключён; секреты и токены вырезаются из логов и пакета.

## [0.16.0] - 2026-11-07

### Добавлено

- Безопасное извлечение текста из DOCX, PDF, XLSX, TXT, MD, CSV и ZIP; RAR пока
  отклоняется с понятным статусом.
- Входное обезличивание: email, телефон, карта, паспорт, СНИЛС, ИНН, пароли и API-ключи;
  политика `pii` по умолчанию, плейсхолдеры, без записи значений в логи.
- Интерфейс: статус извлечения, предпросмотр обезличенного текста, повтор и ручное
  обновление статуса.
- Миграция `0013_workspace_extract`; разбор в отдельном процессе с таймаутом и лимитами.

### Безопасность

- Макросы, OLE-объекты и внешние ссылки не исполняются; ZIP Slip, symlink и бомбы
  отклоняются; наружу отдаётся только обезличенный текст.

## [0.15.0] - 2026-11-07

### Добавлено

- Аналитика бета-тестов для владельца: расход и токены по пользователям, проектам,
  пресетам, моделям и дням, период 7/30/90 дней.
- `GET /api/v1/admin/analytics`, `UserRead.is_owner`, страница `/admin/analytics` и пункт
  «Аналитика» в меню профиля только для владельца.

### Безопасность

- Аналитика доступна только `is_owner` (403 остальным); в ответе только агрегаты, без
  текста сообщений, файлов и ключей.

## [0.14.0] - 2026-11-07

### Добавлено

- Вход через Яндекс ID: OAuth 2.0 + PKCE, привязка к существующему владельцу, вход только
  по уже существующей привязке. Второй владелец не создаётся.
- Блок «Привязки» в настройках и кнопка «Войти через Яндекс» на странице логина.
- Таблица `user_oauth_accounts`, миграция `0012`; Mail.ru и Google выключены до получения
  Client ID/Secret.

### Безопасность

- `state` и `nonce`, PKCE S256, белый список redirect URI, токены только во фрагменте,
  секреты провайдера не логируются и не возвращаются.

## [0.13.0] - 2026-11-07

### Добавлено

- Настройки чата в модальном окне: модель с ценами, API-провайдер, роль, теги, расход,
  сводка, закрепление/архив и переключатель автопрокрутки.
- Цены моделей в списке выбора модели чата (из профиля провайдера).
- Отключаемая автопрокрутка: по умолчанию выключена, есть кнопка «к последнему».
- В план добавлены 2.6.7 (очередь отправки), 2.14 (аналитика бета-тестов), 2.1.1
  (модели по ролям проекта) и 2.7.3 (безопасные архивы).

### Изменено

- Вкладки открытых чатов скрыты на мобильном, на десктопе остаются.
- Шапка чата разгружена: основные настройки ушли в модальное окно.

## [0.12.2] - 2026-11-07

### Изменено

- Тёмная тема контрастнее: приглушённый текст, границы, поля и поверхности стали заметнее,
  палитра `ink` чуть светлее. Добавлен тест контраста пар токенов (WCAG AA для текста и
  акцентов).

## [0.12.1] - 2026-11-07

### Добавлено

- В план добавлен Шаг 2.13 — умный дом хаб: локальный хаб (Home Assistant или свой
  сервис) как «руки» платформы — управление светом/датчиками/замком голосом (2.12) и
  скилами (2.2); локальные протоколы Zigbee/Matter/BLE, без облаков; своя ESP32-плата —
  опционально. Черновик контракта — `docs/step-2.13-design.md` (не заморожен).

### Исправлено

- Переключение вкладок без мерцания: открытые чаты кэшируются в памяти, данные
  показываются сразу, фон тихо обновляет; кэш привязан к пользователю и ограничен.
- Проект в левой панели раскрывается аккордеоном и сдвигает чаты вниз; список чатов без
  проекта больше не замещается. Отдельная иконка открывает страницу проекта.
- Пресеты возвращены под кнопки «Флоу»/«Новый чат» и сворачиваются; состояние запоминается
  по пользователю.

## [0.12.0] - 2026-11-07

### Добавлено

- Файлы проекта: загрузка, список, скачивание и удаление, квоты 25 МБ на файл, 200 МБ и
  200 файлов на проект; миграция `0011_workspace_files`, том `workspace_data`.
- Потоковая загрузка: чтение чанками по 1 МиБ, досрочный `413`, файл не держится в памяти
  целиком.
- В план добавлен Шаг 2.6.5 — контраст тёмной темы (WCAG AA); заморожен контракт 2.7.1.

### Изменено

- Вкладки чатов закрываются с первого раза; закрытая вкладка не возвращается.
- Боковая панель: клик по проекту открывает страницу проекта, отдельная иконка фильтрует
  чаты, добавлен разделитель, «закреплённые/архив» перенесены в компактное меню.

### Безопасность

- Path traversal отклоняется, скачивание только `attachment` + `nosniff`, лимиты и квоты
  проверяются до записи, все файлы изолированы по `user_id` и проекту.

## [0.11.1] - 2026-11-07

### Добавлено

- В план добавлен Шаг 2.12 — голосовое устройство: Яндекс Станция Лайт 2 (с часами) как
  голосовой терминал платформы (Флоу и проекты/скилы голосом). Серверные STT/TTS,
  стенд-мост (эмуляция протокола Алисы) и on-device клиент. Черновик контракта —
  `docs/step-2.12-design.md` (не заморожен; замораживаем после экспериментов Э0–Э2).

## [0.11.0] - 2026-11-07

### Добавлено

- Вкладки открытых чатов, как в OpenCode: до 8 вкладок, активная подсветка, закрытие,
  горизонтальная прокрутка, восстановление после перезагрузки. Список изолирован по
  пользователю (`synchro.openChatTabs:<user_id>`), старый общий ключ удаляется.
- Расход по открытому чату: токены и рубли в шапке, обновление после ответа; новый
  owner-scoped `GET /conversations/{id}/usage`.
- Новый порядок левой панели: «Флоу» и «Новый чат», поиск, проекты, разделитель и чаты
  без проекта; пресеты — сворачиваемый блок внизу.
- `GET /conversations?unassigned=true` — только чаты без проекта.
- Документ `docs/01-business/business-model.md`: сегменты, фактический расход токенов, себестоимость,
  тарифы, юнит-экономика, мультиклиентность и юридические риски.
- В план добавлены Шаги 2.10 (мультиклиентность, биллинг, квоты), 2.11 (диагностика
  нагрузки), 2.5.2 (модель и добавление во «Флоу»), 2.6.3, 2.6.4; решение по мультиклиентности
  зафиксировано в ADR-0017.

### Изменено

- Список чатов по умолчанию показывает только чаты без проекта; при выборе проекта —
  чаты этого проекта.
- Шаг 1.6 расширен до Яндекс ID, VK ID, Mail.ru и Google; регистрация клиентов через OAuth
  отнесена к Шагу 2.10.

## [0.10.0] - 2026-11-06

### Добавлено

- Цены моделей по единицам тарификации: изображения за штуку, видео за секунду,
  транскрипции за минуту, синтез речи за 1M символов, модерация за запрос (бесплатно — 0).
  Категории моделей и режим «Все модели» показывают не-чат модели отдельной строкой с
  пометкой «цена не указана», если цены нет.
- Выбор API прямо в чате: чат без проекта подключает свой профиль-провайдер или возвращается
  к серверному (`provider_profile_id` в `POST`/`PATCH /conversations`); для проектного чата
  провайдер наследуется от проекта.
- Сортировка моделей по стоимости: «Сначала дешёвые» / «Сначала дорогие», модели без цены —
  в конце; по умолчанию — по названию.
- Действие «В проект» видно и на мобильном, и на десктопе.

### Изменено

- Роли тематического чата ограничены `default_agent_keys` пресета: бэкенд отвечает `422` на
  чужую роль, интерфейс показывает только роли пресета.
- `DiscoveredModel` расширен полями `category`, `selectable`, `price_unit`, `price_from`,
  `price_to`; список моделей AITunnel строится из публичного каталога, недостающие чат-модели
  добавляются с ценой, неизвестные id помечаются `preset`/`other`.

### Безопасность

- Профиль провайдера на уровне чата проверяется на владельца и включённость; проектный чат
  отвергает подмену провайдера, публичный каталог тянется без ключа и с лимитом размера.

## [0.9.0] - 2026-11-06

### Добавлено

- Автоматическая загрузка цен AITunnel: для выбранных моделей подставляются рубли за
  1M входных и выходных токенов из публичного каталога.
- Подписи провайдера у моделей: в форме видно `gpt-4o · OpenAI`, в списке моделей чата
  тоже показывается провайдер. Подписи хранятся в `provider_profiles.model_providers`
  (миграция `0010`).
- Привязка существующего чата к проекту и перенос между проектами; отсоединение возвращает
  чат в обычный режим и очищает роль/промпт проекта.
- На странице проекта — «Добавить чат»: выбор существующих чатов и массовая привязка к
  проекту.

### Изменено

- `PATCH /conversations/{id}` принимает `project_id` (в том числе `null`).
- `POST /provider-profiles/discover-models` возвращает провайдера и цены модели.
- API-контракт и контракт Шага 2.4 обновлены.

## [0.8.2] - 2026-11-06

### Исправлено

- Вместо пустого экрана при сбое загрузки показывается сообщение с причиной: HTML-заглушка
  остаётся, пока React не смонтируется, а `boot.js` перехватывает ошибки скриптов и
  таймаут загрузки.
- Сборка транспилируется до ES2019, чтобы старые Android WebView и iOS Safari не падали
  на синтаксисе современных браузеров.

## [0.8.1] - 2026-11-06

### Исправлено

- Чёрный экран у клиентов со старым `index.html` или service worker: контейнер `web`
  сохраняет хэшированные ассеты прошлых сборок в томе `web_assets` до 30 дней, поэтому
  старая вкладка или PWA находит свои файлы и не ломается после обновления.
- Старые ассеты удаляются автоматически по возрасту, чтобы том не рос бесконечно.
- `cloudflared` переведён на `network_mode: host` и обращается к `127.0.0.1:8080`:
  обновление контейнеров больше не вызывает ошибку Docker DNS `lookup web ... server
  misbehaving`, из-за которой вход отвечал «сервис временно недоступен».

## [0.8.0] - 2026-11-06

### Добавлено

- Загрузка списка моделей при подключении OpenAI-совместимого API: форма запрашивает
  `{base_url}/models`, показывает найденные модели с фильтром и чекбоксами, выбранные
  попадают в список моделей профиля.
- `POST /provider-profiles/discover-models`; ключ берётся из формы или расшифровывается
  из сохранённого профиля и никогда не возвращается и не логируется.
- Ограничения ответа: до 500 моделей и 1 МБ; понятные ошибки для 401/403/404/429/5xx.

### Изменено

- API-контракт, контракт Шага 2.4 и документация формы обновлены.
- Версия продукта и пакетов поднята до `0.8.0`.

## [0.7.1] - 2026-11-06

### Изменено

- Ленивые маршруты: чат, проекты, проект, настройки и приветствие грузятся отдельными
  чанками; основной JS уменьшился с ≈615 КБ до ≈352 КБ (gzip: 223 КБ → 112 КБ).
- API и HTML сжимаются на nginx (`gzip_proxied any`, уровень 5).
- Стриминг обновляет текст не чаще раза в 50 мс; готовые сообщения и Markdown
  мемоизируются, поэтому длинный чат не переразбирается на каждом токене.

### Добавлено

- Настройки голоса в разделе «Настройки»: голос, скорость, тон, кнопка «Прослушать»;
  выбор сохраняется на устройстве.
- Автовыбор лучшего голоса для RU/EN: нейронные и облачные голоса в приоритете.
- Разрешение микрофона для голосового ввода (`microphone=(self)`), ранее заголовок
  `Permissions-Policy` блокировал его полностью.

### Исправлено

- Голосовой ввод и озвучка используют согласованный язык и выбранный голос; при смене
  языка интерфейса сохранённый голос другого языка не применяется.

## [0.7.0] - 2026-11-06

### Добавлено

- Шаг 2.6: тематические чаты без проекта. `POST /conversations` принимает `preset_key` и
  необязательный `agent_key`; сервер собирает системный промпт из пресета и роли и
  игнорирует клиентский `system_prompt`.
- `Conversation.preset_key` в API и миграция `0009_conversation_presets`.
- Смена роли тематического чата через `PATCH /conversations/{id}` с пересборкой промпта.
- Лента пресетов в сайдбаре: клик создаёт тематический чат с ролью по умолчанию.

### Изменено

- Сайдбар стал плоским списком-сортировщиком: «Флоу» и компактный «+ Чат» в одной строке,
  пресеты между действиями и проектами, проекты — фильтры без папок и перехода на страницу.
- «Все теги» убраны из сайдбара; теги остаются в шапке чата.
- Шапка тематического чата показывает пресет и роль.
- `docker-compose.yml` передаёт `SYNCHRO_SECRETS_KEY` в контейнер бэкенда.
- Версия продукта и пакетов поднята до `0.7.0`.

## [0.6.1] - 2026-11-06

### Исправлено

- Флоу не удаляет старые сообщения, если провайдер обрезал ответ при сжатии тезисов
  (`finish_reason=length`/`max_tokens`); история сохраняется для повторной попытки.
- Первый ответ в пустом Флоу озвучивается после включения озвучки.
- Резюме переноса в проект больше не смешивает новый вопрос со старым ответом и не берёт
  обрезанный ответ провайдера.
- Диалог «В проект» сбрасывает выбранную роль при смене проекта.

## [0.6.0] - 2026-11-06

### Добавлено

- Шаг 2.5: режим «Флоу» — один непрерывный чат для повседневных задач, отдельный от
  проектов и общего списка чатов.
- Короткая память: хранятся последние 12 сообщений, при превышении окна старые сообщения
  сжимаются в тезисы (`flow_notes`), а сырая история удаляется. При ошибке извлечения
  сообщения не теряются.
- API: `GET /flow`, `POST /flow/reset`, тезисы `GET /conversations/{id}/flow-notes` и
  `DELETE /flow-notes/{id}`, перенос в проект `POST /conversations/{id}/promote`.
- Перенос последнего смыслового обмена в проект: сжатое резюме, выбранная роль, снапшот
  провайдера проекта; исходный Флоу не меняется.
- Интерфейс: кнопка «Флоу», компактная шапка, панель «Что Флоу помнит», сброс, голосовой
  ввод и озвучка через Web Speech API, диалог «В проект».
- Миграция `0008_flow`, частичный уникальный индекс «один Флоу на пользователя».

### Изменено

- `Conversation.mode` (`standard`/`flow`); Флоу скрыт из `/conversations` по умолчанию, но
  доступен по прямому id.
- Автосуммаризация не применяется к Флоу; вместо неё работает сжатие в тезисы.
- Голос обрабатывается браузером, аудио на сервер не отправляется.
- Версия продукта и пакетов поднята до `0.6.0`; обновлены API-контракт, дизайн-система,
  роадмап и `TODO.md`.

## [0.5.0] - 2026-11-06

### Добавлено

- Шаг 2.4: профили API-провайдеров на аккаунт — `mock`, OpenAI-compatible, Gemini и
  Anthropic; CRUD `/provider-profiles` с проверкой владельца.
- API-ключи хранятся в БД зашифрованными (Fernet, мастер-ключ `SYNCHRO_SECRETS_KEY`);
  наружу отдаются только `has_key` и последние 4 символа.
- Выбор профиля для проекта; чат запоминает профиль при создании, поэтому смена API у
  проекта не переписывает старые чаты. Порядок: чат → проект → глобальный провайдер.
- `GET /models?provider_profile_id=` возвращает модели выбранного профиля; модель вне
  списка отклоняется.
- Интерфейс: раздел «API и провайдеры» в настройках, выбор API при создании/редактировании
  проекта, карточка API в проекте, ограничение списка моделей в чате проекта.
- Миграция `0007_provider_profiles` и зависимость `cryptography==50.0.2`.

### Изменено

- Проекты и чаты получили `provider_profile_id`; при удалении профиля ссылки обнуляются,
  проекты и чаты откатываются к провайдеру по умолчанию.
- Выключенный профиль пропускается; ошибка расшифровки выбранного профиля не подменяется
  другим провайдером.
- Версия продукта и пакетов поднята до `0.5.0`; обновлены API-контракт, эксплуатация,
  архитектура, роадмап и `TODO.md`.

## [0.4.0] - 2026-11-06

### Добавлено

- Шаг 2.2: каталог безопасных скилов `search_history`, `list_project_chats`,
  `get_current_time` (`backend/app/skills/`), проверка формы JSON Schema и обработчики с
  ручной валидацией аргументов.
- Контракт инструментов у провайдеров: `ToolSpec`, `ToolCall`, tool-сообщения; полная
  поддержка `tools`/`tool_choice` и потоковых `delta.tool_calls` у OpenAI-compatible,
  детерминированный tool loop у `mock`.
- Цикл вызова инструментов в чате: до 5 раундов, SSE-события `tool`, суммирование usage
  и стоимости между раундами, итоговый текст сохраняется как обычное сообщение.
- Журнал `tool_runs` (миграция `0006_tool_runs`): аргументы, результат, статус, ошибка,
  время; промежуточные tool-сообщения в историю чата не попадают.
- API: `GET /skills` и `GET /conversations/{id}/tool-runs` с проверкой владельца.
- Интерфейс: строка активности инструмента в чате, раздел «Инструменты проекта» в
  карточке проекта, RU/EN-строки.
- Скилы ролей: Куратор — все три, Документалист/Ревьюер/Исследователь — поиск по истории.

### Изменено

- Опасные скилы (`confirm`, `critical`) в 2.2 не выполняются: модель получает понятную
  ошибку, действие пишется в журнал; сценарий подтверждения — 2.2.1.
- Gemini/Anthropic принимают параметр `tools`, но нативные инструменты по-прежнему
  отложены до 2.2.1.
- Версия продукта и пакетов поднята до `0.4.0`; обновлены API-контракт, роадмап,
  архитектура, статусы и `TODO.md`.

## [0.3.0] - 2026-11-06

### Добавлено

- Шаг 2.1: проекты с 12 пресетами и 16 ролями (`backend/app/catalog`), эндпоинты
  `/presets`, `/agents` и CRUD `/projects`, миграция `0005_projects`.
- Чаты привязаны к проекту и роли: `project_id`, `agent_key`, `project_name`; роль
  меняется из шапки чата, удаление проекта сохраняет историю и отвязывает диалоги.
- Интерфейс: список проектов, создание и редактирование проекта, карточка проекта,
  диалоги проекта, метки проекта в общем хабе, пагинация «Показать ещё».
- Каталог читается на старте: битый YAML останавливает запуск, а не даёт 500 на первом
  запросе пресетов.
- В системный промпт добавлена инструкция отвечать на языке пользователя.

### Изменено

- Проектные чаты всегда работают по промпту пресета и роли; внешний `system_prompt`
  игнорируется при создании и PATCH.
- Смена пресета через PATCH сбрасывает роли на набор нового пресета, если явно не
  передан `agent_keys`; повторная передача текущего пресета роли не трогает.
- При смене пресета или удалении роли существующие чаты проекта переназначаются на
  доступную роль, а их промпт пересобирается.
- `conversation_count` проекта считает только активные (неархивные) чаты и совпадает
  со списком на странице проекта.
- При удалении проекта вместе с привязкой сбрасывается собранный `system_prompt`.
- Версия продукта и пакетов поднята до `0.3.0`; обновлены README, AGENTS, архитектура,
  роадмап и записки `docs/step-2-design.md`, `docs/step-2.2-design.md`.

## [0.2.0] - 2026-11-05

### Добавлено

- Бэкенд Этапа 1: FastAPI, конфигурация через `SYNCHRO_*`, async SQLAlchemy,
  Alembic-миграции, health-эндпоинты.
- Вход владельца: регистрация первого пользователя, argon2-хэши, JWT access/refresh,
  атомарная ротация refresh-токенов с обнаружением одновременного повторного
  использования, отзыв сессий, ключи устройств с хранением только хэша.
- Защита от гонки при регистрации: в базе может быть только один владелец.
- Единый хаб чатов: диалоги, сообщения, потоковый ответ (SSE), смена модели,
  переименование, закрепление, архив, теги.
- Память длинных диалогов: скользящее резюме старой части и последние сообщения.
  Все сообщения до cutoff попадают в промпт; при пустом или обрезанном ответе провайдера
  cutoff не двигается, а потраченные токены всё равно учитываются.
- Поиск по истории: по словам, модели и датам; ручное редактирование резюме.
- Учёт токенов и стоимости в рублях по настраиваемой таблице цен, включая расход на
  автоматическое резюме.
- Провайдеры моделей: `mock` без ключа и универсальный клиент любого
  OpenAI-compatible API (AITunnel, OpenRouter, Ollama, LM Studio); base URL, ключ, модели
  и цены задаются конфигурацией.
- Прямые адаптеры Gemini (`gemini_direct`) и Anthropic (`anthropic_direct`): нативный
  стриминг, usage, finish reason и расчёт стоимости; тесты без сети на `MockTransport`.
- Веб-клиент: авторизация, чат со стримингом, поиск, теги, резюме, настройки,
  ключи устройств, установка как PWA.
- Локализация интерфейса RU/EN: каталоги переводов, переключатель RU/EN в шапке
  сайдбара, настройках, меню пользователя и на экране входа, автоопределение языка,
  сохранение в `localStorage`, locale-aware даты, числа и валюта.
- Язык хранится в профиле (`users.locale`, миграция `0004`) и синхронизируется между
  устройствами через `PATCH /auth/me/preferences`.
- Docker Compose: PostgreSQL+pgvector, бэкенд, nginx-фронтенд, опциональный
  исходящий туннель Cloudflare.
- `docs/03-architecture/api-contract.md`, `docs/operations.md`, скрипты деплоя, smoke-теста и
  резервного копирования.
- Stage 1 развёрнут на VDS: миграции применены, контейнеры здоровы, smoke-тест,
  интерфейс входа/чата и резервное копирование проверены.
- Миграция `0003` восстанавливает владельца на существующей базе и сбрасывает
  повреждённые старым алгоритмом cutoff, не удаляя сами резюме.

### Безопасность

- SSH: вход по паролю отключён, доступ только по ключу.
- Пароль root, показанный в переписке, ротирован.
- Секреты вынесены в `.env`; production-конфиг не стартует с пустым, коротким или
  известным placeholder-секретом JWT.
- Refresh-токены ротируются; повторное использование отозванного токена отзывает сессии.
- В логах нет тел запросов, токенов и ключей; добавлен `request_id`.
- `react-router-dom` обновлён до 7.18.5; `npm audit --omit=dev` — 0 уязвимостей.

### Изменено

- Версия продукта поднята до `0.2.0`; статусы README, архитектуры и роадмапа
  приведены к фактическому состоянию.
- Провайдер моделей больше не привязан к AITunnel: `SYNCHRO_AI_PROVIDER=openai_compatible`,
  `SYNCHRO_AI_BASE_URL`, `SYNCHRO_AI_API_KEY`, `SYNCHRO_AI_PRICES`. Старые
  `SYNCHRO_AITUNNEL_*` удалены.
- В план добавлен Этап 1.6: вход через Яндекс ID и VK ID как дополнение к паролю.
- В план добавлен Этап 1.7: прямые API провайдеров отдельными адаптерами под общим
  контрактом (Gemini, Anthropic и др.) — без привязки к одному поставщику.
- В план добавлен Этап 1.8: выбор языка интерфейса RU/EN, каталоги переводов и `Intl`.
- Из архитектуры убраны неудачные метафоры («коробки», «охрана», «HTTPS-замок»,
  «диспетчер»): компоненты описаны техническими терминами.

### Запланировано

- Этап 1.6: OAuth-вход через Яндекс ID и VK ID, привязка к существующему владельцу,
  после выбора постоянного HTTPS-адреса.
- Этап 1.7: прямые адаптеры Gemini/Anthropic, каталог возможностей и запасной провайдер.
- Этап 1.8: синхронизация выбранного языка через профиль (сейчас — только устройство),
  locale-aware PWA-манифест и серверные сообщения по кодам.
- Шаг 4.5: личный секретарь — почта, календарь, заметки, сводка дня.
- Шаг 6: нативные приложения Android/iOS — позже, строго после Шагов 2–5; сейчас
  мобильный доступ через PWA.
- Шаг 2: проекты, пресеты и агенты.
- Шаг 3: помощник на домашнем ПК.
