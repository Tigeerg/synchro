import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Conversation } from '../../api/types'
import { conversationsApi } from '../../api/endpoints'
import { streamChatMessage } from '../../api/stream'
import { toUserMessage } from '../../api/errors'
import { fetchChatMessages } from '../../lib/chatExport'
import { DEFAULT_CONFIRM_TEMP_ALLOW_MINUTES } from '../../lib/toolConfirmArgs'
import { cn } from '../../lib/cn'
import { useToolConfirmations } from '../../hooks/useToolConfirmations'
import { Button } from '../ui/Button'
import { ToolConfirmDialog } from '../ui/ToolConfirmDialog'
import { SendIcon, StopIcon } from '../ui/Icons'

const STORAGE_KEY = 'synchro.assistantConversationId'

interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  text: string
}

/**
 * The assistant prepends "Раздел: …." to each user turn to scope the context.
 * Strip that leading line so the restored history reads naturally in the UI.
 */
function stripScopePrefix(content: string): string {
  const match = content.match(/^(?:Раздел|Section):[^\n]*\.\n/)
  return match ? content.slice(match[0].length) : content
}

/**
 * Floating embedded assistant chat: no section divider, plain-text messages
 * (no bubbles), the input hangs over the working area, and the first lines
 * fade into transparency. The active section is prepended as context.
 */
