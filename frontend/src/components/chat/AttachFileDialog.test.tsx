// @vitest-environment jsdom
import { act, fireEvent, render, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { ApiError } from '../../api/errors'
import { AttachFileDialog } from './AttachFileDialog'

vi.mock('../../api/endpoints', () => ({
  workspaceApi: {
    list: vi.fn(),
    upload: vi.fn(),
  },
  attachmentsApi: {
    files: vi.fn(),
  },
}))

import { attachmentsApi, workspaceApi } from '../../api/endpoints'

const mockedList = vi.mocked(workspaceApi.list)
const mockedUpload = vi.mocked(workspaceApi.upload)
const mockedFiles = vi.mocked(attachmentsApi.files)

const listResult = {
  items: [],
  total: 0,
  used_bytes: 0,
  limits: { max_file_bytes: 1e9, max_project_bytes: 1e10, max_files: 100 },
}

function makeFile(name = 'a.txt'): File {
  return new File(['x'], name, { type: 'text/plain' })
}

function uploadResult(id: string): {
  id: string
  path: string
  name: string
  mime: string
  size_bytes: number
  created_at: string
  updated_at: string
  extract_status: 'pending'
  extract_error: null
  extracted_at: null
} {
  return {
    id,
    path: 'a.txt',
    name: 'a.txt',
    mime: 'text/plain',
    size_bytes: 1,
    created_at: '',
    updated_at: '',
    extract_status: 'pending',
    extract_error: null,
    extracted_at: null,
  }
}

// The Modal renders through a portal into document.body, so query it there.
function getFileInput(): HTMLInputElement {
  const input = document.body.querySelector('input[type="file"]') as HTMLInputElement | null
  if (!input) {
    throw new Error('file input not found')
  }
  return input
}

describe('AttachFileDialog upload', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    mockedList.mockResolvedValue(listResult as never)
    vi.clearAllMocks()
  })

  it('uploads a chosen file, reloads the list, and attaches by id', async () => {
    mockedUpload.mockResolvedValue(uploadResult('f-new'))
    const onAttach = vi.fn()
    render(
      <AttachFileDialog
        open
        onClose={() => {}}
        conversationId="conv-1"
        projectId="p1"
        attachedIds={[]}
        attachingId={null}
        error={null}
        onAttach={onAttach}
      />,
    )

    await act(async () => {
      await Promise.resolve()
    })

    await act(async () => {
      fireEvent.change(getFileInput(), { target: { files: [makeFile()] } })
    })

    await waitFor(() => expect(mockedUpload).toHaveBeenCalledWith('p1', expect.any(File)))
    await waitFor(() => expect(onAttach).toHaveBeenCalledWith('f-new'))
    expect(onAttach).toHaveBeenCalledTimes(1)
  })

  it('shows a readable error when the upload fails', async () => {
    mockedUpload.mockRejectedValue(new ApiError('File too large for the project', 413))
    const onAttach = vi.fn()
    render(
      <AttachFileDialog
        open
        onClose={() => {}}
        conversationId="conv-1"
        projectId="p1"
        attachedIds={[]}
        attachingId={null}
        error={null}
        onAttach={onAttach}
      />,
    )

    await act(async () => {
      await Promise.resolve()
    })

    await act(async () => {
      fireEvent.change(getFileInput(), { target: { files: [makeFile()] } })
    })

    const alert = await document.body.querySelector('[role="alert"]') as HTMLElement | null
    expect(alert?.textContent ?? '').toContain('File too large for the project')
    expect(onAttach).not.toHaveBeenCalled()
  })

  it('lists already uploaded chat files without a project', async () => {
    mockedFiles.mockResolvedValue({
      ...listResult,
      items: [
        {
          ...uploadResult('f-old'),
          extract_status: 'ready',
        },
      ],
    } as never)
    render(
      <AttachFileDialog
        open
        onClose={() => {}}
        conversationId="conv-1"
        projectId={null}
        attachedIds={[]}
        attachingId={null}
        error={null}
        onAttach={() => {}}
        onUpload={async () => true}
      />,
    )
    await act(async () => {
      await Promise.resolve()
    })
    expect(mockedFiles).toHaveBeenCalledWith('conv-1')
    await waitFor(() => expect(document.body.textContent).toContain('a.txt'))
  })
})
