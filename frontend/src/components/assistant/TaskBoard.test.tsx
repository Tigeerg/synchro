// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { Task } from '../../api/types'
import { TaskBoard } from './TaskBoard'

function task(over: Partial<Task> = {}): Task {
  return {
    id: 't1',
    title: 'Task one',
    description: null,
    priority: 'medium',
    due_at: null,
    due_window: null,
    due_note: null,
    status: 'open',
    category: null,
    recurrence: null,
    goal_id: null,
    event_id: null,
    project_id: null,
    conversation_id: null,
    kind: 'item',
    list_id: null,
    position: 0,
    labels: [],
    parent_id: null,
    reminder_at: null,
    created_at: '2026-11-19T08:00:00Z',
    updated_at: '2026-11-19T08:00:00Z',
    completed_at: null,
    ...over,
  }
}

const noopProps = {
  lists: [],
  selectedListId: null,
  onSelectList: vi.fn(),
  onMove: vi.fn(),
  onEdit: vi.fn(),
  onDelete: vi.fn(),
  onQuickAdd: vi.fn().mockResolvedValue(undefined),
  onOpenTaskDialog: vi.fn(),
}

describe('TaskBoard', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('renders the four tracker columns', () => {
    render(<TaskBoard tasks={[]} {...noopProps} />)
    expect(screen.getByText('Open')).toBeTruthy()
    expect(screen.getByText('In progress')).toBeTruthy()
    expect(screen.getByText('Needs info')).toBeTruthy()
    expect(screen.getByText('Closed')).toBeTruthy()
  })

  it('places cards in their status column and opens the editor on click', () => {
    const onEdit = vi.fn()
    const tasks = [task({ id: 'a', title: 'Open card' }), task({ id: 'b', title: 'Done card', status: 'done' })]
    render(<TaskBoard tasks={tasks} {...noopProps} onEdit={onEdit} />)
    expect(screen.getByText('Open card')).toBeTruthy()
    expect(screen.getByText('Done card')).toBeTruthy()
    fireEvent.click(screen.getByText('Open card'))
    expect(onEdit).toHaveBeenCalledWith(expect.objectContaining({ id: 'a' }))
  })
})