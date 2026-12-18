import { useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { triggerBlobDownload, attachmentsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { AttachmentRead, WorkspaceFile } from '../../api/types'
import { useWorkspaceFileActions } from '../../hooks/useWorkspaceFileActions'
import { useWorkspaceFiles } from '../../hooks/useWorkspaceFiles'
import { cn } from '../../lib/cn'
import { filterAttachments, filterWorkspaceFiles } from '../../lib/chatFilesPanel'
import {
  collectFolderPaths,
  formatFileSize,
  groupByFolder,
} from '../../lib/workspaceFiles'
import {
  clampFilesPanelWidth,
  persistFilesPanelWidth,
  readFilesPanelWidth,
} from '../../lib/filesPanelWidth'
import { Button } from '../ui/Button'
import { EmptyState } from '../ui/EmptyState'
import {
  AlertIcon,
  ArrowDownIcon,
  ChevronDownIcon,
  CloseIcon,
  FolderIcon,
  FolderPlusIcon,
  HomeIcon,
  PencilIcon,
  SearchIcon,
  TrashIcon,
} from '../ui/Icons'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { PromptDialog } from '../ui/PromptDialog'
import { FileTypeIcon } from '../ui/FileTypeIcon'
import { Spinner } from '../ui/Spinner'
import { WorkspaceFilePreviewer } from '../projects/WorkspaceFilePreviewer'
import { WorkspaceFileTree } from '../projects/WorkspaceFileTree'
import { WorkspaceFileVersionActions } from '../projects/WorkspaceFileVersionActions'

/** Dragged item: a single file or a folder's whole file block. */
interface DragPayload {
  kind: 'file' | 'folder'
  fileIds: string[]
}

function parseDragPayload(event: DragEvent<HTMLElement>): DragPayload | null {
  try {
    const parsed = JSON.parse(event.dataTransfer.getData('text/plain')) as {
      kind?: unknown
      fileIds?: unknown
    }
    if (!Array.isArray(parsed.fileIds)) {
      return null
    }
    const fileIds = parsed.fileIds.filter((value): value is string => typeof value === 'string')
    if (fileIds.length === 0) {
      return null
    }
    return { kind: parsed.kind === 'folder' ? 'folder' : 'file', fileIds }
  } catch {
    return null
  }
}

interface ChatFilesPanelProps {
  /** Panel visibility; only mounted while open, so this drives focus/Escape. */
  open: boolean
  onClose: () => void
  /** Active conversation id (for folder/file operations). */
  conversationId?: string
  /** Chat's project, or null for chats without a project (show attachments). */
  projectId?: string | null
  /** Attachments of this chat, used when the chat has no project. */
  attachments: AttachmentRead[]
  attachmentsError: string | null
  /** True when the attachment poll ceiling passed with still-pending files. */
  attachmentsStuck: boolean
  onReloadAttachments: () => Promise<void>
  onViewAttachment: (attachment: AttachmentRead) => void
  onDownloadAttachment: (attachment: AttachmentRead) => void
  /** Current user, used to persist the desktop panel width per account. */
  userId?: string | null
}

/**
 * Right-side, collapsible file explorer for the chat screen. Content depends on
 * context: chats bound to a project show the project's workspace tree; chats
 * without a project show the chat's attachments. On wide screens the panel is a
 * static column that pushes the message thread left; on narrow screens it
 * becomes a slide-over drawer that keeps the thread full width.
 */
export function ChatFilesPanel({
  open,
  onClose,
  conversationId = '',
  projectId,
  attachments,
  attachmentsError,
  attachmentsStuck,
  onReloadAttachments,
  onViewAttachment,
  onDownloadAttachment,
  userId = null,
}: ChatFilesPanelProps): JSX.Element {
  const { t } = useTranslation()
  const [filter, setFilter] = useState('')
  const filterInputRef = useRef<HTMLInputElement>(null)
  const [width, setWidth] = useState<number>(() => readFilesPanelWidth(userId))
  const draggingRef = useRef(false)
  const startXRef = useRef(0)
  const startWidthRef = useRef(0)

  // Re-read the per-user width when the account changes.
  useEffect(() => {
    setWidth(readFilesPanelWidth(userId))
  }, [userId])

  // Drag-to-resize on wide screens: dragging the left edge changes the width.
  useEffect(() => {
    function onMove(event: MouseEvent): void {
      if (!draggingRef.current) {
        return
      }
      const delta = startXRef.current - event.clientX
      setWidth(clampFilesPanelWidth(startWidthRef.current + delta))
    }
    function onUp(): void {
      if (!draggingRef.current) {
        return
      }
      draggingRef.current = false
      document.body.style.cursor = ''
      setWidth((current) => {
        persistFilesPanelWidth(userId, current)
        return current
      })
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
    return () => {
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
    }
  }, [userId])

  function beginResize(event: React.MouseEvent): void {
    event.preventDefault()
    draggingRef.current = true
    startXRef.current = event.clientX
    startWidthRef.current = width
    document.body.style.cursor = 'col-resize'
  }

  // Close with Escape. Focus the filter only on fine-pointer (mouse/keyboard)
  // devices so touch users don't get the on-screen keyboard thrown open when
  // the panel opens.
  useEffect(() => {
    if (!open) {
      return
    }
    if (typeof window.matchMedia === 'function' && window.matchMedia('(pointer: fine)').matches) {
      filterInputRef.current?.focus()
    }
    const handleKeyDown = (event: KeyboardEvent): void => {
      if (event.key === 'Escape') {
        onClose()
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [open, onClose])

  return (
    <>
      {/* Mobile: a backdrop turns the panel into a slide-over drawer. */}
      <div
        className="fixed inset-0 z-40 bg-ink-950/40 lg:hidden"
        onClick={onClose}
        aria-hidden="true"
      />
      <aside
        role="complementary"
        aria-label={t('chat.filesPanelAria')}
        style={{ ['--files-panel-w' as string]: `${width}px` }}
        className={cn(
          'flex min-h-0 flex-col border-l border-line bg-surface',
          // Narrow screens: fixed drawer overlaying the layout.
          'fixed inset-y-0 right-0 z-50 w-[min(20rem,92vw)] shadow-panel',
          // Wide screens: static column that pushes the thread left.
          'lg:relative lg:z-auto lg:shrink-0 lg:shadow-none lg:w-[var(--files-panel-w)]',
        )}
      >
        {/* Drag handle to resize the desktop panel (hidden on the mobile drawer). */}
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label={t('chat.filesPanelResize')}
          onMouseDown={beginResize}
          className="absolute left-0 top-0 hidden h-full w-1.5 -translate-x-1/2 cursor-col-resize hover:bg-accent/40 lg:block"
        />
        <header className="flex h-[52px] shrink-0 items-center gap-2 border-b border-line px-3">
          <FolderIcon className="h-4 w-4 shrink-0 text-accent-soft" />
          <h2 className="min-w-0 flex-1 truncate text-sm font-semibold text-content">
            {projectId ? t('chat.filesProjectTitle') : t('chat.filesTitle')}
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label={t('chat.filesPanelClose')}
            title={t('chat.filesPanelClose')}
            className="flex shrink-0 items-center rounded-lg p-1.5 text-content-muted transition-colors hover:text-content focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent"
          >
            <CloseIcon className="h-4 w-4" />
          </button>
        </header>

        <div className="shrink-0 border-b border-line px-3 py-2">
          <label
            htmlFor="chat-files-filter"
            className="sr-only"
          >
            {t('chat.filesFilterLabel')}
          </label>
          <div className="relative">
            <SearchIcon className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-content-muted" />
            <input
              ref={filterInputRef}
              id="chat-files-filter"
              type="search"
              value={filter}
              onChange={(event) => setFilter(event.target.value)}
              placeholder={t('chat.filesFilterPlaceholder')}
              aria-label={t('chat.filesFilterAria')}
              className="w-full rounded-lg border border-line bg-elevated/[0.06] py-1.5 pl-8 pr-8 text-sm text-content placeholder:text-content-muted focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent"
            />
            {filter ? (
              <button
                type="button"
                onClick={() => setFilter('')}
                aria-label={t('chat.filesFilterClear')}
                title={t('chat.filesFilterClear')}
                className="absolute right-1 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded-md text-content-muted transition-colors hover:text-content focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent"
              >
                <CloseIcon className="h-3.5 w-3.5" />
              </button>
            ) : null}
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-3">
          {projectId ? (
            <WorkspaceFilesBody projectId={projectId} filter={filter} />
          ) : (
            <AttachmentsBody
              conversationId={conversationId}
              attachments={attachments}
              error={attachmentsError}
              stuck={attachmentsStuck}
              filter={filter}
              onReload={onReloadAttachments}
              onView={onViewAttachment}
              onDownload={onDownloadAttachment}
            />
          )}
        </div>
      </aside>
    </>
  )
}

function AttachmentRow({
  attachment,
  onView,
  onDownload,
  onDelete,
  onRename,
  onDragStart,
  onDropPayload,
  nested = false,
}: {
  attachment: AttachmentRead
  onView: () => void
  onDownload: () => void
  onDelete?: () => void
  onRename?: () => void
  onDragStart?: (event: DragEvent<HTMLElement>) => void
  onDropPayload?: (payload: DragPayload) => void
  nested?: boolean
}): JSX.Element {
  const { t } = useTranslation()
  const action =
    'flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-content-muted transition-colors hover:bg-elevated/[0.1] hover:text-content focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent'
  return (
    <li
      draggable={onDragStart !== undefined}
      onDragStart={onDragStart}
      onDragOver={(event) => {
        if (onDropPayload) {
          event.preventDefault()
        }
      }}
      onDrop={(event) => {
        if (!onDropPayload) {
          return
        }
        event.preventDefault()
        event.stopPropagation()
        const payload = parseDragPayload(event)
        if (payload) {
          onDropPayload(payload)
        }
      }}
      className="group relative flex items-center gap-1.5 rounded-md px-2 py-1 transition-colors hover:bg-elevated/[0.06]"
      aria-label={t('attach.downloadAria', { name: attachment.name })}
    >
      {nested ? (
        <span
          aria-hidden="true"
          className="pointer-events-none absolute -left-1.5 top-1/2 h-px w-1.5 bg-line"
        />
      ) : null}
      <FileTypeIcon name={attachment.name} mime={attachment.mime} />
      <button
        type="button"
        onClick={onView}
        title={attachment.path}
        className="min-w-0 flex-1 truncate text-left text-[13px] text-content transition-colors hover:text-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        {attachment.name}
      </button>
      <span className="w-14 shrink-0 text-right text-[10px] tabular-nums text-content-muted">
        {formatFileSize(attachment.size_bytes)}
      </span>
      <div className="absolute right-1 top-1/2 flex -translate-y-1/2 items-center gap-0.5 rounded-md bg-surface px-0.5 opacity-0 shadow-sm transition-opacity focus-within:opacity-100 group-hover:opacity-100">
        {onRename ? (
          <button
            type="button"
            onClick={onRename}
            aria-label={t('chat.renameFileTitle')}
            title={t('chat.renameFileTitle')}
            className={action}
          >
            <PencilIcon className="h-3.5 w-3.5" />
          </button>
        ) : null}
        <button
          type="button"
          onClick={onDownload}
          aria-label={t('attach.downloadAria', { name: attachment.name })}
          title={t('attach.downloadAria', { name: attachment.name })}
          className={action}
        >
          <ArrowDownIcon className="h-3.5 w-3.5" />
        </button>
        {onDelete ? (
          <button
            type="button"
            onClick={onDelete}
            aria-label={t('chat.deleteFileTitle')}
            title={t('chat.deleteFileTitle')}
            className={`${action} hover:text-danger`}
          >
            <TrashIcon className="h-3.5 w-3.5" />
          </button>
        ) : null}
      </div>
    </li>
  )
}

function AttachmentsBody({
  conversationId,
  attachments,
  error,
  stuck,
  filter,
  onReload,
  onView,
  onDownload,
}: {
  conversationId: string
  attachments: AttachmentRead[]
  error: string | null
  stuck: boolean
  filter: string
  onReload: () => Promise<void>
  onView: (attachment: AttachmentRead) => void
  onDownload: (attachment: AttachmentRead) => void
}): JSX.Element {
  const { t } = useTranslation()
  const filtered = useMemo(() => filterAttachments(attachments, filter), [attachments, filter])
  const grouped = useMemo(() => groupByFolder(filtered), [filtered])
  // Hide the empty-folder marker row but keep its folder in the tree.
  const groups = useMemo(
    () => ({
      root: grouped.root.filter((item) => item.name !== '.keep'),
      folders: grouped.folders.map((folder) => ({
        name: folder.name,
        items: folder.items.filter((item) => item.name !== '.keep'),
      })),
    }),
    [grouped],
  )
  const [busy, setBusy] = useState(false)
  const [rootOver, setRootOver] = useState(false)
  const [opError, setOpError] = useState<string | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<
    { kind: 'folder'; name: string } | { kind: 'file'; id: string; name: string } | null
  >(null)
  const [promptTarget, setPromptTarget] = useState<{
    title: string
    label: string
    initialValue: string
    confirmLabel: string
    onSubmit: (name: string) => void
  } | null>(null)

  function askCreateFolder(): void {
    setPromptTarget({
      title: t('chat.newFolder'),
      label: t('chat.folderNamePrompt'),
      initialValue: '',
      confirmLabel: t('chat.createFolderConfirm'),
      onSubmit: createFolder,
    })
  }

  function askRenameFile(attachment: AttachmentRead): void {
    setPromptTarget({
      title: t('chat.renameFileTitle'),
      label: t('chat.renameFilePrompt'),
      initialValue: attachment.name,
      confirmLabel: t('chat.renameConfirm'),
      onSubmit: (name) => renameFile(attachment, name),
    })
  }

  function askRenameFolder(name: string): void {
    setPromptTarget({
      title: t('chat.renameFolderTitle'),
      label: t('chat.renameFolderPrompt'),
      initialValue: name,
      confirmLabel: t('chat.renameConfirm'),
      onSubmit: (next) => renameFolder(name, next),
    })
  }

  async function commitPrompt(name: string): Promise<void> {
    setBusy(true)
    try {
      await promptTarget?.onSubmit(name)
      await onReload()
    } catch (caught) {
      setOpError(toUserMessage(caught))
    } finally {
      setBusy(false)
      setPromptTarget(null)
    }
  }

  async function createFolder(name: string): Promise<void> {
    await attachmentsApi.createFolder(conversationId, name)
  }

  async function renameFile(attachment: AttachmentRead, name: string): Promise<void> {
    if (name === attachment.name) {
      return
    }
    await attachmentsApi.renameFile(conversationId, attachment.file_id, name)
  }

  async function renameFolder(name: string, next: string): Promise<void> {
    if (next === name) {
      return
    }
    await attachmentsApi.renameFolder(conversationId, name, next)
  }

  async function handleDelete(): Promise<void> {
    if (!deleteTarget) {
      return
    }
    setBusy(true)
    setOpError(null)
    try {
      if (deleteTarget.kind === 'folder') {
        await attachmentsApi.deleteFolder(conversationId, deleteTarget.name)
      } else {
        await attachmentsApi.deleteFile(conversationId, deleteTarget.id)
      }
      setDeleteTarget(null)
      await onReload()
    } catch (caught) {
      setOpError(toUserMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  async function moveFiles(fileIds: string[], folder: string): Promise<void> {
    if (fileIds.length === 0) {
      return
    }
    setBusy(true)
    setOpError(null)
    try {
      await Promise.all(
        fileIds.map((id) => attachmentsApi.moveFile(conversationId, id, folder || null)),
      )
      await onReload()
    } catch (caught) {
      setOpError(toUserMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  function folderOf(attachment: AttachmentRead): string {
    const slash = attachment.path.indexOf('/')
    return slash === -1 ? '' : attachment.path.slice(0, slash)
  }

  function flattenOrder(): string[] {
    return [...groups.root, ...groups.folders.flatMap((folder) => folder.items)].map(
      (item) => item.file_id,
    )
  }

  async function reorderFiles(orderedIds: string[]): Promise<void> {
    setBusy(true)
    try {
      await attachmentsApi.reorderFiles(conversationId, orderedIds)
      await onReload()
    } catch {
      // ignore
    } finally {
      setBusy(false)
    }
  }

  function reorderBefore(draggedIds: string[], targetId: string): void {
    const ids = flattenOrder().filter((id) => !draggedIds.includes(id))
    const index = ids.indexOf(targetId)
    ids.splice(index === -1 ? ids.length : index, 0, ...draggedIds)
    void reorderFiles(ids)
  }

  function reorderFolderBefore(draggedIds: string[], targetFolder: string): void {
    const blocks: { key: string; ids: string[] }[] = []
    if (groups.root.length > 0) {
      blocks.push({ key: '', ids: groups.root.map((item) => item.file_id) })
    }
    for (const folder of groups.folders) {
      blocks.push({ key: folder.name, ids: folder.items.map((item) => item.file_id) })
    }
    const draggedBlock = blocks.find((block) => block.ids[0] === draggedIds[0])
    const targetBlock = blocks.find((block) => block.key === targetFolder)
    if (!draggedBlock || !targetBlock || draggedBlock === targetBlock) {
      return
    }
    const without = blocks.filter((block) => block !== draggedBlock)
    const index = without.indexOf(targetBlock)
    without.splice(index === -1 ? without.length : index, 0, draggedBlock)
    void reorderFiles(without.flatMap((block) => block.ids))
  }

  function handleFileDrop(payload: DragPayload, target: AttachmentRead): void {
    if (payload.kind !== 'file') {
      return
    }
    const dragged = attachments.find((item) => item.file_id === payload.fileIds[0])
    if (dragged && folderOf(dragged) !== folderOf(target)) {
      void moveFiles(payload.fileIds, folderOf(target))
      return
    }
    reorderBefore(payload.fileIds, target.file_id)
  }

  function handleFolderDrop(payload: DragPayload, folderName: string): void {
    if (payload.kind === 'folder') {
      reorderFolderBefore(payload.fileIds, folderName)
    } else {
      void moveFiles(payload.fileIds, folderName)
    }
  }

  function handleRootDrop(payload: DragPayload): void {
    // Both a file and a whole folder can be moved back to the root.
    void moveFiles(payload.fileIds, '')
  }

  const addFolderButton = (
    <div className="flex justify-end">
      <button
        type="button"
        onClick={askCreateFolder}
        disabled={busy}
        aria-label={t('chat.newFolder')}
        title={t('chat.newFolder')}
        className="flex h-7 w-7 items-center justify-center rounded-md text-content-muted transition-colors hover:bg-elevated/[0.1] hover:text-content focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent disabled:opacity-40"
      >
        <FolderPlusIcon className="h-4 w-4" />
      </button>
    </div>
  )

  if (error && attachments.length === 0) {
    return (
      <div className="space-y-2">
        {addFolderButton}
        <EmptyState
          compact
          icon={<AlertIcon />}
          title={t('chat.filesPanelError')}
          description={error}
          action={
            <Button variant="secondary" size="sm" onClick={() => void onReload()}>
              {t('common.retry')}
            </Button>
          }
        />
      </div>
    )
  }
  if (attachments.length === 0) {
    return (
      <div className="space-y-2">
        {addFolderButton}
        <EmptyState compact title={t('chat.filesEmpty')} />
      </div>
    )
  }
  if (filtered.length === 0) {
    return (
      <div className="space-y-2">
        {addFolderButton}
        <EmptyState
          compact
          title={t('chat.filesPanelNoResults')}
          description={t('chat.filesPanelNoResultsHint')}
        />
      </div>
    )
  }
  return (
    <div className="space-y-2">
      {opError ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-red-500/25 bg-red-500/10 px-3 py-2 text-[12px] leading-4 text-red-200"
        >
          <span>{opError}</span>
          <Button variant="secondary" size="sm" onClick={() => setOpError(null)}>
            {t('common.close')}
          </Button>
        </div>
      ) : null}
      {stuck ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-warning/40 bg-warning/10 px-3 py-2 text-[12px] leading-4 text-content"
        >
          <span>{t('chat.filesStuckError')}</span>
          <Button variant="secondary" size="sm" onClick={() => void onReload()}>
            {t('common.retry')}
          </Button>
        </div>
      ) : null}
      {addFolderButton}
      <div
        className="space-y-0.5"
        onDragOver={(event) => event.preventDefault()}
        onDrop={(event) => {
          event.preventDefault()
          const payload = parseDragPayload(event)
          if (payload) {
            handleRootDrop(payload)
          }
        }}
      >
        <div
          aria-label={t('chat.filesRoot')}
          title={t('chat.filesRoot')}
          className={`flex items-center gap-1.5 rounded-lg px-2 py-1 text-[13px] font-medium transition-colors ${rootOver ? 'bg-accent/10 text-content' : 'text-content-muted'}`}
          onDragOver={(event) => {
            event.preventDefault()
            event.stopPropagation()
            setRootOver(true)
          }}
          onDragLeave={() => setRootOver(false)}
          onDrop={(event) => {
            event.preventDefault()
            event.stopPropagation()
            setRootOver(false)
            const payload = parseDragPayload(event)
            if (payload) {
              handleRootDrop(payload)
            }
          }}
        >
          <HomeIcon className="h-4 w-4 shrink-0 text-accent-soft" />
          <span className="min-w-0 flex-1 truncate text-[10px] font-normal text-content-muted">
            {t('chat.filesDropToRoot')}
          </span>
        </div>
        {groups.root.length > 0 ? (
          <ul className="space-y-1.5" aria-label={t('chat.filesTitle')}>
            {groups.root.map((attachment) => (
              <AttachmentRow
                key={attachment.id}
                attachment={attachment}
                onView={() => onView(attachment)}
                onDownload={() => onDownload(attachment)}
                onDelete={() =>
                  setDeleteTarget({
                    kind: 'file',
                    id: attachment.file_id,
                    name: attachment.name,
                  })
                }
                onDragStart={(event) =>
                  event.dataTransfer.setData(
                    'text/plain',
                    JSON.stringify({ kind: 'file', fileIds: [attachment.file_id] }),
                  )
                }
                onDropPayload={(payload) => handleFileDrop(payload, attachment)}
                onRename={() => askRenameFile(attachment)}
              />
            ))}
          </ul>
        ) : null}
        {groups.folders.map((folder) => (
          <AttachmentFolder
            key={folder.name}
            name={folder.name}
            count={folder.items.length}
            busy={busy}
            fileIds={folder.items.map((item) => item.file_id)}
            onDelete={() => setDeleteTarget({ kind: 'folder', name: folder.name })}
            onRename={() => askRenameFolder(folder.name)}
            onDropPayload={(payload) => handleFolderDrop(payload, folder.name)}
          >
            <ul className="ml-3 space-y-1.5 border-l border-line pl-1.5">
              {folder.items.map((attachment) => (
                <AttachmentRow
                  key={attachment.id}
                  attachment={attachment}
                  onView={() => onView(attachment)}
                  onDownload={() => onDownload(attachment)}
                  onDelete={() =>
                    setDeleteTarget({
                      kind: 'file',
                      id: attachment.file_id,
                      name: attachment.name,
                    })
                  }
                  onDragStart={(event) =>
                    event.dataTransfer.setData(
                      'text/plain',
                      JSON.stringify({ kind: 'file', fileIds: [attachment.file_id] }),
                    )
                  }
                  onDropPayload={(payload) => handleFileDrop(payload, attachment)}
                  onRename={() => askRenameFile(attachment)}
                  nested
                />
              ))}
            </ul>
          </AttachmentFolder>
        ))}
      </div>
      <PromptDialog
        open={promptTarget !== null}
        title={promptTarget?.title ?? ''}
        label={promptTarget?.label ?? ''}
        initialValue={promptTarget?.initialValue ?? ''}
        confirmLabel={promptTarget?.confirmLabel}
        loading={busy}
        onConfirm={(value) => void commitPrompt(value)}
        onClose={() => {
          if (!busy) {
            setPromptTarget(null)
          }
        }}
      />
      <ConfirmDialog
        open={deleteTarget !== null}
        title={
          deleteTarget?.kind === 'file' ? t('chat.deleteFileTitle') : t('chat.deleteFolderTitle')
        }
        description={
          deleteTarget?.kind === 'file'
            ? t('chat.deleteFileDescription', { name: deleteTarget.name })
            : t('chat.deleteFolderDescription', { name: deleteTarget?.name ?? '' })
        }
        confirmLabel={t('common.delete')}
        loading={busy}
        onConfirm={() => void handleDelete()}
        onClose={() => setDeleteTarget(null)}
      />
    </div>
  )
}


function AttachmentFolder({
  name,
  count,
  busy,
  fileIds,
  onDelete,
  onRename,
  onDropPayload,
  children,
}: {
  name: string
  count: number
  busy: boolean
  fileIds: string[]
  onDelete: () => void
  onRename?: () => void
  onDropPayload: (payload: DragPayload) => void
  children: ReactNode
}): JSX.Element {
  const { t } = useTranslation()
  const [collapsed, setCollapsed] = useState(false)
  const [over, setOver] = useState(false)
  return (
    <div>
      <div
        className={`flex items-center gap-1.5 rounded-lg px-2 py-1 text-[13px] font-medium transition-colors ${over ? 'bg-accent/10 text-content' : 'text-content-muted hover:bg-elevated/[0.06] hover:text-content'}`}
        draggable
        onDragStart={(event) =>
          event.dataTransfer.setData(
            'text/plain',
            JSON.stringify({ kind: 'folder', fileIds }),
          )
        }
        onDragOver={(event) => {
          event.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(event) => {
          event.preventDefault()
          event.stopPropagation()
          setOver(false)
          const payload = parseDragPayload(event)
          if (payload) {
            onDropPayload(payload)
          }
        }}
      >
        <button
          type="button"
          onClick={() => setCollapsed((current) => !current)}
          aria-expanded={!collapsed}
          aria-label={t('project.files.folderAria', { name })}
          className="flex min-w-0 flex-1 items-center gap-1.5 text-left focus-visible:outline-none"
        >
          <ChevronDownIcon
            className={`h-3.5 w-3.5 shrink-0 transition-transform ${collapsed ? '-rotate-90' : ''}`}
          />
          <FolderIcon className="h-4 w-4 shrink-0 text-accent-soft" />
          <span className="min-w-0 flex-1 truncate">{name}</span>
          <span className="shrink-0">{count}</span>
        </button>
        {onRename ? (
          <button
            type="button"
            onClick={onRename}
            disabled={busy}
            aria-label={t('chat.renameFolderTitle')}
            title={t('chat.renameFolderTitle')}
            className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-content-muted hover:bg-elevated/[0.1] hover:text-content focus-visible:outline-none disabled:opacity-40"
          >
            <PencilIcon className="h-3.5 w-3.5" />
          </button>
        ) : null}
        <button
          type="button"
          onClick={onDelete}
          disabled={busy}
          aria-label={t('chat.deleteFolderTitle')}
          title={t('chat.deleteFolderTitle')}
          className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-content-muted hover:bg-elevated/[0.1] hover:text-danger focus-visible:outline-none disabled:opacity-40"
        >
          <TrashIcon className="h-3.5 w-3.5" />
        </button>
      </div>
      {!collapsed ? children : null}
    </div>
  )
}

function WorkspaceFilesBody({
  projectId,
  filter,
}: {
  projectId: string
  filter: string
}): JSX.Element {
  const { t } = useTranslation()
  const state = useWorkspaceFiles(projectId)
  const actions = useWorkspaceFileActions(state)
  const [viewTarget, setViewTarget] = useState<WorkspaceFile | null>(null)

  const visibleFiles = useMemo(
    () => filterWorkspaceFiles(state.files, filter),
    [state.files, filter],
  )
  const visibleFolders = useMemo(
    () => (filter.trim() ? collectFolderPaths(visibleFiles) : state.folders),
    [filter, state.folders, visibleFiles],
  )
  const filteredCount = visibleFiles.length

  async function handleDownload(file: WorkspaceFile): Promise<void> {
    try {
      const blob = await state.download(file)
      triggerBlobDownload(blob, file.name)
    } catch {
      // actionError is set by the hook; the tree's disabled states surface it.
    }
  }

  function handleView(file: WorkspaceFile): void {
    setViewTarget(file)
  }

  function handleViewClose(): void {
    setViewTarget(null)
  }

  const hasContent = state.files.length > 0 || state.folders.length > 0

  if (state.loading && !hasContent) {
    return (
      <div className="flex justify-center py-8">
        <Spinner size="sm" label={t('project.files.loading')} />
      </div>
    )
  }
  if (state.error && !hasContent) {
    return (
      <EmptyState
        compact
        icon={<AlertIcon />}
        title={t('project.files.loadErrorTitle')}
        description={state.error}
        action={
          <Button variant="secondary" size="sm" onClick={() => void state.reload()}>
            {t('common.retry')}
          </Button>
        }
      />
    )
  }
  if (!hasContent) {
    return (
      <EmptyState
        compact
        title={t('project.files.emptyTitle')}
        description={t('project.files.emptyText')}
      />
    )
  }
  // Folders alone are content: the tree shows them even with no files yet.
  if (filteredCount === 0 && filter.trim()) {
    return (
      <EmptyState
        compact
        title={t('chat.filesPanelNoResults')}
        description={t('chat.filesPanelNoResultsHint')}
      />
    )
  }

  return (
    <>
      <div className="space-y-2">
        {state.actionError ? (
          <p
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-red-500/25 bg-red-500/10 px-3 py-2 text-[12px] leading-4 text-red-200"
          >
            <AlertIcon className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span className="min-w-0 flex-1">{state.actionError}</span>
            <button
              type="button"
              onClick={state.clearActionError}
              aria-label={t('common.close')}
              className="shrink-0 text-red-200/70 hover:text-red-100"
            >
              <CloseIcon className="h-3.5 w-3.5" />
            </button>
          </p>
        ) : null}
        <WorkspaceFileVersionActions
          projectId={projectId}
          state={state}
          actions={actions}
        />
        <WorkspaceFileTree
          files={visibleFiles}
          folders={visibleFolders}
          persistKey={`chat-project:${projectId}`}
          busy={state.busy}
          onDownload={(file) => void handleDownload(file)}
          onReplace={actions.requestReplace}
          onVersions={actions.openVersions}
          onView={handleView}
          onRetry={(file) => void state.extract(file)}
          onRefresh={() => void state.reload()}
        />
      </div>
      <WorkspaceFilePreviewer
        projectId={projectId}
        files={state.files}
        file={viewTarget}
        onOpenFile={setViewTarget}
        onClose={handleViewClose}
        onDownload={(file) => void handleDownload(file)}
      />
    </>
  )
}
