import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { userSkillsApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { UserSkill } from '../../api/types'
import { Button } from '../ui/Button'
import { CheckIcon, PencilIcon, PlusIcon, RefreshIcon, SparklesIcon, TrashIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { isDocumentHidden } from '../../lib/visibility'
import { UserSkillEditorModal } from '../userSkills/UserSkillEditorModal'

/**
 * The "My skills" settings section (Step S2 of the skill-trust plan): lists the
 * current user's own skills, toggles their enabled state and opens the
 * import/edit modal. The role/tool catalog comes from the workspace.
 */
export function MySkillsSection(): JSX.Element {
  const { t } = useTranslation()
  const { agents, skills, userRoles } = useWorkspace()

  const [items, setItems] = useState<UserSkill[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const requestIdRef = useRef(0)
  // Guards against overlapping auto-refresh calls: while a fetch is in flight,
  // the interval/visibility triggers are no-ops so they never stack.
  const inFlightRef = useRef(false)

  const [editorTarget, setEditorTarget] = useState<{ skill: UserSkill | null } | null>(null)
  const [deleteConfirmId, setDeleteConfirmId] = useState<string | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [toggleBusyId, setToggleBusyId] = useState<string | null>(null)
  const [toggleError, setToggleError] = useState<string | null>(null)

  const refresh = useCallback(async (signal?: AbortSignal): Promise<void> => {
    if (inFlightRef.current) {
      // A fetch is already running (e.g. the interval fired while a mutation
      // refetch was in flight): skip to avoid overlapping requests.
      return
    }
    inFlightRef.current = true
    const requestId = requestIdRef.current + 1
    requestIdRef.current = requestId
    setLoading(true)
    setError(null)
    try {
      const list = await userSkillsApi.list(signal)
      if (requestIdRef.current === requestId) {
        setItems(list)
      }
    } catch (caught) {
      if (isAbortError(caught)) {
        return
      }
      if (requestIdRef.current === requestId) {
        setError(toUserMessage(caught))
      }
    } finally {
      inFlightRef.current = false
      if (requestIdRef.current === requestId) {
        setLoading(false)
      }
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void refresh(controller.signal)
    return () => controller.abort()
  }, [refresh])

  // Auto-refresh the list every 5 s, and catch up when the tab becomes visible
  // again, so skills changed on another device/tab show up without a manual
  // reload. Skips network polling while the page is hidden (BUG-007).
  useEffect(() => {
    const id = window.setInterval(() => {
      if (isDocumentHidden()) {
        return
      }
      void refresh()
    }, 5000)
    const onVisible = (): void => {
      if (isDocumentHidden()) {
        return
      }
      void refresh()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      window.clearInterval(id)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [refresh])

  async function handleDelete(id: string): Promise<void> {
    if (deleting) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      await userSkillsApi.remove(id)
      setDeleteConfirmId(null)
      await refresh()
    } catch (caught) {
      setDeleteError(toUserMessage(caught))
    } finally {
      setDeleting(false)
    }
  }

  async function handleToggle(skill: UserSkill): Promise<void> {
    if (toggleBusyId) {
      return
    }
    setToggleBusyId(skill.id)
    setToggleError(null)
    try {
      await userSkillsApi.update(skill.id, { enabled: !skill.enabled })
      await refresh()
    } catch (caught) {
      setToggleError(toUserMessage(caught))
    } finally {
      setToggleBusyId(null)
    }
  }

  function roleName(skill: UserSkill): string {
    if (skill.role_key) {
      return agents.find((agent) => agent.key === skill.role_key)?.name ?? skill.role_key
    }
    if (skill.user_role_key) {
      return userRoles.find((userRole) => userRole.key === skill.user_role_key)?.name ?? skill.user_role_key
    }
    return t('mySkills.noRole')
  }

  return (
    <section
      aria-labelledby="my-skills-title"
      aria-busy={loading || deleting || toggleBusyId !== null || undefined}
      className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <SparklesIcon className="h-4 w-4 text-accent-soft" />
          <h2 id="my-skills-title" className="text-sm font-semibold text-content">
            {t('mySkills.sectionTitle')}
          </h2>
        </div>
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => void refresh()}
            aria-label={t('mySkills.refresh')}
            className="rounded-lg p-1.5 text-content-muted transition-colors hover:bg-elevated/[0.08] hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <RefreshIcon className="h-4 w-4" />
          </button>
          <Button variant="secondary" size="sm" onClick={() => setEditorTarget({ skill: null })}>
            <PlusIcon className="h-4 w-4" />
            {t('mySkills.createButton')}
          </Button>
        </div>
      </div>
      <p className="mt-2 text-xs leading-5 text-content-muted">{t('mySkills.sectionDescription')}</p>

      {toggleError ? (
        <p role="alert" className="mt-3 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200">
          {toggleError}
        </p>
      ) : null}

      <div className="mt-4">
        {loading && items.length === 0 ? (
          <div className="flex justify-center py-4" aria-hidden="true">
            <Spinner size="sm" />
          </div>
        ) : error ? (
          <div role="alert" className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200">
            {error}
          </div>
        ) : items.length === 0 ? (
          <p className="text-sm text-content-muted">{t('mySkills.empty')}</p>
        ) : (
          <ul className="space-y-1.5">
            {items.map((skill) => {
              const confirming = deleteConfirmId === skill.id
              const busyToggle = toggleBusyId === skill.id
              return (
                <li
                  key={skill.id}
                  className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-elevated/[0.05] px-3 py-2"
                >
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm text-content">{skill.name}</p>
                    <p className="truncate text-xs text-content-muted">
                      {t('mySkills.roleLabel')}: {roleName(skill)}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <button
                      type="button"
                      aria-pressed={skill.enabled}
                      aria-label={
                        skill.enabled
                          ? t('mySkills.disableAria', { name: skill.name })
                          : t('mySkills.enableAria', { name: skill.name })
                      }
                      aria-busy={busyToggle || undefined}
                      disabled={toggleBusyId !== null}
                      onClick={() => void handleToggle(skill)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface/40 px-2 py-1 text-xs text-content-muted transition-colors hover:bg-elevated/[0.08] hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      {skill.enabled ? (
                        <CheckIcon className="h-3.5 w-3.5 text-accent-soft" />
                      ) : null}
                      {skill.enabled ? t('mySkills.on') : t('mySkills.off')}
                    </button>
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={t('mySkills.editAria', { name: skill.name })}
                      onClick={() => setEditorTarget({ skill })}
                    >
                      <PencilIcon className="h-4 w-4" />
                    </Button>
                    {confirming ? (
                      <Button
                        variant="danger"
                        size="sm"
                        disabled={deleting}
                        loading={deleting}
                        onClick={() => void handleDelete(skill.id)}
                      >
                        {t('mySkills.deleteConfirm')}
                      </Button>
                    ) : (
                      <Button
                        variant="ghost"
                        size="icon"
                        aria-label={t('mySkills.deleteAria', { name: skill.name })}
                        onClick={() => {
                          setDeleteConfirmId(skill.id)
                          setDeleteError(null)
                        }}
                      >
                        <TrashIcon className="h-4 w-4" />
                      </Button>
                    )}
                  </div>
                </li>
              )
            })}
          </ul>
        )}
      </div>

      {deleteError ? (
        <p role="alert" className="mt-3 text-sm text-red-300">
          {deleteError}
        </p>
      ) : null}

      {editorTarget ? (
        <UserSkillEditorModal
          key={editorTarget.skill?.id ?? 'new'}
          open
          onClose={() => setEditorTarget(null)}
          skill={editorTarget.skill}
          agents={agents}
          skills={skills}
          userRoles={userRoles}
          onSaved={() => void refresh()}
        />
      ) : null}
    </section>
  )
}