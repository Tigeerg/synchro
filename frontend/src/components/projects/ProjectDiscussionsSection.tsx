import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { projectWorkspaceApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { WorkItem } from '../../api/types'
import type { ConversationsState } from '../../hooks/useConversations'
import { ProjectConversationsSection } from './ProjectConversationsSection'
import { WorkItemStatusBadge } from './WorkItemStatusBadge'

interface Props {
  projectId: string
  conversations: ConversationsState
  creating: boolean
  createError: string | null
  onCreate: () => void
  onAddExisting: () => void
}

/** Group only by persisted task/run associations, never by guessed conversation titles. */
export function ProjectDiscussionsSection(props: Props): JSX.Element {
  const { t } = useTranslation()
  const [items, setItems] = useState<WorkItem[]>([])
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    setItems([])
    setError(null)
    projectWorkspaceApi.listWorkItems(props.projectId, {}, controller.signal)
      .then((tasks) => { if (!controller.signal.aborted) setItems(tasks) })
      .catch((caught) => { if (!isAbortError(caught)) setError(toUserMessage(caught)) })
    return () => controller.abort()
  }, [props.projectId])
  const tasks = items.filter((item) => item.conversation_id)
  const taskChatIds = new Set(tasks.map((item) => item.conversation_id))
  const general = props.conversations.items.filter((item) => !taskChatIds.has(item.id))
  return <div className="space-y-6">
    <p className="text-sm leading-6 text-content-muted">{t('project.workspace.redesign.discussionsHint')}</p>
    {error ? <p role="alert" className="text-sm text-danger">{error}</p> : null}
    <section className="rounded-2xl border border-line bg-surface p-5">
      <h2 className="mb-4 text-lg font-semibold text-content">{t('project.workspace.redesign.generalDiscussions')}</h2>
      <ProjectConversationsSection {...props} conversations={{ ...props.conversations, items: general, total: Math.max(general.length, props.conversations.total - taskChatIds.size) }} />
    </section>
    <section className="rounded-2xl border border-line bg-surface p-5">
      <h2 className="text-lg font-semibold text-content">{t('project.workspace.redesign.taskDiscussions')}</h2>
      {tasks.length ? <ul className="mt-4 grid gap-3 md:grid-cols-2">{tasks.map((task) => <li key={task.id}><Link to={`/c/${task.conversation_id}`} className="flex items-center justify-between gap-3 rounded-xl border border-line p-4 text-sm text-content hover:border-accent"><span>{task.title}</span><WorkItemStatusBadge status={task.status} /></Link></li>)}</ul> : <p className="mt-3 text-sm leading-6 text-content-muted">{t('project.workspace.redesign.noTaskDiscussions')}</p>}
    </section>
  </div>
}
