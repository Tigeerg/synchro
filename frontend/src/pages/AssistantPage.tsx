import { useCallback, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import type {
  AgendaToday,
  AssistantNote,
  AssistantTaskList,
  CalendarEvent,
  Goal,
  Task,
  TaskKind,
} from '../api/types'
import { assistantApi } from '../api/endpoints'
import { toUserMessage } from '../api/errors'
import { useShell } from '../components/layout/ShellContext'
import { Tabs, tabButtonId, tabPanelId } from '../components/ui/Tabs'
import { EventDialog, GoalDialog, NoteDialog, TaskDialog } from '../components/tasks/AssistantDialogs'
import { Button } from '../components/ui/Button'
import { ConfirmDialog } from '../components/ui/ConfirmDialog'
import { EmptyState } from '../components/ui/EmptyState'
import { AlertIcon, MenuIcon, PlusIcon, RefreshIcon } from '../components/ui/Icons'
import { Spinner } from '../components/ui/Spinner'

type Tab = 'today' | 'tasks' | 'plans' | 'calendar' | 'mail' | 'news' | 'notes' | 'chat'
type DeleteTarget = { kind: 'task' | 'goal' | 'note' | 'list'; id: string; title: string }

const TABS: Tab[] = ['today', 'tasks', 'plans', 'calendar', 'mail', 'news', 'notes', 'chat']

function formatDateTime(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) {
    return iso
  }
  return date.toLocaleString(undefined, { dateStyle: 'short', timeStyle: 'short' })
}

