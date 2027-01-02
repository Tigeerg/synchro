# Synchro — веб-клиент и PWA

Фронтенд единого хаба диалогов Synchro. React 18, TypeScript (strict), Vite 5,
Tailwind CSS, PWA через `vite-plugin-pwa`. Контракт API — `docs/03-architecture/api-contract.md`
(заморожен); типы продублированы в `src/api/types.ts`.

## Быстрый старт

Требуется Node.js 20+ и npm. На Windows `npm.ps1` может блокироваться политикой
выполнения — вызывайте `npm.cmd` явно.

```powershell
cd frontend
& "C:\Program Files\nodejs\npm.cmd" install
& "C:\Program Files\nodejs\npm.cmd" run dev
```

Откройте `http://localhost:5173`. Vite проксирует `/api` на
`http://127.0.0.1:8000`, поэтому бэкенд должен быть запущен локально.

### Переменные окружения

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `VITE_API_URL` | `/api/v1` | Базовый путь API. В production должен быть same-origin: CSP `connect-src` разрешает только `'self'` и два поисковых MCP-origin (`mcp.exa.ai`, `search.parallel.ai`) для клиентского фолбэка поиска. |

Скопируйте `.env.example` в `.env.local` только если нужен другой адрес API.
Секретов во фронтенде нет: в бандл попадают только публичные настройки.

### Команды

```powershell
npm.cmd run dev        # dev-сервер Vite
npm.cmd run typecheck  # tsc --noEmit, strict, без any
npm.cmd run build      # typecheck + production build в dist/
npm.cmd run preview    # локальный просмотр dist/
npm.cmd run icons      # перегенерировать PNG-иконки PWA
npm.cmd run test       # vitest (тесты чистой логики)
```

## Docker / production

```bash
cd frontend
docker build -t synchro-web .
docker run --rm -p 8080:80 --network synchro_default synchro-web
```

`Dockerfile` — два этапа: `node:22-alpine` (`npm ci` + `npm run build`) и
`nginx:1.27-alpine` со статикой в `/usr/share/nginx/html`. `nginx.conf`:

* SPA fallback `try_files $uri $uri/ /index.html`;
* прокси `/api/` и `/health` на `http://backend:8000` c HTTP/1.1 и выключенной
  буферизацией (`text/event-stream` не должен залипать);
* долгий кэш для `/assets/`, `no-cache` для `index.html`, `sw.js`, `registerSW.js`,
  `manifest.webmanifest`;
* заголовки безопасности и CSP: скрипты только свои, стили свои + inline
  (динамические цвета тегов), изображения свои и `data:`.

В `docker compose` сервис фронтенда должен находиться в одной сети с `backend`,
чтобы имя `backend` резолвилось.

## Что реализовано

* Вход и регистрация первого владельца, понятные локализованные ошибки, состояния загрузки.
* Хранение access/refresh токенов в `localStorage`; Bearer-заголовок; один
  автоматический refresh при `401` и повтор запроса; выход через `/auth/logout`.
* Адаптивная оболочка: боковая панель на десктопе и drawer на телефоне, безопасные
  зоны, `100dvh`.
* Список чатов: поиск с debounce (заголовки и текст сообщений через `q`), фильтры
  «Закреплённые»/«Архив», фильтр по тегу, индикаторы закрепления и архива.
* Чат: редактируемый заголовок, выбор модели из `/models`, закрепление, архив,
  удаление с подтверждением, теги, резюме с просмотром/редактированием/сохранением.
* Сообщения: markdown (GFM), стили ролей, автопрокрутка с кнопкой «вниз», пустое
  состояние с подсказками.
* Композер: `Enter` — отправить, `Shift+Enter` — новая строка, блокировка во время
  стриминга, кнопка «Стоп» через `AbortController`.
* Стриминг `fetch` + `ReadableStream`, разбор SSE `meta`/`delta`/`done`/`error`;
  индикатор набора; после `done` обновляются сообщения, метаданные чата и список.
* Настройки: расход `/usage/summary`, ключи устройств (создание, показ ключа один
  раз, копирование, отзыв), версия приложения.
* PWA: manifest, иконки 192/512/maskable/Apple, service worker, офлайн-оболочка,
  баннер отсутствия сети. API-запросы **не** кэшируются (`NetworkOnly`), чтобы
  приватные данные не оставались в кэше.
* Язык интерфейса RU/EN: i18next, каталоги в `src/i18n/locales`, переключатель RU/EN в
  шапке сайдбара, настройках, меню пользователя и на экране входа, автоопределение,
  `localStorage`, locale-aware даты/числа/валюта. Выбор синхронизируется через профиль
  (`PATCH /auth/me/preferences`).

## Структура

```
src/api/          типы контракта, HTTP-клиент, SSE-парсер
src/auth/         контекст авторизации, токены, guard-компоненты
src/hooks/        загрузка данных, debounce, автоскролл, стриминг
src/i18n/         каталоги RU/EN, определение и хранение языка, провайдер
src/workspace/    общее состояние чатов/тегов/моделей
src/components/   ui, layout, chat, settings, auth
src/pages/        login, register, welcome, chat, settings
```

Компоненты держим до ~200 строк; сеть — в `src/api`, состояние — в хуках,
разметка — в компонентах.

## Ограничения Stage 1

* `/auth/refresh` возвращает плоский `Tokens` — так зафиксировано в контракте.
* Поиск в сайдбаре использует `GET /conversations?q=`, а не `GET /search`
  (сниппеты не показываются). Эндпоинт `/search` в клиенте не задействован.
* Нет загрузки файлов, голоса, push-уведомлений и управления тегами (создание и
  назначение есть, удаление тега — нет).
* Токены в `localStorage` — решение Stage 1 по требованию; для ужесточения
  безопасности позже стоит перейти на httpOnly-cookie.
* Версия приложения берётся из `frontend/package.json` (0.9.0) и показывается в
  настройках.
* PWA-манифест пока статический на русском; его локализация — следующий шаг.
