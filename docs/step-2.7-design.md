# Шаг 2.7.1 — файлы проекта и проводник

> Статус: контракт заморожен 2026-11-07. Реализуется первым куском Шага 2.7.
> 2.7.2 (правила, режимы `files/code/rules`, расходы, сжатие сессии) — следующим заходом.

## 1. Цель

У проекта появляется хранилище файлов: загрузить документ, увидеть список, скачать и
удалить. Файлы принадлежат проекту и пользователю; сервер их не исполняет.

## 2. Что входит

- Таблица `workspace_files` и миграция `0011_workspace_files`.
- Загрузка, список, скачивание и удаление файлов проекта.
- Квоты: 25 МБ на файл, 200 МБ и 200 файлов на проект.
- Проводник на странице проекта: список, папки (логический путь), загрузка, скачивание,
  удаление, индикатор занятого места.
- Изоляция по пользователю и проекту, защита от path traversal.

## 3. Чего не делаем в 2.7.1

- Редактор правил и режимы `files/code/rules`.
- Расходы по проекту и сжатие сессии (это 2.7.2).
- Песочница исполнения кода и синхронизация с домашним ПК.
- Совместная работа и версии файлов.
- Предпросмотр HTML/SVG внутри страницы (только скачивание).

## 4. Данные

```sql
create table workspace_files (
  id uuid primary key,
  user_id uuid not null references users(id) on delete cascade,
  project_id uuid not null references projects(id) on delete cascade,
  path varchar(500) not null,          -- логический путь: docs/report.pdf
  name varchar(255) not null,
  mime varchar(128) not null,
  size_bytes integer not null,
  sha256 varchar(64) not null,
  storage_key varchar(255) not null,   -- внутренний путь на диске
  created_at timestamptz not null,
  updated_at timestamptz not null
);
create unique index ux_workspace_files_project_path on workspace_files(project_id, path);
create index ix_workspace_files_user_project on workspace_files(user_id, project_id);
```

Правила:
- `path` нормализуется: прямые слэши, без ведущего/замыкающего слэша, без `..`, без
  управляющих символов, сегменты не пустые, длина ≤ 500.
- `name` — последний сегмент `path`, ≤ 255.
- Одинаковый `path` в проекте — `409`.
- `storage_key` формируется сервером: `<user_id>/<project_id>/<file_id>`, имя файла
  пользователя на диск не попадает.

## 5. Хранилище

- Каталог: `SYNCHRO_WORKSPACE_DIR` (по умолчанию `./workspace`), в Docker — том
  `workspace_data`, смонтированный в `/data/workspace`.
- Запись атомарная: временный файл → `os.replace`. Чтение/запись — через
  `anyio.to_thread.run_sync`, чтобы не блокировать event loop.
- При удалении проекта каталог проекта удаляется; при удалении файла — его запись на диске.
- Лимиты читаются из `Settings`: `workspace_max_file_bytes`,
  `workspace_max_project_bytes`, `workspace_max_files_per_project`.

## 6. API

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/projects/{project_id}/files` | — | `WorkspaceFileList` |
| POST | `/projects/{project_id}/files` | multipart: `file`, `path?` | `201 WorkspaceFile` |
| GET | `/projects/{project_id}/files/{file_id}` | — | binary, `Content-Disposition: attachment` |
| DELETE | `/projects/{project_id}/files/{file_id}` | — | `204` |

```ts
type WorkspaceFile = {
  id: string;
  path: string;
  name: string;
  mime: string;
  size_bytes: number;
  created_at: string;
  updated_at: string;
};

type WorkspaceFileList = {
  items: WorkspaceFile[];
  total: number;
  used_bytes: number;
  limits: {
    max_file_bytes: number;
    max_project_bytes: number;
    max_files: number;
  };
};
```

- Все методы скоупятся по `user_id`; чужой проект/файл — `404`.
- `path` при загрузке — необязательная папка (например, `docs`). Если не задан, файл
  кладётся в корень. Имя берётся из `UploadFile.filename`, очищается от пути и опасных
  символов.
- Ошибки: `409` — путь занят; `413` — файл или проект превысил лимит; `422` — неверный
  путь/пустой файл.
- Скачивание всегда `attachment`, `X-Content-Type-Options: nosniff`; HTML/SVG не
  отрисовываются в браузере.
- Список сортируется по `path`.

## 7. Конфигурация

```
SYNCHRO_WORKSPACE_DIR=/data/workspace
SYNCHRO_WORKSPACE_MAX_FILE_MB=25
SYNCHRO_WORKSPACE_MAX_PROJECT_MB=200
SYNCHRO_WORKSPACE_MAX_FILES=200
```

Зависимость: `python-multipart` для приёма `multipart/form-data`.

## 8. Интерфейс

На странице проекта — блок «Файлы»:
- кнопка «Загрузить файл», необязательное поле папки;
- список: путь, размер, дата, кнопки «Скачать» и «Удалить»;
- индикатор «занято X из Y»;
- пустое состояние и понятные ошибки;
- мобильная вёрстка, клавиатура, `aria`;
- все строки — из каталогов RU/EN.

## 9. Тесты

- загрузка → список → скачивание → удаление;
- чужой проект/файл → `404`;
- `..`, абсолютный путь, пустой сегмент → `422`;
- дубликат пути → `409`;
- файл больше лимита и проект больше лимита → `413`;
- удаление проекта убирает файлы с диска;
- заголовок скачивания `attachment` и `nosniff`.
- фронтенд: форматирование размера, группировка по папкам, состояние ошибок.

## 10. Критерии приёмки

- В проекте можно загрузить, увидеть, скачать и удалить файл.
- Чужие файлы недоступны.
- Path traversal и переполнение квоты отклоняются.
- Файлы переживают перезапуск контейнера (том).
- Проверки зелёные, ревью и безопасность пройдены.
