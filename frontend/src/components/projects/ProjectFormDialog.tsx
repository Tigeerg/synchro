import { useEffect, useId, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { projectsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  Agent,
  Model,
  Preset,
  ProjectCreate,
  ProjectDetail,
  ProjectMode,
  ProjectUpdate,
  ProviderProfile,
} from '../../api/types'
import { cn } from '../../lib/cn'
import {
  MAX_PROJECT_INSTRUCTIONS,
  PROJECT_COLORS,
} from '../../lib/constants'
import {
  compactAgentModels,
  pruneAgentModelsByAvailable,
  pruneAgentModelsByRoles,
  roleModelOptions,
} from '../../lib/projectModels'
import { agentName, presetAgentSelection } from '../../lib/projects'
import { selectableProviderProfiles } from '../../lib/providers'
import { Button } from '../ui/Button'
import { controlClassName, Input, Textarea } from '../ui/Input'
import { Modal } from '../ui/Modal'
import { ProjectAgentPicker } from './ProjectAgentPicker'

interface ProjectFormDialogProps {
  open: boolean
  presets: Preset[]
  agents: Agent[]
  providerProfiles: ProviderProfile[]
  /** Global server models, used as the role-model fallback when no API profile is selected. */
  models: Model[]
  project?: ProjectDetail | null
  onClose: () => void
  onSaved: (project: ProjectDetail) => void
}

export function ProjectFormDialog({
  open,
  presets,
  agents,
  providerProfiles,
  models,
  project = null,
  onClose,
  onSaved,
}: ProjectFormDialogProps): JSX.Element {
  const { t } = useTranslation()
  const formId = useId()
  const isEdit = project !== null
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [instructions, setInstructions] = useState('')
  const [presetKey, setPresetKey] = useState('')
  const [selectedAgentKeys, setSelectedAgentKeys] = useState<string[]>([])
  const [defaultAgentKey, setDefaultAgentKey] = useState('')
  const [providerProfileId, setProviderProfileId] = useState('')
  const [mode, setMode] = useState<ProjectMode>('files')
  const [color, setColor] = useState<string | null>(null)
  const [agentModels, setAgentModels] = useState<Record<string, string>>({})
  const [nameError, setNameError] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!open) {
      return
    }
    if (project) {
      setName(project.name)
      setDescription(project.description ?? '')
      setInstructions(project.instructions ?? '')
      setPresetKey(project.preset_key)
      setSelectedAgentKeys(project.agent_keys)
      setDefaultAgentKey(project.default_agent_key)
      setProviderProfileId(project.provider_profile_id ?? '')
      setMode(project.mode ?? 'files')
      setColor(project.color ?? null)
      setAgentModels(
        pruneAgentModelsByAvailable(
          project.agent_models ?? {},
          roleModelOptions(project.provider_profile_id ?? '', providerProfiles, models),
        ),
      )
    } else {
      const preset = presets[0]
      const selection = presetAgentSelection(preset)
      setName('')
      setDescription('')
      setInstructions('')
      setPresetKey(preset?.key ?? '')
      setSelectedAgentKeys(selection.agentKeys)
      setDefaultAgentKey(selection.defaultAgentKey)
      setProviderProfileId('')
      setMode('files')
      setColor(null)
      setAgentModels({})
    }
    setNameError(false)
    setFormError(null)
    setSubmitError(null)
    setSubmitting(false)
  }, [open, presets, project])

  function handlePresetChange(key: string): void {
    const preset = presets.find((item) => item.key === key)
    const selection = presetAgentSelection(preset)
    setPresetKey(key)
    setSelectedAgentKeys(selection.agentKeys)
    setDefaultAgentKey(selection.defaultAgentKey)
    setAgentModels((current) => pruneAgentModelsByRoles(current, selection.agentKeys))
    setFormError(null)
  }

  function handleProviderChange(id: string): void {
    setProviderProfileId(id)
    setAgentModels((current) =>
      pruneAgentModelsByAvailable(current, roleModelOptions(id, providerProfiles, models)),
    )
    setFormError(null)
  }

  function handleRoleModelChange(key: string, model: string): void {
    setAgentModels((current) => ({ ...current, [key]: model }))
  }

  function toggleAgent(key: string): void {
    if (selectedAgentKeys.includes(key)) {
      if (selectedAgentKeys.length === 1) {
        return
      }
      const next = selectedAgentKeys.filter((item) => item !== key)
      setSelectedAgentKeys(next)
      setAgentModels((current) => pruneAgentModelsByRoles(current, next))
      if (defaultAgentKey === key) {
        setDefaultAgentKey(next[0] ?? '')
      }
      return
    }
    setSelectedAgentKeys([...selectedAgentKeys, key])
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    const trimmedName = name.trim()
    if (!trimmedName) {
      setNameError(true)
      setFormError(null)
      return
    }
    if (!presetKey || selectedAgentKeys.length === 0) {
      setFormError(t('projects.create.agentsRequired'))
      return
    }
    setNameError(false)
    setFormError(null)
    setSubmitError(null)
    setSubmitting(true)
    const payload: ProjectCreate = {
      name: trimmedName,
      description: description.trim() ? description.trim() : null,
      instructions: instructions.trim() ? instructions.trim() : null,
      preset_key: presetKey,
      agent_keys: selectedAgentKeys,
      default_agent_key: defaultAgentKey || selectedAgentKeys[0],
      provider_profile_id: providerProfileId || null,
      mode,
      color: color ?? null,
      agent_models: compactAgentModels(agentModels),
    }
    try {
      const saved = project
        ? await projectsApi.update(project.id, payload as ProjectUpdate)
        : await projectsApi.create(payload)
      onSaved(saved)
      onClose()
    } catch (caught) {
      setSubmitError(toUserMessage(caught))
    } finally {
      setSubmitting(false)
    }
  }

  const canSubmit =
    !submitting && name.trim().length > 0 && Boolean(presetKey) && selectedAgentKeys.length > 0
  const selectableProviders = selectableProviderProfiles(
    providerProfiles,
    project?.provider_profile_id,
  )
  const providerOptions =
    providerProfileId &&
    !selectableProviders.some((profile) => profile.id === providerProfileId) &&
    project?.provider
      ? [...selectableProviders, project.provider]
      : selectableProviders

  return (
    <Modal
      open={open}
      onClose={() => {
        if (!submitting) {
          onClose()
        }
      }}
      title={isEdit ? t('projects.edit.title') : t('projects.create.title')}
      description={isEdit ? t('projects.edit.description') : t('projects.create.description')}
      size="md"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={submitting}>
            {t('common.cancel')}
          </Button>
          <Button
            type="submit"
            form={formId}
            variant="primary"
            loading={submitting}
            disabled={!canSubmit}
          >
            {isEdit ? t('projects.edit.submit') : t('projects.create.submit')}
          </Button>
        </>
      }
    >
      <form id={formId} className="space-y-4" onSubmit={(event) => void handleSubmit(event)}>
        <Input
          label={t('projects.create.nameLabel')}
          value={name}
          onChange={(event) => {
            setName(event.target.value)
            setNameError(false)
          }}
          placeholder={t('projects.create.namePlaceholder')}
          maxLength={120}
          autoComplete="off"
          error={nameError ? t('projects.create.nameRequired') : null}
        />

        <Textarea
          label={t('projects.create.descLabel')}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
          placeholder={t('projects.create.descPlaceholder')}
          maxLength={4000}
          rows={3}
        />

        <div>
          <Textarea
            label={t('projects.create.rulesLabel')}
            value={instructions}
            onChange={(event) => setInstructions(event.target.value)}
            placeholder={t('projects.create.rulesPlaceholder')}
            maxLength={MAX_PROJECT_INSTRUCTIONS}
            rows={4}
            hint={t('projects.create.rulesHint')}
            className="min-h-[120px]"
          />
          <p
            className="mt-1.5 text-right text-[11px] tabular-nums text-content-muted"
            aria-live="polite"
          >
            {t('projects.create.rulesCounter', {
              current: instructions.length,
              max: MAX_PROJECT_INSTRUCTIONS,
            })}
          </p>
        </div>

        <fieldset className="space-y-1.5">
          <legend className="text-sm font-medium text-content">
            {t('projects.create.colorLabel')}
          </legend>
          <p className="text-xs text-content-muted">{t('projects.create.colorHint')}</p>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setColor(null)}
              aria-pressed={color === null}
              className={cn(
                'inline-flex h-8 items-center gap-1.5 rounded-full border px-3 text-xs text-content-muted transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                color === null
                  ? 'border-accent/40 bg-accent/[0.12] text-content'
                  : 'border-line bg-elevated/[0.05] hover:bg-elevated/[0.08]',
              )}
            >
              <span className="h-3 w-3 rounded-full border border-line bg-transparent" />
              {t('projects.create.colorNone')}
            </button>
            {PROJECT_COLORS.map((option) => {
              const selected = color === option.value
              return (
                <button
                  key={option.value}
                  type="button"
                  onClick={() => setColor(option.value)}
                  aria-label={t(option.nameKey)}
                  aria-pressed={selected}
                  title={t(option.nameKey)}
                  className={cn(
                    'h-7 w-7 rounded-full border-2 transition-transform hover:scale-110 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                    selected ? 'border-white' : 'border-transparent',
                    selected && 'ring-2 ring-accent/40',
                  )}
                  style={{ backgroundColor: option.value }}
                />
              )
            })}
          </div>
        </fieldset>

        <div className="space-y-1.5">
          <label htmlFor={`${formId}-preset`} className="block text-sm font-medium text-content">
            {t('projects.create.presetLabel')}
          </label>
          <select
            id={`${formId}-preset`}
            value={presetKey}
            onChange={(event) => handlePresetChange(event.target.value)}
            className={cn(controlClassName, 'h-11 py-0')}
          >
            {presets.map((preset) => (
              <option key={preset.key} value={preset.key}>
                {preset.name}
              </option>
            ))}
          </select>
          <p className="text-xs text-content-muted">{t('projects.create.presetHint')}</p>
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor={`${formId}-provider`}
            className="block text-sm font-medium text-content"
          >
            {t('projects.create.providerLabel')}
          </label>
          <select
            id={`${formId}-provider`}
            value={providerProfileId}
            onChange={(event) => handleProviderChange(event.target.value)}
            className={cn(controlClassName, 'h-11 py-0')}
          >
            <option value="">{t('projects.create.providerDefault')}</option>
            {providerOptions.map((profile) => (
              <option key={profile.id} value={profile.id}>
                {profile.enabled
                  ? profile.name
                  : `${profile.name} (${t('providers.disabled')})`}
              </option>
            ))}
          </select>
          <p className="text-xs text-content-muted">{t('projects.create.providerHint')}</p>
        </div>

        <div className="space-y-1.5">
          <label htmlFor={`${formId}-mode`} className="block text-sm font-medium text-content">
            {t('projects.create.modeLabel')}
          </label>
          <select
            id={`${formId}-mode`}
            value={mode}
            onChange={(event) => setMode(event.target.value as ProjectMode)}
            className={cn(controlClassName, 'h-11 py-0')}
          >
            <option value="files">{t('projects.create.modes.files')}</option>
            <option value="code">{t('projects.create.modes.code')}</option>
            <option value="rules">{t('projects.create.modes.rules')}</option>
          </select>
          <p className="text-xs text-content-muted">{t('projects.create.modeHint')}</p>
        </div>

        <ProjectAgentPicker
          agents={agents}
          selectedAgentKeys={selectedAgentKeys}
          defaultAgentKey={defaultAgentKey}
          idPrefix={formId}
          onToggle={toggleAgent}
          onDefaultChange={setDefaultAgentKey}
        />

        <fieldset className="space-y-1.5">
          <legend className="text-sm font-medium text-content">
            {t('projects.create.roleModelsLabel')}
          </legend>
          <p className="text-xs text-content-muted">{t('projects.create.roleModelsHint')}</p>
          <div className="grid max-h-64 gap-1.5 overflow-y-auto rounded-xl border border-line bg-app/40 p-2">
            {selectedAgentKeys.map((key) => {
              const selectId = `${formId}-role-model-${key}`
              return (
                <div key={key} className="flex flex-col gap-1 sm:flex-row sm:items-center">
                  <label
                    htmlFor={selectId}
                    className="min-w-0 flex-1 truncate text-sm text-content-muted"
                  >
                    {agentName(agents, key)}
                  </label>
                  <select
                    id={selectId}
                    value={agentModels[key] ?? ''}
                    onChange={(event) => handleRoleModelChange(key, event.target.value)}
                    className={cn(controlClassName, 'h-9 py-0 text-sm')}
                  >
                    <option value="">{t('projects.create.roleModelAsDefault')}</option>
                    {roleModelOptions(providerProfileId, providerProfiles, models).map(
                      (model) => (
                        <option key={model} value={model}>
                          {model}
                        </option>
                      ),
                    )}
                  </select>
                </div>
              )
            })}
          </div>
          {!providerProfileId ? (
            <p className="text-xs text-content-muted">{t('projects.create.roleModelsNoProvider')}</p>
          ) : null}
        </fieldset>

        {formError ? (
          <p role="alert" className="text-sm text-red-300">
            {formError}
          </p>
        ) : null}
        {submitError ? (
          <p
            role="alert"
            className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
          >
            {submitError}
          </p>
        ) : null}
      </form>
    </Modal>
  )
}
