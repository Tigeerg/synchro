import { useCallback, useEffect, useId, useMemo, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { projectsApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { ToolPermission, ToolPermissionDecision } from '../../api/types'
import { cn } from '../../lib/cn'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { Button } from '../ui/Button'
import { EmptyState } from '../ui/EmptyState'
import { KeyIcon, TrashIcon } from '../ui/Icons'
import { controlClassName, Input } from '../ui/Input'
import { Spinner } from '../ui/Spinner'

const DECISIONS: ToolPermissionDecision[] = ['allow', 'ask', 'deny']

const decisionBadgeClasses: Record<ToolPermissionDecision, string> = {
  allow: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200',
  ask: 'border-amber-500/30 bg-amber-500/10 text-amber-200',
  deny: 'border-rose-500/30 bg-rose-500/10 text-rose-200',
}

interface ProjectPermissionsSectionProps {
  projectId: string
}

/**
 * Project-scoped tool permissions (Stage Э4.2): a list of active allow/ask/deny
 * rules with revoke, plus a small form to add or replace a rule. Sits on the
 * project overview next to the usage block. Loads its own data.
 */
export function ProjectPermissionsSection({
  projectId,
}: ProjectPermissionsSectionProps): JSX.Element {
  const { t } = useTranslation()
  const { skills } = useWorkspace()
  const formId = useId()

  const [items, setItems] = useState<ToolPermission[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [skillKey, setSkillKey] = useState('')
  const [resourcePattern, setResourcePattern] = useState('')
  const [decision, setDecision] = useState<ToolPermissionDecision>('allow')
  const [skillError, setSkillError] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const [revokingId, setRevokingId] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  // Suggestions for the skill field: the catalog tool keys, sorted once.
  const skillSuggestions = useMemo(
    () => [...skills].sort((a, b) => a.name.localeCompare(b.name)),
    [skills],
  )

  const load = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      setLoading(true)
      setLoadError(null)
      try {
        const list = await projectsApi.permissions(projectId, signal)
        setItems(list)
      } catch (caught) {
        if (isAbortError(caught)) {
          return
        }
        setLoadError(toUserMessage(caught))
      } finally {
        setLoading(false)
      }
    },
    [projectId],
  )

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load])

  async function handleAdd(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    const key = skillKey.trim()
    if (!key) {
      setSkillError(true)
      setFormError(null)
      return
    }
    setSkillError(false)
    setFormError(null)
    setSaving(true)
    try {
      await projectsApi.setPermission(projectId, {
        skill_key: key,
        resource_pattern: resourcePattern.trim(),
        decision,
      })
      setSkillKey('')
      setResourcePattern('')
      setDecision('allow')
      await load()
    } catch (caught) {
      setFormError(toUserMessage(caught))
    } finally {
      setSaving(false)
    }
  }

  async function handleRevoke(permission: ToolPermission): Promise<void> {
    if (revokingId) {
      return
    }
    setRevokingId(permission.id)
    setActionError(null)
    try {
      await projectsApi.revokePermission(
        projectId,
        permission.skill_key,
        permission.resource_pattern,
      )
      await load()
    } catch (caught) {
      setActionError(toUserMessage(caught))
    } finally {
      setRevokingId(null)
    }
  }

  return (
    <section
      aria-labelledby="project-permissions-title"
      aria-busy={loading || saving || revokingId !== null || undefined}
      className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
    >
      <div className="flex items-center gap-2">
        <KeyIcon className="h-4 w-4 text-accent-soft" />
        <h2 id="project-permissions-title" className="text-sm font-semibold text-content">
          {t('project.permissions.title')}
        </h2>
      </div>
      <p className="mt-2 text-xs leading-5 text-content-muted">
        {t('project.permissions.description')}
      </p>

      <form
        className="mt-4 space-y-3 rounded-xl border border-line bg-surface/40 p-3"
        onSubmit={(event) => void handleAdd(event)}
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block space-y-1.5 text-sm font-medium text-content">
            <span>{t('project.permissions.skillLabel')}</span>
            <select className={controlClassName} value={skillKey} onChange={(event) => { setSkillKey(event.target.value); setSkillError(false) }}>
              <option value="">{t('project.permissions.skillPlaceholder')}</option>
              {skillSuggestions.map((skill) => <option key={skill.key} value={skill.key}>{skill.name}</option>)}
            </select>
            {skillError ? <span className="block text-sm text-danger">{t('project.permissions.skillRequired')}</span> : null}
            {skills.find((skill) => skill.key === skillKey)?.description ? <span className="block text-xs font-normal leading-5 text-content-muted">{skills.find((skill) => skill.key === skillKey)?.description}</span> : null}
          </label>
          <Input
            label={t('project.permissions.resourceLabel')}
            value={resourcePattern}
            onChange={(event) => setResourcePattern(event.target.value)}
            placeholder={t('project.permissions.resourcePlaceholder')}
            maxLength={200}
            autoComplete="off"
            spellCheck={false}
            hint={t('project.permissions.resourceHint')}
          />
        </div>

        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1.5">
            <label
              htmlFor={`${formId}-decision`}
              className="block text-sm font-medium text-content"
            >
              {t('project.permissions.decisionLabel')}
            </label>
            <select
              id={`${formId}-decision`}
              value={decision}
              onChange={(event) => setDecision(event.target.value as ToolPermissionDecision)}
              className={cn(controlClassName, 'h-11 py-0')}
            >
              {DECISIONS.map((option) => (
                <option key={option} value={option}>
                  {t(`project.permissions.decision.${option}`)}
                </option>
              ))}
            </select>
          </div>
          <Button type="submit" variant="secondary" size="sm" loading={saving} disabled={saving}>
            {t('project.permissions.add')}
          </Button>
        </div>

        {formError ? (
          <p role="alert" className="text-sm text-red-300">
            {formError}
          </p>
        ) : null}
      </form>

      {actionError ? (
        <p
          role="alert"
          className="mt-3 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          {actionError}
        </p>
      ) : null}

      <div className="mt-4">
        {loading && items.length === 0 ? (
          <div className="flex justify-center py-6">
            <Spinner size="sm" label={t('project.permissions.loading')} />
          </div>
        ) : loadError ? (
          <div
            role="alert"
            className="rounded-xl border border-red-500/20 bg-red-500/5 p-3 text-sm text-red-200"
          >
            <p>{t('project.permissions.loadError')}</p>
            <p className="mt-1">{loadError}</p>
            <Button variant="secondary" size="sm" className="mt-3" onClick={() => void load()}>
              {t('common.retry')}
            </Button>
          </div>
        ) : items.length === 0 ? (
          <EmptyState
            compact
            title={t('project.permissions.emptyTitle')}
            description={t('project.permissions.emptyText')}
          />
        ) : (
          <ul className="divide-y divide-line">
            {items.map((permission) => (
              <li
                key={permission.id}
                className="flex flex-wrap items-center gap-2 py-2.5 sm:gap-3"
              >
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium text-content">
                    {skills.find((skill) => skill.key === permission.skill_key)?.name || t('project.workspace.redesign.unavailableAction')}
                  </p>
                  <p className="truncate text-xs text-content-muted">
                    {permission.resource_pattern || t('project.permissions.anyResource')}
                  </p>
                </div>
                <span
                  className={cn(
                    'shrink-0 rounded-full border px-2.5 py-0.5 text-[11px] font-medium',
                    decisionBadgeClasses[permission.decision],
                  )}
                >
                  {t(`project.permissions.decision.${permission.decision}`)}
                </span>
                <Button
                  variant="ghost"
                  size="sm"
                  className="shrink-0 text-content-muted hover:text-rose-200"
                  aria-label={t('project.permissions.revokeAria', {
                    skill: skills.find((skill) => skill.key === permission.skill_key)?.name || t('project.workspace.redesign.unavailableAction'),
                  })}
                  loading={revokingId === permission.id}
                  disabled={revokingId !== null}
                  onClick={() => void handleRevoke(permission)}
                >
                  <TrashIcon className="h-4 w-4" />
                  {t('project.permissions.revoke')}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}
