import type { ReactNode } from 'react'
import { cn } from '../../lib/cn'

interface SettingsSectionProps {
  title: string
  icon?: ReactNode
  className?: string
  children: ReactNode
}

/** A heading plus its body, used to arrange the chat settings modal. */
export function SettingsSection({
  title,
  icon,
  className,
  children,
}: SettingsSectionProps): JSX.Element {
  return (
    <section className={cn('space-y-2', className)}>
      {icon ? (
        <div className="flex items-center gap-1.5">
          {icon}
          <h3 className="text-xs font-semibold uppercase tracking-wide text-content-muted">
            {title}
          </h3>
        </div>
      ) : (
        <h3 className="text-xs font-semibold uppercase tracking-wide text-content-muted">{title}</h3>
      )}
      {children}
    </section>
  )
}