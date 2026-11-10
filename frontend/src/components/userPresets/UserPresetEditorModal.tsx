import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { userPresetsApi, userRolesApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  Agent,
  Model,
  Preset,
  Skill,
  UserPreset,
  UserPresetRoleInput,
  UserRole,
} from '../../api/types'
import { cn } from '../../lib/cn'
import { isUserPresetDraftValid, roleOverridesToText, textToRoleOverrides } from '../../lib/userPresets'
import { Button } from '../ui/Button'
import { CopyIcon, PlusIcon, TrashIcon, UserIcon } from '../ui/Icons'
import { Input, Textarea, controlClassName } from '../ui/Input'
import { Modal } from '../ui/Modal'

interface RoleDraft {
  uid: string
  kind: 'catalog' | 'custom'
  roleKey: string | null
  custom: {
    userRoleId: string | null
    name: string
    prompt: string
    skills: string[]
  } | null
  model: string | null
  extraSkills: string[]
  overrides: string
}

interface UserPresetEditorModalProps {
  open: boolean
  onClose: () => void
  /** Built-in preset being duplicated, or null to create from scratch. */
  basePreset: Preset | null
  /** Existing user preset being edited. Mutually exclusive with basePreset. */
  preset: UserPreset | null
  agents: Agent[]
  skills: Skill[]
  models: Model[]
  userRoles: UserRole[]
  /** Called after a successful save so callers can refresh their lists. */
  onSaved: () => void
}

function makeUid(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `role-${Date.now()}-${Math.random().toString(36).slice(2)}`
}

function customRoleDraft(userRole: UserRole): RoleDraft {
  return {
    uid: makeUid(),
    kind: 'custom',
    roleKey: null,
    custom: {
      userRoleId: userRole.id,
      name: userRole.name,
      prompt: userRole.system_prompt,
      skills: userRole.skills,
    },
    model: null,
    extraSkills: [],
    overrides: '',
  }
}

function catalogRoleDraft(agentKey: string): RoleDraft {
  return {
    uid: makeUid(),
    kind: 'catalog',
    roleKey: agentKey,
    custom: null,
    model: null,
    extraSkills: [],
    overrides: '',
  }
}

/**
 * Editor for a user's own preset (step 2.3). It never shows or sends the built-in
 * base instructions: duplicating a built-in preset only copies its public fields
 * (`base_preset_key` + default role keys); the server assembles the final prompt.
 */
