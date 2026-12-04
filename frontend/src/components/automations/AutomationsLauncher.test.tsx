// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi, type Mock } from 'vitest'
import i18n from '../../i18n'
import { ApiError } from '../../api/errors'
import { automationsApi } from '../../api/endpoints'
import { resetAutomationsAvailability } from './automationAvailability'
import { AutomationsLauncher } from './AutomationsLauncher'

vi.mock('../../api/endpoints', () => ({
  automationsApi: {
    list: vi.fn(),
    listForConversation: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    remove: vi.fn(),
  },
}))

const listForConversation = automationsApi.listForConversation as unknown as Mock

describe('AutomationsLauncher', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    resetAutomationsAvailability()
    vi.clearAllMocks()
    listForConversation.mockResolvedValue([])
  })

  it('renders the button once the feature is available and opens the panel', async () => {
    render(<AutomationsLauncher conversationId="c1" />)
    const button = await screen.findByRole('button', { name: 'Scheduled' })
    expect(listForConversation).toHaveBeenCalledTimes(1)

    fireEvent.click(button)
    expect(await screen.findByRole('dialog')).toBeTruthy()
    // The panel fetches its own (fresh) list when opened.
    await waitFor(() => expect(listForConversation).toHaveBeenCalledTimes(2))
  })

  it('hides the button on 404 and does not probe again this session', async () => {
    listForConversation.mockRejectedValue(new ApiError('disabled', 404))
    const first = render(<AutomationsLauncher conversationId="c1" />)
    await waitFor(() => expect(listForConversation).toHaveBeenCalledTimes(1))
    expect(screen.queryByRole('button', { name: 'Scheduled' })).toBeNull()
    expect(screen.queryByRole('alert')).toBeNull()

    // A second mount (e.g. another chat) uses the cached decision, no request.
    first.unmount()
    render(<AutomationsLauncher conversationId="c2" />)
    await Promise.resolve()
    expect(listForConversation).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('button', { name: 'Scheduled' })).toBeNull()
  })

  it('caches availability so switching chats does not re-probe', async () => {
    const first = render(<AutomationsLauncher conversationId="c1" />)
    await screen.findByRole('button', { name: 'Scheduled' })
    expect(listForConversation).toHaveBeenCalledTimes(1)

    first.unmount()
    render(<AutomationsLauncher conversationId="c2" />)
    await screen.findByRole('button', { name: 'Scheduled' })
    expect(listForConversation).toHaveBeenCalledTimes(1)
  })
})
