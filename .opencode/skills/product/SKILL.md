---
name: product
description: Frame product problems and decisions — problem statement, jobs-to-be-done, testable hypotheses, options, positioning and pre-mortem. Use when shaping a feature or idea, rewriting a preset/role prompt, or turning a request into a concrete plan with metrics.
---

# Product

Превращай запрос «хочу вот это» в проверяемое решение и план. Адаптировано из
`deanpeters/Product-Manager-Skills` (JTBD, problem-statement, positioning-statement,
pol-probe, epic-hypothesis) и метода Amazon Working Backwards; правила — наши.

## Когда применять

Нужно спроектировать возможность, оценить идею, переписать пресет/роль как продукт,
подготовить контракт к заморозке, обосновать приоритет.

## Метод (порядок)

1. **Проблема.** Кому, какая работа (JTBD), что мешает, как поймём успех (метрика).
2. **Гипотеза.** «Если …, то …, потому что …» + самый дешёвый способ проверить (pol-probe).
3. **Варианты.** 2–3 решения с ценой, риском и временем; выбор и обоснование.
4. **Позиционирование.** «Для кого — какую проблему — почему мы» (Geoffrey Moore).
5. **Pre-mortem.** «Это провалилось — почему?» и что делаем заранее.
6. **Выход.** Проблема → гипотеза → варианты → решение → метрики → риски → следующий шаг.

## Наши материалы, на которые опираться

- `docs/00-overview/charter.md` — цели и не-цели.
- `docs/05-roadmap/ideas.md` — идеи и приоритеты.
- `docs/01-business/business-model.md` — сегменты и экономика.
- `backend/app/catalog/presets.yaml`, `agents.yaml` — продукт = пресеты и роли.
- `docs/09-process/workflow.md` — как из решения сделать задачу.

## Правила качества

- Никаких «красивых цифр» без источника или пометки «оценка».
- Отделяй принятое решение от гипотезы.
- Не обещай результат без данных; в конце — «что я понял неверно?».
- Стыкуется со скилами `business-strategy` (экономика), `lead` (задача и ворота),
  `prompt-engineering` (как это ложится в промпт).

## Анти-паттерны

- Прыжок к решению до формулировки проблемы.
- Один вариант «без альтернатив» и без критериев выбора.
- Метрика, которую нельзя измерить, или «успех» без числа.
