import { useEffect, useId, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { adminApi, providerProfilesApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  PlatformProvider,
  PlatformProviderKind,
  PlatformProviderUpdate,
} from '../../api/types'
import { cn } from '../../lib/cn'
import { formatNumber } from '../../lib/format'
import { PROVIDER_KINDS, parseModelsText, providerKindKey } from '../../lib/providers'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { AlertIcon, KeyIcon, PencilIcon, PlusIcon, RefreshIcon, TrashIcon } from '../ui/Icons'
import { controlClassName, Input } from '../ui/Input'
import { Modal } from '../ui/Modal'

const KIND_CLASSES: Record<string, string> = {
  openai_compatible: 'border-accent/30 bg-accent/10 text-accent-soft',
  gemini_direct: 'border-mint/30 bg-mint/10 text-mint',
  anthropic_direct: 'border-warning/30 bg-warning/10 text-warning',
  mock: 'border-line bg-elevated/[0.06] text-content-muted',
}

/** Timestamp-aware model count label used by the card footer. */
function keyMask(hint: string | null): string {
  return `••••${hint ?? ''}`
}

/**
 * Admin tab «Ключи платформы» (Step 2.10.2, A2.1): the owner manages the
 * platform-scoped API keys that are handed out to managed/trial users. Keys
 * are only ever stored encrypted on the server; this screen never displays a
 * full key after it is saved — only the masked hint.
 */
export function AdminPlatformKeysView(): JSX.Element {
  const { t } = useTranslation()
  const [items, setItems] = useState<PlatformProvider[] | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [dialogOpen, setDialogOpen] = useState(false)
  const [editing, setEditing] = useState<PlatformProvider | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<PlatformProvider | null>(null)
  const [deleteLoading, setDeleteLoading] = useState(false)

  function load(quiet = false): void {
    if (!quiet) {
      setLoading(true)
    }
    setError(null)
    adminApi.platformProviders
      .list()
      .then((result) => {
        setItems(result.items)
        setLoading(false)
      })
      .catch((reason: unknown) => {
        setError(toUserMessage(reason))
        setLoading(false)
      })
  }

  useEffect(() => {
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  function openCreate(): void {
    setEditing(null)
    setDialogOpen(true)
  }

  function openEdit(provider: PlatformProvider): void {
    setEditing(provider)
    setDialogOpen(true)
  }

  async function handleToggle(provider: PlatformProvider): Promise<void> {
    try {
      await adminApi.platformProviders.update(provider.id, { enabled: !provider.enabled })
      load(true)
    } catch (reason: unknown) {
      setError(toUserMessage(reason))
    }
  }

  async function handleDelete(): Promise<void> {
    if (!deleteTarget) {
      return
    }
    setDeleteLoading(true)
    try {
      await adminApi.platformProviders.remove(deleteTarget.id)
      setDeleteTarget(null)
      load(true)
    } catch (reason: unknown) {
      setError(toUserMessage(reason))
      setDeleteLoading(false)
    }
  }

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-4xl space-y-4 px-3 py-5 sm:px-6 sm:py-8">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-content">{t('admin.keys.title')}</h2>
            <p className="mt-1 text-sm text-content-muted">{t('admin.keys.description')}</p>
          </div>
          <div className="flex items-center gap-2">
            <Button variant="secondary" size="sm" onClick={() => load(false)} icon={<RefreshIcon className="h-4 w-4" />}>
              {t('admin.keys.refresh')}
            </Button>
            <Button variant="primary" size="sm" onClick={openCreate} icon={<PlusIcon className="h-4 w-4" />}>
              {t('admin.keys.createButton')}
            </Button>
          </div>
        </div>

        {error ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-2xl border border-red-500/20 bg-red-500/5 px-4 py-3 text-sm text-red-200"
          >
            <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        ) : null}

        {loading && items == null ? (
          <p className="py-10 text-center text-sm text-content-muted" aria-live="polite">
            {t('admin.keys.loading')}
          </p>
        ) : items && items.length === 0 ? (
          <div className="flex flex-col items-center gap-2 rounded-2xl border border-line bg-elevated/[0.05] px-4 py-12 text-center">
            <KeyIcon className="h-8 w-8 text-content-muted" />
            <p className="text-sm text-content-muted">{t('admin.keys.empty')}</p>
          </div>
        ) : items ? (
          <ul className="space-y-3">
            {items.map((provider) => (
              <li
                key={provider.id}
                className="rounded-2xl border border-line bg-elevated/[0.05] p-4"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="flex min-w-0 flex-wrap items-center gap-2">
                    <span className="min-w-0 truncate text-sm font-semibold text-content">
                      {provider.name}
                    </span>
                    <span
                      className={cn(
                        'rounded-full border px-2 py-0.5 text-[11px] font-medium',
                        KIND_CLASSES[provider.kind] ?? KIND_CLASSES.mock,
                      )}
                    >
                      {t(providerKindKey(provider.kind))}
                    </span>
                    <span
                      className={cn(
                        'rounded-full border px-2 py-0.5 text-[11px] font-medium',
                        provider.enabled
                          ? 'border-mint/30 bg-mint/10 text-mint'
                          : 'border-line bg-elevated/[0.06] text-content-muted',
                      )}
                    >
                      {provider.enabled ? t('admin.keys.enabled') : t('admin.keys.disabled')}
                    </span>
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                    <label className="flex cursor-pointer items-center gap-2">
                      <input
                        type="checkbox"
                        checked={provider.enabled}
                        onChange={() => void handleToggle(provider)}
                        aria-label={t('admin.keys.enableAria', { name: provider.name })}
                        className="h-4 w-4 rounded border-line bg-surface accent-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                      />
                      <span className="hidden text-xs text-content-muted sm:inline">
                        {t('admin.keys.activeToggle')}
                      </span>
                    </label>
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => openEdit(provider)}
                      aria-label={t('admin.keys.editAria', { name: provider.name })}
                    >
                      <PencilIcon className="h-4 w-4" />
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => setDeleteTarget(provider)}
                      aria-label={t('admin.keys.deleteAria', { name: provider.name })}
                    >
                      <TrashIcon className="h-4 w-4" />
                    </Button>
                  </div>
                </div>

                <div className="mt-3 grid gap-x-4 gap-y-3 sm:grid-cols-2">
                  <div className="min-w-0">
                    <p className="text-[11px] uppercase tracking-wide text-content-muted">
                      {t('admin.keys.colUrl')}
                    </p>
                    <p className="mt-0.5 truncate text-sm text-content" title={provider.base_url ?? undefined}>
                      {provider.base_url || t('admin.keys.noUrl')}
                    </p>
                  </div>
                  <div className="min-w-0">
                    <p className="text-[11px] uppercase tracking-wide text-content-muted">
                      {t('admin.keys.colKey')}
                    </p>
                    <p className="mt-0.5 truncate font-mono text-sm text-content-muted">
                      {provider.has_key
                        ? keyMask(provider.api_key_hint)
                        : t('admin.keys.keyNotSet')}
                    </p>
                  </div>
                  <div className="min-w-0">
                    <p className="text-[11px] uppercase tracking-wide text-content-muted">
                      {t('admin.keys.colModels')}
                    </p>
                    <p className="mt-0.5 truncate text-sm text-content">
                      {provider.models.length > 0
                        ? provider.models.slice(0, 4).join(', ') +
                          (provider.models.length > 4
                            ? ` +${formatNumber(provider.models.length - 4)}`
                            : '')
                        : t('admin.keys.noModels')}
                    </p>
                  </div>
                  <div className="min-w-0">
                    <p className="text-[11px] uppercase tracking-wide text-content-muted">
                      {t('admin.keys.colDefaultModel')}
                    </p>
                    <p className="mt-0.5 truncate font-mono text-sm text-content">
                      {provider.default_model || '—'}
                    </p>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        ) : null}
      </div>

      <PlatformKeyDialog
        open={dialogOpen}
        provider={editing}
        onClose={() => setDialogOpen(false)}
        onSaved={() => load(true)}
      />

      <ConfirmDialog
        open={deleteTarget != null}
        title={t('admin.keys.deleteTitle')}
        description={t('admin.keys.deleteDescription', { name: deleteTarget ? deleteTarget.name : '' })}
        confirmLabel={t('admin.keys.deleteConfirm')}
        danger
        loading={deleteLoading}
        onConfirm={() => void handleDelete()}
        onClose={() => setDeleteTarget(null)}
      />
    </div>
  )
}

interface PlatformKeyDialogProps {
  open: boolean
  provider: PlatformProvider | null
  onClose: () => void
  onSaved: () => void
}

function PlatformKeyDialog({
  open,
  provider,
  onClose,
  onSaved,
}: PlatformKeyDialogProps): JSX.Element {
  const { t } = useTranslation()
  const formId = useId()
  const isEdit = provider !== null
  const [name, setName] = useState('')
  const [kind, setKind] = useState<PlatformProviderKind>('openai_compatible')
  const [baseUrl, setBaseUrl] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [modelsText, setModelsText] = useState('')
  const [defaultModel, setDefaultModel] = useState('')
  const [enabled, setEnabled] = useState(true)
  const [discovering, setDiscovering] = useState(false)
  const [discoverError, setDiscoverError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  const models = parseModelsText(modelsText)

  useEffect(() => {
    if (!open) {
      return
    }
    setName(provider?.name ?? '')
    setKind(provider?.kind ?? 'openai_compatible')
    setBaseUrl(provider?.base_url ?? '')
    setApiKey('')
    setModelsText(provider?.models?.join('\n') ?? '')
    setDefaultModel(provider?.default_model ?? '')
    setEnabled(provider?.enabled ?? true)
    setDiscovering(false)
    setDiscoverError(null)
    setError(null)
    setLoading(false)
  }, [open, provider])

  function maskedPlaceholder(): string {
    if (isEdit && provider?.has_key) {
      return keyMask(provider.api_key_hint)
    }
    return t('admin.keys.form.apiKeyPlaceholder')
  }

  async function handleDiscover(): Promise<void> {
    if (discovering) {
      return
    }
    const hasCreds = Boolean(baseUrl.trim()) && (Boolean(apiKey.trim()) || Boolean(provider?.has_key))
    if (!hasCreds) {
      setDiscoverError(t('admin.keys.form.discoverNeedsCredentials'))
      return
    }
    setDiscovering(true)
    setDiscoverError(null)
    try {
      const result = await providerProfilesApi.discoverModels({
        base_url: baseUrl.trim() || null,
        api_key: apiKey.trim() || undefined,
      })
      const ids = result.items?.length
        ? result.items
            .filter((item) => {
              const category = item.category ?? ''
              return category === '' || category === 'chat' || category === 'text'
            })
            .map((item) => item.id)
        : result.models
      const unique = Array.from(new Set(ids))
      setModelsText(unique.join('\n'))
      setDefaultModel((current) => current || (unique[0] ?? ''))
    } catch (caught) {
      setDiscoverError(toUserMessage(caught))
    } finally {
      setDiscovering(false)
    }
  }

  function validate(): { name: boolean; baseUrl: string | null; models: boolean; apiKey: boolean } {
    const trimmedBase = baseUrl.trim()
    let baseUrlError: string | null = null
    if (kind === 'openai_compatible' && !trimmedBase) {
      baseUrlError = t('admin.keys.form.baseUrlRequired')
    } else if (trimmedBase && !/^https?:\/\//i.test(trimmedBase)) {
      baseUrlError = t('admin.keys.form.baseUrlInvalid')
    }
    return {
      name: name.trim().length === 0,
      baseUrl: baseUrlError,
      models: models.length === 0,
      apiKey: !isEdit && apiKey.trim().length === 0,
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    if (loading) {
      return
    }
    const next = validate()
    setError(next.name || next.baseUrl || next.models || next.apiKey ? t('admin.keys.form.invalid') : null)
    if (next.name || next.baseUrl || next.models || next.apiKey) {
      return
    }
    setLoading(true)
    setError(null)
    try {
      const base = {
        name: name.trim(),
        kind,
        base_url: baseUrl.trim() ? baseUrl.trim() : null,
        models,
        default_model: defaultModel.trim() || (models[0] ?? ''),
        enabled,
      }
      if (isEdit && provider) {
        const update: PlatformProviderUpdate = base
        if (apiKey.trim()) {
          update.api_key = apiKey.trim()
        }
        await adminApi.platformProviders.update(provider.id, update)
      } else {
        await adminApi.platformProviders.create({ ...base, api_key: apiKey.trim() })
      }
      onSaved()
      onClose()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setLoading(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={() => {
        if (!loading) {
          onClose()
        }
      }}
      title={isEdit ? t('admin.keys.form.editTitle') : t('admin.keys.form.createTitle')}
      description={isEdit ? t('admin.keys.form.editDescription') : t('admin.keys.form.createDescription')}
      size="lg"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={loading}>
            {t('common.cancel')}
          </Button>
          <Button type="submit" form={formId} variant="primary" loading={loading}>
            {isEdit ? t('admin.keys.form.save') : t('admin.keys.form.create')}
          </Button>
        </>
      }
    >
      <form id={formId} className="space-y-4" onSubmit={(event) => void handleSubmit(event)} noValidate>
        <div className="flex items-start gap-2 rounded-xl border border-accent/15 bg-accent/[0.05] px-3 py-2.5">
          <KeyIcon className="mt-0.5 h-4 w-4 shrink-0 text-accent-soft" />
          <p className="text-xs leading-5 text-content-muted">{t('admin.keys.form.keySecurity')}</p>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <Input
            label={t('admin.keys.form.nameLabel')}
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder={t('admin.keys.form.namePlaceholder')}
            maxLength={120}
            autoComplete="off"
          />

          <div className="space-y-1.5">
            <label htmlFor={`${formId}-kind`} className="block text-sm font-medium text-content">
              {t('admin.keys.form.kindLabel')}
            </label>
            <select
              id={`${formId}-kind`}
              value={kind}
              onChange={(event) => setKind(event.target.value as PlatformProviderKind)}
              className={cn(controlClassName, 'h-11 py-0')}
            >
              {PROVIDER_KINDS.map((value) => (
                <option key={value} value={value}>
                  {t(providerKindKey(value))}
                </option>
              ))}
            </select>
          </div>
        </div>

        <Input
          label={t('admin.keys.form.baseUrlLabel')}
          value={baseUrl}
          onChange={(event) => setBaseUrl(event.target.value)}
          placeholder={t('admin.keys.form.baseUrlPlaceholder')}
          hint={t('admin.keys.form.baseUrlHint')}
          inputMode="url"
          maxLength={500}
          autoComplete="off"
        />

        <Input
          label={t('admin.keys.form.apiKeyLabel')}
          type="password"
          value={apiKey}
          onChange={(event) => setApiKey(event.target.value)}
          placeholder={maskedPlaceholder()}
          hint={
            isEdit
              ? t('admin.keys.form.apiKeyEditHint')
              : t('admin.keys.form.apiKeyCreateHint')
          }
          autoComplete="new-password"
        />

        <div className="space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <label htmlFor={`${formId}-models`} className="block text-sm font-medium text-content">
              {t('admin.keys.form.modelsLabel')}
            </label>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              loading={discovering}
              onClick={() => void handleDiscover()}
            >
              {discovering ? t('admin.keys.form.discovering') : t('admin.keys.form.discoverButton')}
            </Button>
          </div>
          <textarea
            id={`${formId}-models`}
            value={modelsText}
            onChange={(event) => setModelsText(event.target.value)}
            placeholder={t('admin.keys.form.modelsPlaceholder')}
            rows={4}
            className={cn(controlClassName, 'min-h-[96px] resize-y font-mono text-xs')}
          />
          <p className="text-xs text-content-muted">{t('admin.keys.form.modelsHint')}</p>
          {discoverError ? (
            <p role="alert" className="text-xs text-red-200">
              {discoverError}
            </p>
          ) : null}
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor={`${formId}-default-model`}
            className="block text-sm font-medium text-content"
          >
            {t('admin.keys.form.defaultModelLabel')}
          </label>
          <input
            id={`${formId}-default-model`}
            list={`${formId}-models-list`}
            value={defaultModel}
            onChange={(event) => setDefaultModel(event.target.value)}
            placeholder={t('admin.keys.form.defaultModelPlaceholder')}
            className={controlClassName}
            autoComplete="off"
          />
          <datalist id={`${formId}-models-list`}>
            {models.map((model) => (
              <option key={model} value={model} />
            ))}
          </datalist>
          <p className="text-xs text-content-muted">{t('admin.keys.form.defaultModelHint')}</p>
        </div>

        <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-line bg-app/40 px-3 py-2.5">
          <input
            type="checkbox"
            checked={enabled}
            onChange={(event) => setEnabled(event.target.checked)}
            className="mt-0.5 h-4 w-4 shrink-0 rounded border-line bg-surface accent-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          />
          <span className="min-w-0">
            <span className="block text-sm text-content">{t('admin.keys.form.enabledLabel')}</span>
            <span className="mt-0.5 block text-xs leading-5 text-content-muted">
              {t('admin.keys.form.enabledHint')}
            </span>
          </span>
        </label>

        {error ? (
          <p
            role="alert"
            className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
          >
            <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </p>
        ) : null}
      </form>
    </Modal>
  )
}
