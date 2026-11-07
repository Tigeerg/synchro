import { useEffect, useRef, useState, type ReactNode } from 'react'
import { cn } from '../../lib/cn'

interface MenuProps {
  label: string
  trigger: ReactNode
  children: (close: () => void) => ReactNode
  align?: 'left' | 'right'
  direction?: 'down' | 'up'
  triggerClassName?: string
  panelClassName?: string
}

export function Menu({
  label,
  trigger,
  children,
  align = 'right',
  direction = 'down',
  triggerClassName,
  panelClassName,
}: MenuProps): JSX.Element {
  const [open, setOpen] = useState(false)
  const containerRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!open) {
      return
    }
    function handlePointerDown(event: PointerEvent): void {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false)
      }
    }
    function handleKeyDown(event: KeyboardEvent): void {
      if (event.key === 'Escape') {
        setOpen(false)
        triggerRef.current?.focus()
      }
    }
    document.addEventListener('pointerdown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [open])

  function close(): void {
    setOpen(false)
    triggerRef.current?.focus()
  }

  return (
    <div ref={containerRef} className="relative">
      <button
        ref={triggerRef}
        type="button"
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className={cn(
          'inline-flex items-center justify-center rounded-xl text-content-muted transition-colors hover:bg-elevated/[0.06] hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
          triggerClassName ?? 'h-9 w-9',
        )}
      >
        {trigger}
      </button>
      {open ? (
        <div
          role="menu"
          aria-label={label}
          className={cn(
            'absolute z-30 min-w-52 rounded-xl border border-line bg-surface-muted p-1.5 shadow-panel animate-fade-in',
            align === 'right' ? 'right-0' : 'left-0',
            direction === 'down' ? 'top-full mt-2' : 'bottom-full mb-2',
            panelClassName,
          )}
        >
          {children(close)}
        </div>
      ) : null}
    </div>
  )
}

interface MenuItemProps {
  children: ReactNode
  icon?: ReactNode
  onClick: () => void
  danger?: boolean
  disabled?: boolean
}

export function MenuItem({ children, icon, onClick, danger = false, disabled = false }: MenuItemProps): JSX.Element {
  return (
    <button
      type="button"
      role="menuitem"
      onClick={onClick}
      disabled={disabled}
      className={cn(
        'flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm transition-colors disabled:cursor-not-allowed disabled:opacity-50',
        danger
          ? 'text-red-300 hover:bg-red-500/10'
          : 'text-content hover:bg-elevated/[0.06] hover:text-content-strong',
      )}
    >
      {icon ? <span className="text-current [&>svg]:h-4 [&>svg]:w-4">{icon}</span> : null}
      {children}
    </button>
  )
}
