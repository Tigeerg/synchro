import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { App } from './App'
import { AuthProvider } from './auth/AuthContext'
import { ErrorBoundary } from './components/ui/ErrorBoundary'
import { LanguageProvider } from './i18n/LanguageProvider'
import { setupPwaUpdates } from './lib/pwa'
import './index.css'

setupPwaUpdates()

const container = document.getElementById('root')
if (!container) {
  throw new Error('Root element #root is missing')
}

createRoot(container).render(
  <StrictMode>
    <LanguageProvider>
      <ErrorBoundary>
        <BrowserRouter>
          <AuthProvider>
            <App />
          </AuthProvider>
        </BrowserRouter>
      </ErrorBoundary>
    </LanguageProvider>
  </StrictMode>,
)
