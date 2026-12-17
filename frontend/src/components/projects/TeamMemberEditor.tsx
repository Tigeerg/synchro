import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { projectWorkspaceApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { Skill, TeamMember } from '../../api/types'
import { Button } from '../ui/Button'
import { Input, Textarea, controlClassName } from '../ui/Input'
import { Modal } from '../ui/Modal'

interface Props {
  projectId: string
  member: TeamMember
  members: TeamMember[]
  skills: Skill[]
  onClose: () => void
  onSaved: () => void
}

export function TeamMemberEditor({ projectId, member, members, skills, onClose, onSaved }: Props): JSX.Element {
  const { t } = useTranslation()
  const [title, setTitle] = useState(member.project_title || member.name)
  const [purpose, setPurpose] = useState(member.responsibility || '')
  const [manager, setManager] = useState(member.reports_to || '')
  const [handoff, setHandoff] = useState(member.hands_off_to || '')
  const [reviewer, setReviewer] = useState(member.reviews || '')
  const [selected, setSelected] = useState(member.project_skills ?? [])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const peers = members.filter((entry) => entry.ref !== member.ref)
  async function save(): Promise<void> {
    setBusy(true)
    setError(null)
    try {
      await projectWorkspaceApi.updateTeamMember(projectId, member.ref, {
        project_title: title.trim() || null, responsibility: purpose.trim() || null,
        reports_to: manager || null, hands_off_to: handoff || null,
        reviews: reviewer || null, project_skills: selected,
      })
      onSaved()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setBusy(false)
    }
  }
  const fields = [
    { key: 'reportsTo', value: manager, set: setManager },
    { key: 'handsOffLabel', value: handoff, set: setHandoff },
    { key: 'reviewsWho', value: reviewer, set: setReviewer },
  ]
  return <Modal open onClose={onClose} title={t('project.workspace.redesign.configureRole')} size="lg" footer={<><Button variant="ghost" onClick={onClose}>{t('common.cancel')}</Button><Button variant="primary" loading={busy} onClick={() => void save()}>{t('common.save')}</Button></>}>
    <div className="space-y-4">
      {error ? <p role="alert" className="text-sm text-danger">{error}</p> : null}
      <Input label={t('project.workspace.redesign.roleTitle')} value={title} onChange={(event) => setTitle(event.target.value)} />
      <Textarea label={t('project.workspace.redesign.rolePurpose')} value={purpose} onChange={(event) => setPurpose(event.target.value)} />
      {fields.map((field) => <label key={field.key} className="block space-y-2 text-sm text-content"><span>{t(`project.workspace.redesign.${field.key}`)}</span><select className={controlClassName} value={field.value} onChange={(event) => field.set(event.target.value)}><option value="">{t('project.workspace.redesign.unconfigured')}</option>{peers.map((peer) => <option key={peer.ref} value={peer.kind === 'human' ? 'owner' : peer.ref}>{peer.kind === 'human' ? t('common.owner') : peer.project_title || peer.name}</option>)}</select></label>)}
      <fieldset><legend className="text-sm font-medium text-content">{t('project.workspace.redesign.projectCapabilities')}</legend><p className="my-2 text-xs leading-5 text-content-muted">{t('project.workspace.redesign.capabilitiesHint')}</p><div className="max-h-72 space-y-2 overflow-auto">{skills.filter((skill) => member.skills.includes(skill.key)).map((skill) => <label key={skill.key} className="flex cursor-pointer items-start gap-3 rounded-xl border border-line p-3"><input type="checkbox" className="mt-1" checked={selected.includes(skill.key)} onChange={(event) => setSelected((current) => event.target.checked ? [...current, skill.key] : current.filter((key) => key !== skill.key))} /><span><span className="block text-sm text-content">{skill.name}</span><span className="mt-1 block text-xs leading-5 text-content-muted">{skill.description}</span></span></label>)}</div></fieldset>
    </div>
  </Modal>
}
