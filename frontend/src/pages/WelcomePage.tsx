import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useWorkspace } from '../workspace/WorkspaceContext'
import { useShell } from '../components/layout/ShellContext'
import { LogoMark } from '../components/brand/Logo'
import { Button } from '../components/ui/Button'
import {
  ArchiveIcon,
  BookIcon,
  MenuIcon,
  PlusIcon,
  SearchIcon,
  SettingsIcon,
  SparklesIcon,
} from '../components/ui/Icons'
import { ConversationItem } from '../components/chat/ConversationItem'
import { conversationOrigin } from '../lib/conversations'

const FEATURES = [
  {
    icon: <SearchIcon className="h-5 w-5" />,
    titleKey: 'welcome.features.searchTitle',
    textKey: 'welcome.features.searchText',
  },
  {
    icon: <BookIcon className="h-5 w-5" />,
    titleKey: 'welcome.features.memoryTitle',
    textKey: 'welcome.features.memoryText',
  },
  {
    icon: <SparklesIcon className="h-5 w-5" />,
    titleKey: 'welcome.features.modelsTitle',
    textKey: 'welcome.features.modelsText',
  },
]

export function WelcomePage(): JSX.Element {
  const { t } = useTranslation()
  const {
    conversations,
    presets,
    userPresets,
    startNewChat,
    creatingChat,
    createError,
    clearCreateError,
  } = useWorkspace()
  const { openSidebar } = useShell()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const shortcutHandled = useRef(false)

  useEffect(() => {
    if (searchParams.get('new') !== '1' || shortcutHandled.current) {
      return
    }
    shortcutHandled.current = true
    setSearchParams({}, { replace: true })
    void startNewChat()
  }, [searchParams, setSearchParams, startNewChat])

  const recent = conversations.slice(0, 4)

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="flex items-center gap-2 border-b border-line px-3 py-2.5 sm:px-5">
        <Button
          variant="ghost"
          size="icon"
          className="lg:hidden"
          onClick={openSidebar}
          aria-label={t('common.openChats')}
        >
          <MenuIcon />
        </Button>
        <span className="text-sm font-medium text-content">{t('welcome.home')}</span>
        <Link
          to="/settings"
          className="ml-auto inline-flex h-9 w-9 items-center justify-center rounded-xl text-content-muted transition-colors hover:bg-elevated/5 hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          aria-label={t('welcome.settingsAria')}
        >
          <SettingsIcon />
        </Link>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-5xl px-4 py-10 sm:px-6 sm:py-14">
          <div className="flex flex-col items-center text-center">
            <LogoMarkLarge />
            <h1 className="mt-6 text-balance text-3xl font-semibold tracking-tight text-content sm:text-4xl">
              {t('welcome.title')}
            </h1>
            <p className="mt-4 max-w-2xl text-base leading-7 text-content-muted">
              {t('welcome.subtitle')}
            </p>
            <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
              <Button
                variant="primary"
                onClick={() => void startNewChat()}
                loading={creatingChat}
                icon={<PlusIcon />}
                className="h-12 px-5"
              >
                {t('welcome.startChat')}
              </Button>
              <Button variant="secondary" onClick={() => navigate('/settings')} className="h-12">
                {t('welcome.settingsAndUsage')}
              </Button>
            </div>
            {createError ? (
              <div
                role="alert"
                className="mt-4 flex items-center gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
              >
                <span>{createError}</span>
                <button
                  type="button"
                  onClick={clearCreateError}
                  className="underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  {t('common.hide')}
                </button>
              </div>
            ) : null}
          </div>

          <div className="mt-12 grid gap-3 sm:grid-cols-3">
            {FEATURES.map((feature) => (
              <div
                key={feature.titleKey}
                className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
              >
                <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-accent/15 bg-accent/[0.07] text-accent-soft">
                  {feature.icon}
                </div>
                <h2 className="mt-4 text-sm font-semibold text-content">
                  {t(feature.titleKey)}
                </h2>
                <p className="mt-1.5 text-sm leading-6 text-content-muted">{t(feature.textKey)}</p>
              </div>
            ))}
          </div>

          {recent.length > 0 ? (
            <section className="mt-12" aria-labelledby="recent-chats">
              <div className="flex items-center gap-2">
                <h2 id="recent-chats" className="text-sm font-medium text-content">
                  {t('welcome.recentChats')}
                </h2>
                <ArchiveIcon className="h-3.5 w-3.5 text-content-muted" />
              </div>
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                {recent.map((conversation) => (
                  <ConversationItem
                    key={conversation.id}
                    conversation={conversation}
                    origin={conversationOrigin(conversation, presets, userPresets)}
                  />
                ))}
              </div>
            </section>
          ) : (
            <p className="mt-12 text-center text-sm text-content-muted">{t('welcome.emptyHistory')}</p>
          )}
        </div>
      </div>
    </div>
  )
}

function LogoMarkLarge(): JSX.Element {
  return (
    <div className="relative">
      <div className="absolute inset-0 rounded-3xl bg-accent/20 blur-2xl" aria-hidden="true" />
      <div className="relative flex h-20 w-20 items-center justify-center rounded-3xl border border-line bg-surface shadow-glow">
        <LogoMark className="h-12 w-12" />
      </div>
    </div>
  )
}