export function UserPresetEditorModal({
  open,
  onClose,
  basePreset,
  preset,
  agents,
  skills,
  models,
  userRoles,
  onSaved,
}: UserPresetEditorModalProps): JSX.Element | null {
  const { t } = useTranslation()
  // The add-role dropdown always offers the whole catalog; duplicating a built-in
  // only prefills its default roles (editable), it never shows base instructions.
  const catalogRoleOptions = useMemo(() => agents, [agents])

  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [overrideInstructions, setOverrideInstructions] = useState('')
  const [replaceInstructions, setReplaceInstructions] = useState(false)
  const [roles, setRoles] = useState<RoleDraft[]>([])
  const [addRoleKey, setAddRoleKey] = useState('')
  const [addCustomPrompt, setAddCustomPrompt] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Initialize the draft only when the modal opens (not on every catalog/roles
  // refresh): re-running while editing would wipe the user's unsaved changes.
  useEffect(() => {
    if (!open) {
      return
    }
    setError(null)
    setSaving(false)
    setAddRoleKey('')
    setAddCustomPrompt('')
    if (preset) {
      setName(preset.name)
      setDescription(preset.description)
      setOverrideInstructions(preset.override_instructions)
      setReplaceInstructions(preset.replace_instructions)
      setRoles(
        preset.roles.map((role) => {
          if (role.user_role_key) {
            const userRole = userRoles.find((item) => item.key === role.user_role_key)
            const draft = userRole ? customRoleDraft(userRole) : {
              uid: makeUid(),
              kind: 'custom' as const,
              roleKey: null,
              custom: {
                userRoleId: null,
                name: role.user_role_key,
                prompt: '',
                skills: [],
              },
              model: role.model ?? null,
              extraSkills: role.extra_skills ?? [],
              overrides: roleOverridesToText(role.overrides),
            }
            return {
              ...draft,
              model: role.model ?? null,
              extraSkills: role.extra_skills ?? [],
              overrides: roleOverridesToText(role.overrides),
            }
          }
          return {
            uid: makeUid(),
            kind: 'catalog' as const,
            roleKey: role.role_key,
            custom: null,
            model: role.model ?? null,
            extraSkills: role.extra_skills ?? [],
            overrides: roleOverridesToText(role.overrides),
          }
        }),
      )
      return
    }
    if (basePreset) {
      setName(basePreset.name)
      setDescription(basePreset.description)
      setOverrideInstructions('')
      setReplaceInstructions(false)
      setRoles(basePreset.default_agent_keys.map((key) => catalogRoleDraft(key)))
      return
    }
    setName('')
    setDescription('')
    setOverrideInstructions('')
    setReplaceInstructions(false)
    setRoles([])
    // eslint-disable-next-line react-hooks/exhaustive-deps -- intentional: see comment above
  }, [open])

  function updateRole(uid: string, patch: Partial<RoleDraft>): void {
    setRoles((current) => current.map((role) => (role.uid === uid ? { ...role, ...patch } : role)))
  }

  function addCatalogRole(): void {
    if (!addRoleKey) {
      return
    }
    if (roles.some((role) => role.kind === 'catalog' && role.roleKey === addRoleKey)) {
      setAddRoleKey('')
      return
    }
    setRoles((current) => [...current, catalogRoleDraft(addRoleKey)])
    setAddRoleKey('')
  }

  function startCustomRole(): void {
    const prompt = addCustomPrompt.trim()
    if (!prompt) {
      return
    }
    const name = prompt.split('\n', 1)[0]?.trim().slice(0, 40) || t('userPresets.untitledRole')
    setRoles((current) => [
      ...current,
      {
        uid: makeUid(),
        kind: 'custom',
        roleKey: null,
        custom: { userRoleId: null, name, prompt, skills: [] },
        model: null,
        extraSkills: [],
        overrides: '',
      },
    ])
    setAddCustomPrompt('')
  }

  function removeRole(uid: string): void {
    setRoles((current) => current.filter((role) => role.uid !== uid))
  }

  function toggleSkill(role: RoleDraft, skillKey: string): void {
    const has = role.extraSkills.includes(skillKey)
    updateRole(role.uid, {
      extraSkills: has
        ? role.extraSkills.filter((key) => key !== skillKey)
        : [...role.extraSkills, skillKey],
    })
  }

  const valid = isUserPresetDraftValid(name, overrideInstructions)

  async function handleSave(): Promise<void> {
    if (saving || !valid) {
      return
    }
    setSaving(true)
    setError(null)
    try {
      const roleInputs: UserPresetRoleInput[] = []
      for (const [index, role] of roles.entries()) {
        let userRoleKey: string | null | undefined = null
        if (role.kind === 'custom' && role.custom) {
          const { name: roleName, prompt, skills } = role.custom
          const trimmedPrompt = prompt.trim()
          if (!trimmedPrompt || !roleName.trim()) {
            continue
          }
          if (role.custom.userRoleId) {
            const updated = await userRolesApi.update(role.custom.userRoleId, {
              name: roleName.trim(),
              system_prompt: trimmedPrompt,
              skills,
            })
            userRoleKey = updated.key
          } else {
            const created = await userRolesApi.create({
              name: roleName.trim(),
              system_prompt: trimmedPrompt,
              skills,
            })
            userRoleKey = created.key
          }
        }
        roleInputs.push({
          role_key: role.kind === 'catalog' ? role.roleKey : null,
          user_role_key: userRoleKey ?? null,
          extra_skills: role.extraSkills,
          overrides: textToRoleOverrides(role.overrides),
          model: role.model || null,
          position: index,
          enabled: true,
        })
      }
      const basePresetKey = preset ? preset.base_preset_key : (basePreset?.key ?? null)
      if (preset) {
        await userPresetsApi.update(preset.id, {
          name: name.trim(),
          description: description.trim(),
          override_instructions: overrideInstructions.trim(),
          replace_instructions: replaceInstructions,
          roles: roleInputs,
        })
      } else {
        await userPresetsApi.create({
          name: name.trim(),
          description: description.trim(),
          ...(basePresetKey ? { base_preset_key: basePresetKey } : {}),
          override_instructions: overrideInstructions.trim(),
          replace_instructions: replaceInstructions,
          roles: roleInputs,
        })
      }
      onSaved()
      onClose()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setSaving(false)
    }
  }

  const editing = Boolean(preset)
  const baseLabel = preset
    ? preset.base_preset_key
    : basePreset
      ? basePreset.key
      : null

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={editing ? t('userPresets.editTitle') : t('userPresets.createTitle')}
      description={
        editing
          ? t('userPresets.editDescription')
          : t('userPresets.createDescription')
      }
      size="lg"
      footer={
        <>
          {error ? (
            <p role="alert" className="mr-auto max-w-[60%] text-sm text-red-300">
              {error}
            </p>
          ) : null}
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            {t('common.cancel')}
          </Button>
          <Button
            onClick={() => void handleSave()}
            disabled={!valid || saving}
            loading={saving}
            aria-busy={saving}
          >
            {t('common.save')}
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        <div className="grid gap-4 sm:grid-cols-2">
          <Input
            label={t('userPresets.nameLabel')}
            value={name}
            onChange={(event) => setName(event.target.value)}
            maxLength={120}
            placeholder={t('userPresets.namePlaceholder')}
          />
          <Input
            label={t('userPresets.descriptionLabel')}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            maxLength={500}
            placeholder={t('userPresets.descriptionPlaceholder')}
          />
        </div>

        {baseLabel ? (
          <p className="rounded-xl border border-line bg-elevated/[0.06] px-3 py-2 text-xs text-content-muted">
            {t('userPresets.basedOn', { preset: baseLabel })}
          </p>
        ) : null}

        <div className="space-y-2">
          <div className="flex items-center justify-between gap-2">
            <label
              htmlFor="user-preset-override"
              className="block text-sm font-medium text-content"
            >
              {t('userPresets.overrideLabel')}
            </label>
            <label className="flex items-center gap-2 text-xs text-content-muted">
              <input
                type="checkbox"
                checked={replaceInstructions}
                onChange={(event) => setReplaceInstructions(event.target.checked)}
                className="h-4 w-4 rounded border-line text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
              {t('userPresets.replaceToggle')}
            </label>
          </div>
          <Textarea
            id="user-preset-override"
            value={overrideInstructions}
            onChange={(event) => setOverrideInstructions(event.target.value)}
            maxLength={4000}
            rows={4}
            placeholder={t('userPresets.overridePlaceholder')}
            hint={t('userPresets.overrideHint')}
          />
          <p className="text-right text-[11px] tabular-nums text-content-muted">
            {overrideInstructions.length}/4000
          </p>
        </div>

        <div className="space-y-3">
          <h3 className="text-sm font-medium text-content">{t('userPresets.rolesTitle')}</h3>
          {roles.length === 0 ? (
            <p className="text-sm text-content-muted">{t('userPresets.rolesEmpty')}</p>
          ) : (
            <div className="space-y-3">
              {roles.map((role) =>
                role.kind === 'catalog' ? (
                  <div
                    key={role.uid}
                    className="space-y-3 rounded-xl border border-line bg-elevated/[0.05] p-3"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <CopyIcon className="h-4 w-4 shrink-0 text-accent-soft" />
                        <p className="truncate text-sm font-medium text-content">
                          {agents.find((agent) => agent.key === role.roleKey)?.name ?? role.roleKey}
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => removeRole(role.uid)}
                        aria-label={t('userPresets.removeRole')}
                        className="rounded-lg p-1.5 text-content-muted transition-colors hover:bg-elevated/[0.08] hover:text-red-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                      >
                        <TrashIcon className="h-4 w-4" />
                      </button>
                    </div>
                    <RoleDetailFields
                      role={role}
                      models={models}
                      skills={skills}
                      onToggleSkill={(key) => toggleSkill(role, key)}
                      onChangeModel={(model) => updateRole(role.uid, { model })}
                      onChangeOverrides={(overrides) => updateRole(role.uid, { overrides })}
                      modelLabel={t('userPresets.roleModel')}
                      skillsLabel={t('userPresets.roleSkills')}
                      overridesLabel={t('userPresets.roleOverrides')}
                    />
                  </div>
                ) : (
                  <CustomRoleCard
                    key={role.uid}
                    role={role}
                    models={models}
                    skills={skills}
                    onChangeModel={(model) => updateRole(role.uid, { model })}
                    onChangeOverrides={(overrides) => updateRole(role.uid, { overrides })}
                    onChangeCustom={(custom) => updateRole(role.uid, { custom })}
                    onToggleSkill={(key) => toggleSkill(role, key)}
                    onRemove={() => removeRole(role.uid)}
                  />
                ),
              )}
            </div>
          )}

          <div className="grid gap-2 rounded-xl border border-dashed border-line p-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label
                htmlFor="user-preset-add-catalog"
                className="block text-xs font-medium text-content-muted"
              >
                {t('userPresets.addRole')}
              </label>
              <div className="flex gap-2">
                <select
                  id="user-preset-add-catalog"
                  value={addRoleKey}
                  onChange={(event) => setAddRoleKey(event.target.value)}
                  className={cn(controlClassName, 'h-10 py-0')}
                >
                  <option value="">{t('userPresets.addRolePlaceholder')}</option>
                  {catalogRoleOptions
                    .filter((agent) => !roles.some((role) => role.roleKey === agent.key))
                    .map((agent) => (
                      <option key={agent.key} value={agent.key}>
                        {agent.name}
                      </option>
                    ))}
                </select>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={addCatalogRole}
                  disabled={!addRoleKey}
                  aria-label={t('userPresets.addRole')}
                >
                  <PlusIcon className="h-4 w-4" />
                </Button>
              </div>
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="user-preset-add-custom"
                className="block text-xs font-medium text-content-muted"
              >
                {t('userPresets.addCustomRole')}
              </label>
              <div className="flex gap-2">
                <input
                  id="user-preset-add-custom"
                  value={addCustomPrompt}
                  onChange={(event) => setAddCustomPrompt(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter') {
                      event.preventDefault()
                      startCustomRole()
                    }
                  }}
                  placeholder={t('userPresets.addCustomPlaceholder')}
                  className={cn(controlClassName, 'h-10 py-0')}
                />
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={startCustomRole}
                  disabled={!addCustomPrompt.trim()}
                  aria-label={t('userPresets.addCustomRole')}
                >
                  <PlusIcon className="h-4 w-4" />
                </Button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </Modal>
  )
}

