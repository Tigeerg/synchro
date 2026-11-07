import { useTranslation } from 'react-i18next'
import { useFlowNotes } from '../../hooks/useFlowNotes'
import { AlertIcon, BookIcon, RefreshIcon, TrashIcon } from '../ui/Icons'
import { Button } from '../ui/Button'
import { EmptyState } from '../ui/EmptyState'
import { Modal } from '../ui/Modal'
import { Spinner } from '../ui/Spinner'

interface FlowNotesPanelProps {
  open: boolean
  conversationId: string
  onClose: () => void
}

export function FlowNotesPanel({
  open,
  conversationId,
  onClose,
}: FlowNotesPanelProps): JSX.Element {
  const { t } = useTranslation()
  const notes = useFlowNotes(conversationId, open)

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={t('flow.notesTitle')}
      description={t('flow.notesDescription')}
      size="md"
      footer={
        <Button variant="ghost" onClick={onClose}>
          {t('common.close')}
        </Button>
      }
    >
      <div className="space-y-3" aria-live="polite">
        {notes.loading ? (
          <div className="flex items-center justify-center gap-2 py-8 text-sm text-content-muted">
            <Spinner size="sm" />
            {t('flow.notesLoading')}
          </div>
        ) : null}

        {notes.error ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
          >
            <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
            <div className="min-w-0 flex-1">
              <p>{notes.error}</p>
              <button
                type="button"
                onClick={() => void notes.refresh()}
                className="mt-1 inline-flex items-center gap-1 font-medium underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <RefreshIcon className="h-3.5 w-3.5" />
                {t('common.retry')}
              </button>
            </div>
          </div>
        ) : null}

        {!notes.loading && !notes.error && notes.items.length === 0 ? (
          <EmptyState
            compact
            icon={<BookIcon className="h-5 w-5" />}
            title={t('flow.notesEmptyTitle')}
            description={t('flow.notesEmpty')}
          />
        ) : null}

        {notes.items.length > 0 ? (
          <ul className="space-y-2">
            {notes.items.map((note) => (
              <li
                key={note.id}
                className="flex items-start gap-2 rounded-xl border border-line bg-elevated/[0.05] px-3 py-2.5"
              >
                <p className="min-w-0 flex-1 whitespace-pre-wrap break-words text-sm leading-6 text-content">
                  {note.content}
                </p>
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={() => void notes.remove(note.id)}
                  loading={notes.removingId === note.id}
                  disabled={notes.removingId !== null}
                  aria-label={t('flow.noteDeleteAria')}
                  title={t('flow.noteDelete')}
                  className="h-7 w-7 shrink-0 text-content-muted hover:bg-red-500/10 hover:text-red-300"
                >
                  {notes.removingId === note.id ? null : <TrashIcon className="h-3.5 w-3.5" />}
                </Button>
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    </Modal>
  )
}
