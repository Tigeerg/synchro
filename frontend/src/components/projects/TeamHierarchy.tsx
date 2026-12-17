import { useTranslation } from 'react-i18next'
import type { TeamMember } from '../../api/types'

interface Props {
  members: TeamMember[]
  onSelect: (member: TeamMember) => void
}

/** Only configured reporting lines are drawn. A hand-off is not a reporting line. */
export function TeamHierarchy({ members, onSelect }: Props): JSX.Element {
  const { t } = useTranslation()
  const agents = members.filter((member) => member.kind === 'agent')
  const owner = members.find((member) => member.kind === 'human')
  const node = (member: TeamMember, ancestors: string[] = []): JSX.Element => {
    const children = agents.filter((entry) => entry.reports_to === member.ref || (member.kind === 'human' && entry.reports_to === 'owner'))
    return <li key={member.ref} className="min-w-0 py-2">
      <button type="button" disabled={member.kind === 'human'} onClick={() => onSelect(member)} className="rounded-xl border border-line bg-surface px-4 py-3 text-left text-sm text-content hover:border-accent focus-visible:ring-2 focus-visible:ring-accent">
        <span className="block font-medium">{member.kind === 'human' ? t('common.owner') : member.project_title || member.name}</span>
        <span className="mt-1 block text-xs text-content-muted">{member.kind === 'human' ? t('project.workspace.redesign.finalApproval') : t('project.workspace.redesign.configureRole')}</span>
      </button>
      {children.length && !ancestors.includes(member.ref) ? <ul className="ml-6 mt-1 border-l-2 border-accent/30 pl-5">{children.map((child) => node(child, [...ancestors, member.ref]))}</ul> : null}
    </li>
  }
  const unassigned = agents.filter((member) => !member.reports_to || !members.some((entry) => entry.ref === member.reports_to || (entry.kind === 'human' && member.reports_to === 'owner')))
  return <div className="mt-4 grid items-start gap-6 md:grid-cols-2">
    <ul>{owner ? node(owner) : null}</ul>
    {unassigned.length ? <div><h4 className="text-xs font-medium text-content-muted">{t('project.workspace.redesign.noManager')}</h4><p className="mt-1 text-xs leading-5 text-content-muted">{t('project.workspace.redesign.noManagerHint')}</p><ul className="mt-2">{unassigned.map((member) => node(member))}</ul></div> : null}
  </div>
}
