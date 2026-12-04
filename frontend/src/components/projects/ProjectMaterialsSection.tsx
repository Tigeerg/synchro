import { useCallback, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { projectWorkspaceApi, triggerBlobDownload, workspaceApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type {
  MaterialKind,
  ProjectMaterial,
  ProjectMaterialContext,
  ProjectMaterials,
  WorkspaceFile,
} from '../../api/types'
import { formatFileSize } from '../../lib/workspaceFiles'
import { Button } from '../ui/Button'
import { AlertIcon, DownloadIcon, RefreshIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'
import { WorkspaceFilePreviewer } from './WorkspaceFilePreviewer'

interface ProjectMaterialsSectionProps {
  projectId: string
  onOpenChat?: () => void
}

const GROUP_KINDS: MaterialKind[] = ['source', 'working', 'result', 'archive']

/** Adapt a material to the shared viewer's `WorkspaceFile` shape. */
function asWorkspaceFile(material: ProjectMaterial): WorkspaceFile {
  return {
    id: material.id,
    path: material.path,
    name: material.name,
    mime: material.mime,
    size_bytes: material.size_bytes,
    created_at: material.updated_at,
    updated_at: material.updated_at,
    extract_status: 'ready',
    extract_error: null,
    extracted_at: null,
  }
}

/**
 * «Материалы» of the project workspace (Stage A2): the project files grouped
 * into sources / drafts / results / archive, the table of contents, a preview
 * in the shared document viewer and the «связи» block (which tasks used the
 * file, what it replaces, how many versions it has).
 */
export function ProjectMaterialsSection({
  projectId,
  onOpenChat,
}: ProjectMaterialsSectionProps): JSX.Element {
  const { t } = useTranslation()
  const [data, setData] = useState<ProjectMaterials | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<ProjectMaterial | null>(null)
  const [context, setContext] = useState<ProjectMaterialContext | null>(null)
  const [contextError, setContextError] = useState<string | null>(null)
  /** File id whose group change is in flight, to disable its select. */
  const [pendingKindId, setPendingKindId] = useState<string | null>(null)

  const load = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      setLoading(true)
      setError(null)
      try {
        setData(await projectWorkspaceApi.materials(projectId, signal))
      } catch (caught) {
        if (isAbortError(caught)) {
          return
        }
        setError(toUserMessage(caught))
      } finally {
        setLoading(false)
      }
    },
    [projectId],
  )

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load])

  const allMaterials = useMemo(() => {
    if (!data) {
      return []
    }
    return [...data.source, ...data.working, ...data.result, ...data.archive]
  }, [data])

  const previewFiles = useMemo(() => allMaterials.map(asWorkspaceFile), [allMaterials])

  const openMaterial = useCallback(
    async (material: ProjectMaterial): Promise<void> => {
      setSelected(material)
      setContext(null)
      setContextError(null)
      try {
        setContext(await projectWorkspaceApi.materialContext(projectId, material.id))
      } catch (caught) {
        if (isAbortError(caught)) {
          return
        }
        setContextError(toUserMessage(caught))
      }
    },
    [projectId],
  )

  async function download(material: ProjectMaterial): Promise<void> {
    try {
      const blob = await workspaceApi.download(projectId, material.id)
      triggerBlobDownload(blob, material.name)
    } catch {
      setError(toUserMessage(new Error('download')))
    }
  }

  /** Re-classify a material and refresh the groups so it moves to its new column. */
  const changeKind = useCallback(
    async (material: ProjectMaterial, kind: MaterialKind): Promise<void> => {
      if (kind === material.material_kind) {
        return
      }
      setPendingKindId(material.id)
      setError(null)
      try {
        await projectWorkspaceApi.setMaterialKind(projectId, material.id, kind)
        await load()
      } catch (caught) {
        if (!isAbortError(caught)) {
          setError(toUserMessage(caught))
        }
      } finally {
        setPendingKindId(null)
      }
    },
    [projectId, load],
  )

  return (
    <section aria-labelledby="project-materials-title" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="project-materials-title" className="text-sm font-semibold text-content">
          {t('project.workspace.materials.title')}
        </h2>
        <div className="flex items-center gap-2">
          {onOpenChat ? (
            <Button variant="ghost" size="sm" onClick={onOpenChat}>
              {t('project.workspace.openChat')}
            </Button>
          ) : null}
          <Button
            variant="ghost"
            size="icon"
            aria-label={t('project.workspace.reload')}
            onClick={() => void load()}
          >
            <RefreshIcon className="h-4 w-4" />
          </Button>
        </div>
      </div>

      {error && data ? (
        <div
          role="alert"
          className="flex flex-wrap items-center gap-2 rounded-2xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          <AlertIcon className="h-4 w-4 shrink-0" />
          <span className="min-w-0 flex-1">{t('project.workspace.loadError')}</span>
        </div>
      ) : null}

      {loading && !data ? (
        <div className="flex items-center justify-center gap-2 py-8 text-sm text-content-muted">
          <Spinner size="sm" />
          {t('project.workspace.loading')}
        </div>
      ) : error && !data ? (
        <div
          role="alert"
          className="flex flex-wrap items-center gap-2 rounded-2xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          <AlertIcon className="h-4 w-4 shrink-0" />
          <span className="min-w-0 flex-1">{t('project.workspace.loadError')}</span>
          <Button variant="secondary" size="sm" onClick={() => void load()}>
            {t('common.retry')}
          </Button>
        </div>
      ) : !data || allMaterials.length === 0 ? (
        <div className="rounded-2xl border border-line bg-elevated/[0.05] p-6 text-center">
          <p className="text-sm font-medium text-content">
            {t('project.workspace.materials.emptyTitle')}
          </p>
          <p className="mt-1 text-xs text-content-muted">
            {t('project.workspace.materials.emptyText')}
          </p>
        </div>
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {GROUP_KINDS.map((kind) => {
              const items = data[kind]
              return (
                <section
                  key={kind}
                  aria-label={t(`project.workspace.materials.group.${kind}`)}
                  className="rounded-2xl border border-line bg-elevated/[0.05] p-4"
                >
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-content-muted">
                    {t(`project.workspace.materials.group.${kind}`)}{' '}
                    <span className="tabular-nums">({items.length})</span>
                  </h3>
                  {items.length === 0 ? (
                    <p className="mt-2 text-sm text-content-muted">
                      {t('project.workspace.overview.none')}
                    </p>
                  ) : (
                    <ul className="mt-2 space-y-1.5">
                      {items.map((material) => (
                        <li key={material.id} className="flex items-start gap-1.5">
                          <button
                            type="button"
                            onClick={() => void openMaterial(material)}
                            aria-label={t('project.workspace.materials.openAria', {
                              name: material.name,
                            })}
                            className="min-w-0 flex-1 rounded-lg px-1.5 py-1 text-left text-sm text-content transition-colors hover:bg-elevated/[0.06] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                          >
                            <span className="block truncate">{material.name}</span>
                            <span className="block truncate text-[11px] text-content-muted">
                              {formatFileSize(material.size_bytes)}
                            </span>
                          </button>
                          <select
                            value={material.material_kind}
                            onChange={(event) =>
                              void changeKind(material, event.target.value as MaterialKind)
                            }
                            disabled={pendingKindId === material.id}
                            aria-label={t('project.workspace.materials.changeGroupAria', {
                              name: material.name,
                            })}
                            title={t('project.workspace.materials.changeGroup')}
                            className="mt-0.5 h-7 shrink-0 rounded-md border border-line bg-transparent px-1 text-[11px] text-content-muted transition-colors hover:bg-elevated/[0.06] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50"
                          >
                            {GROUP_KINDS.map((kind) => (
                              <option key={kind} value={kind}>
                                {t(`project.workspace.materials.kind.${kind}`)}
                              </option>
                            ))}
                          </select>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
              )
            })}
          </div>

          <section
            aria-label={t('project.workspace.materials.toc')}
            className="rounded-2xl border border-line bg-elevated/[0.05] p-4"
          >
            <h3 className="text-xs font-semibold uppercase tracking-wide text-content-muted">
              {t('project.workspace.materials.toc')}
            </h3>
            {data.toc.length === 0 ? (
              <p className="mt-2 text-sm text-content-muted">
                {t('project.workspace.materials.noToc')}
              </p>
            ) : (
              <ul className="mt-2 space-y-1">
                {data.toc.map((entry, index) => (
                  <li key={`${index}-${entry}`} className="text-sm text-content-muted">
                    {entry}
                  </li>
                ))}
              </ul>
            )}
          </section>

          {selected ? (
            <section
              aria-label={t('project.workspace.materials.context.title')}
              className="rounded-2xl border border-line bg-elevated/[0.05] p-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-content-muted">
                  {t('project.workspace.materials.context.title')}
                </h3>
                <Button
                  variant="secondary"
                  size="sm"
                  icon={<DownloadIcon className="h-4 w-4" />}
                  onClick={() => void download(selected)}
                >
                  {t('project.workspace.materials.download')}
                </Button>
              </div>
              <p className="mt-2 text-sm text-content">{selected.name}</p>
              {contextError ? (
                <p className="mt-2 text-xs text-content-muted">
                  {t('project.workspace.loadError')}
                </p>
              ) : !context ? (
                <div className="mt-2 flex items-center gap-2 text-xs text-content-muted">
                  <Spinner size="sm" />
                  {t('project.workspace.loading')}
                </div>
              ) : context.used_in.length === 0 &&
                context.replaces.length === 0 &&
                context.versions === 0 ? (
                <p className="mt-2 text-sm text-content-muted">
                  {t('project.workspace.materials.context.none')}
                </p>
              ) : (
                <dl className="mt-2 space-y-1 text-xs text-content-muted">
                  {context.used_in.length > 0 ? (
                    <div>
                      <dt className="inline font-medium">
                        {t('project.workspace.materials.context.usedIn')}:{' '}
                      </dt>
                      <dd className="inline">
                        {context.used_in.map((item) => item.title).join(', ')}
                      </dd>
                    </div>
                  ) : null}
                  {context.replaces.length > 0 ? (
                    <div>
                      <dt className="inline font-medium">
                        {t('project.workspace.materials.context.replaces')}:{' '}
                      </dt>
                      <dd className="inline">{context.replaces.join(', ')}</dd>
                    </div>
                  ) : null}
                  {context.versions > 0 ? (
                    <p>{t('project.workspace.materials.context.versions', { count: context.versions })}</p>
                  ) : null}
                </dl>
              )}
            </section>
          ) : null}
        </>
      )}

      <WorkspaceFilePreviewer
        projectId={projectId}
        files={previewFiles}
        file={selected ? asWorkspaceFile(selected) : null}
        onClose={() => setSelected(null)}
        onDownload={(file) => {
          const material = allMaterials.find((item) => item.id === file.id)
          if (material) {
            void download(material)
          }
        }}
      />
    </section>
  )
}
