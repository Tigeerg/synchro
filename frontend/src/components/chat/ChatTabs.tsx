import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { cn } from '../../lib/cn'
import type { ChatTab } from '../../hooks/useChatTabs'
import { CloseIcon } from '../ui/Icons'

interface ChatTabsProps {
  tabs: ChatTab[]
  activeId: string
  onSelect: (id: string) => void
  onClose: (id: string) => void
}

export function ChatTabs({ tabs, activeId, onSelect, onClose }: ChatTabsProps): JSX.Element {
  const { t } = useTranslation()
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({})

  function tabLabel(tab: ChatTab): string {
    return tab.mode === 'flow' ? t('flow.title') : tab.title || t('common.untitled')
  }

  function focusTab(id: string): void {
    tabRefs.current[id]?.focus()
  }

  function moveFocus(id: string, direction: 'previous' | 'next'): void {
    const index = tabs.findIndex((tab) => tab.id === id)
    if (index === -1) {
      return
    }
    const offset = direction === 'next' ? 1 : -1
    const target = tabs[(index + offset + tabs.length) % tabs.length]
    if (target) {
      focusTab(target.id)
    }
  }

  return (
    <nav
      role="tablist"
      aria-orientation="horizontal"
      aria-label={t('sidebar.chatsHeading')}
      className="no-scrollbar hidden shrink-0 items-end gap-0.5 overflow-x-auto border-b border-white/[0.14] bg-ink-900/40 px-2 pt-1 sm:flex"
    >
      {tabs.map((tab) => {
        const active = tab.id === activeId
        const label = tabLabel(tab)
        return (
          <div
            key={tab.id}
            role="presentation"
            className={cn(
              'relative flex min-w-0 max-w-[11rem] items-stretch rounded-t-lg border border-b-0 transition-colors',
              active
                ? 'border-white/[0.16] bg-ink-800 text-slate-50 shadow-[0_-8px_18px_-14px_rgba(0,0,0,0.95)] before:pointer-events-none before:absolute before:inset-x-1.5 before:top-0 before:h-[2px] before:bg-gradient-to-r before:from-accent before:to-mint/70'
                : 'border-transparent bg-white/[0.03] text-slate-400 hover:bg-white/[0.07] hover:text-slate-200',
            )}
          >
            <button
              ref={(node) => {
                tabRefs.current[tab.id] = node
              }}
              role="tab"
              id={`chat-tab-${tab.id}`}
              aria-selected={active}
              aria-controls="chat-panel"
              tabIndex={active ? 0 : -1}
              onClick={() => onSelect(tab.id)}
              onKeyDown={(event) => {
                if (event.key === 'ArrowRight') {
                  event.preventDefault()
                  moveFocus(tab.id, 'next')
                } else if (event.key === 'ArrowLeft') {
                  event.preventDefault()
                  moveFocus(tab.id, 'previous')
                }
              }}
              className="min-w-0 flex-1 truncate rounded-t-lg px-2.5 py-1.5 text-left text-xs focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent"
            >
              {label}
            </button>
            <button
              type="button"
              aria-label={t('chat.closeTabAria', { title: label })}
              title={t('chat.closeTabAria', { title: label })}
              onClick={() => onClose(tab.id)}
              className="flex shrink-0 items-center px-1.5 text-slate-400 transition-colors hover:text-slate-200 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent"
            >
              <CloseIcon className="h-3 w-3" />
            </button>
          </div>
        )
      })}
    </nav>
  )
}