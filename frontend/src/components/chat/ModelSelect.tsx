import { useTranslation } from 'react-i18next'
import type { Model } from '../../api/types'
import { formatModelProvider } from '../../lib/providers'
import { formatModelPrice } from '../../lib/modelDiscovery'
import { ChevronDownIcon } from '../ui/Icons'

interface ModelSelectProps {
  models: Model[]
  value: string
  loading: boolean
  disabled?: boolean
  onChange: (model: string) => void
}

export function ModelSelect({
  models,
  value,
  loading,
  disabled = false,
  onChange,
}: ModelSelectProps): JSX.Element {
  const { t } = useTranslation()
  const hasCurrent = models.some((model) => model.id === value)
  const options = hasCurrent || !value ? models : [{ id: value, name: value, provider: '' }, ...models]
  const hasAnyPrice = options.some(
    (model) => formatModelPrice(model.input_price, model.output_price) !== null,
  )

  return (
    <div className="flex min-w-0 items-center gap-1.5">
      <label htmlFor="model-select" className="shrink-0 text-[11px] uppercase tracking-wide text-slate-400">
        {t('chat.modelLabel')}
      </label>
      <div className="relative min-w-0">
        <select
          id="model-select"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          disabled={disabled || loading || options.length === 0}
          aria-label={t('chat.modelAria')}
          title={hasAnyPrice ? t('chat.modelPriceHint') : undefined}
          className="h-8 w-full min-w-0 appearance-none rounded-lg border border-white/[0.14] bg-ink-850 py-0 pl-2.5 pr-7 text-xs text-slate-200 transition-colors hover:border-white/15 focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-60"
        >
          {options.length === 0 ? (
            <option value={value}>{loading ? t('common.loading') : value}</option>
          ) : null}
          {options.map((model) => {
            const provider = model.provider ? formatModelProvider(model.provider) : ''
            const price = formatModelPrice(model.input_price, model.output_price)
            const label = [model.name, provider, price].filter(Boolean).join(' · ')
            return (
              <option
                key={model.id}
                value={model.id}
                title={price ? t('chat.modelPriceHint') : undefined}
              >
                {label}
              </option>
            )
          })}
        </select>
        <ChevronDownIcon className="pointer-events-none absolute right-1.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
      </div>
    </div>
  )
}
