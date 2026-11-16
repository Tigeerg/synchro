import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { cn } from '../../lib/cn'
import { Spinner } from './Spinner'

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'subtle' | 'assistant'
export type ButtonSize = 'sm' | 'md' | 'icon'

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant
  size?: ButtonSize
  loading?: boolean
  icon?: ReactNode
}

const variantClasses: Record<ButtonVariant, string> = {
  primary:
    'bg-gradient-to-r from-[#22d3ee] to-[#34d399] text-ink-950 shadow-[0_10px_30px_-14px_rgba(34,211,238,0.65)] hover:brightness-110 active:brightness-95',
  secondary:
    'border border-line bg-elevated/[0.08] text-content hover:border-line hover:bg-elevated/[0.12]',
  ghost: 'text-content-muted hover:bg-elevated/[0.06] hover:text-content',
  danger:
    'border border-red-500/25 bg-red-500/10 text-red-200 hover:border-red-500/40 hover:bg-red-500/20',
  subtle: 'border border-line bg-elevated/[0.06] text-content hover:bg-elevated/[0.1]',
  assistant:
    'border border-assistant/40 bg-assistant text-assistant-fg shadow-[0_8px_24px_-14px_rgba(99,102,241,0.8)] hover:brightness-110 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-assistant/50',
}

const sizeClasses: Record<ButtonSize, string> = {
  sm: 'h-9 px-3 text-sm',
  md: 'h-11 px-4 text-sm',
  icon: 'h-9 w-9 shrink-0',
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = 'secondary', size = 'md', loading = false, icon, className, children, disabled, type = 'button', ...props },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      className={cn(
        'inline-flex items-center justify-center gap-2 rounded-xl font-medium transition-[background-color,border-color,color,filter,box-shadow] disabled:cursor-not-allowed disabled:opacity-50',
        variantClasses[variant],
        sizeClasses[size],
        className,
      )}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...props}
    >
      {loading ? <Spinner size={size === 'sm' ? 'sm' : 'md'} /> : icon}
      {children}
    </button>
  )
})
