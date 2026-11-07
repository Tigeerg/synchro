// @vitest-environment jsdom
import { render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Conversation, Model } from '../../api/types'
import i18n from '../../i18n'
import { ChatSettingsModal } from './ChatSettingsModal'

vi.mock('../../workspace/WorkspaceContext', () => ({
  useWorkspace: () => ({ projects: [] }),
}))

function conversation(overrides: Partial<Conversation> = {}): Conversation {
  return {
    id: 'c-1',
    title: 'Chat',
    mode: 'flow',
    model: 'gpt-oss-20b',
    system_prompt: null,
    summary: null,
    pinned: false,
    archived: false,
    tags: [],
    message_count: 2,
    project_id: null,
    agent_key: null,
    preset_key: null,
    project_name: null,
    provider_profile_id: null,
    created_at: '',
    updated_at: '',
    ...overrides,
  }
}

const model: Model = {
  id: 'gpt-oss-20b',
  name: 'gpt-oss-20b',
  provider: 'mock',
}

describe('ChatSettingsModal flow mode', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('hides role, pin and archive blocks in flow mode but keeps model select and autoscroll', () => {
    const { queryByText, queryByRole, getAllByText } = render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ preset_key: 'preset-1' })}
        models={[model]}
        modelsLoading={false}
        provider={null}
        providerProfiles={[]}
        preset={null}
        projectAgents={[]}
        catalogAgents={[]}
        streaming={false}
        usage={null}
        autoScroll
        flowMode
        onAutoScroll={() => {}}
        onPatch={async () => true}
        onSaveSummary={async () => true}
      />,
    )

    // Role block hidden even though the conversation has a preset that would
    // normally render it.
    expect(queryByText('Conversation role')).toBeNull()
    // Pin and archive block hidden.
    expect(queryByText('Pinned and archived')).toBeNull()
    // Model picker stays visible.
    expect(getAllByText('Model').length).toBeGreaterThan(0)
    // Autoscroll switch stays visible.
    expect(queryByRole('switch')).not.toBeNull()
  })

  it('shows the role and pin blocks in regular chat mode', () => {
    const { getByText } = render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard', preset_key: 'preset-1' })}
        models={[model]}
        modelsLoading={false}
        provider={null}
        providerProfiles={[]}
        preset={null}
        projectAgents={[]}
        catalogAgents={[]}
        streaming={false}
        usage={null}
        autoScroll
        onAutoScroll={() => {}}
        onPatch={async () => true}
        onSaveSummary={async () => true}
      />,
    )

    expect(getByText('Conversation role')).toBeDefined()
    expect(getByText('Pinned and archived')).toBeDefined()
  })
})