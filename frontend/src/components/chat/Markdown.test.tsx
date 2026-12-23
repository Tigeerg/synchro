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

describe('Markdown math rendering', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('renders inline and block LaTeX formulas with KaTeX', () => {
    const { container } = render(
      <Markdown content={'Вероятность $\\frac{13}{28}$.\n\n$$\nP = \\frac{10+3}{28}\n$$'} />,
    )
    expect(container.querySelector('.katex')).not.toBeNull()
    expect(container.querySelector('.katex-display')).not.toBeNull()
    expect(container.querySelectorAll('.katex').length).toBeGreaterThanOrEqual(2)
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

  it('turns a cited file range into a clickable in-app link', () => {
    const onOpen = vi.fn()
    render(
      <Markdown
        content="Источник: договор.docx, строки 12–18."
        fileMentions={[{ name: 'договор.docx', onOpen }]}
      />,
    )
    const button = screen.getByRole('button', { name: 'договор.docx, строки 12–18' })
    fireEvent.click(button)
    expect(onOpen).toHaveBeenCalledWith({ start: 12, end: 18 })
  })

  it('supports a single line and short line/range labels', () => {
    const onOpen = vi.fn()
    render(
      <Markdown
        content="См. договор.docx, строка 7; ещё report.pdf, lines 3-5."
        fileMentions={[
          { name: 'договор.docx', onOpen },
          { name: 'report.pdf', onOpen },
        ]}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'договор.docx, строка 7' }))
    expect(onOpen).toHaveBeenLastCalledWith({ start: 7, end: 7 })
    fireEvent.click(screen.getByRole('button', { name: 'report.pdf, lines 3-5' }))
    expect(onOpen).toHaveBeenLastCalledWith({ start: 3, end: 5 })
  })

  it('keeps plain file names clickable without a range', () => {
    const onOpen = vi.fn()
    render(
      <Markdown
        content="Файл notes.txt готов."
        fileMentions={[{ name: 'notes.txt', onOpen }]}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'notes.txt' }))
    expect(onOpen).toHaveBeenCalledWith(undefined)
  })

  it('does not render an unknown synchro-file link as an external anchor', () => {
    const onOpen = vi.fn()
    const { container } = render(
      <Markdown
        content="[неизвестный](synchro-file://missing.docx?from=1&to=2)"
        fileMentions={[{ name: 'known.docx', onOpen }]}
      />,
    )
    expect(screen.queryByRole('link', { name: 'неизвестный' })).toBeNull()
    expect(container.querySelector('a[href^="synchro-file://"]')).toBeNull()
    expect(screen.getByText('неизвестный').tagName).toBe('SPAN')
  })

  it('keeps inline-code file mentions clickable', () => {
    const onOpen = vi.fn()
    render(
      <Markdown
        content="Смотри `borsch.svg`."
        fileMentions={[{ name: 'borsch.svg', onOpen }]}
      />,
    )
    const button = screen.getByRole('button', { name: 'borsch.svg' })
    fireEvent.click(button)
    expect(onOpen).toHaveBeenCalledTimes(1)
  })
})
