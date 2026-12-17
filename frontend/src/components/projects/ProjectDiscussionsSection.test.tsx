// @vitest-environment jsdom
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { ConversationsState } from '../../hooks/useConversations'
import { ProjectDiscussionsSection } from './ProjectDiscussionsSection'

vi.mock('../../api/endpoints', () => ({
  projectWorkspaceApi: {
    listWorkItems: vi.fn().mockResolvedValue([
      { id: 'task', title: 'Inventory', status: 'in_progress', conversation_id: 'task-chat' },
      { id: 'proposal', title: 'Unstarted proposal', status: 'proposed', conversation_id: null },
    ]),
  },
}))
vi.mock('./ProjectConversationsSection', () => ({
  ProjectConversationsSection: ({ conversations }: { conversations: ConversationsState }) =>
    <ul>{conversations.items.map((item) => <li key={item.id}>{item.title}</li>)}</ul>,
}))

it('separates persisted task discussions and links to the actual task conversation', async () => {
  await i18n.changeLanguage('en')
  const conversations = {
    items: [{ id: 'general', title: 'General chat' }, { id: 'task-chat', title: 'Execution chat' }],
    total: 2,
  } as ConversationsState
  render(<MemoryRouter><ProjectDiscussionsSection projectId="p1" conversations={conversations}
    creating={false} createError={null} onCreate={vi.fn()} onAddExisting={vi.fn()} /></MemoryRouter>)
  const taskLink = await screen.findByRole('link', { name: /Inventory/ })
  expect(taskLink.getAttribute('href')).toBe('/c/task-chat')
  const generalSection = screen.getByText('General chat').closest('section') as HTMLElement
  expect(within(generalSection).queryByText('Execution chat')).toBeNull()
  expect(screen.queryByText('Unstarted proposal')).toBeNull()
})
