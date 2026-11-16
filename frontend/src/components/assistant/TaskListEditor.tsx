import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { AssistantTaskList, Task, TaskKind } from '../../api/types'
import { cn } from '../../lib/cn'
import { Button } from '../ui/Button'
import { MenuIcon, PlusIcon, TrashIcon } from '../ui/Icons'

interface DraftItem {
  id: string
  title: string
  kind: TaskKind
}

/**
 * Google-Keep style task list editor: one shared container per list, plain
 * rows (no per-item bubbles), roles heading/item, inline editing on hover,
 * an always-empty row to add items, and drag-reorder that persists positions.
 */
export function TaskListEditor({
  list,
  items,
  onAdd,
  onRename,
  onToggleDone,
  onSetKind,
  onDelete,
  onReorder,
  onDeleteList,
}: {
  list: AssistantTaskList
  items: Task[]
  onAdd: (title: string, kind: TaskKind) => Promise<void>
  onRename: (id: string, title: string) => Promise<void>
  onToggleDone: (task: Task) => Promise<void>
  onSetKind: (id: string, kind: TaskKind) => Promise<void>
  onDelete: (task: Task) => void
  onReorder: (orderedIds: string[]) => Promise<void>
  onDeleteList: () => void
}): JSX.Element {
  const { t } = useTranslation()
  const [editingId, setEditingId] = useState<string | null>(null)
  const [draftText, setDraftText] = useState('')
  const [dragId, setDragId] = useState<string | null>(null)
  const [overId, setOverId] = useState<string | null>(null)
  const [pending, setPending] = useState<DraftItem | null>(null)
  const editRef = useRef<HTMLInputElement | null>(null)
  const pendingRef = useRef<HTMLInputElement | null>(null)

  useEffect(() => {
    if (editingId && editRef.current) {
      editRef.current.focus()
      editRef.current.select()
    }
  }, [editingId])

  useEffect(() => {
    if (pending && pendingRef.current) {
      pendingRef.current.focus()
    }
  }, [pending])

  function startEdit(task: Task): void {
    setEditingId(task.id)
    setDraftText(task.title)
  }

  function commitEdit(id: string): void {
    const title = draftText.trim()
    setEditingId(null)
    if (title) {
      void onRename(id, title)
    }
  }

  function addPending(kind: TaskKind): void {
    setPending({ id: `draft-${Date.now()}`, title: '', kind })
  }

  async function commitPending(): Promise<void> {
    if (!pending) {
      return
    }
    const title = pending.title.trim()
    const kind = pending.kind
    setPending(null)
    if (title) {
      await onAdd(title, kind)
    }
  }

  function handleDrop(targetId: string): void {
    if (!dragId || dragId === targetId) {
      setDragId(null)
      setOverId(null)
      return
    }
    const ids = items.map((item) => item.id)
    const from = ids.indexOf(dragId)
    const to = ids.indexOf(targetId)
    if (from >= 0 && to >= 0) {
      ids.splice(from, 1)
      ids.splice(to, 0, dragId)
      void onReorder(ids)
    }
    setDragId(null)
    setOverId(null)
  }

  const sorted = [...items].sort((a, b) => a.position - b.position)

  return (
    <div className="rounded-2xl border border-line bg-surface/80 shadow-sm">
      {/* List header */}
      <div className="border-b border-line/60 px-4 pb-2.5 pt-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="min-w-0 truncate text-sm font-semibold text-content">{list.title}</h2>
          <div className="flex shrink-0 items-center gap-1">
            {list.description ? (
              <span className="text-[11px] text-content-muted">{list.description}</span>
            ) : null}
            <button
              type="button"
              onClick={onDeleteList}
              className="rounded p-1 text-content-muted/60 hover:text-red-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              aria-label={t('assistant.deleteList')}
              title={t('assistant.deleteList')}
            >
              <TrashIcon className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* Rows: plain, no per-item bubbles */}
      <ul className="px-2 py-1">
        {sorted.map((item) => (
          <li
            key={item.id}
            draggable
            onDragStart={() => setDragId(item.id)}
            onDragOver={(event) => {
              event.preventDefault()
              setOverId(item.id)
            }}
            onDrop={() => handleDrop(item.id)}
            onDragEnd={() => {
              setDragId(null)
              setOverId(null)
            }}
            className={cn(
              'group flex items-center gap-2 rounded-lg px-2 py-1 transition-colors',
              overId === item.id && dragId !== item.id ? 'bg-accent/10' : 'hover:bg-elevated/[0.06]',
              dragId === item.id ? 'opacity-40' : '',
            )}
          >
            <button
              type="button"
              className="shrink-0 cursor-grab touch-none rounded p-0.5 text-content-muted/40 opacity-0 transition-opacity hover:text-content-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent group-hover:opacity-100"
              aria-label={t('assistant.dragItem')}
              title={t('assistant.dragItem')}
            >
              <MenuIcon className="h-4 w-4" />
            </button>

            {item.kind === 'item' ? (
              <input
                type="checkbox"
                className="h-4 w-4 shrink-0 accent-accent"
                checked={item.status === 'done'}
                onChange={() => void onToggleDone(item)}
                aria-label={t('tasks.complete')}
              />
            ) : (
              <span className="w-4 shrink-0" aria-hidden="true" />
            )}

            {editingId === item.id ? (
              <input
                ref={editRef}
                value={draftText}
                onChange={(event) => setDraftText(event.target.value)}
                onBlur={() => commitEdit(item.id)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') {
                    commitEdit(item.id)
                  } else if (event.key === 'Escape') {
                    setEditingId(null)
                  }
                }}
                maxLength={200}
                className={cn(
                  'min-w-0 flex-1 bg-transparent text-sm outline-none focus:bg-elevated/[0.08]',
                  item.kind === 'heading'
                    ? 'text-xs font-semibold uppercase tracking-wide text-content'
                    : 'text-content',
                  item.status === 'done' ? 'line-through text-content-muted' : '',
                )}
              />
            ) : (
              <button
                type="button"
                onClick={() => startEdit(item)}
                className={cn(
                  'min-w-0 flex-1 truncate rounded px-0.5 py-0.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                  item.kind === 'heading'
                    ? 'text-xs font-semibold uppercase tracking-wide text-content-muted'
                    : 'text-sm text-content',
                  item.status === 'done' ? 'line-through text-content-muted' : '',
                )}
                title={t('assistant.inlineEditHint')}
              >
                {item.title || '\u00A0'}
              </button>
            )}

            {/* role + delete actions on hover */}
            <div className="flex shrink-0 items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100">
              <button
                type="button"
                onClick={() => void onSetKind(item.id, item.kind === 'heading' ? 'item' : 'heading')}
                className="rounded p-1 text-[10px] font-medium text-content-muted hover:bg-elevated/[0.08] hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                title={t('assistant.toggleRole')}
              >
                {item.kind === 'heading' ? t('assistant.roleItem') : t('assistant.roleHeading')}
              </button>
              <button
                type="button"
                onClick={() => onDelete(item)}
                className="rounded p-1 text-content-muted/60 hover:text-red-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                aria-label={t('tasks.delete')}
                title={t('tasks.delete')}
              >
                <TrashIcon className="h-3.5 w-3.5" />
              </button>
            </div>
          </li>
        ))}

        {/* Always-empty pending row */}
        {pending ? (
          <li className="flex items-center gap-2 px-2 py-1">
            <span className="w-4 shrink-0" aria-hidden="true" />
            {pending.kind === 'item' ? (
              <span className="h-4 w-4 shrink-0 rounded-sm border border-line" aria-hidden="true" />
            ) : null}
            <input
              ref={pendingRef}
              value={pending.title}
              onChange={(event) => setPending({ ...pending, title: event.target.value })}
              onBlur={() => void commitPending()}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  void commitPending()
                } else if (event.key === 'Escape') {
                  setPending(null)
                }
              }}
              maxLength={200}
              placeholder={t('assistant.newItemPlaceholder')}
              className={cn(
                'min-w-0 flex-1 rounded bg-elevated/[0.05] px-1.5 py-0.5 text-sm text-content outline-none placeholder:text-content-muted focus:bg-elevated/[0.1]',
                pending.kind === 'heading'
                  ? 'text-xs font-semibold uppercase tracking-wide'
                  : 'text-sm',
              )}
            />
            <div className="flex shrink-0 items-center gap-0.5">
              <button
                type="button"
                onClick={() => setPending({ ...pending, kind: pending.kind === 'heading' ? 'item' : 'heading' })}
                className="rounded p-1 text-[10px] font-medium text-content-muted hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                title={t('assistant.toggleRole')}
              >
                {pending.kind === 'heading' ? t('assistant.roleItem') : t('assistant.roleHeading')}
              </button>
              <button
                type="button"
                onClick={() => setPending(null)}
                className="rounded p-1 text-content-muted/60 hover:text-red-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                aria-label={t('tasks.delete')}
              >
                <TrashIcon className="h-3.5 w-3.5" />
              </button>
            </div>
          </li>
        ) : null}
      </ul>

      {/* Add: always starts empty */}
      <div className="flex items-center gap-1 px-3 pb-2.5 pt-0.5">
        <Button variant="ghost" size="sm" icon={<PlusIcon className="h-4 w-4" />} onClick={() => addPending('item')}>
          {t('assistant.addItem')}
        </Button>
        <Button variant="ghost" size="sm" onClick={() => addPending('heading')}>
          {t('assistant.addHeading')}
        </Button>
        {sorted.length > 1 ? (
          <span className="ml-auto hidden text-[11px] text-content-muted/60 sm:block">
            {t('assistant.reorderHint')}
          </span>
        ) : null}
      </div>
    </div>
  )
}