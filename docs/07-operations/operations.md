# Эксплуатация Synchro

> Короткая инструкция для владельца и дежурного. Секреты сюда не записываем.

## 1. Где что лежит

![Топология Synchro: сервер и устройства](../assets/operations.topology.svg)

*Рисунок 1. Что где работает: VDS с сервисами, доступ с устройств и домашний ПК с
агентом. Источник — `assets/operations.topology.svg`.*

| Что | Где |
|---|---|
| Проект на сервере | `/opt/synchro` |
| Секреты | `/opt/synchro/.env` (права `600`, в git не попадает) |
| База | Docker volume `synchro_db_data` |
| Резервные копии | `/opt/synchro/backups` |
| Веб-порт | только `127.0.0.1:8080` на сервере |

Снаружи открыт SSH (`22`) и веб-порты 80/443 (Caddy, домен `synchroai.ru`). Резервный
доступ к приложению — через SSH-туннель на `127.0.0.1:8080`.

## 2. Первый запуск

```bash
cd /opt/synchro
cp .env.production.example .env
# заполнить POSTGRES_PASSWORD и SYNCHRO_JWT_SECRET длинными случайными строками
chmod 600 .env
docker compose up -d --build
docker compose ps
curl -s http://127.0.0.1:8080/health
```

Миграции применяются автоматически при старте контейнера `backend`
(`alembic upgrade head`). Первый зарегистрированный аккаунт становится владельцем;
после этого регистрация закрыта.

## 3. Доступ с ноутбука (SSH-туннель)

На своей машине:

```powershell
ssh -i $env:USERPROFILE\.ssh\id_ed25519 -p 22 -N -L 8080:127.0.0.1:8080 root@YOUR_SERVER_IP
```

Окно оставить открытым, затем открыть `http://127.0.0.1:8080`. Основной доступ —
через `https://synchroai.ru` (Caddy).

## 4. Доступ с телефона (исходящий туннель)

Вариант A — быстрый публичный адрес Cloudflare (без аккаунта, адрес временный):

```bash
cd /opt/synchro
docker compose --profile tunnel up -d cloudflared
docker compose logs -f cloudflared
# в логах будет https://<random>.trycloudflare.com
```

Адрес меняется при перезапуске контейнера. Трафик идёт через Cloudflare; для личного
теста это допустимо, для постоянной работы лучше именованный туннель или Tailscale.

Вариант B — Tailscale: поставить Tailscale на сервер и телефон, войти в один аккаунт,
открывать `http://<tailscale-ip>:8080` (порт слушает только localhost, поэтому
понадобится либо `tailscale serve`, либо проброс на интерфейс Tailscale).

Для будущего входа через Яндекс ID/VK ID нужен **постоянный** HTTPS-адрес: быстрый
`trycloudflare.com` не подходит, потому что он меняется. Нужен домен с Caddy или
именованный Cloudflare Tunnel с закреплённым адресом.

## 5. Провайдер моделей

Провайдер задаётся в `.env` на сервере, код менять не нужно:

```
SYNCHRO_AI_PROVIDER=openai_compatible
SYNCHRO_AI_BASE_URL=https://api.aitunnel.ru/v1   # или OpenRouter, Ollama, LM Studio
SYNCHRO_AI_API_KEY=...                            # для локальных моделей можно пусто
SYNCHRO_AI_PRICES={"gemini-3.8-flash": [165, 825]}  # рубли за 1 млн токенов
```

Прямые API:

```
# Google Gemini (ключ из Google AI Studio)
SYNCHRO_AI_PROVIDER=gemini_direct
SYNCHRO_AI_API_KEY=...
SYNCHRO_DEFAULT_MODEL=gemini-...            # id из аккаунта провайдера
SYNCHRO_AVAILABLE_MODELS=gemini-...,gemini-...

# Anthropic (ключ из консоли Anthropic)
SYNCHRO_AI_PROVIDER=anthropic_direct
SYNCHRO_AI_API_KEY=...
SYNCHRO_DEFAULT_MODEL=claude-sonnet-...     # id из аккаунта провайдера
SYNCHRO_AVAILABLE_MODELS=claude-sonnet-...,claude-opus-...
```

Изображения (vision): чтобы модель «видела» прикреплённые скриншоты, добавьте её id в
`SYNCHRO_VISION_MODELS` (через запятую). Например, платформенный `deepseek-v4.1-flash`
принимает изображения:

```
SYNCHRO_VISION_MODELS=deepseek-v4.1-flash,qwen3.7-flash
```

Список можно задать через запятую или JSON-массивом (оба варианта принимаются). Он должен
быть проброшен в контейнер backend (уже есть в `docker-compose.yml`:
`SYNCHRO_VISION_MODELS: ${SYNCHRO_VISION_MODELS:-}`). Возможности моделей также берутся
из публичного каталога AITunnel (`modalities`), поэтому определение не гадает по имени.

