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
    setError(null)
    setLoaded(false)
  }, [baseUrl, apiKey, kind, profile?.id])

  const filtered = useMemo(() => {
    const needle = filter.trim().toLowerCase()
    if (!needle) {
      return items
    }
    return items.filter((item) => item.id.toLowerCase().includes(needle))
  }, [filter, items])

  const selected = useMemo(() => new Set(selectedModels), [selectedModels])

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
      if (item.input_price !== null && item.output_price !== null) {
        prices[item.id] = [item.input_price, item.output_price]
      }
    }
    return { providers, prices }
  }

  function changeSelection(next: string[]): void {
    onChange(next, selectionMeta(next))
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
            input_price: null,
            output_price: null,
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
    <div className="space-y-2 rounded-xl border border-white/[0.07] bg-ink-950/40 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="text-sm font-medium text-slate-200">
            {t('providers.form.discoverTitle')}
          </p>
          <p className="mt-0.5 text-xs leading-5 text-slate-500">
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
              {t('providers.form.discoverCount', { count: items.length })} ·{' '}
              {t('providers.form.discoverSelected', { count: selectedModels.length })}
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => changeSelection(items.map((item) => item.id))}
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
          </div>

          <input
            type="search"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
            placeholder={t('providers.form.discoverFilter')}
            aria-label={t('providers.form.discoverFilter')}
            className={cn(controlClassName, 'h-9')}
          />

          <div className="max-h-56 overflow-y-auto rounded-xl border border-white/[0.06] bg-ink-900/50">
            {filtered.length === 0 ? (
              <p className="px-3 py-3 text-xs text-slate-500">
                {t('providers.form.discoverEmpty')}
              </p>
            ) : (
              filtered.map((item) => (
                <label
                  key={item.id}
                  className="flex cursor-pointer items-center gap-2.5 border-b border-white/[0.04] px-3 py-2 last:border-b-0 hover:bg-white/[0.03]"
                >
                  <input
                    type="checkbox"
                    checked={selected.has(item.id)}
                    onChange={() => toggle(item.id)}
                    className="h-4 w-4 shrink-0 rounded border-white/20 bg-ink-900 accent-cyan-400"
                  />
                  <span className="min-w-0 flex-1 truncate font-mono text-xs text-slate-200" title={item.id}>
                    {item.id}
                  </span>
                  {item.provider ? (
                    <span className="shrink-0 rounded-md border border-white/[0.06] bg-white/[0.03] px-1.5 py-0.5 text-[10px] text-slate-400">
                      {formatModelProvider(item.provider)}
                    </span>
                  ) : null}
                  {item.input_price !== null && item.output_price !== null ? (
                    <span className="shrink-0 text-[10px] text-slate-500">
                      {t('providers.form.discoverPrice', {
                        input: formatNumber(item.input_price),
                        output: formatNumber(item.output_price),
                      })}
                    </span>
                  ) : null}
                </label>
              ))
            )}
          </div>
        </div>
      ) : null}
    </div>
  )
}
