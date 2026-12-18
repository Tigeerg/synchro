import { useTranslation } from 'react-i18next'
import type { Model } from '../../api/types'
import { formatModelProvider } from '../../lib/providers'
import { formatModelPrice } from '../../lib/modelDiscovery'
import { ChevronDownIcon } from '../ui/Icons'

interface ModelSelectProps {
  models: Model[]
  value: string
  autoRouting?: boolean
  loading: boolean
  disabled?: boolean
  onChange: (model: string) => void
}

export function ModelSelect({
  models,
  value,
  autoRouting = false,
  loading,
  disabled = false,
  onChange,
}: ModelSelectProps): JSX.Element {
  const { t } = useTranslation()
  const showAuto = autoRouting
  const concreteModels = showAuto ? models.filter((model) => model.id !== 'auto') : models
  const hasCurrent =
    (showAuto && value === 'auto') || concreteModels.some((model) => model.id === value)
  const options =
    hasCurrent || !value
      ? concreteModels
      : [{ id: value, name: value, provider: '' }, ...concreteModels]
  const hasAnyPrice = options.some(
    (model) => formatModelPrice(model.input_price, model.output_price) !== null,
  )
  const hasOptions = options.length > 0 || showAuto

  return (
    <div className="min-w-0 space-y-1">
      <div className="flex min-w-0 items-center gap-1.5">
        <label htmlFor="model-select" className="shrink-0 text-[11px] uppercase tracking-wide text-content-muted">
          {t('chat.modelLabel')}
        </label>
        <div className="relative min-w-0">
          <select
            id="model-select"
            value={value}
            onChange={(event) => onChange(event.target.value)}
            disabled={disabled || loading || !hasOptions}
            aria-label={t('chat.modelAria')}
            title={
              showAuto && value === 'auto'
                ? t('chat.modelAutoHint')
                : hasAnyPrice
                  ? t('chat.modelPriceHint')
                  : undefined
            }
            className="h-8 w-full min-w-0 appearance-none rounded-lg border border-line bg-surface-muted py-0 pl-2.5 pr-7 text-xs text-content transition-colors hover:border-line focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-60"
          >
            {showAuto ? (
              <option value="auto" title={t('chat.modelAutoHint')}>
                {t('chat.modelAuto')}
              </option>
            ) : null}
            {options.length === 0 && !showAuto ? (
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
          <ChevronDownIcon className="pointer-events-none absolute right-1.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-content-muted" />
        </div>
      </div>
      {showAuto && value === 'auto' ? (
        <p className="text-[11px] leading-4 text-content-muted">{t('chat.modelAutoHint')}</p>
      ) : null}
    </div>
  )
}
