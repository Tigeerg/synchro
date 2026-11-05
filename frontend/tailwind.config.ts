import type { Config } from 'tailwindcss'

const config: Config = {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ink: {
          950: '#05080b',
          900: '#080d12',
          850: '#0b1219',
          800: '#101a23',
          750: '#14212b',
          700: '#1b2b37',
          600: '#263b49',
        },
        accent: {
          DEFAULT: '#22d3ee',
          soft: '#67e8f9',
          deep: '#0891b2',
        },
        mint: {
          DEFAULT: '#34d399',
          soft: '#6ee7b7',
          deep: '#059669',
        },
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
        'fade-in': 'fade-in 180ms ease-out both',
        'typing-dot': 'typing-dot 1.2s ease-in-out infinite',
        caret: 'caret 1.1s steps(1) infinite',
      },
    },
  },
  plugins: [],
}

export default config
