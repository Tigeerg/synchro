// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { FilePreviewController } from './FilePreviewController'

function textBytes(value: string): ArrayBuffer {
  return new TextEncoder().encode(value).buffer as ArrayBuffer
}

describe('FilePreviewController raw-text fallback (BUG-036)', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('shows the raw file text when extraction failed, with a status note', async () => {
    const loadText = vi.fn().mockResolvedValue({
      status: 'failed',
      text: null,
      redactions: 0,
      policy: 'secrets',
      meta: {},
      error: 'boom',
    })
    render(
      <FilePreviewController
        file={{
          id: 'f1',
          name: 'notes.txt',
          mime: 'text/plain',
          size_bytes: 20,
          extractStatus: 'failed',
        }}
        cacheKey="ws:test:raw-failed"
        loadBytes={() => Promise.resolve(textBytes('сырой текст файла'))}
        loadText={loadText}
        onClose={vi.fn()}
        onDownload={vi.fn()}
      />,
    )

    await waitFor(() => expect(screen.getByText(/Showing the raw file text/)).toBeTruthy())
    expect(screen.getByText(/сырой текст файла/)).toBeTruthy()
    // The anonymized-text API is not needed when we already know extraction failed.
    expect(loadText).not.toHaveBeenCalled()
  })

  it('falls back to raw text when the text endpoint reports "unsupported"', async () => {
    render(
      <FilePreviewController
        file={{
          id: 'f2',
          name: 'data.json',
          mime: 'application/json',
          size_bytes: 12,
          extractStatus: 'unsupported',
        }}
        cacheKey="ws:test:raw-unsupported"
        loadBytes={() => Promise.resolve(textBytes('{"ok": true}'))}
        loadText={vi.fn()}
        onClose={vi.fn()}
        onDownload={vi.fn()}
      />,
    )

    await waitFor(() => expect(screen.getByText(/Showing the raw file text/)).toBeTruthy())
    // JSON is highlighted into token spans, so compare the visible text as a whole.
    const sheet = document.body.querySelector('.synchro-code code')
    expect(sheet?.textContent ?? '').toContain('{"ok": true}')
  })
})