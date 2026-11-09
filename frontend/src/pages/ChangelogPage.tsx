import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Markdown } from '../components/chat/Markdown'
import { ChevronLeftIcon } from '../components/ui/Icons'

/**
 * Release notes page: renders the project CHANGELOG (copied to
 * `public/changelog.md` at build time) so users can see what changed in each
 * version.
 */
export function ChangelogPage(): JSX.Element {
  const { t } = useTranslation()
  const [content, setContent] = useState<string | null>(null)
  const [error, setError] = useState(false)

  useEffect(() => {
    let alive = true
    fetch('/changelog.md')
      .then((response) => {
        if (!response.ok) {
          throw new Error('changelog unavailable')
        }
        return response.text()
      })
      .then((text) => {
        if (alive) {
          setContent(text)
        }
      })
      .catch(() => {
        if (alive) {
          setError(true)
        }
      })
    return () => {
      alive = false
    }
  }, [])

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-3xl px-4 py-6 sm:px-6">
          <Link
            to="/"
            className="inline-flex items-center gap-1 text-sm text-content-muted hover:text-content"
          >
            <ChevronLeftIcon className="h-4 w-4" />
            {t('changelog.back')}
          </Link>
          <h1 className="mt-3 text-xl font-semibold text-content">{t('changelog.title')}</h1>
          <p className="mt-1 text-sm text-content-muted">{t('changelog.description')}</p>
          <div className="mt-5 rounded-2xl border border-line bg-elevated/[0.05] p-4">
            {error ? (
              <p role="alert" className="text-sm text-red-300">
                {t('changelog.error')}
              </p>
            ) : content === null ? (
              <p className="text-sm text-content-muted">{t('changelog.loading')}</p>
            ) : (
              <Markdown content={content} />
            )}
          </div>
        </div>
      </div>
    </div>
  )
}