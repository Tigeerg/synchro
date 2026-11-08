// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { AgentTask, DeviceKey } from '../../api/types'
import { DevicesSection } from './DevicesSection'
import { parseCommandToArgv } from './AgentTasksPanel'

const listDevicesMock = vi.fn()
const createDeviceMock = vi.fn()
const revokeDeviceMock = vi.fn()
const listTasksMock = vi.fn()
const createTaskMock = vi.fn()
const cancelTaskMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  devicesApi: {
    list: (...args: unknown[]) => listDevicesMock(...args),
    create: (...args: unknown[]) => createDeviceMock(...args),
    revoke: (...args: unknown[]) => revokeDeviceMock(...args),
  },
  agentApi: {
    listTasks: (...args: unknown[]) => listTasksMock(...args),
    createTask: (...args: unknown[]) => createTaskMock(...args),
    getTask: vi.fn(),
    cancelTask: (...args: unknown[]) => cancelTaskMock(...args),
  },
}))

const device: DeviceKey = {
  id: 'dev-1',
  name: 'home pc',
  key_prefix: 'sk_agent_ab',
  last_used_at: null,
  created_at: '2026-01-01T00:00:00Z',
}

const activeTask: AgentTask = {
  id: 'task-1',
  device_id: 'dev-1',
  kind: 'run',
  argv: ['git', 'status'],
  cwd: null,
  timeout_seconds: 60,
  status: 'running',
  exit_code: null,
  output: null,
  error: null,
  created_at: '2026-11-08T10:00:00Z',
  updated_at: '2026-11-08T10:00:05Z',
}

const doneTask: AgentTask = {
  ...activeTask,
  id: 'task-2',
  argv: ['ls'],
  status: 'ok',
  exit_code: 0,
  output: 'docs README.md',
  updated_at: '2026-11-08T10:01:00Z',
}

async function renderWithDevice(): Promise<void> {
  listDevicesMock.mockResolvedValue({ items: [device] })
  listTasksMock.mockResolvedValue({ items: [activeTask, doneTask] })
  render(<DevicesSection />)
  await waitFor(() => expect(screen.getByText('home pc')).toBeTruthy())
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  listDevicesMock.mockReset()
  createDeviceMock.mockReset()
  revokeDeviceMock.mockReset()
  listTasksMock.mockReset()
  createTaskMock.mockReset()
  cancelTaskMock.mockReset()
})

describe('parseCommandToArgv', () => {
  it('splits a command string into argv, ignoring empty tokens', () => {
    expect(parseCommandToArgv('git status')).toEqual(['git', 'status'])
    expect(parseCommandToArgv('  npm   run  build ')).toEqual(['npm', 'run', 'build'])
    expect(parseCommandToArgv('   ')).toEqual([])
  })
})

describe('DevicesSection device management', () => {
  it('shows the created key exactly once when a device is added', async () => {
    listDevicesMock.mockResolvedValue({ items: [] })
    createDeviceMock.mockResolvedValue({
      device: { ...device, id: 'dev-2', key_prefix: 'sk_agent_xy' },
      key: 'sk_agent_xyS3cr3t',
    })
    render(<DevicesSection />)
    await waitFor(() => expect(screen.getByText('No devices yet. Add one to connect the agent on your PC.')).toBeTruthy())

    fireEvent.click(screen.getByRole('button', { name: 'Add device' }))
    const nameInput = screen.getByLabelText('Device name') as HTMLInputElement
    fireEvent.change(nameInput, { target: { value: 'kitchen' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create device' }))

    await waitFor(() =>
      expect(screen.getByText('sk_agent_xyS3cr3t')).toBeTruthy(),
    )
    expect(createDeviceMock).toHaveBeenCalledWith('kitchen')
  })

  it('lists devices and selects one to reveal its tasks', async () => {
    await renderWithDevice()
    fireEvent.click(screen.getByRole('button', { name: /Select home pc/ }))

    await waitFor(() => expect(screen.getByText('Agent tasks')).toBeTruthy())
    expect(listTasksMock).toHaveBeenCalledWith('dev-1', 50, expect.anything())
  })
})

describe('DevicesSection agent tasks', () => {
  it('shows the task list and cancels an active task after confirmation', async () => {
    await renderWithDevice()
    fireEvent.click(screen.getByRole('button', { name: /Select home pc/ }))
    await waitFor(() => expect(screen.getByText('git status')).toBeTruthy())

    // Two cancel buttons: one per active task ("Cancel task" text + aria). Click the visible one.
    const cancelButton = screen.getByRole('button', { name: 'Cancel task' })
    fireEvent.click(cancelButton)
    await waitFor(() => expect(screen.getByText('Cancel task?')).toBeTruthy())
    const dialog = screen.getByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel task' }))

    await waitFor(() => expect(cancelTaskMock).toHaveBeenCalledWith('task-1'))
  })

  it('expands a finished task to show output and exit code', async () => {
    await renderWithDevice()
    fireEvent.click(screen.getByRole('button', { name: /Select home pc/ }))
    await waitFor(() => expect(screen.getByText('git status')).toBeTruthy())

    fireEvent.click(screen.getByRole('button', { name: /Expand details of .*ls/ }))
    await waitFor(() => expect(screen.getByText('docs README.md')).toBeTruthy())
    expect(screen.getByText('0')).toBeTruthy()
  })

  it('builds the argv from the command field and sends timeout/cwd', async () => {
    createTaskMock.mockResolvedValue(activeTask)
    await renderWithDevice()
    fireEvent.click(screen.getByRole('button', { name: /Select home pc/ }))
    await waitFor(() => expect(screen.getByText('Agent tasks')).toBeTruthy())

    const command = screen.getByLabelText('Command') as HTMLInputElement
    fireEvent.change(command, { target: { value: '  npm  run  build ' } })
    const timeout = screen.getByLabelText(/Timeout/) as HTMLInputElement
    fireEvent.change(timeout, { target: { value: '120' } })

    fireEvent.click(screen.getByRole('button', { name: 'Run' }))

    await waitFor(() => expect(createTaskMock).toHaveBeenCalledTimes(1))
    const payload = createTaskMock.mock.calls[0]?.[0]
    expect(payload).toMatchObject({
      device_id: 'dev-1',
      argv: ['npm', 'run', 'build'],
      cwd: null,
      timeout_seconds: 120,
    })
  })
})