# Исследование: продвинутые скиллы и инструкции для draw.io

> Статус: исследование (2026-11-14). Источник для доработки диаграмм (D-часть),
> пула доверенных скиллов (S-часть) и паритета с OpenCode.
> Связано: `docs/design/skills-platform-plan.md`, `docs/design/skills-internals.md`.

## Короткий вывод

Наша архитектура («один источник → несколько форматов») подтверждается готовыми
инструментами сообщества. Не нужно изобретать велосипед: есть официальный гайд draw.io
по AI-генерации и продвинутый скилл `drawio-skill` (MIT) с канонической моделью (Diagram IR),
автолейаутом через Graphviz и валидацией.

---

## 1. Официальный гайд draw.io «Generate and validate diagrams with AI»

URL: https://drawio.com/docs/reference/diagram-generation/

Ключевые канонические правила генерации `.drawio`:

1. **Обязательны две структурные ячейки**: `<mxCell id="0"/>` (корень) и
   `<mxCell id="1" parent="0"/>` (слой по умолчанию).
2. **Всегда несжатый XML** — AI должен генерировать plain XML, не Base64 (Base64 жрёт токены
   и не читается человеком).
3. **Никаких XML-комментариев** `<!-- -->` — нельзя.
4. Все `id` уникальны в диаграмме.
5. `vertex="1"` и `edge="1"` взаимоисключающие, одно из двух.
6. Стили — `key=value;`, например `rounded=1;whiteSpace=wrap;html=1;fillColor=#DAE8FC;`.
7. **`perimeter=`** для не-прямоугольных фигур: `ellipse` → `perimeter=ellipsePerimeter`,
   `rhombus` → `perimeter=rhombusPerimeter`.
8. Координаты: (0,0) — верхний левый; x вправо, y вниз.
9. HTML в `value` экранируется (`&lt;` / `&gt;` / `&amp;` / `&quot;`).
10. Дети групп используют **относительные** координаты (к родителю, не к холсту).

Форматы:
- Полный: `<mxfile><diagram><mxGraphModel><root>…</root></mxGraphModel></diagram></mxfile>`.
- **Упрощённый `mxGraphModel`-only** — рекомендуемый для AI (меньше вложенности, не нужно
  метаданных страницы). draw.io сам оборачивает его в `mxfile`/`diagram` при открытии.

Сжатый формат (для `#create` URL): `encodeURIComponent(xml)` → `pako.deflateRaw` → Base64.

## 2. Открытие в редакторе и встраивание

### `#create` URL с автолейаутом
Сгенерированную XML можно открыть прямо в draw.io редактировании:

```js
// from docs/reference/diagram-generation
function generateDrawioEditUrl(xml) {
  var encoded = encodeURIComponent(xml);
  var compressed = pako.deflateRaw(encoded);
  var base64 = btoa(Array.from(compressed, function (b) {
    return String.fromCharCode(b);
  }).join(""));
  var createObj = { type: "xml", compressed: true, data: base64, effect: "pop" };
  return "https://app.diagrams.net/?pv=0&grid=0#create="
    + encodeURIComponent(JSON.stringify(createObj));
}
```

Ключевое: можно передать `layout` — пресет или JSON-массив:
```json
{ "type": "xml", "data": "<mxGraphModel>…</mxGraphModel>",
  "layout": "verticalFlow" }
```
или `layout: [{ "layout": "elkLayered", "config": { "elk.direction": "RIGHT" } }]`.

Пресеты аналогичны меню *Arrange › Layout*: `verticalFlow`, `horizontalFlow`,
`verticalTree`, `horizontalTree`, `radialTree`, `organic`.

Плюс `applyLayouts: true` — запустить лейауты, объявленные в `childLayout` стиля ячейки.

**Вывод для нас**: если модель генерирует `.drawio` с координатами, а пользователь хочет
автоматическую раскладку — можем дать ссылку `#create` с `layout=verticalFlow`, не держа
лейаут на сервере.

### Встраивание viewer'ом
```html
<script src="https://viewer.diagrams.net/js/viewer-static.min.js" async></script>
<div class="mxgraph" data-mxgraph='{"highlight":"#0000ff","nav":true,
     "resize":true,"toolbar":"zoom layers tags","xml":"DIAGRAM_XML_HERE"}'></div>
```
`GraphViewer.processElements()` — рендер динамически добавленных.

## 3. Валидация

- **`mxfile.xsd`** — схема XSD структуры `.drawio`:
  https://github.com/jgraph/drawio-mcp/blob/main/shared/mxfile.xsd
- **Style Reference + validation checklist**: https://github.com/jgraph/drawio-mcp/blob/main/shared/style-reference.md
- **XML Reference** (единственный источник правды для edge routing, container, layers, tags):
  https://github.com/jgraph/drawio-mcp/blob/main/shared/xml-reference.md
- **draw.io MCP сервер** (4 подхода): https://github.com/jgraph/drawio-mcp

