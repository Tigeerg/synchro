// @vitest-environment jsdom
import { fireEvent, render, waitFor } from '@testing-library/react'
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
        onCompress={async () => null}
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
        onCompress={async () => null}
      />,
    )

    expect(getByText('Conversation role')).toBeDefined()
    expect(getByText('Pinned and archived')).toBeDefined()
  })
})

describe('ChatSettingsModal session compression', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  function renderCompress(overrides: { streaming?: boolean; flowMode?: boolean; onCompress?: () => Promise<Conversation | null> } = {}) {
    const {
      streaming = false,
      flowMode = false,
      onCompress = async () => null,
    } = overrides
    return render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard' })}
        models={[model]}
        modelsLoading={false}
        provider={null}
        providerProfiles={[]}
        preset={null}
        projectAgents={[]}
        catalogAgents={[]}
        streaming={streaming}
        usage={null}
        autoScroll
        flowMode={flowMode}
        onAutoScroll={() => {}}
        onPatch={async () => true}
        onSaveSummary={async () => true}
        onCompress={onCompress}
      />,
    )
  }

  it('renders the compress button for a regular chat', () => {
    const { getByRole } = renderCompress()
    expect(getByRole('button', { name: i18n.t('chat.compress') })).toBeDefined()
  })

  it('hides the compress control in flow mode', () => {
    const { queryByRole } = renderCompress({ flowMode: true })
    expect(queryByRole('button', { name: i18n.t('chat.compress') })).toBeNull()
  })

  it('disables compression while streaming', () => {
    const { getByRole } = renderCompress({ streaming: true })
    expect(
      (getByRole('button', { name: i18n.t('chat.compress') }) as HTMLButtonElement).disabled,
    ).toBe(true)
  })

  it('calls compress and reports success when the summary was produced', async () => {
    const onCompress = vi.fn(async (): Promise<Conversation | null> => ({
      ...conversation({ mode: 'standard' }),
      summary: 'Compressed context.',
    }))
    const view = renderCompress({ onCompress })
    fireEvent.click(view.getByRole('button', { name: i18n.t('chat.compress') }))
    await waitFor(() => expect(onCompress).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(view.getByText(i18n.t('chat.compressDone'))).toBeDefined())
  })

  it('reports compressEmpty when the result has no summary', async () => {
    const onCompress = vi.fn(async (): Promise<Conversation | null> => ({
      ...conversation({ mode: 'standard' }),
      summary: null,
    }))
    const view = renderCompress({ onCompress })
    fireEvent.click(view.getByRole('button', { name: i18n.t('chat.compress') }))
    await waitFor(() => expect(onCompress).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(view.getByText(i18n.t('chat.compressEmpty'))).toBeDefined())
  })

  it('reports a user-readable error when compression fails', async () => {
    const onCompress = vi.fn(async (): Promise<Conversation | null> => null)
    const view = renderCompress({ onCompress })
    fireEvent.click(view.getByRole('button', { name: i18n.t('chat.compress') }))
    await waitFor(() => expect(onCompress).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(view.getByText(i18n.t('chat.compressError'))).toBeDefined())
  })
})