import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { agentTuningApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { AgentTuningItem, AgentTuningProposal, TuningKind } from '../../api/types'
import { formatDateTime } from '../../lib/format'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { AlertIcon, SparklesIcon } from '../ui/Icons'
import { Modal } from '../ui/Modal'

/**
 * "Improve answers / improve skills" explicit flow: explanation + conditions +
 * analysis proposal + apply + rollback to stock. Never runs automatically.
 */
export function AgentTuningSection(): JSX.Element {
  const { t } = useTranslation()
  const [items, setItems] = useState<AgentTuningItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [dialogKind, setDialogKind] = useState<TuningKind | null>(null)
  const [proposal, setProposal] = useState<AgentTuningProposal | null>(null)
  const [analyzing, setAnalyzing] = useState(false)
  const [applying, setApplying] = useState(false)
  const [rollbackKind, setRollbackKind] = useState<TuningKind | null>(null)
  const [rollingBack, setRollingBack] = useState(false)

  const load = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoading(true)
    setError(null)
    try {
      const state = await agentTuningApi.state(signal)
      setItems(state.items)
    } catch (caught) {
      if (!isAbortError(caught)) {
        setError(toUserMessage(caught))
      }
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load])

  const activeFor = (kind: TuningKind): AgentTuningItem | undefined =>
    items.find((item) => item.kind === kind)

  function openDialog(kind: TuningKind): void {
    setDialogKind(kind)
    setProposal(null)
    setError(null)
  }

  async function handleAnalyze(): Promise<void> {
    if (!dialogKind || analyzing) {
      return
    }
    setAnalyzing(true)
    setError(null)
    try {
      setProposal(await agentTuningApi.analyze(dialogKind))
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setAnalyzing(false)
    }
  }

  async function handleApply(): Promise<void> {
    if (!proposal || applying) {
      return
    }
    setApplying(true)
    setError(null)
    try {
      await agentTuningApi.apply({
        kind: proposal.kind,
        instructions: proposal.instructions,
        summary: proposal.summary,
      })
      setDialogKind(null)
      setProposal(null)
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setApplying(false)
    }
  }

  async function handleRollback(): Promise<void> {
    if (!rollbackKind || rollingBack) {
      return
    }
    setRollingBack(true)
    setError(null)
    try {
      await agentTuningApi.rollback(rollbackKind)
      setRollbackKind(null)
      await load()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setRollingBack(false)
    }
  }

  const cards: Array<{
    kind: TuningKind
    title: string
    description: string
  }> = [
    {
      kind: 'answer',
      title: t('tuning.answerTitle'),
      description: t('tuning.answerDescription'),
    },
    {
      kind: 'skills',
      title: t('tuning.skillsTitle'),
      description: t('tuning.skillsDescription'),
    },
  ]

  return (
    <section
      aria-labelledby="tuning-title"
      className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
    >
      <div className="flex items-start gap-2">
        <SparklesIcon className="mt-0.5 h-4 w-4 shrink-0 text-accent-soft" />
        <div>
          <h2 id="tuning-title" className="text-sm font-semibold text-content">
            {t('tuning.title')}
          </h2>
          <p className="mt-1 text-xs leading-5 text-content-muted">{t('tuning.description')}</p>
        </div>
      </div>

      {error && !dialogKind ? (
        <div
          role="alert"
          className="mt-4 flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      ) : null}

      <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2">
        {cards.map((card) => {
          const active = activeFor(card.kind)
          return (
            <div key={card.kind} className="rounded-xl border border-line bg-surface/60 p-4">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="text-sm font-medium text-content">{card.title}</h3>
                  <p className="mt-1 text-xs leading-5 text-content-muted">{card.description}</p>
                </div>
                <span
                  className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] ${
                    active
                      ? 'border-mint/40 text-mint'
                      : 'border-line text-content-muted'
                  }`}
                >
                  {active ? t('tuning.active') : t('tuning.stockActive')}
                </span>
              </div>
              {active ? (
                <p className="mt-2 text-[11px] leading-4 text-content-muted">
                  {active.summary || active.instructions.slice(0, 160)}
                  {active.applied_at ? ` · ${t('tuning.appliedAt', { date: formatDateTime(active.applied_at) })}` : ''}
                </p>
              ) : null}
              <div className="mt-3 flex flex-wrap gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => openDialog(card.kind)}
                  disabled={loading}
                >
                  {t('tuning.analyze')}
                </Button>
                {active ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setRollbackKind(card.kind)}
                  >
                    {t('tuning.rollback')}
                  </Button>
                ) : null}
              </div>
            </div>
          )
        })}
      </div>

      <Modal
        open={dialogKind !== null}
        onClose={() => {
          if (!analyzing && !applying) {
            setDialogKind(null)
          }
        }}
        title={dialogKind === 'skills' ? t('tuning.modalTitleSkills') : t('tuning.modalTitleAnswer')}
        size="md"
        footer={
          <>
            <Button
              variant="ghost"
              onClick={() => setDialogKind(null)}
              disabled={analyzing || applying}
            >
              {t('tuning.cancel')}
            </Button>
            {proposal ? (
              <Button variant="primary" onClick={() => void handleApply()} loading={applying}>
                {t('tuning.apply')}
              </Button>
            ) : (
              <Button
                variant="primary"
                onClick={() => void handleAnalyze()}
                loading={analyzing}
              >
                {analyzing ? t('tuning.analyzing') : t('tuning.run')}
              </Button>
            )}
          </>
        }
      >
        <div className="space-y-3 text-sm leading-6 text-content">
          <p>{t('tuning.modalIntro')}</p>
          <ul className="list-disc space-y-1 pl-5 text-xs text-content-muted">
            <li>{t('tuning.condition1')}</li>
            <li>{t('tuning.condition2')}</li>
            <li>{t('tuning.condition3')}</li>
          </ul>
          {error ? (
            <p role="alert" className="text-xs leading-5 text-red-300">
              {error}
            </p>
          ) : null}
          {proposal ? (
            <div className="space-y-3 rounded-xl border border-line bg-surface/60 p-3">
              <div>
                <p className="text-[11px] uppercase tracking-wide text-content-muted">
                  {t('tuning.proposalSummary')}
                </p>
                <p className="mt-1 text-sm text-content">{proposal.summary}</p>
              </div>
              <div>
                <p className="text-[11px] uppercase tracking-wide text-content-muted">
                  {t('tuning.proposalInstructions')}
                </p>
                <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap rounded-lg bg-surface-muted/60 px-3 py-2 font-sans text-xs leading-5 text-content">
                  {proposal.instructions}
                </pre>
              </div>
            </div>
          ) : null}
        </div>
      </Modal>

      <ConfirmDialog
        open={rollbackKind !== null}
        title={t('tuning.rollbackTitle')}
        description={t('tuning.rollbackDescription', {
          kind: rollbackKind === 'skills' ? t('tuning.skillsTitle') : t('tuning.answerTitle'),
        })}
        confirmLabel={t('tuning.rollback')}
        cancelLabel={t('tuning.cancel')}
        loading={rollingBack}
        onConfirm={() => void handleRollback()}
        onClose={() => setRollbackKind(null)}
      />
    </section>
  )
}
