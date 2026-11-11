import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { catalogModelsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  CatalogModel,
  ModelPreference,
  ModelPreferenceCategory,
  ModelPreferences,
} from '../../api/types'
import { useAuth } from '../../auth/AuthContext'
import { formatCatalogModelPrice } from '../../lib/catalogModels'
import { cn } from '../../lib/cn'
import { SparklesIcon } from '../ui/Icons'

/** The task categories shown as rows, in display order. */
const CATEGORIES: Array<{ category: ModelPreferenceCategory; soon?: boolean }> = [
  { category: 'text' },
  { category: 'images' },
  { category: 'videos', soon: true },
  { category: 'transcriptions', soon: true },
  { category: 'speech', soon: true },
]

function categoryLabelKey(category: ModelPreferenceCategory): string {
  return `settings.modelPrefs.category.${category}`
}

/**
 * Account-level model preferences (Step 2.6.11): per task category the user
 * picks which models are available (checkboxes) and which one is used by
 * default. Video / transcriptions / speech are stubs marked "soon" but still
 * save their (empty-end) selections.
 */
export function ModelPreferencesSection(): JSX.Element {
  const { t } = useTranslation()
  return (
    <section
      aria-labelledby="model-preferences-title"
      className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
    >
      <div className="flex items-center gap-2">
        <SparklesIcon className="h-4 w-4 text-accent-soft" />
        <h2 id="model-preferences-title" className="text-sm font-semibold text-content">
          {t('settings.modelPrefs.title')}
        </h2>
      </div>
      <p className="mt-2 text-xs leading-5 text-content-muted">
        {t('settings.modelPrefs.description')}
      </p>
      <div className="mt-3 space-y-3">
        {CATEGORIES.map(({ category, soon }) => (
          <ModelPreferencesRow key={category} category={category} soon={soon} />
        ))}
      </div>
    </section>
  )
}

interface RowProps {
  category: ModelPreferenceCategory
  soon?: boolean
}