export function AssistantPage(): JSX.Element {
  const { t } = useTranslation()
  const { openSidebar } = useShell()
  const [tab, setTab] = useState<Tab>('today')
  const [tasks, setTasks] = useState<Task[]>([])
  const [goals, setGoals] = useState<Goal[]>([])
  const [events, setEvents] = useState<CalendarEvent[]>([])
  const [notes, setNotes] = useState<AssistantNote[]>([])
  const [lists, setLists] = useState<AssistantTaskList[]>([])
  const [selectedListId, setSelectedListId] = useState<string | null>(null)
  const [listItems, setListItems] = useState<Task[]>([])
  const [listLoading, setListLoading] = useState(false)
  const [newListTitle, setNewListTitle] = useState('')
  const [newItemText, setNewItemText] = useState('')
  const [agenda, setAgenda] = useState<AgendaToday | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [taskDialog, setTaskDialog] = useState<{ open: boolean; task: Task | null }>({
    open: false,
    task: null,
  })
  const [goalOpen, setGoalOpen] = useState(false)
  const [eventOpen, setEventOpen] = useState(false)
  const [noteOpen, setNoteOpen] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<DeleteTarget | null>(null)
  const [deleting, setDeleting] = useState(false)

  const load = useCallback(async (): Promise<void> => {
    setError(null)
    try {
      const [taskList, goalList, eventList, noteList, listCollection, agendaToday] =
        await Promise.all([
          assistantApi.tasks.list({ limit: 500 }),
          assistantApi.goals.list(),
          assistantApi.events.list(),
          assistantApi.notes.list(),
          assistantApi.taskLists.list(),
          assistantApi.agendaToday(),
        ])
      setTasks(taskList.items)
      setGoals(goalList.items)
      setEvents(eventList.items)
      setNotes(noteList.items)
      setLists(listCollection.items)
      setAgenda(agendaToday)
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    if (!selectedListId && lists.length > 0) {
      setSelectedListId(lists[0].id)
    }
  }, [lists, selectedListId])

  const fetchListItems = useCallback(async (listId: string): Promise<void> => {
    if (!listId) {
      setListItems([])
      return
    }
    setListLoading(true)
    try {
      const data = await assistantApi.tasks.list({ list_id: listId, limit: 500 })
      setListItems(data.items)
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setListLoading(false)
    }
  }, [])

  useEffect(() => {
    if (!selectedListId) {
      setListItems([])
      return
    }
    void fetchListItems(selectedListId)
  }, [selectedListId, fetchListItems])

  const selectedList = useMemo(
    () => lists.find((list) => list.id === selectedListId) ?? null,
    [lists, selectedListId],
  )

  const openTasks = useMemo(
    () =>
      tasks
        .filter((task) => task.status !== 'done')
        .sort((a, b) => (a.due_at ?? '9999').localeCompare(b.due_at ?? '9999')),
    [tasks],
  )

  async function completeTask(task: Task): Promise<void> {
    await assistantApi.tasks.complete(task.id)
    await load()
    if (selectedListId) {
      await fetchListItems(selectedListId)
    }
  }

  async function handleDelete(): Promise<void> {
    if (!deleteTarget) {
      return
    }
    setDeleting(true)
    try {
      if (deleteTarget.kind === 'task') {
        await assistantApi.tasks.remove(deleteTarget.id)
      } else if (deleteTarget.kind === 'goal') {
        await assistantApi.goals.remove(deleteTarget.id)
      } else if (deleteTarget.kind === 'list') {
        await assistantApi.taskLists.remove(deleteTarget.id)
        if (selectedListId === deleteTarget.id) {
          setSelectedListId(null)
        }
      } else {
        await assistantApi.notes.remove(deleteTarget.id)
      }
      setDeleteTarget(null)
      await load()
      if (selectedListId && deleteTarget.kind !== 'list') {
        await fetchListItems(selectedListId)
      }
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setDeleting(false)
    }
  }

  async function createList(): Promise<void> {
    const title = newListTitle.trim()
    if (!title) {
      return
    }
    try {
      const created = await assistantApi.taskLists.create({ title })
      setNewListTitle('')
      setLists((current) => [...current, created])
      setSelectedListId(created.id)
    } catch (caught) {
      setError(toUserMessage(caught))
    }
  }

  async function addItem(kind: TaskKind): Promise<void> {
    const title = newItemText.trim()
    if (!title || !selectedListId) {
      return
    }
    try {
      await assistantApi.tasks.create({ title, kind, list_id: selectedListId })
      setNewItemText('')
      await fetchListItems(selectedListId)
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    }
  }

  function handlePrimaryAction(): void {
    if (tab === 'plans') {
      setGoalOpen(true)
    } else if (tab === 'calendar') {
      setEventOpen(true)
    } else if (tab === 'notes') {
      setNoteOpen(true)
    } else {
      setTaskDialog({ open: true, task: null })
    }
  }

  function renderTaskRow(task: Task): JSX.Element {
    return (
      <li
        key={task.id}
        className="flex items-start gap-3 rounded-xl border border-line bg-surface/60 px-3 py-2.5"
      >
        <input
          type="checkbox"
          className="mt-1 h-4 w-4 shrink-0 accent-accent"
          checked={task.status === 'done'}
          onChange={() => void completeTask(task)}
          aria-label={t('tasks.complete')}
        />
        <div className="min-w-0 flex-1">
          <p
            className={
              task.status === 'done'
                ? 'text-sm text-content-muted line-through'
                : 'text-sm font-medium text-content'
            }
          >
            {task.title}
          </p>
          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-content-muted">
            <span className="rounded-full bg-elevated/[0.08] px-2 py-0.5">
              {t(`tasks.priority.${task.priority}`)}
            </span>
            {task.due_at ? <span>{formatDateTime(task.due_at)}</span> : null}
            {!task.due_at && task.due_window ? (
              <span>{t(`tasks.dueWindow.${task.due_window}`)}</span>
            ) : null}
            {task.category ? <span>· {task.category}</span> : null}
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <Button variant="ghost" size="sm" onClick={() => setTaskDialog({ open: true, task })}>
            {t('tasks.edit')}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setDeleteTarget({ kind: 'task', id: task.id, title: task.title })}
          >
            {t('tasks.delete')}
          </Button>
        </div>
      </li>
    )
  }

  function renderEvent(event: CalendarEvent): JSX.Element {
    return (
      <li key={event.id} className="rounded-xl border border-accent/20 bg-accent/[0.06] px-3 py-2.5">
        <p className="text-sm font-medium text-content">{event.title}</p>
        <p className="mt-0.5 text-[11px] text-content-muted">
          {formatDateTime(event.starts_at)}
          {event.location ? ` · ${event.location}` : ''}
        </p>
      </li>
    )
  }

  function renderSoon(titleKey: string, hintKey: string): JSX.Element {
    return (
      <div className="rounded-2xl border border-line bg-surface/50 px-4 py-6 text-center">
        <p className="text-sm font-medium text-content">{t(titleKey)}</p>
        <p className="mx-auto mt-1 max-w-md text-sm text-content-muted">{t(hintKey)}</p>
      </div>
    )
  }

  function renderLists(): JSX.Element {
    return (
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-1.5">
          {lists.map((list) => (
            <button
              key={list.id}
              type="button"
              onClick={() => setSelectedListId(list.id)}
              aria-pressed={selectedListId === list.id}
              className={
                selectedListId === list.id
                  ? 'rounded-full bg-accent/15 px-3 py-1.5 text-xs font-medium text-accent-soft'
                  : 'rounded-full px-3 py-1.5 text-xs text-content-muted hover:bg-elevated/[0.06] hover:text-content'
              }
            >
              {list.title}
            </button>
          ))}
          <div className="flex items-center gap-1">
            <input
              value={newListTitle}
              onChange={(event) => setNewListTitle(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  void createList()
                }
              }}
              placeholder={t('assistant.newListPlaceholder')}
              maxLength={200}
              className="w-40 rounded-full border border-line bg-surface/80 px-3 py-1.5 text-xs text-content placeholder:text-content-muted focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
            />
            <Button variant="secondary" size="sm" onClick={() => void createList()} disabled={!newListTitle.trim()}>
              {t('assistant.newList')}
            </Button>
          </div>
        </div>

        {selectedList ? (
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h2 className="min-w-0 truncate text-sm font-semibold text-content">
                {selectedList.title}
              </h2>
              <Button
                variant="ghost"
                size="sm"
                onClick={() =>
                  setDeleteTarget({ kind: 'list', id: selectedList.id, title: selectedList.title })
                }
              >
                {t('assistant.deleteList')}
              </Button>
            </div>

            {listLoading ? (
              <div className="flex justify-center py-6">
                <Spinner size="sm" label={t('tasks.loading')} />
              </div>
            ) : listItems.length > 0 ? (
              <ul className="space-y-1.5">
                {listItems.map((item) =>
                  item.kind === 'heading' ? (
                    <li
                      key={item.id}
                      className="flex items-center justify-between gap-2 rounded-lg px-2 py-1 text-xs font-semibold uppercase tracking-wide text-content-muted"
                    >
                      <span className="min-w-0 truncate">{item.title}</span>
                      <button
                        type="button"
                        onClick={() =>
                          setDeleteTarget({ kind: 'task', id: item.id, title: item.title })
                        }
                        className="shrink-0 rounded p-1 text-content-muted hover:text-red-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                        aria-label={t('tasks.delete')}
                      >
                        ×
                      </button>
                    </li>
                  ) : (
                    <li
                      key={item.id}
                      className="flex items-start gap-3 rounded-xl border border-line bg-surface/60 px-3 py-2.5"
                    >
                      <input
                        type="checkbox"
                        className="mt-1 h-4 w-4 shrink-0 accent-accent"
                        checked={item.status === 'done'}
                        onChange={() => void completeTask(item)}
                        aria-label={t('tasks.complete')}
                      />
                      <span
                        className={
                          item.status === 'done'
                            ? 'min-w-0 flex-1 text-sm text-content-muted line-through'
                            : 'min-w-0 flex-1 text-sm text-content'
                        }
                      >
                        {item.title}
                      </span>
                      <button
                        type="button"
                        onClick={() =>
                          setDeleteTarget({ kind: 'task', id: item.id, title: item.title })
                        }
                        className="shrink-0 rounded p-1 text-content-muted hover:text-red-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                        aria-label={t('tasks.delete')}
                      >
                        ×
                      </button>
                    </li>
                  ),
                )}
              </ul>
            ) : (
              <EmptyState compact title={t('assistant.emptyList')} />
            )}

            <div className="flex flex-wrap items-center gap-2">
              <input
                value={newItemText}
                onChange={(event) => setNewItemText(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') {
                    void addItem('item')
                  }
                }}
                placeholder={t('assistant.addItemPlaceholder')}
                maxLength={200}
                className="min-w-0 flex-1 rounded-xl border border-line bg-surface/80 px-3 py-2 text-sm text-content placeholder:text-content-muted focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
              />
              <Button
                variant="secondary"
                size="sm"
                onClick={() => void addItem('item')}
                disabled={!newItemText.trim()}
              >
                {t('assistant.addItem')}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => void addItem('heading')}
                disabled={!newItemText.trim()}
              >
                {t('assistant.addHeading')}
              </Button>
            </div>
          </div>
        ) : (
          <EmptyState
            compact
            title={t('assistant.emptyLists')}
            description={t('assistant.emptyListsHint')}
          />
        )}
      </div>
    )
  }

  function renderBody(): JSX.Element {
    if (loading) {
      return (
        <div className="flex justify-center py-10">
          <Spinner size="sm" label={t('tasks.loading')} />
        </div>
      )
    }
    if (tab === 'today') {
      const todayTasks = agenda?.tasks_today ?? []
      const overdue = agenda?.tasks_overdue ?? []
      const dayEvents = agenda?.events_today ?? []
      if (todayTasks.length === 0 && overdue.length === 0 && dayEvents.length === 0) {
        return <EmptyState compact title={t('tasks.emptyToday')} description={t('tasks.emptyTodayHint')} />
      }
      return (
        <div className="space-y-5">
          {overdue.length > 0 ? (
            <section className="space-y-2">
              <h2 className="text-xs font-semibold uppercase tracking-wide text-amber-300">
                {t('tasks.overdue')}
              </h2>
              <ul className="space-y-2">{overdue.map(renderTaskRow)}</ul>
            </section>
          ) : null}
          <section className="space-y-2">
            <h2 className="text-xs font-semibold uppercase tracking-wide text-content-muted">
              {t('tasks.tasksToday')}
            </h2>
            {todayTasks.length > 0 ? (
              <ul className="space-y-2">{todayTasks.map(renderTaskRow)}</ul>
            ) : (
              <p className="text-sm text-content-muted">{t('tasks.emptyTodayTasks')}</p>
            )}
          </section>
          <section className="space-y-2">
            <h2 className="text-xs font-semibold uppercase tracking-wide text-content-muted">
              {t('tasks.eventsToday')}
            </h2>
            {dayEvents.length > 0 ? (
              <ul className="space-y-2">{dayEvents.map(renderEvent)}</ul>
            ) : (
              <p className="text-sm text-content-muted">{t('tasks.emptyEventsToday')}</p>
            )}
          </section>
        </div>
      )
    }
    if (tab === 'tasks') {
      return renderLists()
    }
    if (tab === 'plans') {
      return goals.length > 0 ? (
        <ul className="space-y-2">
          {goals.map((goal) => (
            <li
              key={goal.id}
              className="flex items-start justify-between gap-3 rounded-xl border border-line bg-surface/60 px-3 py-2.5"
            >
              <div className="min-w-0">
                <p className="text-sm font-medium text-content">{goal.title}</p>
                <p className="mt-0.5 text-[11px] text-content-muted">
                  {t(`tasks.horizon.${goal.horizon}`)} · {t(`tasks.goalStatus.${goal.status}`)}
                </p>
              </div>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setDeleteTarget({ kind: 'goal', id: goal.id, title: goal.title })}
              >
                {t('tasks.delete')}
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <EmptyState compact title={t('tasks.emptyPlans')} />
      )
    }
    if (tab === 'calendar') {
      const sortedEvents = [...events].sort((a, b) => a.starts_at.localeCompare(b.starts_at))
      return sortedEvents.length > 0 ? (
        <ul className="space-y-2">{sortedEvents.map(renderEvent)}</ul>
      ) : (
        <EmptyState compact title={t('assistant.emptyCalendar')} />
      )
    }
    if (tab === 'mail') {
      return renderSoon('assistant.mailTitle', 'assistant.mailSoon')
    }
    if (tab === 'news') {
      return renderSoon('assistant.newsTitle', 'assistant.newsSoon')
    }
    if (tab === 'chat') {
      return (
        <div className="rounded-2xl border border-line bg-surface/50 px-4 py-6 text-center">
          <p className="text-sm font-medium text-content">{t('assistant.chatTitle')}</p>
          <p className="mx-auto mt-1 max-w-md text-sm text-content-muted">{t('assistant.chatHint')}</p>
          <Link
            to="/"
            className="mt-3 inline-flex items-center justify-center rounded-xl bg-accent px-4 py-2 text-sm font-medium text-ink-950 transition-opacity hover:opacity-90"
          >
            {t('assistant.openChat')}
          </Link>
        </div>
      )
    }
    return notes.length > 0 ? (
      <ul className="space-y-2">
        {notes.map((note) => (
          <li key={note.id} className="rounded-xl border border-line bg-surface/60 px-3 py-2.5">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                {note.title ? <p className="text-sm font-medium text-content">{note.title}</p> : null}
                <p className="mt-0.5 whitespace-pre-wrap break-words text-sm text-content-muted">
                  {note.body.length > 280 ? `${note.body.slice(0, 280)}…` : note.body}
                </p>
                {note.tags.length > 0 ? (
                  <div className="mt-1 flex flex-wrap gap-1">
                    {note.tags.map((tag) => (
                      <span
                        key={tag}
                        className="rounded-full bg-elevated/[0.08] px-2 py-0.5 text-[10px] text-content-muted"
                      >
                        {tag}
                      </span>
                    ))}
                  </div>
                ) : null}
              </div>
              <Button
                variant="ghost"
                size="sm"
                onClick={() =>
                  setDeleteTarget({
                    kind: 'note',
                    id: note.id,
                    title: note.title ?? note.body.slice(0, 40),
                  })
                }
              >
                {t('tasks.delete')}
              </Button>
            </div>
          </li>
        ))}
      </ul>
    ) : (
      <EmptyState compact title={t('tasks.emptyNotes')} />
    )
  }

  const showPrimary = tab !== 'mail' && tab !== 'news' && tab !== 'chat'
  const primaryLabel =
    tab === 'plans'
      ? t('tasks.newGoal')
      : tab === 'calendar'
        ? t('tasks.newEvent')
        : tab === 'notes'
          ? t('tasks.newNote')
          : t('tasks.newTask')

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="flex items-center gap-2 border-b border-line px-3 py-2.5 sm:px-5">
        <Button
          variant="ghost"
          size="icon"
          className="lg:hidden"
          onClick={openSidebar}
          aria-label={t('common.openChats')}
        >
          <MenuIcon />
        </Button>
        <h1 className="min-w-0 flex-1 truncate text-base font-semibold text-content">
          {t('assistant.title')}
        </h1>
        <Button variant="ghost" size="icon" onClick={() => void load()} aria-label={t('common.retry')}>
          <RefreshIcon />
        </Button>
        {tab === 'today' || tab === 'calendar' ? (
          <Button variant="secondary" size="sm" onClick={() => setEventOpen(true)}>
            {t('tasks.newEvent')}
          </Button>
        ) : null}
        {showPrimary && tab !== 'tasks' ? (
          <Button variant="primary" size="sm" icon={<PlusIcon className="h-4 w-4" />} onClick={handlePrimaryAction}>
            {primaryLabel}
          </Button>
        ) : null}
      </header>

      <Tabs
        idBase="assistant"
        label={t('assistant.title')}
        tabs={TABS.map((item) => ({ id: item, label: t(`assistant.tabs.${item}`) }))}
        active={tab}
        onChange={(id) => setTab(id as Tab)}
        variant="pill"
        className="px-3"
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div
          id={tabPanelId('assistant', tab)}
          role="tabpanel"
          aria-labelledby={tabButtonId('assistant', tab)}
          className="mx-auto w-full max-w-3xl space-y-4 px-3 py-5 sm:px-6"
        >
          {error ? (
            <div role="alert" className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200">
              <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          ) : null}
          {renderBody()}
          {tab === 'tasks' && openTasks.length === 0 && lists.length === 0 ? (
            <p className="text-center text-sm text-content-muted">{t('tasks.emptyUpcoming')}</p>
          ) : null}
        </div>
      </div>

      <TaskDialog
        open={taskDialog.open}
        task={taskDialog.task}
        onClose={() => setTaskDialog({ open: false, task: null })}
        onSaved={() => void load()}
      />
      <GoalDialog open={goalOpen} onClose={() => setGoalOpen(false)} onSaved={() => void load()} />
      <EventDialog open={eventOpen} onClose={() => setEventOpen(false)} onSaved={() => void load()} />
      <NoteDialog open={noteOpen} onClose={() => setNoteOpen(false)} onSaved={() => void load()} />
      <ConfirmDialog
        open={deleteTarget !== null}
        title={t('tasks.confirmDeleteTitle')}
        description={t('tasks.confirmDeleteDescription', { name: deleteTarget?.title ?? '' })}
        confirmLabel={t('tasks.delete')}
        loading={deleting}
        onConfirm={() => void handleDelete()}
        onClose={() => setDeleteTarget(null)}
      />
    </div>
  )
}
