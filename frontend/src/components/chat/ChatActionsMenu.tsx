import { useTranslation } from 'react-i18next'
import type { Conversation } from '../../api/types'
import { Menu, MenuItem } from '../ui/Menu'
import { FolderIcon, MoreIcon, TrashIcon } from '../ui/Icons'

interface ChatActionsMenuProps {
  conversation: Conversation
  onOpenProject: () => void
  onRequestDelete: () => void
}

export function ChatActionsMenu({
  conversation,
  onOpenProject,
  onRequestDelete,
}: ChatActionsMenuProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <Menu label={t('chat.chatActions')} trigger={<MoreIcon />} align="right">
      {(close) => (
        <>
          {conversation.mode !== 'flow' ? (
            <MenuItem
              icon={<FolderIcon />}
              onClick={() => {
                close()
                onOpenProject()
              }}
            >
              {t('chat.projectAction')}
            </MenuItem>
          ) : null}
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
  )
}
