import { useTranslation } from 'react-i18next'
import type { ProjectMaterial, WorkItem } from '../../api/types'
import { Button } from '../ui/Button'
import { ProjectMaterialLink } from './ProjectMaterialLibrary'

export function ProjectMaterialTasks({ tasks, materials, onOpen, onAttach, onOpenTask }: {
  tasks: WorkItem[]
  materials: ProjectMaterial[]
  onOpen: (material: ProjectMaterial) => void
  onAttach: (task: WorkItem) => void
  onOpenTask?: (id: string) => void
}): JSX.Element {
  const { t } = useTranslation()
  return <div className="space-y-4">
    {tasks.length === 0 && <p className="rounded-2xl border border-dashed border-line p-6 text-sm text-content-muted">{t('project.workspace.redesign.noMaterialTasks')}</p>}
    {tasks.map((task) => {
      const outputs = new Set(task.materials.filter((link) => link.role === 'output').map((link) => link.file_id))
      if (task.result_file_id) outputs.add(task.result_file_id)
      const inputs = new Set(task.materials.filter((link) => link.role !== 'output').map((link) => link.file_id))
      return <article key={task.id} className="min-w-0 rounded-2xl border border-line bg-surface p-4">
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="break-words text-base font-semibold text-content">{onOpenTask ? <button type="button" onClick={() => onOpenTask(task.id)} className="rounded text-left hover:underline focus-visible:ring-2 focus-visible:ring-accent">{task.title}</button> : task.title}</h3>
            <p className="mt-1 text-xs text-content-muted">{t(`project.workspace.plan.status.${task.status}`, { defaultValue: task.status })}</p>
          </div>
          <Button variant="secondary" size="sm" onClick={() => onAttach(task)}>{t('project.workspace.redesign.attachDocuments')}</Button>
        </div>
        <div className="grid gap-4 lg:grid-cols-2">
          {([{ key: 'taskInputs', ids: inputs }, { key: 'taskOutputs', ids: outputs }] as const).map(({ key, ids }) => {
            const files = materials.filter((file) => ids.has(file.id))
            return <section key={key} aria-label={t(`project.workspace.redesign.${key}`)} className="min-w-0 space-y-2">
              <h4 className="text-xs font-semibold uppercase tracking-wide text-content-muted">{t(`project.workspace.redesign.${key}`)} ({files.length})</h4>
              {files.length ? <ul className="space-y-2">{files.map((file) => <li key={file.id}><ProjectMaterialLink material={file} onOpen={onOpen} /></li>)}</ul>
                : <p className="rounded-xl border border-dashed border-line p-4 text-sm text-content-muted">{t(`project.workspace.redesign.${key === 'taskInputs' ? 'noTaskInputs' : 'noTaskOutputs'}`)}</p>}
            </section>
          })}
        </div>
      </article>
    })}
  </div>
}
