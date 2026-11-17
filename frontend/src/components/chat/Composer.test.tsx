// @vitest-environment jsdom
import { fireEvent, render, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { QueuedMessage } from '../../hooks/useChatStream'
import { Composer } from './Composer'

function queue(contents: string[]): QueuedMessage[] {
  return contents.map((content, index) => ({ id: `q-${index}`, content, sequence: index + 12 }))
}

describe('Composer send queue', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('allows sending while streaming when the queue is present', () => {
    const onSend = vi.fn()
    const { getByRole } = render(
      <Composer
        value="hello during stream"
        onChange={() => {}}
        onSend={onSend}
        onStop={() => {}}
        streaming
      />,
    )

    const textarea = getByRole('textbox')
    expect((textarea as HTMLTextAreaElement).disabled).toBe(false)
    fireEvent.keyDown(textarea, { key: 'Enter' })
    expect(onSend).toHaveBeenCalledTimes(1)
  })

  it('keeps the textarea enabled during streaming and only disabled by the disabled prop', () => {
    const { getByRole, rerender } = render(
      <Composer
        value="hi"
        onChange={() => {}}
        onSend={() => {}}
        onStop={() => {}}
        streaming
        disabled={false}
      />,
    )
    const textarea = getByRole('textbox')
    expect((textarea as HTMLTextAreaElement).disabled).toBe(false)

    rerender(
      <Composer
        value="hi"
        onChange={() => {}}
        onSend={() => {}}
        onStop={() => {}}
        streaming
        disabled
      />,
    )
    expect((getByRole('textbox') as HTMLTextAreaElement).disabled).toBe(true)
  })

  it('renders the queue count badge next to the action button', () => {
    const { getByText } = render(
      <Composer
        value=""
        onChange={() => {}}
        onSend={() => {}}
        onStop={() => {}}
        streaming
        queue={queue(['first queued', 'second queued'])}
      />,
    )
    // Only a compact counter remains in the composer; the messages themselves
    // are rendered as pending bubbles in the chat feed.
    expect(getByText('2')).toBeDefined()
  })

  it('hides the attach button when the chat has no project', () => {
    const { queryByRole } = render(
      <Composer
        value=""
        onChange={() => {}}
        onSend={() => {}}
        onStop={() => {}}
        streaming={false}
        canAttach={false}
      />,
    )
    expect(queryByRole('button', { name: 'Attach file' })).toBeNull()
  })

  it('shows the attach button in a project chat', () => {
    const { getByRole } = render(
      <Composer
        value=""
        onChange={() => {}}
        onSend={() => {}}
        onStop={() => {}}
        streaming={false}
        canAttach
        attachments={[]}
      />,
    )
    expect(getByRole('button', { name: 'Attach file' })).toBeDefined()
  })

  it('renders the free attachments as chips above the field', () => {
    const { getByText } = render(
      <Composer
        value=""
        onChange={() => {}}
        onSend={() => {}}
        onStop={() => {}}
        streaming={false}
        canAttach
        attachments={[
          {
            id: 'att-1',
            file_id: 'file-1',
            name: 'draft.pdf',
            path: 'docs/draft.pdf',
            mime: 'application/pdf',
            size_bytes: 2048,
            extract_status: 'ready',
            message_id: null,
            created_at: '',
          },
        ]}
      />,
    )
    expect(getByText('draft.pdf')).toBeDefined()
    expect(getByText('2 KB')).toBeDefined()
  })
})

function makeFile(name: string): File {
  return new File(['x'], name, { type: 'text/plain' })
}

describe('Composer send while recording', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('routes Enter to stop-and-send while the mic is recording', () => {
    const onSend = vi.fn()
    const onStopAndSend = vi.fn()
    const { getByRole } = render(
      <Composer
        value=""
        onChange={() => {}}
        onSend={onSend}
        onStop={() => {}}
        streaming={false}
        listening
        onStopAndSend={onStopAndSend}
      />,
    )
    fireEvent.keyDown(getByRole('textbox'), { key: 'Enter' })
    expect(onStopAndSend).toHaveBeenCalledTimes(1)
    expect(onSend).not.toHaveBeenCalled()
  })

  it('keeps the send button active while listening so it can stop-and-send', () => {
    const { getByRole } = render(
      <Composer
        value=""
        onChange={() => {}}
        onSend={() => {}}
        onStop={() => {}}
        streaming={false}
        listening
        onStopAndSend={() => {}}
      />,
    )
    const send = getByRole('button', { name: 'Send message' }) as HTMLButtonElement
    expect(send.disabled).toBe(false)
  })

  it('still sends immediately when not recording', () => {
    const onSend = vi.fn()
    const onStopAndSend = vi.fn()
    const { getByRole } = render(
      <Composer
        value="hello"
        onChange={() => {}}
        onSend={onSend}
        onStop={() => {}}
        streaming={false}
        listening={false}
        onStopAndSend={onStopAndSend}
      />,
    )
    fireEvent.keyDown(getByRole('textbox'), { key: 'Enter' })
    expect(onSend).toHaveBeenCalledTimes(1)
    expect(onStopAndSend).not.toHaveBeenCalled()
  })
})

