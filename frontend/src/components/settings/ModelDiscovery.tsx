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
  filterDiscoveredModels,
  isSelectableModel,
  modelCategoryKey,
  modelSortLabelKey,
  sortDiscoveredModels,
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
  profile,
  selectedModels,
  onChange,
}: ModelDiscoveryProps): JSX.Element | null {
  const { t } = useTranslation()
  const [items, setItems] = useState<DiscoveredModel[]>([])
  const [filter, setFilter] = useState('')
  const [showAll, setShowAll] = useState(false)
  const [sortMode, setSortMode] = useState<ModelSortMode>('name')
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
    setError(null)
    setLoaded(false)
  }, [baseUrl, apiKey, kind, profile?.id])

  const visibleItems = useMemo(() => filterDiscoveredModels(items, showAll), [items, showAll])

  const filtered = useMemo(() => {
    const needle = filter.trim().toLowerCase()
    if (!needle) {
      return visibleItems
    }
    return visibleItems.filter((item) => item.id.toLowerCase().includes(needle))
  }, [filter, visibleItems])

  const sorted = useMemo(() => sortDiscoveredModels(filtered, sortMode), [filtered, sortMode])

  const selected = useMemo(() => new Set(selectedModels), [selectedModels])
  const selectableVisible = useMemo(() => visibleItems.filter(isSelectableModel), [visibleItems])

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
          }))
      setItems(discovered)
      setLoaded(true)
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setLoading(false)
    }
  }

  function toggle(model: string): void {
    if (selected.has(model)) {
      changeSelection(selectedModels.filter((item) => item !== model))
      return
    }
    changeSelection([...selectedModels, model])
  }

  return (
    <div className="space-y-2 rounded-xl border border-white/[0.14] bg-ink-950/40 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="text-sm font-medium text-slate-200">
            {t('providers.form.discoverTitle')}
          </p>
          <p className="mt-0.5 text-xs leading-5 text-slate-400">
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
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
            <span>
              {t('providers.form.discoverCount', { count: visibleItems.length })} ·{' '}
              {t('providers.form.discoverSelected', { count: selectedModels.length })}
            </span>
            <div className="flex items-center gap-1 rounded-lg border border-white/[0.14] p-0.5">
              <button
                type="button"
                aria-pressed={!showAll}
                onClick={() => setShowAll(false)}
                className={cn(
                  'rounded-md px-2 py-1 transition-colors',
                  !showAll ? 'bg-white/[0.12] text-slate-100' : 'text-slate-400 hover:text-slate-200',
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
                  showAll ? 'bg-white/[0.12] text-slate-100' : 'text-slate-400 hover:text-slate-200',
                )}
              >
                {t('providers.form.discoverAllModels')}
              </button>
            </div>
          </div>

          {!showAll ? (
            <p className="text-[11px] leading-5 text-slate-400">
              {t('providers.form.discoverOnlyChatHint')}
            </p>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => changeSelection(selectableVisible.map((item) => item.id))}
                className="rounded-lg px-2 py-1 text-accent-soft transition-colors hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                {t('providers.form.discoverSelectAll')}
              </button>
              <button
                type="button"
                onClick={() => changeSelection([])}
                className="rounded-lg px-2 py-1 text-slate-400 transition-colors hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                {t('providers.form.discoverClear')}
              </button>
            </div>
            <div className="flex items-center gap-1.5">
              <label
                htmlFor="model-discovery-sort"
                className="shrink-0 text-[11px] uppercase tracking-wide text-slate-400"
              >
                {t('providers.form.discoverSortLabel')}
              </label>
              <select
                id="model-discovery-sort"
                value={sortMode}
                onChange={(event) => setSortMode(event.target.value as ModelSortMode)}
                aria-label={t('providers.form.discoverSortLabel')}
                className="h-8 appearance-none rounded-lg border border-white/[0.14] bg-ink-850 py-0 pl-2.5 pr-7 text-xs text-slate-200 transition-colors hover:border-white/15 focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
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

          <div className="max-h-64 overflow-y-auto rounded-xl border border-white/[0.14] bg-ink-900/50">
            {sorted.length === 0 ? (
              <p className="px-3 py-3 text-xs text-slate-400">
                {t('providers.form.discoverEmpty')}
              </p>
            ) : (
              sorted.map((item) => {
                const selectable = isSelectableModel(item)
                const price = priceLabel(item)
                const category = categoryLabel(item)
                return (
                  <label
                    key={item.id}
                    className={cn(
                      'flex cursor-pointer items-center gap-2.5 border-b border-white/[0.10] px-3 py-2 last:border-b-0 hover:bg-white/[0.06]',
                      !selectable && 'cursor-default opacity-70',
                    )}
                  >
                    <input
                      type="checkbox"
                      checked={selected.has(item.id)}
                      disabled={!selectable}
                      onChange={() => toggle(item.id)}
                      className="h-4 w-4 shrink-0 rounded border-white/20 bg-ink-900 accent-cyan-400"
                    />
                    <span
                      className="min-w-0 flex-1 truncate font-mono text-xs text-slate-200"
                      title={item.id}
                    >
                      {item.id}
                    </span>
                    {category ? (
                      <span className="shrink-0 rounded-md border border-white/[0.14] bg-white/[0.06] px-1.5 py-0.5 text-[10px] text-slate-400">
                        {category}
                      </span>
                    ) : null}
                    {item.provider ? (
                      <span className="shrink-0 text-[10px] text-slate-400">
                        {formatModelProvider(item.provider)}
                      </span>
                    ) : null}
                    <span className="shrink-0 text-[10px] text-slate-400">
                      {price ?? t('providers.form.discoverNoPrice')}
                    </span>
                  </label>
                )
              })
            )}
          </div>
        </div>
      ) : null}
    </div>
  )
}
