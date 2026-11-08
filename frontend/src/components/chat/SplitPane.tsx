import { useTranslation } from 'react-i18next'
import { useConversation } from '../../hooks/useConversation'
import type { ConversationCacheApi } from '../../hooks/useConversationCache'
import { useMessages } from '../../hooks/useMessages'
import type { ChatTab } from '../../lib/chatTabs'
import { CloseIcon } from '../ui/Icons'
import { MessageList } from './MessageList'

interface SplitPaneProps {
  activeId: string
  tabs: ChatTab[]
  secondId: string | null
  onSelect: (id: string) => void
  onClose: () => void
  cache: ConversationCacheApi
}

function tabLabel(tab: ChatTab, t: (key: string) => string): string {
  return tab.mode === 'flow' ? t('flow.title') : tab.title || t('common.untitled')
}

/**
 * Read-only second chat panel of the split view (2.6.2). Shows another open
 * chat beside the active one; the main chat keeps its full composer while this
 * panel only renders the conversation. Only rendered on wide (xl+) screens.
 */
export function SplitPane({
  activeId,
  tabs,
  secondId,
  onSelect,
  onClose,
  cache,
}: SplitPaneProps): JSX.Element {
  const { t } = useTranslation()
  const available = tabs.filter((tab) => tab.id !== activeId)
  const conversation = useConversation(secondId ?? undefined, cache)
  const messages = useMessages(secondId ?? undefined, cache)
  const title = conversation.conversation?.title || t('common.untitled')

  return (
    <aside
      aria-label={t('chat.splitPaneLabel')}
      className="hidden min-w-0 flex-1 flex-col border-l border-line bg-surface/30 xl:flex"
    >
      <header className="flex shrink-0 items-center gap-2 border-b border-line px-3 py-2">
        <label
          htmlFor="split-chat-select"
          className="shrink-0 text-xs font-medium text-content-muted"
        >
          {t('chat.splitSelect')}
        </label>
        <select
          id="split-chat-select"
          value={secondId ?? ''}
          onChange={(event) => onSelect(event.target.value)}
          aria-label={t('chat.splitSelect')}
          className="min-w-0 flex-1 truncate rounded-lg border border-line bg-elevated/[0.06] px-2 py-1.5 text-xs text-content focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent"
        >
          {secondId === null ? <option value="">{t('chat.splitEmpty')}</option> : null}
          {available.map((tab) => (
            <option key={tab.id} value={tab.id}>
              {tabLabel(tab, t)}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={onClose}
          aria-label={t('chat.splitClose')}
          title={t('chat.splitClose')}
          className="flex shrink-0 items-center rounded-lg p-1.5 text-content-muted transition-colors hover:text-content focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent"
        >
          <CloseIcon className="h-4 w-4" />
        </button>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {secondId ? (
          <div className="mx-auto w-full max-w-3xl px-3 pb-8 pt-3 sm:px-6">
            <h2 className="mb-2 truncate px-1 text-sm font-semibold text-content-strong">
              {title}
            </h2>
            <MessageList
              messages={messages.items}
              loading={messages.loading && messages.items.length === 0}
              hasMore={messages.hasMore}
              loadingOlder={messages.loadingOlder}
              loadError={messages.error}
              onRetry={() => void messages.reload()}
              onLoadOlder={() => void messages.loadOlder()}
              optimisticUser={null}
              streaming={false}
              streamText=""
              tool={null}
              tools={[]}
              streamError={null}
              stopped={false}
              onSuggestion={() => {}}
              readOnly
            />
          </div>
        ) : (
          <div className="flex h-full items-center justify-center p-6 text-center text-sm text-content-muted">
            {t('chat.splitEmpty')}
          </div>
        )}
      </div>
    </aside>
  )
}
