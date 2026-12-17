import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { ProjectMaterial, WorkItemMaterialRole } from '../../api/types'
import { Modal } from '../ui/Modal'
import { Button } from '../ui/Button'
import { ProjectMaterialLibrary } from './ProjectMaterialLibrary'

export function ProjectMaterialPicker({ materials, linkedIds, pending, error, onClose, onSave }: {
  materials: ProjectMaterial[]
  linkedIds: string[]
  pending: boolean
  error: boolean
  onClose: () => void
  onSave: (ids: string[], role: WorkItemMaterialRole) => void
}): JSX.Element {
  const { t } = useTranslation()
  const [selected, setSelected] = useState<string[]>([])
  const [role, setRole] = useState<WorkItemMaterialRole>('source')
  return (
    <Modal open onClose={() => { if (!pending) onClose() }} title={t('project.workspace.redesign.attachDocuments')}
      description={t('project.workspace.redesign.attachHint')} size="lg"
      footer={<><Button variant="ghost" disabled={pending} onClick={onClose}>{t('common.cancel')}</Button>
        <Button disabled={pending || selected.length === 0} onClick={() => onSave(selected, role)}>{t('project.workspace.redesign.linkDocuments')}</Button></>}>
      <label className="mb-4 flex flex-wrap items-center gap-2 text-sm text-content">
        {t('project.workspace.redesign.materialRole')}
        <select value={role} disabled={pending} onChange={(event) => setRole(event.target.value as WorkItemMaterialRole)}
          className="rounded-lg border border-line bg-surface p-2 focus-visible:ring-2 focus-visible:ring-accent">
          {(['source', 'input', 'output'] as const).map((value) => <option key={value} value={value}>{t(`project.workspace.redesign.materialRole_${value}`)}</option>)}
        </select>
      </label>
      {error && <p role="alert" className="mb-3 text-sm text-content">{t('project.workspace.redesign.attachError')}</p>}
      <ProjectMaterialLibrary materials={materials.filter((file) => !linkedIds.includes(file.id))}
        selected={selected} select={(id) => { if (!pending) setSelected((ids) => ids.includes(id) ? ids.filter((value) => value !== id) : [...ids, id]) }} />
    </Modal>
  )
}
