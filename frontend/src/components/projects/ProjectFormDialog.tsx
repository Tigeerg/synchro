import { useEffect, useId, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { projectsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  Agent,
  Preset,
  ProjectCreate,
  ProjectDetail,
  ProjectUpdate,
  ProviderProfile,
} from '../../api/types'
import { cn } from '../../lib/cn'
import { presetAgentSelection } from '../../lib/projects'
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
  project?: ProjectDetail | null
  onClose: () => void
  onSaved: (project: ProjectDetail) => void
}

export function ProjectFormDialog({
  open,
  presets,
  agents,
  providerProfiles,
  project = null,
  onClose,
  onSaved,
}: ProjectFormDialogProps): JSX.Element {
  const { t } = useTranslation()
  const formId = useId()
  const isEdit = project !== null
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [presetKey, setPresetKey] = useState('')
  const [selectedAgentKeys, setSelectedAgentKeys] = useState<string[]>([])
  const [defaultAgentKey, setDefaultAgentKey] = useState('')
  const [providerProfileId, setProviderProfileId] = useState('')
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
      setPresetKey(project.preset_key)
      setSelectedAgentKeys(project.agent_keys)
      setDefaultAgentKey(project.default_agent_key)
      setProviderProfileId(project.provider_profile_id ?? '')
    } else {
      const preset = presets[0]
      const selection = presetAgentSelection(preset)
      setName('')
      setDescription('')
      setPresetKey(preset?.key ?? '')
      setSelectedAgentKeys(selection.agentKeys)
      setDefaultAgentKey(selection.defaultAgentKey)
      setProviderProfileId('')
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
    setFormError(null)
  }

  function toggleAgent(key: string): void {
    if (selectedAgentKeys.includes(key)) {
      if (selectedAgentKeys.length === 1) {
        return
      }
      const next = selectedAgentKeys.filter((item) => item !== key)
      setSelectedAgentKeys(next)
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
      preset_key: presetKey,
      agent_keys: selectedAgentKeys,
      default_agent_key: defaultAgentKey || selectedAgentKeys[0],
      provider_profile_id: providerProfileId || null,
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

        <div className="space-y-1.5">
          <label htmlFor={`${formId}-preset`} className="block text-sm font-medium text-slate-200">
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
          <p className="text-xs text-slate-400">{t('projects.create.presetHint')}</p>
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor={`${formId}-provider`}
            className="block text-sm font-medium text-slate-200"
          >
            {t('projects.create.providerLabel')}
          </label>
          <select
            id={`${formId}-provider`}
            value={providerProfileId}
            onChange={(event) => setProviderProfileId(event.target.value)}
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
          <p className="text-xs text-slate-400">{t('projects.create.providerHint')}</p>
        </div>

        <ProjectAgentPicker
          agents={agents}
          selectedAgentKeys={selectedAgentKeys}
          defaultAgentKey={defaultAgentKey}
          idPrefix={formId}
          onToggle={toggleAgent}
          onDefaultChange={setDefaultAgentKey}
        />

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
