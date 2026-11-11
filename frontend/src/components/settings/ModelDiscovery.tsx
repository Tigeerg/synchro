import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { providerProfilesApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  DiscoveredModel,
  ProviderKind,
  ProviderProfile,
} from '../../api/types'
import { cn } from '../../lib/cn'
import { formatNumber } from '../../lib/format'
import {
  MODEL_SORT_MODES,
  discoveryCategory,
  filterDiscoveredModels,
  modelCapability,
  modelCapabilityKey,
  modelCategoryKey,
  modelSortLabelKey,
  sortDiscoveredModels,
  type DiscoveryCategory,
  type ModelCapability,
  type ModelSortMode,
} from '../../lib/modelDiscovery'
import { formatModelProvider } from '../../lib/providers'
import { Button } from '../ui/Button'
import { AlertIcon } from '../ui/Icons'
import { controlClassName } from '../ui/Input'

export interface ModelSelectionMeta {
  providers: Record<string, string>
  prices: Record<string, [number, number]>
}

interface ModelDiscoveryProps {
  kind: ProviderKind
  baseUrl: string
  apiKey: string
  profile: ProviderProfile | null
  selectedModels: string[]
  onChange: (models: string[], meta: ModelSelectionMeta) => void
  /** Category-specific selections (Step 2.6.12), routed by discovery category. */
  selectedImageModels?: string[]
  onImageModelsChange?: (ids: string[]) => void
  selectedVideoModels?: string[]
  onVideoModelsChange?: (ids: string[]) => void
  selectedSpeechModels?: string[]
  onSpeechModelsChange?: (ids: string[]) => void
}

