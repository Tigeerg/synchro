# Шаг 1.1 — вход через внешние провайдеры (Яндекс, Mail.ru, Google)

> Статус: контракт заморожен 2026-11-07. Первым подключается Яндекс ID; Mail.ru и Google —
> по той же схеме после получения Client ID/Secret.

## 1. Цель

Владелец может привязать внешний аккаунт и входить через него. Второй владелец не
создаётся: внешний аккаунт либо уже привязан, либо привязывается к текущему пользователю.
Вход по паролю остаётся запасным способом.

## 2. Что входит

- Таблица `user_oauth_accounts` и миграция `0012_user_oauth_accounts`.
- OAuth 2.0 Authorization Code + PKCE, `state` и `nonce`.
- Провайдеры: `yandex`, `mailru`, `google`; включаются наличием Client ID/Secret.
- Привязка, отвязка, список привязок, вход через привязанный аккаунт.
- Кнопки входа на странице логина и блок «Привязки» в настройках.

## 3. Чего не делаем

- Не создаём нового владельца через OAuth.
- Не регистрируем клиентов через OAuth: это Шаг 2.10.
- Не храним пароли и access/refresh токены провайдеров после получения профиля.
- Не добавляем другие провайдеры без отдельного решения.

## 4. Данные

```sql
create table user_oauth_accounts (
  id uuid primary key,
  user_id uuid not null references users(id) on delete cascade,
  provider varchar(32) not null,
  provider_user_id varchar(255) not null,
  email varchar(320),
  display_name varchar(255),
  created_at timestamptz not null,
  updated_at timestamptz not null
);
create unique index ux_user_oauth_provider_user on user_oauth_accounts(provider, provider_user_id);
create index ix_user_oauth_user on user_oauth_accounts(user_id);
```

## 5. Конфигурация

```
SYNCHRO_PUBLIC_BASE_URL=https://synchroai.ru
SYNCHRO_OAUTH_YANDEX_CLIENT_ID=...
SYNCHRO_OAUTH_YANDEX_CLIENT_SECRET=...
SYNCHRO_OAUTH_MAILRU_CLIENT_ID=...
SYNCHRO_OAUTH_MAILRU_CLIENT_SECRET=...
SYNCHRO_OAUTH_GOOGLE_CLIENT_ID=...
SYNCHRO_OAUTH_GOOGLE_CLIENT_SECRET=...
```

Провайдер включён, если заданы Client ID и Secret. Redirect URI:
`${PUBLIC_BASE_URL}/api/v1/auth/oauth/{provider}/callback`.

## 6. API

| Method | Path | Body / auth | Response |
|---|---|---|---|
| GET | `/auth/oauth/providers` | — | `{items: [{provider, enabled}]}` |
| GET | `/auth/oauth/{provider}/start?mode=login\|link` | link — с токеном | `{url: string}` |
| GET | `/auth/oauth/{provider}/callback?code=&state=` | — | `302` на фронтенд |
| GET | `/auth/oauth/links` | с токеном | `{items: OAuthLink[]}` |
| DELETE | `/auth/oauth/{provider}` | с токеном | `204` |

`OAuthLink` = `{provider, email, display_name, created_at}`.

**Как работает start.** `GET /start` возвращает `{url}` со ссылкой на провайдера. Для
`mode=login` запрос публичный, для `mode=link` — с токеном. Фронтенд получает URL и
переходит по нему; так привязка не зависит от заголовка Authorization в редиректе.

Редиректы после callback:
- вход: `${FRONTEND}/login#oauth=ok&access=<jwt>&refresh=<jwt>`;
- нет привязки: `${FRONTEND}/login#oauth=not_linked`;
- ошибка: `${FRONTEND}/login#oauth=error&reason=<code>`;
- привязка: `${FRONTEND}/settings#oauth=linked`;
- отвязка/ошибка привязки: `${FRONTEND}/settings#oauth=error&reason=<code>`.

Никаких секретов в query; токены только во фрагменте.

## 7. Провайдеры

**Яндекс ID**
- authorize: `https://oauth.yandex.ru/authorize`
- token: `https://oauth.yandex.ru/token` (POST form)
- userinfo: `https://login.yandex.ru/info?format=json`
- scope: `login:email login:info`
- поля: `id`, `default_email`, `real_name`/`display_name`, `login`.

**Mail.ru ID**
- authorize: `https://oauth.mail.ru/login`
- token: `https://oauth.mail.ru/token`
- userinfo: `https://oauth.mail.ru/userinfo`
- scope: `userinfo`
- поля: `id`, `email`, `name`/`nickname`.

**Google**
- authorize: `https://accounts.google.com/o/oauth2/v2/auth`
- token: `https://oauth2.googleapis.com/token`
- userinfo: `https://openidconnect.googleapis.com/v1/userinfo`
- scope: `openid email profile`
- поля: `sub`, `email`, `name`.

## 8. Безопасность

- `state` — подписанный JWT: провайдер, режим, `user_id` (для link), `nonce`,
  `code_verifier`, срок 10 минут.
- PKCE S256; redirect URI сверяется с конфигом.
- Callback без валидного state отклоняется.
- Привязка чужого provider_user_id к другому пользователю — `409`, не перезапись.
- Вход без привязки не создаёт пользователя.
- Client Secret и токены не логируются и не возвращаются.
- Ошибки провайдера приводятся к стабильным кодам.

## 9. Фронтенд

- Логин: кнопки включённых провайдеров, переход на `/api/v1/auth/oauth/{p}/start?mode=login`.
- Обработка фрагмента `#oauth=...`: сохранить токены, обновить профиль, показать ошибку.
- Настройки → «Привязки»: список, «Подключить», «Отключить».
- Ошибки — понятным текстом, без стектрейсов.
- Все строки — из i18n RU/EN.

## 10. Тесты

- state/PKCE: валидный, просроченный, подменённый.
- callback: вход по привязке, вход без привязки (без создания пользователя), link, конфликт
  привязки, отвязка.
- провайдер выключен; чужие/битые токены провайдера; ошибки HTTP.
- фейковый HTTP-провайдер, без реальной сети.
- фронтенд: разбор фрагмента, изоляция, отображение привязок.

## 11. Критерии приёмки

- Владелец входит через Яндекс на ПК и телефоне.
- Вход по паролю продолжает работать.
- Непривязанный внешний аккаунт не создаёт второго владельца.
- Привязку можно посмотреть и отвязать.
- Секреты не попадают во фронтенд и логи; проверки зелёные.
