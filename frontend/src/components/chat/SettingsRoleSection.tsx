import { useTranslation } from 'react-i18next'
import type {
  Agent,
  Conversation,
  Preset,
  UpdateConversationRequest,
} from '../../api/types'
import { ChatProjectBadges } from './ChatProjectBadges'
import { SettingsSection } from './SettingsSection'
import { useWorkspace } from '../../workspace/WorkspaceContext'

interface SettingsRoleSectionProps {
  conversation: Conversation
  preset: Preset | null
  projectAgents: Agent[]
  catalogAgents: Agent[]
  streaming: boolean
  onPatch: (patch: UpdateConversationRequest) => Promise<boolean>
}

/**
 * The "role" part of chat settings: a project chat shows its project and role,
 * a thematic chat shows its preset role; a bare chat renders nothing.
 */
export function SettingsRoleSection({
  conversation,
  preset: _preset,
  projectAgents,
  catalogAgents,
  streaming,
  onPatch,
}: SettingsRoleSectionProps): JSX.Element | null {
  const { t } = useTranslation()
  const { projects } = useWorkspace()
  const projectColor = conversation.project_id
    ? (projects.find((item) => item.id === conversation.project_id)?.color ?? null)
    : null

  if (conversation.project_id) {
    return (
      <SettingsSection title={t('chat.projectRoleLabel')}>
        {conversation.project_name ? (
          <ChatProjectBadges
            projectId={conversation.project_id}
            projectName={conversation.project_name}
            agentKey={conversation.agent_key}
            agents={projectAgents}
            catalogAgents={catalogAgents}
            color={projectColor}
            disabled={streaming}
            onAgentChange={(agentKey) => void onPatch({ agent_key: agentKey })}
          />
        ) : (
          <p className="text-sm text-content-muted">{t('chat.projectNone')}</p>
        )}
      </SettingsSection>
    )
  }

  return null
}