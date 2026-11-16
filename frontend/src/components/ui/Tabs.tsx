import { useRef, type KeyboardEvent } from 'react'
import { cn } from '../../lib/cn'

export interface TabDef {
  id: string
  /** Already-translated tab label. */
  label: string
}

interface TabsProps {
  /** Stable prefix used to build unique `id`/`aria-controls` values per tab list. */
  idBase: string
  /** Accessible name for the tablist, e.g. `analytics.tabsLabel`. */
  label: string
  tabs: readonly TabDef[]
  active: string
  onChange: (id: string) => void
  className?: string
  /** `underline` (default) or `pill` (rounded segmented tabs). */
  variant?: 'underline' | 'pill'
}

export function tabButtonId(idBase: string, id: string): string {
  return `${idBase}-tab-${id}`
}

export function tabPanelId(idBase: string, id: string): string {
  return `${idBase}-panel-${id}`
}

/**
 * Accessible horizontal tabs: `role="tablist"` with `tab` / `tabpanel`
 * semantics, roving tabindex and Arrow Left/Right, Home/End keyboard
 * navigation. Scrolls horizontally on narrow viewports without wrapping so
 * the layout stays stable.
 */
export function Tabs({
  idBase,
  label,
  tabs,
  active,
  onChange,
  className,
  variant = 'underline',
}: TabsProps): JSX.Element {
  const listRef = useRef<HTMLDivElement>(null)
  const isPill = variant === 'pill'

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>): void {
    const list = listRef.current
    if (!list) {
      return
    }
    const buttons = Array.from(list.querySelectorAll<HTMLButtonElement>('[role="tab"]'))
    const focused = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const index = focused ? buttons.indexOf(focused as HTMLButtonElement) : -1
    if (index === -1) {
      return
    }
    let next = -1
    switch (event.key) {
      case 'ArrowRight':
      case 'ArrowDown':
        next = (index + 1) % buttons.length
        break
      case 'ArrowLeft':
      case 'ArrowUp':
        next = (index - 1 + buttons.length) % buttons.length
        break
      case 'Home':
        next = 0
        break
      case 'End':
        next = buttons.length - 1
        break
      default:
        return
    }
    event.preventDefault()
    const target = buttons[next]
    if (!target) {
      return
    }
    onChange(tabs[next].id)
    target.focus()
  }

  return (
    <div
      ref={listRef}
      role="tablist"
      aria-label={label}
      onKeyDown={handleKeyDown}
      className={cn(
        'flex w-full overflow-x-auto',
        isPill ? 'items-center gap-1 py-1' : 'items-start gap-0.5 border-b border-line',
        '[scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden',
        className,
      )}
    >
      {tabs.map((tab) => {
        const isActive = tab.id === active
        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            id={tabButtonId(idBase, tab.id)}
            aria-selected={isActive}
            aria-controls={tabPanelId(idBase, tab.id)}
            tabIndex={isActive ? 0 : -1}
            onClick={() => onChange(tab.id)}
            className={cn(
              'relative shrink-0 whitespace-nowrap transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
              isPill
                ? 'rounded-full px-3 py-1.5 text-xs font-medium'
                : 'rounded-lg px-3 py-2 text-sm font-medium',
              isActive
                ? isPill
                  ? 'bg-accent/15 text-accent-soft'
                  : 'text-content'
                : isPill
                  ? 'text-content-muted hover:bg-elevated/[0.06] hover:text-content'
                  : 'text-content-muted hover:bg-elevated/5 hover:text-content',
            )}
          >
            {tab.label}
            {!isPill ? (
              <span
                aria-hidden="true"
                className={cn(
                  'absolute inset-x-2 -bottom-px h-0.5 rounded-full bg-accent transition-opacity',
                  isActive ? 'opacity-100' : 'opacity-0',
                )}
              />
            ) : null}
          </button>
        )
      })}
    </div>
  )
}
