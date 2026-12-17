import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { ProjectMaterial } from '../../api/types'
import { formatFileSize } from '../../lib/workspaceFiles'
import { Button } from '../ui/Button'

const PAGE_SIZE = 40
const DOCUMENT_EXTENSIONS = /\.(md|markdown|txt|pdf|docx?|xlsx?|odt|ods|pptx?|odp|html?|svg|drawio|png|jpe?g|webp|gif|csv|rtf|epub)$/i
const SERVICE_FOLDERS = /(^|\/)(node_modules|dist|build|coverage|vendor|__pycache__|config|configs|scripts)(\/|$)/i

export function isProjectDocument(material: ProjectMaterial): boolean {
  const path = material.path.replaceAll('\\', '/')
  return DOCUMENT_EXTENSIONS.test(path) &&
    !path.split('/').some((part) => part.startsWith('.')) &&
    !SERVICE_FOLDERS.test(path)
}

export function ProjectMaterialLink({ material, onOpen }: {
  material: ProjectMaterial
  onOpen: (material: ProjectMaterial) => void
}): JSX.Element {
  const { t } = useTranslation()
  return (
    <button type="button" onClick={() => onOpen(material)}
      aria-label={t('project.workspace.materials.openAria', { name: material.name })}
      className="w-full min-w-0 rounded-xl border border-line bg-surface p-3 text-left hover:bg-elevated/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
      <span className="block break-words text-sm font-medium text-content">{material.name}</span>
      <span className="mt-1 block break-all text-xs text-content-muted">{material.path}</span>
      <span className="mt-1 block text-xs text-content-muted">{formatFileSize(material.size_bytes)}</span>
    </button>
  )
}

export function ProjectMaterialLibrary({ materials, onOpen, select, selected = [] }: {
  materials: ProjectMaterial[]
  onOpen?: (material: ProjectMaterial) => void
  select?: (id: string) => void
  selected?: string[]
}): JSX.Element {
  const { t } = useTranslation()
  const [query, setQuery] = useState('')
  const [limit, setLimit] = useState(PAGE_SIZE)
  const filtered = useMemo(() => materials.filter(isProjectDocument)
    .filter((file) => file.path.toLocaleLowerCase().includes(query.toLocaleLowerCase()))
    .sort((a, b) => a.path.localeCompare(b.path)), [materials, query])
  const groups = useMemo(() => {
    const result = new Map<string, { files: ProjectMaterial[]; count: number }>()
    filtered.forEach((file, index) => {
      const folder = file.path.replaceAll('\\', '/').split('/').slice(0, -1).join('/')
      const group = result.get(folder) ?? { files: [], count: 0 }
      group.count += 1
      if (index < limit) group.files.push(file)
      result.set(folder, group)
    })
    return [...result].filter(([, group]) => group.files.length > 0)
  }, [filtered, limit])
  return (
    <div className="min-w-0 space-y-4">
      <input type="search" value={query} onChange={(event) => { setQuery(event.target.value); setLimit(PAGE_SIZE) }}
        aria-label={t('project.workspace.redesign.materialSearch')}
        placeholder={t('project.workspace.redesign.materialSearch')}
        className="w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent" />
      {filtered.length === 0 && <p className="text-sm text-content-muted">{t('project.workspace.redesign.noDocuments')}</p>}
      {groups.map(([folder, group]) => (
        <section key={folder} className="space-y-2">
          <h3 className="break-all text-sm font-medium text-content">{folder || t('project.workspace.redesign.rootDocuments')} <span className="text-content-muted">({group.count})</span></h3>
          <ul className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
            {group.files.map((file) => <li key={file.id} className="min-w-0">
              {select ? <label className="flex h-full cursor-pointer items-start gap-3 rounded-xl border border-line p-3 text-sm text-content">
                <input type="checkbox" checked={selected.includes(file.id)} onChange={() => select(file.id)} className="mt-1 accent-accent focus-visible:ring-2 focus-visible:ring-accent" />
                <span className="min-w-0"><span className="block break-words font-medium">{file.name}</span><span className="block break-all text-xs text-content-muted">{file.path}</span></span>
              </label> : onOpen && <ProjectMaterialLink material={file} onOpen={onOpen} />}
            </li>)}
          </ul>
        </section>
      ))}
      {filtered.length > limit && <Button variant="secondary" size="sm" onClick={() => setLimit((value) => value + PAGE_SIZE)}>{t('project.workspace.redesign.moreDocuments')}</Button>}
    </div>
  )
}
