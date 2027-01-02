import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { notifyInBackground } from './notify'

// The tests run in Node: the tab, the browser's notifications and its window are stand-ins that record what was shown.

class FakeNotification {
  static permission: NotificationPermission = 'granted'
  static shown: FakeNotification[] = []
  title: string
  options: NotificationOptions
  onclick: (() => void) | null = null
  closed = false
  constructor(title: string, options: NotificationOptions) {
    this.title = title
    this.options = options
    FakeNotification.shown.push(this)
  }
  close() {
    this.closed = true
  }
}

describe('a browser notification of what waits for you', () => {
  const focus = vi.fn()
  const open = vi.fn()

  beforeEach(() => {
    FakeNotification.permission = 'granted'
    FakeNotification.shown = []
    vi.stubGlobal('Notification', FakeNotification)
    vi.stubGlobal('document', { hidden: true })
    vi.stubGlobal('window', { focus })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.clearAllMocks()
  })

  it('shows in a background tab you allowed them in; a click brings the tab forward, opens what it is about and closes it', () => {
    notifyInBackground('A text waits for your review', 'Codex sent 2 texts', 'b1', open)
    expect(FakeNotification.shown).toHaveLength(1)
    const [notice] = FakeNotification.shown
    expect(notice?.title).toBe('A text waits for your review')
    expect(notice?.options).toEqual({ body: 'Codex sent 2 texts', tag: 'b1' })
    expect(open).not.toHaveBeenCalled()
    notice?.onclick?.()
    expect(focus).toHaveBeenCalledOnce()
    expect(open).toHaveBeenCalledOnce()
    expect(notice?.closed).toBe(true)
  })

  it('shows nothing while the tab is in front', () => {
    vi.stubGlobal('document', { hidden: false })
    notifyInBackground('A text waits for your review', 'Codex sent 2 texts', 'b1', open)
    expect(FakeNotification.shown).toEqual([])
  })

  it('shows nothing unless you allowed them, nor in a browser that has none', () => {
    for (const permission of ['default', 'denied'] as const) {
      FakeNotification.permission = permission
      notifyInBackground('A text waits for your review', 'Codex sent 2 texts', 'b1', open)
    }
    expect(FakeNotification.shown).toEqual([])
    vi.stubGlobal('Notification', undefined)
    expect(() => notifyInBackground('A text waits for your review', 'Codex sent 2 texts', 'b1', open)).not.toThrow()
  })
})
