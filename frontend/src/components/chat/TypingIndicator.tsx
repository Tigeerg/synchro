import { useTranslation } from 'react-i18next'

export function TypingIndicator(): JSX.Element {
  const { t } = useTranslation()

  return (
    <span
      className="inline-flex items-center gap-1 py-1.5"
      role="status"
      aria-label={t('chat.typing')}
    >
      {[0, 1, 2].map((index) => (
        <span
          key={index}
          className="h-1.5 w-1.5 animate-typing-dot rounded-full bg-accent-soft"
          style={{ animationDelay: `${index * 0.16}s` }}
        />
      ))}
    </span>
  )
}
