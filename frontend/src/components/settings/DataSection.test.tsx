// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { ApiError } from '../../api/errors'
import type { ImportReport } from '../../api/types'
import { DataSection } from './DataSection'

const downloadMock = vi.fn()
const importMock = vi.fn()
const triggerDownloadMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  exportApi: {
    download: (...args: unknown[]) => downloadMock(...args),
    import: (...args: unknown[]) => importMock(...args),
  },
  triggerBlobDownload: (...args: unknown[]) => triggerDownloadMock(...args),
}))

const report: ImportReport = {
  projects: 2,
  conversations: 5,
  messages: 12,
  branches: 1,
  flow_notes: 4,
  files: 3,
  provider_profiles: 1,
  skipped: ['file 2: exceeds size limit'],
}

function injectFile(input: HTMLInputElement, file: File): void {
  fireEvent.change(input, { target: { files: [file] } })
}

async function chooseFile(): Promise<void> {
  const input = document.querySelector('input[type="file"]') as HTMLInputElement
  expect(input).not.toBeNull()
  injectFile(input, new File(['data'], 'backup.synchro', { type: 'application/zip' }))
}

describe('DataSection', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    downloadMock.mockReset()
    importMock.mockReset()
    triggerDownloadMock.mockReset()
    downloadMock.mockResolvedValue(new Blob(['archive'], { type: 'application/zip' }))
    importMock.mockResolvedValue(report)
  })

  it('exports data: calls download() and triggers the Blob download with a dated .synchro name', async () => {
    render(<DataSection />)
    fireEvent.click(screen.getByRole('button', { name: 'Export data' }))

    await waitFor(() => expect(downloadMock).toHaveBeenCalledTimes(1))
    expect(triggerDownloadMock).toHaveBeenCalledTimes(1)
    const [blob, filename] = triggerDownloadMock.mock.calls[0] ?? []
    expect(blob).toBeInstanceOf(Blob)
    expect(filename).toMatch(/^synchro-export-\d{4}-\d{2}-\d{2}\.synchro$/)
  })

  it('imports after confirmation: selecting a file, confirming, then calling import()', async () => {
    render(<DataSection />)
    await chooseFile()

    await waitFor(() => expect(screen.getByText('Import data?')).toBeTruthy())
    fireEvent.click(screen.getByRole('button', { name: 'Import' }))

    await waitFor(() => expect(importMock).toHaveBeenCalledTimes(1))
    const file = importMock.mock.calls[0]?.[0]
    expect(file).toBeInstanceOf(File)
  })

  it('shows the report counters and skipped list after a successful import', async () => {
    render(<DataSection />)
    await chooseFile()
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Import' })).toBeTruthy(),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Import' }))

    await waitFor(() => expect(screen.getByText('Import complete')).toBeTruthy())
    expect(screen.getByText('Skipped')).toBeTruthy()
    expect(screen.getByText('file 2: exceeds size limit')).toBeTruthy()
    // A few counters are rendered as <dd> values.
    expect(screen.getByText(2)).toBeTruthy()
    expect(screen.getByText(12)).toBeTruthy()
    expect(screen.getByText(3)).toBeTruthy()
  })

  it('shows nothing skipped when the report has an empty skipped list', async () => {
    importMock.mockResolvedValue({ ...report, skipped: [] })
    render(<DataSection />)
    await chooseFile()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Import' })).toBeTruthy())
    fireEvent.click(screen.getByRole('button', { name: 'Import' }))

    await waitFor(() => expect(screen.getByText('Nothing skipped')).toBeTruthy())
  })

  it('maps a 413 import error to a clear "too large" message', async () => {
    importMock.mockRejectedValue(new ApiError('too large', 413))
    render(<DataSection />)
    await chooseFile()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Import' })).toBeTruthy())
    fireEvent.click(screen.getByRole('button', { name: 'Import' }))

    await waitFor(() =>
      expect(screen.getByText(/too large/, { exact: false })).toBeTruthy(),
    )
  })
})