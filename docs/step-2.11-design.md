# Шаг 2.11 — диагностика сервера и сбор логов

> Статус: контракт заморожен 2026-11-07. Идёт после 2.7.3, до моделей по ролям.

## 1. Цель

Владелец с первых дней выдачи клиентам видит состояние сервера, нагрузку, контейнеры,
размер БД и последние логи — без SSH. Всё только для `is_owner`.

## 2. Что входит

- Снимок состояния сервера раз в минуту: load average, память, swap, диск, uptime.
- `docker stats` по контейнерам: CPU, память, состояние.
- Версия приложения, миграция Alembic, размер БД, число пользователей/чатов/сообщений.
- Последние логи `backend`, `web`, `caddy` с маскированием секретов.
- Экран `/admin/diagnostics` и выгрузка ZIP с диагностическим пакетом.

## 3. Чего не делаем

- Не даём доступ к Docker socket из backend-контейнера.
- Не выполняем произвольные команды и не читаем произвольные файлы.
- Не отдаём секреты, токены и персональные данные в логах.
- Не строим алерты и внешний мониторинг (Prometheus/Grafana) — позже при необходимости.

## 4. Сбор данных

Скрипт `scripts/diagnostics_snapshot.sh` запускается cron раз в минуту:

```
/opt/synchro/diagnostics/
  stats.json                 # снимок метрик
  logs/backend.log           # последние N строк, redacted
  logs/web.log
  logs/caddy.log
  logs/previous/             # ротация 7 дней
```

Скрипт пишет только чтением (`free`, `df`, `uptime`, `docker stats --no-stream`,
`docker compose logs --tail`), ничего не меняет. Секреты маскируются до записи.

`stats.json`:
```ts
type DiagnosticsSnapshot = {
  collected_at: string;
  stale: boolean;              // снимок старше 2 минут
  host: { uptime_seconds: number; load: [number, number, number]; memory: {...}; disk: {...} };
  containers: Array<{ name: string; cpu_percent: number; memory: string; state: string }>;
  app: { version: string; migration: string; provider: string };
  db: { size_bytes: number; users: number; conversations: number; messages: number };
};
```

## 5. API

| Method | Path | Query | Response |
|---|---|---|---|
| GET | `/admin/diagnostics` | — | `DiagnosticsSnapshot` |
| GET | `/admin/diagnostics/logs/{service}` | `lines=200` | `{service, text}` |
| GET | `/admin/diagnostics/bundle` | — | ZIP |

- Только `is_owner`; остальным `403`.
- `service` — `backend|web|caddy`; иначе `404`.
- `lines` 10..1000; иначе `422`.
- ZIP содержит `stats.json`, `logs/*.log`, `manifest.json`; без секретов.
- Backend читает `SYNCHRO_DIAGNOSTICS_DIR` (в Docker — `/data/diagnostics:ro`).

## 6. Безопасность

- Docker socket в backend не монтируется.
- Каталог диагностики монтируется read-only; путь фиксирован, без пользовательского ввода.
- Логи маскируются: `password`, `token`, `secret`, `api_key`, `authorization`, `Bearer`,
  `SYNCHRO_*KEY*`, длинные hex/base64.
- Отдаются только последние строки; полные логи — в ZIP с теми же масками.
- Доступ и скачивание логируются.

## 7. Фронтенд

- `/admin/diagnostics`, пункт «Диагностика» в меню владельца.
- Карточки: load, память, swap, диск, uptime.
- Таблица контейнеров: CPU, память, состояние.
- Блок приложения: версия, миграция, провайдер, размер БД, счётчики.
- Логи: вкладки backend/web/caddy, моноширинный текст, обновление.
- Кнопка «Скачать пакет», пометка «снимок устарел», если `stale`.
- Мобильная вёрстка, `aria`, i18n RU/EN.

## 8. Тесты

- owner видит, обычный 403; невалидный service 404; lines вне диапазона 422.
- `stale` при старом снимке; отсутствующий каталог — понятная ошибка.
- Редакция секретов в логах и ZIP; в пакете нет `SYNCHRO_*SECRET*`/токенов.
- ZIP содержит manifest и логи; путь не выходит за каталог.
- Фронтенд: форматирование метрик, stale, вкладки логов.

## 9. Критерии приёмки

- Владелец открывает диагностику и видит состояние сервера, контейнеры, БД и логи.
- Обычный пользователь получает 403 и не видит пункт меню.
- Секреты в логах и пакете отсутствуют.
- Снимок обновляется раз в минуту; при устаревании это видно.
- Проверки зелёные, ревью и безопасность пройдены.

## 10. История метрик и графики

Host-скрипт дополнительно дописывает `history.jsonl`: одна строка в минуту с компактным
сэмплом. Хранится 7 дней, старые строки обрезаются.

```ts
type DiagnosticsSample = {
  t: string;
  load1: number;
  load5: number;
  load15: number;
  cpu_count: number;
  memory_percent: number;
  swap_percent: number;
  disk_percent: number;
  container_cpu_max: number;
};

type DiagnosticsPeaks = {
  load1: number;
  load5: number;
  load15: number;
  memory_percent: number;
  disk_percent: number;
  container_cpu_max: number;
};

type DiagnosticsHistory = {
  hours: number;
  points: number;
  samples: DiagnosticsSample[];
  peaks: DiagnosticsPeaks;
};
```

`GET /admin/diagnostics/history?hours=24&points=240` (owner-only):
- `hours` 1..168, `points` 10..1000, иначе `422`.
- Пики считаются по сырым сэмплам периода, затем ряд прореживается до `points`
  (максимум по бакету, чтобы не терять всплески).
- Пустая история — пустые `samples`, нулевые пики.

Фронтенд:
- переключатель периода 1 ч / 6 ч / 24 ч / 7 дней;
- графики: load 1/5/15, память и swap, диск, максимальный CPU контейнера;
- на карточке — текущее значение и пик за период;
- SVG без новых библиотек, мобильная вёрстка, `aria`;
- автообновление вместе со страницей (30 с) без наложения запросов.

