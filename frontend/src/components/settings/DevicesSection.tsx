import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { devicesApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { DeviceKey } from '../../api/types'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { CopyButton } from '../ui/CopyButton'
import { AlertIcon, CheckIcon, KeyIcon, PlusIcon, TrashIcon } from '../ui/Icons'
import { Input } from '../ui/Input'
import { Spinner } from '../ui/Spinner'
import { AgentTasksPanel } from './AgentTasksPanel'
import { formatDateTime } from '../../lib/format'
import { cn } from '../../lib/cn'

interface CreatedKey {
  name: string
  key: string
}

export function DevicesSection(): JSX.Element {
  const { t } = useTranslation()
  const [devices, setDevices] = useState<DeviceKey[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const [name, setName] = useState('')
  const [creating, setCreating] = useState(false)
  const [createdKey, setCreatedKey] = useState<CreatedKey | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [revokeTarget, setRevokeTarget] = useState<DeviceKey | null>(null)
  const [revoking, setRevoking] = useState(false)

  const load = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoading(true)
    setError(null)
    try {
      const data = await devicesApi.list(signal)
      setDevices(data.items)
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

  // Keep the selected device valid even after a reload or revoke.
  useEffect(() => {
    if (selectedId && !devices.some((device) => device.id === selectedId)) {
      setSelectedId(null)
    }
  }, [devices, selectedId])

  async function handleCreate(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    const trimmed = name.trim()
    if (!trimmed || creating) {
      return
    }
    setCreating(true)
    setError(null)
    try {
      const response = await devicesApi.create(trimmed)
      setCreatedKey({ name: response.device.name, key: response.key })
      setName('')
      setAdding(false)
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setCreating(false)
    }
  }

  function handleDismissCreatedKey(): void {
    setCreatedKey(null)
  }

  async function handleRevoke(): Promise<void> {
    if (!revokeTarget || revoking) {
      return
    }
    setRevoking(true)
    setError(null)
    try {
      await devicesApi.revoke(revokeTarget.id)
      setRevokeTarget(null)
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setRevoking(false)
    }
  }

  const selectedDevice = devices.find((device) => device.id === selectedId) ?? null

  return (
    <section
      aria-labelledby="devices-title"
      className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 id="devices-title" className="text-sm font-semibold text-content">
            {t('devices.title')}
          </h2>
          <p className="mt-1 text-xs leading-5 text-content-muted">{t('devices.description')}</p>
        </div>
        <Button
          variant="primary"
          size="sm"
          icon={<PlusIcon className="h-4 w-4" />}
          className="shrink-0 whitespace-nowrap"
          onClick={() => {
            setAdding((value) => !value)
            setName('')
          }}
        >
          {t('devices.add')}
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

      {adding ? (
        <form
          onSubmit={(event) => void handleCreate(event)}
          className="mt-4 flex flex-col gap-2 sm:flex-row sm:items-end"
        >
          <Input
            value={name}
            onChange={(event) => setName(event.target.value)}
            label={t('devices.createName')}
            placeholder={t('devices.createNamePlaceholder')}
            maxLength={120}
            autoFocus
            containerClassName="min-w-0 flex-1"
          />
          <div className="flex items-center gap-2">
            <Button
              type="submit"
              variant="secondary"
              loading={creating}
              disabled={!name.trim()}
            >
              {t('devices.create')}
            </Button>
            <Button
              variant="ghost"
              type="button"
              onClick={() => {
                setAdding(false)
                setName('')
              }}
            >
              {t('devices.addCancel')}
            </Button>
          </div>
        </form>
      ) : null}

      {createdKey ? (
        <div
          role="status"
          className="mt-4 rounded-xl border border-mint/25 bg-mint/[0.07] p-3"
        >
          <div className="flex items-center gap-2 text-sm font-medium text-mint-soft">
            <CheckIcon className="h-4 w-4" />
            {t('devices.createdTitle', { name: createdKey.name })}
          </div>
          <p className="mt-1 text-xs text-mint-soft/80">{t('devices.createdOnce')}</p>
          <div className="mt-3 flex items-center gap-2">
            <code className="min-w-0 flex-1 overflow-x-auto rounded-lg border border-line bg-app/70 px-3 py-2 font-mono text-xs text-content">
              {createdKey.key}
            </code>
            <CopyButton
              text={createdKey.key}
              label={t('devices.copy')}
              copiedLabel={t('devices.copied')}
              showLabel
            />
          </div>
          <Button size="sm" variant="ghost" className="mt-2" onClick={handleDismissCreatedKey}>
            {t('devices.saved')}
          </Button>
        </div>
      ) : null}

      <div className="mt-5">
        {loading ? (
          <div className="flex items-center gap-2 py-3 text-sm text-content-muted">
            <Spinner size="sm" /> {t('common.loading')}
          </div>
        ) : devices.length === 0 ? (
          <div className="flex items-center gap-2 rounded-xl border border-dashed border-line px-3 py-4 text-sm text-content-muted">
            <KeyIcon className="h-4 w-4" />
            {t('devices.empty')}
          </div>
        ) : (
          <ul aria-label={t('devices.title')} className="divide-y divide-line rounded-xl border border-line">
            {devices.map((device) => {
              const selected = device.id === selectedId
              return (
                <li key={device.id} className="flex items-center gap-3 px-3 py-3">
                  <button
                    type="button"
                    aria-pressed={selected}
                    aria-label={`${t('devices.select')} ${device.name}`}
                    onClick={() => setSelectedId(selected ? null : device.id)}
                    className={cn(
                      'flex min-w-0 flex-1 items-center gap-3 rounded-xl px-2 py-1 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                      selected && 'bg-accent/[0.08]',
                    )}
                  >
                    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-line bg-elevated/[0.06] text-content-muted">
                      <KeyIcon className="h-4 w-4" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="flex items-center gap-2 truncate text-sm font-medium text-content">
                        {device.name}
                        {selected ? (
                          <span className="shrink-0 rounded-full bg-accent/15 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-accent-soft">
                            {t('devices.selected')}
                          </span>
                        ) : null}
                      </p>
                      <p className="mt-0.5 truncate text-[11px] text-content-muted">
                        {device.key_prefix}…
                        {device.last_used_at
                          ? ` · ${t('devices.lastUsed', {
                              lastUsed: formatDateTime(device.last_used_at),
                            })}`
                          : ` · ${t('devices.neverUsed')}`}
                        <span className="hidden sm:inline">
                          {' '}
                          · {t('devices.created', { created: formatDateTime(device.created_at) })}
                        </span>
                      </p>
                    </div>
                  </button>
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={() => setRevokeTarget(device)}
                    aria-label={t('devices.revoke')}
                    className="shrink-0 text-content-muted hover:bg-red-500/10 hover:text-red-300"
                  >
                    <TrashIcon />
                  </Button>
                </li>
              )
            })}
          </ul>
        )}
      </div>

      <ConfirmDialog
        open={revokeTarget !== null}
        title={t('devices.revokeTitle')}
        description={t('devices.revokeDescription', { name: revokeTarget?.name ?? '' })}
        confirmLabel={t('devices.revokeConfirm')}
        loading={revoking}
        onConfirm={() => void handleRevoke()}
        onClose={() => setRevokeTarget(null)}
      />

      {selectedDevice ? <AgentTasksPanel key={selectedDevice.id} device={selectedDevice} /> : null}
    </section>
  )
}