Модели с подсказкой в id (`vision`, `-vl`, `omni`, `multimodal`) распознаются автоматически.
Для моделей без поддержки изображений картинки не отправляются — модель получает заметку,
что изображения прикреплены, но не видны.

Эмбеддинги для RAG (шаг 5.4a, необязательно; пустая модель — выключены):

```
SYNCHRO_EMBEDDINGS_MODEL=text-embedding-3-small
SYNCHRO_EMBEDDINGS_BASE_URL=        # пусто → SYNCHRO_AI_BASE_URL
SYNCHRO_EMBEDDINGS_API_KEY=         # пусто → SYNCHRO_AI_API_KEY
SYNCHRO_EMBEDDINGS_DIMENSIONS=1536
SYNCHRO_EMBEDDINGS_TIMEOUT_SECONDS=30
SYNCHRO_EMBEDDINGS_BATCH_SIZE=32    # 1–128
SYNCHRO_EMBEDDINGS_MAX_TEXTS=256
```

Клиент шлёт OpenAI-compatible `POST {base_url}/embeddings` с `{model, input}` батчами; ключ,
тексты документов и тело ответа не логируются. При пустой модели или без base URL возвращается
понятная ошибка «эмбеддинги не настроены».

Авто-подстановка фрагментов документов в контекст чата (RAG 5.5a):

```
SYNCHRO_DOC_RETRIEVAL_ENABLED=true     # false — выключить авто-retrieval
SYNCHRO_DOC_RETRIEVAL_MAX_FRAGMENTS=4  # 1–10 фрагментов на запрос
SYNCHRO_DOC_RETRIEVAL_MAX_CHARS=4000   # 500–20000 символов суммарно
```

Ассистент получает наиболее релевантные фрагменты файлов проекта (или вложений чата без
проекта) и правило ссылаться на имя файла и строки; при ошибке поиска/эмбеддингов блок просто
не добавляется, скилл `search_documents` продолжает работать.

Автоподтверждение инструментов (по умолчанию выключено):

```
SYNCHRO_AUTO_APPROVE_SKILLS=git_commit,run_python
```

Скилы из списка, которые обычно требуют подтверждения (`confirm`), выполняются без запроса.
Добавляйте только то, чему доверяете в песочнице; `critical`-скилы не автоподтверждаются.

Жизненный цикл подтверждений (обычно менять не нужно):

```
SYNCHRO_PENDING_TOOL_STALE_SECONDS=1800   # «выполняется» дольше → «результат неизвестен»
SYNCHRO_PENDING_TOOL_LIST_LIMIT=100       # строк в GET /pending-tools (1–200)
```

Порог должен быть больше максимального таймаута инструментов. После падения сервера
оставшиеся `executing` помечаются `unknown` и **не повторяются автоматически**: внешняя
команда могла уже выполниться. Список и результат доступны в чате после перезагрузки.

Маршрутизация моделей (по умолчанию выключена):

```
SYNCHRO_AUTO_ROUTING=true
SYNCHRO_ROUTING_CHEAP_MODEL=deepseek-v4-flash
SYNCHRO_ROUTING_STRONG_MODEL=deepseek-v4-pro
SYNCHRO_ROUTING_LONG_CHARS=1500
```

Действует только для чатов с моделью `auto`. Сильная модель выбирается для исследования
(`research_mode`), режима «Сначала план» (`plan_mode`), длинного запроса (длина больше
`SYNCHRO_ROUTING_LONG_CHARS`, минимум и по умолчанию 1500), вложений и кода (блок в
тройных обратных кавычках или inline-признаки `def `, `SELECT `, `{"`); короткая рутина
идёт на дешёвую. Выбор уважает
`allowed_models`, причина (`reason`) доступна в `PreparedChat` и логе `model_routing`.
При сбое дешёвой модели до начала ответа выполняется один повтор того же хода на сильной
модели (каскад 9a); ошибки после начала ответа и «слишком длинный контекст» идут прежним
путём. Чтобы включить опцию «Авто» в интерфейсе, задайте `SYNCHRO_AUTO_ROUTING=true` и
валидную сильную модель в рамках выбранного провайдера/профиля (или глобального
`model_list`): тогда `GET /models` вернёт `auto_routing: true`, а в настройках чата появится
пункт «Авто — по сложности задачи». Его выбор сохраняет за чатом `conversation.model =
"auto"`; каждый следующий ход роутится заново, а в сообщении ассистента и эскалации
указывается фактическая модель. При выключенном роутинге пункта нет, а создание/PATCH чата
с `auto` отклоняется (или при смене провайдера/роли чат получает модель по умолчанию).

Серверные правила качества ответа (включены по умолчанию):

```
SYNCHRO_ANSWER_QUALITY_HINT=true   # false — не добавлять инструкцию в контекст
```

