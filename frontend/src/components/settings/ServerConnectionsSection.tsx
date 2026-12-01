import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { serverConnectionsApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { ServerConnection } from '../../api/types'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { AlertIcon, CheckIcon, KeyIcon, PlusIcon, TrashIcon } from '../ui/Icons'
import { Input } from '../ui/Input'
import { Modal } from '../ui/Modal'
import { Spinner } from '../ui/Spinner'
import { formatDateTime } from '../../lib/format'

interface FormState {
  name: string
  host: string
  port: string
  username: string
  authKind: 'key' | 'password'
  key: string
  passphrase: string
  password: string
  note: string
}

const EMPTY_FORM: FormState = {
  name: '',
  host: '',
  port: '22',
  username: 'root',
  authKind: 'key',
  key: '',
  passphrase: '',
  password: '',
  note: '',
}

/** Settings section for the owner's SSH servers (Step 3.7, S1).

  Secrets (private key / password) are entered here, sent once and stored
  encrypted server-side; the API never returns them, so nothing secret can leak
  into the chat.
*/
export function ServerConnectionsSection(): JSX.Element {
  const { t } = useTranslation()
  const [connections, setConnections] = useState<ServerConnection[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const [form, setForm] = useState<FormState>(EMPTY_FORM)
  const [creating, setCreating] = useState(false)
  const [testingId, setTestingId] = useState<string | null>(null)
  const [testResult, setTestResult] = useState<Record<string, { ok: boolean; detail: string }>>({})
  const [removeTarget, setRemoveTarget] = useState<ServerConnection | null>(null)
  const [removing, setRemoving] = useState(false)

  const load = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoading(true)
    setError(null)
    try {
      const data = await serverConnectionsApi.list(signal)
      setConnections(data.items)
    } catch (caught) {
      if (!isAbortError(caught)) {
        setError(toUserMessage(caught))
      }
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load])

  function updateField<K extends keyof FormState>(field: K, value: FormState[K]): void {
    setForm((current) => ({ ...current, [field]: value }))
  }

  async function handleCreate(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    if (creating) {
      return
    }
    const port = Number.parseInt(form.port, 10)
    if (!Number.isFinite(port) || port < 1 || port > 65535) {
      setError(t('servers.portInvalid'))
      return
    }
    setCreating(true)
    setError(null)
    try {
      await serverConnectionsApi.create({
        name: form.name.trim(),
        host: form.host.trim(),
        port,
        username: form.username.trim() || 'root',
        auth_kind: form.authKind,
        key: form.authKind === 'key' ? form.key.trim() : undefined,
        passphrase: form.authKind === 'key' && form.passphrase.trim()
          ? form.passphrase.trim()
          : undefined,
        password: form.authKind === 'password' ? form.password : undefined,
        note: form.note.trim() || undefined,
      })
      setForm(EMPTY_FORM)
      setAdding(false)
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setCreating(false)
    }
  }

  async function handleTest(connection: ServerConnection): Promise<void> {
    setTestingId(connection.id)
    setError(null)
    try {
      const result = await serverConnectionsApi.test(connection.id)
      setTestResult((current) => ({
        ...current,
        [connection.id]: { ok: result.ok, detail: result.detail },
      }))
    } catch (caught) {
      setTestResult((current) => ({
        ...current,
        [connection.id]: { ok: false, detail: toUserMessage(caught) },
      }))
    } finally {
      setTestingId(null)
    }
  }

  async function handleRemove(): Promise<void> {
    if (!removeTarget || removing) {
      return
    }
    setRemoving(true)
    setError(null)
    try {
      await serverConnectionsApi.remove(removeTarget.id)
      setRemoveTarget(null)
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setRemoving(false)
    }
  }

  return (
    <section
      aria-labelledby="servers-title"
      className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 id="servers-title" className="text-sm font-semibold text-content">
            {t('servers.title')}
          </h2>
          <p className="mt-1 text-xs leading-5 text-content-muted">{t('servers.description')}</p>
        </div>
        <Button
          variant="primary"
          size="sm"
          icon={<PlusIcon className="h-4 w-4" />}
          className="shrink-0 whitespace-nowrap"
          onClick={() => {
            setForm(EMPTY_FORM)
            setAdding(true)
          }}
        >
          {t('servers.add')}
        </Button>
      </div>

      {error ? (
        <div
          role="alert"
          className="mt-4 flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      ) : null}

      <div className="mt-5">
        {loading ? (
          <div className="flex items-center gap-2 py-3 text-sm text-content-muted">
            <Spinner size="sm" /> {t('common.loading')}
          </div>
        ) : connections.length === 0 ? (
          <div className="flex items-center gap-2 rounded-xl border border-dashed border-line px-3 py-4 text-sm text-content-muted">
            <KeyIcon className="h-4 w-4" />
            {t('servers.empty')}
          </div>
        ) : (
          <ul className="space-y-2">
            {connections.map((connection) => {
              const result = testResult[connection.id]
              return (
                <li
                  key={connection.id}
                  className="rounded-xl border border-line bg-surface/60 px-3 py-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex min-w-0 items-center gap-2">
                        <span className="truncate text-sm font-medium text-content">
                          {connection.name}
                        </span>
                        <code className="shrink-0 rounded bg-surface-muted px-1.5 py-0.5 font-mono text-[11px] text-content-muted">
                          {connection.username}@{connection.host}:{connection.port}
                        </code>
                      </div>
                      <p className="mt-1 text-[11px] text-content-muted">
                        {connection.auth_kind === 'key'
                          ? t('servers.authKey')
                          : t('servers.authPassword')}
                        {connection.auth_hint ? ` · …${connection.auth_hint}` : ''}
                        {connection.note ? ` · ${connection.note}` : ''} ·{' '}
                        {formatDateTime(connection.created_at)}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <Button
                        size="sm"
                        variant="ghost"
                        loading={testingId === connection.id}
                        onClick={() => void handleTest(connection)}
                      >
                        {t('servers.test')}
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={t('servers.remove')}
                        onClick={() => setRemoveTarget(connection)}
                      >
                        <TrashIcon className="h-4 w-4" />
                      </Button>
                    </div>
                  </div>
                  {result ? (
                    <p
                      role="status"
                      className={
                        result.ok
                          ? 'mt-2 flex items-center gap-1.5 text-xs text-mint-soft'
                          : 'mt-2 flex items-center gap-1.5 text-xs text-red-300'
                      }
                    >
                      {result.ok ? <CheckIcon className="h-3.5 w-3.5" /> : null}
                      {result.detail}
                    </p>
                  ) : null}
                </li>
              )
            })}
          </ul>
        )}
      </div>

      <Modal
        open={adding}
        onClose={() => {
          if (!creating) {
            setAdding(false)
          }
        }}
        title={t('servers.addTitle')}
        size="md"
        footer={
          <>
            <Button
              variant="ghost"
              onClick={() => setAdding(false)}
              disabled={creating}
            >
              {t('servers.addCancel')}
            </Button>
            <Button
              variant="primary"
              form="server-connection-form"
              type="submit"
              loading={creating}
              disabled={!form.name.trim() || !form.host.trim()}
            >
              {t('servers.save')}
            </Button>
          </>
        }
      >
        <form
          id="server-connection-form"
          onSubmit={(event) => void handleCreate(event)}
          className="space-y-3"
        >
          <Input
            value={form.name}
            onChange={(event) => updateField('name', event.target.value)}
            label={t('servers.fieldName')}
            placeholder={t('servers.fieldNamePlaceholder')}
            maxLength={120}
            autoFocus
            required
          />
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_6rem]">
            <Input
              value={form.host}
              onChange={(event) => updateField('host', event.target.value)}
              label={t('servers.fieldHost')}
              placeholder="203.0.113.10"
              maxLength={255}
              required
            />
            <Input
              value={form.port}
              onChange={(event) => updateField('port', event.target.value)}
              label={t('servers.fieldPort')}
              inputMode="numeric"
              maxLength={5}
            />
          </div>
          <Input
            value={form.username}
            onChange={(event) => updateField('username', event.target.value)}
            label={t('servers.fieldUser')}
            maxLength={120}
          />
          <fieldset className="space-y-2">
            <legend className="text-[11px] uppercase tracking-wide text-content-muted">
              {t('servers.fieldAuth')}
            </legend>
            <div className="flex gap-4 text-sm text-content">
              <label className="flex items-center gap-2">
                <input
                  type="radio"
                  name="servers-auth-kind"
                  checked={form.authKind === 'key'}
                  onChange={() => updateField('authKind', 'key')}
                />
                {t('servers.authKey')}
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="radio"
                  name="servers-auth-kind"
                  checked={form.authKind === 'password'}
                  onChange={() => updateField('authKind', 'password')}
                />
                {t('servers.authPassword')}
              </label>
            </div>
            {form.authKind === 'key' ? (
              <div className="space-y-2">
                <label className="block text-xs text-content-muted">
                  {t('servers.fieldKey')}
                  <textarea
                    value={form.key}
                    onChange={(event) => updateField('key', event.target.value)}
                    rows={6}
                    spellCheck={false}
                    placeholder="-----BEGIN OPENSSH PRIVATE KEY-----"
                    className="mt-1 w-full resize-y rounded-lg border border-line bg-surface-muted px-3 py-2 font-mono text-xs text-content focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
                  />
                </label>
                <Input
                  type="password"
                  value={form.passphrase}
                  onChange={(event) => updateField('passphrase', event.target.value)}
                  label={t('servers.fieldPassphrase')}
                  maxLength={1024}
                />
              </div>
            ) : (
              <Input
                type="password"
                value={form.password}
                onChange={(event) => updateField('password', event.target.value)}
                label={t('servers.fieldPassword')}
                maxLength={1024}
                required
              />
            )}
          </fieldset>
          <Input
            value={form.note}
            onChange={(event) => updateField('note', event.target.value)}
            label={t('servers.fieldNote')}
            maxLength={500}
          />
          <p className="text-[11px] leading-4 text-content-muted">{t('servers.storageNote')}</p>
        </form>
      </Modal>

      <ConfirmDialog
        open={removeTarget !== null}
        title={t('servers.removeTitle')}
        description={t('servers.removeConfirm', { name: removeTarget?.name ?? '' })}
        confirmLabel={t('servers.remove')}
        cancelLabel={t('common.cancel')}
        loading={removing}
        onConfirm={() => void handleRemove()}
        onClose={() => setRemoveTarget(null)}
      />
    </section>
  )
}
