import { useEffect, useId, useMemo, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { providerProfilesApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  ProviderKind,
  ProviderProfile,
  ProviderProfileCreate,
} from '../../api/types'
import { cn } from '../../lib/cn'
import {
  PROVIDER_KINDS,
  inferPriceCurrency,
  parsePricesText,
  providerKindKey,
  serializePrices,
  shouldShowRubRate,
} from '../../lib/providers'
import { Button } from '../ui/Button'
import { AlertIcon, KeyIcon } from '../ui/Icons'
import { controlClassName, Input } from '../ui/Input'
import { Modal } from '../ui/Modal'
import { ModelDiscovery } from './ModelDiscovery'

interface ProviderProfileDialogProps {
  open: boolean
  profile: ProviderProfile | null
  onClose: () => void
  onSaved: () => void
}

interface FormErrors {
  name: boolean
  baseUrl: string | null
  models: boolean
  apiKey: boolean
}

const EMPTY_ERRORS: FormErrors = {
  name: false,
  baseUrl: null,
  models: false,
  apiKey: false,
}

export function ProviderProfileDialog({
  open,
  profile,
  onClose,
  onSaved,
}: ProviderProfileDialogProps): JSX.Element {
  const { t } = useTranslation()
  const formId = useId()
  const isEdit = profile !== null
  const [name, setName] = useState('')
  const [kind, setKind] = useState<ProviderKind>('openai_compatible')
  const [baseUrl, setBaseUrl] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [proxyUrl, setProxyUrl] = useState('')
  const [removeProxy, setRemoveProxy] = useState(false)
  const [rateUsd, setRateUsd] = useState('')
  const [discoveredCurrency, setDiscoveredCurrency] = useState<'RUB' | 'USD' | null>(null)
  const [models, setModels] = useState<string[]>([])
  const [imageModels, setImageModels] = useState<string[]>([])
  const [videoModels, setVideoModels] = useState<string[]>([])
  const [speechModels, setSpeechModels] = useState<string[]>([])
  const [modelProviders, setModelProviders] = useState<Record<string, string>>({})
  const [defaultModel, setDefaultModel] = useState('')
  const [defaultImageModel, setDefaultImageModel] = useState('')
  const [defaultVideoModel, setDefaultVideoModel] = useState('')
  const [defaultAudioModel, setDefaultAudioModel] = useState('')
  const [pricesText, setPricesText] = useState('')
  const [enabled, setEnabled] = useState(true)
  const [errors, setErrors] = useState<FormErrors>(EMPTY_ERRORS)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!open) {
      return
    }
    setName(profile?.name ?? '')
    setKind(profile?.kind ?? 'openai_compatible')
    setBaseUrl(profile?.base_url ?? '')
    setApiKey('')
    setProxyUrl('')
    setRemoveProxy(false)
    setRateUsd(profile?.rub_per_usd != null ? String(profile.rub_per_usd) : '')
    setDiscoveredCurrency(null)
    setModels(profile?.models ?? [])
    setImageModels(profile?.image_models ?? [])
    setVideoModels(profile?.video_models ?? [])
    setSpeechModels(profile?.speech_models ?? [])
    setModelProviders(profile?.model_providers ?? {})
    setDefaultModel(profile?.default_model ?? '')
    setDefaultImageModel(profile?.default_image_model ?? '')
    setDefaultVideoModel(profile?.default_video_model ?? '')
    setDefaultAudioModel(profile?.default_audio_model ?? '')
    setPricesText(profile ? serializePrices(profile.prices) : '')
    setEnabled(profile?.enabled ?? true)
    setErrors(EMPTY_ERRORS)
    setSubmitError(null)
    setSubmitting(false)
  }, [open, profile])

  const parsedPrices = useMemo(() => parsePricesText(pricesText), [pricesText])
  const effectiveDefault = models.includes(defaultModel) ? defaultModel : models[0] ?? ''
  const showRate = shouldShowRubRate(kind, baseUrl, discoveredCurrency)

  // A new base URL means the previous discovery no longer describes it.
  useEffect(() => {
    setDiscoveredCurrency(null)
  }, [kind, baseUrl])

  useEffect(() => {
    if (models.length > 0 && !models.includes(defaultModel)) {
      setDefaultModel(models[0] ?? '')
    }
  }, [models, defaultModel])

  /**
   * Category defaults must always be one of the selected models of that
   * category; otherwise they'd select a hidden/removed model, so they reset.
   */
  useEffect(() => {
    if (imageModels.length === 0 || !imageModels.includes(defaultImageModel)) {
      setDefaultImageModel('')
    }
  }, [imageModels, defaultImageModel])

  useEffect(() => {
    if (videoModels.length === 0 || !videoModels.includes(defaultVideoModel)) {
      setDefaultVideoModel('')
    }
  }, [videoModels, defaultVideoModel])

  useEffect(() => {
    if (speechModels.length === 0 || !speechModels.includes(defaultAudioModel)) {
      setDefaultAudioModel('')
    }
  }, [speechModels, defaultAudioModel])

  function validate(): FormErrors {
    const trimmedBase = baseUrl.trim()
    let baseUrlError: string | null = null
    if (kind === 'openai_compatible' && !trimmedBase) {
      baseUrlError = t('providers.form.baseUrlRequired')
    } else if (trimmedBase && !/^https?:\/\//i.test(trimmedBase)) {
      baseUrlError = t('providers.form.baseUrlInvalid')
    }
    return {
      name: name.trim().length === 0,
      baseUrl: baseUrlError,
      models: models.length === 0,
      apiKey: apiKey.trim().length === 0 && !profile?.has_key,
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    if (submitting) {
      return
    }
    const nextErrors = validate()
    setErrors(nextErrors)
    setSubmitError(null)
    if (nextErrors.name || nextErrors.baseUrl || nextErrors.models || nextErrors.apiKey) {
      return
    }
    setSubmitting(true)
    try {
      const payload: ProviderProfileCreate = {
        name: name.trim(),
        kind,
        base_url: baseUrl.trim() ? baseUrl.trim() : null,
        models,
        image_models: imageModels,
        video_models: videoModels,
        speech_models: speechModels,
        model_providers: modelProviders,
        default_model: effectiveDefault,
        default_image_model: defaultImageModel || null,
        default_video_model: defaultVideoModel || null,
        default_audio_model: defaultAudioModel || null,
        prices: parsedPrices.prices,
        enabled,
      }
      if (apiKey.trim()) {
        payload.api_key = apiKey.trim()
      }
      if (proxyUrl.trim()) {
        payload.proxy_url = proxyUrl.trim()
      } else if (removeProxy) {
        payload.proxy_url = ''
      }
      const currency = discoveredCurrency ?? inferPriceCurrency(kind, baseUrl)
      if (showRate) {
        payload.rub_per_usd = rateUsd.trim() ? Number(rateUsd) : null
      } else if (currency === 'RUB') {
        // AITunnel publishes RUB prices: a stale USD rate would be misleading.
        payload.rub_per_usd = null
      } else {
        // Unknown provider: do not silently erase a previously saved rate.
        payload.rub_per_usd = profile?.rub_per_usd ?? null
      }
      if (profile) {
        await providerProfilesApi.update(profile.id, payload)
      } else {
        await providerProfilesApi.create(payload)
      }
      onSaved()
      onClose()
    } catch (caught) {
      setSubmitError(toUserMessage(caught))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={() => {
        if (!submitting) {
          onClose()
        }
      }}
      title={isEdit ? t('providers.form.editTitle') : t('providers.form.createTitle')}
      description={
        isEdit ? t('providers.form.editDescription') : t('providers.form.createDescription')
      }
      size="lg"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={submitting}>
            {t('common.cancel')}
          </Button>
          <Button type="submit" form={formId} variant="primary" loading={submitting}>
            {isEdit ? t('providers.form.submitEdit') : t('providers.form.submitCreate')}
          </Button>
        </>
      }
    >
      <form id={formId} className="space-y-4" onSubmit={(event) => void handleSubmit(event)}>
        <div className="flex items-start gap-2 rounded-xl border border-accent/15 bg-accent/[0.05] px-3 py-2.5">
          <KeyIcon className="mt-0.5 h-4 w-4 shrink-0 text-accent-soft" />
          <p className="text-xs leading-5 text-content-muted">{t('providers.keySecurity')}</p>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <Input
            label={t('providers.form.nameLabel')}
            value={name}
            onChange={(event) => {
              setName(event.target.value)
              setErrors((current) => ({ ...current, name: false }))
            }}
            placeholder={t('providers.form.namePlaceholder')}
            maxLength={120}
            autoComplete="off"
            error={errors.name ? t('providers.form.nameRequired') : null}
          />

          <div className="space-y-1.5">
            <label htmlFor={`${formId}-kind`} className="block text-sm font-medium text-content">
              {t('providers.form.kindLabel')}
            </label>
            <select
              id={`${formId}-kind`}
              value={kind}
              onChange={(event) => {
                setKind(event.target.value as ProviderKind)
                setErrors((current) => ({ ...current, baseUrl: null, apiKey: false }))
              }}
              className={cn(controlClassName, 'h-11 py-0')}
            >
              {PROVIDER_KINDS.map((value) => (
                <option key={value} value={value}>
                  {t(providerKindKey(value))}
                </option>
              ))}
            </select>
          </div>
        </div>

        <Input
          label={t('providers.form.baseUrlLabel')}
          value={baseUrl}
          onChange={(event) => {
            setBaseUrl(event.target.value)
            setErrors((current) => ({ ...current, baseUrl: null }))
          }}
          placeholder={t('providers.form.baseUrlPlaceholder')}
          hint={t('providers.form.baseUrlHint')}
          error={errors.baseUrl}
          inputMode="url"
          maxLength={500}
          autoComplete="off"
        />

        <Input
          label={t('providers.form.apiKeyLabel')}
          type="password"
          value={apiKey}
          onChange={(event) => {
            setApiKey(event.target.value)
            setErrors((current) => ({ ...current, apiKey: false }))
          }}
          placeholder={
            isEdit
              ? profile?.api_key_hint
                ? `••••${profile.api_key_hint}`
                : t('providers.form.apiKeyEditPlaceholder')
              : t('providers.form.apiKeyCreatePlaceholder')
          }
          hint={t('providers.form.apiKeyHint')}
          error={errors.apiKey ? t('providers.form.apiKeyRequired') : null}
          autoComplete="new-password"
        />

        <Input
          label={t('providers.form.proxyLabel')}
          type="text"
          value={proxyUrl}
          onChange={(event) => setProxyUrl(event.target.value)}
          placeholder={t('providers.form.proxyPlaceholder')}
          hint={
            isEdit && profile?.has_proxy
              ? removeProxy
                ? t('providers.form.proxyWillRemove')
                : `${t('providers.form.proxySetHint')} (••••${profile.proxy_url_hint ?? ''})`
              : t('providers.form.proxyHint')
          }
          inputMode="url"
          maxLength={500}
          autoComplete="off"
        />
        {isEdit && profile?.has_proxy ? (
          <label className="flex items-center gap-2 text-sm text-content-muted">
            <input
              type="checkbox"
              checked={removeProxy}
              onChange={(event) => setRemoveProxy(event.target.checked)}
            />
            {t('providers.form.proxyRemove')}
          </label>
        ) : null}

        {showRate ? (
          <Input
            label={t('providers.form.rateLabel')}
            type="number"
            min={0}
            step="0.01"
            inputMode="decimal"
            value={rateUsd}
            onChange={(event) => setRateUsd(event.target.value)}
            placeholder={t('providers.form.ratePlaceholder')}
            hint={t('providers.form.rateHint')}
          />
        ) : null}

        <ModelDiscovery
          kind={kind}
          baseUrl={baseUrl}
          apiKey={apiKey}
          proxyUrl={proxyUrl}
          rubPerUsd={showRate && rateUsd.trim() ? Number(rateUsd) : undefined}
          profile={profile}
          onPriceCurrencyChange={setDiscoveredCurrency}
          selectedModels={models}
          onChange={(next, meta) => {
            setModels(next)
            setModelProviders(meta.providers)
            if (Object.keys(meta.prices).length > 0) {
              const current = parsePricesText(pricesText)
              setPricesText(
                serializePrices({ ...(current.invalid ? {} : current.prices), ...meta.prices }),
              )
            }
            setErrors((current) => ({ ...current, models: false }))
          }}
          selectedImageModels={imageModels}
          onImageModelsChange={setImageModels}
          selectedVideoModels={videoModels}
          onVideoModelsChange={setVideoModels}
          selectedSpeechModels={speechModels}
          onSpeechModelsChange={setSpeechModels}
        />

        {errors.models ? (
          <p role="alert" className="text-xs text-red-200">
            {t('providers.form.modelsRequired')}
          </p>
        ) : null}

        <div className="space-y-1.5">
          <label
            htmlFor={`${formId}-default-model`}
            className="block text-sm font-medium text-content"
          >
            {t('providers.form.defaultModelLabel')}
          </label>
          <select
            id={`${formId}-default-model`}
            value={effectiveDefault}
            onChange={(event) => setDefaultModel(event.target.value)}
            className={cn(controlClassName, 'h-11 py-0')}
            disabled={models.length === 0}
          >
            {models.length === 0 ? (
              <option value="">{t('providers.form.defaultModelEmpty')}</option>
            ) : null}
            {models.map((model) => (
              <option key={model} value={model}>
                {model}
              </option>
            ))}
          </select>
          <p className="text-xs text-content-muted">{t('providers.form.defaultModelHint')}</p>
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor={`${formId}-default-image-model`}
            className="block text-sm font-medium text-content"
          >
            {t('providers.form.defaultImageModel')}
          </label>
          <select
            id={`${formId}-default-image-model`}
            value={defaultImageModel}
            onChange={(event) => setDefaultImageModel(event.target.value)}
            className={cn(controlClassName, 'h-11 py-0')}
            disabled={imageModels.length === 0}
          >
            <option value="">—</option>
            {imageModels.map((model) => (
              <option key={model} value={model}>
                {model}
              </option>
            ))}
          </select>
          {imageModels.length === 0 ? (
            <p className="text-xs text-content-muted">{t('providers.form.defaultModelCategoryEmpty')}</p>
          ) : null}
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor={`${formId}-default-video-model`}
            className="block text-sm font-medium text-content"
          >
            {t('providers.form.defaultVideoModel')}
          </label>
          <select
            id={`${formId}-default-video-model`}
            value={defaultVideoModel}
            onChange={(event) => setDefaultVideoModel(event.target.value)}
            className={cn(controlClassName, 'h-11 py-0')}
            disabled={videoModels.length === 0}
          >
            <option value="">—</option>
            {videoModels.map((model) => (
              <option key={model} value={model}>
                {model}
              </option>
            ))}
          </select>
          {videoModels.length === 0 ? (
            <p className="text-xs text-content-muted">{t('providers.form.defaultModelCategoryEmpty')}</p>
          ) : null}
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor={`${formId}-default-audio-model`}
            className="block text-sm font-medium text-content"
          >
            {t('providers.form.defaultAudioModel')}
          </label>
          <select
            id={`${formId}-default-audio-model`}
            value={defaultAudioModel}
            onChange={(event) => setDefaultAudioModel(event.target.value)}
            className={cn(controlClassName, 'h-11 py-0')}
            disabled={speechModels.length === 0}
          >
            <option value="">—</option>
            {speechModels.map((model) => (
              <option key={model} value={model}>
                {model}
              </option>
            ))}
          </select>
          {speechModels.length === 0 ? (
            <p className="text-xs text-content-muted">{t('providers.form.defaultModelCategoryEmpty')}</p>
          ) : null}
        </div>

        <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-line bg-app/40 px-3 py-2.5">
          <input
            type="checkbox"
            checked={enabled}
            onChange={(event) => setEnabled(event.target.checked)}
            className="mt-0.5 h-4 w-4 shrink-0 rounded border-line bg-surface accent-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          />
          <span className="min-w-0">
            <span className="block text-sm text-content">{t('providers.form.enabledLabel')}</span>
            <span className="mt-0.5 block text-xs leading-5 text-content-muted">
              {t('providers.form.enabledHint')}
            </span>
          </span>
        </label>

        {submitError ? (
          <p
            role="alert"
            className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
          >
            <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{submitError}</span>
          </p>
        ) : null}
      </form>
    </Modal>
  )
}
