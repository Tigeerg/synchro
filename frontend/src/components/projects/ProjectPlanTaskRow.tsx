import { useTranslation } from 'react-i18next'
import type { WorkItem } from '../../api/types'
import { Button } from '../ui/Button'
import { WorkItemHoldBadge, WorkItemStatusBadge } from './WorkItemStatusBadge'

interface Props {
  item: WorkItem
  items: WorkItem[]
  assignee: string
  onOpen: (id: string) => void
  onFollowing: (id: string) => void
  onMove?: (direction: -1 | 1) => void
  first?: boolean
  last?: boolean
  busy: boolean
}

export function ProjectPlanTaskRow({ item, items, assignee, onOpen, onFollowing, onMove, first, last, busy }: Props): JSX.Element {
  const { t } = useTranslation()
  return (
    <article className="min-w-0 rounded-2xl border border-line bg-surface/60 p-4">
      <div className="flex flex-wrap items-start gap-2">
        <button type="button" onClick={() => onOpen(item.id)}
          aria-label={t('project.workspace.plan.openCard', { title: item.title })}
          className="min-w-0 flex-1 break-words text-left text-base font-semibold text-content hover:text-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
          {item.title}
        </button>
        <WorkItemStatusBadge status={item.status} />
        <WorkItemHoldBadge hold={item.hold} />
      </div>
      {item.goal ? <p className="mt-2 line-clamp-2 whitespace-pre-wrap text-sm text-content-muted">{item.goal}</p> : null}
      <div className="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-xs text-content-muted">
        <span>{t('project.workspace.plan.assignee')}: <span className="text-content">{assignee || t('project.workspace.plan.unassigned')}</span></span>
        <span>{t('project.workspace.redesign.priority')}: <span className="text-content">{t(`project.workspace.redesign.priority_${item.priority ?? 'normal'}`)}</span></span>
      </div>
      {item.dependencies.length > 0 ? (
        <div className="mt-3 text-xs text-content-muted">
          <p>{t('project.workspace.plan.card.dependencies')}</p>
          <ul className="mt-1 flex flex-wrap gap-2">
            {item.dependencies.map((id) => {
              const dependency = items.find((candidate) => candidate.id === id)
              return <li key={id}><button type="button" onClick={() => onOpen(id)} disabled={!dependency}
                className="rounded-lg border border-line px-2 py-1 text-left text-content hover:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60">
                {dependency?.title ?? t('project.workspace.redesign.missingDependency')}
              </button></li>
            })}
          </ul>
        </div>
      ) : <p className="mt-3 text-xs text-content-muted">{t('project.workspace.redesign.independentTask')}</p>}
      <div className="mt-3 flex flex-wrap items-center gap-1 border-t border-line pt-2">
        <Button variant="ghost" size="sm" onClick={() => onOpen(item.id)}>{t('project.workspace.redesign.openTask')}</Button>
        <Button variant="ghost" size="sm" onClick={() => onFollowing(item.id)}>{t('project.workspace.redesign.addFollowing')}</Button>
        {onMove ? <div className="ml-auto flex gap-1">
          <Button variant="ghost" size="sm" disabled={busy || first} aria-label={t('project.workspace.redesign.moveUp', { title: item.title })} onClick={() => onMove(-1)}>↑</Button>
          <Button variant="ghost" size="sm" disabled={busy || last} aria-label={t('project.workspace.redesign.moveDown', { title: item.title })} onClick={() => onMove(1)}>↓</Button>
        </div> : null}
      </div>
    </article>
  )
}
