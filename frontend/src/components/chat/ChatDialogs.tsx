import { useTranslation } from 'react-i18next'
import type { Conversation } from '../../api/types'
import type { ConversationActions } from '../../hooks/useConversationActions'
import type { FlowActions } from '../../hooks/useFlowActions'
import { FlowNotesPanel } from '../flow/FlowNotesPanel'
import { PromoteToProjectDialog } from '../flow/PromoteToProjectDialog'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { TagPicker } from './TagPicker'

interface ChatDialogsProps {
  conversation: Conversation
  isFlow: boolean
  actions: ConversationActions
  flow: FlowActions
  tagsOpen: boolean
  onCloseTags: () => void
}

export function ChatDialogs({
  conversation,
  isFlow,
  actions,
  flow,
  tagsOpen,
  onCloseTags,
}: ChatDialogsProps): JSX.Element {
  const { t } = useTranslation()

  if (isFlow) {
    return (
      <>
        <FlowNotesPanel
          open={flow.notesOpen}
          conversationId={conversation.id}
          onClose={flow.closeNotes}
        />
        <PromoteToProjectDialog
          open={flow.promoteOpen}
          conversationId={conversation.id}
          onClose={flow.closePromote}
        />
        <ConfirmDialog
          open={flow.resetOpen}
          title={t('flow.resetTitle')}
          description={t('flow.resetDescription')}
          confirmLabel={t('flow.resetConfirm')}
          loading={flow.resetting}
          onConfirm={() => void flow.confirmReset()}
          onClose={flow.closeReset}
        />
      </>
    )
  }

  return (
    <>
      <TagPicker
        open={tagsOpen}
        conversation={conversation}
        onClose={onCloseTags}
        onUpdated={actions.handleTagUpdated}
      />
      <ConfirmDialog
        open={actions.deleteOpen}
        title={t('chat.deleteTitle')}
        description={t('chat.deleteDescription', {
          title: conversation.title || t('common.untitled'),
        })}
        confirmLabel={t('chat.deleteConfirm')}
        loading={actions.deleting}
        onConfirm={() => void actions.confirmDelete()}
        onClose={actions.closeDelete}
      />
    </>
  )
}
