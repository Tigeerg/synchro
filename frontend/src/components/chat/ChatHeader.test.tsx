// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Conversation, ConversationUsage } from '../../api/types'
import i18n from '../../i18n'
import { ChatHeader } from './ChatHeader'

function conversation(overrides: Partial<Conversation> = {}): Conversation {
  return {
    id: 'c1',
    title: 'My chat',
    mode: 'standard',
    model: 'gpt-oss-20b',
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
    plan_mode: false,
    critic_mode: false,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...overrides,
  }
}

const noop = (): void => {}

beforeEach(async () => {
  await i18n.changeLanguage('en')
})

describe('ChatHeader files toggle', () => {
  it('shows a labelled toggle button with aria-expanded driven by the prop', () => {
    render(
      <ChatHeader
        conversation={conversation()}
        onOpenProject={noop}
        onOpenSettings={noop}
        onOpenSidebar={noop}
        onPatch={vi.fn()}
        onExport={noop}
        onRequestDelete={noop}
        filesOpen={false}
        onToggleFiles={noop}
      />,
    )
    const toggle = screen.getByRole('button', { name: 'Files' })
    expect(toggle).toBeTruthy()
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
  })

  it('reports the expanded state on the toggle', () => {
    render(
      <ChatHeader
        conversation={conversation()}
        onOpenProject={noop}
        onOpenSettings={noop}
        onOpenSidebar={noop}
        onPatch={vi.fn()}
        onExport={noop}
        onRequestDelete={noop}
        filesOpen
        onToggleFiles={noop}
      />,
    )
    const toggle = screen.getByRole('button', { name: 'Files' })
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
  })

  it('calls onToggleFiles when clicked', () => {
    const onToggle = vi.fn()
    render(
      <ChatHeader
        conversation={conversation()}
        onOpenProject={noop}
        onOpenSettings={noop}
        onOpenSidebar={noop}
        onPatch={vi.fn()}
        onExport={noop}
        onRequestDelete={noop}
        onToggleFiles={onToggle}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Files' }))
    expect(onToggle).toHaveBeenCalledTimes(1)
  })

  it('uses the translated label, not a hard-coded string', () => {
    render(
      <ChatHeader
        conversation={conversation()}
        onOpenProject={noop}
        onOpenSettings={noop}
        onOpenSidebar={noop}
        onPatch={vi.fn()}
        onExport={noop}
        onRequestDelete={noop}
        onToggleFiles={noop}
      />,
    )
    expect(screen.getByRole('button', { name: 'Files' }).textContent).toBe('Files')
  })
})

describe('ChatHeader image usage indicator', () => {
  const baseUsage: ConversationUsage = {
    input_tokens: 1000,
    output_tokens: 100,
    cost_rub: 1.5,
    messages: 5,
  }

  function renderWithUsage(usage: ConversationUsage) {
    return render(
      <ChatHeader
        conversation={conversation()}
        usage={usage}
        onOpenProject={noop}
        onOpenSettings={noop}
        onOpenSidebar={noop}
        onPatch={vi.fn()}
        onExport={noop}
        onRequestDelete={noop}
      />,
    )
  }

  it('shows the image indicator with a non-zero image_count', () => {
    renderWithUsage({ ...baseUsage, image_count: 3, image_cost_rub: 2.7 })
    const indicator = screen.getByTitle(/Image generation/)
    expect(indicator).toBeTruthy()
    expect(indicator.textContent).toContain('3')
    expect(indicator.getAttribute('aria-label')).toContain('Image generation')
  })

  it('hides the image indicator when image_count is zero or missing', () => {
    renderWithUsage(baseUsage)
    expect(screen.queryByTitle(/Image generation/)).toBeNull()
  })
})