Короткая системная инструкция «Качество ответа:» добавляется в каждый ход (обычные и
проектные чаты, план, исследователь, ветки, durable-очередь) и восстанавливается после
сжатия контекста: отвечать сразу по существу без шаблонных вступлений и воды, не выдумывать
факты/числа/даты/имена/ссылки, честно сообщать о нехватке данных и ошибках инструментов,
сохранять язык и единицы пользователя. Она не дублируется в одном запросе; флаг `false`
убирает её, экономя токены.

Вторая проверка ответа (критик): с 2.7.46 авто-проверка сложных ответов по
умолчанию выключена, как в OpenCode (ответ в один проход); явный тумблер
«Проверять каждый ответ» в настройках чата и кнопки «Проверить ответ» /
«Переписать иначе» работают всегда. Для прежнего автоматического режима:

```
SYNCHRO_CRITIC_MODEL=   # пусто — проверяет та же модель, что ответила; можно указать свою
SYNCHRO_ANSWER_CRITIC_AUTO=false             # авто-проверка сложных ответов (с 2.7.46 выкл.)
SYNCHRO_ANSWER_CRITIC_AUTO_MIN_CHARS=800     # порог длины длинного ответа
```

После содержательного ответа (не ветка, не пустой/ошибочный ход, не заглушка подтверждения
или файлов) сервер делает дополнительный вызов модели-критика с вопросом и готовым
ответом. Автоматически проверяются длинные ответы (≥ порога), ответы с блоком кода, после
двух и более инструментов или в режиме исследования; короткие простые ответы пропускаются.
Критик возвращает строгий JSON `{"verdict":"ok"|"issues","issues":[...],
"revised_answer":"..."}` и проверяет явные ограничения вопроса; при реальных исправлениях
итоговый текст заменяется (SSE `replace`), но только если правка сама проходит проверку
ограничений. Сообщение в БД и расход сохраняются уже с исправленным ответом. Дополнительный
вызов расходует токены и деньги (учитывается в `Message`, `done.usage` и общих итогах);
ошибка или мусорный JSON критика не ломают ход — остаётся исходный ответ. В durable-очереди
критик работает так же автоматически, итоговое сообщение в БД исправленное.

Долговременная память пользователя/проекта (`2.7.26`):

```
SYNCHRO_MEMORY_CONTEXT_ENABLED=true
SYNCHRO_MEMORY_CONTEXT_CHARS=1500
SYNCHRO_MEMORY_AUTO_EXTRACT=true
SYNCHRO_MEMORY_MODEL=           # пусто — title_model (если доступна), иначе модель чата
SYNCHRO_MEMORY_MAX_ITEMS=100
```

Записи хранятся в `user_memories`, управляются в «Настройки → Данные → Память»
или через `/api/v1/memories`. Авто-извлечение запускается в фоне после ответа
только при явных признаках устойчивого факта/предпочтения (`запомни`,
«предпочитаю», «я работаю», `remember`, `we use` и т. п.), не затрагивает Flow
и не хранит секреты.

Хук «тесты перед коммитом» (по умолчанию выключен):

```
SYNCHRO_HOOKS_TESTS_BEFORE_COMMIT=true
```

При включении `git_commit` сначала запускает `run_project_tests`; если тесты не прошли,
коммит отменяется с понятной ошибкой.

Пользовательские хуки проекта (`2.7.21`) хранятся в `.synchro/hooks.json` проекта
или задаются через `GET/PUT /api/v1/projects/{id}/hooks`. Пример:

```json
{
  "hooks": [
    {
      "name": "tests-before-commit",
      "event": "pre_tool",
      "matcher": ["git_commit"],
      "command": ["pytest", "-q"],
      "timeout_seconds": 30,
      "on_failure": "block"
    },
    {
      "name": "compile-after-edit",
      "event": "post_tool",
      "matcher": "edit_*",
      "command": ["python", "-m", "compileall", "-q", "."],
      "on_failure": "warn"
    },
    {
      "name": "tests-on-stop",
      "event": "stop",
      "command": ["pytest", "-q"],
      "timeout_seconds": 30,
      "on_failure": "block"
    }
  ]
}
```

Команды — только argv-массив из allowlist песочницы (`pytest`, `python -m compileall -q .`,
`npm test`, `npm run build`, `git`), запускаются в изолированной рабочей папке
песочницы чата без shell; общий лимит — 16 хуков и 16 КБ на файл. Неподходящий
`matcher`/команда дают `422` при сохранении; битый файл не ломает чат, а фиксируется
как ошибка `hook:config`. Аудит — в `tool_runs` (`hook:pre_tool`/`hook:post_tool`/
`hook:stop`) и событиях журнала `hook`. В веб-интерфейсе хуки настраиваются в
карточке проекта: вкладка «Обзор» → блок «Хуки проекта».

Лимит просмотрщика документов (на клиента, по умолчанию 120 запросов за 60 с):

```
SYNCHRO_DOC_RATE_LIMIT_ATTEMPTS=120
SYNCHRO_DOC_RATE_LIMIT_WINDOW_SECONDS=60
```

