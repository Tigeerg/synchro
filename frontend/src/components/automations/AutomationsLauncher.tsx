import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { automationsApi } from '../../api/endpoints'
import { isAbortError } from '../../api/errors'
import { Button } from '../ui/Button'
import { ClockIcon } from '../ui/Icons'
import { Modal } from '../ui/Modal'
import { AutomationsPanel } from './AutomationsPanel'
import {
  automationsUnavailable,
  isAutomationsNotFound,
  markAutomationsUnavailable,
} from './automationAvailability'

interface AutomationsLauncherProps {
  conversationId: string
}

/**
 * Entry point for scheduled prompts in a chat header: a soft-gated button that
 * opens the {@link AutomationsPanel}. When the server disables the feature
 * (`404`) it renders nothing and never probes again this session.
 */
export function AutomationsLauncher({ conversationId }: AutomationsLauncherProps): JSX.Element | null {
  const { t } = useTranslation()
  const [available, setAvailable] = useState(() => !automationsUnavailable())
  const [checked, setChecked] = useState(() => automationsUnavailable())
  const [open, setOpen] = useState(false)

  useEffect(() => {
    if (automationsUnavailable()) {
      setAvailable(false)
      setChecked(true)
      return
    }
    const controller = new AbortController()
    let alive = true
    automationsApi
      .listForConversation(conversationId, controller.signal)
      .then(() => {
        if (alive) {
          setAvailable(true)
          setChecked(true)
        }
      })
      .catch((error: unknown) => {
        if (isAbortError(error)) {
          return
        }
        if (isAutomationsNotFound(error)) {
          markAutomationsUnavailable()
        }
        if (alive) {
          setAvailable(false)
          setChecked(true)
        }
      })
    return () => {
      alive = false
      controller.abort()
    }
  }, [conversationId])

  if (!checked || !available) {
    return null
  }

  return (
    <>
      <Button
        variant="ghost"
        size="sm"
        className="shrink-0"
        onClick={() => setOpen(true)}
        aria-haspopup="dialog"
        aria-label={t('automations.openButton')}
        title={t('automations.openButton')}
        icon={<ClockIcon className="h-4 w-4" />}
      >
        {t('automations.openButton')}
      </Button>
      <Modal
        open={open}
        onClose={() => setOpen(false)}
        title={t('automations.title')}
        description={t('automations.description')}
        size="md"
      >
        <AutomationsPanel conversationId={conversationId} />
      </Modal>
    </>
  )
}
