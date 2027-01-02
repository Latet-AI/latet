import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api/client'

// The tests run in Node, where no component is mounted: the hook runs here with stand-ins for what it reads from React
// and from the app (its state, the words, the toasts, the settings read again), which record what the button and the
// page would show. The words are their keys.
const seen = vi.hoisted(() => ({
  states: [] as string[],
  toasts: [] as { message: string; tone?: string }[],
  reloads: 0,
}))

vi.mock('react', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react')>()),
  useState: <T>(initial: T) => [initial, (next: T) => seen.states.push(String(next))],
}))
vi.mock('react-i18next', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react-i18next')>()),
  useTranslation: () => ({ t: (key: string) => key }),
}))
vi.mock('../components/Toast', () => ({
  useToast: () => ({ show: (message: string, tone?: string) => seen.toasts.push({ message, tone }) }),
}))
vi.mock('./me', () => ({
  useMe: () => ({
    reloadConfig: () => {
      seen.reloads += 1
    },
  }),
}))

const { useSettingsAction } = await import('./useSettingsAction')

const refused = (reason: string, more: Record<string, unknown> = {}) =>
  new ApiError(409, 'the server words it in English', [], { error: 'the server words it in English', reason, ...more })

describe('a change to your settings made by one button', () => {
  beforeEach(() => {
    seen.states.length = 0
    seen.toasts.length = 0
    seen.reloads = 0
  })

  it('is under way, then made, and says so in the words given', async () => {
    const [state, run] = useSettingsAction()
    expect(state).toBe('idle')
    await run(async () => undefined, 'Added to the allow list')
    expect(seen.states).toEqual(['busy', 'done'])
    expect(seen.toasts).toEqual([{ message: 'Added to the allow list', tone: undefined }])
    expect(seen.reloads).toBe(0)
  })

  it('says nothing once made when no words are given (the button says it)', async () => {
    const [, run] = useSettingsAction()
    await run(async () => undefined)
    expect(seen.states).toEqual(['busy', 'done'])
    expect(seen.toasts).toEqual([])
  })

  it('refused: the button can be pressed again, the refusal is said, and the settings are not read again', async () => {
    const [, run] = useSettingsAction()
    await run(async () => Promise.reject(refused('settings_stale')), 'Added to the allow list')
    expect(seen.states).toEqual(['busy', 'idle'])
    expect(seen.toasts).toEqual([{ message: 'errors.settingsStale', tone: 'fail' }])
    expect(seen.reloads).toBe(0)
  })

  it('kept while its approval could not be refreshed: the button says it waits, and the settings in use are read again', async () => {
    const [, run] = useSettingsAction()
    await run(async () => Promise.reject(refused('settings_saved_change_pending', { saved: true })), 'Added to the allow list')
    expect(seen.states).toEqual(['busy', 'pending'])
    expect(seen.toasts).toEqual([{ message: 'errors.settingsSavedChangePending', tone: 'fail' }])
    expect(seen.reloads).toBe(1)
  })

  it('an answer that does not say the change was saved is a failure like any other', async () => {
    const [, run] = useSettingsAction()
    await run(async () => Promise.reject(refused('settings_saved_change_pending')))
    expect(seen.states).toEqual(['busy', 'idle'])
    expect(seen.reloads).toBe(0)
  })
})
