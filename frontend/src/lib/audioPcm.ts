// Browser audio capture + conversion to 16 kHz mono PCM (Int16LE) so a browser
// without the Web Speech API (e.g. Opera) can send audio to the server STT.

const TARGET_RATE = 16000

interface AudioWindow extends Window {
  AudioContext?: typeof AudioContext
  webkitAudioContext?: typeof AudioContext
  OfflineAudioContext?: typeof OfflineAudioContext
  webkitOfflineAudioContext?: typeof OfflineAudioContext
}

export function supportsServerRecording(): boolean {
  if (typeof navigator === 'undefined' || typeof window === 'undefined') {
    return false
  }
  return (
    Boolean(navigator.mediaDevices?.getUserMedia) &&
    typeof MediaRecorder !== 'undefined'
  )
}

function pickMimeType(): string | undefined {
  const candidates = [
    'audio/webm;codecs=opus',
    'audio/webm',
    'audio/ogg;codecs=opus',
    'audio/mp4',
  ]
  return candidates.find((type) => MediaRecorder.isTypeSupported?.(type))
}

async function blobToPcm16k(blob: Blob): Promise<Int16Array> {
  const arrayBuffer = await blob.arrayBuffer()
  const audioWindow = window as AudioWindow
  const AudioCtx = audioWindow.AudioContext ?? audioWindow.webkitAudioContext
  if (!AudioCtx) {
    throw new Error('AudioContext is unavailable')
  }
  const ctx = new AudioCtx()
  let decoded: AudioBuffer
  try {
    decoded = await ctx.decodeAudioData(arrayBuffer.slice(0))
  } finally {
    await ctx.close()
  }

  const frames = Math.max(1, Math.ceil(decoded.duration * TARGET_RATE))
  const OfflineCtx = audioWindow.OfflineAudioContext ?? audioWindow.webkitOfflineAudioContext
  if (!OfflineCtx) {
    throw new Error('OfflineAudioContext is unavailable')
  }
  const offline = new OfflineCtx(1, frames, TARGET_RATE)
  const source = offline.createBufferSource()
  source.buffer = decoded
  source.connect(offline.destination)
  source.start()
  const rendered = await offline.startRendering()
  const samples = rendered.getChannelData(0)
  const pcm = new Int16Array(samples.length)
  for (let index = 0; index < samples.length; index += 1) {
    const value = Math.max(-1, Math.min(1, samples[index]))
    pcm[index] = value < 0 ? Math.round(value * 0x8000) : Math.round(value * 0x7fff)
  }
  return pcm
}

export interface AudioCapture {
  /** Stop recording and resolve to 16 kHz mono PCM. */
  stop: () => Promise<Int16Array>
  /** Abort recording without producing audio. */
  cancel: () => void
}

export async function startAudioCapture(): Promise<AudioCapture> {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
  const mimeType = pickMimeType()
  const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined)
  const chunks: Blob[] = []
  recorder.ondataavailable = (event): void => {
    if (event.data.size > 0) {
      chunks.push(event.data)
    }
  }
  recorder.start()

  const cleanup = (): void => {
    stream.getTracks().forEach((track) => track.stop())
  }

  return {
    stop: () =>
      new Promise<Int16Array>((resolve, reject) => {
        recorder.onstop = (): void => {
          cleanup()
          const blob = new Blob(chunks, { type: recorder.mimeType || 'audio/webm' })
          blobToPcm16k(blob).then(resolve).catch(reject)
        }
        try {
          recorder.stop()
        } catch (error) {
          cleanup()
          reject(error instanceof Error ? error : new Error('recorder failed'))
        }
      }),
    cancel: (): void => {
      try {
        recorder.stop()
      } catch {
        // already stopped
      } finally {
        cleanup()
      }
    },
  }
}