export function AssistantChat({
  section,
  expanded = false,
}: {
  section: string
  expanded?: boolean
}): JSX.Element {
  const { t } = useTranslation()
  const [conversation, setConversation] = useState<Conversation | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [streaming, setStreaming] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const controllerRef = useRef<AbortController | null>(null)
  const listRef = useRef<HTMLDivElement>(null)

  const reloadHistory = useCallback(async (conversationId: string): Promise<void> => {
    const history = await fetchChatMessages(conversationId)
    setMessages(
      history.map((message) => ({
        id: message.id,
        role: message.role,
        text: message.role === 'user' ? stripScopePrefix(message.content) : message.content,
      })),
    )
  }, [])

  const confirmations = useToolConfirmations(conversation?.id ?? null, async () => {
    if (conversation) {
      await reloadHistory(conversation.id)
    }
  })

  const ensureConversation = useCallback(async (): Promise<Conversation> => {
    const stored = localStorage.getItem(STORAGE_KEY)
    if (stored) {
      try {
        const existing = await conversationsApi.get(stored)
        // Migrate chats created before the hidden flag existed, so the embedded
        // assistant chat stays out of the hub conversation list.
        if (!existing.hidden) {
          try {
            return await conversationsApi.update(stored, { hidden: true })
          } catch {
            return existing
          }
        }
        return existing
      } catch {
        // Deleted or inaccessible: create a fresh one below.
      }
    }
    const created = await conversationsApi.create({
      title: t('assistant.chatConversationTitle'),
      preset_key: 'personal_assistant',
      agent_key: 'secretary',
      hidden: true,
    })
    localStorage.setItem(STORAGE_KEY, created.id)
    return created
  }, [t])

  useEffect(() => {
    let alive = true
    void (async () => {
      try {
        const conv = await ensureConversation()
        const history = await fetchChatMessages(conv.id)
        if (!alive) {
          return
        }
        setConversation(conv)
        const loaded = history.map((message) => ({
          id: message.id,
          role: message.role,
          text:
            message.role === 'user' ? stripScopePrefix(message.content) : message.content,
        }))
        // Don't clobber messages the user just sent while history was loading:
        // if the list is empty, use history; otherwise prepend history entries
        // that are not already shown.
        setMessages((current) => {
          if (current.length === 0) {
            return loaded
          }
          const seen = new Set(current.map((message) => `${message.role}:${message.text}`))
          const missing = loaded.filter((message) => !seen.has(`${message.role}:${message.text}`))
          return [...missing, ...current]
        })
      } catch (caught) {
        if (alive) {
          setError(toUserMessage(caught))
        }
      }
    })()
    return () => {
      alive = false
    }
  }, [ensureConversation])

  useEffect(() => {
    const el = listRef.current
    if (el) {
      el.scrollTop = el.scrollHeight
    }
  }, [messages, streaming])

  function stop(): void {
    controllerRef.current?.abort()
  }

  async function handleSend(): Promise<void> {
    const text = input.trim()
    if (!text || streaming) {
      return
    }
    setError(null)
    let conv = conversation
    try {
      if (!conv) {
        conv = await ensureConversation()
        setConversation(conv)
      }
    } catch (caught) {
      setError(toUserMessage(caught))
      return
    }

    const assistantId = `assistant-${Date.now()}`
    setMessages((current) => [
      ...current,
      { id: `user-${Date.now()}`, role: 'user', text },
      { id: assistantId, role: 'assistant', text: '' },
    ])
    setInput('')
    setStreaming(true)
    const controller = new AbortController()
    controllerRef.current = controller

    const sectionLabel = t(`assistant.tabs.${section}`)
    const scoped = `${t('assistant.chatScope', { section: sectionLabel })}\n${text}`
    let accumulated = ''
    try {
      await streamChatMessage(
        conv.id,
        scoped,
        conv.model ?? '',
        {
          onDelta: (delta) => {
            accumulated += delta
            setMessages((current) =>
              current.map((message) =>
                message.id === assistantId ? { ...message, text: accumulated } : message,
              ),
            )
          },
          onError: (payload) => setError(payload.message),
          onTool: (event) => {
            confirmations.add(event, conv.id)
          },
        },
        controller.signal,
      )
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setStreaming(false)
      controllerRef.current = null
    }
  }

  const confirmDialog = (
    <ToolConfirmDialog
      open={confirmations.current !== null}
      skill={confirmations.current?.skill_key ?? ''}
      summary={confirmations.current?.summary}
      arguments={confirmations.current?.arguments ?? null}
      status={confirmations.current?.status}
      result={confirmations.current?.result}
      detail={confirmations.current?.detail}
      error={confirmations.error}
      danger={confirmations.current?.skill_key === 'delete_file'}
      loading={confirmations.busy}
      rememberScope={conversation?.project_id ? 'project' : 'conversation'}
      remembering={confirmations.busy}
      onApprove={() => void confirmations.resolve(true)}
      onApproveRemember={() =>
        void confirmations.resolve(true, {
          remember: conversation?.project_id ? 'project' : 'conversation',
        })
      }
      onApproveTurn={() => void confirmations.resolve(true, { remember: 'turn' })}
      tempAllowMinutes={DEFAULT_CONFIRM_TEMP_ALLOW_MINUTES}
      onReject={() => void confirmations.resolve(false)}
      onDismiss={confirmations.dismiss}
    />
  )

  const inputRow = (
    <div className="flex items-end gap-2 rounded-2xl border border-line/70 bg-surface px-3 py-2 shadow-lg">
      <textarea
        value={input}
        onChange={(event) => setInput(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Enter' && !event.shiftKey) {
            event.preventDefault()
            void handleSend()
          }
        }}
        rows={1}
        maxLength={4000}
        placeholder={t('assistant.chatPlaceholder')}
        aria-label={t('assistant.chatPlaceholder')}
        className="max-h-32 min-h-[40px] flex-1 resize-none bg-transparent text-sm text-content placeholder:text-content-muted focus:outline-none"
      />
      {streaming ? (
        <Button variant="secondary" size="sm" onClick={stop} icon={<StopIcon className="h-4 w-4" />}>
          {t('assistant.chatStop')}
        </Button>
      ) : (
        <Button
          variant="primary"
          size="sm"
          onClick={() => void handleSend()}
          disabled={!input.trim()}
          icon={<SendIcon className="h-4 w-4" />}
        >
          {t('assistant.chatSend')}
        </Button>
      )}
    </div>
  )

  // Full chat view (the "Чат" tab): opaque, fills the area, normal scrolling.
  if (expanded) {
    return (
      <div className="absolute inset-0 z-10 flex flex-col bg-app">
        {messages.length > 0 ? (
          <div
            ref={listRef}
            aria-live="polite"
            className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 py-4 sm:px-5"
          >
            <div className="mx-auto w-full max-w-3xl space-y-2">
              {messages.map((message) => (
                <p
                  key={message.id}
                  className={cn(
                    'whitespace-pre-wrap break-words text-sm leading-6',
                    message.role === 'assistant'
                      ? 'text-content'
                      : 'text-right font-medium text-content-muted',
                  )}
                >
                  {message.text || (streaming ? '…' : '')}
                </p>
              ))}
            </div>
          </div>
        ) : (
          <div className="flex min-h-0 flex-1 items-center justify-center px-6">
            <p className="max-w-md text-center text-sm text-content-muted">
              {t('assistant.chatEmbeddedHint')}
            </p>
          </div>
        )}
        {confirmDialog}
        <div className="border-t border-line px-3 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:px-5">
          <div className="mx-auto w-full max-w-3xl space-y-1.5">
            {error ? (
              <p role="alert" className="px-1 text-xs text-red-300">
                {error}
              </p>
            ) : null}
            {inputRow}
          </div>
        </div>
      </div>
    )
  }

  // Compact floating widget over the working area (other tabs).
  return (
    <div className="pointer-events-none absolute inset-x-0 bottom-0 z-10">
      <div className="pointer-events-auto mx-auto w-full max-w-3xl px-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-2 sm:px-5">
        {/* Plain-text messages; the first lines fade to transparent */}
        {messages.length > 0 ? (
          <div
            ref={listRef}
            aria-live="polite"
            className={cn(
              'space-y-1 overflow-y-auto overscroll-contain pb-2 [mask-image:linear-gradient(to_bottom,transparent,black_2.25rem)]',
              'max-h-32',
            )}
          >
            {messages.map((message) => (
              <p
                key={message.id}
                className={cn(
                  'whitespace-pre-wrap break-words text-sm leading-6',
                  message.role === 'assistant'
                    ? 'text-content-muted'
                    : 'text-right text-content',
                )}
              >
                {message.text || (streaming ? '…' : '')}
              </p>
            ))}
          </div>
        ) : (
          <p className="px-1 pb-1 text-xs text-content-muted/80">{t('assistant.chatEmbeddedHint')}</p>
        )}

        {error ? (
          <p role="alert" className="px-1 pb-1 text-xs text-red-300">
            {error}
          </p>
        ) : null}

        {confirmDialog}
        <div className="rounded-2xl bg-surface/95 backdrop-blur">{inputRow}</div>
      </div>
    </div>
  )
}