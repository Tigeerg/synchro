import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { conversationsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { Conversation, Tag } from '../../api/types'
import { TAG_COLORS } from '../../lib/constants'
import { cn } from '../../lib/cn'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { Button } from '../ui/Button'
import { AlertIcon, CheckIcon, PlusIcon, TagIcon } from '../ui/Icons'
import { Input } from '../ui/Input'
import { Modal } from '../ui/Modal'
import { Spinner } from '../ui/Spinner'

interface TagPickerProps {
  open: boolean
  conversation: Conversation
  onClose: () => void
  onUpdated: (conversation: Conversation) => void
}

export function TagPicker({ open, conversation, onClose, onUpdated }: TagPickerProps): JSX.Element {
  const { t } = useTranslation()
  const { tags, tagsLoading, tagsError, createTag } = useWorkspace()
  const [busyId, setBusyId] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [color, setColor] = useState(TAG_COLORS[0] ?? '#22d3ee')
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const attachedIds = new Set(conversation.tags.map((tag) => tag.id))

  useEffect(() => {
    if (open) {
      setError(null)
    }
  }, [open])

  async function toggleTag(tag: Tag): Promise<void> {
    if (busyId) {
      return
    }
    setBusyId(tag.id)
    setError(null)
    try {
      const updated = attachedIds.has(tag.id)
        ? await conversationsApi.detachTag(conversation.id, tag.id)
        : await conversationsApi.attachTag(conversation.id, tag.id)
      onUpdated(updated)
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setBusyId(null)
    }
  }

  async function handleCreate(): Promise<void> {
    const trimmed = name.trim()
    if (!trimmed || creating) {
      return
    }
    setCreating(true)
    setError(null)
    try {
      const tag = await createTag(trimmed, color)
      const updated = await conversationsApi.attachTag(conversation.id, tag.id)
      onUpdated(updated)
      setName('')
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setCreating(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={t('tags.pickerTitle')}
      description={t('tags.pickerDescription')}
      footer={
        <Button variant="secondary" onClick={onClose}>
          {t('tags.done')}
        </Button>
      }
    >
      <div className="space-y-4">
        {error ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
          >
            <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        ) : null}

        {tagsLoading ? (
          <div className="flex items-center gap-2 py-4 text-sm text-slate-400">
            <Spinner size="sm" /> {t('tags.loading')}
          </div>
        ) : tagsError ? (
          <p className="text-sm text-red-300">{tagsError}</p>
        ) : tags.length === 0 ? (
          <p className="rounded-xl border border-dashed border-white/10 px-3 py-4 text-sm text-slate-400">
            {t('tags.empty')}
          </p>
        ) : (
          <div className="space-y-1.5">
            {tags.map((tag) => {
              const attached = attachedIds.has(tag.id)
              return (
                <button
                  key={tag.id}
                  type="button"
                  onClick={() => void toggleTag(tag)}
                  disabled={busyId !== null}
                  aria-pressed={attached}
                  className={cn(
                    'flex w-full items-center gap-2.5 rounded-xl border px-3 py-2.5 text-left text-sm transition-colors disabled:opacity-60',
                    attached
                      ? 'border-accent/30 bg-accent/[0.08] text-slate-100'
                      : 'border-white/[0.14] bg-white/[0.05] text-slate-300 hover:border-white/15 hover:bg-white/[0.08]',
                  )}
                >
                  <span
                    className="h-3 w-3 shrink-0 rounded-full ring-2 ring-black/20"
                    style={{ backgroundColor: tag.color }}
                  />
                  <span className="min-w-0 flex-1 truncate">{tag.name}</span>
                  {busyId === tag.id ? (
                    <Spinner size="sm" />
                  ) : attached ? (
                    <span className="flex items-center gap-1 text-[11px] text-accent-soft">
                      <CheckIcon className="h-3.5 w-3.5" /> {t('tags.selected')}
                    </span>
                  ) : (
                    <span className="text-[11px] text-slate-400">{t('tags.add')}</span>
                  )}
                </button>
              )
            })}
          </div>
        )}

        <div className="rounded-xl border border-white/[0.14] bg-ink-950/40 p-3">
          <div className="mb-2 flex items-center gap-2 text-sm font-medium text-slate-200">
            <TagIcon className="h-4 w-4 text-slate-400" />
            {t('tags.newTag')}
          </div>
          <div className="flex items-end gap-2">
            <Input
              value={name}
              onChange={(event) => setName(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  event.preventDefault()
                  void handleCreate()
                }
              }}
              maxLength={50}
              placeholder={t('tags.namePlaceholder')}
              aria-label={t('tags.nameAria')}
              containerClassName="min-w-0 flex-1"
              className="h-10 py-0"
            />
            <Button
              variant="primary"
              size="sm"
              onClick={() => void handleCreate()}
              loading={creating}
              disabled={!name.trim()}
              aria-label={t('tags.createAria')}
              className="h-10"
            >
              <PlusIcon className="h-4 w-4" />
              {t('tags.create')}
            </Button>
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <span className="text-[11px] text-slate-400">{t('tags.color')}</span>
            {TAG_COLORS.map((value, index) => (
              <button
                key={value}
                type="button"
                onClick={() => setColor(value)}
                aria-label={t('tags.colorAria', { index: index + 1 })}
                aria-pressed={color === value}
                className={cn(
                  'h-6 w-6 rounded-full border-2 transition-transform hover:scale-110 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                  color === value ? 'border-white' : 'border-transparent',
                )}
                style={{ backgroundColor: value }}
              />
            ))}
          </div>
        </div>
      </div>
    </Modal>
  )
}
