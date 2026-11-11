import { describe, expect, it, vi } from 'vitest'
import {
  APP_HIDDEN_CLASS,
  isDocumentHidden,
  setupVisibilityPause,
  type VisibilitySource,
} from './visibility'

function makeHarness(initial: DocumentVisibilityState) {
  const present = new Set<string>(initial === 'hidden' ? [APP_HIDDEN_CLASS] : [])
  const listeners: Array<() => void> = []

  const doc = {
    visibilityState: initial,
    addEventListener: vi.fn((_type: string, listener: () => void) => {
      listeners.push(listener)
    }),
    removeEventListener: vi.fn((_type: string, listener: () => void) => {
      const index = listeners.indexOf(listener)
      if (index >= 0) {
        listeners.splice(index, 1)
      }
    }),
    setVisible(next: DocumentVisibilityState): void {
      doc.visibilityState = next
      for (const listener of [...listeners]) {
        listener()
      }
    },
  } as VisibilitySource & { setVisible: (next: DocumentVisibilityState) => void }

  const root = {
    classList: {
      add: vi.fn((cls: string) => void present.add(cls)),
      remove: vi.fn((cls: string) => void present.delete(cls)),
      contains: (cls: string) => present.has(cls),
    },
  }

  return {
    doc,
    root,
    hasHiddenClass: () => present.has(APP_HIDDEN_CLASS),
  }
}

describe('isDocumentHidden', () => {
  it('reports hidden and visible states', () => {
    expect(isDocumentHidden({ visibilityState: 'hidden' })).toBe(true)
    expect(isDocumentHidden({ visibilityState: 'visible' })).toBe(false)
  })
})

describe('setupVisibilityPause', () => {
  it('applies the class synchronously for a hidden page', () => {
    const { doc, root, hasHiddenClass } = makeHarness('hidden')
    const cleanup = setupVisibilityPause(doc, root)
    expect(hasHiddenClass()).toBe(true)
    expect(root.classList.add).toHaveBeenCalledWith(APP_HIDDEN_CLASS)
    cleanup()
  })

  it('removes the class synchronously for a visible page', () => {
    const { doc, root, hasHiddenClass } = makeHarness('visible')
    const cleanup = setupVisibilityPause(doc, root)
    expect(hasHiddenClass()).toBe(false)
    expect(root.classList.add).not.toHaveBeenCalled()
    cleanup()
  })

  it('adds the class when the page becomes hidden and removes it when visible again', () => {
    const { doc, root, hasHiddenClass } = makeHarness('visible')
    const cleanup = setupVisibilityPause(doc, root)
    expect(hasHiddenClass()).toBe(false)

    doc.setVisible('hidden')
    expect(hasHiddenClass()).toBe(true)

    doc.setVisible('visible')
    expect(hasHiddenClass()).toBe(false)
    cleanup()
  })

  it('cleanup unregisters the listener and clears the class', () => {
    const { doc, root, hasHiddenClass } = makeHarness('hidden')
    const cleanup = setupVisibilityPause(doc, root)
    expect(hasHiddenClass()).toBe(true)
    expect(doc.removeEventListener).not.toHaveBeenCalled()

    cleanup()
    expect(hasHiddenClass()).toBe(false)
    expect(doc.removeEventListener).toHaveBeenCalledTimes(1)

    // Toggling after cleanup must not re-add the class.
    doc.setVisible('hidden')
    expect(hasHiddenClass()).toBe(false)
  })
})