## 4. Продвинутый скилл `drawio-skill` (Agents365-ai, MIT)

URL: https://github.com/Agents365-ai/drawio-skill

Структура (соответствует нашему «SKILL.md + скрипты»):
- `SKILL.md` — инструкция, выбирающая воркфлоу по типу запроса.
- `scripts/diagramctl.py` — единый CLI: `build`, `sync`, `views`, `test`, `review`,
  `query`, `whatif`, `story`.
- `references/` — точечные гайды, загружаются только по необходимости (progressive
  disclosure, как у нас).

### Почему ценно для нас

1. **Diagram IR** — каноническая модель диаграммы (nodes+edges+provenance) в JSON, из
   которой генерируются `.drawio`, `views`, схемы. Это **ровно наш задуманный JSON-модель**
   в D1 — можно подсмотреть поля.
2. **`autolayout.py` через Graphviz** — генерирует координаты через `dot`, эмитит
   `.drawio` с заполненными `mxGeometry.x/y`. Рёбра `splines=ortho`: dot'овский ортогональный
   маршрут воспроизводится как **waypoints в draw.io**, поэтому рёбра **огибают ноды, а не
   проходят сквозь них**. Это решает наш баг «ребро через блок».
   - узел кластеризации: `references/autolayout.md`.
   - примерно для графов от ~15 нод; не размещать руками больше ~15 нод.
3. **`edgeports.py`** — порты рёбер для разнесения стеков рёбер на границе.
4. **`edge routing через waypoints`** — добавлять waypoints, когда ребро пересекает
   постороннюю фигуру. Нет CLI-рерутера без сдвига нод.
5. **`validate.py --score`**, **`diagramctl.py test --rules policy.yml`** — структурная
   валидация и проверка политики.
6. **Экспорт**: `drawio -x -f png|svg|pdf -e`, `repair_png.py` (встраивание XML в PNG),
   `drawio2pptx.py`, `drawiohtml.py`.
7. **`derasterize.md`** — растр/скриншот → редактируемая диаграмма (SVG → drawio).
8. **`style-presets.md` / `style-extraction.md`** — управление визуальными стилями:
   извлечь стиль из существующей диаграммы в переиспользуемый пресет. Прямо применимо к
   нашему «house style».

## 5. Concurrency-поверхности: что взять в D-часть

| Идея | Задача | Что взять |
|---|---|---|
| diagramctl IR | D1/D2 | структура JSON-модели (nodes, edges, provenance) |
| Graphviz авто-лейаут + waypoints | D1/D5 | способ убрать «ребро через блок»: ортогональные waypoints «вокруг» ноды |
| edgeports.py | D3/D5 | разнесение стека рёбер на границе блока |
| validate.py --score | D1 (тесты) | метрики качества (пересечения, клиппинг, оторванные рёбра) |
| mxfile.xsd + style-reference | D5 | валидация генерируемых файлов |
| `#create` URL с `layout` | D4 | открытие с автолейаутом по ссылке |
| viewer-static.min.js | D4 | встраивание-на-сервере (Python) без своего рендера |
| style-presets / style-extraction | D5 | наша палитра как переиспользуемый пресет |

## 6. Что взять в S-часть (пул доверенных скиллов)

`drawio-skill` — готовый кандидат в **Platform/проверенный пул** (лицензия MIT):
- исполнение лёгких команд (`build`/`validate`/`views`) может идти на сервере в песочнице
  (без графики);
- тяжёлые (Graphviz, dot, экспорт) — кандидат в **Device/Desktop** (нужен локальный инструмент).
- Паритет с OpenCode: импорт `drawio-skill` как community-скилла на десктоп; у нас уже
  есть песочница `run_python` — можно адаптировать его скрипты.

## 7. Ссылки (сводно)

- Гайд генерации: https://drawio.com/docs/reference/diagram-generation/
- Style reference: https://drawio.com/docs/reference/diagram-generation/style-reference/
- mxfile.xsd: https://github.com/jgraph/drawio-mcp/blob/main/shared/mxfile.xsd
- XML reference: https://github.com/jgraph/drawio-mcp/blob/main/shared/xml-reference.md
- draw.io MCP: https://github.com/jgraph/drawio-mcp
- drawio-skill: https://github.com/Agents365-ai/drawio-skill
  - autolayout: `skills/drawio-skill/scripts/autolayout.py`, `references/autolayout.md`
  - edgeports: `skills/drawio-skill/scripts/edgeports.py`
  - validate: `scripts/validate.py`
- Примеры сообщества (SKILL.md):
  - https://github.com/gitaroktato/opencode-agents/blob/main/.opencode/skills/drawio/SKILL.md
  - https://github.com/awslabs/diagram-as-code
  - https://github.com/McMarius11/svgtovisio (SVG→Visio, браузер)
  - https://github.com/github/awesome-copilot (draw-io-diagram-generator)