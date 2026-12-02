// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { Markdown } from './Markdown'

describe('Markdown images', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('renders a normal markdown image', () => {
    render(<Markdown content="![alt](https://example.com/a.png)" />)
    const img = screen.getByRole('img', { name: 'alt' })
    expect(img.getAttribute('src')).toBe('https://example.com/a.png')
  })

  it('falls back to an open-image link when the image fails to load', () => {
    render(<Markdown content="![alt](https://example.com/a.png)" />)
    fireEvent.error(screen.getByRole('img', { name: 'alt' }))
    const link = screen.getByRole('link', { name: i18n.t('attach.imageOpenFallback') })
    expect(link.getAttribute('href')).toBe('https://example.com/a.png')
    expect(link.getAttribute('target')).toBe('_blank')
    expect(link.getAttribute('rel')).toContain('noopener')
    expect(link.getAttribute('rel')).toContain('noreferrer')
  })

  it('resolves a relative image through the provided resolver (BUG-041)', async () => {
    const resolveImage = vi.fn().mockResolvedValue('blob:resolved')
    render(
      <Markdown
        content="![diagram](../assets/diagram.svg)"
        resolveImage={resolveImage}
      />,
    )
    const img = await screen.findByRole('img', { name: 'diagram' })
    expect(resolveImage).toHaveBeenCalledWith('../assets/diagram.svg')
    expect(img.getAttribute('src')).toBe('blob:resolved')
  })
})

describe('Markdown links', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('keeps the visible link text (regression: empty <a> children)', () => {
    render(<Markdown content="См. [документацию](https://example.com/docs)." />)
    const link = screen.getByRole('link', { name: 'документацию' })
    expect(link.getAttribute('href')).toBe('https://example.com/docs')
    expect(link.textContent).toBe('документацию')
  })

  it('routes a relative link to the host instead of navigating away (BUG-045)', () => {
    const openLink = vi.fn().mockReturnValue(true)
    render(
      <Markdown content="См. [руководство](./guide.md)." openLink={openLink} />,
    )
    const link = screen.getByRole('link', { name: 'руководство' })
    // `fireEvent` returns false when `preventDefault` was called.
    expect(fireEvent.click(link)).toBe(false)
    expect(openLink).toHaveBeenCalledWith('./guide.md')
  })

  it('does not intercept anchors or external links', () => {
    const openLink = vi.fn().mockReturnValue(true)
    render(
      <Markdown content="[раздел](#section) и [сайт](https://example.com/x)" openLink={openLink} />,
    )
    fireEvent.click(screen.getByRole('link', { name: 'раздел' }))
    fireEvent.click(screen.getByRole('link', { name: 'сайт' }))
    expect(openLink).not.toHaveBeenCalled()
  })
})

describe('Markdown code highlighting', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('highlights a fenced block that has no language when detectCode is on', () => {
    const { container } = render(
      <Markdown content={'```\nconst answer = 42\n```\n'} detectCode />,
    )
    const code = container.querySelector('pre code')
    expect(code?.className ?? '').toContain('hljs')
  })

  it('reveals tokens for a language outside the default common set (BUG-045)', () => {
    // `powershell` used to be skipped: the block got the `hljs` class from
    // `ignoreMissing` but no token spans, so it rendered monochrome.
    const { container } = render(
      <Markdown content={'```powershell\nGet-ChildItem -Path .\n```\n'} detectCode />,
    )
    const code = container.querySelector('pre code')
    expect(code?.querySelectorAll('span').length ?? 0).toBeGreaterThan(0)
  })

  it('leaves unreported languages unhighlighted without detectCode', () => {
    const { container } = render(<Markdown content={'```\nplain words\n```\n'} />)
    const code = container.querySelector('pre code')
    expect(code?.className ?? '').not.toContain('hljs')
  })
})

describe('Markdown file mentions', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('turns a mentioned file name into a clickable in-app link', () => {
    const onOpen = vi.fn()
    render(
      <Markdown
        content="Готово: файл borsch.svg прикреплён."
        fileMentions={[{ name: 'borsch.svg', onOpen }]}
      />,
    )
    const button = screen.getByRole('button', { name: 'borsch.svg' })
    fireEvent.click(button)
    expect(onOpen).toHaveBeenCalledTimes(1)
  })

  it('does not linkify when there are no mentions', () => {
    render(<Markdown content="Просто текст про borsch.svg" />)
    expect(screen.queryByRole('button')).toBeNull()
  })
})
