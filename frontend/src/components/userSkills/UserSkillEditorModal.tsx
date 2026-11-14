import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { userSkillsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { Agent, Skill, UserRole, UserSkill, UserSkillCreate, UserSkillUpdate } from '../../api/types'
import { cn } from '../../lib/cn'
import { Button } from '../ui/Button'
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

/**
 * Imports a SKILL.md (from pasted text or a GitHub URL) as a user skill, binds
 * it to a role and configures the allowlist of catalog tools it may call.
 * Editing an existing skill skips the import step and updates in place.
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
  const [enabled, setEnabled] = useState(true)

  const [importing, setImporting] = useState(false)
  const [imported, setImported] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const editing = skill !== null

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
    if (skill) {
      setTargetId(skill.id)
      setName(skill.name)
      setDescription(skill.description)
      // Reads never include `instruction_body` (by contract), so there is no
      // body to pre-fill when editing an existing skill. Leave it empty — the
      // body field is hidden in edit mode (see below).
      setInstructionBody('')
      setRoleKey(skill.role_key)
      setUserRoleKey(skill.user_role_key)
      setAllowlist(skill.tool_allowlist ?? [])
      setEnabled(skill.enabled)
    } else {
      setTargetId(null)
      setName('')
      setDescription('')
      setInstructionBody('')
      setRoleKey(null)
      setUserRoleKey(null)
      setAllowlist([])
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
    setEnabled(created.enabled)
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

  const importSourcePresent = sourceMode === 'text' ? text.trim().length > 0 : url.trim().length > 0
  // Editing an existing skill reloads no body (reads never include it), so the
  // body is only required when importing/creating a skill. Never trim an
  // undefined value — fall back to an empty string defensively.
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
    // skill the server never returned the body, so we must NOT send it — that
    // would overwrite it with an empty/absent string.
    if (!editing) {
      payload.instruction_body = instructionBody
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

  const catalogRoleOptions = agents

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
      </div>
    </Modal>
  )
}