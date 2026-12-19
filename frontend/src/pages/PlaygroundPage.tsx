import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Markdown } from '../components/chat/Markdown'
import { ConversationItem } from '../components/chat/ConversationItem'
import { EmptyState } from '../components/ui/EmptyState'
import { useTheme } from '../theme/ThemeProvider'
import { cn } from '../lib/cn'
import {
  ArchiveIcon,
  ArrowDownIcon,
  EyeIcon,
  FolderIcon,
  PencilIcon,
  PinIcon,
  SearchIcon,
  SparklesIcon,
  UserIcon,
} from '../components/ui/Icons'
import type { Conversation, Message, Preset } from '../api/types'

interface MockConversation {
  id: string
  title: string
  pinned: boolean
  archived: boolean
  model: string
  message_count: number
  updated_at: string
  originLabel: string
  originKind: 'project' | 'preset'
}

const MOCK_MESSAGES: Message[] = [
  {
    id: 'm1',
    conversation_id: 'c1',
    sequence: 1,
    role: 'user',
    content:
      'Привет! Помоги спланировать спринт на две недели для команды из четырёх человек.',
    model: null,
    input_tokens: 0,
    output_tokens: 0,
    cost_rub: 0,
    created_at: '2026-11-12T09:10:00Z',
  },
  {
    id: 'm2',
    conversation_id: 'c1',
    sequence: 2,
    role: 'assistant',
    content:
      'Отличная задача. Давайте разобьём спринт на три блока: **планирование**, **разработка** и **релиз**. ' +
      'Для планирования заложим два дня, для разработки — восемь, на релиз — два. ' +
      'Подробный план — в [roadmap-2026.docx](/docs/roadmap), а сводка по задачам — в `sprint-plan.xlsx`. ' +
      'Итоговый бэклог — ниже.',
    model: 'gpt-oss-20b',
    input_tokens: 120,
    output_tokens: 340,
    cost_rub: 1.24,
    created_at: '2026-11-12T09:10:04Z',
  },
  {
    id: 'm3',
    conversation_id: 'c1',
    sequence: 3,
    role: 'user',
    content: 'А можно сводку по расходам и трудозатратам в виде таблицы?',
    model: null,
    input_tokens: 0,
    output_tokens: 0,
    cost_rub: 0,
    created_at: '2026-11-12T09:12:30Z',
  },
  {
    id: 'm4',
    conversation_id: 'c1',
    sequence: 4,
    role: 'assistant',
    content: `Конечно. Ниже — план спринта, пример кода и конфигурация, чтобы сразу увидеть форматирование.

## Сводка по спринту

| Блок | Дни | Ответственный | Статус |
|---|---|---|---|
| Планирование | 2 | Анна | готово |
| Разработка | 8 | Команда | в работе |
| Релиз | 2 | Игорь | ожидает |

Ключевые шаги:

1. Согласовать объём задач и приоритеты.
2. Зафиксировать Definition of Done для каждой задачи.
3. Настроить автоматическую проверку в CI.

Пример подсчёта бюджета на Python:

\`\`\`python
from dataclasses import dataclass

@dataclass
class SprintItem:
    title: str
    days: float
    rate_rub: float

    @property
    def cost(self) -> float:
        return self.days * self.rate_rub


def total_cost(items: list[SprintItem]) -> float:
    """Суммарная стоимость задач спринта."""
    return sum(item.cost for item in items)


backlog = [
    SprintItem("Планирование", 2, 4500),
    SprintItem("Разработка", 8, 5200),
    SprintItem("Релиз", 2, 4100),
]
print(f"Итого: {total_cost(backlog):,.0f} ₽")
\`\`\`

Тот же расчёт на TypeScript для фронтенда:

\`\`\`ts
type SprintItem = { title: string; days: number; rateRub: number }

const cost = (item: SprintItem) => item.days * item.rateRub

export function totalCost(items: SprintItem[]): number {
  return items.reduce((sum, item) => sum + cost(item), 0)
}

const backlog: SprintItem[] = [
  { title: 'Планирование', days: 2, rateRub: 4500 },
  { title: 'Разработка', days: 8, rateRub: 5200 },
]
console.log(totalCost(backlog).toFixed(0))
\`\`\`

Быстрый запуск проверки в терминале:

\`\`\`bash
npm run typecheck && npm run build
docker compose up -d --build web
curl -fsS http://127.0.0.1:8080/health | jq .
\`\`\`

Конфигурация окружения в JSON:

\`\`\`json
{
  "sprint": { "weeks": 2, "teamSize": 4 },
  "budget": { "currency": "RUB", "limit": 120000 },
  "notifications": ["email", "push"]
}
\`\`\`

Если нужно — могу разложить это по задачам с оценками в часах и зависимостями между ними.`,
    model: 'gpt-oss-20b',
    input_tokens: 210,
    output_tokens: 780,
    cost_rub: 2.87,
    created_at: '2026-11-12T09:13:00Z',
  },
  {
    id: 'm5',
    conversation_id: 'c1',
    sequence: 5,
    role: 'user',
    content: 'Спасибо! А можно ещё пример с обработкой ошибок и таймаутом?',
    model: null,
    input_tokens: 0,
    output_tokens: 0,
    cost_rub: 0,
    created_at: '2026-11-12T09:15:00Z',
  },
  {
    id: 'm6',
    conversation_id: 'c1',
    sequence: 6,
    role: 'assistant',
    content: `Держи пример с таймаутом, повторными попытками и понятной обработкой ошибок.

\`\`\`python
import asyncio
import httpx


class ServiceUnavailable(Exception):
    pass


async def fetch_with_retry(url: str, attempts: int = 3, timeout: float = 5.0) -> dict:
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.get(url)
                response.raise_for_status()
                return response.json()
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            last_error = exc
            await asyncio.sleep(0.5 * attempt)
    raise ServiceUnavailable(f"не удалось получить {url}") from last_error
\`\`\`

Коротко, что здесь важно:

- таймаут задан явно (иначе запрос может «висеть»);
- повторные попытки с растущей паузой;
- исходная ошибка сохраняется в \`__cause__\` для диагностики.`,
    model: 'gpt-oss-20b',
    input_tokens: 180,
    output_tokens: 420,
    cost_rub: 1.61,
    created_at: '2026-11-12T09:15:20Z',
  },
]

