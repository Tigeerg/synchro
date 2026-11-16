import type { Config } from 'tailwindcss'

const config: Config = {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        // Legacy near-black scale kept for high-contrast-on-accent text (always
        // readable in both themes). New surfaces use the semantic tokens below.
        ink: {
          950: '#05080b',
          900: '#0b1118',
          850: '#0f1720',
          800: '#14202a',
          750: '#1a2833',
          700: '#22333f',
          600: '#263b49',
        },
        // Semantic tokens backed by CSS variables (index.css). Each resolves to
        // `rgb(<token> / alpha)` so opacity variants work in both themes.
        app: 'rgb(var(--bg) / <alpha-value>)',
        surface: 'rgb(var(--surface) / <alpha-value>)',
        'surface-muted': 'rgb(var(--surface-muted) / <alpha-value>)',
        elevated: 'rgb(var(--elevated) / <alpha-value>)',
        line: 'rgb(var(--line) / <alpha-value>)',
        content: 'rgb(var(--content) / <alpha-value>)',
        'content-muted': 'rgb(var(--content-muted) / <alpha-value>)',
        'content-strong': 'rgb(var(--content-strong) / <alpha-value>)',
        accent: {
          DEFAULT: 'rgb(var(--accent) / <alpha-value>)',
          soft: 'rgb(var(--accent-soft) / <alpha-value>)',
          deep: '#0891b2',
        },
        mint: {
          DEFAULT: 'rgb(var(--mint) / <alpha-value>)',
          soft: 'rgb(var(--mint-soft) / <alpha-value>)',
          deep: '#059669',
        },
        assistant: {
          DEFAULT: 'rgb(var(--assistant) / <alpha-value>)',
          fg: 'rgb(var(--assistant-fg) / <alpha-value>)',
        },
        warning: 'rgb(var(--warning) / <alpha-value>)',
        danger: 'rgb(var(--danger) / <alpha-value>)',
      },
      fontFamily: {
        sans: [
          'Inter',
          'ui-sans-serif',
          'system-ui',
          '-apple-system',
          'Segoe UI',
          'Roboto',
          'Helvetica Neue',
          'Arial',
          'sans-serif',
        ],
        mono: ['ui-monospace', 'SFMono-Regular', 'Consolas', 'Liberation Mono', 'monospace'],
      },
      boxShadow: {
        panel: '0 24px 80px -32px rgba(0, 0, 0, 0.85)',
        glow: '0 0 0 1px rgba(34, 211, 238, 0.25), 0 18px 50px -24px rgba(34, 211, 238, 0.45)',
      },
      keyframes: {
        'fade-up': {
          from: { opacity: '0', transform: 'translateY(6px)' },
          to: { opacity: '1', transform: 'translateY(0)' },
        },
        'slide-up': {
          from: { opacity: '0', transform: 'translateY(18px)' },
          to: { opacity: '1', transform: 'translateY(0)' },
        },
        'fade-in': {
          from: { opacity: '0' },
          to: { opacity: '1' },
        },
        'typing-dot': {
          '0%, 60%, 100%': { opacity: '0.25', transform: 'translateY(0)' },
          '30%': { opacity: '1', transform: 'translateY(-3px)' },
        },
        caret: {
          '0%, 45%': { opacity: '1' },
          '50%, 95%': { opacity: '0' },
          '100%': { opacity: '1' },
        },
      },
      animation: {
        'fade-up': 'fade-up 180ms ease-out both',
        'slide-up': 'slide-up 280ms cubic-bezier(0.16, 1, 0.3, 1) both',
        'fade-in': 'fade-in 180ms ease-out both',
        'typing-dot': 'typing-dot 1.2s ease-in-out infinite',
        caret: 'caret 1.1s steps(1) infinite',
      },
    },
  },
  plugins: [],
}

export default config
