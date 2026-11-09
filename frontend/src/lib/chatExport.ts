import { conversationsApi } from '../api/endpoints'
import type { AttachmentRead, Message } from '../api/types'
import i18n from '../i18n'

export interface ChatExportInput {
  title: string
  exportedAt: Date
  messages: Message[]
  attachments?: AttachmentRead[]
}

/**
 * Localized date+time string for `date` based on the active UI language.
 */
export function formatChatDate(date: string | Date): string {
  const value = typeof date === 'string' ? new Date(date) : date
  const locale = (i18n.resolvedLanguage ?? i18n.language) === 'ru' ? 'ru-RU' : 'en-US'
  return value.toLocaleString(locale, { dateStyle: 'medium', timeStyle: 'short' })
}

/**
 * Make `title` safe to use as a `.md` filename on common desktop OSes:
 * strip path/control characters and trailing dots/spaces, collapse whitespace
 * and cap the length. Falls back to `chat` on an empty result.
 */
export function sanitizeFilename(title: string): string {
  const cleaned = title
    .replace(/[/\\?%*:|"<>]/g, '-')
    .replace(/\s+/g, ' ')
    .replace(/^[. ]+|[. ]+$/g, '')
    .slice(0, 80)
  return cleaned || 'chat'
}

/** Attachments bound to a specific message id. */
export function attachmentsForMessage(
  attachments: AttachmentRead[],
  messageId: string,
): AttachmentRead[] {
  return attachments.filter((attachment) => attachment.message_id === messageId)
}

/**
 * Build a Markdown document describing a chat export: a title header with the
 * exported-at timestamp followed by one block per message (role, optional
 * model, date, content, bound attachments) and finally any unbound files.
 */
export function chatExportMarkdown(input: ChatExportInput): string {
  const { title, exportedAt, messages, attachments = [] } = input

  const header: string[] = [
    `# ${title}`,
    '',
    `_${i18n.t('chat.export.exportedLine', { date: formatChatDate(exportedAt) })}_`,
    '',
  ]

  const blocks: string[] = []
  for (const message of messages) {
    blocks.push(renderMessage(message, attachmentsForMessage(attachments, message.id)))
  }

  const boundIds = new Set(messages.map((message) => message.id))
  const free = attachments.filter(
    (attachment) => !attachment.message_id || !boundIds.has(attachment.message_id),
  )
  if (free.length > 0) {
    blocks.push(renderUnboundFiles(free))
  }

  const body = blocks.filter(Boolean).join('\n\n---\n\n')
  return `${header.join('\n')}${body ? `\n${body}\n` : ''}`
}

function renderMessage(message: Message, attached: AttachmentRead[]): string {
  const roleLabel =
    message.role === 'user'
      ? i18n.t('chat.export.user')
      : i18n.t('chat.export.assistant')
  const heading = `### ${message.model ? `${roleLabel} · ${message.model}` : roleLabel}`

  const parts: string[] = [heading, '', `*${formatChatDate(message.created_at)}*`]

  const content = (message.content ?? '').trim()
  if (content) {
    parts.push('', content)
  }

  if (attached.length > 0) {
    parts.push('', `${attachmentsLine(attached)}`)
  }

  return parts.join('\n')
}

function renderUnboundFiles(attached: AttachmentRead[]): string {
  const label = i18n.t('chat.export.attachmentsLabel')
  const names = attached.map((attachment) => `- \`${attachment.name}\``).join('\n')
  return [`### ${label}`, '', names].join('\n')
}

function attachmentsLine(attached: AttachmentRead[]): string {
  const label = i18n.t('chat.export.attachmentsLabel')
  const names = attached.map((attachment) => `\`${attachment.name}\``).join(', ')
  return `**${label}:** ${names}`
}

/**
 * Load every message of a conversation, walking the `before_sequence`
 * pagination until the server reports no more (a conversation can exceed the
 * first page). Returned messages are sorted oldest-first.
 */
export async function fetchChatMessages(conversationId: string): Promise<Message[]> {
  const PAGE = 100
  const all: Message[] = []
  let before: number | undefined

  for (;;) {
    const data = await conversationsApi.messages(conversationId, {
      limit: PAGE,
      ...(before !== undefined ? { beforeSequence: before } : {}),
    })
    all.push(...data.items)
    if (!data.has_more || data.items.length === 0) {
      break
    }
    before = Math.min(...data.items.map((message) => message.sequence))
  }

  all.sort((left, right) => left.sequence - right.sequence)
  return all
}