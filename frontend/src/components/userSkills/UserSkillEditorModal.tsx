import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { userSkillsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  Agent,
  Skill,
  SkillEvalResult,
  UserRole,
  UserSkill,
  UserSkillCreate,
  UserSkillUpdate,
} from '../../api/types'
import { cn } from '../../lib/cn'
import { Button } from '../ui/Button'
import { PlusIcon, TrashIcon } from '../ui/Icons'
import { Input, Textarea, controlClassName } from '../ui/Input'
import { Modal } from '../ui/Modal'

interface UserSkillEditorModalProps {
  open: boolean
  onClose: () => void
  /** Existing skill being edited; null to import/create a new one. */
  skill: UserSkill | null
  /** Catalog agents (roles), used to populate the role picker. */
  agents: Agent[]
  /** Catalog skills, used to populate the tool allowlist. */
  skills: Skill[]
  /** The user's own roles, offered as additional role options. */
  userRoles: UserRole[]
  /** Called after a successful save so callers can refresh their lists. */
  onSaved: () => void
}

type SourceMode = 'text' | 'url'

interface ResourceRow {
  id: number
  path: string
  content: string
}

interface EvalCaseRow {
  id: number
  prompt: string
  expect: string
  avoid: string
}

function parseMarkers(value: string): string[] {
  return value
    .split(/[,\n]/)
    .map((item) => item.trim())
    .filter(Boolean)
}

function emptyEvalCase(id: number): EvalCaseRow {
  return { id, prompt: '', expect: '', avoid: '' }
}

/**
 * Imports a SKILL.md (from pasted text or a GitHub URL) as a user skill, binds
 * it to a role and configures the allowlist of catalog tools it may call.
 * Editing an existing skill skips the import step and updates in place.
 * Also edits progressive-disclosure resources and runs a with/without eval.
 */
