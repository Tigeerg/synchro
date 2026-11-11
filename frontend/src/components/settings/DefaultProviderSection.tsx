import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useAuth } from '../../auth/AuthContext'
import { selectableProviderProfiles } from '../../lib/providers'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { SparklesIcon } from '../ui/Icons'

/**
 * Pick the API provider profile used by default for new chats that have no
 * provider of their own. Changing it persists to the user profile.
 */
export function DefaultProviderSection(): JSX.Element {
  const { t } = useTranslation()
  const { user, updateProfile } = useAuth()
  const { providerProfiles, refreshModels } = useWorkspace()
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const options = selectableProviderProfiles(
    providerProfiles,
    user?.default_provider_profile_id,
  )
  const value = user?.default_provider_profile_id ?? ''

  async function handleChange(profileId: string): Promise<void> {
    setSaving(true)
    setSaved(false)
    setError(null)
    try {
      await updateProfile({ default_provider_profile_id: profileId || null })
      // Refresh the model catalog so the workspace default model/provider reflect
      // the newly chosen default provider (BUG-003). Best-effort: model resolution
      // itself happens on the server; a refresh failure must not block saving.
      void refreshModels().catch(() => undefined)
      setSaved(true)
    } catch {
      setError(t('settings.defaultProviderError'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <section
      aria-labelledby="default-provider-title"
      className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
    >
      <div className="flex items-center gap-2">
        <SparklesIcon className="h-4 w-4 text-accent-soft" />
        <h2 id="default-provider-title" className="text-sm font-semibold text-content">
          {t('settings.defaultProviderTitle')}
        </h2>
      </div>
      <p className="mt-2 text-xs leading-5 text-content-muted">
        {t('settings.defaultProviderDescription')}
      </p>
      <select
        value={value}
        disabled={saving || options.length === 0}
        onChange={(event) => void handleChange(event.target.value)}
        aria-label={t('settings.defaultProviderTitle')}
        className="mt-3 w-full appearance-none rounded-xl border border-line bg-app/70 px-3 py-2.5 text-sm text-content outline-none transition-colors focus:border-accent/40 focus:ring-2 focus:ring-accent/30 disabled:opacity-60"
      >
        <option value="">{t('settings.defaultProviderServer')}</option>
        {options.map((profile) => (
          <option key={profile.id} value={profile.id}>
            {profile.name}
          </option>
        ))}
      </select>
      {saved ? (
        <p role="status" className="mt-2 text-xs text-content-muted">
          {t('settings.defaultProviderSaved')}
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="mt-2 text-xs text-red-200">
          {error}
        </p>
      ) : null}
    </section>
  )
}