При превышении `/text` и `/download` отвечают `429` с `Retry-After`.

GitHub как хранилище проекта — опция, включается в проекте: `PUT /projects/{id}/git/remote`
с `https://github.com/owner/repo.git` и токеном (`repo`). Токен шифруется `SYNCHRO_SECRETS_KEY`
и не возвращается API; push — `POST /projects/{id}/git/push`.

Для прямых провайдеров `SYNCHRO_AI_BASE_URL` можно не задавать — используется
встроенный адрес. `SYNCHRO_DEFAULT_MODEL` и `SYNCHRO_AVAILABLE_MODELS` нужно задать явно:
скопируйте точные идентификаторы из аккаунта провайдера (примеры выше намеренно
сокращены, версии моделей меняются). Для `gemini_direct` id должен начинаться с
`gemini-` (допускается `models/gemini-...`), для `anthropic_direct` — с `claude-`;
иначе запуск остановится с ошибкой про `SYNCHRO_DEFAULT_MODEL`. Цены всё равно задаются
в `SYNCHRO_AI_PRICES`.

После изменения: `docker compose up -d backend`. Проверка: `/health` показывает
`provider`, а в чате появляется реальный ответ. Без `SYNCHRO_AI_PRICES` токены
учитываются, но стоимость пишется как `0`.

Если в старом `.env` остались `SYNCHRO_AITUNNEL_API_KEY`/`SYNCHRO_AITUNNEL_BASE_URL`,
замените их на `SYNCHRO_AI_API_KEY`/`SYNCHRO_AI_BASE_URL`: старые имена больше не читаются.

### Браузер (Playwright)

Read-only браузер — отдельный сервис `browser` в `docker-compose.yml` (FastAPI +
Playwright/Chromium), бэкенд обращается к нему по HTTP, сам Playwright в бэкенде не нужен.
Контейнер запущен с `read_only: true`, tmpfs `/tmp` 256 МБ, `no-new-privileges`, `cap_drop:
ALL`, лимитами `mem_limit: 512m`, `cpus: "1.0"`, `pids_limit: 256`, non-root пользователем и
только сетью `browser_net` (bridge с интернетом, без сетей `default`/`sandbox_internal` и
без доступа к БД/бэкенду). Бэкенд добавлен в `browser_net`, зависит от `browser` по
`service_started` и не блокирует свой healthcheck, если браузер недоступен.

```
SYNCHRO_BROWSER_URL=http://browser:8100   # пусто — скилл browser_read выключен
SYNCHRO_BROWSER_TIMEOUT_SECONDS=20       # 5–60, общий таймаут рендера
BROWSER_MAX_CONCURRENCY=2                # для контейнера browser: при занятости — 503
```

Проверка сервиса (из контейнера backend, он в сети `browser_net`):

```bash
docker compose exec -T backend python -c \
  "import urllib.request; print(urllib.request.urlopen('http://browser:8100/health', timeout=3).read().decode())"
```

`GET /health` отвечает `{"status":"ok"}`. `POST /render` принимает `{url,
timeout_seconds, max_text_chars, want_screenshot}` и возвращает финальный `url`, `title`,
`text`, `console_errors`, `screenshot_base64` и `http_status`; до `goto` и в
`page.route("**/*")` проверяются http/https, отсутствие userinfo, DNS и публичность всех
адресов (localhost/private/link-local/multicast/reserved/unspecified и `file://`,
`chrome://`, `javascript:` блокируются; `data:` разрешён). Клики, ввод, формы и скачивания
недоступны (`accept_downloads=False`). В чате при заданном `SYNCHRO_BROWSER_URL` появляется
скилл `browser_read` (`danger: safe`, в plan-mode разрешён): попросите «открой страницу
https://example.com и покажи текст/ошибки консоли/скриншот». Если сервис не подключён или
недоступен, скилл возвращает понятную ошибку («Браузер не подключён…», «сервис браузера
недоступен», таймаут/503), а ход чата не падает.

### Parser (таблицы и документы)

Разбор/правка таблиц и документов и фоновое извлечение текста вынесены в отдельный
контейнер `parser` (`backend/Dockerfile.parser`, `app.services.parser_service:app`).
Образ собирается из `python:3.12-slim`, ставит системные конвертеры `antiword`/`catdoc`
и Python-зависимости backend, копирует только `pyproject.toml` и `app/` (без `.env`,
тестов, `alembic` и ключей) и запускается non-root пользователем `parser`. В compose
контейнер работает с `read_only: true`, tmpfs `/tmp` 128 МБ, `no-new-privileges`,
`cap_drop: ALL`, лимитами `mem_limit: 512m`, `cpus: "1.0"`, `pids_limit: 128`; в его
окружении только `PARSER_INTERNAL_CONCURRENCY` (default 2 — второй рубеж
параллельности), `PARSER_MEM_LIMIT` (default 512 МиБ, RLIMIT_AS воркеров),
`PARSER_TIMEOUT` (default 30 с), `PARSER_FSIZE_LIMIT` и `TMPDIR=/tmp` — никаких
`SYNCHRO_DATABASE_URL`, JWT, ключей провайдеров и других секретов backend.

