import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { projectsApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type {
  ProjectHookEvent,
  ProjectHookOnFailure,
  ProjectHookSpec,
} from '../../api/types'
import { Button } from '../ui/Button'
import { PlusIcon, TrashIcon } from '../ui/Icons'
import { controlClassName, Input } from '../ui/Input'
import { Spinner } from '../ui/Spinner'

const HOOK_EVENTS: ProjectHookEvent[] = ['pre_tool', 'post_tool', 'stop']
const FAILURE_OPTIONS: ProjectHookOnFailure[] = ['block', 'warn']

interface HookDraft {
  key: string
  name: string
  event: ProjectHookEvent
  matcher: string
  command: string
  timeout: string
  onFailure: ProjectHookOnFailure
}

function toDraft(hook: ProjectHookSpec, index: number): HookDraft {
  const matcher = Array.isArray(hook.matcher)
    ? hook.matcher.join(', ')
    : (hook.matcher ?? '')
  const event = hook.event
  return {
    key: `hook-${index}`,
    name: hook.name ?? '',
    event,
    matcher,
    command: hook.command.join(' '),
    timeout: String(hook.timeout_seconds ?? 10),
    onFailure: event === 'post_tool' ? 'warn' : (hook.on_failure ?? 'block'),
  }
}

function splitMatcher(value: string): string[] {
  return value
    .split(/[,\s]+/)
    .map((part) => part.trim())
    .filter(Boolean)
}

function splitCommand(value: string): string[] {
  return value.trim().split(/\s+/).filter(Boolean)
}

interface ProjectHooksSectionProps {
  projectId: string
}

/**
 * Project hooks (2.7.22): pre_tool / post_tool / stop commands stored in
 * `.synchro/hooks.json`. Loads its own data; rows are edited locally and saved
 * in one PUT so validation errors are shown in one place.
 */
export function ProjectHooksSection({
  projectId,
}: ProjectHooksSectionProps): JSX.Element {
  const { t } = useTranslation()
  const formId = useId()
  const nextKey = useRef(0)

  const [hooks, setHooks] = useState<HookDraft[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [configError, setConfigError] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const [saving, setSaving] = useState(false)

  const load = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      setLoading(true)
      setLoadError(null)
      try {
        const response = await projectsApi.hooks(projectId, signal)
        setHooks(response.hooks.map(toDraft))
        setConfigError(response.error)
        nextKey.current = response.hooks.length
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

  function updateHook(key: string, patch: Partial<HookDraft>): void {
    setSaved(false)
    setFormError(null)
    setHooks((current) =>
      current.map((row) => (row.key === key ? { ...row, ...patch } : row)),
    )
  }

  function changeEvent(key: string, event: ProjectHookEvent): void {
    setSaved(false)
    setFormError(null)
    setHooks((current) =>
      current.map((row) => {
        if (row.key !== key) {
          return row
        }
        const onFailure =
          event === 'post_tool'
            ? 'warn'
            : row.event === 'post_tool'
              ? 'block'
              : row.onFailure
        return { ...row, event, onFailure }
      }),
    )
  }

  function addHook(): void {
    nextKey.current += 1
    setSaved(false)
    setFormError(null)
    setHooks((current) => [
      ...current,
      {
        key: `new-${nextKey.current}`,
        name: '',
        event: 'pre_tool',
        matcher: '',
        command: '',
        timeout: '10',
        onFailure: 'block',
      },
    ])
  }

  function removeHook(key: string): void {
    setSaved(false)
    setFormError(null)
    setHooks((current) => current.filter((row) => row.key !== key))
  }

  async function handleSave(): Promise<void> {
    if (saving) {
      return
    }
    setSaved(false)
    setFormError(null)
    const payload: ProjectHookSpec[] = []
    for (let index = 0; index < hooks.length; index += 1) {
      const row = hooks[index]
      const command = splitCommand(row.command)
      if (command.length === 0) {
        setFormError(t('project.hooks.errorCommand', { index: index + 1 }))
        return
      }
      const timeout = Number(row.timeout)
      if (!Number.isInteger(timeout) || timeout < 1 || timeout > 30) {
        setFormError(t('project.hooks.errorTimeout', { index: index + 1 }))
        return
      }
      const item: ProjectHookSpec = {
        event: row.event,
        command,
        timeout_seconds: timeout,
        on_failure: row.event === 'post_tool' ? 'warn' : row.onFailure,
      }
      const name = row.name.trim()
      if (name) {
        item.name = name
      }
      if (row.event !== 'stop') {
        const matcher = splitMatcher(row.matcher)
        if (matcher.length === 0) {
          setFormError(t('project.hooks.errorMatcher', { index: index + 1 }))
          return
        }
        item.matcher = matcher.length === 1 ? matcher[0] : matcher
      }
      payload.push(item)
    }
    setSaving(true)
    try {
      const response = await projectsApi.setHooks(projectId, { hooks: payload })
      setHooks(response.hooks.map(toDraft))
      setConfigError(response.error)
      nextKey.current = response.hooks.length
      setSaved(true)
    } catch (caught) {
      setFormError(toUserMessage(caught))
    } finally {
      setSaving(false)
    }
  }

  return (
    <section
      aria-labelledby={`${formId}-title`}
      aria-busy={loading || saving || undefined}
      className="space-y-3"
    >
      <h2 id={`${formId}-title`} className="sr-only">
        {t('project.hooks.title')}
      </h2>
      <p className="text-xs leading-5 text-content-muted">
        {t('project.hooks.description')}
      </p>

      {configError ? (
        <p
          role="alert"
          className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-sm text-amber-100"
        >
          {t('project.hooks.configError', { error: configError })}
        </p>
      ) : null}

      {loading && hooks.length === 0 ? (
        <div className="flex justify-center py-4">
          <Spinner size="sm" label={t('project.hooks.loading')} />
        </div>
      ) : loadError ? (
        <div
          role="alert"
          className="rounded-xl border border-red-500/20 bg-red-500/5 p-3 text-sm text-red-200"
        >
          <p>{t('project.hooks.loadError')}</p>
          <p className="mt-1">{loadError}</p>
          <Button
            variant="secondary"
            size="sm"
            className="mt-3"
            onClick={() => void load()}
          >
            {t('common.retry')}
          </Button>
        </div>
      ) : (
        <>
          {hooks.length === 0 ? (
            <p className="rounded-xl border border-dashed border-line px-3 py-4 text-sm text-content-muted">
              {t('project.hooks.emptyText')}
            </p>
          ) : (
            <ul className="space-y-3">
              {hooks.map((row, index) => {
                const rowId = `${formId}-${row.key}`
                const isStop = row.event === 'stop'
                const isPost = row.event === 'post_tool'
                return (
                  <li
                    key={row.key}
                    className="space-y-3 rounded-xl border border-line bg-surface/40 p-3"
                  >
                    <div className="grid gap-3 sm:grid-cols-2">
                      <Input
                        label={t('project.hooks.nameLabel')}
                        value={row.name}
                        onChange={(event) =>
                          updateHook(row.key, { name: event.target.value })
                        }
                        placeholder={t('project.hooks.namePlaceholder')}
                        maxLength={60}
                        autoComplete="off"
                        spellCheck={false}
                      />
                      <div className="space-y-1.5">
                        <label
                          htmlFor={`${rowId}-event`}
                          className="block text-sm font-medium text-content"
                        >
                          {t('project.hooks.eventLabel')}
                        </label>
                        <select
                          id={`${rowId}-event`}
                          value={row.event}
                          onChange={(event) =>
                            changeEvent(row.key, event.target.value as ProjectHookEvent)
                          }
                          className={controlClassName}
                        >
                          {HOOK_EVENTS.map((event) => (
                            <option key={event} value={event}>
                              {t(`project.hooks.event.${event}`)}
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>

                    <div className="grid gap-3 sm:grid-cols-2">
                      <Input
                        label={t('project.hooks.matcherLabel')}
                        value={row.matcher}
                        onChange={(event) =>
                          updateHook(row.key, { matcher: event.target.value })
                        }
                        placeholder={t('project.hooks.matcherPlaceholder')}
                        hint={t('project.hooks.matcherHint')}
                        disabled={isStop}
                        maxLength={120}
                        autoComplete="off"
                        spellCheck={false}
                      />
                      <Input
                        label={t('project.hooks.commandLabel')}
                        value={row.command}
                        onChange={(event) =>
                          updateHook(row.key, { command: event.target.value })
                        }
                        placeholder={t('project.hooks.commandPlaceholder')}
                        hint={t('project.hooks.commandHint')}
                        maxLength={300}
                        autoComplete="off"
                        spellCheck={false}
                      />
                    </div>

                    <div className="flex flex-wrap items-end gap-3">
                      <Input
                        label={t('project.hooks.timeoutLabel')}
                        type="number"
                        min={1}
                        max={30}
                        value={row.timeout}
                        onChange={(event) =>
                          updateHook(row.key, { timeout: event.target.value })
                        }
                        containerClassName="w-28"
                      />
                      <div className="space-y-1.5">
                        <label
                          htmlFor={`${rowId}-failure`}
                          className="block text-sm font-medium text-content"
                        >
                          {t('project.hooks.onFailureLabel')}
                        </label>
                        <select
                          id={`${rowId}-failure`}
                          value={row.onFailure}
                          disabled={isPost}
                          onChange={(event) =>
                            updateHook(row.key, {
                              onFailure: event.target.value as ProjectHookOnFailure,
                            })
                          }
                          className={controlClassName}
                        >
                          {FAILURE_OPTIONS.map((option) => (
                            <option key={option} value={option}>
                              {t(`project.hooks.onFailure.${option}`)}
                            </option>
                          ))}
                        </select>
                      </div>
                      {isPost ? (
                        <p className="pb-2 text-xs text-content-muted">
                          {t('project.hooks.postWarnHint')}
                        </p>
                      ) : null}
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        className="ml-auto text-content-muted hover:text-rose-200"
                        aria-label={t('project.hooks.removeAria', {
                          name:
                            row.name.trim() ||
                            t('project.hooks.unnamed', { index: index + 1 }),
                        })}
                        onClick={() => removeHook(row.key)}
                      >
                        <TrashIcon className="h-4 w-4" />
                        {t('project.hooks.remove')}
                      </Button>
                    </div>
                  </li>
                )
              })}
            </ul>
          )}

          <div className="flex flex-wrap items-center gap-3">
            <Button
              type="button"
              variant="secondary"
              size="sm"
              icon={<PlusIcon className="h-4 w-4" />}
              onClick={addHook}
            >
              {t('project.hooks.add')}
            </Button>
            <Button
              type="button"
              variant="primary"
              size="sm"
              loading={saving}
              disabled={saving}
              onClick={() => void handleSave()}
            >
              {t('project.hooks.save')}
            </Button>
            {saved ? (
              <span role="status" className="text-xs text-emerald-200">
                {t('project.hooks.saved')}
              </span>
            ) : null}
          </div>
          {formError ? (
            <p role="alert" className="text-sm text-red-300">
              {formError}
            </p>
          ) : null}
        </>
      )}
    </section>
  )
}
