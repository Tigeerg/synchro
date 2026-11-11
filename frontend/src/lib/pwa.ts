import { isDocumentHidden } from './visibility'

/**
 * Reload the page when a new service worker takes control.
 *
 * The PWA precaches the app shell, so without this hook an open tab can keep running
 * the previous bundle until the user manually reloads. The first registration has no
 * controller yet, so only real updates trigger the reload.
 */
export function setupPwaUpdates(): void {
  if (!('serviceWorker' in navigator)) {
    return
  }

  const hadController = Boolean(navigator.serviceWorker.controller)
  let reloading = false

  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (!hadController || reloading) {
      return
    }
    reloading = true
    window.location.reload()
  })

  window.addEventListener('load', () => {
    void navigator.serviceWorker.ready.then((registration) => {
      // Check the service-worker registration only while the page is visible
      // (BUG-007). A hidden/minimized tab must not poll the network on a timer;
      // instead we run one check when the page becomes visible and refresh only
      // on return to the foreground.
      const checkWhenVisible = (): void => {
        if (isDocumentHidden()) {
          return
        }
        void registration.update().catch(() => {
          // Offline or a transient network error: the next focus retries.
        })
      }
      checkWhenVisible()
      document.addEventListener('visibilitychange', checkWhenVisible)
    })
  })
}
