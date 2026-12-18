import type { ReactNode, SVGProps } from 'react'

type IconProps = SVGProps<SVGSVGElement>

function IconBase({ children, className, ...props }: IconProps & { children: ReactNode }): JSX.Element {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={className ?? 'h-5 w-5'}
      {...props}
    >
      {children}
    </svg>
  )
}

export function PlusIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M12 5v14M5 12h14" />
    </IconBase>
  )
}

export function SearchIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <circle cx="11" cy="11" r="7" />
      <path d="m20 20-3.4-3.4" />
    </IconBase>
  )
}

export function PinIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M9 3h6l-1 6 3 3v2H7v-2l3-3-1-6Z" />
      <path d="M12 14v7" />
    </IconBase>
  )
}

export function ArchiveIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <rect x="3" y="4" width="18" height="4" rx="1" />
      <path d="M5 8v11a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8" />
      <path d="M10 12h4" />
    </IconBase>
  )
}

export function TrashIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13" />
      <path d="M10 11v6M14 11v6" />
    </IconBase>
  )
}

export function SettingsIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h9M17 18h3" />
      <circle cx="15" cy="6" r="2" />
      <circle cx="9" cy="12" r="2" />
      <circle cx="15" cy="18" r="2" />
    </IconBase>
  )
}

export function LogOutIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
      <path d="m16 17 5-5-5-5M21 12H9" />
    </IconBase>
  )
}

export function MenuIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M4 7h16M4 12h16M4 17h16" />
    </IconBase>
  )
}

export function ChartIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M3 3v18h18" />
      <path d="M7 15l3-4 3 2 4-6" />
    </IconBase>
  )
}

export function CloseIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="m6 6 12 12M18 6 6 18" />
    </IconBase>
  )
}

export function SendIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M22 2 11 13" />
      <path d="m22 2-7 20-4-9-9-4 20-7Z" />
    </IconBase>
  )
}

export function StopIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" stroke="none" />
    </IconBase>
  )
}

export function PlayIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M8 5.5v13l11-6.5-11-6.5Z" fill="currentColor" stroke="none" />
    </IconBase>
  )
}

export function SparklesIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="m12 3 1.6 4.4L18 9l-4.4 1.6L12 15l-1.6-4.4L6 9l4.4-1.6L12 3Z" />
      <path d="m19 15 .8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15Z" />
    </IconBase>
  )
}

export function ChevronDownIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="m6 9 6 6 6-6" />
    </IconBase>
  )
}

export function ChevronLeftIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="m15 18-6-6 6-6" />
    </IconBase>
  )
}

export function PanelLeftIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M9 4v16" />
    </IconBase>
  )
}

export function MoreIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <circle cx="5" cy="12" r="1.4" fill="currentColor" stroke="none" />
      <circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none" />
      <circle cx="19" cy="12" r="1.4" fill="currentColor" stroke="none" />
    </IconBase>
  )
}

export function TagIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M20 13 11 4H5v6l9 9a2 2 0 0 0 2.8 0l3.2-3.2a2 2 0 0 0 0-2.8Z" />
      <circle cx="8" cy="7" r="1.2" fill="currentColor" stroke="none" />
    </IconBase>
  )
}

export function BookIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v16H6.5A2.5 2.5 0 0 0 4 21.5V5.5Z" />
      <path d="M4 18.5A2.5 2.5 0 0 1 6.5 16H20" />
    </IconBase>
  )
}

export function FolderIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z" />
    </IconBase>
  )
}

export function HomeIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M3 10.5 12 3l9 7.5" />
      <path d="M5 9.5V21h14V9.5" />
    </IconBase>
  )
}

/** Move a file/folder into another folder. */
export function MoveIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z" />
      <path d="M8 12.5h5.5M11 10l2.5 2.5L11 15" />
    </IconBase>
  )
}

export function FolderPlusIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z" />
      <path d="M12 11v5M9.5 13.5h5" />
    </IconBase>
  )
}

export function CopyIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <rect x="9" y="9" width="12" height="12" rx="2" />
      <path d="M15 9V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h4" />
    </IconBase>
  )
}

export function CheckIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="m5 12 4.5 4.5L19 7" />
    </IconBase>
  )
}

export function FilterIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M4 5h16l-6 7v5l-4 2v-7L4 5Z" />
    </IconBase>
  )
}