const MOCK_CONVERSATIONS: MockConversation[] = [
  {
    id: 'c1',
    title: 'Планирование спринта',
    pinned: true,
    archived: false,
    model: 'gpt-oss-20b',
    message_count: 24,
    updated_at: '2026-11-12T09:12:30Z',
    originLabel: 'Бизнес-документы',
    originKind: 'preset',
  },
  {
    id: 'c2',
    title: 'Рефакторинг бэкенда',
    pinned: false,
    archived: false,
    model: 'claude-sonnet',
    message_count: 87,
    updated_at: '2026-11-11T18:40:00Z',
    originLabel: 'Платформа',
    originKind: 'project',
  },
  {
    id: 'c3',
    title: 'Анализ логов ошибок',
    pinned: false,
    archived: true,
    model: 'gemini-pro',
    message_count: 12,
    updated_at: '2026-11-09T11:20:00Z',
    originLabel: 'Диагностика',
    originKind: 'preset',
  },
]

const MOCK_PRESETS: Preset[] = [
  { key: 'analyst', name: 'Аналитик', description: 'Глубокий анализ и выводы', default_agent_keys: [] },
  { key: 'writer', name: 'Писатель', description: 'Тексты в понятном стиле', default_agent_keys: [] },
  { key: 'dev', name: 'Разработчик', description: 'Код и ревью', default_agent_keys: [] },
]

const MOCK_FILES = [
  { name: 'roadmap-2026.docx', path: 'docs/roadmap', size: '48 КБ', status: null as string | null },
  { name: 'sprint-plan.xlsx', path: 'docs/план', size: '120 КБ', status: null as string | null },
  { name: 'mystery.weird', path: 'архив', size: '2 КБ', status: 'Без текста' },
  { name: 'README.md', path: '', size: '4 КБ', status: 'Обработка' },
]

