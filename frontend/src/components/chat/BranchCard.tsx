import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { branchesApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import { streamBranchMessage } from '../../api/stream'
import type { BranchRead, Message } from '../../api/types'
import { branchMergeContent } from '../../lib/branches'
import { cn } from '../../lib/cn'
import { MAX_MESSAGE_LENGTH } from '../../lib/constants'
import { BranchIcon, ChevronDownIcon, SendIcon, TrashIcon } from '../ui/Icons'
import { Button } from '../ui/Button'
import { MessageBubble } from './MessageBubble'
import { Spinner } from '../ui/Spinner'

interface BranchCardProps {
  branch: BranchRead
  conversationId: string
  /** Chat model used for the branch stream; empty lets the server use the chat default. */
  model: string
  /** Open the spoiler on first mount (e.g. right after creating the branch). */
  defaultOpen?: boolean
  /** Called after stream/merge/delete so the main feed and counts refresh. */
  onChanged: () => void
}

interface SendState {
  streaming: boolean
  streamText: string
  error: string | null
  optimistic: Message | null
}

const IDLE_SEND: SendState = { streaming: false, streamText: '', error: null, optimistic: null }

export function BranchCard({
  branch,
  conversationId,
  model,
  defaultOpen = false,
  onChanged,
}: BranchCardProps): JSX.Element {
  const { t } = useTranslation()
  const [open, setOpen] = useState<boolean>(defaultOpen)
  const [items, setItems] = useState<Message[]>([])
  const [loadingMessages, setLoadingMessages] = useState(false)
  const [messagesError, setMessagesError] = useState<string | null>(null)
  const [text, setText] = useState('')
  const [sendState, setSendState] = useState<SendState>(IDLE_SEND)
  const [mergeOpen, setMergeOpen] = useState(false)
  const [mergeText, setMergeText] = useState('')
  const [mergeBusy, setMergeBusy] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [deleteBusy, setDeleteBusy] = useState(false)
  const controllerRef = useRef<AbortController | null>(null)
  const loadedRef = useRef(false)

  const loadMessages = useCallback(async (): Promise<void> => {
    setLoadingMessages(true)
    setMessagesError(null)
    try {
      const data = await branchesApi.messages(branch.id)
      setItems(data.items)
      loadedRef.current = true
    } catch (caught) {
      if (!isAbortError(caught)) {
        setMessagesError(toUserMessage(caught))
      }
    } finally {
      setLoadingMessages(false)
    }
  }, [branch.id])

  // Load branch contents the first time the spoiler is expanded.
  useEffect(() => {
    if (open && !loadedRef.current && !loadingMessages) {
      void loadMessages()
    }
  }, [open, loadingMessages, loadMessages])

  // Cleanup the active stream when the card unmounts.
  useEffect(() => {
    return () => controllerRef.current?.abort()
  }, [])

  const canSend = Boolean(text.trim()) && !sendState.streaming

  const handleSend = useCallback((): void => {
    const content = text.trim()
    if (!content || sendState.streaming) {
      return
    }
    const last = items[items.length - 1]
    const optimistic: Message = {
      id: `branch-pending-${Date.now().toString(36)}`,
      conversation_id: conversationId,
      sequence: (last?.sequence ?? 0) + 1,
      role: 'user',
      content,
      model: model || null,
      input_tokens: 0,
      output_tokens: 0,
      cost_rub: 0,
      created_at: new Date().toISOString(),
    }
    setSendState({ streaming: true, streamText: '', error: null, optimistic })
    setText('')
    const controller = new AbortController()
    controllerRef.current = controller

    void (async () => {
      try {
        await streamBranchMessage(
          branch.id,
          content,
          model,
          {
            onDelta: (delta) => setSendState((current) => ({ ...current, streamText: current.streamText + delta })),
            onError: (streamError) =>
              setSendState((current) => ({
                ...current,
                error: streamError.message || t('branch.error'),
              })),
          },
          controller.signal,
        )
      } catch (caught) {
        if (!isAbortError(caught)) {
          setSendState((current) => ({ ...current, error: toUserMessage(caught) || t('branch.error') }))
        }
      } finally {
        setSendState((current) => ({ ...current, streaming: false }))
        controllerRef.current = null
        // Reload authoritative messages and refresh the main feed counts.
        try {
          const data = await branchesApi.messages(branch.id)
          setItems(data.items)
          loadedRef.current = true
        } catch {
          // Keep the locally appended messages; the next open reloads.
        }
        setSendState(IDLE_SEND)
        onChanged()
      }
    })()
  }, [branch.id, conversationId, items, model, onChanged, sendState.streaming, t, text])

  const openMerge = useCallback((): void => {
    setMergeOpen(true)
    setMergeText(branchMergeContent(items))
  }, [items])

  const handleMerge = useCallback((): void => {
    const content = mergeText.trim()
    if (!content || mergeBusy) {
      return
    }
    setMergeBusy(true)
    void (async () => {
      try {
        await branchesApi.merge(branch.id, content)
        setMergeOpen(false)
        onChanged()
      } catch {
        setMessagesError(t('branch.error'))
      } finally {
        setMergeBusy(false)
      }
    })()
  }, [branch.id, mergeBusy, mergeText, onChanged, t])

  const handleDelete = useCallback((): void => {
    if (deleteBusy) {
      return
    }
    setDeleteBusy(true)
    void (async () => {
      try {
        await branchesApi.remove(branch.id)
        onChanged()
      } catch {
        setMessagesError(t('branch.error'))
        setConfirmDelete(false)
      } finally {
        setDeleteBusy(false)
      }
    })()
  }, [branch.id, deleteBusy, onChanged, t])

  const showStreaming =
    sendState.streaming || sendState.streamText || sendState.error || sendState.optimistic

  return (
    <div className="mt-2 overflow-hidden rounded-xl border border-line bg-surface-muted/50">
      <button
        type="button"
        onClick={() => setOpen((current) => !current)}
        aria-expanded={open}
        aria-label={open ? t('branch.collapse') : t('branch.open')}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        <BranchIcon className="h-3.5 w-3.5 shrink-0 text-accent-soft" />
        <span className="min-w-0 flex-1 truncate text-content">
          {t('branch.title')}: {branch.title}
        </span>
        {branch.run_status === 'running' ? (
          <span className="inline-flex shrink-0 items-center gap-1 text-[10px] text-accent-soft">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent-soft" />
            {t('branch.running')}
          </span>
        ) : null}
        <span aria-hidden="true" className="shrink-0 text-content-muted">
          {branch.message_count}
        </span>
        <ChevronDownIcon
          className={cn('h-4 w-4 shrink-0 text-content-muted transition-transform', open && 'rotate-180')}
        />
      </button>

      {open ? (
        <div className="border-t border-line px-3 py-3">
          {loadingMessages ? (
            <Spinner size="sm" label={t('chat.loadingMessages')} />
          ) : items.length === 0 && !showStreaming && !messagesError ? (
            <p className="py-1 text-sm text-content-muted">{t('branch.empty')}</p>
          ) : (
            <div className="space-y-3">
              {items.map((message) => (
                <MessageBubble key={message.id} message={message} />
              ))}
              {sendState.optimistic ? (
                <MessageBubble message={sendState.optimistic} pending={sendState.streaming} />
              ) : null}
              {sendState.streamText ? (
                <div className="flex animate-fade-up gap-3">
                  <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-line bg-gradient-to-br from-accent/20 to-mint/10 text-accent-soft">
                    <BranchIcon className="h-4 w-4" />
                  </div>
                  <div className="min-w-0 flex-1 rounded-2xl rounded-tl-md border border-line bg-elevated/[0.06] px-4 py-3 text-[15px] leading-7 text-content">
                    {sendState.streamText}
                  </div>
                </div>
              ) : null}
            </div>
          )}

          {messagesError ? (
            <p role="alert" className="mt-2 text-sm text-red-200">
              {messagesError}
            </p>
          ) : null}

          <form
            className="mt-3 flex items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault()
              handleSend()
            }}
          >
            <label className="sr-only" htmlFor={`branch-input-${branch.id}`}>
              {t('composer.label')}
            </label>
            <textarea
              id={`branch-input-${branch.id}`}
              value={text}
              onChange={(event) => setText(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault()
                  if (canSend) {
                    handleSend()
                  }
                }
              }}
              rows={1}
              maxLength={MAX_MESSAGE_LENGTH}
              placeholder={t('composer.placeholder')}
              className="max-h-[120px] min-h-[40px] w-full resize-none rounded-xl border border-line bg-surface px-3 py-2 text-sm leading-6 text-content placeholder:text-content-muted focus:border-accent/40 focus:outline-none"
            />
            <Button
              type="submit"
              variant="primary"
              size="icon"
              disabled={!canSend}
              aria-label={t('branch.send')}
              title={t('branch.send')}
              className="h-10 w-10 rounded-xl"
            >
              <SendIcon className="h-4 w-4" />
            </Button>
          </form>

          {mergeOpen ? (
            <div className="mt-3 rounded-xl border border-line bg-elevated/[0.06] p-3">
              <label
                htmlFor={`branch-merge-${branch.id}`}
                className="mb-2 block text-sm text-content-muted"
              >
                {t('branch.mergeHint')}
              </label>
              <textarea
                id={`branch-merge-${branch.id}`}
                value={mergeText}
                onChange={(event) => setMergeText(event.target.value)}
                rows={3}
                className="w-full resize-y rounded-xl border border-line bg-surface px-3 py-2 text-sm text-content placeholder:text-content-muted focus:border-accent/40 focus:outline-none"
              />
              <div className="mt-2 flex flex-wrap gap-2">
                <Button size="sm" onClick={handleMerge} loading={mergeBusy} className="rounded-lg">
                  {t('branch.merge')}
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setMergeOpen(false)}
                  className="rounded-lg"
                >
                  {t('common.cancel')}
                </Button>
              </div>
            </div>
          ) : null}

          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line pt-3">
            {!confirmDelete && !mergeOpen ? (
              <Button size="sm" variant="subtle" onClick={openMerge} className="rounded-lg">
                {t('branch.merge')}
              </Button>
            ) : null}
            {confirmDelete ? (
              <>
                <Button
                  size="sm"
                  variant="danger"
                  onClick={handleDelete}
                  loading={deleteBusy}
                  icon={<TrashIcon className="h-3.5 w-3.5" />}
                  className="rounded-lg"
                >
                  {t('branch.deleteConfirm')}
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setConfirmDelete(false)}
                  className="rounded-lg"
                >
                  {t('common.cancel')}
                </Button>
              </>
            ) : (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => setConfirmDelete(true)}
                icon={<TrashIcon className="h-3.5 w-3.5" />}
                className="rounded-lg text-red-200 hover:bg-red-500/10"
              >
                {t('branch.delete')}
              </Button>
            )}
          </div>
        </div>
      ) : null}
    </div>
  )
}
