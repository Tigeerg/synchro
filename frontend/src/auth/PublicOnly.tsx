import { useTranslation } from 'react-i18next'
import { Navigate } from 'react-router-dom'
import { useAuth } from './AuthContext'
import { FullScreenLoader } from '../components/ui/FullScreenLoader'

interface PublicOnlyProps {
  children: JSX.Element
}

export function PublicOnly({ children }: PublicOnlyProps): JSX.Element {
  const { t } = useTranslation()
  const { status } = useAuth()

  if (status === 'loading') {
    return <FullScreenLoader label={t('common.sessionChecking')} />
  }

  if (status === 'authenticated') {
    return <Navigate to="/" replace />
  }

  return children
}
