import { useState, type DragEvent } from 'react'
import { useTranslation } from 'react-i18next'
import type { AssistantTaskList, Task, TaskStatus } from '../../api/types'
import { cn } from '../../lib/cn'
import { Button } from '../ui/Button'
import { PlusIcon, TrashIcon } from '../ui/Icons'

const COLUMNS: TaskStatus[] = ['open', 'in_progress', 'needs_info', 'done']

const COLUMN_ACCENT: Record<TaskStatus, string> = {
  open: 'border-t-slate-400/70',
  in_progress: 'border-t-sky-400/70',
  needs_info: 'border-t-amber-400/70',
  done: 'border-t-emerald-400/70',
}

const STATUS_DOT: Record<TaskStatus, string> = {
  open: 'bg-slate-400',
  in_progress: 'bg-sky-400',
  needs_info: 'bg-amber-400',
  done: 'bg-emerald-400',
}

const PRIORITY_DOT: Record<Task['priority'], string> = {
  high: 'bg-rose-400',
  medium: 'bg-amber-400',
  low: 'bg-slate-400',
}

function formatDue(iso: string | null): string | null {
  if (!iso) {
    return null
  }
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) {
    return null
  }
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

interface TaskBoardProps {
  tasks: Task[]
  lists: AssistantTaskList[]
  selectedListId: string | null
  onSelectList: (id: string | null) => void
  onMove: (task: Task, status: TaskStatus) => void
  onEdit: (task: Task) => void
  onDelete: (task: Task) => void
  onQuickAdd: (title: string, status: TaskStatus) => Promise<void>
  onOpenTaskDialog: () => void
}

