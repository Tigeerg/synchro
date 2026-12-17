import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { projectWorkspaceApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  ProjectMaterial,
  TeamMember,
  WorkItem,
  WorkItemAssigneeKind,
  WorkItemCreateInput,
  WorkItemMaterialRole,
  WorkItemMaterialInput,
  WorkItemPriority,
  WorkItemStatus,
  WorkItemUpdateInput,
} from '../../api/types'
import { Button } from '../ui/Button'
import { Input, Textarea, controlClassName } from '../ui/Input'
import { Modal } from '../ui/Modal'

interface WorkItemFormDialogProps {
  open: boolean
  projectId: string
  /** `null` creates a new task; an existing item edits it. */
  item: WorkItem | null
  members: TeamMember[]
  materials: ProjectMaterial[]
  items: WorkItem[]
  initialDependencies?: string[]
  onSaved: (item: WorkItem) => void
  onClose: () => void
}

const STATUSES: WorkItemStatus[] = ['proposed', 'ready', 'in_progress', 'review', 'accepted']
const MATERIAL_ROLES: WorkItemMaterialRole[] = ['source', 'input', 'output']

function splitAssignee(value: string): { kind: WorkItemAssigneeKind; ref: string } | null {
  const separator = value.indexOf(':')
  if (separator <= 0) {
    return null
  }
  const kind = value.slice(0, separator)
  const ref = value.slice(separator + 1)
  if ((kind !== 'agent' && kind !== 'human') || !ref) {
    return null
  }
  return { kind, ref }
}

function assigneeValue(kind: string | null, ref: string | null): string {
  return kind && ref ? `${kind}:${ref}` : ''
}

