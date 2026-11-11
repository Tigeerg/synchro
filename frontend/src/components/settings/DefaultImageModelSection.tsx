import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { imageModelsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { ImageModel } from '../../api/types'
import { useAuth } from '../../auth/AuthContext'
import { formatImageModelPrice, sortImageModelsByPrice } from '../../lib/imageModels'
import { SparklesIcon } from '../ui/Icons'

/**
 * Pick the image model used by default for new chats that have no image model
 * of their own. Changing it persists to the user profile. The model catalog is
 * loaded from the user's default provider profile (falling back to the global
 * catalog when none is set).
 */
export function DefaultImageModelSection(): JSX.Element {
  const { t } = useTranslation()
  const { user, updateProfile } = useAuth()
  const [items, setItems] = useState<ImageModel[]>([])
  const [loading, setLoading] = useState(true)
  const [catalogError, setCatalogError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)

  const providerProfileId = user?.default_provider_profile_id ?? null
  const value = user?.default_image_model ?? ''

  function load(): void {
    setLoading(true)
    setCatalogError(null)
    imageModelsApi
      .list(providerProfileId)
      .then((result) => {
        setItems(result.items)
        setLoading(false)
      })
      .catch((error: unknown) => {
        setItems([])
        setLoading(false)
        setCatalogError(toUserMessage(error))
      })
  }

  useEffect(() => {
    load()
    // Re-load only when the provider the catalog belongs to changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [providerProfileId])

  const sorted = sortImageModelsByPrice(items)
  const blocked = saving || loading || catalogError !== null || sorted.length === 0

  async function handleChange(modelId: string): Promise<void> {
    setSaving(true)
    setSaved(false)
    setSaveError(null)
    try {
      await updateProfile({ default_image_model: modelId || null })
      setSaved(true)
    } catch {
      setSaveError(t('settings.defaultImageModelError'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <section
      aria-labelledby="default-image-model-title"
      className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
    >
      <div className="flex items-center gap-2">
        <SparklesIcon className="h-4 w-4 text-accent-soft" />
        <h2 id="default-image-model-title" className="text-sm font-semibold text-content">
          {t('settings.defaultImageModelTitle')}
        </h2>
      </div>
      <p className="mt-2 text-xs leading-5 text-content-muted">
        {t('settings.defaultImageModelDescription')}
      </p>
      <select
        value={value}
        disabled={blocked}
        onChange={(event) => void handleChange(event.target.value)}
        aria-label={t('settings.defaultImageModelTitle')}
        className="mt-3 w-full appearance-none rounded-xl border border-line bg-app/70 px-3 py-2.5 text-sm text-content outline-none transition-colors focus:border-accent/40 focus:ring-2 focus:ring-accent/30 disabled:opacity-60"
      >
        <option value="">{t('settings.defaultImageModelGlobal')}</option>
        {sorted.map((item) => {
          const price = formatImageModelPrice(item.price_rub)
          const label = price ? `${item.name} · ${price}` : item.name
          return (
            <option key={item.id} value={item.id} title={price ?? undefined}>
              {label}
            </option>
          )
        })}
      </select>
      {loading ? (
        <p role="status" className="mt-2 text-xs text-content-muted">
          {t('common.loading')}
        </p>
      ) : catalogError !== null ? (
        <p role="alert" className="mt-2 text-xs text-red-200">
          {catalogError}
          <button
            type="button"
            onClick={load}
            className="ml-2 font-medium text-accent-soft underline underline-offset-2 hover:text-accent"
          >
            {t('chat.imageModelRetry')}
          </button>
        </p>
      ) : sorted.length === 0 ? (
        <p role="status" className="mt-2 text-xs text-content-muted">
          {t('chat.imageModelEmpty')}
        </p>
      ) : saved ? (
        <p role="status" className="mt-2 text-xs text-content-muted">
          {t('settings.defaultImageModelSaved')}
        </p>
      ) : null}
      {saveError ? (
        <p role="alert" className="mt-2 text-xs text-red-200">
          {saveError}
        </p>
      ) : null}
    </section>
  )
}