export function PencilIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M12 20h9" />
      <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4L16.5 3.5Z" />
    </IconBase>
  )
}

export function KeyIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <circle cx="8" cy="15" r="4" />
      <path d="m11 12 9-9M17 6l3 3M14 9l2 2" />
    </IconBase>
  )
}

export function GlobeIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <circle cx="12" cy="12" r="9" />
      <path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18" />
    </IconBase>
  )
}

export function WifiOffIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="m2 2 20 20" />
      <path d="M8.5 8.5A6 6 0 0 1 12 7.5c3.8 0 7 2 9 5" />
      <path d="M5 12.5A10.5 10.5 0 0 1 7 11" />
      <path d="M8.8 16a5 5 0 0 1 6.4 0" />
      <path d="M12 20h.01" />
    </IconBase>
  )
}

export function ArrowDownIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M12 5v14M6 13l6 6 6-6" />
    </IconBase>
  )
}

export function AlertIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 8v4M12 16h.01" />
    </IconBase>
  )
}

export function RefreshIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M20 6v6h-6" />
      <path d="M4 18v-6h6" />
      <path d="M6.5 9a7 7 0 0 1 11.5-2L20 9M4 15l2 2a7 7 0 0 0 11.5-2" />
    </IconBase>
  )
}

export function UserIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <circle cx="12" cy="8" r="4" />
      <path d="M4 21a8 8 0 0 1 16 0" />
    </IconBase>
  )
}

export function EyeIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z" />
      <circle cx="12" cy="12" r="3" />
    </IconBase>
  )
}

export function FlowIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M3 8c2.5-3 5.5 3 8 0s5.5 3 8 0" />
      <path d="M3 14c2.5-3 5.5 3 8 0s5.5 3 8 0" />
      <path d="M3 20c2.5-3 5.5 3 8 0s5.5 3 8 0" />
    </IconBase>
  )
}

export function MicIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3M8 21h8" />
    </IconBase>
  )
}

export function SpeakerIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M4 9h4l5-4v14l-5-4H4Z" />
      <path d="M17 8a6 6 0 0 1 0 8" />
      <path d="M19.5 5.5a10 10 0 0 1 0 13" />
    </IconBase>
  )
}

export function SpeakerOffIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M4 9h4l5-4v14l-5-4H4Z" />
      <path d="m17 9 4 6M21 9l-4 6" />
    </IconBase>
  )
}

export function ArrowUpRightIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M7 17 17 7M8 7h9v9" />
    </IconBase>
  )
}

export function BranchIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <circle cx="6" cy="5" r="2.2" />
      <circle cx="6" cy="19" r="2.2" />
      <circle cx="18" cy="7" r="2.2" />
      <path d="M6 7.2v9.6M16.5 8.6C14 13.5 10.5 15 6 15.2" />
    </IconBase>
  )
}

export function ActivityIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M3 12h4l2.5-7 5 14 2.5-7h4" />
    </IconBase>
  )
}

export function PaperclipIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="m21.4 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 6.28l-8.06 8.06a2 2 0 1 1-2.83-2.83L12.5 6" />
    </IconBase>
  )
}

export function DownloadIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
      <path d="M7 10l5 5 5-5" />
      <path d="M12 15V3" />
    </IconBase>
  )
}

export function ReplaceIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M4 7h14l-3.5-3.5" />
      <path d="M20 17H6l3.5 3.5" />
    </IconBase>
  )
}

export function HistoryIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M3 12a9 9 0 1 0 2.6-6.3L3 8" />
      <path d="M3 3v5h5" />
      <path d="M12 7v5l3 2" />
    </IconBase>
  )
}

export function ImageIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <rect x="3" y="3" width="18" height="18" rx="2" />
      <circle cx="8.5" cy="8.5" r="1.5" />
      <path d="M21 15l-5-5L5 21" />
    </IconBase>
  )
}

export function SunIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" />
    </IconBase>
  )
}

export function MoonIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
    </IconBase>
  )
}

/** Clock glyph used by scheduled prompts / automations (Stage 7). */
export function ClockIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </IconBase>
  )
}

/** Plain document glyph used as the baseline file icon. */
export function FileIcon(props: IconProps): JSX.Element {
  return (
    <IconBase {...props}>
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
      <path d="M14 2v6h6" />
    </IconBase>
  )
}
