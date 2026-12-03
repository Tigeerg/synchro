import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { providerProfilesApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  DiscoveredModel,
  ModelDiscoveryResult,
  ProviderKind,
  ProviderProfile,
} from '../../api/types'
import { cn } from '../../lib/cn'
import { formatNumber } from '../../lib/format'
import {
  DISCOVERY_CATEGORY5_ORDER,
  MODEL_SORT_MODES,
  discoveryCategory5,
  discoveryCategory5Key,
  discoveryPool,
  filterDiscoveredModels,
  modelSortLabelKey,
  sortDiscoveredModels,
  type DiscoveryCategory5,
  type ModelSortMode,
} from '../../lib/modelDiscovery'
import { formatModelProvider } from '../../lib/providers'
import { Button } from '../ui/Button'
import { AlertIcon } from '../ui/Icons'
import { ModelCapabilities } from '../ui/ModelCapabilities'

export interface ModelSelectionMeta {
  providers: Record<string, string>
  prices: Record<string, [number, number]>
  /** Currency of the discovered prices (RUB or USD) when known. */
  priceCurrency?: 'RUB' | 'USD' | null
}

interface ModelDiscoveryProps {
  kind: ProviderKind
  baseUrl: string
  apiKey: string
  proxyUrl?: string
  rubPerUsd?: number
  profile: ProviderProfile | null
  /**
   * When the caller already saved a key server-side (e.g. the platform key
   * editor), loading models is allowed without re-typing it. Used in addition
   * to `profile?.has_key`.
   */
  hasSavedKey?: boolean
  /**
   * Optional custom discovery handler. When provided it replaces the default
   * `providerProfilesApi.discoverModels` call, letting callers route discovery
   * to a different endpoint (e.g. the admin platform-key endpoint that uses a
   * server-side stored key instead of a client-supplied one).
   */
  discovery?: () => Promise<ModelDiscoveryResult>
  /** Custom hint shown instead of the default when credentials are missing. */
  noCredentialsHint?: string
  selectedModels: string[]
  onChange: (models: string[], meta: ModelSelectionMeta) => void
  /** Reports the currency of the discovered prices (RUB/USD/null). */
  onPriceCurrencyChange?: (currency: 'RUB' | 'USD' | null) => void
  /** Category-specific selections (Step 2.6.12), routed by discovery category. */
  selectedImageModels?: string[]
  onImageModelsChange?: (ids: string[]) => void
  selectedVideoModels?: string[]
  onVideoModelsChange?: (ids: string[]) => void
  selectedSpeechModels?: string[]
  onSpeechModelsChange?: (ids: string[]) => void
}

/** Shared segmented-control looks so every control in the picker stays in sync. */
const SEGMENT_CONTAINER =
  'inline-flex flex-wrap items-center gap-0.5 rounded-lg border border-line bg-surface-muted p-0.5'
const SEGMENT_BUTTON =
  'inline-flex h-8 items-center justify-center gap-1 rounded-md px-3 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent'

function segmentClass(active: boolean): string {
  return cn(
    SEGMENT_BUTTON,
    active
      ? 'bg-elevated/[0.14] text-content'
      : 'text-content-muted hover:bg-elevated/[0.08] hover:text-content',
  )
}

function rangeText(from: number | null | undefined, to: number | null | undefined): string | null {
  if (from === null || from === undefined) {
    if (to === null || to === undefined) {
      return null
    }
    return formatNumber(to)
  }
  if (to === null || to === undefined || to === from) {
    return formatNumber(from)
  }
  return `${formatNumber(from)}–${formatNumber(to)}`
}

