import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { cn } from '../../lib/cn'
import { ChevronDownIcon } from './Icons'

export interface DropdownOption {
  value: string
  label: string
}

interface DropdownProps {
  value: string
  options: DropdownOption[]
  onChange: (value: string) => void
  ariaLabel: string
  className?: string
  /** Rendered inside the trigger before the label (e.g. an icon). */
  leading?: ReactNode
}

/**
 * Lightweight custom select: a themed trigger plus a fully rounded popup list.
 * Replaces the native <select> where its OS-drawn popup (square corners,
 * system arrow chrome) breaks the design. Keyboard: Enter/Space to open,
 * Arrow keys to move, Enter to pick, Escape to close.
 */
export function Dropdown({
  value,
  options,
  onChange,
  ariaLabel,
  className,
  leading,
}: DropdownProps): JSX.Element {
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const rootRef = useRef<HTMLDivElement>(null)
  const listId = useId()

  const selectedIndex = Math.max(
    0,
    options.findIndex((option) => option.value === value),
  )
  const selected = options[selectedIndex]

  useEffect(() => {
    if (!open) {
      return undefined
    }
    setActive(selectedIndex)
    function onDocMouseDown(event: MouseEvent): void {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false)
      }
    }
    function onKey(event: KeyboardEvent): void {
      if (event.key === 'Escape') {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', onDocMouseDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDocMouseDown)
      document.removeEventListener('keydown', onKey)
    }
    // Intentionally re-run when opening to sync the highlight.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  function commit(index: number): void {
    const option = options[index]
    if (option) {
      onChange(option.value)
    }
    setOpen(false)
  }

  function onTriggerKeyDown(event: React.KeyboardEvent): void {
    if (!open) {
      if (event.key === 'Enter' || event.key === ' ' || event.key === 'ArrowDown') {
        event.preventDefault()
        setOpen(true)
      }
      return
    }
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setActive((current) => Math.min(options.length - 1, current + 1))
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      setActive((current) => Math.max(0, current - 1))
    } else if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      commit(active)
    }
  }

  return (
    <div ref={rootRef} className={cn('relative min-w-0', className)}>
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        onKeyDown={onTriggerKeyDown}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        aria-label={ariaLabel}
        className="flex w-full min-w-0 items-center gap-1.5 rounded-lg border border-line bg-elevated/[0.06] px-2 py-1.5 text-xs text-content transition-colors hover:bg-elevated/[0.1] focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent"
      >
        {leading}
        <span className="min-w-0 flex-1 truncate text-left">{selected?.label ?? ''}</span>
        <ChevronDownIcon
          className={cn(
            'h-3.5 w-3.5 shrink-0 text-content-muted transition-transform',
            open && 'rotate-180',
          )}
        />
      </button>

      {open ? (
        <ul
          id={listId}
          role="listbox"
          aria-label={ariaLabel}
          className="absolute left-0 right-0 z-50 mt-1 max-h-72 overflow-y-auto rounded-xl border border-line bg-surface p-1 shadow-panel"
        >
          {options.map((option, index) => (
            <li key={option.value} role="option" aria-selected={option.value === value}>
              <button
                type="button"
                onMouseEnter={() => setActive(index)}
                onClick={() => commit(index)}
                className={cn(
                  'flex w-full items-center rounded-lg px-2.5 py-1.5 text-left text-xs transition-colors',
                  index === active
                    ? 'bg-accent/15 text-content'
                    : 'text-content-muted hover:bg-elevated/[0.06] hover:text-content',
                  option.value === value && 'font-medium text-content',
                )}
              >
                <span className="min-w-0 flex-1 truncate">{option.label}</span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}