const TOKENS: Array<{ name: string; varName: string; sample: string }> = [
  { name: 'bg', varName: 'bg', sample: 'rgb(var(--bg))' },
  { name: 'surface', varName: 'surface', sample: 'rgb(var(--surface))' },
  { name: 'line', varName: 'line', sample: 'rgb(var(--line))' },
  { name: 'content', varName: 'content', sample: 'rgb(var(--content))' },
  { name: 'content-muted', varName: 'content-muted', sample: 'rgb(var(--content-muted))' },
  { name: 'accent', varName: 'accent', sample: 'rgb(var(--accent))' },
  { name: 'accent-soft', varName: 'accent-soft', sample: 'rgb(var(--accent-soft))' },
]

/**
 * Experimental dark-theme surface hierarchies. Each raises the separation
 * between bg → surface → surface-muted and the border so panels stop blending
 * into the background. Values are CSS rgb-triples (like index.css).
 */
type DarkVariantKey = 'current' | 'A' | 'B' | 'C' | 'D'

interface DarkVariant {
  label: string
  hint: string
  bg: string
  surface: string
  surfaceMuted: string
  line: string
}

const DARK_VARIANTS: Record<DarkVariantKey, DarkVariant> = {
  current: {
    label: 'Сейчас',
    hint: 'текущая (1.25 / 1.23)',
    bg: '12 16 20',
    surface: '29 38 48',
    surfaceMuted: '43 53 64',
    line: '65 76 88',
  },
  A: {
    label: 'A · сильная',
    hint: '1.26 / 1.24',
    bg: '8 11 15',
    surface: '27 36 48',
    surfaceMuted: '41 52 63',
    line: '60 71 83',
  },
  B: {
    label: 'B · синяя',
    hint: '1.21 / 1.23',
    bg: '10 14 21',
    surface: '24 34 49',
    surfaceMuted: '38 50 63',
    line: '58 74 94',
  },
  C: {
    label: 'C · мягкая',
    hint: '1.25 / 1.23',
    bg: '12 16 20',
    surface: '29 38 48',
    surfaceMuted: '43 53 64',
    line: '65 76 88',
  },
  D: {
    label: 'D · максимум',
    hint: '1.37 / 1.28',
    bg: '7 10 14',
    surface: '32 42 54',
    surfaceMuted: '48 59 72',
    line: '69 82 95',
  },
}

const DARK_VARIANT_KEYS: DarkVariantKey[] = ['current', 'A', 'B', 'C', 'D']

/**
 * Playground for UI experiments. A throwaway dev scene (not the main layout): it
 * re-uses real presentational components (Markdown, ConversationItem,
 * EmptyState) and the real theme tokens on mock data, so color/contrast/palette
 * decisions can be previewed without touching production screens. Accessible at
 * /_playground and intentionally kept out of any navigation.
 */
