// @vitest-environment jsdom
import { render } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { AttachmentRead } from '../../api/types'
import { AttachmentViewer } from './AttachmentViewer'

const captured = vi.hoisted(() => ({ props: null as Record<string, unknown> | null }))

vi.mock('../preview/FilePreviewController', () => ({
  FilePreviewController: (props: Record<string, unknown>) => {
    captured.props = props
    return null
  },
}))

vi.mock('../../api/endpoints', () => ({
  attachmentsApi: {
    download: vi.fn(),
    text: vi.fn(),
    sheet: vi.fn(),
    exportImage: vi.fn(),
  },
  diagramApi: {
    model: vi.fn(),
    svg: vi.fn(),
    drawio: vi.fn(),
    replace: vi.fn(),
  },
}))

const attachment: AttachmentRead = {
  id: 'att-1',
  file_id: 'file-1',
  name: 'договор.docx',
  path: 'договор.docx',
  mime: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  size_bytes: 1024,
  extract_status: 'ready',
  message_id: null,
  created_at: '2026-01-01T00:00:00Z',
}

describe('AttachmentViewer citation lines', () => {
  it('forwards initialLines to FilePreviewController', () => {
    render(
      <AttachmentViewer
        conversationId="c-1"
        attachment={attachment}
        initialLines={{ start: 12, end: 18 }}
        onClose={() => {}}
        onDownload={() => {}}
      />,
    )
    expect(captured.props?.initialLines).toEqual({ start: 12, end: 18 })
  })
})
