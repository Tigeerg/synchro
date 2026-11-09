# Шаг 3 — настольный агент и клиент (Rust, без Python)

> Статус: рамки зафиксированы 2026-11-07. Сервер (FastAPI) не переписываем — отдельный
> анализ в `docs/analysis/python-to-rust-go.md`. Настольная часть — только Rust.

## 1. Рамки

- Платформы: Windows и Linux (одна кодовая база Rust).
- Без Python в настольном приложении (ни агент, ни UI).
- Язык: **Rust**. C — только через FFI там, где нет зрелой Rust-библиотеки.
- UI: **чистый нативный** (без WebView). Стартовый инструмент — **Slint** (Rust,
  нативные виджеты, Windows/Linux). Альтернатива на будущее — egui/iced.
- Сервер остаётся Python/FastAPI; агент общается с ним по исходящему WebSocket.

## 2. Компоненты

1. **Агент-демон** (`synchro-agent`): фоновый Rust-процесс.
   - исходящий WebSocket к серверу (`tokio` + `tokio-tungstenite`), переподключение,
     очередь недоставленных результатов;
   - исполнение разрешённых задач: shell/сборка/файлы — в изолированной рабочей папке;
   - read-only по умолчанию; запись/исполнение — только после явного подтверждения;
   - «стоп-кран» — немедленная остановка всех задач;
   - allowlist путей и команд, лимиты времени/памяти;
   - автозапуск: Windows — служба/Планировщик, Linux — systemd user unit;
   - логи без секретов, локальный конфиг.
2. **Клиент-окно** (`synchro-desktop`): нативный UI (Slint).
   - старт малый: статус подключения, вход (токен/устройство), список задач, «стоп-кран»;
   - позже: чат, вложения, настройки (переиспользовать контракт API сервера).
3. **MCP-сервер** (`synchro-mcp`): Rust, JSON-RPC 2.0 (stdio/TCP).
   - выставляет безопасные скилы как MCP-инструменты; на первом этапе read-only;
   - write-операции — только через прослойку подтверждений агента.
4. **LSP-клиент**: Rust, запускает языковые серверы подпроцессами (pyright/clangd/
   rust-analyzer), JSON-RPC; навигация/диагностика для роли «Кодер». Python не нужен.

## 3. Протокол агент ↔ сервер

- Транспорт: WebSocket (исходящий, NAT не мешает), JSON-сообщения.
- Аутентификация устройства: ключ устройства (сервер уже умеет создавать/отзывать).
- Сообщения: `hello`, `task`, `task_ack`, `task_log`, `task_result`, `cancel`, `ping`.
- Очередь на клиенте: недоставленные результаты повторяются после переподключения.
- Версионирование протокола, обратная совместимость через `protocol_version`.

### 3.1. Точный протокол (заморожен 2026-11-08)

Эндпоинт: `GET /api/v1/agent/ws` (WebSocket). Аутентификация — первым сообщением
`hello` с ключом устройства; сервер проверяет ключ и привязывает соединение к устройству.

Клиент → сервер:
```json
{"type":"hello","protocol_version":1,"device_key":"sk_agent_...","name":"desktop"}
{"type":"pong","ts":1700000000000}
{"type":"task_ack","id":"<task_id>","status":"accepted"}
{"type":"task_log","id":"<task_id>","stream":"stdout","text":"...","seq":1}
{"type":"task_result","id":"<task_id>","status":"ok"|"failed"|"cancelled","exit_code":0,"output":"...","error":null}
```

Сервер → клиент:
```json
{"type":"hello_ok","protocol_version":1,"device_id":"<uuid>"}
{"type":"ping","ts":1700000000000}
{"type":"task","id":"<uuid>","kind":"run","argv":["git","status"],"cwd":"sub/dir","timeout_seconds":60}
{"type":"cancel","id":"<uuid>"}
```

Правила:
- `kind` пока только `run`; `argv` обязателен (без shell-строки — без инъекций).
- `cwd` — относительный путь внутри корня агента; выход за корень запрещён.
- Агент исполняет только команды из allowlist (`--allow-command`), иначе `task_result`
  со `status=failed` и `error="command not allowed"`.
- Лимиты: таймаут (по умолчанию 60 с, максимум 600), обрезка вывода (100 КБ), без
  наследования секретов окружения (только `PATH`, `HOME`/`USERPROFILE`, `LANG`).
- Read-only по умолчанию: сервер не ставит write-задачи, пока не появится подтверждение
  в UI (следующий этап).
- Задачи хранятся на сервере в `agent_tasks` (status, device_id, argv, cwd, output,
  timestamps); результат пишется при `task_result`.

### 3.2. Данные сервера

