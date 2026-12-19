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

  it('renders readable argument rows and keeps raw JSON in a closed details block', async () => {
    await i18n.changeLanguage('en')
    render(
      <ToolConfirmDialog
        open
        skill="delete_file"
        summary="Delete file"
        arguments={{
          path: 'docs/report.txt',
          operation: 'delete',
          confirm: true,
          __internal: 'secret',
        }}
        onApprove={() => {}}
        onReject={() => {}}
      />,
    )
    expect(screen.getByText(i18n.t('chat.toolArgFile'))).toBeTruthy()
    expect(screen.getByText('docs/report.txt')).toBeTruthy()
    expect(screen.getByText(i18n.t('chat.toolArgOperation'))).toBeTruthy()
    expect(screen.getByText('delete')).toBeTruthy()
    expect(screen.queryByText(/"confirm"/)).toBeNull()
    expect(screen.queryByText(/__internal/)).toBeNull()
    expect(screen.queryByText('secret')).toBeNull()

    const details = screen
      .getByText(i18n.t('chat.toolConfirmDetails'))
      .closest('details') as HTMLDetailsElement
    expect(details).not.toBeNull()
    expect(details.open).toBe(false)
    expect(details.textContent).toContain('"path": "docs/report.txt"')
  })

  it('shows allow-in-this-turn button with hint and disables it while loading', async () => {
    await i18n.changeLanguage('en')
    const onApproveTurn = vi.fn()
    const { rerender } = render(
      <ToolConfirmDialog
        open
        skill="create_project"
        summary="Create project"
        tempAllowMinutes={45}
        onApproveTurn={onApproveTurn}
        onApprove={() => {}}
        onReject={() => {}}
      />,
    )
    const button = screen.getByRole('button', {
      name: i18n.t('chat.toolConfirmAllowTurn'),
    })
    expect(button.getAttribute('title')).toContain('45')
    expect(
      screen.getByText(i18n.t('chat.toolConfirmAllowTurnHint', { minutes: 45 })),
    ).toBeTruthy()
    fireEvent.click(button)
    expect(onApproveTurn).toHaveBeenCalledTimes(1)

    rerender(
      <ToolConfirmDialog
        open
        skill="create_project"
        summary="Create project"
        loading
        onApproveTurn={onApproveTurn}
        onApprove={() => {}}
        onReject={() => {}}
      />,
    )
    expect(
      (
        screen.getByRole('button', {
          name: i18n.t('chat.toolConfirmAllowTurn'),
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(true)
  })

  it('shows the actual failed result and closes a terminal card', () => {
    const onDismiss = vi.fn()
    const onApprove = vi.fn()
    const onReject = vi.fn()
    render(
      <ToolConfirmDialog
        open
        skill="delete_file"
        summary="Удалить файл"
        status="failed"
        result="storage is unavailable"
        detail="traceback..."
        error={null}
        onApprove={onApprove}
        onReject={onReject}
        onDismiss={onDismiss}
      />,
    )

    expect(screen.getByText('Ошибка выполнения')).toBeTruthy()
    expect(screen.getByText('storage is unavailable')).toBeTruthy()
    expect(screen.getByText('traceback...')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Подтвердить' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Закрыть' }))
    expect(onDismiss).toHaveBeenCalledTimes(1)
  })

  it('shows a confirmation error without hiding the pending decision', () => {
    render(
      <ToolConfirmDialog
        open
        skill="delete_file"
        summary="Удалить файл"
        error="network lost"
        onApprove={() => {}}
        onReject={() => {}}
      />,
    )

    expect(screen.getByText(/network lost/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Подтвердить' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Отклонить' })).toBeTruthy()
  })

  it('treats an unknown result as terminal and never offers approve', () => {
    const onDismiss = vi.fn()
    render(
      <ToolConfirmDialog
        open
        skill="ssh_run"
        summary="Перезапустить сервис"
        status="unknown"
        result="результат неизвестен"
        onApprove={() => {}}
        onReject={() => {}}
        onDismiss={onDismiss}
      />,
    )

    expect(screen.getByText('Результат неизвестен')).toBeTruthy()
    expect(screen.getByText(/не запускается/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Подтвердить' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Закрыть' }))
    expect(onDismiss).toHaveBeenCalledTimes(1)
  })

  it('shows allow-for-project/chat buttons and calls onApproveRemember', () => {
    const projectRemember = vi.fn()
    const { unmount } = render(
      <ToolConfirmDialog
        open
        skill="create_project"
        summary="action"
        rememberScope="project"
        onApproveRemember={projectRemember}
        onApprove={() => {}}
        onReject={() => {}}
      />,
    )
    fireEvent.click(
      screen.getByRole('button', { name: i18n.t('chat.toolConfirmAllowProject') }),
    )
    expect(projectRemember).toHaveBeenCalledTimes(1)
    unmount()

    const chatRemember = vi.fn()
    render(
      <ToolConfirmDialog
        open
        skill="create_project"
        summary="action"
        rememberScope="conversation"
        onApproveRemember={chatRemember}
        onApprove={() => {}}
        onReject={() => {}}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: i18n.t('chat.toolConfirmAllowChat') }))
    expect(chatRemember).toHaveBeenCalledTimes(1)
    expect(
      screen.queryByRole('button', { name: i18n.t('chat.toolConfirmAllowProject') }),
    ).toBeNull()
  })

  it('hides remember buttons without scope, in terminal states and when disabled', () => {
    const { rerender } = render(
      <ToolConfirmDialog
        open
        skill="create_project"
        onApprove={() => {}}
        onReject={() => {}}
      />,
    )
    expect(
      screen.queryByRole('button', { name: i18n.t('chat.toolConfirmAllowProject') }),
    ).toBeNull()
    expect(screen.queryByRole('button', { name: i18n.t('chat.toolConfirmAllowChat') })).toBeNull()

    rerender(
      <ToolConfirmDialog
        open
        skill="create_project"
        rememberScope="project"
        remembering
        onApproveRemember={() => {}}
        onApprove={() => {}}
        onReject={() => {}}
      />,
    )
    expect(
      (screen.getByRole('button', {
        name: i18n.t('chat.toolConfirmAllowProject'),
      }) as HTMLButtonElement).disabled,
    ).toBe(true)

    rerender(
      <ToolConfirmDialog
        open
        skill="create_project"
        status="approved"
        rememberScope="project"
        onApproveRemember={() => {}}
        onApprove={() => {}}
        onReject={() => {}}
        onDismiss={() => {}}
      />,
    )
    expect(
      screen.queryByRole('button', { name: i18n.t('chat.toolConfirmAllowProject') }),
    ).toBeNull()
  })

  it('shows an executing card without decision buttons', () => {
    render(
      <ToolConfirmDialog
        open
        skill="ssh_run"
        summary="Перезапустить сервис"
        status="executing"
        onApprove={() => {}}
        onReject={() => {}}
      />,
    )

    expect(screen.queryByRole('button', { name: 'Подтвердить' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Отклонить' })).toBeNull()
    expect(screen.getAllByText('Выполняется…').length).toBeGreaterThan(0)
  })
})
