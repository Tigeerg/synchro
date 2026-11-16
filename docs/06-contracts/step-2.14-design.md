# Шаг 2.14 — аналитика бета-тестов

> Статус: контракт заморожен 2026-11-07. Первый шаг цикла: аналитика → безопасные
> документы/архивы → модели по ролям → очередь (2.6.7) → ветвление (2.8) → светлая
> тема (2.6.1).

## 1. Цель

Владелец видит, кто из бета-тестеров сколько тратит, на каких проектах, пресетах и моделях.
Экран только для `is_owner`; чужие секреты и содержимое чатов не показываются.

## 2. Что входит

- `UserRead.is_owner` и зависимость `get_owner_user` (403 для остальных).
- `GET /api/v1/admin/analytics?days=30` — сводка за период.
- Страница `/admin/analytics` и ссылка в меню профиля только для владельца.
- Разбивка: пользователи, проекты, пресеты, модели, дни.

## 3. Чего не делаем

- Не читаем содержимое сообщений и файлов: только агрегаты.
- Не строим биллинг и квоты (это 2.10).
- Не классифицируем задачи по смыслу: группируем по проектам, пресетам и моделям.
- Не показываем данные одному клиенту про другого (кроме владельца платформы).

## 4. API

`GET /api/v1/admin/analytics?days=30` (owner-only; `days` 1..365).

```ts
type AnalyticsResponse = {
  period: { days: number; from: string; to: string };
  totals: {
    users: number;
    conversations: number;
    messages: number;
    input_tokens: number;
    output_tokens: number;
    cost_rub: number;
  };
  users: Array<{
    user_id: string;
    email: string;
    display_name: string;
    conversations: number;
    messages: number;
    input_tokens: number;
    output_tokens: number;
    cost_rub: number;
    last_activity: string | null;
  }>;
  projects: Array<{
    project_id: string | null;
    name: string;
    preset_key: string | null;
    conversations: number;
    messages: number;
    input_tokens: number;
    output_tokens: number;
    cost_rub: number;
  }>;
  presets: Array<{
    preset_key: string;
    conversations: number;
    messages: number;
    input_tokens: number;
    output_tokens: number;
    cost_rub: number;
    avg_cost_per_message: number;
  }>;
  models: Array<{
    model: string;
    messages: number;
    input_tokens: number;
    output_tokens: number;
    cost_rub: number;
  }>;
  daily: Array<{ date: string; messages: number; cost_rub: number }>;
};
```

Источники:
- сообщения: `messages` (input/output/cost/model/created_at);
- память: `conversations.summary_*` (учитывается в users/projects/presets/totals);
- проект и пресет: `conversations.project_id`, `COALESCE(conversations.preset_key, projects.preset_key, 'none')`;
- для чатов без проекта — строка с `project_id=null`.

Правила:
- `days` по умолчанию 30, диапазон 1..365; иначе `422`.
- Сортировка строк — по `cost_rub` убыванию, затем по названию.
- `avg_cost_per_message` — стоимость / число сообщений, 0 при нуле.
- Модель `null` показывается как `"unknown"`.
- Память не приписывается отдельной модели: в `models` только сообщения (в контракте
  зафиксировано; при необходимости уточним отдельным шагом).
- Владелец видит только агрегаты, без текста и файлов.

## 5. Бэкенд

- `app/schemas/analytics.py` — модели ответа.
- `app/services/analytics.py` — агрегаты SQLAlchemy: сообщения по пользователю, проекту,
  пресету, модели и дням; отдельно summary-токены по пользователю/проекту/пресету; слияние.
- `app/api/routes/admin.py` — тонкий роут `GET /admin/analytics`, зависимость
  `get_owner_user`.
- `app/api/deps.py` — `get_owner_user` (403).
- `app/schemas/auth.py` — `UserRead.is_owner`.
- Тесты: владелец видит всех; обычный пользователь 403; период/валидация; суммы сходятся
  с `messages`; пустой период; проект/пресет/модель; не утекает текст сообщений.

## 6. Фронтенд

- `api/types.ts`, `api/endpoints.ts` — `adminApi.analytics(days)`.
- `pages/AdminAnalyticsPage.tsx` — период 7/30/90 дней, карточки «расход», «токены»,
  «сообщения», «пользователи»; таблицы по пользователям, пресетам, проектам и моделям;
  простые дневные бары без новой библиотеки.
- `UserMenu` — пункт «Аналитика» только при `user.is_owner`.
- `App` — защищённый маршрут `/admin/analytics`.
- i18n RU/EN, мобильная вёрстка, `aria`, форматирование чисел и рублей.
- Тесты: сортировка/форматирование, видимость пункта только владельцу.

## 7. Критерии приёмки

- Владелец открывает аналитику из профиля и видит расход по тестерам, проектам, пресетам
  и моделям за период.
- Обычный пользователь получает `403` и не видит пункт меню.
- Суммы сходятся с сообщениями и памятью; пустой период даёт нули.
- Текст сообщений и файлы в ответ не попадают.
- Проверки зелёные, ревью и безопасность пройдены.

## 8. Осознанные исключения

- Аналитика по определению агрегирует всех пользователей и доступна только `is_owner`.
  Это исключение из правила «запрос скоупится по `user_id`»; guard `get_owner_user`
  обязателен и не должен обходиться. Исключение записано в `TODO.md`.
- `avg_cost_per_message` считает стоимость (включая память) делённой на число сообщений;
  знаменатель не включает служебные summary-запросы. Правило зафиксировано здесь.
