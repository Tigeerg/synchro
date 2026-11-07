import { useTranslation } from 'react-i18next'
import { Button } from '../ui/Button'
import { PanelLeftIcon } from '../ui/Icons'

/**
 * Desktop controls for the collapsible sidebar (2.6.2). Both stay hidden below
 * `lg` so the mobile drawer and its own header button are unaffected.
 */

interface CollapseButtonProps {
  onToggle: () => void
}

/** Shown in the sidebar header while the desktop panel is expanded. */
export function SidebarCollapseButton({ onToggle }: CollapseButtonProps): JSX.Element {
  const { t } = useTranslation()
  return (
    <Button
      variant="ghost"
      size="icon"
      className="hidden shrink-0 lg:inline-flex"
      onClick={onToggle}
      aria-expanded
      title={t('sidebar.collapseAria')}
      aria-label={t('sidebar.collapseAria')}
    >
      <PanelLeftIcon />
    </Button>
  )
}

interface CollapsedRailProps {
  onExpand: () => void
}

/** Narrow rail shown on desktop while the panel is collapsed. */
export function SidebarCollapsedRail({ onExpand }: CollapsedRailProps): JSX.Element {
  const { t } = useTranslation()
  return (
    <div className="hidden min-h-0 flex-1 flex-col items-center gap-3 py-3 lg:flex">
      <Button
        variant="ghost"
        size="icon"
        onClick={onExpand}
        aria-expanded={false}
        title={t('sidebar.expandAria')}
        aria-label={t('sidebar.expandAria')}
      >
        <PanelLeftIcon />
      </Button>
    </div>
  )
}