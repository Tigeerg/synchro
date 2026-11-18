import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { assistantApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  AssistantNote,
  CalendarEvent,
  EventInput,
  Goal,
  GoalHorizon,
  GoalInput,
  GoalStatus,
  NoteInput,
  Task,
  TaskDueWindow,
  TaskInput,
  TaskPriority,
  TaskUpdateInput,
} from '../../api/types'
import { Button } from '../ui/Button'
import { controlClassName } from '../ui/Input'
import { Modal } from '../ui/Modal'

function toLocalInput(iso: string | null): string {
  if (!iso) {
    return ''
  }
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) {
    return ''
  }
  const pad = (value: number): string => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`
}

function fromLocalInput(value: string): string | null {
  if (!value) {
    return null
  }
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date.toISOString()
}

function Field({ label, children }: { label: string; children: JSX.Element }): JSX.Element {
  return (
    <label className="block space-y-1.5">
      <span className="block text-sm font-medium text-content">{label}</span>
      {children}
    </label>
  )
}

function ErrorNotice({ error }: { error: string | null }): JSX.Element | null {
  if (!error) {
    return null
  }
  return (
    <p role="alert" className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200">
      {error}
    </p>
  )
}

/** Create/edit a personal task. */
export function TaskDialog({
  open,
  task,
  onClose,
  onSaved,
}: {
  open: boolean
  task: Task | null
  onClose: () => void
  onSaved: () => void
}): JSX.Element {
  const { t } = useTranslation()
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [priority, setPriority] = useState<TaskPriority>('medium')
  const [dueWindow, setDueWindow] = useState<TaskDueWindow | ''>('')
  const [dueAt, setDueAt] = useState('')
  const [category, setCategory] = useState('')
  const [labels, setLabels] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!open) {
      return
    }
    setTitle(task?.title ?? '')
    setDescription(task?.description ?? '')
    setPriority(task?.priority ?? 'medium')
    setDueWindow(task?.due_window ?? '')
    setDueAt(toLocalInput(task?.due_at ?? null))
    setCategory(task?.category ?? '')
    setLabels((task?.labels ?? []).join(', '))
    setError(null)
    setSaving(false)
  }, [open, task])

  async function handleSave(): Promise<void> {
    if (!title.trim()) {
      setError(t('tasks.titleRequired'))
      return
    }
    setSaving(true)
    setError(null)
    const body: TaskInput = {
      title: title.trim(),
      description: description.trim() || null,
      priority,
      due_window: dueWindow || null,
      due_at: fromLocalInput(dueAt),
      category: category.trim() || null,
      labels: labels
        .split(',')
        .map((label) => label.trim())
        .filter(Boolean),
    }
    try {
      if (task) {
        await assistantApi.tasks.update(task.id, body as TaskUpdateInput)
      } else {
        await assistantApi.tasks.create(body)
      }
      onSaved()
      onClose()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={task ? t('tasks.editTask') : t('tasks.newTask')}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button variant="primary" loading={saving} onClick={() => void handleSave()}>
            {t('common.save')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <ErrorNotice error={error} />
        <Field label={t('tasks.fieldTitle')}>
          <input
            className={controlClassName}
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            maxLength={200}
            autoFocus
          />
        </Field>
        <Field label={t('tasks.fieldDescription')}>
          <textarea
            className={`${controlClassName} min-h-[72px]`}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label={t('tasks.fieldPriority')}>
            <select
              className={controlClassName}
              value={priority}
              onChange={(event) => setPriority(event.target.value as TaskPriority)}
            >
              <option value="low">{t('tasks.priority.low')}</option>
              <option value="medium">{t('tasks.priority.medium')}</option>
              <option value="high">{t('tasks.priority.high')}</option>
            </select>
          </Field>
          <Field label={t('tasks.fieldDueWindow')}>
            <select
              className={controlClassName}
              value={dueWindow}
              onChange={(event) => setDueWindow(event.target.value as TaskDueWindow | '')}
            >
              <option value="">{t('tasks.dueWindow.none')}</option>
              <option value="week">{t('tasks.dueWindow.week')}</option>
              <option value="month">{t('tasks.dueWindow.month')}</option>
              <option value="quarter">{t('tasks.dueWindow.quarter')}</option>
            </select>
          </Field>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Field label={t('tasks.fieldDueAt')}>
            <input
              type="datetime-local"
              className={controlClassName}
              value={dueAt}
              onChange={(event) => setDueAt(event.target.value)}
            />
          </Field>
          <Field label={t('tasks.fieldCategory')}>
            <input
              className={controlClassName}
              value={category}
              onChange={(event) => setCategory(event.target.value)}
              maxLength={64}
            />
          </Field>
          <Field label={t('tasks.fieldLabels')}>
            <input
              className={controlClassName}
              value={labels}
              onChange={(event) => setLabels(event.target.value)}
              placeholder={t('tasks.labelsPlaceholder')}
            />
          </Field>
        </div>
      </div>
    </Modal>
  )
}

/** Create a plan/goal. */
export function GoalDialog({
  open,
  onClose,
  onSaved,
}: {
  open: boolean
  onClose: () => void
  onSaved: () => void
}): JSX.Element {
  const { t } = useTranslation()
  const [title, setTitle] = useState('')
  const [horizon, setHorizon] = useState<GoalHorizon>('month')
  const [status, setStatus] = useState<GoalStatus>('active')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (open) {
      setTitle('')
      setHorizon('month')
      setStatus('active')
      setError(null)
      setSaving(false)
    }
  }, [open])

  async function handleSave(): Promise<void> {
    if (!title.trim()) {
      setError(t('tasks.titleRequired'))
      return
    }
    setSaving(true)
    setError(null)
    try {
      const body: GoalInput = { title: title.trim(), horizon, status }
      await assistantApi.goals.create(body)
      onSaved()
      onClose()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={t('tasks.newGoal')}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button variant="primary" loading={saving} onClick={() => void handleSave()}>
            {t('common.save')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <ErrorNotice error={error} />
        <Field label={t('tasks.fieldTitle')}>
          <input
            className={controlClassName}
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            maxLength={200}
            autoFocus
          />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label={t('tasks.fieldHorizon')}>
            <select
              className={controlClassName}
              value={horizon}
              onChange={(event) => setHorizon(event.target.value as GoalHorizon)}
            >
              <option value="week">{t('tasks.horizon.week')}</option>
              <option value="month">{t('tasks.horizon.month')}</option>
              <option value="quarter">{t('tasks.horizon.quarter')}</option>
              <option value="year">{t('tasks.horizon.year')}</option>
            </select>
          </Field>
          <Field label={t('tasks.fieldStatus')}>
            <select
              className={controlClassName}
              value={status}
              onChange={(event) => setStatus(event.target.value as GoalStatus)}
            >
              <option value="active">{t('tasks.goalStatus.active')}</option>
              <option value="paused">{t('tasks.goalStatus.paused')}</option>
              <option value="done">{t('tasks.goalStatus.done')}</option>
            </select>
          </Field>
        </div>
      </div>
    </Modal>
  )
}

/** Create a calendar event. */
export function EventDialog({
  open,
  initialDate = null,
  onClose,
  onSaved,
}: {
  open: boolean
  initialDate?: Date | null
  onClose: () => void
  onSaved: () => void
}): JSX.Element {
  const { t } = useTranslation()
  const [title, setTitle] = useState('')
  const [startsAt, setStartsAt] = useState('')
  const [location, setLocation] = useState('')
  const [note, setNote] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (open) {
      setTitle('')
      setStartsAt(toLocalInput((initialDate ?? new Date()).toISOString()))
      setLocation('')
      setNote('')
      setError(null)
      setSaving(false)
    }
  }, [open])

  async function handleSave(): Promise<void> {
    const start = fromLocalInput(startsAt)
    if (!title.trim() || !start) {
      setError(t('tasks.eventFieldsRequired'))
      return
    }
    setSaving(true)
    setError(null)
    try {
      const body: EventInput = {
        title: title.trim(),
        starts_at: start,
        location: location.trim() || null,
        note: note.trim() || null,
      }
      await assistantApi.events.create(body)
      onSaved()
      onClose()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={t('tasks.newEvent')}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button variant="primary" loading={saving} onClick={() => void handleSave()}>
            {t('common.save')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <ErrorNotice error={error} />
        <Field label={t('tasks.fieldTitle')}>
          <input
            className={controlClassName}
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            maxLength={200}
            autoFocus
          />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label={t('tasks.fieldStartsAt')}>
            <input
              type="datetime-local"
              className={controlClassName}
              value={startsAt}
              onChange={(event) => setStartsAt(event.target.value)}
            />
          </Field>
          <Field label={t('tasks.fieldLocation')}>
            <input
              className={controlClassName}
              value={location}
              onChange={(event) => setLocation(event.target.value)}
              maxLength={300}
            />
          </Field>
        </div>
        <Field label={t('tasks.fieldNote')}>
          <textarea
            className={`${controlClassName} min-h-[64px]`}
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
        </Field>
      </div>
    </Modal>
  )
}

/** Create a note. */
export function NoteDialog({
  open,
  onClose,
  onSaved,
}: {
  open: boolean
  onClose: () => void
  onSaved: () => void
}): JSX.Element {
  const { t } = useTranslation()
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [tags, setTags] = useState('')
  const [kind, setKind] = useState<'text' | 'checklist'>('text')
  const [color, setColor] = useState<string | null>(null)
  const [checklistText, setChecklistText] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (open) {
      setTitle('')
      setBody('')
      setTags('')
      setKind('text')
      setColor(null)
      setChecklistText('')
      setError(null)
      setSaving(false)
    }
  }, [open])

  async function handleSave(): Promise<void> {
    const checklist = checklistText
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean)
      .map((text, index) => ({ id: `item-${index}`, text, done: false }))
    if (kind === 'checklist' && checklist.length === 0) {
      setError(t('tasks.noteChecklistRequired'))
      return
    }
    if (kind === 'text' && !body.trim()) {
      setError(t('tasks.noteBodyRequired'))
      return
    }
    setSaving(true)
    setError(null)
    try {
      const input: NoteInput = {
        title: title.trim() || null,
        body: kind === 'checklist' ? '' : body.trim(),
        tags: tags
          .split(',')
          .map((tag) => tag.trim())
          .filter(Boolean),
        kind,
        color,
        checklist: kind === 'checklist' ? checklist : null,
      }
      await assistantApi.notes.create(input)
      onSaved()
      onClose()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={t('tasks.newNote')}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button variant="primary" loading={saving} onClick={() => void handleSave()}>
            {t('common.save')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <ErrorNotice error={error} />
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setKind('text')}
            className={`rounded-lg border px-2.5 py-1 text-xs ${kind === 'text' ? 'border-accent/50 bg-accent/[0.08] text-content' : 'border-line text-content-muted'}`}
          >
            {t('tasks.noteKindText')}
          </button>
          <button
            type="button"
            onClick={() => setKind('checklist')}
            className={`rounded-lg border px-2.5 py-1 text-xs ${kind === 'checklist' ? 'border-accent/50 bg-accent/[0.08] text-content' : 'border-line text-content-muted'}`}
          >
            {t('tasks.noteKindChecklist')}
          </button>
          <div className="ml-auto flex items-center gap-1">
            {['#fff8b8', '#d7f5d3', '#d3ecf5', '#f5d3e8', '#e8d3f5', '#f5ddd3'].map((value) => (
              <button
                key={value}
                type="button"
                onClick={() => setColor(color === value ? null : value)}
                aria-label={value}
                className={`h-5 w-5 rounded-full border ${color === value ? 'border-accent' : 'border-line'}`}
                style={{ backgroundColor: value }}
              />
            ))}
          </div>
        </div>
        <Field label={t('tasks.fieldTitle')}>
          <input
            className={controlClassName}
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            maxLength={200}
          />
        </Field>
        {kind === 'checklist' ? (
          <Field label={t('tasks.noteChecklistItems')}>
            <textarea
              className={`${controlClassName} min-h-[120px]`}
              value={checklistText}
              onChange={(event) => setChecklistText(event.target.value)}
              placeholder={t('tasks.noteChecklistHint')}
              autoFocus
            />
          </Field>
        ) : (
          <Field label={t('tasks.fieldBody')}>
            <textarea
              className={`${controlClassName} min-h-[120px]`}
              value={body}
              onChange={(event) => setBody(event.target.value)}
              autoFocus
            />
          </Field>
        )}
        <Field label={t('tasks.fieldTags')}>
          <input
            className={controlClassName}
            value={tags}
            onChange={(event) => setTags(event.target.value)}
            placeholder={t('tasks.tagsPlaceholder')}
          />
        </Field>
      </div>
    </Modal>
  )
}

/** Exported for tests/type-checking of the dialogs' public API. */
export type AssistantDialogEntity = Task | Goal | CalendarEvent | AssistantNote