export function ModelDiscovery({
  kind,
  baseUrl,
  apiKey,
  proxyUrl = '',
  rubPerUsd,
  profile,
  hasSavedKey,
  discovery,
  noCredentialsHint,
  selectedModels,
  onChange,
  onPriceCurrencyChange,
  selectedImageModels = [],
  onImageModelsChange,
  selectedVideoModels = [],
  onVideoModelsChange,
  selectedSpeechModels = [],
  onSpeechModelsChange,
}: ModelDiscoveryProps): JSX.Element | null {
  const { t } = useTranslation()
  const [items, setItems] = useState<DiscoveredModel[]>([])
  const [filter, setFilter] = useState('')
  const [showAll, setShowAll] = useState(false)
  const [sortMode, setSortMode] = useState<ModelSortMode>('name')
  const [category, setCategory] = useState<DiscoveryCategory5 | 'all'>('all')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)

  const trimmedBase = baseUrl.trim()
  const canLoad =
    kind === 'openai_compatible' &&
    Boolean(trimmedBase) &&
    (Boolean(apiKey.trim()) || Boolean(profile?.has_key) || Boolean(hasSavedKey))

  useEffect(() => {
    setItems([])
    setFilter('')
    setShowAll(false)
    setCategory('all')
    setError(null)
    setLoaded(false)
  }, [baseUrl, apiKey, kind, profile?.id])

  const visibleItems = useMemo(() => filterDiscoveredModels(items, showAll), [items, showAll])

  const filtered = useMemo(() => {
    const needle = filter.trim().toLowerCase()
    // When a concrete category is chosen (e.g. "Изображения") search ALL
    // discovered models — non-selectable category models would be hidden by the
    // "chat only" toggle and show "nothing found". The chat-only toggle only
    // governs the default "all categories" view.
    const base = category === 'all' ? filterDiscoveredModels(items, showAll) : items
    return base.filter((item) => {
      if (category !== 'all' && discoveryCategory5(item) !== category) {
        return false
      }
      if (!needle) {
        return true
      }
      return item.id.toLowerCase().includes(needle)
    })
  }, [filter, items, showAll, category])

  const sorted = useMemo(() => sortDiscoveredModels(filtered, sortMode), [filtered, sortMode])

  const selected = useMemo(() => new Set(selectedModels), [selectedModels])
  const imageSelected = useMemo(() => new Set(selectedImageModels), [selectedImageModels])
  const videoSelected = useMemo(() => new Set(selectedVideoModels), [selectedVideoModels])
  const speechSelected = useMemo(() => new Set(selectedSpeechModels), [selectedSpeechModels])

  const totalSelected =
    selectedModels.length +
    selectedImageModels.length +
    selectedVideoModels.length +
    selectedSpeechModels.length

  if (kind !== 'openai_compatible') {
    return null
  }

  function selectionMeta(next: string[]): ModelSelectionMeta {
    const providers: Record<string, string> = {}
    const prices: Record<string, [number, number]> = {}
    const wanted = new Set(next)
    for (const item of items) {
      if (!wanted.has(item.id)) {
        continue
      }
      if (item.provider) {
        providers[item.id] = item.provider
      }
      const tokenPriced =
        item.price_unit === 'tokens' ||
        (item.price_unit == null &&
          item.input_price !== null &&
          item.output_price !== null)
      if (tokenPriced && item.input_price !== null && item.output_price !== null) {
        prices[item.id] = [item.input_price, item.output_price]
      }
    }
    return { providers, prices }
  }

  function changeSelection(next: string[]): void {
    onChange(next, selectionMeta(next))
  }

  function toggleChat(id: string): void {
    if (selected.has(id)) {
      changeSelection(selectedModels.filter((item) => item !== id))
      return
    }
    changeSelection([...selectedModels, id])
  }

  function toggleList(id: string, list: string[], handler?: (ids: string[]) => void): void {
    if (!handler) {
      return
    }
    const current = new Set(list)
    handler(current.has(id) ? list.filter((item) => item !== id) : [...list, id])
  }

  function toggle(item: DiscoveredModel): void {
    const pool = discoveryPool(discoveryCategory5(item))
    if (pool === 'text') {
      toggleChat(item.id)
    } else if (pool === 'images') {
      toggleList(item.id, selectedImageModels, onImageModelsChange)
    } else if (pool === 'videos') {
      toggleList(item.id, selectedVideoModels, onVideoModelsChange)
    } else if (pool === 'audio') {
      toggleList(item.id, selectedSpeechModels, onSpeechModelsChange)
    }
  }

  /** Currently filtered togglable models, routed into each category list. */
  function selectAll(): void {
    const chatSet = new Set(selectedModels)
    const imageSet = new Set(selectedImageModels)
    const videoSet = new Set(selectedVideoModels)
    const speechSet = new Set(selectedSpeechModels)
    for (const item of sorted) {
      const pool = discoveryPool(discoveryCategory5(item))
      if (pool === 'text') {
        chatSet.add(item.id)
      } else if (pool === 'images') {
        imageSet.add(item.id)
      } else if (pool === 'videos') {
        videoSet.add(item.id)
      } else if (pool === 'audio') {
        speechSet.add(item.id)
      }
    }
    const nextChat = Array.from(chatSet)
    changeSelection(nextChat)
    onImageModelsChange?.(Array.from(imageSet))
    onVideoModelsChange?.(Array.from(videoSet))
    onSpeechModelsChange?.(Array.from(speechSet))
  }

  function clearAll(): void {
    const remove = new Set(
      sorted.filter((item) => discoveryPool(discoveryCategory5(item)) !== null).map((item) => item.id),
    )
    const nextChat = selectedModels.filter((id) => !remove.has(id))
    changeSelection(nextChat)
    onImageModelsChange?.(selectedImageModels.filter((id) => !remove.has(id)))
    onVideoModelsChange?.(selectedVideoModels.filter((id) => !remove.has(id)))
    onSpeechModelsChange?.(selectedSpeechModels.filter((id) => !remove.has(id)))
  }

  function priceLabel(item: DiscoveredModel): string | null {
    const tokenPriced =
      item.price_unit === 'tokens' ||
      (item.price_unit == null && (item.input_price !== null || item.output_price !== null))
    if (tokenPriced) {
      if (item.input_price !== null || item.output_price !== null) {
        return t('providers.form.discoverPrice', {
          input: item.input_price === null ? '—' : formatNumber(item.input_price),
          output: item.output_price === null ? '—' : formatNumber(item.output_price),
        })
      }
    }
    const range = rangeText(item.price_from, item.price_to)
    if (!range) {
      return null
    }
    if (item.price_unit === 'image') {
      return t('providers.form.discoverPriceImage', { price: range })
    }
    if (item.price_unit === 'second') {
      return t('providers.form.discoverPriceSecond', { price: range })
    }
    if (item.price_unit === 'minute') {
      return t('providers.form.discoverPriceMinute', { price: range })
    }
    if (item.price_unit === 'characters') {
      return t('providers.form.discoverPriceCharacters', { price: range })
    }
    if (item.price_unit === 'request') {
      const free = item.price_from === 0 || item.price_to === 0
      return free
        ? t('providers.form.discoverPriceFree')
        : t('providers.form.discoverPriceRequest', { price: range })
    }
    return range
  }

  async function loadModels(): Promise<void> {
    if (!canLoad || loading) {
      return
    }
    setLoading(true)
    setError(null)
    try {
      const result = discovery
        ? await discovery()
        : await providerProfilesApi.discoverModels({
            base_url: trimmedBase || null,
            api_key: apiKey.trim() || undefined,
            proxy_url: proxyUrl.trim() || undefined,
            rub_per_usd: rubPerUsd,
            profile_id: profile?.id,
          })
      const discovered = result.items?.length
        ? result.items
        : result.models.map((id) => ({
            id,
            provider: null,
            category: 'chat',
            selectable: true,
            price_unit: null,
            input_price: null,
            output_price: null,
            price_from: null,
            price_to: null,
            inputs: ['text'],
            outputs: ['text'],
          }))
      setItems(discovered)
      setLoaded(true)
      onPriceCurrencyChange?.(result.price_currency ?? null)
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setLoading(false)
    }
  }

  type RowGroup = {
    key: DiscoveryCategory5 | 'other'
    label: string
    togglable: boolean
    items: DiscoveredModel[]
  }

  const groupDefs: RowGroup[] = [
    ...DISCOVERY_CATEGORY5_ORDER.map((cat) => ({
      key: cat,
      label: t(discoveryCategory5Key(cat)),
      togglable: discoveryPool(cat) !== null,
      items: [] as DiscoveredModel[],
    })),
    {
      key: 'other' as const,
      label: t('providers.form.categoryOther'),
      togglable: false,
      items: [] as DiscoveredModel[],
    },
  ]

  for (const item of sorted) {
    const cat = discoveryCategory5(item)
    const group = groupDefs.find((entry) => entry.key === cat) ?? groupDefs[groupDefs.length - 1]
    group?.items.push(item)
  }
  const nonEmptyGroups = groupDefs.filter((group) => group.items.length > 0)

  function isChecked(item: DiscoveredModel): boolean {
    const pool = discoveryPool(discoveryCategory5(item))
    if (pool === 'images') {
      return imageSelected.has(item.id)
    }
    if (pool === 'videos') {
      return videoSelected.has(item.id)
    }
    if (pool === 'audio') {
      return speechSelected.has(item.id)
    }
    return selected.has(item.id)
  }

  return (
    <div className="space-y-2 rounded-xl border border-line bg-app/40 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="text-sm font-medium text-content">
            {t('providers.form.discoverTitle')}
          </p>
          <p className="mt-0.5 text-xs leading-5 text-content-muted">
            {canLoad
              ? t('providers.form.discoverHint')
              : (noCredentialsHint ?? t('providers.form.discoverNeedsCredentials'))}
          </p>
        </div>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          loading={loading}
          disabled={!canLoad || loading}
          onClick={() => void loadModels()}
        >
          {loading ? t('providers.form.discovering') : t('providers.form.discoverButton')}
        </Button>
      </div>

      {error ? (
        <p
          role="alert"
          className="flex items-start gap-2 rounded-lg border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-200"
        >
          <AlertIcon className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{error}</span>
        </p>
      ) : null}

      {loaded ? (
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-content-muted">
            <span>
              {t('providers.form.discoverCount', {
                count: category === 'all' ? visibleItems.length : filtered.length,
              })}{' '}
              · {t('providers.form.discoverSelected', { count: totalSelected })}
            </span>
            <div className={SEGMENT_CONTAINER}>
              <button
                type="button"
                aria-pressed={!showAll}
                onClick={() => setShowAll(false)}
                className={segmentClass(!showAll)}
              >
                {t('providers.form.discoverOnlyChat')}
              </button>
              <button
                type="button"
                aria-pressed={showAll}
                onClick={() => setShowAll(true)}
                className={segmentClass(showAll)}
              >
                {t('providers.form.discoverAllModels')}
              </button>
            </div>
          </div>

          {!showAll ? (
            <p className="text-[11px] leading-5 text-content-muted">
              {t('providers.form.discoverOnlyChatHint')}
            </p>
          ) : null}

          <fieldset className="flex flex-wrap items-center gap-1.5">
            <legend className="shrink-0 text-[11px] uppercase tracking-wide text-content-muted">
              {t('providers.form.categoryFilter')}
            </legend>
            <div className={SEGMENT_CONTAINER}>
              <button
                type="button"
                aria-pressed={category === 'all'}
                onClick={() => setCategory('all')}
                className={segmentClass(category === 'all')}
              >
                {t('providers.form.categoryAll')}
              </button>
              {DISCOVERY_CATEGORY5_ORDER.map((cat) => (
                <button
                  key={cat}
                  type="button"
                  aria-pressed={category === cat}
                  onClick={() => setCategory(cat)}
                  className={segmentClass(category === cat)}
                >
                  {t(discoveryCategory5Key(cat))}
                </button>
              ))}
            </div>
          </fieldset>

          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-1.5">
              <Button
                type="button"
                size="sm"
                variant="secondary"
                onClick={selectAll}
                className="h-8 rounded-lg px-3 text-xs"
              >
                {t('providers.form.discoverSelectAll')}
              </Button>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                onClick={clearAll}
                className="h-8 rounded-lg px-3 text-xs"
              >
                {t('providers.form.discoverClear')}
              </Button>
            </div>
            <div className="flex items-center gap-1.5">
              <label
                htmlFor="model-discovery-sort"
                className="shrink-0 text-[11px] uppercase tracking-wide text-content-muted"
              >
                {t('providers.form.discoverSortLabel')}
              </label>
              <select
                id="model-discovery-sort"
                value={sortMode}
                onChange={(event) => setSortMode(event.target.value as ModelSortMode)}
                aria-label={t('providers.form.discoverSortLabel')}
                className="h-8 appearance-none rounded-lg border border-line bg-surface-muted py-0 pl-2.5 pr-7 text-xs text-content transition-colors hover:border-line focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
              >
                {MODEL_SORT_MODES.map((mode) => (
                  <option key={mode} value={mode}>
                    {t(modelSortLabelKey(mode))}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <input
            type="search"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
            placeholder={t('providers.form.discoverFilter')}
            aria-label={t('providers.form.discoverFilter')}
            className="h-8 w-full rounded-lg border border-line bg-surface/80 px-3 text-xs text-content placeholder:text-content-muted transition-colors hover:border-line focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
          />

          <div className="max-h-96 overflow-y-auto rounded-xl border border-line bg-surface/50">
            {sorted.length === 0 ? (
              <p className="px-3 py-3 text-xs text-content-muted">
                {t('providers.form.discoverEmpty')}
              </p>
            ) : (
              nonEmptyGroups.map((group) => (
                <div key={group.key}>
                  <p className="sticky top-0 z-10 border-b border-line bg-surface/95 px-3 py-1.5 text-[11px] font-semibold uppercase tracking-wide text-content-muted">
                    {group.label}
                  </p>
                  {group.items.map((item) => {
                    const price = priceLabel(item)
                    return (
                      <label
                        key={item.id}
                        className={cn(
                          'flex cursor-pointer items-center gap-2.5 border-b border-line px-3 py-2 last:border-b-0 hover:bg-elevated/[0.06]',
                          !group.togglable && 'cursor-default opacity-70',
                        )}
                      >
                        <input
                          type="checkbox"
                          checked={isChecked(item)}
                          disabled={!group.togglable}
                          onChange={() => toggle(item)}
                          className="h-4 w-4 shrink-0 rounded border-line bg-surface accent-cyan-400"
                        />
                        <span
                          className="min-w-0 flex-1 truncate font-mono text-xs text-content"
                          title={item.id}
                        >
                          {item.id}
                        </span>
                        <ModelCapabilities
                          inputs={item.inputs}
                          outputs={item.outputs}
                          className="shrink-0"
                        />
                        {item.provider ? (
                          <span className="shrink-0 text-[10px] text-content-muted">
                            {formatModelProvider(item.provider)}
                          </span>
                        ) : null}
                        <span className="shrink-0 text-[10px] text-content-muted">
                          {price ?? t('providers.form.discoverNoPrice')}
                        </span>
                      </label>
                    )
                  })}
                </div>
              ))
            )}
          </div>
        </div>
      ) : null}
    </div>
  )
}