Сеть `parser_internal` объявлена как `internal: true` — выхода в интернет нет, в ней
только `backend` и `parser`; `parser` недоступен для `db`, `browser`, `sandbox` и хоста.
Backend добавлен в `parser_internal`, зависит от `parser` по `service_started` и получает:

```
SYNCHRO_PARSER_URL=http://parser:8200    # пусто = прежний локальный подпроцесс (dev/тесты)
PARSER_INTERNAL_CONCURRENCY=2            # для контейнера parser: одновременных разборов
PARSER_MEM_LIMIT=536870912               # RLIMIT_AS воркеров parser, 512 МиБ
PARSER_TIMEOUT=30                        # таймаут воркера и ожидания внутреннего слота
```

`POST /sheet`, `/spreadsheet`, `/document`, `/extract` принимают JSON с `base64` байтов
файла (лимит 25 МБ, как workspace; больше — 413), пишут вход только в `tempfile` и
удаляют временные файлы в `finally`. Режимы только `read`/`edit`; ошибки воркеров
возвращаются как 400/413/503 с понятным текстом без stacktrace. Backend ходит в parser
с таймаутом `extract_timeout + 10`; чтения (`/sheet`, `read`, `/extract`) повторяются
один раз при таймауте/сети/502–504, правки (`edit`) не повторяются. Общий семафор и
счётчики `services/worker_limits.py` продолжают действовать вокруг обоих путей; при
пустом `SYNCHRO_PARSER_URL` (dev/тесты) работает локальный подпроцесс, как раньше.

Проверка сервиса (из контейнера backend, он в сети `parser_internal`):

```bash
docker compose exec -T backend python -c \
  "import urllib.request; print(urllib.request.urlopen('http://parser:8200/health', timeout=3).read().decode())"
docker compose ps parser
docker compose logs --tail 100 parser
```

Ожидается `{"status": "ok"}`. Для ручной нагрузки скопируйте `scripts/parser_load_test.py`
в backend и запустите (см. `docs/07-operations/performance.md`).

### Воркеры обработки файлов и лимиты backend (облачная устойчивость H1/H4)

Таблицы, документы и фоновое извлечение текста делят один ограничитель параллельности
(`services/worker_limits.py`, семафор на процесс/event loop, общий для `spreadsheet`,
`document`, `extract`):

```
SYNCHRO_PARSER_MAX_CONCURRENCY=2          # 1–16, одновременно не больше N подпроцессов
SYNCHRO_PARSER_QUEUE_TIMEOUT_SECONDS=10   # 1–120 с, ожидание слота в очереди
SYNCHRO_PARSER_MEM_LIMIT=805306368        # RLIMIT_AS для таблиц/документов, 768 МиБ
BACKEND_MEM_LIMIT=1536m                   # mem_limit контейнера backend
BACKEND_CPUS=2.0                          # cpus контейнера backend
```

`backend` в `docker-compose.yml` ограничен `mem_limit: 1536m`, `cpus: 2.0` и
`pids_limit: 512` (переопределяется `BACKEND_MEM_LIMIT`/`BACKEND_CPUS`). При
`SYNCHRO_PARSER_MAX_CONCURRENCY=2` шесть одновременных запросов разбора/правки
обслуживаются двумя подпроцессами, остальные ждут в очереди; если ожидание превышает
`SYNCHRO_PARSER_QUEUE_TIMEOUT_SECONDS`, запрос получает понятную ошибку «сервер занят
обработкой файлов, повторите позже» (скилл/маршрут не падает, файл можно повторить).
`SYNCHRO_PARSER_MEM_LIMIT` применяется к RLIMIT_AS воркеров таблиц/документов;
`extract_mem_limit` (2 ГиБ) остаётся для фонового извлечения. В логах
`parser_worker_done`/`parser_worker_busy` есть kind, длительность, размер, код возврата —
без имён файлов и путей.

Снимок лимитов и счётчиков: `GET /api/v1/admin/diagnostics/workers` (только владелец) или
экран «Админ-панель → Диагностика» → блок «Воркеры обработки файлов»: активные/лимит,
ожидающие, пик, отказы, память воркера и таймаут очереди. При `active >= limit` или
`waiting >= limit` возвращается предупреждение `warning`. Пример проверки с токеном
владельца:

```bash
curl -s -H "Authorization: Bearer $TOKEN" \
  http://127.0.0.1:8080/api/v1/admin/diagnostics/workers
```

Рекомендации для VPS 2 vCPU: оставлять `SYNCHRO_PARSER_MAX_CONCURRENCY=1–2` и таймаут
очереди 10 с, `BACKEND_MEM_LIMIT` 1536 МБ (или 1024–2048 МБ по доступной памяти), следить
за `rejected`/`failed` и предупреждением; увеличивать параллельность только после замера
CPU/памяти, а браузер (`browser`) держать отдельным контейнером с его лимитами.

