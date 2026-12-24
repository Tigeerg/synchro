import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { projectsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  Agent,
  Model,
  Preset,
  ProjectCreate,
  ProjectDetail,
  ProviderProfile,
} from '../../api/types'
import { cn } from '../../lib/cn'
import {
  MAX_PROJECT_INSTRUCTIONS,
  PROJECT_COLORS,
} from '../../lib/constants'
import { selectableProviderProfiles } from '../../lib/providers'
import { Button } from '../ui/Button'
import { TrashIcon } from '../ui/Icons'
import { controlClassName, Input, Textarea } from '../ui/Input'
import { Modal } from '../ui/Modal'

interface ProjectFormDialogProps {
  open: boolean
  presets: Preset[]
  agents: Agent[]
  providerProfiles: ProviderProfile[]
  /** Global server models, used only when a matching API profile would need a role-model fallback. */
  models: Model[]
  project?: ProjectDetail | null
  /** Delete the project (shown only in edit mode, behind an explicit confirm). */
  onDelete?: () => Promise<void>
  onClose: () => void
  onSaved: (project: ProjectDetail) => void
}

export function ProjectFormDialog({
  open,
  presets: _presets,
  agents: _agents,
  providerProfiles,
  models: _models,
  project = null,
  onDelete,
  onClose,
  onSaved,
}: ProjectFormDialogProps): JSX.Element {
  const { t } = useTranslation()
  const formId = useId()
  const isEdit = project !== null
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [goal, setGoal] = useState('')
  const [instructions, setInstructions] = useState('')
  const [providerProfileId, setProviderProfileId] = useState('')
  const [color, setColor] = useState<string | null>(null)
  const [nameError, setNameError] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const submittingRef = useRef(false)
  const idempotencyKeyRef = useRef<string | null>(null)
  const [deleteConfirm, setDeleteConfirm] = useState(false)
  const [deleting, setDeleting] = useState(false)

  useEffect(() => {
    if (!open) {
      return
    }
    if (project) {
      setName(project.name)
      setDescription(project.description ?? '')
      setGoal(project.goal ?? '')
      setInstructions(project.instructions ?? '')
      setProviderProfileId(project.provider_profile_id ?? '')
      setColor(project.color ?? null)
    } else {
      setName('')
      setDescription('')
      setGoal('')
      setInstructions('')
      setProviderProfileId('')
      setColor(null)
    }
    setNameError(false)
    setFormError(null)
    setSubmitError(null)
    submittingRef.current = false
    setSubmitting(false)
    setDeleteConfirm(false)
    setDeleting(false)
  }, [open, project])

  // Editing any field starts a new logical create attempt; keeping the token
  // across an unchanged retry lets the server return the already-created project.
  useEffect(() => {
    idempotencyKeyRef.current = null
  }, [name, description, goal, instructions, providerProfileId, color])

  function handleProviderChange(id: string): void {
    setProviderProfileId(id)
    setFormError(null)
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    if (submittingRef.current) {
      return
    }
    const trimmedName = name.trim()
    if (!trimmedName) {
      setNameError(true)
      setFormError(null)
      return
    }
    setNameError(false)
    setFormError(null)
    setSubmitError(null)
    submittingRef.current = true
    setSubmitting(true)
    if (!project && idempotencyKeyRef.current === null) {
      idempotencyKeyRef.current =
        typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random().toString(36).slice(2)}`
    }
    const payload: ProjectCreate = {
      name: trimmedName,
      description: description.trim() ? description.trim() : null,
      goal: goal.trim() ? goal.trim() : null,
      instructions: instructions.trim() ? instructions.trim() : null,
      preset_key: null,
      provider_profile_id: providerProfileId || null,
      color: color ?? null,
      ...(project ? {} : { idempotency_key: idempotencyKeyRef.current }),
    }
    try {
      const saved = project
        ? await projectsApi.update(project.id, payload)
        : await projectsApi.create(payload)
      onSaved(saved)
      onClose()
    } catch (caught) {
      setSubmitError(toUserMessage(caught))
    } finally {
      submittingRef.current = false
      setSubmitting(false)
    }
  }

  async function handleDelete(): Promise<void> {
    if (!onDelete) {
      return
    }
    setDeleting(true)
    setSubmitError(null)
    try {
      await onDelete()
    } catch (caught) {
      setSubmitError(toUserMessage(caught))
      setDeleting(false)
      setDeleteConfirm(false)
    }
  }

  const canSubmit = !submitting && name.trim().length > 0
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

        <Textarea
          label={t('projects.create.goalLabel')}
          value={goal}
          onChange={(event) => setGoal(event.target.value)}
          placeholder={t('projects.create.goalPlaceholder')}
          maxLength={4000}
          rows={3}
          hint={t('projects.create.goalHint')}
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

      {isEdit && onDelete ? (
        <section className="mt-5 space-y-2 rounded-xl border border-rose-500/25 bg-rose-500/[0.06] p-3">
          <h3 className="text-sm font-semibold text-content">{t('project.deleteTitle')}</h3>
          <p className="text-xs leading-5 text-content-muted">{t('project.deleteHint')}</p>
          {deleteConfirm ? (
            <div className="space-y-2">
              <p className="text-sm text-content">
                {t('project.deleteDescription', { name: project?.name ?? '' })}
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setDeleteConfirm(false)}
                  disabled={deleting}
                >
                  {t('project.deleteCancel')}
                </Button>
                <Button
                  variant="danger"
                  size="sm"
                  loading={deleting}
                  onClick={() => void handleDelete()}
                >
                  {t('project.deleteConfirm')}
                </Button>
              </div>
            </div>
          ) : (
            <Button
              variant="danger"
              size="sm"
              icon={<TrashIcon className="h-4 w-4" />}
              onClick={() => setDeleteConfirm(true)}
            >
              {t('project.delete')}
            </Button>
          )}
        </section>
      ) : null}
    </Modal>
  )
}