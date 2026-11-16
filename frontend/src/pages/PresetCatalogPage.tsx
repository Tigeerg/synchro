import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useWorkspace } from '../workspace/WorkspaceContext'
import { Button } from '../components/ui/Button'
import { EmptyState } from '../components/ui/EmptyState'
import { AlertIcon, ChevronLeftIcon, PencilIcon, RefreshIcon, SparklesIcon } from '../components/ui/Icons'
import { Spinner } from '../components/ui/Spinner'
import { UserPresetManagerModal } from '../components/userPresets/UserPresetManagerModal'

/**
 * "Preset roles" catalog (Idea 2.1): ready-made role bundles with the typical
 * tasks each one covers, and a one-click way to open a chat with that preset.
 */
export function PresetCatalogPage(): JSX.Element {
  const { t } = useTranslation()
  const {
    presets,
    agents,
    catalogLoading,
    catalogError,
    refreshCatalog,
    startPresetChat,
    creatingPresetKey,
    presetChatError,
  } = useWorkspace()

  const agentNames = useMemo(() => {
    const map = new Map<string, string>()
    for (const agent of agents) {
      map.set(agent.key, agent.name)
    }
    return map
  }, [agents])

  const error = catalogError ?? presetChatError
  const busy = creatingPresetKey !== null
  const [manageOpen, setManageOpen] = useState(false)

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="flex items-center gap-2 border-b border-line px-3 py-2.5 sm:px-5">
        <Link
          to="/"
          className="inline-flex items-center gap-1 rounded-lg px-1.5 py-1 text-sm text-content-muted transition-colors hover:bg-elevated/[0.06] hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <ChevronLeftIcon className="h-4 w-4" />
          {t('presetCatalog.backToChats')}
        </Link>
        <h1 className="min-w-0 flex-1 truncate text-base font-semibold text-content">
          {t('presetCatalog.title')}
        </h1>
        <Button
          variant="ghost"
          size="icon"
          onClick={() => void refreshCatalog()}
          aria-label={t('common.retry')}
        >
          <RefreshIcon />
        </Button>
        <Button
          variant="secondary"
          size="sm"
          icon={<PencilIcon className="h-4 w-4" />}
          onClick={() => setManageOpen(true)}
        >
          {t('presetCatalog.myPresets')}
        </Button>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-5xl space-y-5 px-3 py-5 sm:px-6">
          <p className="text-sm text-content-muted">{t('presetCatalog.subtitle')}</p>

          {error ? (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
            >
              <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          ) : null}

          {catalogLoading && presets.length === 0 ? (
            <div className="flex justify-center py-10">
              <Spinner size="sm" label={t('tasks.loading')} />
            </div>
          ) : presets.length === 0 ? (
            <EmptyState compact title={t('presetCatalog.empty')} />
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {presets.map((preset) => {
                const roles = preset.default_agent_keys
                  .map((key) => agentNames.get(key) ?? key)
                  .filter(Boolean)
                const tasks = preset.sample_tasks ?? []
                const isBusy = creatingPresetKey === preset.key
                return (
                  <article
                    key={preset.key}
                    className="flex flex-col rounded-2xl border border-line bg-surface/60 p-4"
                  >
                    <h2 className="text-sm font-semibold text-content">{preset.name}</h2>
                    <p className="mt-1 text-xs leading-5 text-content-muted">
                      {preset.description}
                    </p>

                    {roles.length > 0 ? (
                      <div className="mt-3">
                        <p className="text-[10px] font-medium uppercase tracking-wide text-content-muted">
                          {t('presetCatalog.roles')}
                        </p>
                        <div className="mt-1 flex flex-wrap gap-1">
                          {roles.map((role) => (
                            <span
                              key={role}
                              className="rounded-full bg-elevated/[0.08] px-2 py-0.5 text-[11px] text-content-muted"
                            >
                              {role}
                            </span>
                          ))}
                        </div>
                      </div>
                    ) : null}

                    {tasks.length > 0 ? (
                      <div className="mt-3 flex-1">
                        <p className="text-[10px] font-medium uppercase tracking-wide text-content-muted">
                          {t('presetCatalog.tasks')}
                        </p>
                        <ul className="mt-1 space-y-0.5 text-xs leading-5 text-content">
                          {tasks.map((task) => (
                            <li key={task} className="flex gap-1.5">
                              <span className="text-accent-soft" aria-hidden="true">
                                •
                              </span>
                              <span className="min-w-0">{task}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    ) : (
                      <div className="flex-1" />
                    )}

                    <Button
                      variant="secondary"
                      size="sm"
                      className="mt-4 w-full"
                      onClick={() => void startPresetChat(preset.key)}
                      disabled={busy}
                      icon={isBusy ? <Spinner size="sm" /> : <SparklesIcon className="h-4 w-4" />}
                    >
                      {isBusy ? t('presetCatalog.starting') : t('presetCatalog.start')}
                    </Button>
                  </article>
                )
              })}
            </div>
          )}
        </div>
      </div>

      <UserPresetManagerModal open={manageOpen} onClose={() => setManageOpen(false)} />
    </div>
  )
}
