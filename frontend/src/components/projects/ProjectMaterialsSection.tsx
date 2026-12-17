import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { projectWorkspaceApi, triggerBlobDownload, workspaceApi } from '../../api/endpoints'
import { isAbortError } from '../../api/errors'
import type { MaterialKind, ProjectMaterial, ProjectMaterialContext, ProjectMaterials, WorkItem, WorkItemMaterialInput, WorkItemMaterialRole, WorkspaceFile } from '../../api/types'
import { Button } from '../ui/Button'
import { WorkspaceFilePreviewer } from './WorkspaceFilePreviewer'
import { ProjectMaterialLibrary } from './ProjectMaterialLibrary'
import { ProjectMaterialPicker } from './ProjectMaterialPicker'
import { ProjectMaterialTasks } from './ProjectMaterialTasks'

interface ProjectMaterialsSectionProps {
  projectId: string
  onOpenChat?: () => void
  onOpenTask?: (id: string) => void
  onOpenFiles?: () => void
}

function asWorkspaceFile(file: ProjectMaterial): WorkspaceFile {
  return { ...file, created_at: file.updated_at, extract_status: 'ready', extract_error: null, extracted_at: null }
}

export function ProjectMaterialsSection({ projectId, onOpenChat, onOpenTask, onOpenFiles }: ProjectMaterialsSectionProps): JSX.Element {
  const { t } = useTranslation()
  const [data, setData] = useState<ProjectMaterials | null>(null)
  const [tasks, setTasks] = useState<WorkItem[]>([])
  const [view, setView] = useState<'byTask' | 'documentLibrary' | 'deliverables'>('byTask')
  const [kind, setKind] = useState<MaterialKind>('result')
  const [error, setError] = useState(false)
  const [loading, setLoading] = useState(true)
  const [selected, setSelected] = useState<ProjectMaterial | null>(null)
  const [previewOpen, setPreviewOpen] = useState(false)
  const [context, setContext] = useState<ProjectMaterialContext | null>(null)
  const [contextError, setContextError] = useState(false)
  const [picker, setPicker] = useState<WorkItem | null>(null)
  const [pending, setPending] = useState(false)
  const [attachError, setAttachError] = useState(false)
  const generation = useRef(0)
  const contextGeneration = useRef(0)
  const request = useRef(0)

  const load = useCallback(async (signal?: AbortSignal) => {
    const current = ++request.current
    const scope = generation.current
    setLoading(true)
    setError(false)
    try {
      const [materials, items] = await Promise.all([
        projectWorkspaceApi.materials(projectId, signal),
        projectWorkspaceApi.listWorkItems(projectId, {}, signal),
      ])
      if (signal?.aborted || current !== request.current || scope !== generation.current) return
      setData(materials)
      setTasks(items)
    } catch (caught) {
      if (!isAbortError(caught) && scope === generation.current && current === request.current) setError(true)
    } finally {
      if (!signal?.aborted && scope === generation.current && current === request.current) setLoading(false)
    }
  }, [projectId])

  useEffect(() => {
    const controller = new AbortController()
    generation.current += 1
    setData(null); setTasks([]); setSelected(null); setPreviewOpen(false); setPicker(null); setPending(false)
    setView('byTask')
    void load(controller.signal)
    return () => { generation.current += 1; contextGeneration.current += 1; controller.abort() }
  }, [load])

  const all = useMemo(() => data ? [...data.source, ...data.working, ...data.result, ...data.archive] : [], [data])
  const previewFiles = useMemo(() => all.map(asWorkspaceFile), [all])
  const open = useCallback((file: ProjectMaterial) => {
    setSelected(file)
    setPreviewOpen(true)
    setContext(null)
    setContextError(false)
    const current = ++contextGeneration.current
    void projectWorkspaceApi.materialContext(projectId, file.id).then((value) => {
      if (current === contextGeneration.current) setContext(value)
    }).catch((caught: unknown) => {
      if (!isAbortError(caught) && current === contextGeneration.current) setContextError(true)
    })
  }, [projectId])

  async function download(file: WorkspaceFile): Promise<void> {
    const scope = generation.current
    try {
      const blob = await workspaceApi.download(projectId, file.id)
      if (scope === generation.current) triggerBlobDownload(blob, file.name)
    } catch { if (scope === generation.current) setError(true) }
  }

  async function attach(ids: string[], role: WorkItemMaterialRole): Promise<void> {
    if (!picker || pending) return
    const scope = generation.current
    setPending(true); setAttachError(false)
    try {
      // Fetch the latest links before replacing the relation, not the stale card snapshot.
      const latest = await projectWorkspaceApi.getWorkItem(projectId, picker.id)
      if (scope !== generation.current) return
      const links: WorkItemMaterialInput[] = latest.materials.map((link) => {
        if (link.role !== 'source' && link.role !== 'input' && link.role !== 'output') throw new Error('Unsupported material role')
        return { file_id: link.file_id, role: link.role }
      })
      const existing = new Set(links.map((link) => link.file_id))
      const updated = await projectWorkspaceApi.updateWorkItem(projectId, picker.id, {
        materials: [...links, ...ids.filter((id) => !existing.has(id)).map((file_id) => ({ file_id, role }))],
      })
      if (scope !== generation.current) return
      setTasks((items) => items.map((item) => item.id === updated.id ? updated : item))
      setPicker(null)
    } catch { if (scope === generation.current) setAttachError(true) }
    finally { if (scope === generation.current) setPending(false) }
  }

  async function classify(value: MaterialKind): Promise<void> {
    if (!selected || pending) return
    const scope = generation.current
    setPending(true)
    try {
      const updated = await projectWorkspaceApi.setMaterialKind(projectId, selected.id, value)
      if (scope !== generation.current) return
      setSelected(updated)
      await load()
    } catch { if (scope === generation.current) setError(true) }
    finally { if (scope === generation.current) setPending(false) }
  }

  return <section aria-label={t('project.workspace.materials.title')} className="min-w-0 space-y-4">
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div><h2 className="text-lg font-semibold text-content">{t('project.workspace.materials.title')}</h2><p className="mt-1 text-sm text-content-muted">{t('project.workspace.redesign.materialsHint')}</p></div>
      <div className="flex flex-wrap gap-2">
        {onOpenFiles && <Button variant="secondary" size="sm" onClick={onOpenFiles}>{t('project.workspace.redesign.allProjectFiles')}</Button>}
        {onOpenChat && <Button variant="ghost" size="sm" onClick={onOpenChat}>{t('project.workspace.openChat')}</Button>}
        <Button variant="ghost" size="sm" disabled={loading} onClick={() => void load()}>{t('project.workspace.reload')}</Button>
      </div>
    </header>
    <div role="group" aria-label={t('project.workspace.redesign.materialViews')} className="flex flex-wrap gap-2">
      {(['byTask', 'documentLibrary', 'deliverables'] as const).map((value) => <Button key={value} variant={view === value ? 'secondary' : 'ghost'} size="sm" aria-pressed={view === value} onClick={() => setView(value)}>{t(`project.workspace.redesign.${value}`)}</Button>)}
    </div>
    {error && <p role="alert" className="text-sm text-content">{t('project.workspace.loadError')}</p>}
    {loading && !data ? <p role="status" className="text-sm text-content-muted">{t('project.workspace.loading')}</p> : data && <>
      {view === 'byTask' ? <ProjectMaterialTasks tasks={tasks} materials={all} onOpen={open} onOpenTask={onOpenTask} onAttach={(task) => { setPicker(task); setAttachError(false) }} /> : <>
        {view === 'deliverables' && <div role="group" aria-label={t('project.workspace.redesign.deliverables')} className="flex flex-wrap gap-2">{(['working', 'result', 'archive'] as const).map((value) => <Button key={value} size="sm" variant={kind === value ? 'secondary' : 'ghost'} aria-pressed={kind === value} onClick={() => setKind(value)}>{t(`project.workspace.materials.group.${value}`)}</Button>)}</div>}
        <ProjectMaterialLibrary key={`${view}-${kind}`} materials={view === 'deliverables' ? data[kind] : all} onOpen={open} />
      </>}
    </>}
    {selected && <section aria-label={t('project.workspace.materials.context.title')} className="space-y-3 rounded-2xl border border-line p-4 text-sm text-content">
      <h3 className="break-all font-medium">{selected.path}</h3>
      <p className="text-xs text-content-muted">{t('project.workspace.redesign.provenanceHint')}</p>
      <label className="flex flex-wrap items-center gap-2">{t('project.workspace.materials.changeGroup')}
        <select value={selected.material_kind} disabled={pending} onChange={(event) => void classify(event.target.value as MaterialKind)} className="rounded-lg border border-line bg-surface p-2 focus-visible:ring-2 focus-visible:ring-accent">
          {(['source', 'working', 'result', 'archive'] as const).map((value) => <option key={value} value={value}>{t(`project.workspace.materials.group.${value}`)}</option>)}
        </select>
      </label>
      {contextError ? <p role="alert">{t('project.workspace.loadError')}</p> : !context ? <p role="status">{t('project.workspace.loading')}</p> : <>
        <h4>{t('project.workspace.materials.context.usedIn')}</h4>
        <ul className="space-y-1">{context.used_in.map((item) => <li key={item.id}>{onOpenTask ? <button type="button" className="rounded text-accent hover:underline focus-visible:ring-2 focus-visible:ring-accent" onClick={() => onOpenTask(item.id)}>{item.title}</button> : item.title}</li>)}</ul>
        {context.versions > 0 && <p>{t('project.workspace.materials.context.versions', { count: context.versions })}</p>}
        {context.replaces.length > 0 && <p className="break-all">{t('project.workspace.redesign.relatedMaterialIds')}: {context.replaces.join(', ')}</p>}
      </>}
    </section>}
    {picker && <ProjectMaterialPicker key={picker.id} materials={all} linkedIds={picker.materials.map((link) => link.file_id)} pending={pending} error={attachError} onClose={() => setPicker(null)} onSave={(ids, role) => void attach(ids, role)} />}
    <WorkspaceFilePreviewer projectId={projectId} file={selected && previewOpen ? asWorkspaceFile(selected) : null} files={previewFiles}
      onOpenFile={(file) => { const target = all.find((item) => item.id === file.id); if (target) open(target) }}
      onClose={() => setPreviewOpen(false)} onDownload={(file) => void download(file)} />
  </section>
}