/** Create/edit one project task (Stage A2 plan). */
export function WorkItemFormDialog({
  open,
  projectId,
  item,
  members,
  materials,
  items,
  initialDependencies,
  onSaved,
  onClose,
}: WorkItemFormDialogProps): JSX.Element {
  const { t } = useTranslation()
  const [title, setTitle] = useState('')
  const [goal, setGoal] = useState('')
  const [expectedResult, setExpectedResult] = useState('')
  const [status, setStatus] = useState<WorkItemStatus>('proposed')
  const [priority, setPriority] = useState<WorkItemPriority>('normal')
  const [assignee, setAssignee] = useState('')
  const [reviewer, setReviewer] = useState('')
  const [dependencies, setDependencies] = useState<string[]>([])
  const [materialIds, setMaterialIds] = useState<string[]>([])
  const [materialRole, setMaterialRole] = useState<WorkItemMaterialRole>('input')
  const [materialsChanged, setMaterialsChanged] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!open) {
      return
    }
    setTitle(item?.title ?? '')
    setGoal(item?.goal ?? '')
    setExpectedResult(item?.expected_result ?? '')
    setStatus((item?.status as WorkItemStatus | undefined) ?? 'proposed')
    setPriority(item?.priority ?? 'normal')
    setAssignee(assigneeValue(item?.assignee_kind ?? null, item?.assignee_ref ?? null))
    setReviewer(assigneeValue(item?.reviewer_kind ?? null, item?.reviewer_ref ?? null))
    setDependencies(item?.dependencies ?? initialDependencies ?? [])
    setMaterialIds([...new Set(item?.materials.map((material) => material.file_id) ?? [])])
    setMaterialRole('input')
    setMaterialsChanged(false)
    setError(null)
    setSaving(false)
  }, [open, item, initialDependencies])

  async function handleSubmit(): Promise<void> {
    if (saving) {
      return
    }
    if (!title.trim()) {
      setError(t('project.workspace.plan.titleRequired'))
      return
    }
    setSaving(true)
    setError(null)
    const parsedAssignee = splitAssignee(assignee)
    const parsedReviewer = splitAssignee(reviewer)
    const materialInput: WorkItemMaterialInput[] = materialIds.flatMap((fileId) => {
      const existing = item?.materials.filter((material) => material.file_id === fileId) ?? []
      if (existing.length === 0) return [{ file_id: fileId, role: materialRole }]
      // One file can have several roles; selecting another file must not rewrite them.
      return existing.map((material) => ({
        file_id: fileId,
        role: material.role === 'source' || material.role === 'output' ? material.role : 'input',
      }))
    })
    try {
      if (item) {
        const payload: WorkItemUpdateInput = {
          title: title.trim(),
          goal: goal.trim() || null,
          expected_result: expectedResult.trim() || null,
          status,
          priority,
          assignee_kind: parsedAssignee?.kind ?? null,
          assignee_ref: parsedAssignee?.ref ?? null,
          reviewer_kind: parsedReviewer?.kind ?? null,
          reviewer_ref: parsedReviewer?.ref ?? null,
          dependencies,
          ...(materialsChanged ? { materials: materialInput } : {}),
        }
        onSaved(await projectWorkspaceApi.updateWorkItem(projectId, item.id, payload))
      } else {
        const payload: WorkItemCreateInput = {
          title: title.trim(),
          ...(goal.trim() ? { goal: goal.trim() } : {}),
          ...(expectedResult.trim() ? { expected_result: expectedResult.trim() } : {}),
          status,
          priority,
          ...(parsedAssignee
            ? { assignee_kind: parsedAssignee.kind, assignee_ref: parsedAssignee.ref }
            : {}),
          ...(parsedReviewer
            ? { reviewer_kind: parsedReviewer.kind, reviewer_ref: parsedReviewer.ref }
            : {}),
          dependencies,
          ...(materialInput.length > 0 ? { materials: materialInput } : {}),
        }
        onSaved(await projectWorkspaceApi.createWorkItem(projectId, payload))
      }
      onClose()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setSaving(false)
    }
  }

  const memberValue = (member: TeamMember): string => `${member.kind}:${member.ref}`
  const missingDependencies = [...new Set([
    ...(item?.dependencies ?? initialDependencies ?? []), ...dependencies,
  ])].filter((id) => id === item?.id || !items.some((candidate) => candidate.id === id))

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={item ? t('project.workspace.plan.editTitle') : t('project.workspace.plan.createTitle')}
      size="lg"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={saving}>
            {t('common.cancel')}
          </Button>
          <Button variant="primary" loading={saving} onClick={() => void handleSubmit()}>
            {t('common.save')}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {error ? (
          <p role="alert" className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200">
            {error}
          </p>
        ) : null}

        <Input
          label={t('project.workspace.plan.fieldTitle')}
          value={title}
          onChange={(event) => setTitle(event.target.value)}
        />

        <Textarea
          label={t('project.workspace.plan.fieldGoal')}
          value={goal}
          onChange={(event) => setGoal(event.target.value)}
        />

        <Textarea
          label={t('project.workspace.plan.fieldExpected')}
          value={expectedResult}
          onChange={(event) => setExpectedResult(event.target.value)}
        />

        <div className="space-y-1.5">
          <label
            htmlFor="work-item-status"
            className="block text-sm font-medium text-content"
          >
            {t('project.workspace.plan.statusLabel')}
          </label>
          <select
            id="work-item-status"
            value={status}
            onChange={(event) => setStatus(event.target.value as WorkItemStatus)}
            className={controlClassName}
          >
            {STATUSES.map((value) => (
              <option key={value} value={value}>
                {t(`project.workspace.plan.status.${value}`)}
              </option>
            ))}
          </select>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="work-item-assignee" className="block text-sm font-medium text-content">
              {t('project.workspace.plan.fieldAssignee')}
            </label>
            <select
              id="work-item-assignee"
              value={assignee}
              onChange={(event) => setAssignee(event.target.value)}
              className={controlClassName}
            >
              <option value="">{t('project.workspace.plan.notChosen')}</option>
              {members.map((member) => (
                <option key={memberValue(member)} value={memberValue(member)}>
                    {member.project_title || member.name}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="work-item-reviewer" className="block text-sm font-medium text-content">
              {t('project.workspace.plan.fieldReviewer')}
            </label>
            <select
              id="work-item-reviewer"
              value={reviewer}
              onChange={(event) => setReviewer(event.target.value)}
              className={controlClassName}
            >
              <option value="">{t('project.workspace.plan.notChosen')}</option>
              {members.map((member) => (
                <option key={memberValue(member)} value={memberValue(member)}>
                    {member.project_title || member.name}
                </option>
              ))}
            </select>
          </div>
        </div>

        <label className="block space-y-1.5 text-sm font-medium text-content">
          <span>{t('project.workspace.redesign.priority')}</span>
          <select value={priority} onChange={(event) => setPriority(event.target.value as typeof priority)} className={controlClassName}>
            {(['low', 'normal', 'high', 'urgent'] as const).map((value) => (
              <option key={value} value={value}>{t(`project.workspace.redesign.priority_${value}`)}</option>
            ))}
          </select>
        </label>

        <fieldset className="space-y-2">
          <legend className="text-sm font-medium text-content">{t('project.workspace.plan.fieldDependencies')}</legend>
          <p className="text-xs text-content-muted">{t('project.workspace.redesign.dependencyHint')}</p>
          <div className="max-h-56 space-y-1 overflow-y-auto rounded-xl border border-line p-2">
            {items.filter((candidate) => candidate.id !== item?.id).map((candidate) => (
              <label key={candidate.id} className="flex cursor-pointer items-start gap-3 rounded-lg p-2 text-sm text-content hover:bg-elevated/10">
                <input type="checkbox" className="mt-1 h-4 w-4 shrink-0 accent-accent focus-visible:ring-2 focus-visible:ring-accent"
                  checked={dependencies.includes(candidate.id)}
                  onChange={(event) => setDependencies((current) => event.target.checked
                    ? [...current, candidate.id] : current.filter((id) => id !== candidate.id))} />
                <span className="min-w-0 break-words">{candidate.title}</span>
              </label>
            ))}
            {missingDependencies.map((id) => (
              <label key={id} className="flex cursor-pointer items-start gap-3 rounded-lg p-2 text-sm text-content">
                <input type="checkbox" className="mt-1 h-4 w-4 shrink-0 accent-accent focus-visible:ring-2 focus-visible:ring-accent"
                  checked={dependencies.includes(id)}
                  onChange={(event) => setDependencies((current) => event.target.checked
                    ? [...current, id] : current.filter((dependency) => dependency !== id))} />
                <span className="min-w-0 break-words">{t('project.workspace.redesign.missingDependency')} · {id}</span>
              </label>
            ))}
            {items.filter((candidate) => candidate.id !== item?.id).length === 0 && missingDependencies.length === 0 ? (
              <p className="p-2 text-sm text-content-muted">{t('project.workspace.redesign.noDependencies')}</p>
            ) : null}
          </div>
        </fieldset>

        {materials.length > 0 ? (
          <div className="space-y-1.5">
            <label
              htmlFor="work-item-materials"
              className="block text-sm font-medium text-content"
            >
              {t('project.workspace.plan.fieldMaterials')}
            </label>
            <div id="work-item-materials" role="group" aria-label={t('project.workspace.plan.fieldMaterials')}
              className="max-h-48 overflow-y-auto rounded-xl border border-line p-2">
              {materials.map((material) => (
                <label key={material.id} className="flex cursor-pointer items-start gap-3 rounded-lg p-2 text-sm text-content hover:bg-elevated/10">
                  <input type="checkbox" checked={materialIds.includes(material.id)}
                    className="mt-1 h-4 w-4 shrink-0 accent-accent focus-visible:ring-2 focus-visible:ring-accent"
                    onChange={(event) => {
                      setMaterialsChanged(true)
                      setMaterialIds((current) => event.target.checked ? [...current, material.id] : current.filter((id) => id !== material.id))
                    }} />
                  <span className="min-w-0 break-words">{material.name}</span>
                </label>
              ))}
            </div>
            <select
              aria-label={`${t('project.workspace.plan.fieldMaterials')} role`}
              value={materialRole}
              onChange={(event) => {
                setMaterialsChanged(true)
                setMaterialRole(event.target.value as WorkItemMaterialRole)
              }}
              className={controlClassName}
            >
              {MATERIAL_ROLES.map((role) => (
                <option key={role} value={role}>
                  {t(`project.workspace.plan.materialRole.${role}`)}
                </option>
              ))}
            </select>
          </div>
        ) : null}
      </div>
    </Modal>
  )
}