### Лимит частоты и защита веб-загрузок (облачная устойчивость H3)

`fetch_url` и `research` ограничены персональным лимитом на пользователя (ленивый
процессный `InMemoryRateLimiter` в `services/fetch_rate_limit.py`, ключ `fetch:<user_id>`):

```
SYNCHRO_FETCH_RATE_LIMIT_REQUESTS=30        # 1–600 запросов за окно
SYNCHRO_FETCH_RATE_LIMIT_WINDOW_SECONDS=60  # 1–3600 секунд
```

Один вызов инструмента `fetch_url` или `research` расходует одну попытку; внутренние
загрузки страниц внутри `research` отдельно не лимитируются (сохраняются его лимиты на
число запросов/источников/символов). При превышении скилл получает понятную ошибку
«слишком много запросов на загрузку страниц, повторите через N с» (ход чата не падает,
сетевые функции не вызываются). `browser_read` этим лимитом не облагается — у него свой
контракт и отдельный контейнер `browser`. При 401/403/429/5xx или сетевой
ошибке `fetch_url` (и загрузка страниц в `research`) при настроенном
`SYNCHRO_BROWSER_URL` автоматически повторяет загрузку через `browser_render`
(резервный браузер; для `offset != 0` и 404 не используется). После 16 веб-вызовов
за ход веб-инструменты убираются из набора провайдера, а модели добавляется подсказка
не выводить вызов инструмента текстом. Если модель всё равно присылает веб-вызов,
лишние веб-вызовы не исполняются и не попадают в журнал: сервер сразу запрашивает
финальный ответ без инструментов по уже собранным данным. Счётчики живут в памяти
процесса: после
перезапуска backend окно сбрасывается; при нескольких воркерах нужен общий store
(см. TODO).

Поиск (`web_search`, `research`) по умолчанию идёт через Firecrawl Search API v2:
`SYNCHRO_WEB_SEARCH_PROVIDER=firecrawl`, endpoint
`https://api.firecrawl.dev/v2/search` (`sources: ["web"]`), таймаут 20 с, до 8
результатов (`SYNCHRO_WEB_SEARCH_MAX_RESULTS`), хайлайты до 1500 знаков. API-ключ
не обязателен; бесплатный тариф Firecrawl ограничен 10 запросами `/search` в
минуту на команду — для повышенных лимитов задайте `SYNCHRO_FIRECRAWL_API_KEY`
(передаётся как `Bearer`). На 429/ошибке/пустом ответе Firecrawl `run_web_search`
прозрачно переходит на свой SearXNG (`SYNCHRO_SEARXNG_URL`, контейнер `searxng`;
из его движков с IP сервера стабильно отвечает Google CSE), затем на Wikipedia;
жёсткое отключение веб-инструментов на весь ход после 429 убрано. Выдача
SearXNG/фолбэка обогащается текстом топ-`web_search_enrich_pages` страниц (по
умолчанию 3, `web_search_enrich_chars=900`, таймаут 8 с; 0 отключает) через
SSRF-безопасный `url_fetch`. `research` может сделать до 4 поисковых запросов;
`yandex` (Yandex Search API v2, платный) остаётся отдельной альтернативой.

Клиентский фолбэк (`2.9.0`): если серверная цепочка поиска упала или вернула
пусто, `run_web_search_for_user` может попросить подключённый браузер/десктоп
пользователя выполнить поиск с его IP (keyless Parallel/Exa MCP). Web-клиент
держит 3 long-poll воркера к `/api/v1/client-search/claim` только пока идёт
ответ; браузер сам вызывает `mcp.exa.ai/mcp` и `search.parallel.ai/mcp`
(production CSP `connect-src` разрешает эти два origin). Если вкладки нет или
она не ответила за `SYNCHRO_CLIENT_SEARCH_TIMEOUT_SECONDS` (15 с), возвращается
исходная серверная ошибка. Выключатель: `SYNCHRO_CLIENT_SEARCH_ENABLED=false`.

SSRF и DNS pinning (`services/url_fetch.py`): проверяются только `http`/`https` без
`userinfo`, порты — только 80 для `http` и 443 для `https` (иные, включая 8080/8443/22,
отклоняются с `ValidationError`). `resolve_public_host` один раз резолвит хост
(`getaddrinfo`, все адреса должны быть публичными `is_global`) и возвращает
`(hostname, pinned_ip, port)`; `PinnedNetworkBackend` (наследник `httpcore.AnyIOBackend`)
заменяет только TCP-цель на закреплённый IP, поэтому повторного DNS-резолва нет, а
Host-заголовок, TLS SNI и проверка сертификата остаются на исходном домене. На каждом
редиректе (≤3, `301/302/303/307/308`; `https→http` допустим только на порт 80 публичного
хоста) проверка и pin выполняются заново. Явный `transport` (моки в тестах) используется
как раньше, но валидация URL/портов/приватных целей на каждом хопе сохраняется.

