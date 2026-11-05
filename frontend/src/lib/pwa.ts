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
      const checkForUpdate = (): void => {
        void registration.update().catch(() => {
          // Offline or a transient network error: the next interval retries.
        })
      }
      checkForUpdate()
      window.setInterval(checkForUpdate, 60_000)
    })
  })
}
