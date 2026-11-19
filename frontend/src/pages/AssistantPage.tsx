import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type {
  AgendaToday,
  AssistantNote,
  AssistantTaskList,
  CalendarEvent,
  NewsItem,
  Task,
  TaskStatus,
} from '../api/types'
import { assistantApi, newsApi } from '../api/endpoints'
import { toUserMessage } from '../api/errors'
import { useShell } from '../components/layout/ShellContext'
import { AssistantChat } from '../components/assistant/AssistantChat'
import { DayView } from '../components/assistant/DayView'
import { MonthCalendar } from '../components/assistant/MonthCalendar'
import { NewsPanel } from '../components/assistant/NewsPanel'
import { TaskBoard } from '../components/assistant/TaskBoard'
import { noteCardClass } from '../lib/noteColors'
import { Tabs, tabButtonId, tabPanelId } from '../components/ui/Tabs'
import { EventDialog, NoteDialog, TaskDialog } from '../components/tasks/AssistantDialogs'
import { Button } from '../components/ui/Button'
import { ConfirmDialog } from '../components/ui/ConfirmDialog'
import { EmptyState } from '../components/ui/EmptyState'
import { AlertIcon, MenuIcon, PlusIcon, RefreshIcon } from '../components/ui/Icons'
import { Spinner } from '../components/ui/Spinner'

type Tab = 'today' | 'tasks' | 'calendar' | 'mail' | 'news' | 'notes' | 'chat'
type DeleteTarget = { kind: 'task' | 'note'; id: string; title: string }

const TABS: Tab[] = ['today', 'tasks', 'calendar', 'mail', 'news', 'notes', 'chat']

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
  const [events, setEvents] = useState<CalendarEvent[]>([])
  const [notes, setNotes] = useState<AssistantNote[]>([])
  const [noteView, setNoteView] = useState<'active' | 'archive' | 'trash'>('active')
  const [lists, setLists] = useState<AssistantTaskList[]>([])
  const [selectedListId, setSelectedListId] = useState<string | null>(null)
  const [agenda, setAgenda] = useState<AgendaToday | null>(null)
  const [unreadNews, setUnreadNews] = useState<NewsItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [taskDialog, setTaskDialog] = useState<{ open: boolean; task: Task | null }>({
    open: false,
    task: null,
  })
  const [eventOpen, setEventOpen] = useState(false)
  const [eventDate, setEventDate] = useState<Date | null>(null)
  const [selectedDay, setSelectedDay] = useState<Date | null>(null)
  const [noteDialog, setNoteDialog] = useState<{ open: boolean; note: AssistantNote | null }>({
    open: false,
    note: null,
  })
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
    const [taskR, eventR, noteR, listR, agendaR, newsR] = await Promise.allSettled([
      assistantApi.tasks.list({ limit: 500 }),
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
    const settled = [taskR, eventR, noteR, listR, agendaR]
    if (taskR.status === 'fulfilled') {
      setTasks(taskR.value.items)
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

  const openTasks = tasks
    .filter((task) => task.status !== 'done')
    .sort((a, b) => (a.due_at ?? '9999').localeCompare(b.due_at ?? '9999'))

  async function completeTask(task: Task): Promise<void> {
    await assistantApi.tasks.complete(task.id)
    await load()
  }

  async function moveTask(task: Task, status: TaskStatus): Promise<void> {
    try {
      await assistantApi.tasks.update(task.id, { status })
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    }
  }

  async function quickAddTask(title: string, status: TaskStatus): Promise<void> {
    try {
      const created = await assistantApi.tasks.create({ title, list_id: selectedListId })
      if (status !== 'open') {
        await assistantApi.tasks.update(created.id, { status })
      }
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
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
      } else {
        await assistantApi.notes.remove(deleteTarget.id)
      }
      setDeleteTarget(null)
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setDeleting(false)
    }
  }

  function handlePrimaryAction(): void {
    if (tab === 'calendar') {
      setEventOpen(true)
    } else if (tab === 'notes') {
      setNoteDialog({ open: true, note: null })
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
      return (
        <TaskBoard
          tasks={tasks}
          lists={lists}
          selectedListId={selectedListId}
          onSelectList={setSelectedListId}
          onMove={moveTask}
          onEdit={(task) => setTaskDialog({ open: true, task })}
          onDelete={(task) => setDeleteTarget({ kind: 'task', id: task.id, title: task.title })}
          onQuickAdd={quickAddTask}
          onOpenTaskDialog={() => setTaskDialog({ open: true, task: null })}
        />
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
      return (
        <div className="rounded-2xl border border-line bg-surface/50 px-4 py-6 text-center">
          <p className="text-sm font-medium text-content">{t('assistant.mailTitle')}</p>
          <p className="mx-auto mt-1 max-w-md text-sm text-content-muted">{t('assistant.mailSoon')}</p>
        </div>
      )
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
            {notes.map((note) => {
              const cardColor = noteCardClass(note.color)
              return (
                <li
                  key={note.id}
                  className={
                    cardColor
                      ? `rounded-xl border px-3 py-2.5 ${cardColor}`
                      : 'rounded-xl border border-line bg-surface/60 px-3 py-2.5'
                  }
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        {note.pinned ? (
                          <span aria-label={t('tasks.pinned')} title={t('tasks.pinned')}>
                            📌
                          </span>
                        ) : null}
                        {note.title ? (
                          <button
                            type="button"
                            onClick={() => setNoteDialog({ open: true, note })}
                            className="min-w-0 truncate text-left text-sm font-medium text-content hover:text-accent-soft"
                          >
                            {note.title}
                          </button>
                        ) : null}
                      </div>
                      {note.kind === 'checklist' ? (
                        <ul className="mt-1 space-y-0.5">
                          {(note.checklist ?? []).map((item) => (
                            <li key={item.id} className="flex items-start gap-1.5 text-sm text-content">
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
                              className="rounded-full bg-elevated/[0.12] px-2 py-0.5 text-[10px] text-content-muted"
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
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => setNoteDialog({ open: true, note })}
                          >
                            {t('tasks.edit')}
                          </Button>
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
              )
            })}
          </ul>
        ) : (
          <EmptyState compact title={t('tasks.emptyNotes')} />
        )}
      </div>
    )
  }

  const showPrimary = tab !== 'mail' && tab !== 'news' && tab !== 'chat'
  const primaryLabel =
    tab === 'calendar'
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
            className={`mx-auto w-full space-y-4 px-3 py-5 pb-40 sm:px-6 ${tab === 'tasks' ? 'max-w-6xl' : 'max-w-3xl'}`}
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
      <EventDialog
        open={eventOpen}
        initialDate={eventDate}
        onClose={() => {
          setEventOpen(false)
          setEventDate(null)
        }}
        onSaved={() => void load()}
      />
      <NoteDialog
        open={noteDialog.open}
        note={noteDialog.note}
        onClose={() => setNoteDialog({ open: false, note: null })}
        onSaved={() => void load()}
      />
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