import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type {
  AgendaToday,
  AssistantNote,
  AssistantTaskList,
  CalendarEvent,
  Goal,
  NewsItem,
  Task,
  TaskKind,
} from '../api/types'
import { assistantApi, newsApi } from '../api/endpoints'
import { toUserMessage } from '../api/errors'
import { useShell } from '../components/layout/ShellContext'
import { AssistantChat } from '../components/assistant/AssistantChat'
import { DayView } from '../components/assistant/DayView'
import { MonthCalendar } from '../components/assistant/MonthCalendar'
import { NewsPanel } from '../components/assistant/NewsPanel'
import { TaskListEditor } from '../components/assistant/TaskListEditor'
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
  const [noteView, setNoteView] = useState<'active' | 'archive' | 'trash'>('active')
  const [lists, setLists] = useState<AssistantTaskList[]>([])
  const [selectedListId, setSelectedListId] = useState<string | null>(null)
  const [listItems, setListItems] = useState<Task[]>([])
  const [newListTitle, setNewListTitle] = useState('')
  const [agenda, setAgenda] = useState<AgendaToday | null>(null)
  const [unreadNews, setUnreadNews] = useState<NewsItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [taskDialog, setTaskDialog] = useState<{ open: boolean; task: Task | null }>({
    open: false,
    task: null,
  })
  const [goalOpen, setGoalOpen] = useState(false)
  const [eventOpen, setEventOpen] = useState(false)
  const [eventDate, setEventDate] = useState<Date | null>(null)
  const [selectedDay, setSelectedDay] = useState<Date | null>(null)
  const [noteOpen, setNoteOpen] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<DeleteTarget | null>(null)
  const [deleting, setDeleting] = useState(false)

  const aliveRef = useRef(true)

  useEffect(() => {
    aliveRef.current = true
    return () => {
      aliveRef.current = false
    }
  }, [])

  const load = useCallback(async (): Promise<void> => {
    setError(null)
    // Load sections independently: a single failed request must not hide the
    // data that did arrive, so use allSettled instead of all.
    const [taskR, goalR, eventR, noteR, listR, agendaR, newsR] = await Promise.allSettled([
      assistantApi.tasks.list({ limit: 500 }),
      assistantApi.goals.list(),
      assistantApi.events.list(),
      assistantApi.notes.list(
        noteView === 'archive' ? { archived: true } : noteView === 'trash' ? { trashed: true } : {},
      ),
      assistantApi.taskLists.list(),
      assistantApi.agendaToday(),
      newsApi.items.list({ unread_only: true, limit: 5 }),
    ])
    if (!aliveRef.current) {
      return
    }
    const settled = [taskR, goalR, eventR, noteR, listR, agendaR]
    if (taskR.status === 'fulfilled') {
      setTasks(taskR.value.items)
    }
    if (goalR.status === 'fulfilled') {
      setGoals(goalR.value.items)
    }
    if (eventR.status === 'fulfilled') {
      setEvents(eventR.value.items)
    }
    if (noteR.status === 'fulfilled') {
      setNotes(noteR.value.items)
    }
    if (listR.status === 'fulfilled') {
      setLists(listR.value.items)
    }
    if (agendaR.status === 'fulfilled') {
      setAgenda(agendaR.value)
    }
    if (newsR.status === 'fulfilled') {
      setUnreadNews(newsR.value.items)
    }
    // Only surface an error when nothing at all could be loaded.
    if (settled.every((result) => result.status === 'rejected')) {
      const first = settled.find((result) => result.status === 'rejected')
      if (first && first.status === 'rejected') {
        setError(toUserMessage(first.reason))
      }
    }
    setLoading(false)
  }, [noteView])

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
    try {
      const data = await assistantApi.tasks.list({ list_id: listId, limit: 500 })
      setListItems(data.items)
    } catch (caught) {
      setError(toUserMessage(caught))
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

  async function addItem(title: string, kind: TaskKind): Promise<void> {
    const trimmed = title.trim()
    if (!trimmed || !selectedListId) {
      return
    }
    try {
      await assistantApi.tasks.create({ title: trimmed, kind, list_id: selectedListId })
      await fetchListItems(selectedListId)
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
      throw caught
    }
  }

  async function renameItem(id: string, title: string): Promise<void> {
    const trimmed = title.trim()
    if (!trimmed) {
      return
    }
    try {
      await assistantApi.tasks.update(id, { title: trimmed })
      await fetchListItems(selectedListId as string)
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    }
  }

  async function setItemKind(id: string, kind: TaskKind): Promise<void> {
    try {
      await assistantApi.tasks.update(id, { kind })
      await fetchListItems(selectedListId as string)
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    }
  }

  async function reorderItems(orderedIds: string[]): Promise<void> {
    if (!selectedListId) {
      return
    }
    try {
      await Promise.all(
        orderedIds.map((id, index) => assistantApi.tasks.update(id, { position: index })),
      )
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
          <TaskListEditor
            list={selectedList}
            items={listItems}
            onAdd={(title, kind) => addItem(title, kind)}
            onRename={(id, title) => renameItem(id, title)}
            onToggleDone={(task) => completeTask(task)}
            onSetKind={(id, kind) => setItemKind(id, kind)}
            onDelete={(task) =>
              setDeleteTarget({ kind: 'task', id: task.id, title: task.title })
            }
            onReorder={(orderedIds) => reorderItems(orderedIds)}
            onDeleteList={() =>
              setDeleteTarget({ kind: 'list', id: selectedList.id, title: selectedList.title })
            }
          />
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
      if (
        todayTasks.length === 0 &&
        overdue.length === 0 &&
        dayEvents.length === 0 &&
        unreadNews.length === 0
      ) {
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
          <section className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-xs font-semibold uppercase tracking-wide text-content-muted">
                {t('assistant.tabs.news')}
              </h2>
              <button
                type="button"
                onClick={() => setTab('news')}
                className="rounded px-1 text-[11px] text-accent-soft hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                {t('assistant.newsOpenAll')}
              </button>
            </div>
            {unreadNews.length > 0 ? (
              <ul className="space-y-1">
                {unreadNews.map((item) => (
                  <li key={item.id} className="flex items-start gap-2 text-sm">
                    <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-accent" aria-hidden="true" />
                    {item.url ? (
                      <a
                        href={item.url}
                        target="_blank"
                        rel="noreferrer noopener"
                        className="min-w-0 break-words text-content hover:text-accent-soft hover:underline"
                      >
                        {item.title}
                      </a>
                    ) : (
                      <span className="min-w-0 break-words text-content">{item.title}</span>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-content-muted">{t('assistant.newsEmpty')}</p>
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
      const dayEvents = selectedDay
        ? events.filter((event) => {
            const d = new Date(event.starts_at)
            return (
              !Number.isNaN(d.getTime()) &&
              d.getFullYear() === selectedDay.getFullYear() &&
              d.getMonth() === selectedDay.getMonth() &&
              d.getDate() === selectedDay.getDate()
            )
          })
        : []
      return (
        <div className="space-y-4">
          <MonthCalendar
            events={events}
            selectedDay={selectedDay}
            onSelectDay={(date) => {
              setSelectedDay(date)
              setEventDate(date)
            }}
          />
          {selectedDay ? (
            <DayView
              date={selectedDay}
              events={dayEvents}
              onNewEvent={() => setEventOpen(true)}
              onClose={() => setSelectedDay(null)}
            />
          ) : null}
        </div>
      )
    }
    if (tab === 'mail') {
      return renderSoon('assistant.mailTitle', 'assistant.mailSoon')
    }
    if (tab === 'news') {
      return <NewsPanel />
    }
    if (tab === 'chat') {
      return <p className="text-sm text-content-muted">{t('assistant.chatHint')}</p>
    }
    const refresh = (): void => void load()
    const togglePinned = (note: AssistantNote): void => {
      void assistantApi.notes.update(note.id, { pinned: !note.pinned }).then(refresh)
    }
    const toggleArchived = (note: AssistantNote): void => {
      void assistantApi.notes.update(note.id, { archived: !note.archived }).then(refresh)
    }
    const trashNote = (note: AssistantNote): void => {
      void assistantApi.notes.remove(note.id).then(refresh)
    }
    const restoreNote = (note: AssistantNote): void => {
      void assistantApi.notes.restore(note.id).then(refresh)
    }
    const toggleItem = (note: AssistantNote, itemId: string): void => {
      const checklist = (note.checklist ?? []).map((item) =>
        item.id === itemId ? { ...item, done: !item.done } : item,
      )
      void assistantApi.notes.update(note.id, { checklist }).then(refresh)
    }
    return (
      <div className="space-y-3">
        <div className="flex items-center gap-1.5">
          {(['active', 'archive', 'trash'] as const).map((view) => (
            <button
              key={view}
              type="button"
              onClick={() => setNoteView(view)}
              className={`rounded-lg border px-2.5 py-1 text-xs ${
                noteView === view
                  ? 'border-accent/50 bg-accent/[0.08] text-content'
                  : 'border-line text-content-muted'
              }`}
            >
              {t(
                view === 'active'
                  ? 'tasks.notesActive'
                  : view === 'archive'
                    ? 'tasks.notesArchive'
                    : 'tasks.notesTrash',
              )}
            </button>
          ))}
        </div>
        {notes.length > 0 ? (
          <ul className="space-y-2">
            {notes.map((note) => (
              <li
                key={note.id}
                className="rounded-xl border border-line bg-surface/60 px-3 py-2.5"
                style={note.color ? { backgroundColor: note.color } : undefined}
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      {note.pinned ? <span title="pin">📌</span> : null}
                      {note.title ? (
                        <p className="text-sm font-medium text-content">{note.title}</p>
                      ) : null}
                    </div>
                    {note.kind === 'checklist' ? (
                      <ul className="mt-1 space-y-0.5">
                        {(note.checklist ?? []).map((item) => (
                          <li key={item.id} className="flex items-start gap-1.5 text-sm text-content-muted">
                            <input
                              type="checkbox"
                              checked={item.done}
                              onChange={() => toggleItem(note, item.id)}
                              className="mt-1 h-3.5 w-3.5 accent-accent"
                            />
                            <span className={item.done ? 'line-through opacity-60' : ''}>
                              {item.text}
                            </span>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="mt-0.5 whitespace-pre-wrap break-words text-sm text-content-muted">
                        {note.body.length > 280 ? `${note.body.slice(0, 280)}…` : note.body}
                      </p>
                    )}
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
                  <div className="flex shrink-0 flex-col items-end gap-1">
                    {noteView === 'trash' ? (
                      <Button variant="ghost" size="sm" onClick={() => restoreNote(note)}>
                        {t('tasks.restore')}
                      </Button>
                    ) : (
                      <>
                        <div className="flex items-center gap-1">
                          <Button variant="ghost" size="sm" onClick={() => togglePinned(note)}>
                            {note.pinned ? t('tasks.unpin') : t('tasks.pin')}
                          </Button>
                          <Button variant="ghost" size="sm" onClick={() => toggleArchived(note)}>
                            {note.archived ? t('tasks.unarchive') : t('tasks.archive')}
                          </Button>
                        </div>
                        <Button variant="ghost" size="sm" onClick={() => trashNote(note)}>
                          {t('tasks.trash')}
                        </Button>
                      </>
                    )}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState compact title={t('tasks.emptyNotes')} />
        )}
      </div>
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
        {tab === 'today' ? (
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              setEventDate(null)
              setEventOpen(true)
            }}
          >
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

      <div className="relative min-h-0 flex-1">
        <div className="h-full overflow-y-auto">
          <div
            id={tabPanelId('assistant', tab)}
            role="tabpanel"
            aria-labelledby={tabButtonId('assistant', tab)}
            className="mx-auto w-full max-w-3xl space-y-4 px-3 py-5 pb-40 sm:px-6"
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

        <AssistantChat section={tab} expanded={tab === 'chat'} />
      </div>

      <TaskDialog
        open={taskDialog.open}
        task={taskDialog.task}
        onClose={() => setTaskDialog({ open: false, task: null })}
        onSaved={() => void load()}
      />
      <GoalDialog open={goalOpen} onClose={() => setGoalOpen(false)} onSaved={() => void load()} />
      <EventDialog
        open={eventOpen}
        initialDate={eventDate}
        onClose={() => {
          setEventOpen(false)
          setEventDate(null)
        }}
        onSaved={() => void load()}
      />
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
