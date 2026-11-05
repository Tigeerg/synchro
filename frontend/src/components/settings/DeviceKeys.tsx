import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { devicesApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { Device } from '../../api/types'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { AlertIcon, KeyIcon, PlusIcon } from '../ui/Icons'
import { Input } from '../ui/Input'
import { Spinner } from '../ui/Spinner'
import { CreatedKeyPanel } from './CreatedKeyPanel'
import { DeviceRow } from './DeviceRow'

interface CreatedKey {
  name: string
  key: string
}

export function DeviceKeys(): JSX.Element {
  const { t } = useTranslation()
  const [devices, setDevices] = useState<Device[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [creating, setCreating] = useState(false)
  const [createdKey, setCreatedKey] = useState<CreatedKey | null>(null)
  const [revokeTarget, setRevokeTarget] = useState<Device | null>(null)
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
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setCreating(false)
    }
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

  return (
    <section aria-labelledby="devices-title" className="rounded-2xl border border-white/[0.07] bg-white/[0.02] p-5">
      <div>
        <h2 id="devices-title" className="text-sm font-semibold text-slate-100">
          {t('devices.title')}
        </h2>
        <p className="mt-1 text-xs leading-5 text-slate-500">{t('devices.description')}</p>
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

      {createdKey ? (
        <CreatedKeyPanel
          name={createdKey.name}
          keyValue={createdKey.key}
          onDismiss={() => setCreatedKey(null)}
        />
      ) : null}

      <form onSubmit={(event) => void handleCreate(event)} className="mt-4 flex items-end gap-2">
        <Input
          value={name}
          onChange={(event) => setName(event.target.value)}
          label={t('devices.nameLabel')}
          placeholder={t('devices.namePlaceholder')}
          maxLength={100}
          containerClassName="min-w-0 flex-1"
        />
        <Button
          type="submit"
          variant="secondary"
          loading={creating}
          disabled={!name.trim()}
          icon={<PlusIcon />}
          className="mb-0.5"
        >
          {t('devices.create')}
        </Button>
      </form>

      <div className="mt-5">
        {loading ? (
          <div className="flex items-center gap-2 py-3 text-sm text-slate-400">
            <Spinner size="sm" /> {t('devices.loading')}
          </div>
        ) : devices.length === 0 ? (
          <div className="flex items-center gap-2 rounded-xl border border-dashed border-white/10 px-3 py-4 text-sm text-slate-500">
            <KeyIcon className="h-4 w-4" />
            {t('devices.empty')}
          </div>
        ) : (
          <ul className="divide-y divide-white/[0.05] rounded-xl border border-white/[0.06]">
            {devices.map((device) => (
              <DeviceRow key={device.id} device={device} onRevoke={setRevokeTarget} />
            ))}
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
    </section>
  )
}
