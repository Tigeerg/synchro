// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { ResetPasswordDialog } from './ResetPasswordDialog'

const resetPasswordMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  adminApi: {
    resetPassword: (...args: unknown[]) => resetPasswordMock(...args),
  },
}))

function renderDialog(open = true): void {
  render(
    <ResetPasswordDialog
      open={open}
      onClose={() => undefined}
      userId="u1"
      email="a@example.com"
    />,
  )
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  resetPasswordMock.mockReset()
})

describe('ResetPasswordDialog', () => {
  it('defaults to generation and shows the returned password once', async () => {
    resetPasswordMock.mockResolvedValue({ email: 'a@example.com', password: 'gen-pass-123' })
    renderDialog()

    fireEvent.click(screen.getByRole('radio', { name: 'Generate automatically' }))
    fireEvent.click(screen.getByRole('button', { name: 'Reset password' }))

    await waitFor(() => expect(resetPasswordMock).toHaveBeenCalledTimes(1))
    expect(resetPasswordMock).toHaveBeenCalledWith('u1', {})

    expect(await screen.findByText('Password for «a@example.com» has been reset')).toBeTruthy()
    expect(screen.getByText('gen-pass-123')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Copy' })).toBeTruthy()
  })

  it('rejects a custom password shorter than 10 chars without calling the API', async () => {
    renderDialog()

    fireEvent.click(screen.getByRole('radio', { name: 'Set my own password' }))
    fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'short' } })
    fireEvent.click(screen.getByRole('button', { name: 'Reset password' }))

    expect(await screen.findByText('Password must be at least 10 characters long.')).toBeTruthy()
    expect(resetPasswordMock).not.toHaveBeenCalled()
  })

  it('sends a valid custom password', async () => {
    resetPasswordMock.mockResolvedValue({ email: 'a@example.com', password: 'my-pass-123' })
    renderDialog()

    fireEvent.click(screen.getByRole('radio', { name: 'Set my own password' }))
    fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'my-pass-123' } })
    fireEvent.click(screen.getByRole('button', { name: 'Reset password' }))

    await waitFor(() => expect(resetPasswordMock).toHaveBeenCalledTimes(1))
    expect(resetPasswordMock).toHaveBeenCalledWith('u1', { new_password: 'my-pass-123' })
    expect(await screen.findByText('my-pass-123')).toBeTruthy()
  })

  it('renders nothing when closed', () => {
    const { container } = render(
      <ResetPasswordDialog open={false} onClose={() => undefined} userId="u1" email="a@example.com" />,
    )
    expect(container.textContent).toBe('')
  })
})