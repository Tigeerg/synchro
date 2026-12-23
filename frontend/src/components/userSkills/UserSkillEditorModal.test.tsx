// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Agent, Skill, UserRole, UserSkill } from '../../api/types'
import i18n from '../../i18n'
import { UserSkillEditorModal } from './UserSkillEditorModal'

const importMock = vi.fn()
const createMock = vi.fn()
const updateMock = vi.fn()
const evalMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  userSkillsApi: {
    importSkill: (...args: unknown[]) => importMock(...args),
    create: (...args: unknown[]) => createMock(...args),
    update: (...args: unknown[]) => updateMock(...args),
    evalSkill: (...args: unknown[]) => evalMock(...args),
  },
}))

const AGENTS: Agent[] = [
  { key: 'analyst', name: 'Analyst', description: 'Data analysis', model_tier: 'analysis', skills: [] },
  { key: 'writer', name: 'Writer', description: 'Writing', model_tier: 'fast', skills: [] },
]

const TOOLS: Skill[] = [
  { key: 'web_search', name: 'Web Search', description: 'Search the web', danger: 'safe', input_schema: {} },
  { key: 'run_python', name: 'Run Python', description: 'Run code', danger: 'confirm', input_schema: {} },
]

const USER_ROLES: UserRole[] = [
  { id: 'ur1', key: 'user_analyst', name: 'My analyst', system_prompt: 'Be helpful', skills: ['web_search'] },
]

function skill(overrides: Partial<UserSkill> = {}): UserSkill {
  return {
    id: 'us1',
    key: 'my-skill',
    name: 'Imported Skill',
    description: '',
    role_key: 'analyst',
    user_role_key: null,
    tool_allowlist: ['web_search'],
    enabled: true,
    created_at: '2026-11-14T00:00:00Z',
    ...overrides,
  }
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  importMock.mockReset()
  createMock.mockReset()
  updateMock.mockReset()
  evalMock.mockReset()
})

function renderCreate(): void {
  render(
    <UserSkillEditorModal
      open
      skill={null}
      onClose={() => {}}
      onSaved={() => {}}
      agents={AGENTS}
      skills={TOOLS}
      userRoles={USER_ROLES}
    />,
  )
}

function renderEdit(existing: UserSkill): void {
  render(
    <UserSkillEditorModal
      open
      skill={existing}
      onClose={() => {}}
      onSaved={() => {}}
      agents={AGENTS}
      skills={TOOLS}
      userRoles={USER_ROLES}
    />,
  )
}