```sql
create table agent_devices (
  id uuid primary key, user_id uuid not null references users(id) on delete cascade,
  name varchar(120) not null, key_hash varchar(64) not null,
  created_at timestamptz not null, last_seen_at timestamptz
);
create table agent_tasks (
  id uuid primary key, user_id uuid not null references users(id) on delete cascade,
  device_id uuid not null references agent_devices(id) on delete cascade,
  kind varchar(32) not null default 'run', argv json not null, cwd varchar(500),
  timeout_seconds integer not null default 60,
  status varchar(16) not null default 'queued',
  exit_code integer, output text, error text,
  created_at timestamptz not null, updated_at timestamptz not null
);
```


## 4. Безопасность (обязательно)

- read-only по умолчанию; write/critical — подтверждение пользователя (окно/трей).
- Изоляция рабочей директории; запрет выхода за её пределы (canonicalize + проверка).
- Allowlist команд и путей; лимиты времени/памяти/вывода.
- Никаких секретов в логах; ключи — в ОС-хранилище (Windows Credential Manager /
  Linux Secret Service / keyring).
- Подписанные обновления и проверка хэшей.
- TLS-пиннинг/строгий TLS к серверу.

## 5. Этапы

- **Э0 — каркас**: Rust workspace (`agent/`, `desktop/`, `mcp/`), CI (fmt/clippy/test/
  build), конфиг, логирование, ключ устройства, исходящий WebSocket `hello/ping`.
- **Э1 — UI минимум (Slint)**: окно статуса/подключения, подтверждения операций,
  «стоп-кран».
- **Э2 — задачи**: shell/сборка в изолированной папке, `task_log`/`task_result`,
  очередь и переподключение.
- **Э3 — MCP** (read-only скилы) и **LSP-клиент**.
- **Э4 — расширение**: файлы/синхронизация, офисные приложения, автозапуск, трей.

## 6. Критерии приёмки Э0–Э1

- Агент собирается на Windows и Linux, подключается к серверу по WebSocket, шлёт/принимает
  `ping/hello`, переживает обрыв.
- Нативное окно (Slint) показывает статус и умеет «стоп-кран».
- Проверки: `cargo fmt --check`, `cargo clippy`, `cargo test`, сборка релиза.

## 6.1. Статус реализации

- Э0 — готово: `synchro-agent` (WebSocket hello/ping/переподключение, приём задач, стоп-кран),
  `synchro-mcp` (stdio JSON-RPC).
- MCP-инструменты — готово: `sys_info`, `fs_list`, `fs_read` (read-only, изоляция корня
  `SYNCHRO_MCP_ROOT`, лимит чтения, защита от выхода за папку).
- Э1 — готово: нативное окно Slint (`synchro-desktop`) со статусом и «стоп-краном».
- LSP-транспорт — готово: `synchro-lsp` (framing Content-Length, инкрементальный декодер,
  запуск языкового сервера, запросы/уведомления, тесты).
- Связка окно ↔ демон (IPC) — готово: новый крейт `synchro-ipc` (локальный TCP на
  127.0.0.1 + случайный порт + одноразовый токен в control-файле); окно показывает живой
  статус подключения, id устройства и активные задачи.
- «Стоп-кран» из окна — готово: кнопка шлёт `stop_all` демону по IPC (с фолбэком на
  файл-флаг), демон останавливает задачи и сообщает серверу `task_result status=cancelled`.
- Автозапуск демона — готово: Windows — HKCU `Run` (без админа), Linux — systemd user unit.
- Вход в настольный клиент — готово: экран входа email/пароль (как в вебе), авто-провижн
  устройства, secure-хранение сессии (refresh-токен: keyring + файл 0600), список устройств
  с кнопкой «Отключить» (revoke), авто-обновление токена через refresh. Агент читает
  `agent-config.json` и запускается без ручного `--device-key`. Вход через Яндекс (OAuth) —
  следующий шаг (нужен браузерный callback/PKCE).
- Осталось: вход через Яндекс, системный трей (отдельная задача, feature-флаг `tray`),
  исполнение задач с подтверждениями записи (Э2), подключение реальных языковых серверов.

## 7. Зависимости (ориентир)

Rust crates: `tokio`, `tokio-tungstenite`, `serde`/`serde_json`, `tracing`, `clap`,
`keyring`, `slint`, `rmcp` (или свой JSON-RPC), `lsp-types`/`lsp-server`, `notify`,
`directories`, `anyhow`/`thiserror`.

## 8. Чего не делаем сейчас

- Не переписываем сервер.
- Не делаем Electron/WebView-клиент.
- Не реализуем синхронизацию файлов и офисную автоматизацию в первой итерации.
