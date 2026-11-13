import { useTranslation } from 'react-i18next'
import { cn } from '../../lib/cn'

type Modality = 'text' | 'image' | 'audio' | 'video' | 'document' | 'json'

const NORMALIZE: Record<string, Modality> = {
  text: 'text',
  image: 'image',
  images: 'image',
  audio: 'audio',
  speech: 'audio',
  transcription: 'audio',
  video: 'video',
  videos: 'video',
  document: 'document',
  documents: 'document',
  file: 'document',
  json: 'json',
  structure: 'json',
}

const ORDER: Modality[] = ['text', 'image', 'audio', 'video', 'document', 'json']

const COLOR: Record<Modality, string> = {
  text: 'text-blue-400',
  image: 'text-violet-400',
  audio: 'text-amber-400',
  video: 'text-red-400',
  document: 'text-emerald-400',
  json: 'text-cyan-400',
}

function normalize(values: string[] | undefined): Modality[] {
  if (!values || values.length === 0) {
    return ['text']
  }
  const seen = new Set<Modality>()
  for (const value of values) {
    const mapped = NORMALIZE[value.toLowerCase()]
    if (mapped) {
      seen.add(mapped)
    }
  }
  if (seen.size === 0) {
    return ['text']
  }
  return ORDER.filter((m) => seen.has(m))
}

function ModalityIcon({ modality, className }: { modality: Modality; className?: string }): JSX.Element {
  const cls = cn('h-3.5 w-3.5', className)
  const props = {
    viewBox: '0 0 24 24',
    fill: 'none',
    stroke: 'currentColor',
    strokeWidth: 1.8,
    strokeLinecap: 'round' as const,
    strokeLinejoin: 'round' as const,
    'aria-hidden': true,
    className: cls,
  }
  switch (modality) {
    case 'image':
      return (
        <svg {...props}>
          <rect x="3" y="3" width="18" height="18" rx="2" />
          <circle cx="8.5" cy="8.5" r="1.5" />
          <path d="M21 15l-5-5L5 21" />
        </svg>
      )
    case 'audio':
      return (
        <svg {...props}>
          <path d="M11 5L6 9H2v6h4l5 4V5z" />
          <path d="M15.5 8.5a5 5 0 0 1 0 7" />
        </svg>
      )
    case 'video':
      return (
        <svg {...props}>
          <rect x="2" y="6" width="14" height="12" rx="2" />
          <path d="M16 10l6-3v10l-6-3z" />
        </svg>
      )
    case 'document':
      return (
        <svg {...props}>
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
          <path d="M14 2v6h6" />
        </svg>
      )
    case 'json':
      return (
        <svg {...props}>
          <path d="M8 3H7a2 2 0 0 0-2 2v4l-3 3 3 3v4a2 2 0 0 0 2 2h1" />
          <path d="M16 3h1a2 2 0 0 1 2 2v4l3 3-3 3v4a2 2 0 0 1-2 2h-1" />
        </svg>
      )
    default:
      return (
        <svg {...props}>
          <path d="M4 7V5h16v2M12 5v14M9 19h6" />
        </svg>
      )
  }
}

interface ModelCapabilitiesProps {
  inputs?: string[]
  outputs?: string[]
  className?: string
}

/**
 * Compact "inputs → outputs" capability glyphs for a model (Step 1.5), matching
 * the AITunnel style. Falls back to text when modalities are unknown.
 */
export function ModelCapabilities({ inputs, outputs, className }: ModelCapabilitiesProps): JSX.Element {
  const { t } = useTranslation()
  const ins = normalize(inputs)
  const outs = normalize(outputs)
  const label = t('providers.form.modelCapabilitiesAria', {
    inputs: ins.join(', '),
    outputs: outs.join(', '),
  })
  return (
    <span
      className={cn('inline-flex items-center gap-1', className)}
      title={label}
      aria-label={label}
      data-testid="model-capabilities"
    >
      {ins.map((m) => (
        <ModalityIcon key={`in-${m}`} modality={m} className={COLOR[m]} />
      ))}
      <span aria-hidden="true" className="px-0.5 text-content-muted">
        →
      </span>
      {outs.map((m) => (
        <ModalityIcon key={`out-${m}`} modality={m} className={COLOR[m]} />
      ))}
    </span>
  )
}
