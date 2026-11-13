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
