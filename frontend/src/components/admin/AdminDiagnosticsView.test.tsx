// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { DiagnosticsSnapshot, DiagnosticsWorkers } from '../../api/types'
import i18n from '../../i18n'
import { AdminDiagnosticsView } from './AdminDiagnosticsView'

const diagnosticsMock = vi.fn()
const diagnosticsWorkersMock = vi.fn()
const diagnosticsHistoryMock = vi.fn()
const diagnosticsLogsMock = vi.fn()
const analyticsMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  adminApi: {
    diagnostics: (...args: unknown[]) => diagnosticsMock(...args),
    diagnosticsWorkers: (...args: unknown[]) => diagnosticsWorkersMock(...args),
    diagnosticsHistory: (...args: unknown[]) => diagnosticsHistoryMock(...args),
    diagnosticsLogs: (...args: unknown[]) => diagnosticsLogsMock(...args),
    diagnosticsBundle: vi.fn(),
    analytics: (...args: unknown[]) => analyticsMock(...args),
  },
}))

vi.mock('../../auth/AuthContext', () => ({
  useAuth: () => ({ user: { is_owner: true } }),
}))

vi.mock('../diagnostics/HistorySection', () => ({
  HistorySection: () => <div>HISTORY-SECTION</div>,
}))

vi.mock('../diagnostics/ClientsSection', () => ({
  ClientsSection: () => <div>CLIENTS-SECTION</div>,
}))

const snapshot: DiagnosticsSnapshot = {
  collected_at: '2026-12-19T10:00:00Z',
  stale: false,
  host: {
    uptime_seconds: 1000,
    cpu_count: 2,
    cpu_percent: 12,
    load: [0.1, 0.2, 0.3],
    memory: { total_bytes: 1000, used_bytes: 500, swap_total_bytes: 0, swap_used_bytes: 0 },
    disk: { total_bytes: 1000, used_bytes: 300 },
  },
  containers: [],
  app: { version: '1.107.0', migration: '0089', provider: 'mock' },
  db: { size_bytes: 1, users: 1, conversations: 1, messages: 1 },
}

const workers: DiagnosticsWorkers = {
  at: '2026-12-19T10:00:00Z',
  limit: 2,
  memory_limit_mb: 768,
  queue_timeout_seconds: 10,
  active: 2,
  waiting: 1,
  peak_active: 2,
  peak_waiting: 3,
  total: 10,
  rejected: 4,
  failed: 1,
  warning: 'Воркеры обработки файлов на пределе: активных 2 из 2, ожидают 1.',
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  diagnosticsMock.mockReset()
  diagnosticsWorkersMock.mockReset()
  diagnosticsHistoryMock.mockReset()
  diagnosticsLogsMock.mockReset()
  analyticsMock.mockReset()
  diagnosticsMock.mockResolvedValue(snapshot)
  diagnosticsWorkersMock.mockResolvedValue(workers)
  diagnosticsHistoryMock.mockResolvedValue({
    hours: 24,
    points: 240,
    samples: [],
    peaks: {
      cpu_percent: 0,
      load1: 0,
      load5: 0,
      load15: 0,
      memory_percent: 0,
      disk_percent: 0,
      container_cpu_max: 0,
    },
  })
  diagnosticsLogsMock.mockResolvedValue({ service: 'backend', text: '' })
  analyticsMock.mockResolvedValue({
    period: { days: 1, from: '2026-12-19T00:00:00Z', to: '2026-12-19T23:59:59Z' },
    totals: {
      users: 0,
      conversations: 0,
      messages: 0,
      input_tokens: 0,
      output_tokens: 50,
      cost_rub: 0,
    },
    users: [],
    projects: [],
    presets: [],
    models: [],
    daily: [],
  })
})

describe('AdminDiagnosticsView workers block', () => {
  it('shows active/waiting/peak/rejected, limits and the warning', async () => {
    render(<AdminDiagnosticsView />)

    const heading = await screen.findByText(i18n.t('diagnostics.workersTitle'))
    const section = heading.closest('section')
    expect(section).not.toBeNull()
    const block = within(section as HTMLElement)
    expect(block.getByText('2 / 2')).toBeTruthy()
    expect(block.getByText('1')).toBeTruthy()
    expect(block.getByText('4')).toBeTruthy()
    expect(block.getByRole('alert').textContent).toContain(workers.warning)
    expect(block.getByText(/memory: 768 MB/)).toBeTruthy()
    expect(block.getByText(/queue wait: 10 s/)).toBeTruthy()
    expect(diagnosticsWorkersMock).toHaveBeenCalledTimes(1)
  })

  it('refreshes workers together with the rest of diagnostics', async () => {
    render(<AdminDiagnosticsView />)
    expect(await screen.findByText('2 / 2')).toBeTruthy()

    diagnosticsWorkersMock.mockResolvedValue({
      ...workers,
      active: 0,
      waiting: 0,
      rejected: 0,
      warning: null,
    })
    fireEvent.click(screen.getByRole('button', { name: i18n.t('diagnostics.refresh') }))
    await waitFor(() => expect(diagnosticsWorkersMock).toHaveBeenCalledTimes(2))
    expect(diagnosticsMock).toHaveBeenCalledTimes(2)
    expect(await screen.findByText('0 / 2')).toBeTruthy()
  })
})
