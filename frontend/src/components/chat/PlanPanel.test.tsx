// @vitest-environment jsdom
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { beforeAll, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { Conversation, PlanStep, UpdateConversationRequest } from '../../api/types'
import { usePlanApproval, PLAN_APPROVED_MESSAGE } from '../../hooks/usePlanApproval'
import { PlanPanel } from './PlanPanel'

beforeAll(async () => {
  await i18n.changeLanguage('en')
})

const steps: PlanStep[] = [
  { text: 'Collect data', status: 'done' },
  { text: 'Build a chart', status: 'in_progress' },
  { text: 'Summarize table', status: 'pending' },
]

function conversation(overrides: Partial<Conversation> = {}): Conversation {
  return {
    id: 'c-1',
    title: 'Chat',
    mode: 'standard',
    model: 'test-model',
    system_prompt: null,
    summary: null,
    pinned: false,
    archived: false,
    tags: [],
    message_count: 0,
    project_id: null,
    agent_key: null,
    preset_key: null,
    project_name: null,
    provider_profile_id: null,
    style: null,
    image_model: null,
    research_mode: false,
    plan_mode: true,
    critic_mode: false,
    created_at: '',
    updated_at: '',
    ...overrides,
  }
}

function ApprovalHarness({
  conv = conversation(),
  patchConversation,
  sendMessage,
}: {
  conv?: Conversation
  patchConversation: (patch: UpdateConversationRequest) => Promise<boolean>
  sendMessage: (content: string) => void
}) {
  const { approving, approve } = usePlanApproval({
    conversation: conv,
    patchConversation,
    sendMessage,
  })
  return (
    <PlanPanel
      steps={steps}
      planMode={!!conv.plan_mode}
      approving={approving}
      onApprovePlan={approve}
    />
  )
}

describe('PlanPanel', () => {
  it('renders nothing without steps', () => {
    const { container } = render(<PlanPanel steps={[]} />)
    expect(container.textContent).toBe('')
  })

  it('shows title and progress', () => {
    render(<PlanPanel steps={steps} />)
    expect(screen.getByText('Plan of steps')).toBeTruthy()
    expect(screen.getByText('1 of 3')).toBeTruthy()
  })

  it('lists every step with its text', () => {
    render(<PlanPanel steps={steps} />)
    expect(screen.getByText('Collect data')).toBeTruthy()
    expect(screen.getByText('Build a chart')).toBeTruthy()
    expect(screen.getByText('Summarize table')).toBeTruthy()
  })

  it('collapses on click', () => {
    render(<PlanPanel steps={steps} />)
    expect(screen.getByText('Collect data')).toBeTruthy()
    fireEvent.click(screen.getByRole('button'))
    expect(screen.queryByText('Collect data')).toBeNull()
  })

  it('shows the approve action only in plan mode with steps', () => {
    const view = render(<PlanPanel steps={steps} planMode={false} onApprovePlan={() => {}} />)
    expect(screen.queryByRole('button', { name: i18n.t('chat.planApproveButton') })).toBeNull()
    view.rerender(<PlanPanel steps={[]} planMode onApprovePlan={() => {}} />)
    expect(screen.queryByRole('button', { name: i18n.t('chat.planApproveButton') })).toBeNull()
    view.rerender(<PlanPanel steps={steps} planMode onApprovePlan={() => {}} />)
    expect(screen.getByRole('button', { name: i18n.t('chat.planApproveButton') })).toBeTruthy()
    expect(screen.getByText(i18n.t('chat.planApproveHint'))).toBeTruthy()
  })

  it('hides the approve action in read-only views', () => {
    render(<PlanPanel steps={steps} planMode readOnly onApprovePlan={() => {}} />)
    expect(screen.queryByRole('button', { name: i18n.t('chat.planApproveButton') })).toBeNull()
  })

  it('clicking approve patches plan_mode off and then sends the continuation', async () => {
    const events: string[] = []
    const patchConversation = vi.fn(async (patch: UpdateConversationRequest) => {
      events.push(`patch:${String(patch.plan_mode)}`)
      return true
    })
    const sendMessage = vi.fn((content: string) => {
      events.push(`send:${content}`)
    })
    render(
      <ApprovalHarness patchConversation={patchConversation} sendMessage={sendMessage} />,
    )
    fireEvent.click(screen.getByRole('button', { name: i18n.t('chat.planApproveButton') }))
    await waitFor(() => expect(sendMessage).toHaveBeenCalledTimes(1))
    expect(patchConversation).toHaveBeenCalledWith({ plan_mode: false })
    expect(sendMessage).toHaveBeenCalledWith(PLAN_APPROVED_MESSAGE)
    expect(PLAN_APPROVED_MESSAGE).toBe('План утверждён — выполняй')
    expect(events).toEqual(['patch:false', `send:${PLAN_APPROVED_MESSAGE}`])
  })

  it('does not send the continuation and shows an error when the patch fails', async () => {
    const patchConversation = vi.fn(async () => false)
    const sendMessage = vi.fn()
    render(
      <ApprovalHarness patchConversation={patchConversation} sendMessage={sendMessage} />,
    )
    fireEvent.click(screen.getByRole('button', { name: i18n.t('chat.planApproveButton') }))
    await waitFor(() => expect(screen.getByRole('alert').textContent).toBe(i18n.t('chat.planApproveError')))
    expect(sendMessage).not.toHaveBeenCalled()
  })
})
