/**
 * Page-visibility helpers for BUG-007.
 *
 * Background/mobile PWA tabs keep the compositor, GPU and timers busy even when
 * the user has left the page: browsers still run CSS animations for hidden tabs
 * and intervals keep firing. Nobody looks at the tab while it is hidden, so we
 * pause all motion and skip network polling until the user returns. The visible
 * behaviour is untouched.
 *
 * `setupVisibilityPause` is the global gate: it toggles a class on <html> and
 * the CSS rule in `index.css` (`html.app-hidden *`) freezes every animation.
 * The DOM work is isolated here so it is unit-testable with a mock document.
 */

/** Class toggled on <html> while the page is hidden (see `index.css`). */
export const APP_HIDDEN_CLASS = 'app-hidden'

/** True when the page is not being viewed (tab/PWA in the background). */
export function isDocumentHidden(
  doc: { visibilityState: DocumentVisibilityState } = document,
): boolean {
  return doc.visibilityState === 'hidden'
}

export interface VisibilitySource {
  visibilityState: DocumentVisibilityState
  addEventListener: (type: string, listener: () => void) => void
  removeEventListener: (type: string, listener: () => void) => void
}

/**
 * Toggles `APP_HIDDEN_CLASS` on the document root to reflect the current
 * visibility state, and keeps it in sync on `visibilitychange`. Call once in the
 * app bootstrap. Returns a cleanup that unregisters the listener and removes the
 * class. The document/root can be injected for tests.
 */
export function setupVisibilityPause(
  doc: VisibilitySource = document as VisibilitySource,
  root: { classList: Pick<DOMTokenList, 'add' | 'remove'> } = document.documentElement,
): () => void {
  const apply = (): void => {
    if (isDocumentHidden(doc)) {
      root.classList.add(APP_HIDDEN_CLASS)
    } else {
      root.classList.remove(APP_HIDDEN_CLASS)
    }
  }

  apply()
  doc.addEventListener('visibilitychange', apply)

  return () => {
    doc.removeEventListener('visibilitychange', apply)
    root.classList.remove(APP_HIDDEN_CLASS)
  }
}
