import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { serverConnectionsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { SecretFinding } from '../../api/types'
import { Button } from '../ui/Button'
import { Input } from '../ui/Input'
import { Modal } from '../ui/Modal'

interface SecretGuardDialogProps {
  open: boolean
  content: string
  findings: SecretFinding[]
  onCancel: () => void
  /** Called with the message where secret spans were replaced by safe placeholders. */
  onSend: (sanitized: string) => void
}

function replaceSpans(
  content: string,
  findings: SecretFinding[],
  replacement: (finding: SecretFinding, index: number) => string,
): string {
  const ordered = [...findings].sort((left, right) => right.start - left.start)
  let result = content
  for (const finding of ordered) {
    const index = findings.indexOf(finding)
    result = result.slice(0, finding.start) + replacement(finding, index) + result.slice(finding.end)
  }
  return result
}

/**
 * Chat input safety net: a pasted password/private key must not go into chat
 * history or the model prompt. The user can save it into the encrypted SSH
 * keyring first or mask it and send safely.
 */
export function SecretGuardDialog({
  open,
  content,
  findings,
  onCancel,
  onSend,
}: SecretGuardDialogProps): JSX.Element | null {
  const { t } = useTranslation()
  const first = findings[0]
  const [name, setName] = useState('')
  const [host, setHost] = useState('')
  const [port, setPort] = useState('22')
  const [username, setUsername] = useState('root')
  const [authKind, setAuthKind] = useState<'password' | 'key'>('password')
  const [secret, setSecret] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!open || !first) {
      return
    }
    const hints = first.hints ?? {}
    const hostValue = (hints.host ?? '').trim()
    const userValue = (hints.username ?? 'root').trim() || 'root'
    const nextAuth = first.kind === 'private_key' ? 'key' : 'password'
    setHost(hostValue)
    setPort(String(hints.port ?? 22))
    setUsername(userValue)
    setAuthKind(nextAuth)
    setSecret(content.slice(first.start, first.end))
    setName(
      hostValue
        ? `ssh-${userValue}@${hostValue}`.slice(0, 120)
        : `ssh-${first.kind}`.slice(0, 120),
    )
    setError(null)
    setSaving(false)
  }, [open, first, content])

  if (!first) {
    return null
  }

  async function handleSaveAndSend(): Promise<void> {
    if (saving) {
      return
    }
    const trimmedHost = host.trim()
    const trimmedName = name.trim()
    if (!trimmedHost || !trimmedName) {
      setError(t('secretGuard.missingHost'))
      return
    }
    const parsedPort = Number.parseInt(port, 10)
    if (!Number.isFinite(parsedPort) || parsedPort < 1 || parsedPort > 65535) {
      setError(t('servers.portInvalid'))
      return
    }
    setSaving(true)
    setError(null)
    try {
      await serverConnectionsApi.create({
        name: trimmedName,
        host: trimmedHost,
        port: parsedPort,
        username: username.trim() || 'root',
        auth_kind: authKind,
        ...(authKind === 'key' ? { key: secret } : { password: secret }),
      })
      const sanitized = replaceSpans(content, findings, (_finding, index) =>
        index === 0
          ? t('secretGuard.savedReplacement', { name: trimmedName })
          : t('secretGuard.maskedReplacement'),
      )
      onSend(sanitized)
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setSaving(false)
    }
  }

  function handleMaskAndSend(): void {
    const sanitized = replaceSpans(content, findings, () =>
      t('secretGuard.maskedReplacement'),
    )
    onSend(sanitized)
  }

  return (
    <Modal
      open={open}
      onClose={() => {
        if (!saving) {
          onCancel()
        }
      }}
      title={t('secretGuard.title')}
      description={t('secretGuard.description')}
      size="md"
      footer={
        <>
          <Button variant="ghost" onClick={onCancel} disabled={saving}>
            {t('secretGuard.cancel')}
          </Button>
          <Button variant="secondary" onClick={handleMaskAndSend} disabled={saving}>
            {t('secretGuard.maskAndSend')}
          </Button>
          <Button variant="primary" onClick={() => void handleSaveAndSend()} loading={saving}>
            {t('secretGuard.saveAndSend')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <p className="rounded-lg border border-amber-400/30 bg-amber-500/10 px-3 py-2 text-xs leading-5 text-content">
          {t('secretGuard.findingLabel', { label: first.label })}
        </p>
        {error ? (
          <p role="alert" className="text-xs leading-5 text-red-300">
            {error}
          </p>
        ) : null}
        <Input
          value={name}
          onChange={(event) => setName(event.target.value)}
          label={t('secretGuard.name')}
          maxLength={120}
        />
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_6rem]">
          <Input
            value={host}
            onChange={(event) => setHost(event.target.value)}
            label={t('secretGuard.host')}
            placeholder="203.0.113.10"
            maxLength={255}
          />
          <Input
            value={port}
            onChange={(event) => setPort(event.target.value)}
            label={t('secretGuard.port')}
            inputMode="numeric"
            maxLength={5}
          />
        </div>
        <Input
          value={username}
          onChange={(event) => setUsername(event.target.value)}
          label={t('secretGuard.username')}
          maxLength={120}
        />
        <fieldset className="space-y-2">
          <legend className="text-[11px] uppercase tracking-wide text-content-muted">
            {t('secretGuard.authKind')}
          </legend>
          <div className="flex gap-4 text-sm text-content">
            <label className="flex items-center gap-2">
              <input
                type="radio"
                name="secret-guard-auth"
                checked={authKind === 'password'}
                onChange={() => setAuthKind('password')}
              />
              {t('secretGuard.authPassword')}
            </label>
            <label className="flex items-center gap-2">
              <input
                type="radio"
                name="secret-guard-auth"
                checked={authKind === 'key'}
                onChange={() => setAuthKind('key')}
              />
              {t('secretGuard.authKey')}
            </label>
          </div>
          {authKind === 'key' ? (
            <label className="block text-xs text-content-muted">
              {t('secretGuard.secret')}
              <textarea
                value={secret}
                onChange={(event) => setSecret(event.target.value)}
                rows={5}
                spellCheck={false}
                className="mt-1 w-full resize-y rounded-lg border border-line bg-surface-muted px-3 py-2 font-mono text-xs text-content focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
              />
            </label>
          ) : (
            <Input
              type="password"
              value={secret}
              onChange={(event) => setSecret(event.target.value)}
              label={t('secretGuard.secret')}
              maxLength={1024}
            />
          )}
        </fieldset>
        <p className="text-[11px] leading-4 text-content-muted">{t('secretGuard.storageNote')}</p>
      </div>
    </Modal>
  )
}
