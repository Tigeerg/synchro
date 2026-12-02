// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { WorkspaceFileTree } from './WorkspaceFileTree'

function renderTree(persistKey?: string) {
  return render(
    <WorkspaceFileTree
      files={[]}
      folders={['docs', 'docs/2026']}
      busy={null}
      persistKey={persistKey}
      onDownload={vi.fn()}
      onView={vi.fn()}
      onRetry={vi.fn()}
      onRefresh={vi.fn()}
    />,
  )
}

describe('WorkspaceFileTree collapsed state', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    localStorage.clear()
  })

  it('remembers collapsed folders across remounts (page reload)', () => {
    const first = renderTree('synchro.test.files')
    const toggles = screen.getAllByRole('button', { name: /Folder “/ })
    const docs = toggles.find((node) => node.getAttribute('aria-label')?.includes('“docs”'))!
    expect(docs.getAttribute('aria-expanded')).toBe('true')

    fireEvent.click(docs)
    expect(docs.getAttribute('aria-expanded')).toBe('false')
    first.unmount()

    renderTree('synchro.test.files')
    const again = screen
      .getAllByRole('button', { name: /Folder “/ })
      .find((node) => node.getAttribute('aria-label')?.includes('“docs”'))!
    expect(again.getAttribute('aria-expanded')).toBe('false')
  })

  it('keeps state per key (different projects do not share it)', () => {
    const first = renderTree('project-a')
    fireEvent.click(
      screen.getAllByRole('button', { name: /Folder “/ }).find((n) => n.getAttribute('aria-label')?.includes('“docs”'))!,
    )
    first.unmount()

    renderTree('project-b')
    const other = screen
      .getAllByRole('button', { name: /Folder “/ })
      .find((node) => node.getAttribute('aria-label')?.includes('“docs”'))!
    expect(other.getAttribute('aria-expanded')).toBe('true')
  })
})