describe('Composer mobile enter', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('inserts a newline instead of sending on coarse-pointer (touch) devices', () => {
    vi.stubGlobal(
      'matchMedia',
      (query: string) =>
        ({
          matches: query.includes('coarse'),
          media: query,
          onchange: null,
          addListener: () => {},
          removeListener: () => {},
          addEventListener: () => {},
          removeEventListener: () => {},
          dispatchEvent: () => false,
        }) as unknown as MediaQueryList,
    )
    const onSend = vi.fn()
    const { getByRole } = render(
      <Composer
        value="line one"
        onChange={() => {}}
        onSend={onSend}
        onStop={() => {}}
        streaming={false}
      />,
    )
    fireEvent.keyDown(getByRole('textbox'), { key: 'Enter' })
    expect(onSend).not.toHaveBeenCalled()
  })
})

describe('Composer drag & drop', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  function dropZone(container: HTMLElement): Element {
    const zone = container.firstElementChild
    if (!zone) {
      throw new Error('composer wrapper not found')
    }
    return zone
  }

  it('uploads each dropped file when a project is attached', async () => {
    const onUpload = vi.fn().mockResolvedValue(undefined)
    const { container } = render(
      <Composer
        value=""
        onChange={() => {}}
        onSend={() => {}}
        onStop={() => {}}
        streaming={false}
        canAttach
        attachments={[]}
        onUploadAttachment={onUpload}
      />,
    )
    const first = makeFile('one.txt')
    const second = makeFile('two.txt')
    fireEvent.drop(dropZone(container), { dataTransfer: { files: [first, second] } })

    await waitFor(() => expect(onUpload).toHaveBeenCalledTimes(2))
    expect(onUpload).toHaveBeenNthCalledWith(1, first)
    expect(onUpload).toHaveBeenNthCalledWith(2, second)
  })

  it('shows a need-project hint and does not upload without a project', () => {
    const onUpload = vi.fn().mockResolvedValue(undefined)
    const { container, getByRole, queryByRole } = render(
      <Composer
        value=""
        onChange={() => {}}
        onSend={() => {}}
        onStop={() => {}}
        streaming={false}
        canAttach={false}
        onUploadAttachment={onUpload}
      />,
    )
    fireEvent.drop(dropZone(container), { dataTransfer: { files: [makeFile('one.txt')] } })

    expect(getByRole('alert').textContent).toContain('Add the chat to a project first')
    expect(onUpload).not.toHaveBeenCalled()
    expect(queryByRole('button', { name: 'Attach file' })).toBeNull()
  })

  it('highlights the composer while dragging files over it', () => {
    const { container } = render(
      <Composer
        value=""
        onChange={() => {}}
        onSend={() => {}}
        onStop={() => {}}
        streaming={false}
        canAttach
        attachments={[]}
        onUploadAttachment={vi.fn().mockResolvedValue(undefined)}
      />,
    )
    const box = container.querySelector<HTMLElement>('[aria-busy]')
    if (!box) {
      throw new Error('composer box not found')
    }
    fireEvent.dragEnter(dropZone(container), { dataTransfer: { types: ['Files'] } })
    expect(box.className).toContain('border-accent')
  })
})

describe('Composer clipboard paste', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('uploads an image pasted from the clipboard', async () => {
    const onUpload = vi.fn().mockResolvedValue(undefined)
    const { getByRole } = render(
      <Composer
        value=""
        onChange={() => {}}
        onSend={() => {}}
        onStop={() => {}}
        streaming={false}
        canAttach
        attachments={[]}
        onUploadAttachment={onUpload}
      />,
    )
    const png = new File(['x'], 'clipboard.png', { type: 'image/png' })
    const clipboardData = {
      items: [{ kind: 'file', type: 'image/png', getAsFile: () => png }],
    }
    fireEvent.paste(getByRole('textbox'), { clipboardData })

    await waitFor(() => expect(onUpload).toHaveBeenCalledTimes(1))
    expect(onUpload).toHaveBeenCalledWith(png)
  })

  it('does not upload a plain-text paste', async () => {
    const onUpload = vi.fn().mockResolvedValue(undefined)
    const { getByRole } = render(
      <Composer
        value=""
        onChange={() => {}}
        onSend={() => {}}
        onStop={() => {}}
        streaming={false}
        canAttach
        attachments={[]}
        onUploadAttachment={onUpload}
      />,
    )
    const clipboardData = {
      items: [{ kind: 'string', type: 'text/plain' }],
    }
    fireEvent.paste(getByRole('textbox'), { clipboardData })

    await waitFor(() => expect(onUpload).not.toHaveBeenCalled())
  })
})
