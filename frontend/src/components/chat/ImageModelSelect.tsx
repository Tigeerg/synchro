import { useTranslation } from 'react-i18next'
import type { ImageModel } from '../../api/types'
import { cn } from '../../lib/cn'
import {
  formatImageModelPrice,
  sortImageModelsByPrice,
} from '../../lib/imageModels'
import { controlClassName } from '../ui/Input'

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

  return (
    <div className="space-y-1.5">
      <label
        htmlFor="image-model-select"
        className="block text-sm font-medium text-content"
      >
        {t('chat.imageModelLabel')}
      </label>
      <select
        id="image-model-select"
        value={selected}
        disabled={disabled || blocked}
        aria-label={t('chat.imageModelAria')}
        onChange={(event) => onChange(event.target.value || null)}
        className={cn(controlClassName, 'h-11 py-0')}
      >
        {loading ? (
          <option value={selected}>{t('common.loading')}</option>
        ) : error !== null ? (
          <option value={selected}>{t('chat.imageModelUnavailable')}</option>
        ) : (
          <>
            <option value="">{t('chat.imageModelDefault')}</option>
            {sorted.map((item) => {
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

      {error ? (
        <p role="alert" className="text-[11px] leading-4 text-red-200">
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
        <p className="text-[11px] leading-4 text-content-muted">
          {t('chat.imageModelEmpty')}
        </p>
      ) : null}
    </div>
  )
}