export function PlaygroundPage(): JSX.Element {
  const { theme, setTheme } = useTheme()
  const [tab, setTab] = useState<'chat' | 'files' | 'chats' | 'presets' | 'tokens'>('chat')
  const [filesFilter, setFilesFilter] = useState('')
  const [trial, setTrial] = useState(true)
  const [darkVariant, setDarkVariant] = useState<DarkVariantKey>('C')
  const variant = DARK_VARIANTS[darkVariant]

  const tabs: Array<{ id: typeof tab; label: string }> = [
    { id: 'chat', label: 'Чат' },
    { id: 'files', label: 'Файлы' },
    { id: 'chats', label: 'Чаты' },
    { id: 'presets', label: 'Пресеты' },
    { id: 'tokens', label: 'Токены' },
  ]

  return (
    <div
      className={cn(
        'relative flex h-[100dvh] w-full overflow-hidden bg-app text-content',
        trial && 'playground-trial',
      )}
    >
      {/* CSS-variable override for the EXPERIMENTAL palette. It only sets tokens
          for this scene (theme selectors scope it to the active theme) and is
          otherwise identical to index.css. Prod is untouched until approved. */}
      <style>{`
        :root[data-theme='dark'] .playground-trial {
          --bg: ${variant.bg};
          --surface: ${variant.surface};
          --surface-muted: ${variant.surfaceMuted};
          --elevated: 255 255 255;
          --line: ${variant.line};
          --content: 234 240 247;
          --content-muted: 165 178 191;
          --content-strong: 250 251 253;
          --accent: 45 212 240;
          --accent-soft: 110 235 250;
          --mint: 60 216 160;
          --mint-soft: 120 235 190;
        }
        :root[data-theme='light'] .playground-trial {
          --bg: 236 238 241;
          --surface: 247 248 250;
          --surface-muted: 228 231 235;
          --elevated: 0 0 0;
          --line: 203 209 216;
          --content: 27 37 47;
          --content-muted: 82 94 106;
          --content-strong: 15 22 30;
          --accent: 6 116 145;
          --accent-soft: 8 145 178;
          --mint: 4 116 84;
          --mint-soft: 4 128 94;
        }
        /* Light theme: chat links and inline code were bright cyan (hard to read
           on white). Deep teal instead; icons are untouched. */
        :root[data-theme='light'] .playground-trial .markdown a,
        :root[data-theme='light'] .playground-trial .markdown code {
          color: #0e7490;
        }
      `}</style>
      {/* Left experiment rail */}
      <aside className="flex w-56 shrink-0 flex-col border-r border-line bg-surface">
        <div className="flex items-center gap-2 border-b border-line px-3 py-3">
          <SparklesIcon className="h-4 w-4 text-accent-soft" />
          <h1 className="text-sm font-semibold text-content">Playground</h1>
        </div>

        <div className="space-y-1 p-2">
          {tabs.map((entry) => (
            <button
              key={entry.id}
              type="button"
              onClick={() => setTab(entry.id)}
              className={cn(
                'flex w-full items-center gap-2 rounded-lg border px-2 py-1.5 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                tab === entry.id
                  ? 'border-accent/30 bg-accent/10 text-accent-soft'
                  : 'border-transparent text-content-muted hover:bg-elevated/[0.06] hover:text-content',
              )}
            >
              {entry.label}
            </button>
          ))}
        </div>

        <div className="mt-auto border-t border-line p-3">
          <p className="mb-2 text-[11px] uppercase tracking-[0.16em] text-content-muted">
            Тема
          </p>
          <div className="grid grid-cols-2 gap-1">
            {(['dark', 'light', 'system'] as const).map((value) => (
              <button
                key={value}
                type="button"
                onClick={() => setTheme(value)}
                className={cn(
                  'rounded-lg border px-2 py-1 text-xs transition-colors',
                  theme === value
                    ? 'border-accent/40 bg-accent/15 text-accent-soft'
                    : 'border-line bg-elevated/[0.04] text-content-muted hover:text-content',
                )}
              >
                {value}
              </button>
            ))}
          </div>
          <div className="mt-3">
            <p className="mb-1.5 text-[11px] uppercase tracking-[0.16em] text-content-muted">
              Тёмная палитра
            </p>
            <div className="space-y-1">
              {DARK_VARIANT_KEYS.map((key) => {
                const item = DARK_VARIANTS[key]
                return (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setDarkVariant(key)}
                    className={cn(
                      'flex w-full items-center justify-between gap-2 rounded-lg border px-2 py-1 text-xs transition-colors',
                      darkVariant === key
                        ? 'border-accent/40 bg-accent/15 text-accent-soft'
                        : 'border-line bg-elevated/[0.04] text-content-muted hover:text-content',
                    )}
                  >
                    <span className="min-w-0 truncate">{item.label}</span>
                    <span className="shrink-0 text-[10px] opacity-70">{item.hint}</span>
                  </button>
                )
              })}
            </div>
          </div>
          <div className="mt-3 flex items-center justify-between gap-2 rounded-lg border border-line bg-elevated/[0.04] px-2 py-1.5">
            <span className="text-xs text-content-muted">Пробная палитра</span>
            <button
              type="button"
              onClick={() => setTrial((value) => !value)}
              role="switch"
              aria-checked={trial}
              className={cn(
                'relative h-5 w-9 rounded-full border transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                trial ? 'border-accent/40 bg-accent/30' : 'border-line bg-elevated/[0.06]',
              )}
            >
              <span
                className={cn(
                  'absolute top-0.5 h-3.5 w-3.5 rounded-full transition-transform',
                  trial
                    ? 'translate-x-[18px] bg-accent-soft'
                    : 'translate-x-0.5 bg-content-muted',
                )}
              />
            </button>
          </div>
          <Link
            to="/login"
            className="mt-3 inline-flex w-full items-center justify-center gap-1 rounded-lg border border-line bg-elevated/[0.05] px-2 py-1.5 text-xs text-content-muted transition-colors hover:text-content"
          >
            Вернуться в приложение
          </Link>
        </div>
      </aside>

      {/* Canvas */}
      <main className="min-h-0 min-w-0 flex-1 overflow-y-auto">
        {tab === 'chat' ? <ChatScene /> : null}
        {tab === 'files' ? <FilesScene filter={filesFilter} onFilter={setFilesFilter} /> : null}
        {tab === 'chats' ? <ChatsScene /> : null}
        {tab === 'presets' ? <PresetsScene /> : null}
        {tab === 'tokens' ? <TokensScene /> : null}
      </main>
    </div>
  )
}

