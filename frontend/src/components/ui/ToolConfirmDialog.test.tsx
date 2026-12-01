// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { ToolConfirmDialog } from './ToolConfirmDialog'

describe('ToolConfirmDialog', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('ru')
  })

  it('shows the tool name, arguments JSON and calls approve/reject', () => {
    const onApprove = vi.fn()
    const onReject = vi.fn()
    render(
      <ToolConfirmDialog
        open
        skill="create_project"
        summary="Создать проект"
        arguments={{ name: 'Demo', preset: 'business_documents', confirm: false }}
        onApprove={onApprove}
        onReject={onReject}
      />,
    )

    // Tool name and summary are visible.
    expect(screen.getByText('create_project')).toBeTruthy()
    expect(screen.getByText('Создать проект')).toBeTruthy()
    // Pretty JSON arguments are rendered; the scaffolding `confirm` flag is hidden.
    expect(screen.getByText(/"name": "Demo"/)).toBeTruthy()
    expect(screen.queryByText(/"confirm"/)).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Подтвердить' }))
    expect(onApprove).toHaveBeenCalledTimes(1)

    fireEvent.click(screen.getByRole('button', { name: 'Отклонить' }))
    expect(onReject).toHaveBeenCalledTimes(1)
  })
})
