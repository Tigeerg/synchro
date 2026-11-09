import { useTranslation } from 'react-i18next'
import type { Conversation } from '../../api/types'
import { Menu, MenuItem } from '../ui/Menu'
import { DownloadIcon, FolderIcon, MoreIcon, TrashIcon } from '../ui/Icons'

interface ChatActionsMenuProps {
  conversation: Conversation
  onOpenProject: () => void
  onExport: () => void
  onRequestDelete: () => void
}

export function ChatActionsMenu({
  conversation,
  onOpenProject,
  onExport,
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
            icon={<DownloadIcon />}
            onClick={() => {
              close()
              onExport()
            }}
          >
            {t('chat.exportAction')}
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
  )
}