interface RoleDetailFieldsProps {
  role: RoleDraft
  models: Model[]
  skills: Skill[]
  onToggleSkill: (skillKey: string) => void
  onChangeModel: (model: string | null) => void
  onChangeOverrides: (overrides: string) => void
  modelLabel: string
  skillsLabel: string
  overridesLabel: string
}

function RoleDetailFields({
  role,
  models,
  skills,
  onToggleSkill,
  onChangeModel,
  onChangeOverrides,
  modelLabel,
  skillsLabel,
  overridesLabel,
}: RoleDetailFieldsProps): JSX.Element {
  const { t } = useTranslation()
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <div className="space-y-1.5">
        <label
          htmlFor={`role-model-${role.uid}`}
          className="block text-xs font-medium text-content-muted"
        >
          {modelLabel}
        </label>
        <select
          id={`role-model-${role.uid}`}
          value={role.model ?? ''}
          onChange={(event) => onChangeModel(event.target.value || null)}
          className={cn(controlClassName, 'h-10 py-0')}
        >
          <option value="">{t('userPresets.roleModelDefault')}</option>
          {models.map((model) => (
            <option key={model.id} value={model.id}>
              {model.name}
            </option>
          ))}
        </select>
      </div>
      <div className="space-y-1.5">
        <p className="text-xs font-medium text-content-muted">{skillsLabel}</p>
        <div className="max-h-28 space-y-1 overflow-y-auto rounded-xl border border-line bg-surface/40 p-2">
          {skills.length === 0 ? (
            <p className="text-xs text-content-muted">{t('userPresets.noSkills')}</p>
          ) : (
            skills.map((skill) => {
              const checked = role.extraSkills.includes(skill.key)
              return (
                <label
                  key={skill.key}
                  className="flex items-center gap-2 rounded-lg px-1.5 py-1 text-xs text-content-muted hover:bg-elevated/[0.06]"
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => onToggleSkill(skill.key)}
                    className="h-3.5 w-3.5 shrink-0 rounded border-line text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  />
                  <span className="min-w-0 flex-1 truncate" title={skill.description}>
                    {skill.name}
                  </span>
                </label>
              )
            })
          )}
        </div>
      </div>
      <div className="sm:col-span-2">
        <label
          htmlFor={`role-overrides-${role.uid}`}
          className="block text-xs font-medium text-content-muted"
        >
          {overridesLabel}
        </label>
        <textarea
          id={`role-overrides-${role.uid}`}
          value={role.overrides}
          onChange={(event) => onChangeOverrides(event.target.value)}
          maxLength={2000}
          rows={2}
          className={cn(controlClassName, 'mt-1.5 min-h-[56px] resize-y text-xs')}
        />
      </div>
    </div>
  )
}