### Временное разрешение подтверждений (C3)

В карточке подтверждения, кроме «Разрешить для проекта/чата», есть кнопка «Разрешить в
этом ходе»: она одобряет действие и создаёт/обновляет правило `allow` уровня чата
(`ConversationToolPermission`) с сроком действия:

```
SYNCHRO_CONFIRM_TEMP_ALLOW_MINUTES=30   # TTL правила «в этом ходе», 1–240 минут
```

Пока срок не истёк, тот же confirm-навык в этом чате выполняется без карточки; после
истечения (или отзыва правила через `DELETE /api/v1/conversations/{id}/permissions`)
снова спрашивает. `critical`-навыки по-прежнему всегда запрещены, правило их не
расширяет; отказ в карточке правило не создаёт; повторный resolve не дублирует запись.
Кнопка показывает подсказку с числом минут; значение по умолчанию в UI — 30 минут
(константа синхронизирована с дефолтом backend). Для продакшена на VPS менять TTL
можно через `.env` (compose прокидывает переменную в `backend`).

## 6. Обновление

С ноутбука (упаковывает код, заливает и пересобирает):

```powershell
.\scripts\deploy.ps1
```

Перед распаковкой скрипт очищает на сервере `frontend/src`, `frontend/public`,
`backend/app`, `backend/alembic` и `backend/tests`: иначе удалённые в репозитории файлы
остаются в каталоге и попадают в образ (например, старый компонент ломал сборку web).

### 6.1. Сборка на домашнем ПК (рекомендуется)

Сервер на 2 vCPU не должен собирать образы: `npm ci`/`vite`/`pip` дают пики CPU и
памяти. Тяжёлая сборка — на домашнем ПК, сервер только загружает готовые образы.

Требуется Docker Desktop на ПК. После установки:

```powershell
.\scripts\build_images.ps1
```

Скрипт собирает `synchro-backend` и `synchro-web` локально, сохраняет их в архив, копирует
на сервер, делает `docker load`, `docker compose up -d` и проверяет `/health`. Кэш сборки
остаётся на ПК, сервер не нагружается.

Если менялись `docker-compose.yml`, `.env`, миграции или статические файлы вне образов,
сначала обновите их на сервере (или используйте `deploy.ps1`).

Вручную на сервере (запасной путь, может давать пики):

```bash
cd /opt/synchro
# скопировать новый код
docker compose build
docker compose up -d
docker compose ps
```

Откат: вернуть предыдущую версию кода и выполнить `docker compose up -d --build`.
Миграции вниз не откатываются автоматически — сначала проверяем совместимость.

Контейнер `web` хранит хэшированные ассеты прошлых сборок в томе `web_assets` до
30 дней. Это нужно, чтобы вкладка или PWA со старым `index.html` не получала чёрный
экран из-за удалённых файлов; старые ассеты удаляются автоматически по возрасту.

`cloudflared` работает в режиме `network_mode: host` и обращается к
`http://127.0.0.1:8080`, а не к имени `web`. Так обновление контейнеров не ломает
туннель из-за сбоя Docker DNS. При перезапуске quick tunnel публичный адрес меняется;
для постоянного адреса нужен именованный туннель и домен.

Миграция `0003` при обновлении сбрасывает `summary_through_sequence` у старых диалогов:
это страховка от прежнего алгоритма, который мог скрыть несжатые сообщения. Сами
резюме не удаляются; при следующем длинном диалоге они пересоберутся.

Миграция `0004` добавляет `users.locale` со значением `ru` для существующих аккаунтов.
После входа язык можно сменить; выбор сохранится в профиле.

## 7. Резервные копии

```bash
cd /opt/synchro
sh scripts/backup_db.sh
```

Ежедневный запуск через cron:

```cron
15 3 * * * /bin/sh /opt/synchro/scripts/backup_db.sh >> /var/log/synchro-backup.log 2>&1
```

Хранится 14 дней. Копии нужно периодически забирать с сервера — иначе при потере VDS
они пропадут вместе с ним.

## 8. Логи и диагностика

```bash
cd /opt/synchro
docker compose ps
docker compose logs --tail 100 backend
docker compose logs --tail 100 web
docker compose logs --tail 100 db
docker stats --no-stream
```

Проверки:

```bash
curl -s http://127.0.0.1:8080/health
curl -s http://127.0.0.1:8080/api/v1/health/db
```

### 8.1. Бэкфилл индекса документов (RAG 5.3)

После обновления до 1.88.0 существующие файлы можно проиндексировать для поиска:

```bash
cd /opt/synchro
docker compose exec -T backend python -m app.reindex_documents --limit 100
```

