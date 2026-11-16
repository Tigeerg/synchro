import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Conversation } from '../../api/types'
import { conversationsApi } from '../../api/endpoints'
import { streamChatMessage } from '../../api/stream'
import { toUserMessage } from '../../api/errors'
import { cn } from '../../lib/cn'
import { Button } from '../ui/Button'
import { SendIcon, StopIcon } from '../ui/Icons'

const STORAGE_KEY = 'synchro.assistantConversationId'

interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  text: string
}

/**
 * Compact embedded assistant chat used on every Assistant tab. One shared
 * conversation; the active section is prepended as context so the assistant
 * works in the current tab (tasks, calendar, mail, …).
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

  const ensureConversation = useCallback(async (): Promise<Conversation> => {
    const stored = localStorage.getItem(STORAGE_KEY)
    if (stored) {
      try {
        return await conversationsApi.get(stored)
      } catch {
        // Deleted or inaccessible: create a fresh one below.
      }
    }
    const created = await conversationsApi.create({
      title: t('assistant.chatConversationTitle'),
      preset_key: 'personal_assistant',
      agent_key: 'secretary',
    })
    localStorage.setItem(STORAGE_KEY, created.id)
    return created
  }, [t])

  useEffect(() => {
    let alive = true
    ensureConversation()
      .then((conv) => {
        if (alive) {
          setConversation(conv)
        }
      })
      .catch((caught) => {
        if (alive) {
          setError(toUserMessage(caught))
        }
      })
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

  return (
    <div className="border-t border-line bg-surface/40 px-3 py-2 sm:px-5">
      <div
        ref={listRef}
        className={cn(
          'mx-auto w-full max-w-3xl space-y-1.5 overflow-y-auto pb-1',
          expanded ? 'max-h-[52vh]' : 'max-h-40',
        )}
        aria-live="polite"
      >
        {messages.length === 0 ? (
          <p className="text-xs leading-5 text-content-muted">{t('assistant.chatEmbeddedHint')}</p>
        ) : (
          messages.map((message) =>
            message.role === 'user' ? (
              <div key={message.id} className="flex justify-end">
                <p className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl bg-accent/15 px-3 py-1.5 text-sm text-content">
                  {message.text}
                </p>
              </div>
            ) : (
              <div key={message.id} className="flex justify-start">
                <p className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl bg-elevated/[0.08] px-3 py-1.5 text-sm text-content">
                  {message.text || (streaming ? '…' : '')}
                </p>
              </div>
            ),
          )
        )}
      </div>

      {error ? (
        <p role="alert" className="mx-auto mt-1 w-full max-w-3xl text-xs text-red-300">
          {error}
        </p>
      ) : null}

      <div className="mx-auto mt-1.5 flex w-full max-w-3xl items-end gap-2">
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
          className="max-h-32 min-h-[40px] flex-1 resize-none rounded-2xl border border-line bg-surface/80 px-3.5 py-2.5 text-sm text-content placeholder:text-content-muted focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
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
    </div>
  )
}
