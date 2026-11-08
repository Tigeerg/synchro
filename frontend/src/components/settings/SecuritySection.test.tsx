// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { ApiError } from '../../api/errors'
import { SecuritySection, validatePasswordChange } from './SecuritySection'

const changePasswordMock = vi.fn()
const writeTokensMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  authApi: {
    changePassword: (...args: unknown[]) => changePasswordMock(...args),
  },
}))

vi.mock('../../auth/tokens', () => ({
  writeTokens: (...args: unknown[]) => writeTokensMock(...args),
}))

const tokens = {
  access_token: 'new-access',
  refresh_token: 'new-refresh',
  token_type: 'bearer' as const,
  expires_in: 3600,
}

async function fillForm(current = 'old-pass', next = 'new-pass-123', confirm = 'new-pass-123') {
  fireEvent.change(screen.getByLabelText('Current password'), {
    target: { value: current },
  })
  fireEvent.change(screen.getByLabelText('New password'), {
    target: { value: next },
  })
  fireEvent.change(screen.getByLabelText('Repeat new password'), {
    target: { value: confirm },
  })
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  changePasswordMock.mockReset()
  writeTokensMock.mockReset()
})

describe('validatePasswordChange', () => {
  it('flags a new password shorter than 8 characters', () => {
    expect(validatePasswordChange('short', 'short')).toEqual({
      short: true,
      mismatch: false,
    })
  })

  it('flags a mismatch between new and repeated passwords', () => {
    expect(validatePasswordChange('long-password', 'different')).toEqual({
      short: false,
      mismatch: true,
    })
  })

  it('passes when the new password is long enough and matches', () => {
    expect(validatePasswordChange('good-password-123', 'good-password-123')).toEqual({
      short: false,
      mismatch: false,
    })
  })
})

describe('SecuritySection', () => {
  it('submits the payload and adopts the new tokens on success, then clears the form', async () => {
    changePasswordMock.mockResolvedValue(tokens)
    render(<SecuritySection />)
    await fillForm()

    fireEvent.click(screen.getByRole('button', { name: 'Change password' }))

    await waitFor(() => expect(changePasswordMock).toHaveBeenCalledTimes(1))
    expect(changePasswordMock).toHaveBeenCalledWith({
      current_password: 'old-pass',
      new_password: 'new-pass-123',
    })
    expect(writeTokensMock).toHaveBeenCalledWith(tokens)
    expect(screen.getByText('Password changed. Use the new password next time you sign in.')).toBeTruthy()

    expect((screen.getByLabelText('Current password') as HTMLInputElement).value).toBe('')
    expect((screen.getByLabelText('New password') as HTMLInputElement).value).toBe('')
    expect((screen.getByLabelText('Repeat new password') as HTMLInputElement).value).toBe('')
  })

  it('shows a clear error when the current password is wrong', async () => {
    changePasswordMock.mockRejectedValue(new ApiError('bad current password', 400))
    render(<SecuritySection />)
    await fillForm()

    fireEvent.click(screen.getByRole('button', { name: 'Change password' }))

    expect(await screen.findByText('The current password is incorrect.')).toBeTruthy()
    expect(writeTokensMock).not.toHaveBeenCalled()
  })

  it('shows a human-readable message on a network failure', async () => {
    changePasswordMock.mockRejectedValue(new TypeError('Failed to fetch'))
    render(<SecuritySection />)
    await fillForm()

    fireEvent.click(screen.getByRole('button', { name: 'Change password' }))

    expect(await screen.findByText('No connection to the server. Check your internet and try again.')).toBeTruthy()
  })

  it('does not call the API when validation fails', async () => {
    render(<SecuritySection />)
    await fillForm('old-pass', 'short', 'different')

    fireEvent.click(screen.getByRole('button', { name: 'Change password' }))

    expect(await screen.findByText('The new password must be at least 8 characters long.')).toBeTruthy()
    expect(screen.getByText('Passwords do not match.')).toBeTruthy()
    expect(changePasswordMock).not.toHaveBeenCalled()
  })
})