Команда обходит файлы всех пользователей: `pending`/`failed` извлекает и индексирует,
`ready` переиндексирует, `unsupported`/неизвлекаемые пропускает. Повторный запуск безопасен
(фрагменты заменяются без дублей), `--limit` ограничивает число обработанных файлов за
проход; счётчики (`scanned`, `skipped`, `processed`, `extracted`, `reindexed`, `failed`,
`chunks`) печатаются в вывод и лог.

### 8.2. Бэкфилл эмбеддингов (RAG 5.4b)

После настройки `SYNCHRO_EMBEDDINGS_*` (раздел 5) векторы фрагментов считаются командой:

```bash
cd /opt/synchro
docker compose exec -T backend python -m app.embed_documents --limit 500
```

Команда берёт фрагменты без вектора или с другой моделью, считает батчами и печатает
`found=... embedded=... failed=... batches=...`; повторный запуск идемпотентен, при смене
`SYNCHRO_EMBEDDINGS_MODEL` векторы пересчитываются. Если эмбеддинги не настроены, команда
сообщает об этом и завершается успешно. Новые и изменённые фрагменты (`auto_extract`,
`edit_file`, `sandbox_export`) получают векторы автоматически в фоне, когда
`SYNCHRO_EMBEDDINGS_MODEL` задан; CLI остаётся для первичного и массового бэкфилла. Векторы
хранятся в JSON-колонке (SQLite/PostgreSQL); pgvector-индекс — отдельная оптимизация позже.

## 9. Секреты и доступ

- `.env` не коммитить и не пересылать в чат.
- `SYNCHRO_AI_API_KEY` — ключ провайдера моделей; хранится только в `.env` на сервере.
  При компрометации отозвать ключ в кабинете провайдера и заменить в `.env`.
- `SYNCHRO_SECRETS_KEY` — мастер-ключ для API-ключей, сохранённых в профилях
  провайдеров. Сгенерировать один раз:
  `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
  Хранить в `.env` и в резервной копии отдельно от дампа БД. Потеря или смена ключа делает
  сохранённые ключи нерасшифровываемыми — их придётся ввести заново. Не менять без
  необходимости.
- Смена `SYNCHRO_JWT_SECRET` разлогинивает все устройства.
- Смена `POSTGRES_PASSWORD` требует согласованного обновления `.env` и перезапуска БД.
- SSH: только ключ, вход по паролю отключён. Приватный ключ — у владельца.
- Пароль root, показанный в переписке, уже сменён. Новый хранится вне репозитория, у
  владельца; в чат и git его не публиковать.

### 9.1. Настольный агент (Шаг 3)

Агент — отдельный Rust-бинарник на домашнем ПК (Windows/Linux), без Python. Он подключается
к серверу по исходящему WebSocket и выполняет только разрешённые команды.

1. В интерфейсе: Настройки → «Устройства и задачи» → «Добавить устройство». Ключ
   (`sk_sync_…`) показывается один раз — сохраните его.
2. Запуск (пример):

```powershell
synchro-agent.exe `
  --server wss://synchroai.ru/api/v1/agent/ws `
  --device-key "sk_sync_..." `
  --name "home-pc" `
  --root "D:\synchro-work" `
  --allow-command git --allow-command python --allow-command npm
```

```bash
./synchro-agent \
  --server wss://synchroai.ru/api/v1/agent/ws \
  --device-key "sk_sync_..." \
  --name "home-pc" \
  --root "$HOME/synchro-work" \
  --allow-command git --allow-command python3 --allow-command npm
```

- Команды — только из `--allow-command`; запуск без shell, `cwd` внутри `--root`.
- Окружение очищается (остаются `PATH`, `HOME`/`USERPROFILE`, `LANG`); вывод обрезается,
  есть таймаут и отмена.
- Статус пишется в файл (`agent-status.json`), «стоп-кран» — файл `agent-stop.flag`
  (пути можно задать `--status-file`/`--stop-file`; по умолчанию `%LOCALAPPDATA%\Synchro`
  или `$XDG_RUNTIME_DIR/synchro`).
- Отозвать устройство можно в настройках — активные соединения потеряют доступ.

## 10. Ограничения сервера

2 vCPU, 1.9 ГБ RAM, 2 ГБ swap. Тяжёлые сборки и локальные модели на сервере не
запускать — для этого есть домашний ПК (Шаг 3). Сборка образов — `scripts/build_images.ps1`
на ПК (раздел 6.1). Следить за `docker stats` и `free -h`; при нехватке памяти уменьшать
лимиты или выносить сервисы.

## 11. Порядок действий при сбое

1. `docker compose ps` — кто не работает.
2. `docker compose logs --tail 200 <service>` — причина.
3. Проверить свободное место: `df -h`, память: `free -h`.
4. Перезапустить один сервис: `docker compose restart backend`.
5. Если БД повреждена — остановить `backend`/`web`, восстановить дамп, затем поднять.
6. Не удалять volume `synchro_db_data` без резервной копии.
