import { useTranslation } from 'react-i18next'
import type { Conversation, UpdateConversationRequest } from '../../api/types'
import { Menu, MenuItem } from '../ui/Menu'
import { ArchiveIcon, MoreIcon, PinIcon, TagIcon, TrashIcon } from '../ui/Icons'

interface ChatActionsMenuProps {
  conversation: Conversation
  onPatch: (patch: UpdateConversationRequest) => Promise<boolean>
  onOpenTags: () => void
  onRequestDelete: () => void
}

export function ChatActionsMenu({
  conversation,
  onPatch,
  onOpenTags,
  onRequestDelete,
}: ChatActionsMenuProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <div className="sm:hidden">
      <Menu label={t('chat.chatActions')} trigger={<MoreIcon />} align="right">
        {(close) => (
          <>
            <MenuItem
              icon={<PinIcon />}
              onClick={() => {
                close()
                void onPatch({ pinned: !conversation.pinned })
              }}
            >
              {conversation.pinned ? t('chat.unpin') : t('chat.pin')}
            </MenuItem>
            <MenuItem
              icon={<ArchiveIcon />}
              onClick={() => {
                close()
                void onPatch({ archived: !conversation.archived })
              }}
            >
              {conversation.archived ? t('chat.unarchive') : t('chat.archive')}
            </MenuItem>
            <MenuItem
              icon={<TagIcon />}
              onClick={() => {
                close()
                onOpenTags()
              }}
            >
              {t('chat.tags')}
            </MenuItem>
            <MenuItem
              icon={<TrashIcon />}
              danger
              onClick={() => {
                close()
                onRequestDelete()
              }}
            >
              {t('chat.deleteChat')}
            </MenuItem>
          </>
        )}
      </Menu>
    </div>
  )
}