function PanelShell({
  title,
  icon,
  children,
}: {
  title: string
  icon: React.ReactNode
  children: React.ReactNode
}): JSX.Element {
  return (
    <section className="mb-4 rounded-2xl border border-line bg-surface">
      <header className="flex items-center gap-2 border-b border-line px-4 py-2.5">
        {icon}
        <h2 className="text-sm font-semibold text-content">{title}</h2>
      </header>
      <div className="p-4">{children}</div>
    </section>
  )
}

function ChatScene(): JSX.Element {
  const { t } = useTranslation()
  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-4 px-4 py-6 sm:px-6">
      <p className="text-[11px] uppercase tracking-[0.16em] text-content-muted">
        Компактная лента: user — в пузыре, ассистент — в потоке (как OpenCode)
      </p>
      <div className="flex flex-col gap-5">
        {MOCK_MESSAGES.map((message) =>
          message.role === 'user' ? (
            <article key={message.id} className="flex flex-col items-end gap-1">
              <span className="text-[11px] font-medium text-content-muted">Вы</span>
              <div className="max-w-[85%] rounded-xl rounded-br-sm border border-accent/20 bg-accent/[0.09] px-3 py-2">
                <p className="whitespace-pre-wrap break-words text-[15px] leading-6 text-content">
                  {message.content}
                </p>
              </div>
            </article>
          ) : (
            <article key={message.id} className="flex gap-2.5">
              <div className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-accent-soft">
                <SparklesIcon className="h-4 w-4" />
              </div>
              <div className="min-w-0 flex-1">
                <Markdown content={message.content} />
                <div className="mt-1 flex flex-wrap items-center gap-x-2 text-[11px] text-content-muted">
                  <span>{message.model}</span>
                  <span aria-hidden="true">·</span>
                  <span>
                    {message.input_tokens + message.output_tokens} токенов
                  </span>
                </div>
              </div>
            </article>
          ),
        )}
      </div>

      <div className="mt-2 border-t border-line pt-4">
        <EmptyState
          compact
          icon={<SparklesIcon className="h-5 w-5" />}
          title={t('chat.emptyTitle')}
          description={t('chat.emptyDescription')}
        />
      </div>
    </div>
  )
}

function ChatsScene(): JSX.Element {
  return (
    <div className="mx-auto max-w-2xl space-y-6 px-4 py-8">
      <PanelShell title="Список чатов" icon={<PinIcon className="h-4 w-4 text-accent-soft" />}>
        <div className="flex items-center gap-1 pb-2">
          {[
            { id: 'pinned', label: 'Закреплённые', icon: <PinIcon className="h-3.5 w-3.5" />, active: true },
            { id: 'archived', label: 'Архив', icon: <ArchiveIcon className="h-3.5 w-3.5" />, active: false },
          ].map((filter) => (
            <button
              key={filter.id}
              type="button"
              className={cn(
                'inline-flex h-8 items-center gap-1.5 rounded-lg border px-3 text-xs font-medium transition-colors',
                filter.active
                  ? 'border-accent/30 bg-accent/10 text-accent-soft'
                  : 'border-line bg-elevated/[0.04] text-content-muted hover:text-content',
              )}
            >
              {filter.icon}
              {filter.label}
            </button>
          ))}
        </div>
        <div className="space-y-1">
          {MOCK_CONVERSATIONS.map((conversation) => {
            const full = {
              id: conversation.id,
              title: conversation.title,
              mode: 'standard',
              model: conversation.model,
              system_prompt: null,
              summary: null,
              pinned: conversation.pinned,
              archived: conversation.archived,
              tags: [],
              message_count: conversation.message_count,
              project_id: conversation.originKind === 'project' ? 'p1' : null,
              agent_key: null,
              preset_key: conversation.originKind === 'preset' ? 'preset1' : null,
              project_name: conversation.originKind === 'project' ? conversation.originLabel : null,
              provider_profile_id: null,
              style: null,
              image_model: null,
              research_mode: false,
              plan_mode: false,
              critic_mode: false,
              created_at: conversation.updated_at,
              updated_at: conversation.updated_at,
            } satisfies Conversation
            return (
              <ConversationItem
                key={conversation.id}
                conversation={full}
                origin={{
                  kind: conversation.originKind,
                  label: conversation.originLabel,
                }}
                onNavigate={() => undefined}
              />
            )
          })}
        </div>
      </PanelShell>
    </div>
  )
}

