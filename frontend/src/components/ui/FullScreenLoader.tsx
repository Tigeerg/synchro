import { LogoMark } from '../brand/Logo'
import { Spinner } from './Spinner'

export function FullScreenLoader({ label }: { label: string }): JSX.Element {
  return (
    <div className="flex h-[100dvh] flex-col items-center justify-center gap-5 bg-app text-content-muted">
      <LogoMark className="h-12 w-12" />
      <div className="flex items-center gap-3 text-sm">
        <Spinner size="sm" />
        <span>{label}</span>
      </div>
    </div>
  )
}
