// @vitest-environment jsdom
import { render } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { WorkspaceFile } from '../../api/types'
import { WorkspaceFilePreviewer } from './WorkspaceFilePreviewer'

const captured = vi.hoisted(() => ({ props: null as Record<string, unknown> | null }))

vi.mock('../preview/FilePreviewController', () => ({
  FilePreviewController: (props: Record<string, unknown>) => {
    captured.props = props
    return null
  },
}))

vi.mock('../../api/endpoints', () => ({
  workspaceApi: {
    download: vi.fn(),
    extractedText: vi.fn(),
  },
}))

function file(id: string, path: string): WorkspaceFile {
  return {
    id,
    path,
    name: path.split('/').pop() ?? path,
    mime: 'text/plain',
    size_bytes: 10,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    extract_status: 'ready',
    extract_error: null,
    extracted_at: null,
  }
}

describe('WorkspaceFilePreviewer links (BUG-045)', () => {
  it('opens a linked project file instead of navigating the browser', () => {
    const onOpenFile = vi.fn()
    render(
      <WorkspaceFilePreviewer
        projectId="p"
        file={file('1', 'docs/README.md')}
        files={[file('1', 'docs/README.md'), file('2', 'lib/util.py')]}
        onOpenFile={onOpenFile}
        onClose={() => {}}
        onDownload={() => {}}
      />,
    )

    const openLink = captured.props?.openLink as (href: string) => boolean
    expect(openLink('../lib/util.py')).toBe(true)
    expect(onOpenFile).toHaveBeenCalledWith(expect.objectContaining({ id: '2' }))
  })

  it('leaves a link to a missing file to the browser', () => {
    const onOpenFile = vi.fn()
    render(
      <WorkspaceFilePreviewer
        projectId="p"
        file={file('1', 'docs/README.md')}
        files={[file('1', 'docs/README.md')]}
        onOpenFile={onOpenFile}
        onClose={() => {}}
        onDownload={() => {}}
      />,
    )

    const openLink = captured.props?.openLink as (href: string) => boolean
    expect(openLink('./missing.md')).toBe(false)
    expect(onOpenFile).not.toHaveBeenCalled()
  })

  it('passes the cited line range through to FilePreviewController', () => {
    render(
      <WorkspaceFilePreviewer
        projectId="p"
        file={file('1', 'docs/README.md')}
        files={[file('1', 'docs/README.md')]}
        initialLines={{ start: 2, end: 5 }}
        onClose={() => {}}
        onDownload={() => {}}
      />,
    )
    expect(captured.props?.initialLines).toEqual({ start: 2, end: 5 })
  })
})
