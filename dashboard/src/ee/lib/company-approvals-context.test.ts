import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// Company approvals' reads that repeat (the menu's count, the queue while the page is open). The tests run in Node,
// where no component is mounted: React's effect runs here at once and keeps what stops it, which a test calls as the
// page closes; an effect event is the function itself.
const react = vi.hoisted(() => ({ stops: [] as (() => void)[] }))

vi.mock('react', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react')>()),
  useEffectEvent: <F>(event: F) => event,
  useEffect: (effect: () => void | (() => void)) => {
    const stop = effect()
    if (stop) react.stops.push(stop)
  },
}))

const { usePollEvery } = await import('./company-approvals-context')

/** A read whose answers the test gives, one per ask, whatever the abort signal says (an answer already on its way). */
function reads() {
  const pending: { answer: (value: string) => void; fail: (error: unknown) => void }[] = []
  const ask = vi.fn(
    () =>
      new Promise<string>((answer, fail) => {
        pending.push({ answer, fail })
      }),
  )
  return { ask, pending }
}

describe('a read that repeats', () => {
  beforeEach(() => {
    react.stops.length = 0
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  const closePage = () => react.stops.forEach((stop) => stop())

  it('asks at once, hands on each answer and failure, and asks again the delay after each', async () => {
    const { ask, pending } = reads()
    const answered = vi.fn()
    const failed = vi.fn()
    usePollEvery(true, 0, { ask, answered, failed, delay: () => 1000 })
    expect(ask).toHaveBeenCalledOnce()
    pending[0]?.answer('two waiting')
    await vi.advanceTimersByTimeAsync(999)
    expect(answered).toHaveBeenCalledWith('two waiting')
    expect(ask).toHaveBeenCalledOnce()
    await vi.advanceTimersByTimeAsync(1)
    expect(ask).toHaveBeenCalledTimes(2)
    const refused = new Error('503')
    pending[1]?.fail(refused)
    await vi.advanceTimersByTimeAsync(1000)
    expect(failed).toHaveBeenCalledWith(refused)
    expect(ask).toHaveBeenCalledTimes(3)
    closePage()
  })

  it('takes nothing from a read answered once the page closed: no queue set, no notification, no read again', async () => {
    const { ask, pending } = reads()
    const answered = vi.fn()
    const failed = vi.fn()
    usePollEvery(true, 0, { ask, answered, failed, delay: () => 1000 })
    closePage()
    pending[0]?.answer('a text from Alice')
    await vi.advanceTimersByTimeAsync(5000)
    expect(answered).not.toHaveBeenCalled()
    expect(ask).toHaveBeenCalledOnce()
  })

  it('hands on no failure of a read stopped as the page closed', async () => {
    const { ask, pending } = reads()
    const failed = vi.fn()
    usePollEvery(true, 0, { ask, answered: vi.fn(), failed, delay: () => 1000 })
    closePage()
    pending[0]?.fail(new DOMException('aborted', 'AbortError'))
    await vi.advanceTimersByTimeAsync(5000)
    expect(failed).not.toHaveBeenCalled()
    expect(ask).toHaveBeenCalledOnce()
  })

  it('asks nothing while not active', async () => {
    const { ask } = reads()
    usePollEvery(false, 0, { ask, answered: vi.fn(), failed: vi.fn(), delay: () => 1000 })
    await vi.advanceTimersByTimeAsync(5000)
    expect(ask).not.toHaveBeenCalled()
  })
})