function ModelPreferencesRow({ category, soon = false }: RowProps): JSX.Element {
  const { t } = useTranslation()
  const { user, updateProfile } = useAuth()
  const providerProfileId = user?.default_provider_profile_id ?? null

  const [catalog, setCatalog] = useState<CatalogModel[]>([])
  const [loading, setLoading] = useState(true)
  const [catalogError, setCatalogError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)

  const preference: ModelPreference = user?.model_preferences?.[category] ?? {
    available: [],
    default: null,
  }
  const available = preference.available ?? []
  const defaultId = preference.default ?? null

  function load(): void {
    setLoading(true)
    setCatalogError(null)
    catalogModelsApi
      .list(category, providerProfileId)
      .then((result) => {
        setCatalog(result.items)
        setLoading(false)
      })
      .catch((error: unknown) => {
        setCatalog([])
        setLoading(false)
        setCatalogError(toUserMessage(error))
      })
  }

  useEffect(() => {
    load()
    // Reload only when the provider whose catalog we list changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [category, providerProfileId])

  async function save(next: ModelPreference): Promise<void> {
    setSaving(true)
    setSaved(false)
    setSaveError(null)
    try {
      const existing: ModelPreferences = user?.model_preferences ?? {}
      await updateProfile({ model_preferences: { ...existing, [category]: next } })
      setSaved(true)
    } catch {
      setSaveError(t('settings.modelPrefs.error'))
    } finally {
      setSaving(false)
    }
  }

  function toggle(id: string, checked: boolean): void {
    const nextAvailable = checked
      ? available.includes(id)
        ? available
        : [...available, id]
      : available.filter((item) => item !== id)
    const nextDefault = defaultId && nextAvailable.includes(defaultId) ? defaultId : null
    void save({ available: nextAvailable, default: nextDefault })
  }

  function changeDefault(value: string): void {
    void save({ available, default: value || null })
  }

  const catalogById = new Map(catalog.map((item) => [item.id, item]))
  // Default dropdown lists the checked/available models; show the id when the
  // catalog no longer has it so the closed control never renders an empty row.
  const defaultOptions = available.map((id) => ({
    id,
    name: catalogById.get(id)?.name ?? id,
  }))
  const blocked = saving || loading || catalogError !== null

  return (
    <div className="rounded-xl border border-line bg-app/40 p-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-content">{t(categoryLabelKey(category))}</h3>
        {soon ? (
          <span className="rounded-full border border-accent/30 bg-accent/10 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-accent-soft">
            {t('settings.modelPrefs.soon')}
          </span>
        ) : null}
      </div>

      {catalogError !== null ? (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <p role="alert" className="text-xs text-red-200">
            {t('settings.modelPrefs.loadError')}
          </p>
          <button
            type="button"
            onClick={load}
            className="text-xs font-medium text-accent-soft underline underline-offset-2 hover:text-accent"
          >
            {t('chat.imageModelRetry')}
          </button>
        </div>
      ) : (
        <div className="mt-2 space-y-2">
          {loading ? (
            <p role="status" className="text-xs text-content-muted">
              {t('common.loading')}
            </p>
          ) : catalog.length === 0 ? (
            <p role="status" className="text-xs text-content-muted">
              {t('settings.modelPrefs.empty')}
            </p>
          ) : (
            <>
              <p className="text-[11px] uppercase tracking-wide text-content-muted">
                {t('settings.modelPrefs.availableLabel')}
              </p>
              <ul className="space-y-1">
                {catalog.map((model) => {
                  const checked = available.includes(model.id)
                  const price = formatCatalogModelPrice(model)
                  return (
                    <li key={model.id}>
                      <label className="flex items-start gap-2 rounded-lg px-1.5 py-1 text-sm text-content transition-colors hover:bg-elevated/[0.05] focus-within:bg-elevated/[0.05]">
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={saving}
                          onChange={(event) => toggle(model.id, event.target.checked)}
                          className={cn(
                            'mt-0.5 h-4 w-4 shrink-0 rounded border-line accent-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60',
                          )}
                        />
                        <span className="min-w-0">
                          <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                            <span className="font-medium">{model.name}</span>
                            {category === 'text' && !model.vision ? (
                              <span className="text-[11px] text-content-muted">
                                {t('settings.modelPrefs.noVision')}
                              </span>
                            ) : null}
                          </span>
                          {price ? (
                            <span className="block text-[11px] text-content-muted">{price}</span>
                          ) : null}
                        </span>
                      </label>
                    </li>
                  )
                })}
              </ul>
            </>
          )}

          <div className="flex flex-wrap items-center gap-2 border-t border-line pt-2">
            <label
              htmlFor={`model-pref-default-${category}`}
              className="text-[11px] uppercase tracking-wide text-content-muted"
            >
              {t('settings.modelPrefs.defaultLabel')}
            </label>
            <select
              id={`model-pref-default-${category}`}
              value={defaultId ?? ''}
              disabled={blocked || defaultOptions.length === 0}
              onChange={(event) => changeDefault(event.target.value)}
              aria-label={`${t(categoryLabelKey(category))} · ${t('settings.modelPrefs.defaultLabel')}`}
              className="h-8 w-full min-w-0 flex-1 appearance-none rounded-lg border border-line bg-surface-muted py-0 pl-2.5 pr-7 text-xs text-content transition-colors hover:border-line focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-60"
            >
              <option value="">{t('settings.modelPrefs.global')}</option>
              {defaultOptions.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.name}
                </option>
              ))}
            </select>
          </div>

          {saved ? (
            <p role="status" className="text-xs text-content-muted">
              {t('settings.modelPrefs.saved')}
            </p>
          ) : null}
          {saveError ? (
            <p role="alert" className="text-xs text-red-200">
              {saveError}
            </p>
          ) : null}
        </div>
      )}
    </div>
  )
}
