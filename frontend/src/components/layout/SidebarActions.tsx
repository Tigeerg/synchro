import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { cn } from '../../lib/cn'
import { Button } from '../ui/Button'
import { FlowIcon, PlusIcon, SparklesIcon } from '../ui/Icons'

interface SidebarActionsProps {
  flowActive: boolean
  startingFlow: boolean
  onStartFlow: () => void
  creatingChat: boolean
  onStartChat: () => void
}

export function SidebarActions({
  flowActive,
  startingFlow,
  onStartFlow,
  creatingChat,
  onStartChat,
}: SidebarActionsProps): JSX.Element {
  const { t } = useTranslation()
  const navigate = useNavigate()

  return (
    <div className="flex items-center gap-2">
      <Button
        variant="secondary"
        size="sm"
        className={cn(
          'min-w-0 flex-1 justify-start border-accent/25 bg-accent/[0.06] text-content hover:border-accent/40 hover:bg-accent/[0.12]',
          flowActive && 'border-accent/50 bg-accent/[0.14] text-accent-soft',
        )}
        onClick={onStartFlow}
        loading={startingFlow}
        icon={<FlowIcon className="h-4 w-4" />}
        aria-current={flowActive ? 'page' : undefined}
      >
        {t('sidebar.flow')}
      </Button>

      <Button
        variant="secondary"
        size="sm"
        className="shrink-0 border-violet-400/30 bg-violet-500/10 px-2.5 text-violet-200 hover:border-violet-400/50 hover:bg-violet-500/20 hover:text-violet-100"
        onClick={() => navigate('/assistant')}
        icon={<SparklesIcon className="h-4 w-4" />}
        aria-label={t('assistant.title')}
        title={t('assistant.title')}
      >
        <span className="hidden sm:inline">{t('assistant.title')}</span>
      </Button>

      <Button
        variant="primary"
        size="sm"
        className="shrink-0 px-2.5 sm:px-3"
        onClick={onStartChat}
        loading={creatingChat}
        icon={<PlusIcon className="h-4 w-4" />}
        aria-label={t('sidebar.newChat')}
        title={t('sidebar.newChat')}
      >
        <span className="hidden sm:inline">{t('sidebar.newChatShort')}</span>
      </Button>
    </div>
  )
}
