// @vitest-environment jsdom
import { render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { SidebarCollapsedRail, SidebarCollapseButton } from './SidebarCollapse'

describe('sidebar collapse controls', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('renders the expand button with the expanded=false attribute on the collapsed rail', () => {
    const onExpand = vi.fn()
    const { getByRole } = render(<SidebarCollapsedRail onExpand={onExpand} />)
    const button = getByRole('button', { name: 'Expand chat panel' })
    expect(button).toBeDefined()
    expect(button.getAttribute('aria-expanded')).toBe('false')
    expect(button.getAttribute('title')).toBe('Expand chat panel')
  })

  it('renders the collapse button with the expanded=true attribute in the open panel', () => {
    const onToggle = vi.fn()
    const { getByRole } = render(<SidebarCollapseButton onToggle={onToggle} />)
    const button = getByRole('button', { name: 'Collapse chat panel' })
    expect(button).toBeDefined()
    expect(button.getAttribute('aria-expanded')).toBe('true')
    expect(button.getAttribute('title')).toBe('Collapse chat panel')
  })

  it('fires its handler when clicked', () => {
    const onToggle = vi.fn()
    const { getByRole } = render(<SidebarCollapseButton onToggle={onToggle} />)
    getByRole('button').click()
    expect(onToggle).toHaveBeenCalledTimes(1)
  })
})