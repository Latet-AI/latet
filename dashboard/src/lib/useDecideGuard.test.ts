import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// The rule itself (how long, and only the list shown) is `mayDecide`'s, tested in approvalsView.test.ts. These cases
// check when the hook starts the wait again. The tests run in Node, where no component is mounted and no effect runs:
// the hook is run here by a stand-in for the two hooks of React it uses, which keeps a ref from one render to the next
// and runs an effect after a render whose dependencies changed, as React does.
const react = vi.hoisted(() => {
  const slots: unknown[] = []
  let next = 0
  return {
    slots,
    render<T>(hook: () => T): T {
      next = 0
      return hook()
    },
    useRef<T>(initial: T): { current: T } {
      const at = next++
      if (!(at in slots)) slots[at] = { current: initial }
      return slots[at] as { current: T }
    },
    useEffect(effect: () => void, deps: readonly unknown[]): void {
      const at = next++
      const before = slots[at] as readonly unknown[] | undefined
      if (before === undefined || deps.some((dep, i) => !Object.is(dep, before[i]))) {
        slots[at] = deps
        effect()
      }
    },
  }
})

vi.mock('react', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react')>()),
  useRef: react.useRef,
  useEffect: react.useEffect,
}))

const { DECIDE_AFTER_MS, useDecideGuard } = await import('./approvalsView')

describe('a decision on a list whose items move up as one is decided', () => {
  let now = 0

  beforeEach(() => {
    react.slots.length = 0
    now = 10_000
    vi.spyOn(performance, 'now').mockImplementation(() => now)
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('waits again once the list changes: the second click of a double click does not decide the item that moved up', () => {
    react.render(() => useDecideGuard('alice bob'))
    now += 5_000
    const mayDecide = react.render(() => useDecideGuard('bob')) // alice's decided, bob's moves up under the pointer
    expect(mayDecide()).toBe(false)
    now += DECIDE_AFTER_MS
    expect(mayDecide()).toBe(true)
  })

  it('keeps counting while the page renders the same list again', () => {
    react.render(() => useDecideGuard('alice bob'))
    now += DECIDE_AFTER_MS
    const mayDecide = react.render(() => useDecideGuard('alice bob'))
    expect(mayDecide()).toBe(true)
  })
})
