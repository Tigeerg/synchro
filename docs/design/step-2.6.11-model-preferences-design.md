# Модели по категориям (модель-предпочтения аккаунта)

> Статус: **ЗАМОРОЖЕН 2026-11-12**. Решение владельца: в глобальных настройках
> выбираем модели по задачам; в настройках чата для текста/картинок выбор только из
> ранее выбранного в глобальных настройках. Видео и речь — заглушки под будущее.

## Категории
`text` (чат-модели), `images` (генерация картинок), `videos` (видео, заглушка),
`transcriptions` (распознавание речи, заглушка), `speech` (синтез речи, заглушка).

## Данные
`users.model_preferences` (JSON, default `{}`), форма:
```json
{
  "text":           {"available": ["id", ...], "default": "id" | null},
  "images":         {"available": [...],       "default": "id" | null},
  "videos":         {"available": [...],       "default": null},
  "transcriptions": {"available": [...],       "default": null},
  "speech":         {"available": [...],       "default": null}
}
```

## Каталог по категории
`GET /api/v1/catalog-models?category=<text|images|videos|transcriptions|speech>` (auth):
- Провайдер: явный? нет — берём профиль по умолчанию пользователя (как `/image-models`),
  иначе глобальный.
- AITunnel: перечисляем группу публичного каталога (`chat|images|videos|transcriptions|speech`)
  + `discovered_models` соответствующей категории профиля, дедуп.
- Ответ: `{category, items:[{id, name, category, price_unit|null, price_from|null,
  price_to|null, vision: bool}]}` — сортировка по цене (дешёвые выше, без цены в конце), затем id.
- `vision`: для `text` — `inputs` содержит `image` (из discovered/vision-markup), иначе false.
- Цены: images → `min_price_per_image`; videos → `min/max_price_per_second`;
  transcriptions → `min/max_price_per_minute`; speech → `symbols_cost`; chat → `prompt_cost/completion_cost`.

## Сохранение
`PATCH /auth/profile` принимает `model_preferences` (dict; известные категории; каждая
`{available: list[str] (≤200), default: str|null}`). Возврат в `GET /auth/me`.

## Применение
- **Новые чаты** (`create_conversation`): `model = model_preferences.text.default` (если задан
  и есть в профиле) иначе прежняя логика; `image_model = model_preferences.images.default`
  (или `user.default_image_model`).
- **Настройки чата**:
  - Текст: список = `model_preferences.text.available` (∩ модели провайдера), если непусто;
    иначе модели провайдера. Помечаем модели без зрения (иконка/пометка).
  - Изображения: список = `model_preferences.images.available`, если непусто; иначе каталог
    `/image-models`.
  - Фильтрация выполняется в `ChatSettingsModal` по `user.model_preferences` (без правок
    `ChatPage.tsx`).
- **Видео/речь**: только поля в глобальных настройках (заглушки «скоро»), в чате не используются.

## UI (глобальные настройки)
Раздел «Модели по умолчанию»: строки по категориям (Текст, Изображения, Видео — скоро,
Распознавание речи — скоро, Синтез речи — скоро). Для каждой: выбор доступных (чекбоксы) из
каталога категории с ценами и выбор значения по умолчанию. Кнопки — единый стиль.

## Безопасность
Только owner-scoped профиль/каталог; без новых внешних хостов (публичный каталог AITunnel,
хост фиксирован). Валидация размеров списков.

## Критерии приёмки
- В глобальных настройках виден раздел «Модели по умолчанию» с 5 категориями; списки из
  каталога AITunnel с ценами; сохраняется и возвращается.
- В настройках чата текст/картинка ограничены выбранными в глобальных настройках; модель без
  зрения помечена.
- Видео/речь — заглушки, сохраняются, в чате не используются.
- `pytest`/`ruff`, фронтенд `typecheck/test/build` зелёные.
