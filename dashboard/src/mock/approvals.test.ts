import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Batch } from '../api/types'

// Approve all, as the daemon answers it: the texts named that still wait for you, and every one when none is named.

const batch = (id: string, more: Partial<Batch> = {}): Batch => ({
  id, session: 's', project: null, agent: 'codex', created: 0, expires: null, items: [], ...more,
})

// The mock reads its flags from the address once, when it loads.
let route: typeof import('./approvals').routeApprovals
const waiting = () => (route('GET', '/approvals', undefined) as { batches: Batch[] }).batches.map((b) => b.id)
const approveAll = (body?: unknown) => route('POST', '/approvals/approve-all', body)

beforeEach(async () => {
  vi.stubGlobal('window', { location: { search: '' } })
  vi.resetModules()
  const mock = await import('./approvals')
  route = mock.routeApprovals
  for (const one of [batch('b1'), batch('b2', { project: 'p1' }), batch('b3', { decides: 'security' }), batch('b4')]) mock.addBatch(one)
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.resetModules()
})

describe('Approve all in the mock', () => {
  it('approves the texts named alone: one that came since goes on waiting, one not yours or unknown is ignored', () => {
    expect(approveAll({ ids: ['b1', 'b2', 'b3', 'gone'] })).toEqual({ approved: 2 })
    expect(waiting()).toEqual(['b3', 'b4'])
    expect(approveAll({ ids: [] })).toEqual({ approved: 0 })
  })

  it('keeps to the project it names, whatever texts it names', () => {
    expect(approveAll({ project: 'p1', ids: ['b1', 'b2'] })).toEqual({ approved: 1 })
    expect(waiting()).toEqual(['b1', 'b3', 'b4'])
  })

  it('approves every one of yours when it names none', () => {
    expect(approveAll()).toEqual({ approved: 3 })
    expect(waiting()).toEqual(['b3'])
  })
})