export function TaskBoard({
  tasks,
  lists,
  selectedListId,
  onSelectList,
  onMove,
  onEdit,
  onDelete,
  onQuickAdd,
  onOpenTaskDialog,
}: TaskBoardProps): JSX.Element {
  const { t } = useTranslation()
  const [draggedId, setDraggedId] = useState<string | null>(null)
  const [overColumn, setOverColumn] = useState<TaskStatus | null>(null)
  const [adding, setAdding] = useState<TaskStatus | null>(null)
  const [draft, setDraft] = useState('')

  const visible = selectedListId ? tasks.filter((task) => task.list_id === selectedListId) : tasks

  function byStatus(status: TaskStatus): Task[] {
    return visible
      .filter((task) => task.status === status)
      .sort((a, b) => (a.due_at ?? '9999').localeCompare(b.due_at ?? '9999'))
  }

  function handleDrop(event: DragEvent<HTMLDivElement>, status: TaskStatus): void {
    event.preventDefault()
    event.stopPropagation()
    setOverColumn(null)
    const id = draggedId ?? event.dataTransfer.getData('text/plain')
    const task = tasks.find((item) => item.id === id)
    setDraggedId(null)
    if (task && task.status !== status) {
      onMove(task, status)
    }
  }

  async function submitQuickAdd(status: TaskStatus): Promise<void> {
    const title = draft.trim()
    if (!title) {
      return
    }
    await onQuickAdd(title, status)
    setDraft('')
    setAdding(null)
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          onClick={() => onSelectList(null)}
          aria-pressed={selectedListId === null}
          className={cn(
            'rounded-full px-3 py-1.5 text-xs font-medium transition-colors',
            selectedListId === null
              ? 'bg-accent/15 text-accent-soft'
              : 'text-content-muted hover:bg-elevated/[0.06] hover:text-content',
          )}
        >
          {t('tasks.board.all')}
        </button>
        {lists.map((list) => (
          <button
            key={list.id}
            type="button"
            onClick={() => onSelectList(list.id)}
            aria-pressed={selectedListId === list.id}
            className={cn(
              'rounded-full px-3 py-1.5 text-xs font-medium transition-colors',
              selectedListId === list.id
                ? 'bg-accent/15 text-accent-soft'
                : 'text-content-muted hover:bg-elevated/[0.06] hover:text-content',
            )}
          >
            {list.title}
          </button>
        ))}
        <Button
          variant="ghost"
          size="sm"
          className="ml-auto"
          icon={<PlusIcon className="h-4 w-4" />}
          onClick={onOpenTaskDialog}
        >
          {t('tasks.newTask')}
        </Button>
      </div>

      <div className="flex gap-3 overflow-x-auto pb-2">
        {COLUMNS.map((status) => {
          const cards = byStatus(status)
          return (
            <div
              key={status}
              onDragOver={(event) => {
                event.preventDefault()
                setOverColumn(status)
              }}
              onDragLeave={() => setOverColumn((current) => (current === status ? null : current))}
              onDrop={(event) => handleDrop(event, status)}
              className={cn(
                'flex min-h-[220px] w-[260px] shrink-0 flex-col rounded-xl border border-t-2 border-line bg-surface/40',
                COLUMN_ACCENT[status],
                overColumn === status && 'bg-accent/[0.06] ring-1 ring-accent/40',
              )}
            >
              <div className="flex items-center gap-2 px-3 py-2">
                <span className={cn('h-2 w-2 rounded-full', STATUS_DOT[status])} aria-hidden="true" />
                <h3 className="min-w-0 flex-1 truncate text-xs font-semibold uppercase tracking-wide text-content">
                  {t(`tasks.status.${status}`)}
                </h3>
                <span className="rounded-full bg-elevated/[0.08] px-1.5 py-0.5 text-[11px] text-content-muted">
                  {cards.length}
                </span>
              </div>

              <ul className="min-h-0 flex-1 space-y-2 overflow-y-auto px-2 pb-2">
                {cards.map((task) => {
                  const due = formatDue(task.due_at)
                  return (
                    <li key={task.id}>
                      <div
                        draggable
                        onDragStart={(event) => {
                          setDraggedId(task.id)
                          event.dataTransfer.setData('text/plain', task.id)
                          event.dataTransfer.effectAllowed = 'move'
                        }}
                        onDragEnd={() => setDraggedId(null)}
                        className={cn(
                          'group cursor-grab rounded-lg border border-line bg-surface px-2.5 py-2 shadow-sm transition-colors hover:border-accent/40 active:cursor-grabbing',
                          draggedId === task.id && 'opacity-50',
                        )}
                      >
                        <div className="flex items-start gap-1.5">
                          <span
                            className={cn('mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full', PRIORITY_DOT[task.priority])}
                            title={t(`tasks.priority.${task.priority}`)}
                            aria-hidden="true"
                          />
                          <button
                            type="button"
                            onClick={() => onEdit(task)}
                            className="min-w-0 flex-1 text-left text-sm text-content hover:text-accent-soft"
                          >
                            {task.title}
                          </button>
                          <button
                            type="button"
                            onClick={() => onDelete(task)}
                            aria-label={t('tasks.delete')}
                            title={t('tasks.delete')}
                            className="shrink-0 rounded p-0.5 text-content-muted opacity-0 transition-opacity hover:text-rose-400 focus-visible:opacity-100 group-hover:opacity-100"
                          >
                            <TrashIcon className="h-3.5 w-3.5" />
                          </button>
                        </div>
                        {task.labels && task.labels.length > 0 ? (
                          <div className="mt-1.5 flex flex-wrap gap-1">
                            {task.labels.map((label) => (
                              <span
                                key={label}
                                className="rounded-full bg-accent/[0.1] px-1.5 py-0.5 text-[10px] text-accent-soft"
                              >
                                {label}
                              </span>
                            ))}
                          </div>
                        ) : null}
                        <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11px] text-content-muted">
                          {due ? (
                            <span className="rounded bg-elevated/[0.08] px-1.5 py-0.5 tabular-nums">
                              {due}
                            </span>
                          ) : null}
                          {!task.due_at && task.due_window ? (
                            <span className="rounded bg-elevated/[0.08] px-1.5 py-0.5">
                              {t(`tasks.dueWindow.${task.due_window}`)}
                            </span>
                          ) : null}
                          {task.category ? <span>· {task.category}</span> : null}
                        </div>
                      </div>
                    </li>
                  )
                })}
                {cards.length === 0 ? (
                  <li className="px-1 py-4 text-center text-[11px] text-content-muted">
                    {t('tasks.board.empty')}
                  </li>
                ) : null}
              </ul>

              <div className="border-t border-line/60 p-2">
                {adding === status ? (
                  <input
                    autoFocus
                    value={draft}
                    onChange={(event) => setDraft(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter') {
                        void submitQuickAdd(status)
                      }
                      if (event.key === 'Escape') {
                        setDraft('')
                        setAdding(null)
                      }
                    }}
                    onBlur={() => {
                      if (!draft.trim()) {
                        setAdding(null)
                      }
                    }}
                    placeholder={t('tasks.board.addPlaceholder')}
                    maxLength={200}
                    className="w-full rounded-lg border border-line bg-surface px-2 py-1.5 text-sm text-content placeholder:text-content-muted focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent"
                  />
                ) : (
                  <button
                    type="button"
                    onClick={() => {
                      setDraft('')
                      setAdding(status)
                    }}
                    className="flex w-full items-center gap-1 rounded-lg px-2 py-1 text-xs text-content-muted transition-colors hover:bg-elevated/[0.06] hover:text-content"
                  >
                    <PlusIcon className="h-3.5 w-3.5" />
                    {t('tasks.board.addCard')}
                  </button>
                )}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}