describe('UserSkillEditorModal', () => {
  it('renders the paste/URL source toggle and the editor fields in create mode', () => {
    renderCreate()

    expect(screen.getByRole('button', { name: i18n.t('mySkills.sourceModeText') })).toBeTruthy()
    expect(screen.getByRole('button', { name: i18n.t('mySkills.sourceModeUrl') })).toBeTruthy()
    expect(screen.getByRole('button', { name: i18n.t('mySkills.importAction') })).toBeTruthy()
    // The tool allowlist is populated from the catalog.
    expect(screen.getByRole('checkbox', { name: 'Web Search' })).toBeTruthy()
    expect(screen.getByRole('checkbox', { name: 'Run Python' })).toBeTruthy()
  })

  it('submits importSkill with the pasted text and populates the draft', async () => {
    importMock.mockResolvedValue(skill())
    renderCreate()

    fireEvent.change(screen.getByLabelText(i18n.t('mySkills.textLabel'), { selector: 'textarea' }), {
      target: { value: '# My skill\nDo the thing.' },
    })
    fireEvent.click(screen.getByRole('button', { name: i18n.t('mySkills.importAction') }))

    await waitFor(() =>
      expect(importMock).toHaveBeenCalledWith({
        source: 'text',
        text: '# My skill\nDo the thing.',
      }),
    )
    await waitFor(() => {
      expect(
        (screen.getByLabelText(i18n.t('mySkills.nameLabel'), { selector: 'input' }) as HTMLInputElement)
          .value,
      ).toBe('Imported Skill')
    })
    // The import response never includes `instruction_body`, so the body must be
    // seeded from the pasted text the user entered, not from the response.
    expect(
      (
        screen.getByLabelText(i18n.t('mySkills.instructionLabel'), { selector: 'textarea' }) as HTMLTextAreaElement
      ).value,
    ).toBe('# My skill\nDo the thing.')
    // Allowlist reflects the imported skill's tools.
    expect(
      (screen.getByRole('checkbox', { name: 'Web Search' }) as HTMLInputElement).checked,
    ).toBe(true)
  })

  it('submits importSkill with a GitHub URL when the URL mode is active', async () => {
    importMock.mockResolvedValue(skill())
    renderCreate()

    fireEvent.click(screen.getByRole('button', { name: i18n.t('mySkills.sourceModeUrl') }))
    fireEvent.change(screen.getByLabelText(i18n.t('mySkills.urlLabel'), { selector: 'input' }), {
      target: { value: 'https://github.com/x/SKILL.md' },
    })
    fireEvent.click(screen.getByRole('button', { name: i18n.t('mySkills.importAction') }))

    await waitFor(() =>
      expect(importMock).toHaveBeenCalledWith({
        source: 'github_url',
        github_url: 'https://github.com/x/SKILL.md',
      }),
    )
  })

  it('calls update with the imported id and the edited payload on save', async () => {
    updateMock.mockResolvedValue(skill())
    importMock.mockResolvedValue(skill())
    renderCreate()

    fireEvent.change(screen.getByLabelText(i18n.t('mySkills.textLabel'), { selector: 'textarea' }), {
      target: { value: 'Body' },
    })
    fireEvent.click(screen.getByRole('button', { name: i18n.t('mySkills.importAction') }))
    await waitFor(() =>
      expect(
        (screen.getByLabelText(i18n.t('mySkills.nameLabel'), { selector: 'input' }) as HTMLInputElement)
          .value,
      ).toBe('Imported Skill'),
    )

    fireEvent.click(screen.getByRole('button', { name: i18n.t('common.save') }))

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith('us1', {
        name: 'Imported Skill',
        description: '',
        instruction_body: 'Body',
        role_key: 'analyst',
        user_role_key: null,
        tool_allowlist: ['web_search'],
        enabled: true,
      }),
    )
  })

  it('calls create with the chosen role, allowlist and enabled flag when saving from scratch', async () => {
    createMock.mockResolvedValue(skill())
    renderCreate()

    // Fill the fields manually (no import) — the editor is always available.
    fireEvent.change(screen.getByLabelText(i18n.t('mySkills.nameLabel'), { selector: 'input' }), {
      target: { value: 'My hand-made skill' },
    })
    fireEvent.change(
      screen.getByLabelText(i18n.t('mySkills.instructionLabel'), { selector: 'textarea' }),
      { target: { value: 'Instructions here.' } },
    )
    fireEvent.click(screen.getByRole('checkbox', { name: 'Run Python' }))
    const roleSelect = screen.getByLabelText(i18n.t('mySkills.rolePickerLabel'), { selector: 'select' })
    fireEvent.change(roleSelect, { target: { value: 'catalog:analyst' } })
    // Switch the enabled toggle off.
    fireEvent.click(screen.getByLabelText(i18n.t('mySkills.enableLabel')))

    fireEvent.click(screen.getByRole('button', { name: i18n.t('common.save') }))

    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith({
        name: 'My hand-made skill',
        description: '',
        instruction_body: 'Instructions here.',
        role_key: 'analyst',
        user_role_key: null,
        tool_allowlist: ['run_python'],
        enabled: false,
      }),
    )
  })

  it('does not crash when editing a skill without a body and does not send the body on save', async () => {
    // Real backend list items never carry `instruction_body`.
    const existing = skill({ description: 'Editable description' })
    updateMock.mockResolvedValue(existing)
    renderEdit(existing)

    // The body editor is hidden in edit mode; a read-only note is shown instead.
    expect(screen.queryByLabelText(i18n.t('mySkills.instructionLabel'), { selector: 'textarea' })).toBeNull()
    expect(screen.getByText(i18n.t('mySkills.instructionReadOnly'))).toBeTruthy()

    fireEvent.change(
      screen.getByLabelText(i18n.t('mySkills.descriptionLabel'), { selector: 'input' }),
      { target: { value: 'Updated description' } },
    )
    fireEvent.click(screen.getByRole('button', { name: i18n.t('common.save') }))

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith('us1', {
        name: 'Imported Skill',
        description: 'Updated description',
        role_key: 'analyst',
        user_role_key: null,
        tool_allowlist: ['web_search'],
        enabled: true,
      }),
    )
    // The PATCH must NOT carry `instruction_body` (the body is not reloaded).
    const call = updateMock.mock.calls[0] ?? []
    expect(call[1]).not.toHaveProperty('instruction_body')
  })

  it('loads, edits and saves progressive-disclosure resources', async () => {
    const existing = skill({ resources: { 'references/guide.md': 'old body' } })
    updateMock.mockResolvedValue(existing)
    renderEdit(existing)

    const paths = screen.getAllByLabelText(i18n.t('mySkills.resourcePathLabel'), {
      selector: 'input',
    })
    const contents = screen.getAllByLabelText(i18n.t('mySkills.resourceContentLabel'), {
      selector: 'textarea',
    })
    expect((paths[0] as HTMLInputElement).value).toBe('references/guide.md')
    expect((contents[0] as HTMLTextAreaElement).value).toBe('old body')

    fireEvent.click(screen.getByRole('button', { name: i18n.t('mySkills.resourceAdd') }))
    const nextPaths = screen.getAllByLabelText(i18n.t('mySkills.resourcePathLabel'), {
      selector: 'input',
    })
    const nextContents = screen.getAllByLabelText(i18n.t('mySkills.resourceContentLabel'), {
      selector: 'textarea',
    })
    fireEvent.change(nextPaths[1], { target: { value: 'scripts/run.py' } })
    fireEvent.change(nextContents[1], { target: { value: 'print(1)' } })

    fireEvent.click(screen.getByRole('button', { name: i18n.t('common.save') }))
    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith(
        'us1',
        expect.objectContaining({
          resources: { 'references/guide.md': 'old body', 'scripts/run.py': 'print(1)' },
        }),
      ),
    )
  })

  it('rejects invalid resource paths before saving', async () => {
    const existing = skill()
    renderEdit(existing)
    fireEvent.click(screen.getByRole('button', { name: i18n.t('mySkills.resourceAdd') }))
    const paths = screen.getAllByLabelText(i18n.t('mySkills.resourcePathLabel'), {
      selector: 'input',
    })
    const contents = screen.getAllByLabelText(i18n.t('mySkills.resourceContentLabel'), {
      selector: 'textarea',
    })
    fireEvent.change(paths[0], { target: { value: 'other/guide.md' } })
    fireEvent.change(contents[0], { target: { value: 'text' } })

    fireEvent.click(screen.getByRole('button', { name: i18n.t('common.save') }))
    expect(updateMock).not.toHaveBeenCalled()
    expect(screen.getByRole('alert').textContent).toBe(i18n.t('mySkills.resourcesInvalid'))
  })

  it('runs the with/without eval and shows comparison metrics', async () => {
    evalMock.mockResolvedValue({
      skill_id: 'us1',
      used_draft: false,
      metrics: {
        total: 1,
        with_passed: 1,
        without_passed: 0,
        with_pass_rate: 1,
        without_pass_rate: 0,
        delta: 1,
        with_input_tokens: 10,
        without_input_tokens: 10,
        with_output_tokens: 5,
        without_output_tokens: 5,
        cost_rub: 0.01,
      },
      cases: [
        {
          prompt: 'Проверь расходы',
          expect: ['суммы'],
          avoid: [],
          with_skill: {
            output: 'Суммы проверены',
            passed: true,
            matched: ['суммы'],
            missing: [],
            avoided: [],
            input_tokens: 10,
            output_tokens: 5,
            cost_rub: 0.01,
          },
          without_skill: {
            output: 'Нет',
            passed: false,
            matched: [],
            missing: ['суммы'],
            avoided: [],
            input_tokens: 10,
            output_tokens: 5,
            cost_rub: 0,
          },
        },
      ],
    })
    renderEdit(skill())

    fireEvent.change(screen.getByLabelText(i18n.t('mySkills.evalCasePrompt'), { selector: 'input' }), {
      target: { value: 'Проверь расходы' },
    })
    fireEvent.change(screen.getByLabelText(i18n.t('mySkills.evalCaseExpect'), { selector: 'input' }), {
      target: { value: 'суммы' },
    })
    fireEvent.click(screen.getByRole('button', { name: i18n.t('mySkills.evalRun') }))

    await waitFor(() =>
      expect(evalMock).toHaveBeenCalledWith('us1', {
        cases: [{ prompt: 'Проверь расходы', expect: ['суммы'], avoid: [] }],
        resources: {},
        instruction_body: undefined,
      }),
    )
    expect(await screen.findByText(/100%/)).toBeTruthy()
    expect(screen.getByText(/\+100 п\.п\./)).toBeTruthy()
  })

  it('blocks saving in create mode when the instruction body is empty', async () => {
    createMock.mockResolvedValue(skill())
    renderCreate()

    fireEvent.change(screen.getByLabelText(i18n.t('mySkills.nameLabel'), { selector: 'input' }), {
      target: { value: 'No body skill' },
    })

    // The save button is disabled while the (required) body is empty, so Create
    // is never called.
    const saveButton = screen.getByRole('button', { name: i18n.t('common.save') }) as HTMLButtonElement
    expect(saveButton.disabled).toBe(true)
    fireEvent.click(saveButton)
    expect(createMock).not.toHaveBeenCalled()
  })
})