interface CustomRoleCardProps {
  role: RoleDraft
  models: Model[]
  skills: Skill[]
  onToggleSkill: (skillKey: string) => void
  onChangeModel: (model: string | null) => void
  onChangeOverrides: (overrides: string) => void
  onChangeCustom: (custom: NonNullable<RoleDraft['custom']>) => void
  onRemove: () => void
}

function CustomRoleCard({
  role,
  models,
  skills,
  onToggleSkill,
  onChangeModel,
  onChangeOverrides,
  onChangeCustom,
  onRemove,
}: CustomRoleCardProps): JSX.Element | null {
  const { t } = useTranslation()
  if (!role.custom) {
    return null
  }
  const custom = role.custom
  return (
    <div className="space-y-3 rounded-xl border border-line bg-elevated/[0.05] p-3">
      <div className="flex items-center justify-between gap-2">
        <UserIcon className="h-4 w-4 shrink-0 text-accent-soft" />
        <input
          value={custom.name}
          onChange={(event) => onChangeCustom({ ...custom, name: event.target.value })}
          maxLength={80}
          aria-label={t('userPresets.customPromptLabel')}
          className={cn(controlClassName, 'h-9 py-0 text-sm')}
        />
        <button
          type="button"
          onClick={onRemove}
          aria-label={t('userPresets.removeRole')}
          className="rounded-lg p-1.5 text-content-muted transition-colors hover:bg-elevated/[0.08] hover:text-red-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <TrashIcon className="h-4 w-4" />
        </button>
      </div>
      <div className="space-y-1.5">
        <label
          htmlFor={`role-prompt-${role.uid}`}
          className="block text-xs font-medium text-content-muted"
        >
          {t('userPresets.customPromptLabel')}
        </label>
        <textarea
          id={`role-prompt-${role.uid}`}
          value={custom.prompt}
          onChange={(event) => onChangeCustom({ ...custom, prompt: event.target.value })}
          maxLength={4000}
          rows={3}
          placeholder={t('userPresets.customPromptPlaceholder')}
          className={cn(controlClassName, 'min-h-[72px] resize-y text-xs')}
        />
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1.5">
          <label
            htmlFor={`role-model-${role.uid}`}
            className="block text-xs font-medium text-content-muted"
          >
            {t('userPresets.roleModel')}
          </label>
          <select
            id={`role-model-${role.uid}`}
            value={role.model ?? ''}
            onChange={(event) => onChangeModel(event.target.value || null)}
            className={cn(controlClassName, 'h-10 py-0')}
          >
            <option value="">{t('userPresets.roleModelDefault')}</option>
            {models.map((model) => (
              <option key={model.id} value={model.id}>
                {model.name}
              </option>
            ))}
          </select>
        </div>
        <div className="space-y-1.5">
          <p className="text-xs font-medium text-content-muted">{t('userPresets.customSkills')}</p>
          <div className="max-h-28 space-y-1 overflow-y-auto rounded-xl border border-line bg-surface/40 p-2">
            {skills.length === 0 ? (
              <p className="text-xs text-content-muted">{t('userPresets.noSkills')}</p>
            ) : (
              skills.map((skill) => {
                const checked = custom.skills.includes(skill.key)
                return (
                  <label
                    key={skill.key}
                    className="flex items-center gap-2 rounded-lg px-1.5 py-1 text-xs text-content-muted hover:bg-elevated/[0.06]"
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() =>
                        onChangeCustom({
                          ...custom,
                          skills: checked
                            ? custom.skills.filter((key) => key !== skill.key)
                            : [...custom.skills, skill.key],
                        })
                      }
                      className="h-3.5 w-3.5 shrink-0 rounded border-line text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    />
                    <span className="min-w-0 flex-1 truncate" title={skill.description}>
                      {skill.name}
                    </span>
                  </label>
                )
              })
            )}
          </div>
        </div>
      </div>
      <RoleDetailFields
        role={role}
        models={models}
        skills={skills}
        onToggleSkill={onToggleSkill}
        onChangeModel={onChangeModel}
        onChangeOverrides={onChangeOverrides}
        modelLabel={t('userPresets.roleModel')}
        skillsLabel={t('userPresets.extraSkillsLabel')}
        overridesLabel={t('userPresets.roleOverrides')}
      />
    </div>
  )
}
