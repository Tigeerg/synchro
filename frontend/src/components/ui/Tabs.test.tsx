// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it } from 'vitest'
import { Tabs, tabButtonId, tabPanelId, type TabDef } from './Tabs'

const TABS: TabDef[] = [
  { id: 'overview', label: 'Overview' },
  { id: 'users', label: 'Users' },
  { id: 'models', label: 'Models' },
]

function Harness({ initial = 'overview' }: { initial?: string }): JSX.Element {
  const [active, setActive] = useState(initial)
  return (
    <Tabs idBase="tt" label="Test sections" tabs={TABS} active={active} onChange={setActive} />
  )
}

describe('Tabs', () => {
  it('renders tablist with accessible tab semantics', () => {
    render(<Harness />)
    const tablist = screen.getByRole('tablist', { name: 'Test sections' })
    expect(tablist).toBeTruthy()

    const tabs = screen.getAllByRole('tab')
    expect(tabs).toHaveLength(3)
    expect(tabs[0]?.getAttribute('aria-selected')).toBe('true')
    expect(tabs[1]?.getAttribute('aria-selected')).toBe('false')

    // Active tab is the only one reachable by sequential focus (roving tabindex).
    expect(tabs[0]?.getAttribute('tabindex')).toBe('0')
    expect(tabs[1]?.getAttribute('tabindex')).toBe('-1')

    // ids and aria-controls are wired for the tab panel.
    expect(tabs[0]?.getAttribute('id')).toBe(tabButtonId('tt', 'overview'))
    expect(tabs[0]?.getAttribute('aria-controls')).toBe(tabPanelId('tt', 'overview'))
  })

  it('activates a tab on click', () => {
    render(<Harness />)
    const models = screen.getByRole('tab', { name: 'Models' })
    fireEvent.click(models)
    expect(models.getAttribute('aria-selected')).toBe('true')
    expect(screen.getByRole('tab', { name: 'Overview' }).getAttribute('aria-selected')).toBe('false')
    expect(models.getAttribute('tabindex')).toBe('0')
  })

  it('moves selection and focus with arrow keys', () => {
    render(<Harness />)
    const overview = screen.getByRole('tab', { name: 'Overview' })
    overview.focus()

    fireEvent.keyDown(overview, { key: 'ArrowRight' })
    const users = screen.getByRole('tab', { name: 'Users' })
    expect(users.getAttribute('aria-selected')).toBe('true')
    expect(document.activeElement).toBe(users)

    // Wrap around: right from the last tab returns to the first.
    fireEvent.keyDown(users, { key: 'ArrowRight' })
    fireEvent.keyDown(screen.getByRole('tab', { name: 'Models' }), { key: 'ArrowRight' })
    expect(overview.getAttribute('aria-selected')).toBe('true')
    expect(document.activeElement).toBe(overview)
  })

  it('jumps to first and last with Home and End', () => {
    render(<Harness />)
    const overview = screen.getByRole('tab', { name: 'Overview' })
    overview.focus()

    fireEvent.keyDown(overview, { key: 'End' })
    const models = screen.getByRole('tab', { name: 'Models' })
    expect(models.getAttribute('aria-selected')).toBe('true')
    expect(document.activeElement).toBe(models)

    fireEvent.keyDown(models, { key: 'Home' })
    expect(overview.getAttribute('aria-selected')).toBe('true')
    expect(document.activeElement).toBe(overview)
  })
})