function PresetsScene(): JSX.Element {
  return (
    <div className="mx-auto max-w-xl space-y-6 px-4 py-8">
      <PanelShell title="Быстрый доступ к пресетам" icon={<SparklesIcon className="h-4 w-4 text-accent-soft" />}>
        <button
          type="button"
          className="flex w-full items-center gap-1 rounded-lg px-2 py-1.5 text-left text-[11px] font-medium uppercase tracking-[0.16em] text-content-muted transition-colors hover:bg-elevated/[0.06]"
        >
          <Chevron />
          <span className="min-w-0 flex-1">{'Пресеты'}</span>
          <button
            type="button"
            aria-label="Управлять"
            className="rounded-md p-1 text-content-muted transition-colors hover:bg-elevated/[0.08] hover:text-content"
          >
            <PencilIcon className="h-3.5 w-3.5" />
          </button>
        </button>
        <div className="mt-1 space-y-0.5 pl-3 pr-1">
          {MOCK_PRESETS.map((preset) => (
            <button
              key={preset.key}
              type="button"
              className="flex w-full items-center gap-1.5 rounded-lg border border-transparent px-2 py-1 text-left text-xs text-content-muted transition-colors hover:border-line hover:bg-elevated/[0.07] hover:text-content"
            >
              <SparklesIcon className="h-3.5 w-3.5 shrink-0" />
              <span className="min-w-0 flex-1 truncate">{preset.name}</span>
            </button>
          ))}
          <p className="px-2 pt-2 text-[10px] font-medium uppercase tracking-[0.14em] text-content-muted">
            Мои пресеты
          </p>
          <button className="flex w-full items-center gap-1.5 rounded-lg border border-transparent px-2 py-1 text-left text-xs text-content-muted transition-colors hover:border-line hover:bg-elevated/[0.07] hover:text-content">
            <UserIcon className="h-3.5 w-3.5 shrink-0" />
            <span className="min-w-0 flex-1 truncate">Резюме</span>
          </button>
          <button className="mt-1 flex w-full items-center gap-1.5 rounded-lg border border-dashed border-line px-2 py-1 text-left text-xs text-content-muted transition-colors hover:bg-elevated/[0.07] hover:text-content">
            <PencilIcon className="h-3.5 w-3.5 shrink-0" />
            <span className="min-w-0 flex-1 truncate">{'Управлять…'}</span>
          </button>
        </div>
      </PanelShell>
    </div>
  )
}

function FilesScene({
  filter,
  onFilter,
}: {
  filter: string
  onFilter: (value: string) => void
}): JSX.Element {
  const filtered = MOCK_FILES.filter((file) =>
    file.name.toLowerCase().includes(filter.toLowerCase()),
  )
  return (
    <div className="mx-auto max-w-xl space-y-6 px-4 py-8">
      <PanelShell title="Файлы чата" icon={<FolderIcon className="h-4 w-4 text-accent-soft" />}>
        <div className="relative">
          <SearchIcon className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-content-muted" />
          <input
            type="search"
            value={filter}
            onChange={(event) => onFilter(event.target.value)}
            placeholder="Поиск по файлам"
            aria-label="Поиск по файлам"
            className="w-full rounded-lg border border-line bg-elevated/[0.06] py-1.5 pl-8 pr-8 text-sm text-content placeholder:text-content-muted focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent"
          />
        </div>
        <ul className="mt-3 space-y-1.5">
          {filtered.map((file) => (
            <li
              key={file.name}
              className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-elevated/[0.05] px-3 py-2"
            >
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm text-content">{file.name}</p>
                <p className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-content-muted">
                  <span className="truncate">{file.path || '/'}</span>
                  <span>{file.size}</span>
                  {file.status ? (
                    <span
                      className={cn(
                        'inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium',
                        file.status === 'Обработка'
                          ? 'border-line bg-accent/10 text-content-muted'
                          : 'border-line bg-elevated/[0.06] text-content-muted',
                      )}
                    >
                      {file.status}
                    </span>
                  ) : null}
                </p>
              </div>
              <button
                type="button"
                className="inline-flex items-center gap-1 rounded-lg border border-line bg-surface px-2 py-1 text-xs text-content transition-colors hover:bg-elevated/[0.07]"
              >
                <EyeIcon className="h-4 w-4" />
                Просмотр
              </button>
              <button
                type="button"
                aria-label="Скачать"
                className="inline-flex items-center justify-center rounded-lg p-1 text-content-muted transition-colors hover:text-content"
              >
                <ArrowDownIcon className="h-4 w-4" />
              </button>
            </li>
          ))}
        </ul>
      </PanelShell>
    </div>
  )
}

