import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { NewsDigest, NewsItem, NewsSource } from '../../api/types'
import { newsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import { cn } from '../../lib/cn'
import { Button } from '../ui/Button'
import { EmptyState } from '../ui/EmptyState'
import { AlertIcon, PlusIcon, RefreshIcon, TrashIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'

type Mode = 'feed' | 'digest'

function formatDate(iso: string | null): string {
  if (!iso) {
    return ''
  }
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) {
    return ''
  }
  return date.toLocaleString(undefined, { dateStyle: 'short', timeStyle: 'short' })
}

/** News tab: sources, a deduplicated feed, and a topic digest. */
export function NewsPanel(): JSX.Element {
  const { t } = useTranslation()
  const [mode, setMode] = useState<Mode>('feed')
  const [sources, setSources] = useState<NewsSource[]>([])
  const [items, setItems] = useState<NewsItem[]>([])
  const [digest, setDigest] = useState<NewsDigest | null>(null)
  const [unreadOnly, setUnreadOnly] = useState(false)
  const [loading, setLoading] = useState(true)
  const [fetching, setFetching] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [showForm, setShowForm] = useState(false)
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [topics, setTopics] = useState('')

  const aliveRef = useRef(true)

  const load = useCallback(async (): Promise<void> => {
    setError(null)
    const [sourceR, itemR, digestR] = await Promise.allSettled([
      newsApi.sources.list(),
      newsApi.items.list({ unread_only: unreadOnly, limit: 100 }),
      newsApi.digest(),
    ])
    if (!aliveRef.current) {
      return
    }
    if (sourceR.status === 'fulfilled') {
      setSources(sourceR.value.items)
    }
    if (itemR.status === 'fulfilled') {
      setItems(itemR.value.items)
    }
    if (digestR.status === 'fulfilled') {
      setDigest(digestR.value)
    }
    if (sourceR.status === 'rejected' && itemR.status === 'rejected' && digestR.status === 'rejected') {
      setError(toUserMessage(itemR.reason))
    }
    setLoading(false)
  }, [unreadOnly])

  useEffect(() => {
    aliveRef.current = true
    return () => {
      aliveRef.current = false
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  async function runFetch(): Promise<void> {
    setFetching(true)
    setNotice(null)
    setError(null)
    try {
      const result = await newsApi.fetch()
      const parts = [t('assistant.newsFetched', { created: result.created })]
      if (result.duplicates > 0) {
        parts.push(t('assistant.newsDuplicates', { count: result.duplicates }))
      }
      if (result.errors.length > 0) {
        parts.push(t('assistant.newsFetchErrors', { count: result.errors.length }))
      }
      setNotice(parts.join(' · '))
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setFetching(false)
    }
  }

  async function addSource(): Promise<void> {
    if (!name.trim() || !url.trim()) {
      return
    }
    setError(null)
    try {
      await newsApi.sources.create({
        name: name.trim(),
        url: url.trim(),
        topics: topics
          .split(',')
          .map((topic) => topic.trim())
          .filter(Boolean),
      })
      setName('')
      setUrl('')
      setTopics('')
      setShowForm(false)
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    }
  }

  async function removeSource(id: string): Promise<void> {
    setError(null)
    try {
      await newsApi.sources.remove(id)
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    }
  }

  async function toggleRead(item: NewsItem): Promise<void> {
    try {
      await newsApi.items.markRead(item.id, !item.read)
      setItems((current) =>
        current.map((row) => (row.id === item.id ? { ...row, read: !item.read } : row)),
      )
    } catch (caught) {
      setError(toUserMessage(caught))
    }
  }

  function renderItem(item: NewsItem): JSX.Element {
    return (
      <li
        key={item.id}
        className={cn(
          'flex items-start gap-3 rounded-xl border border-line px-3 py-2.5',
          item.read ? 'bg-transparent' : 'bg-surface/60',
        )}
      >
        <div className="min-w-0 flex-1">
          <div className="flex items-start gap-2">
            {!item.read ? (
              <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-accent" aria-hidden="true" />
            ) : null}
            {item.url ? (
              <a
                href={item.url}
                target="_blank"
                rel="noreferrer noopener"
                className="min-w-0 break-words text-sm font-medium text-content hover:text-accent-soft hover:underline"
              >
                {item.title}
              </a>
            ) : (
              <span className="min-w-0 break-words text-sm font-medium text-content">
                {item.title}
              </span>
            )}
          </div>
          {item.summary ? (
            <p className="mt-0.5 line-clamp-2 break-words text-xs text-content-muted">
              {item.summary}
            </p>
          ) : null}
          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-content-muted">
            {item.published_at ? <span>{formatDate(item.published_at)}</span> : null}
            {(item.topics ?? []).map((topic) => (
              <span key={topic} className="rounded-full bg-elevated/[0.08] px-2 py-0.5">
                {topic}
              </span>
            ))}
          </div>
        </div>
        <button
          type="button"
          onClick={() => void toggleRead(item)}
          className="shrink-0 rounded p-1 text-[11px] text-content-muted hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          {item.read ? t('assistant.newsMarkUnread') : t('assistant.newsMarkRead')}
        </button>
      </li>
    )
  }

  if (loading) {
    return (
      <div className="flex justify-center py-10">
        <Spinner size="sm" label={t('tasks.loading')} />
      </div>
    )
  }

  return (
    <div className="space-y-4">
      {error ? (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      ) : null}
      {notice ? (
        <p className="rounded-xl border border-accent/20 bg-accent/[0.06] px-3 py-2 text-sm text-accent-soft">
          {notice}
        </p>
      ) : null}

      {/* Sources + actions */}
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            icon={<RefreshIcon className="h-4 w-4" />}
            onClick={() => void runFetch()}
            disabled={fetching || sources.length === 0}
          >
            {fetching ? t('assistant.newsFetching') : t('assistant.newsFetch')}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            icon={<PlusIcon className="h-4 w-4" />}
            onClick={() => setShowForm((value) => !value)}
          >
            {t('assistant.newsAddSource')}
          </Button>
        </div>

        {showForm ? (
          <div className="space-y-2 rounded-xl border border-line bg-surface/60 p-3">
            <input
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder={t('assistant.newsSourceName')}
              maxLength={200}
              className="w-full rounded-lg border border-line bg-surface/80 px-3 py-1.5 text-sm text-content placeholder:text-content-muted focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
            />
            <input
              value={url}
              onChange={(event) => setUrl(event.target.value)}
              placeholder={t('assistant.newsSourceUrl')}
              maxLength={2000}
              className="w-full rounded-lg border border-line bg-surface/80 px-3 py-1.5 text-sm text-content placeholder:text-content-muted focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
            />
            <input
              value={topics}
              onChange={(event) => setTopics(event.target.value)}
              placeholder={t('assistant.newsSourceTopics')}
              maxLength={200}
              className="w-full rounded-lg border border-line bg-surface/80 px-3 py-1.5 text-sm text-content placeholder:text-content-muted focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
            />
            <div className="flex justify-end gap-2">
              <Button variant="ghost" size="sm" onClick={() => setShowForm(false)}>
                {t('common.cancel')}
              </Button>
              <Button
                variant="primary"
                size="sm"
                onClick={() => void addSource()}
                disabled={!name.trim() || !url.trim()}
              >
                {t('assistant.newsSaveSource')}
              </Button>
            </div>
          </div>
        ) : null}

        {sources.length > 0 ? (
          <div className="flex flex-wrap gap-1.5">
            {sources.map((source) => (
              <span
                key={source.id}
                className="inline-flex items-center gap-1 rounded-full border border-line px-2.5 py-1 text-xs text-content-muted"
              >
                {source.name}
                <button
                  type="button"
                  onClick={() => void removeSource(source.id)}
                  className="rounded p-0.5 text-content-muted/60 hover:text-red-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  aria-label={t('assistant.newsRemoveSource')}
                >
                  <TrashIcon className="h-3 w-3" />
                </button>
              </span>
            ))}
          </div>
        ) : (
          <p className="text-xs text-content-muted">{t('assistant.newsNoSources')}</p>
        )}
      </div>

      {/* Feed / digest switch */}
      <div className="flex items-center gap-1.5">
        <button
          type="button"
          onClick={() => setMode('feed')}
          aria-pressed={mode === 'feed'}
          className={cn(
            'rounded-full px-3 py-1.5 text-xs font-medium',
            mode === 'feed'
              ? 'bg-accent/15 text-accent-soft'
              : 'text-content-muted hover:bg-elevated/[0.06]',
          )}
        >
          {t('assistant.newsFeed')}
        </button>
        <button
          type="button"
          onClick={() => setMode('digest')}
          aria-pressed={mode === 'digest'}
          className={cn(
            'rounded-full px-3 py-1.5 text-xs font-medium',
            mode === 'digest'
              ? 'bg-accent/15 text-accent-soft'
              : 'text-content-muted hover:bg-elevated/[0.06]',
          )}
        >
          {t('assistant.newsDigest')}
        </button>
        {mode === 'feed' ? (
          <label className="ml-auto inline-flex items-center gap-1.5 text-xs text-content-muted">
            <input
              type="checkbox"
              className="h-3.5 w-3.5 accent-accent"
              checked={unreadOnly}
              onChange={(event) => setUnreadOnly(event.target.checked)}
            />
            {t('assistant.newsUnreadOnly')}
          </label>
        ) : null}
      </div>

      {mode === 'feed' ? (
        items.length > 0 ? (
          <ul className="space-y-2">{items.map(renderItem)}</ul>
        ) : (
          <EmptyState
            compact
            title={t('assistant.newsEmpty')}
            description={t('assistant.newsEmptyHint')}
          />
        )
      ) : digest && digest.sections.length > 0 ? (
        <div className="space-y-4">
          {digest.sections.map((section) => (
            <section key={section.topic || 'misc'} className="space-y-2">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-content-muted">
                {section.topic || t('assistant.newsMiscTopic')}
              </h3>
              <ul className="space-y-2">{section.items.map(renderItem)}</ul>
            </section>
          ))}
        </div>
      ) : (
        <EmptyState compact title={t('assistant.newsEmpty')} description={t('assistant.newsEmptyHint')} />
      )}
    </div>
  )
}