const CAPABILITY_OPTIONS: ModelCapability[] = ['text', 'multimodal', 'image']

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
  profile,
  selectedModels,
  onChange,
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
  const [capability, setCapability] = useState<ModelCapability | 'all'>('all')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)

  const trimmedBase = baseUrl.trim()
  const canLoad =
    kind === 'openai_compatible' &&
    Boolean(trimmedBase) &&
    (Boolean(apiKey.trim()) || Boolean(profile?.has_key))

  useEffect(() => {
    setItems([])
    setFilter('')
    setShowAll(false)
    setCapability('all')
    setError(null)
    setLoaded(false)
  }, [baseUrl, apiKey, kind, profile?.id])

  const visibleItems = useMemo(() => filterDiscoveredModels(items, showAll), [items, showAll])

  const filtered = useMemo(() => {
    const needle = filter.trim().toLowerCase()
    // When a concrete capability is chosen (e.g. "Генерация изображений"), search
    // ALL discovered models — image models are not chat-selectable, so applying
    // the "chat only" toggle first would hide them and show "nothing found".
    // The chat-only toggle only governs the default "all capabilities" view.
    const base = capability === 'all' ? filterDiscoveredModels(items, showAll) : items
    return base.filter((item) => {
      if (capability !== 'all' && modelCapability(item) !== capability) {
        return false
      }
      if (!needle) {
        return true
      }
      return item.id.toLowerCase().includes(needle)
    })
  }, [filter, items, showAll, capability])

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
    const cat = discoveryCategory(item)
    if (cat === 'chat') {
      toggleChat(item.id)
    } else if (cat === 'images') {
      toggleList(item.id, selectedImageModels, onImageModelsChange)
    } else if (cat === 'videos') {
      toggleList(item.id, selectedVideoModels, onVideoModelsChange)
    } else if (cat === 'speech') {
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
      const cat = discoveryCategory(item)
      if (cat === 'chat') {
        chatSet.add(item.id)
      } else if (cat === 'images') {
        imageSet.add(item.id)
      } else if (cat === 'videos') {
        videoSet.add(item.id)
      } else if (cat === 'speech') {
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
      sorted.filter((item) => discoveryCategory(item) !== null).map((item) => item.id),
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

  function categoryLabel(item: DiscoveredModel): string | null {
    const key = modelCategoryKey(item)
    if (!key) {
      return null
    }
    const translated = t(key)
    return translated === key ? (item.category ?? null) : translated
  }

  async function loadModels(): Promise<void> {
    if (!canLoad || loading) {
      return
    }
    setLoading(true)
    setError(null)
    try {
      const result = await providerProfilesApi.discoverModels({
        base_url: trimmedBase || null,
        api_key: apiKey.trim() || undefined,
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
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setLoading(false)
    }
  }

  type RowGroup = {
    key: DiscoveryCategory | 'other'
    label: string
    togglable: boolean
    items: DiscoveredModel[]
  }

  const groupDefs: RowGroup[] = [
    { key: 'chat', label: t('providers.form.categoryText'), togglable: true, items: [] },
    { key: 'images', label: t('providers.form.categoryImages'), togglable: true, items: [] },
    { key: 'videos', label: t('providers.form.categoryVideos'), togglable: true, items: [] },
    { key: 'speech', label: t('providers.form.categorySpeech'), togglable: true, items: [] },
    { key: 'other', label: t('providers.form.categoryOther'), togglable: false, items: [] },
  ]

  for (const item of sorted) {
    const cat = discoveryCategory(item)
    const group = cat ? groupDefs.find((entry) => entry.key === cat) : groupDefs[groupDefs.length - 1]
    group?.items.push(item)
  }
  const nonEmptyGroups = groupDefs.filter((group) => group.items.length > 0)

  function isChecked(item: DiscoveredModel): boolean {
    const cat = discoveryCategory(item)
    if (cat === 'images') {
      return imageSelected.has(item.id)
    }
    if (cat === 'videos') {
      return videoSelected.has(item.id)
    }
    if (cat === 'speech') {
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
              : t('providers.form.discoverNeedsCredentials')}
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
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-content-muted">
            <span>
              {t('providers.form.discoverCount', {
                count: capability === 'all' ? visibleItems.length : filtered.length,
              })}{' '}
              · {t('providers.form.discoverSelected', { count: totalSelected })}
            </span>
            <div className="flex items-center gap-1 rounded-lg border border-line p-0.5">
              <button
                type="button"
                aria-pressed={!showAll}
                onClick={() => setShowAll(false)}
                className={cn(
                  'rounded-md px-2 py-1 transition-colors',
                  !showAll ? 'bg-elevated/[0.12] text-content' : 'text-content-muted hover:text-content',
                )}
              >
                {t('providers.form.discoverOnlyChat')}
              </button>
              <button
                type="button"
                aria-pressed={showAll}
                onClick={() => setShowAll(true)}
                className={cn(
                  'rounded-md px-2 py-1 transition-colors',
                  showAll ? 'bg-elevated/[0.12] text-content' : 'text-content-muted hover:text-content',
                )}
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
              {t('providers.form.capabilityFilter')}
            </legend>
            <div className="flex flex-wrap items-center gap-1 rounded-lg border border-line p-0.5">
              <button
                type="button"
                aria-pressed={capability === 'all'}
                onClick={() => setCapability('all')}
                className={cn(
                  'rounded-md px-2 py-1 transition-colors',
                  capability === 'all'
                    ? 'bg-elevated/[0.12] text-content'
                    : 'text-content-muted hover:text-content',
                )}
              >
                {t('providers.form.capabilityAll')}
              </button>
              {CAPABILITY_OPTIONS.map((cap) => (
                <button
                  key={cap}
                  type="button"
                  aria-pressed={capability === cap}
                  onClick={() => {
                    setCapability(cap)
                    // Image/multimodal models are not chat-selectable: switching
                    // to "all models" keeps the toggle consistent with the list.
                    if (cap === 'image' || cap === 'multimodal') {
                      setShowAll(true)
                    }
                  }}
                  className={cn(
                    'rounded-md px-2 py-1 transition-colors',
                    capability === cap
                      ? 'bg-elevated/[0.12] text-content'
                      : 'text-content-muted hover:text-content',
                  )}
                >
                  {t(modelCapabilityKey(cap))}
                </button>
              ))}
            </div>
          </fieldset>

          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={selectAll}
                className="rounded-lg px-2 py-1 text-accent-soft transition-colors hover:bg-elevated/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                {t('providers.form.discoverSelectAll')}
              </button>
              <button
                type="button"
                onClick={clearAll}
                className="rounded-lg px-2 py-1 text-content-muted transition-colors hover:bg-elevated/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                {t('providers.form.discoverClear')}
              </button>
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
            className={cn(controlClassName, 'h-9')}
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
                    const category = categoryLabel(item)
                    const cap = modelCapability(item)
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
                        {cap === 'multimodal' ? (
                          <span
                            role="img"
                            aria-label={t('providers.form.seesImages')}
                            title={t('providers.form.seesImages')}
                            className="shrink-0 text-xs"
                          >
                            👁
                          </span>
                        ) : null}
                        {category ? (
                          <span className="shrink-0 rounded-md border border-line bg-elevated/[0.06] px-1.5 py-0.5 text-[10px] text-content-muted">
                            {category}
                          </span>
                        ) : null}
                        {cap === 'multimodal' || cap === 'image' ? (
                          <span
                            className={cn(
                              'shrink-0 rounded-md border px-1.5 py-0.5 text-[10px]',
                              cap === 'image'
                                ? 'border-accent/30 bg-accent/10 text-accent-soft'
                                : 'border-violet-500/30 bg-violet-500/10 text-violet-200',
                            )}
                          >
                            {t(modelCapabilityKey(cap))}
                          </span>
                        ) : null}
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
