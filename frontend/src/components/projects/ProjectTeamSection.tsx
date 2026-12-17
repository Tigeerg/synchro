import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { projectWorkspaceApi, skillsApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { ProjectTeam, Skill, TeamMember, WorkItem } from '../../api/types'
import { Button } from '../ui/Button'
import { RefreshIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'
import { TeamMemberEditor } from './TeamMemberEditor'
import { TeamHierarchy } from './TeamHierarchy'
import { WorkItemStatusBadge } from './WorkItemStatusBadge'

interface Props {
  projectId: string
  onOpenChat?: () => void
  onOpenTask?: (id: string) => void
}

/** Explicit reporting lines and actual assignments; array order is never authority. */
export function ProjectTeamSection({ projectId, onOpenChat, onOpenTask }: Props): JSX.Element {
  const { t } = useTranslation()
  const [data, setData] = useState<ProjectTeam | null>(null)
  const [items, setItems] = useState<WorkItem[]>([])
  const [skills, setSkills] = useState<Skill[]>([])
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [editing, setEditing] = useState<TeamMember | null>(null)
  const load = useCallback(async (signal?: AbortSignal) => {
    setError(null)
    setLoading(true)
    try {
      const [team, tasks, catalog] = await Promise.all([
        projectWorkspaceApi.team(projectId, signal),
        projectWorkspaceApi.listWorkItems(projectId, {}, signal),
        skillsApi.list(signal),
      ])
      if (signal?.aborted) return
      setData(team)
      setItems(tasks)
      setSkills(catalog.items)
    } catch (caught) {
      if (!isAbortError(caught)) setError(toUserMessage(caught))
    } finally {
      if (!signal?.aborted) setLoading(false)
    }
  }, [projectId])
  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load])
  const members = data?.members ?? []
  const label = (ref: string | null | undefined): string => {
    if (!ref) return t('project.workspace.redesign.unconfigured')
    const member = members.find((entry) => entry.ref === ref || (ref === 'owner' && entry.kind === 'human'))
    return member ? (member.kind === 'human' ? t('common.owner') : member.project_title || member.name) : t('project.workspace.redesign.unconfigured')
  }
  const assigned = (member: TeamMember): WorkItem[] => items.filter((item) => item.assignee_kind === member.kind && item.assignee_ref === member.ref)

  return <section aria-labelledby="project-team-title" className="space-y-6">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><h2 id="project-team-title" className="text-lg font-semibold text-content">{t('project.workspace.team.title')}</h2><p className="mt-1 text-sm leading-6 text-content-muted">{t('project.workspace.redesign.teamHint')}</p></div>
      <div className="flex gap-2">
        {onOpenChat ? <Button variant="secondary" onClick={onOpenChat}>{t('project.workspace.redesign.discussions')}</Button> : null}
        <Button variant="ghost" size="icon" aria-label={t('project.workspace.reload')} onClick={() => void load()}><RefreshIcon /></Button>
      </div>
    </div>
    {error ? <p role="alert" className="text-sm text-danger">{error}<Button variant="ghost" onClick={() => void load()}>{t('common.retry')}</Button></p> : null}
    {loading && !data ? <Spinner /> : null}
    {data ? <>
      <section className="rounded-2xl border border-line bg-surface p-5">
        <h3 className="font-medium text-content">{t('project.workspace.redesign.accountability')}</h3>
        <p className="mt-1 text-xs leading-5 text-content-muted">{t('project.workspace.redesign.accountabilityHint')}</p>
        <TeamHierarchy members={members} onSelect={setEditing} />
      </section>
      <div className="grid items-start gap-4 md:grid-cols-2 2xl:grid-cols-3">
        {members.map((member) => {
          const tasks = assigned(member)
          const projectSkills = (member.project_skills ?? []).map((key) => skills.find((skill) => skill.key === key)).filter((skill): skill is Skill => Boolean(skill))
          return <article key={`${member.kind}-${member.ref}`} className="rounded-2xl border border-line bg-surface p-5">
            <div className="flex items-start justify-between gap-2"><h3 className="font-semibold text-content">{member.kind === 'human' ? t('common.owner') : member.project_title || member.name}</h3><span className="text-xs text-content-muted">{t(`project.workspace.team.${member.kind === 'agent' ? 'agent' : 'human'}`)}</span></div>
            <p className="mt-3 text-sm leading-6 text-content-muted">{member.kind === 'human' ? t('project.workspace.redesign.ownerPurpose') : member.responsibility || t('project.workspace.redesign.noAssignments')}</p>
            {member.kind === 'agent' ? <p className="mt-2 text-xs text-content-muted">{t('project.workspace.redesign.reportsTo')}: {label(member.reports_to)}</p> : null}
            {member.hands_off_to ? <p className="mt-1 text-xs text-content-muted">{t('project.workspace.redesign.handsOffLabel')}: {label(member.hands_off_to)}</p> : null}
            {member.kind === 'agent' && member.reviews ? <p className="mt-1 text-xs text-content-muted">{t('project.workspace.redesign.reviewsWho')}: {label(member.reviews)}</p> : null}
            <h4 className="mt-4 text-xs font-medium text-content">{t('project.workspace.redesign.assignedWork')}</h4>
            {tasks.length ? <ul className="mt-2 space-y-2">{tasks.map((item) => <li key={item.id}><button type="button" onClick={() => onOpenTask?.(item.id)} className="flex w-full flex-wrap items-center justify-between gap-2 rounded-lg border border-line p-2 text-left text-sm text-content hover:border-accent focus-visible:ring-2 focus-visible:ring-accent"><span>{item.title}</span><WorkItemStatusBadge status={item.status} /></button></li>)}</ul> : <p className="mt-2 text-xs text-content-muted">{t('project.workspace.redesign.noAssignments')}</p>}
            {projectSkills.length ? <div className="mt-4"><h4 className="text-xs font-medium text-content">{t('project.workspace.redesign.projectCapabilities')}</h4><ul className="mt-2 space-y-2">{projectSkills.map((skill) => <li key={skill.key}><p className="text-sm text-content">{skill.name}</p><p className="mt-0.5 text-xs leading-5 text-content-muted">{skill.description}</p></li>)}</ul></div> : null}
            {member.model ? <p className="mt-4 text-xs text-content-muted">{t('project.workspace.team.model')}: {member.model}</p> : null}
            {member.kind === 'agent' ? <Button variant="secondary" size="sm" className="mt-4" onClick={() => setEditing(member)}>{t('project.workspace.redesign.configureRole')}</Button> : null}
          </article>
        })}
      </div>
      <section className="rounded-2xl border border-line bg-surface p-5">
        <h3 className="font-medium text-content">{t('project.workspace.redesign.workHandoffs')}</h3>
        <p className="mt-1 text-xs leading-5 text-content-muted">{t('project.workspace.redesign.workHandoffsHint')}</p>
        <ul className="mt-4 divide-y divide-line">{items.map((item) => <li key={item.id} className="flex flex-wrap items-center justify-between gap-3 py-3"><button type="button" className="text-left text-sm text-accent hover:underline" onClick={() => onOpenTask?.(item.id)}>{item.title}</button><span className="text-xs text-content-muted">{label(item.assignee_ref)} → {label(item.reviewer_ref)} → {t('common.owner')}</span></li>)}</ul>
      </section>
    </> : null}
    {editing ? <TeamMemberEditor projectId={projectId} member={editing} members={members} skills={skills} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); void load() }} /> : null}
  </section>
}
