import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { userPresetsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { Preset, UserPreset } from '../../api/types'
import { Button } from '../ui/Button'
import {
  CopyIcon,
  PencilIcon,
  PlusIcon,
  RefreshIcon,
  SparklesIcon,
  TrashIcon,
} from '../ui/Icons'
import { Modal } from '../ui/Modal'
import { Spinner } from '../ui/Spinner'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { UserPresetEditorModal } from './UserPresetEditorModal'

interface UserPresetManagerModalProps {
  open: boolean
  onClose: () => void
}

/** State for the currently open editor, opened from a built-in or an existing user preset. */
type EditorTarget = { basePreset: Preset | null; preset: UserPreset | null }

/**
 * Lists built-in presets (public fields only — never the base instructions),
 * the user's own presets, and lets the user duplicate/create/edit/delete them.
 */
export function UserPresetManagerModal({ open, onClose }: UserPresetManagerModalProps): JSX.Element | null {
  const { t } = useTranslation()
  const {
    presets,
    agents,
    skills,
    models,
    userPresets,
    userRoles,
    userPresetsLoading,
    userPresetsError,
    refreshUserPresets,
    startPresetChat,
    startUserPresetChat,
    creatingPresetKey,
    creatingUserPresetKey,
  } = useWorkspace()

  const [editorTarget, setEditorTarget] = useState<EditorTarget | null>(null)
  const [deleteConfirmId, setDeleteConfirmId] = useState<string | null>(null)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [deleting, setDeleting] = useState(false)

  const busyKey = creatingPresetKey ?? creatingUserPresetKey

  // Editor readiness: the catalog + models come from the workspace.
  const editorReady = useMemo(() => agents.length > 0, [agents])

  function openCreateFromScratch(): void {
    setEditorTarget({ basePreset: null, preset: null })
  }

  function openDuplicate(basePreset: Preset): void {
    setEditorTarget({ basePreset, preset: null })
  }

  function openEdit(preset: UserPreset): void {
    setEditorTarget({ basePreset: null, preset })
  }

  async function handleDelete(id: string): Promise<void> {
    if (deleting) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      await userPresetsApi.remove(id)
      await refreshUserPresets()
      setDeleteConfirmId(null)
    } catch (caught) {
      setDeleteError(toUserMessage(caught))
    } finally {
      setDeleting(false)
    }
  }

  function handleSaved(): void {
    void refreshUserPresets()
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={t('userPresets.managerTitle')}
      description={t('userPresets.managerDescription')}
      size="lg"
      footer={
        <>
          {deleteError ? (
            <p role="alert" className="mr-auto max-w-[60%] text-sm text-red-300">
              {deleteError}
            </p>
          ) : null}
          <Button variant="secondary" onClick={onClose}>
            {t('common.done')}
          </Button>
        </>
      }
    >
      <div className="flex items-center justify-between gap-2">
        <p className="text-sm font-medium text-content">{t('userPresets.builtinHeading')}</p>
        <button
          type="button"
          onClick={() => void refreshUserPresets()}
          aria-label={t('userPresets.refresh')}
          className="rounded-lg p-1.5 text-content-muted transition-colors hover:bg-elevated/[0.08] hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <RefreshIcon className="h-4 w-4" />
        </button>
      </div>
      <p className="mt-0.5 text-xs text-content-muted">{t('userPresets.builtinHint')}</p>
      <div className="mt-2 space-y-1.5">
        {presets.map((preset) => (
          <div
            key={preset.key}
            className="flex items-center gap-2 rounded-xl border border-line bg-elevated/[0.05] px-3 py-2"
          >
            <SparklesIcon className="h-4 w-4 shrink-0 text-accent-soft" />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm text-content">{preset.name}</p>
              {preset.description ? (
                <p className="truncate text-xs text-content-muted">{preset.description}</p>
              ) : null}
            </div>
            <Button variant="secondary" size="sm" onClick={() => openDuplicate(preset)}>
              <CopyIcon className="h-4 w-4" />
              {t('userPresets.duplicate')}
            </Button>
          </div>
        ))}
      </div>

      <div className="mt-5 flex items-center justify-between gap-2">
        <p className="text-sm font-medium text-content">{t('userPresets.myHeading')}</p>
        <Button variant="secondary" size="sm" onClick={openCreateFromScratch}>
          <PlusIcon className="h-4 w-4" />
          {t('userPresets.createScratch')}
        </Button>
      </div>

      {userPresetsLoading && userPresets.length === 0 ? (
        <div className="mt-2 flex justify-center py-4" aria-hidden="true">
          <Spinner size="sm" />
        </div>
      ) : userPresetsError ? (
        <div
          role="alert"
          className="mt-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          {userPresetsError}
        </div>
      ) : userPresets.length === 0 ? (
        <p className="mt-2 text-sm text-content-muted">{t('userPresets.myEmpty')}</p>
      ) : (
        <div className="mt-2 space-y-1.5">
          {userPresets.map((userPreset) => {
            const busy = busyKey === `user:${userPreset.id}`
            const confirming = deleteConfirmId === userPreset.id
            return (
              <div
                key={userPreset.id}
                className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-elevated/[0.05] px-3 py-2"
              >
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm text-content">{userPreset.name}</p>
                  {userPreset.description ? (
                    <p className="truncate text-xs text-content-muted">{userPreset.description}</p>
                  ) : (
                    <p className="truncate text-xs text-content-muted">
                      {t('userPresets.rolesCount', { count: userPreset.roles.length })}
                    </p>
                  )}
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={Boolean(busyKey)}
                    loading={busy}
                    aria-busy={busy || undefined}
                    onClick={() => void startUserPresetChat(userPreset.id)}
                  >
                    {t('userPresets.newChat')}
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={t('common.edit')}
                    onClick={() => openEdit(userPreset)}
                  >
                    <PencilIcon className="h-4 w-4" />
                  </Button>
                  {confirming ? (
                    <Button
                      variant="danger"
                      size="sm"
                      disabled={deleting}
                      loading={deleting}
                      onClick={() => void handleDelete(userPreset.id)}
                    >
                      {t('userPresets.confirmDelete')}
                    </Button>
                  ) : (
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={t('common.delete')}
                      onClick={() => {
                        setDeleteConfirmId(userPreset.id)
                        setDeleteError(null)
                      }}
                    >
                      <TrashIcon className="h-4 w-4" />
                    </Button>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      )}

      {/* A convenience quick-start of a built-in preset is kept for parity. */}
      <div className="mt-4 rounded-xl border border-dashed border-line p-3">
        <p className="text-xs text-content-muted">{t('userPresets.startBuiltinHint')}</p>
        <div className="mt-2 flex flex-wrap gap-2">
          {presets.slice(0, 4).map((preset) => (
            <Button
              key={preset.key}
              variant="secondary"
              size="sm"
              disabled={Boolean(busyKey)}
              loading={creatingPresetKey === preset.key}
              onClick={() => void startPresetChat(preset.key)}
            >
              {preset.name}
            </Button>
          ))}
        </div>
      </div>

      {editorTarget && editorReady ? (
        <UserPresetEditorModal
          key={editorTarget.preset?.id ?? editorTarget.basePreset?.key ?? 'new'}
          open
          onClose={() => setEditorTarget(null)}
          basePreset={editorTarget.basePreset}
          preset={editorTarget.preset}
          agents={agents}
          skills={skills}
          models={models}
          userRoles={userRoles}
          onSaved={handleSaved}
        />
      ) : null}
    </Modal>
  )
}