import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useAppLanguage } from '../../i18n/useAppLanguage'
import { speechLocale } from '../../lib/speech'
import { speechApi } from '../../api/endpoints'
import type { SpeechUsage } from '../../api/types'
import {
  MAX_VOICE_PITCH,
  MAX_VOICE_RATE,
  MIN_VOICE_PITCH,
  MIN_VOICE_RATE,
  normalizeVoiceSettings,
  pickBestVoice,
  readVoiceSettings,
  voiceMatchesLanguage,
  writeVoiceSettings,
  type VoiceSettings,
} from '../../lib/voiceSettings'
import { useSpeechSynthesis } from '../../hooks/useSpeechSynthesis'
import { Button } from '../ui/Button'
import { SpeakerIcon, SpeakerOffIcon } from '../ui/Icons'

export function VoiceSettingsSection(): JSX.Element {
  const { t } = useTranslation()
  const { language } = useAppLanguage()
  const locale = speechLocale(language)
  const synthesis = useSpeechSynthesis(locale)
  const [settings, setSettings] = useState<VoiceSettings>(() => readVoiceSettings())
  const [usage, setUsage] = useState<SpeechUsage | null>(null)

  async function refreshUsage(): Promise<void> {
    try {
      setUsage(await speechApi.usage())
    } catch {
      // Billing is a nicety; silence failures so it never breaks the settings page.
    }
  }

  useEffect(() => {
    void refreshUsage()
  }, [])

  const languageVoices = useMemo(
    () => synthesis.voices.filter((voice) => voiceMatchesLanguage(voice, locale)),
    [locale, synthesis.voices],
  )
  const automaticVoice = useMemo(
    () => pickBestVoice(synthesis.voices, locale, settings.voiceURI),
    [locale, settings.voiceURI, synthesis.voices],
  )
  const selectedVoiceURI = languageVoices.some(
    (voice) => voice.voiceURI === settings.voiceURI,
  )
    ? (settings.voiceURI ?? '')
    : ''

  function update(patch: Partial<VoiceSettings>): void {
    const next = normalizeVoiceSettings({ ...settings, ...patch })
    setSettings(next)
    writeVoiceSettings(next)
  }

  return (
    <section
      aria-labelledby="voice-title"
      className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
    >
      <div className="flex items-center gap-2">
        {synthesis.supported ? (
          <SpeakerIcon className="h-4 w-4 text-accent-soft" />
        ) : (
          <SpeakerOffIcon className="h-4 w-4 text-content-muted" />
        )}
        <h2 id="voice-title" className="text-sm font-semibold text-content">
          {t('settings.voiceTitle')}
        </h2>
      </div>
      <p className="mt-2 text-xs leading-5 text-content-muted">{t('settings.voiceDescription')}</p>

      {!synthesis.supported ? (
        <p className="mt-3 rounded-xl border border-amber-500/20 bg-amber-500/10 px-3 py-2.5 text-xs leading-5 text-amber-100">
          {t('settings.voiceUnsupported')}
        </p>
      ) : (
        <div className="mt-4 space-y-4">
          <div>
            <label
              htmlFor="voice-engine"
              className="text-xs font-medium text-content-muted"
            >
              {t('settings.voiceEngine')}
            </label>
            <select
              id="voice-engine"
              value={settings.engine}
              onChange={(event) =>
                update({ engine: event.target.value === 'server' ? 'server' : 'browser' })
              }
              className="mt-1.5 w-full rounded-xl border border-line bg-app/70 px-3 py-2 text-sm text-content outline-none transition-colors focus:border-accent/40 focus:ring-2 focus:ring-accent/30"
            >
              <option value="browser">{t('settings.voiceEngineBrowser')}</option>
              <option value="server">{t('settings.voiceEngineServer')}</option>
            </select>
          </div>

          {settings.engine === 'server' ? (
            <div>
              <label
                htmlFor="server-voice-select"
                className="text-xs font-medium text-content-muted"
              >
                {t('settings.serverVoice')}
              </label>
              <select
                id="server-voice-select"
                value={settings.serverVoice}
                disabled={synthesis.serverVoicesLoading || synthesis.serverVoices.length === 0}
                onChange={(event) => update({ serverVoice: event.target.value })}
                className="mt-1.5 w-full rounded-xl border border-line bg-app/70 px-3 py-2 text-sm text-content outline-none transition-colors focus:border-accent/40 focus:ring-2 focus:ring-accent/30 disabled:opacity-60"
              >
                <option value="">{t('settings.serverVoiceAuto')}</option>
                {synthesis.serverVoices.map((serverVoice) => (
                  <option key={serverVoice.id} value={serverVoice.id}>
                    {serverVoice.label}
                  </option>
                ))}
              </select>
              {synthesis.serverVoicesLoading ? (
                <p className="mt-1.5 text-[11px] text-content-muted">
                  {t('settings.serverVoiceLoading')}
                </p>
              ) : synthesis.serverVoices.length === 0 ? (
                <div className="mt-1.5 flex items-center gap-2">
                  <p className="text-[11px] text-content-muted">
                    {t('settings.serverVoiceEmpty')}
                  </p>
                  <button
                    type="button"
                    onClick={synthesis.reloadServerVoices}
                    className="text-[11px] font-medium text-accent-soft underline underline-offset-2 hover:text-accent"
                  >
                    {t('settings.serverVoiceReload')}
                  </button>
                </div>
              ) : null}
            </div>
          ) : (
            <div>
              <label
                htmlFor="voice-select"
                className="text-xs font-medium text-content-muted"
              >
                {t('settings.voiceLabel')}
              </label>
              <select
                id="voice-select"
                value={selectedVoiceURI}
                disabled={languageVoices.length === 0}
                onChange={(event) => update({ voiceURI: event.target.value || null })}
                className="mt-1.5 w-full rounded-xl border border-line bg-app/70 px-3 py-2 text-sm text-content outline-none transition-colors focus:border-accent/40 focus:ring-2 focus:ring-accent/30 disabled:opacity-60"
              >
                <option value="">{t('settings.voiceAuto')}</option>
                {languageVoices.map((voice) => (
                  <option key={voice.voiceURI} value={voice.voiceURI}>
                    {voice.name} ({voice.lang})
                  </option>
                ))}
              </select>
              <p className="mt-1.5 text-[11px] text-content-muted">
                {languageVoices.length === 0
                  ? t('settings.voiceNoVoices')
                  : automaticVoice
                    ? t('settings.voiceActive', { name: automaticVoice.name })
                    : null}
              </p>
            </div>
          )}

          <label className="block">
            <span className="flex items-center justify-between text-xs font-medium text-content-muted">
              <span>{t('settings.voiceRate')}</span>
              <span className="font-mono text-[11px] text-content-muted">
                {settings.rate.toFixed(2)}×
              </span>
            </span>
            <input
              type="range"
              min={MIN_VOICE_RATE}
              max={MAX_VOICE_RATE}
              step={0.05}
              value={settings.rate}
              onChange={(event) => update({ rate: Number(event.target.value) })}
              className="mt-2 w-full accent-accent"
            />
          </label>

          {settings.engine === 'server' ? (
            <p className="text-[11px] text-content-muted">
              {t('settings.voicePitchServerHint')}
            </p>
          ) : (
            <label className="block">
              <span className="flex items-center justify-between text-xs font-medium text-content-muted">
                <span>{t('settings.voicePitch')}</span>
                <span className="font-mono text-[11px] text-content-muted">
                  {settings.pitch.toFixed(2)}
                </span>
              </span>
              <input
                type="range"
                min={MIN_VOICE_PITCH}
                max={MAX_VOICE_PITCH}
                step={0.05}
                value={settings.pitch}
                onChange={(event) => update({ pitch: Number(event.target.value) })}
                className="mt-2 w-full accent-accent"
              />
            </label>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                if (synthesis.speaking) {
                  synthesis.stop()
                  return
                }
                synthesis.speak(t('settings.voiceSample'))
                void refreshUsage()
              }}
            >
              {synthesis.speaking ? t('settings.voiceStop') : t('settings.voiceTest')}
            </Button>
            <span className="text-[11px] text-content-muted">{t('settings.voiceHint')}</span>
            {synthesis.noticeKey ? (
              <span role="status" className="w-full text-[11px] text-amber-100">
                {t(synthesis.noticeKey)}
              </span>
            ) : null}
          </div>

          {usage ? (
            <div className="rounded-xl border border-line bg-app/40 px-3 py-2.5">
              <p className="text-[11px] font-medium text-content-muted">
                {t('settings.voiceUsageTitle')}
              </p>
              <p className="mt-1 text-xs text-content">
                {t('settings.voiceUsageMonth', {
                  characters: usage.month_characters.toLocaleString(),
                  cost: usage.month_cost_rub.toFixed(2),
                })}
              </p>
              <p className="mt-0.5 text-[11px] text-content-muted">
                {t('settings.voiceUsageTotal', {
                  characters: usage.characters.toLocaleString(),
                  cost: usage.cost_rub.toFixed(2),
                })}
              </p>
            </div>
          ) : null}
        </div>
      )}
    </section>
  )
}