function Chevron(): JSX.Element {
  return (
    <svg viewBox="0 0 20 20" fill="currentColor" className="h-3.5 w-3.5 shrink-0">
      <path
        fillRule="evenodd"
        d="M5.23 7.21a.75.75 0 011.06.02L10 11.06l3.71-3.83a.75.75 0 111.08 1.04l-4.25 4.39a.75.75 0 01-1.08 0L5.21 8.27a.75.75 0 01.02-1.06z"
        clipRule="evenodd"
      />
    </svg>
  )
}

function TokensScene(): JSX.Element {
  const { theme } = useTheme()
  return (
    <div className="mx-auto max-w-2xl space-y-6 px-4 py-8">
      <PanelShell title="Слои поверхностей" icon={<SparklesIcon className="h-4 w-4 text-accent-soft" />}>
        <p className="mb-4 max-w-prose text-sm leading-6 text-content-muted">
          Наглядная иерархия: фон → панель → вложенный блок. В тёмной теме смотри,
          насколько различимы ступени и границы.
        </p>
        {/* Nested layers to judge bg / surface / surface-muted separation. */}
        <div className="rounded-2xl border border-line bg-surface p-4">
          <p className="mb-2 text-xs font-medium text-content">Панель (surface)</p>
          <div className="rounded-xl border border-line bg-surface-muted p-4">
            <p className="mb-2 text-xs font-medium text-content">Вложенный блок (surface-muted)</p>
            <div className="flex items-center gap-2">
              <span className="rounded-lg border border-line bg-surface px-3 py-1.5 text-xs text-content">
                Карточка (surface)
              </span>
              <span className="rounded-lg bg-accent/15 px-3 py-1.5 text-xs text-accent-soft">
                акцент-плашка
              </span>
            </div>
            <p className="mt-3 text-xs text-content-muted">
              Вторичный текст (content-muted) — так он читается на surface-muted.
            </p>
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            <button className="rounded-xl bg-accent px-3 py-1.5 text-xs font-medium text-ink-950">
              primary
            </button>
            <button className="rounded-xl border border-line bg-elevated/[0.08] px-3 py-1.5 text-xs text-content">
              secondary
            </button>
            <button className="rounded-xl border border-line bg-elevated/[0.06] px-3 py-1.5 text-xs text-content">
              subtle
            </button>
          </div>
        </div>
        <p className="mt-4 text-xs text-content-muted">
          Активная тема: <strong className="text-content">{theme}</strong>. Вариант тёмной
          палитры переключается слева («Тёмная палитра»).
        </p>
      </PanelShell>

      <PanelShell title="Текущие токены" icon={<SparklesIcon className="h-4 w-4 text-accent-soft" />}>
        <ul className="space-y-2">
          {TOKENS.map((token) => (
            <li key={token.name} className="flex items-center gap-3">
              <span className="h-6 w-6 shrink-0 rounded-md border" style={{ backgroundColor: token.sample }} />
              <code className="w-36 shrink-0 text-xs text-accent-soft">{token.varName}</code>
              <span className="truncate text-xs text-content-muted">{token.sample}</span>
            </li>
          ))}
        </ul>
      </PanelShell>
    </div>
  )
}
