import { useTranslation } from 'react-i18next'
import type { ImageModel } from '../../api/types'
import {
  formatImageModelPrice,
  sortImageModelsByPrice,
} from '../../lib/imageModels'
import { ChevronDownIcon } from '../ui/Icons'

interface ImageModelSelectProps {
  items: ImageModel[]
  /** Currently selected model id; null means the server default. */
  value: string | null
  loading: boolean
  error: string | null
  disabled?: boolean
  onRetry?: () => void
  onChange: (model: string | null) => void
}

/**
 * Image-model picker for the chat settings. Optional (a "default" row maps to
 * null → server default), cheap models first, unpriced last, each row shows the
 * per-image RUB price. Loading / empty / error states render quietly.
 *
 * Styled to match the text `ModelSelect` (compact inline label + narrow select)
 * so the "text model" and "image model" fields look consistent, and the closed
 * select shows the price of the currently chosen model.
 */
export function ImageModelSelect({
  items,
  value,
  loading,
  error,
  disabled = false,
  onRetry,
  onChange,
}: ImageModelSelectProps): JSX.Element {
  const { t } = useTranslation()
  const sorted = sortImageModelsByPrice(items)
  const blocked = loading || error !== null || sorted.length === 0
  const selected = value ?? ''
  // Keep showing a chosen model's name even when it is missing from the catalog
  // (e.g. a stale id) so the closed select never renders a bare empty control.
  const hasCurrent = items.some((item) => item.id === value)
  const options = hasCurrent || !value ? sorted : [{ id: value, name: value, price_rub: null }, ...sorted]

  return (
    <div className="min-w-0">
      <div className="flex min-w-0 items-center gap-1.5">
        <label
          htmlFor="image-model-select"
          className="shrink-0 text-[11px] uppercase tracking-wide text-content-muted"
        >
          {t('chat.imageModelLabel')}
        </label>
        <div className="relative min-w-0">
          <select
            id="image-model-select"
            value={selected}
            disabled={disabled || blocked}
            aria-label={t('chat.imageModelAria')}
            onChange={(event) => onChange(event.target.value || null)}
            className="h-8 w-full min-w-0 appearance-none rounded-lg border border-line bg-surface-muted py-0 pl-2.5 pr-7 text-xs text-content transition-colors hover:border-line focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-60"
          >
            {loading ? (
              <option value={selected}>{t('common.loading')}</option>
            ) : error !== null ? (
              <option value={selected}>{t('chat.imageModelUnavailable')}</option>
            ) : (
              <>
                <option value="">{t('chat.imageModelDefault')}</option>
                {options.map((item) => {
                  const price = formatImageModelPrice(item.price_rub)
                  const label = price ? `${item.name} · ${price}` : item.name
                  return (
                    <option key={item.id} value={item.id} title={price ?? undefined}>
                      {label}
                    </option>
                  )
                })}
              </>
            )}
          </select>
          <ChevronDownIcon className="pointer-events-none absolute right-1.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-content-muted" />
        </div>
      </div>

      {error ? (
        <p role="alert" className="mt-1.5 text-[11px] leading-4 text-red-200">
          {error}
          {onRetry ? (
            <button
              type="button"
              onClick={onRetry}
              className="ml-2 font-medium text-accent-soft underline underline-offset-2 hover:text-accent"
            >
              {t('chat.imageModelRetry')}
            </button>
          ) : null}
        </p>
      ) : !loading && sorted.length === 0 ? (
        <p className="mt-1.5 text-[11px] leading-4 text-content-muted">
          {t('chat.imageModelEmpty')}
        </p>
      ) : null}
    </div>
  )
}