export function UserSkillEditorModal({
  open,
  onClose,
  skill,
  agents,
  skills,
  userRoles,
  onSaved,
}: UserSkillEditorModalProps): JSX.Element | null {
  const { t } = useTranslation()

  // Import inputs (create mode only).
  const [sourceMode, setSourceMode] = useState<SourceMode>('text')
  const [text, setText] = useState('')
  const [url, setUrl] = useState('')

  // Editable draft, filled from the imported SKILL.md (or the edited skill).
  const [targetId, setTargetId] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [instructionBody, setInstructionBody] = useState('')
  const [roleKey, setRoleKey] = useState<string | null>(null)
  const [userRoleKey, setUserRoleKey] = useState<string | null>(null)
  const [allowlist, setAllowlist] = useState<string[]>([])
  const [resources, setResources] = useState<ResourceRow[]>([])
  const [hadResources, setHadResources] = useState(false)
  const [enabled, setEnabled] = useState(true)

  // Eval (test prompts, with vs without comparison).
  const [evalCases, setEvalCases] = useState<EvalCaseRow[]>([emptyEvalCase(1)])
  const [evalDraft, setEvalDraft] = useState('')
  const [evalResult, setEvalResult] = useState<SkillEvalResult | null>(null)
  const [evalError, setEvalError] = useState<string | null>(null)
  const [evaluating, setEvaluating] = useState(false)
  const [applyingDraft, setApplyingDraft] = useState(false)
  const [draftApplied, setDraftApplied] = useState(false)

  const [importing, setImporting] = useState(false)
  const [imported, setImported] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const resourceIdRef = useRef(1)
  const evalIdRef = useRef(2)

  const editing = skill !== null

  function rowsFromMap(map: Record<string, string> | null | undefined): ResourceRow[] {
    return Object.entries(map ?? {}).map(([path, content]) => ({
      id: resourceIdRef.current++,
      path,
      content,
    }))
  }

  function resetEval(): void {
    evalIdRef.current = 2
    setEvalCases([emptyEvalCase(1)])
    setEvalDraft('')
    setEvalResult(null)
    setEvalError(null)
    setEvaluating(false)
    setApplyingDraft(false)
    setDraftApplied(false)
  }

  // Initialise (or reset) the draft only when the modal opens, so catalog
  // refreshes while editing don't wipe unsaved changes.
  useEffect(() => {
    if (!open) {
      return
    }
    setError(null)
    setImporting(false)
    setSaving(false)
    setImported(false)
    setSourceMode('text')
    setText('')
    setUrl('')
    resetEval()
    if (skill) {
      setTargetId(skill.id)
      setName(skill.name)
      setDescription(skill.description)
      // Reads never include `instruction_body` (by contract), so there is no
      // body to pre-fill when editing an existing skill. Leave it empty - the
      // body field is hidden in edit mode (see below).
      setInstructionBody('')
      setRoleKey(skill.role_key)
      setUserRoleKey(skill.user_role_key)
      setAllowlist(skill.tool_allowlist ?? [])
      const map = skill.resources ?? {}
      setResources(rowsFromMap(map))
      setHadResources(Object.keys(map).length > 0)
      setEnabled(skill.enabled)
    } else {
      setTargetId(null)
      setName('')
      setDescription('')
      setInstructionBody('')
      setRoleKey(null)
      setUserRoleKey(null)
      setAllowlist([])
      setResources([])
      setHadResources(false)
      setEnabled(true)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- intentional: run on open
  }, [open])

  function applyImported(created: UserSkill): void {
    setTargetId(created.id)
    setName(created.name)
    setDescription(created.description)
    // The backend never returns `instruction_body`, so the body textarea is
    // seeded from the SKILL.md text the user pasted (already in local state),
    // NOT from `created.instruction_body`. For a URL import there is no pasted
    // text, so the body stays empty and must be filled on save.
    setInstructionBody(text.trim())
    setRoleKey(created.role_key)
    setUserRoleKey(created.user_role_key)
    setAllowlist(Array.isArray(created.tool_allowlist) ? created.tool_allowlist : [])
    const map = created.resources ?? {}
    setResources(rowsFromMap(map))
    setHadResources(Object.keys(map).length > 0)
    setEnabled(created.enabled)
    resetEval()
    setImported(true)
  }

  function pickRole(nextRoleKey: string | null, nextUserRoleKey: string | null): void {
    setRoleKey(nextRoleKey)
    setUserRoleKey(nextUserRoleKey)
  }

  function toggleTool(key: string): void {
    setAllowlist((current) =>
      current.includes(key) ? current.filter((item) => item !== key) : [...current, key],
    )
  }

  function addResourceRow(): void {
    setResources((current) => [...current, { id: resourceIdRef.current++, path: '', content: '' }])
  }

  function updateResourceRow(id: number, patch: Partial<Omit<ResourceRow, 'id'>>): void {
    setResources((current) =>
      current.map((row) => (row.id === id ? { ...row, ...patch } : row)),
    )
  }

  function removeResourceRow(id: number): void {
    setResources((current) => current.filter((row) => row.id !== id))
  }

  /** Validate resource rows; null means at least one row is invalid. */
  function buildResourceMap(): Record<string, string> | null {
    const map: Record<string, string> = {}
    for (const row of resources) {
      const path = row.path.trim().replace(/\\/g, '/').replace(/^\/+/, '')
      const hasContent = row.content.trim().length > 0
      if (!path && !hasContent) {
        continue
      }
      if (!/^(references|scripts|assets)\//.test(path) || !hasContent) {
        return null
      }
      map[path] = row.content
    }
    return map
  }

  function addEvalCase(): void {
    setEvalCases((current) => [...current, emptyEvalCase(evalIdRef.current++)])
  }

  function updateEvalCase(id: number, patch: Partial<Omit<EvalCaseRow, 'id'>>): void {
    setEvalCases((current) =>
      current.map((row) => (row.id === id ? { ...row, ...patch } : row)),
    )
  }

  function removeEvalCase(id: number): void {
    setEvalCases((current) => current.filter((row) => row.id !== id))
  }

  const importSourcePresent = sourceMode === 'text' ? text.trim().length > 0 : url.trim().length > 0
  // Editing an existing skill reloads no body (reads never include it), so the
  // body is only required when importing/creating a skill. Never trim an
  // undefined value - fall back to an empty string defensively.
  const saveValid = editing ? true : (instructionBody ?? '').trim().length > 0

  async function handleImport(): Promise<void> {
    if (importing || !importSourcePresent) {
      if (!importSourcePresent) {
        setError(t('mySkills.importSourceRequired'))
      }
      return
    }
    setImporting(true)
    setError(null)
    setImported(false)
    try {
      const payload =
        sourceMode === 'text'
          ? { source: 'text' as const, text: text.trim() }
          : { source: 'github_url' as const, github_url: url.trim() }
      const created = await userSkillsApi.importSkill(payload)
      applyImported(created)
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setImporting(false)
    }
  }

  async function handleSave(): Promise<void> {
    if (saving || !saveValid) {
      if (!saveValid) {
        setError(t('mySkills.instructionRequired'))
      }
      return
    }
    const resourceMap = buildResourceMap()
    if (resourceMap === null) {
      setError(t('mySkills.resourcesInvalid'))
      return
    }
    setSaving(true)
    setError(null)
    const payload: UserSkillUpdate = {
      name: name.trim() || t('mySkills.namePlaceholder'),
      description: description.trim(),
      role_key: roleKey,
      user_role_key: userRoleKey,
      tool_allowlist: allowlist,
      enabled,
    }
    // The body is only sent for create/import drafts where a body is actually
    // available (pasted SKILL.md text or hand-typed). When editing an existing
    // skill the server never returned the body, so we must NOT send it - that
    // would overwrite it with an empty/absent string.
    if (!editing) {
      payload.instruction_body = instructionBody
    }
    if (Object.keys(resourceMap).length > 0 || hadResources) {
      payload.resources = resourceMap
    }
    try {
      if (targetId) {
        await userSkillsApi.update(targetId, payload)
      } else {
        // `create` only runs without an id, i.e. in create mode where `!editing`
        // ensured `instruction_body` is present and non-empty (see `saveValid`).
        await userSkillsApi.create(payload as UserSkillCreate)
      }
      onSaved()
      onClose()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setSaving(false)
    }
  }

  async function handleRunEval(): Promise<void> {
    if (!targetId || evaluating) {
      return
    }
    const cases = evalCases
      .map((row) => ({
        prompt: row.prompt.trim(),
        expect: parseMarkers(row.expect),
        avoid: parseMarkers(row.avoid),
      }))
      .filter((item) => item.prompt.length > 0)
    if (cases.length === 0) {
      setEvalError(t('mySkills.evalNeedPrompt'))
      return
    }
    const resourceMap = buildResourceMap()
    if (resourceMap === null) {
      setEvalError(t('mySkills.resourcesInvalid'))
      return
    }
    setEvaluating(true)
    setEvalError(null)
    setDraftApplied(false)
    try {
      const result = await userSkillsApi.evalSkill(targetId, {
        cases,
        resources: resourceMap,
        instruction_body: evalDraft.trim() ? evalDraft.trim() : undefined,
      })
      setEvalResult(result)
    } catch (caught) {
      setEvalError(toUserMessage(caught))
    } finally {
      setEvaluating(false)
    }
  }

  async function handleApplyDraft(): Promise<void> {
    if (!targetId || applyingDraft) {
      return
    }
    const draft = evalDraft.trim()
    if (!draft) {
      setEvalError(t('mySkills.evalDraftEmpty'))
      return
    }
    setApplyingDraft(true)
    setEvalError(null)
    try {
      await userSkillsApi.update(targetId, { instruction_body: draft })
      setEvalDraft('')
      setDraftApplied(true)
      onSaved()
    } catch (caught) {
      setEvalError(toUserMessage(caught))
    } finally {
      setApplyingDraft(false)
    }
  }

  const catalogRoleOptions = agents
  const percent = (value: number): string => `${Math.round(value * 100)}%`
  const deltaPoints = evalResult ? Math.round(evalResult.metrics.delta * 100) : 0

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={editing ? t('mySkills.editTitle') : t('mySkills.importTitle')}
      description={
        editing ? t('mySkills.editDescription') : t('mySkills.importDescription')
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
            disabled={!saveValid || saving}
            loading={saving}
            aria-busy={saving}
          >
            {t('common.save')}
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        {!editing ? (
          <section aria-label={t('mySkills.sourceLabel')} className="space-y-3">
            <p className="text-sm font-medium text-content">{t('mySkills.sourceLabel')}</p>
            <div role="group" aria-label={t('mySkills.sourceLabel')} className="flex gap-2">
              <button
                type="button"
                aria-pressed={sourceMode === 'text'}
                onClick={() => setSourceMode('text')}
                className={cn(
                  'flex-1 rounded-xl border px-3 py-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                  sourceMode === 'text'
                    ? 'border-accent/30 bg-accent/[0.08] text-content'
                    : 'border-line bg-elevated/[0.05] text-content-muted',
                )}
              >
                {t('mySkills.sourceModeText')}
              </button>
              <button
                type="button"
                aria-pressed={sourceMode === 'url'}
                onClick={() => setSourceMode('url')}
                className={cn(
                  'flex-1 rounded-xl border px-3 py-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                  sourceMode === 'url'
                    ? 'border-accent/30 bg-accent/[0.08] text-content'
                    : 'border-line bg-elevated/[0.05] text-content-muted',
                )}
              >
                {t('mySkills.sourceModeUrl')}
              </button>
            </div>

            {sourceMode === 'text' ? (
              <Textarea
                id="user-skill-import-text"
                label={t('mySkills.textLabel')}
                value={text}
                onChange={(event) => setText(event.target.value)}
                rows={8}
                placeholder={t('mySkills.textPlaceholder')}
              />
            ) : (
              <Input
                id="user-skill-import-url"
                type="url"
                label={t('mySkills.urlLabel')}
                value={url}
                onChange={(event) => setUrl(event.target.value)}
                placeholder={t('mySkills.urlPlaceholder')}
              />
            )}

            <Button
              onClick={() => void handleImport()}
              disabled={!importSourcePresent || importing}
              loading={importing}
              aria-busy={importing}
            >
              {importing ? t('mySkills.importing') : t('mySkills.importAction')}
            </Button>

            {imported ? (
              <p role="status" className="rounded-xl border border-line bg-elevated/[0.06] px-3 py-2 text-xs text-content-muted">
                {t('mySkills.importDone')}
              </p>
            ) : null}
          </section>
        ) : null}

        <div className="grid gap-4 sm:grid-cols-2">
          <Input
            id="user-skill-name"
            label={t('mySkills.nameLabel')}
            value={name}
            onChange={(event) => setName(event.target.value)}
            maxLength={120}
            placeholder={t('mySkills.namePlaceholder')}
          />
          <Input
            id="user-skill-description"
            label={t('mySkills.descriptionLabel')}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            maxLength={500}
            placeholder={t('mySkills.descriptionPlaceholder')}
            hint={t('mySkills.descriptionHint')}
          />
        </div>

        <div className="space-y-1.5">
          <label htmlFor="user-skill-instructions" className="block text-sm font-medium text-content">
            {t('mySkills.instructionLabel')}
          </label>
          {editing ? (
            <p className="rounded-xl border border-line bg-elevated/[0.06] px-3 py-2.5 text-xs text-content-muted">
              {t('mySkills.instructionReadOnly')}
            </p>
          ) : (
            <textarea
              id="user-skill-instructions"
              value={instructionBody ?? ''}
              onChange={(event) => setInstructionBody(event.target.value)}
              maxLength={40000}
              rows={6}
              placeholder={t('mySkills.instructionPlaceholder')}
              className={cn(controlClassName, 'min-h-[120px] resize-y font-mono text-xs')}
            />
          )}
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="user-skill-role" className="block text-sm font-medium text-content">
              {t('mySkills.rolePickerLabel')}
            </label>
            <select
              id="user-skill-role"
              value={roleKey ? `catalog:${roleKey}` : userRoleKey ? `custom:${userRoleKey}` : ''}
              onChange={(event) => {
                const value = event.target.value
                if (!value) {
                  pickRole(null, null)
                } else if (value.startsWith('catalog:')) {
                  pickRole(value.slice('catalog:'.length), null)
                } else if (value.startsWith('custom:')) {
                  pickRole(null, value.slice('custom:'.length))
                }
              }}
              className={cn(controlClassName, 'h-10 py-0')}
            >
              <option value="">{t('mySkills.roleNone')}</option>
              {catalogRoleOptions.map((agent) => (
                <option key={`catalog:${agent.key}`} value={`catalog:${agent.key}`}>
                  {agent.name}
                </option>
              ))}
              {userRoles.map((userRole) => (
                <option key={`custom:${userRole.key}`} value={`custom:${userRole.key}`}>
                  {userRole.name}
                </option>
              ))}
            </select>
            <p className="text-xs text-content-muted">{t('mySkills.rolePickerHint')}</p>
          </div>

          <div className="space-y-1.5">
            <p className="text-sm font-medium text-content">{t('mySkills.allowlistLabel')}</p>
            <div className="max-h-40 space-y-1 overflow-y-auto rounded-xl border border-line bg-surface/40 p-2">
              {skills.length === 0 ? (
                <p className="text-xs text-content-muted">{t('mySkills.allowlistNone')}</p>
              ) : (
                skills.map((toolSkill) => {
                  const checked = allowlist.includes(toolSkill.key)
                  return (
                    <label
                      key={toolSkill.key}
                      className="flex items-center gap-2 rounded-lg px-1.5 py-1 text-xs text-content-muted hover:bg-elevated/[0.06]"
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleTool(toolSkill.key)}
                        className="h-3.5 w-3.5 shrink-0 rounded border-line text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                      />
                      <span className="min-w-0 flex-1 truncate" title={toolSkill.description}>
                        {toolSkill.name}
                      </span>
                    </label>
                  )
                })
              )}
            </div>
            <p className="text-xs text-content-muted">{t('mySkills.allowlistHint')}</p>
          </div>
        </div>

        <label className="flex items-center gap-2 rounded-xl border border-line bg-elevated/[0.05] px-3 py-2.5 text-sm text-content">
          <input
            type="checkbox"
            checked={enabled}
            onChange={(event) => setEnabled(event.target.checked)}
            className="h-4 w-4 rounded border-line text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          />
          {t('mySkills.enableLabel')}
        </label>

        <section
          aria-labelledby="user-skill-resources-title"
          className="space-y-3 rounded-xl border border-line bg-surface/40 p-3"
        >
          <div>
            <h3 id="user-skill-resources-title" className="text-sm font-medium text-content">
              {t('mySkills.resourcesTitle')}
            </h3>
            <p className="mt-1 text-xs leading-5 text-content-muted">
              {t('mySkills.resourcesHint')}
            </p>
          </div>
          {resources.map((row) => (
            <div key={row.id} className="space-y-2 rounded-lg border border-line bg-surface/60 p-2.5">
              <div className="flex items-end gap-2">
                <div className="flex-1">
                  <Input
                    id={`user-skill-resource-path-${row.id}`}
                    label={t('mySkills.resourcePathLabel')}
                    value={row.path}
                    onChange={(event) => updateResourceRow(row.id, { path: event.target.value })}
                    maxLength={120}
                    placeholder={t('mySkills.resourcePathPlaceholder')}
                  />
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  type="button"
                  aria-label={t('mySkills.resourceRemoveAria')}
                  onClick={() => removeResourceRow(row.id)}
                >
                  <TrashIcon className="h-4 w-4" />
                </Button>
              </div>
              <Textarea
                id={`user-skill-resource-content-${row.id}`}
                label={t('mySkills.resourceContentLabel')}
                value={row.content}
                onChange={(event) => updateResourceRow(row.id, { content: event.target.value })}
                rows={3}
                placeholder={t('mySkills.resourceContentPlaceholder')}
              />
            </div>
          ))}
          <Button variant="secondary" size="sm" type="button" onClick={addResourceRow}>
            <PlusIcon className="h-4 w-4" />
            {t('mySkills.resourceAdd')}
          </Button>
        </section>

        {targetId ? (
          <section
            aria-labelledby="user-skill-eval-title"
            className="space-y-3 rounded-xl border border-line bg-surface/40 p-3"
          >
            <div>
              <h3 id="user-skill-eval-title" className="text-sm font-medium text-content">
                {t('mySkills.evalTitle')}
              </h3>
              <p className="mt-1 text-xs leading-5 text-content-muted">
                {t('mySkills.evalHint')}
              </p>
            </div>
            {evalCases.map((row) => (
              <div key={row.id} className="space-y-2 rounded-lg border border-line bg-surface/60 p-2.5">
                <div className="flex items-end gap-2">
                  <div className="flex-1">
                    <Input
                      id={`user-skill-eval-prompt-${row.id}`}
                      label={t('mySkills.evalCasePrompt')}
                      value={row.prompt}
                      onChange={(event) => updateEvalCase(row.id, { prompt: event.target.value })}
                      maxLength={2000}
                      placeholder={t('mySkills.evalCasePromptPlaceholder')}
                    />
                  </div>
                  {evalCases.length > 1 ? (
                    <Button
                      variant="ghost"
                      size="sm"
                      type="button"
                      aria-label={t('mySkills.evalRemoveCase')}
                      onClick={() => removeEvalCase(row.id)}
                    >
                      <TrashIcon className="h-4 w-4" />
                    </Button>
                  ) : null}
                </div>
                <div className="grid gap-2 sm:grid-cols-2">
                  <Input
                    id={`user-skill-eval-expect-${row.id}`}
                    label={t('mySkills.evalCaseExpect')}
                    value={row.expect}
                    onChange={(event) => updateEvalCase(row.id, { expect: event.target.value })}
                  />
                  <Input
                    id={`user-skill-eval-avoid-${row.id}`}
                    label={t('mySkills.evalCaseAvoid')}
                    value={row.avoid}
                    onChange={(event) => updateEvalCase(row.id, { avoid: event.target.value })}
                  />
                </div>
              </div>
            ))}
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="secondary" size="sm" type="button" onClick={addEvalCase}>
                <PlusIcon className="h-4 w-4" />
                {t('mySkills.evalAddCase')}
              </Button>
              <Button
                size="sm"
                type="button"
                onClick={() => void handleRunEval()}
                disabled={evaluating}
                loading={evaluating}
                aria-busy={evaluating}
              >
                {evaluating ? t('mySkills.evalRunning') : t('mySkills.evalRun')}
              </Button>
            </div>
            <Textarea
              id="user-skill-eval-draft"
              label={t('mySkills.evalDraftLabel')}
              value={evalDraft}
              onChange={(event) => setEvalDraft(event.target.value)}
              rows={3}
              maxLength={16000}
              placeholder={t('mySkills.evalDraftHint')}
            />
            {evalError ? (
              <p role="alert" className="text-xs leading-5 text-red-300">
                {evalError}
              </p>
            ) : null}
            {draftApplied ? (
              <p role="status" className="text-xs text-mint">
                {t('mySkills.evalDraftApplied')}
              </p>
            ) : null}
            {evalResult ? (
              <div className="space-y-3 rounded-lg border border-line bg-surface/60 p-3">
                <p className="text-[11px] uppercase tracking-wide text-content-muted">
                  {t('mySkills.evalResultTitle')}
                </p>
                <div className="grid gap-2 text-xs sm:grid-cols-4">
                  <div>
                    <p className="text-content-muted">{t('mySkills.evalWithSkill')}</p>
                    <p className="text-sm font-medium text-content">
                      {percent(evalResult.metrics.with_pass_rate)} ({evalResult.metrics.with_passed}/
                      {evalResult.metrics.total})
                    </p>
                  </div>
                  <div>
                    <p className="text-content-muted">{t('mySkills.evalWithoutSkill')}</p>
                    <p className="text-sm font-medium text-content">
                      {percent(evalResult.metrics.without_pass_rate)} (
                      {evalResult.metrics.without_passed}/{evalResult.metrics.total})
                    </p>
                  </div>
                  <div>
                    <p className="text-content-muted">{t('mySkills.evalDelta')}</p>
                    <p className="text-sm font-medium text-content">
                      {deltaPoints > 0 ? '+' : ''}
                      {deltaPoints} п.п.
                    </p>
                  </div>
                  <div>
                    <p className="text-content-muted">{t('mySkills.evalTokens')}</p>
                    <p className="text-sm font-medium text-content">
                      {evalResult.metrics.with_input_tokens +
                        evalResult.metrics.with_output_tokens +
                        evalResult.metrics.without_input_tokens +
                        evalResult.metrics.without_output_tokens}
                    </p>
                  </div>
                </div>
                <div className="space-y-2">
                  {evalResult.cases.map((item, index) => (
                    <div
                      key={`${item.prompt}-${index}`}
                      className="space-y-1 rounded-lg border border-line bg-surface/50 p-2 text-xs"
                    >
                      <p className="font-medium text-content">{item.prompt}</p>
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={cn(
                            'rounded-full border px-2 py-0.5',
                            item.with_skill.passed
                              ? 'border-mint/40 text-mint'
                              : 'border-red-500/30 text-red-300',
                          )}
                        >
                          {t('mySkills.evalWithSkill')}:{' '}
                          {item.with_skill.passed ? t('mySkills.evalPass') : t('mySkills.evalFail')}
                        </span>
                        <span
                          className={cn(
                            'rounded-full border px-2 py-0.5',
                            item.without_skill.passed
                              ? 'border-mint/40 text-mint'
                              : 'border-line text-content-muted',
                          )}
                        >
                          {t('mySkills.evalWithoutSkill')}:{' '}
                          {item.without_skill.passed
                            ? t('mySkills.evalPass')
                            : t('mySkills.evalFail')}
                        </span>
                      </div>
                      {item.with_skill.missing.length > 0 ? (
                        <p className="text-content-muted">
                          {t('mySkills.evalMissing')}: {item.with_skill.missing.join(', ')}
                        </p>
                      ) : null}
                      {item.with_skill.avoided.length > 0 ? (
                        <p className="text-content-muted">
                          {t('mySkills.evalAvoided')}: {item.with_skill.avoided.join(', ')}
                        </p>
                      ) : null}
                      <p className="whitespace-pre-wrap text-content-muted">
                        {item.with_skill.output.slice(0, 300)}
                        {item.with_skill.output.length > 300 ? '…' : ''}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            ) : null}
            {evalResult && evalDraft.trim() ? (
              <Button
                variant="secondary"
                size="sm"
                type="button"
                onClick={() => void handleApplyDraft()}
                disabled={applyingDraft}
                loading={applyingDraft}
              >
                {t('mySkills.evalApplyDraft')}
              </Button>
            ) : null}
          </section>
        ) : null}
      </div>
    </Modal>
  )
}
