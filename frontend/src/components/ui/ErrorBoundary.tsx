import { Component, type ErrorInfo, type ReactNode } from 'react'
import i18n from '../../i18n'

interface ErrorBoundaryProps {
  children: ReactNode
}

interface ErrorBoundaryState {
  failed: boolean
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { failed: false }

  static getDerivedStateFromError(): ErrorBoundaryState {
    return { failed: true }
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('Unhandled UI error', error, info.componentStack)
  }

  render(): ReactNode {
    if (this.state.failed) {
      return (
        <div className="flex min-h-[100dvh] items-center justify-center bg-ink-950 px-6 text-center text-slate-200">
          <div className="max-w-md">
            <h1 className="text-xl font-semibold text-slate-50">
              {i18n.t('errorBoundary.title')}
            </h1>
            <p className="mt-2 text-sm leading-6 text-slate-400">
              {i18n.t('errorBoundary.description')}
            </p>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="mt-5 rounded-xl bg-gradient-to-r from-accent to-mint px-4 py-2.5 text-sm font-medium text-ink-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 focus-visible:ring-offset-ink-950"
            >
              {i18n.t('errorBoundary.reload')}
            </button>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}
