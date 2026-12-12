import { createElement as h } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, test, vi } from 'vitest'
import type { CompanyApproval } from '../types'

// The security team's approvals on Company approvals, as the page polls them: a row entering its last 7 days is marked
// from the time the list was read, so that a page left open marks it at its next read, never only once it is opened
// again. The list's reads are answered here, the time of each set by hand.

const DAY = 86_400_000
const OPENED = Date.parse('2026-12-08T09:00:00Z')

const polled: { load?: (signal: AbortSignal) => Promise<unknown>; data?: unknown } = {}
vi.mock('../../lib/newParts', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../lib/newParts')>()
  return {
    ...real,
    usePolled: (_active: boolean, _key: string, load: (signal: AbortSignal) => Promise<unknown>) => {
      polled.load = load
      return { data: polled.data, error: undefined, loading: false, stale: false, reload: () => undefined, mutate: () => undefined }
    },
  }
})

const listed: { approved: CompanyApproval[]; renewable: boolean } = { approved: [], renewable: true }
vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>()
  return { ...real, approvalsApi: { ...real.approvalsApi, companyApproved: async () => listed } }
})

const { CompanyApprovedParts } = await import('./CompanyParts')

function approval(ends: number): CompanyApproval {
  return {
    id: 'a2d8f0c47e1', scope_kind: 'company', owner: null, owner_name: null, kind: 'member', place: null, holder: '',
    leaf: 'string', destination: 'chatgpt', profile_label: 'ChatGPT Codex Responses API', issued_by: 'security',
    granted: '2026-10-03T10:00:00+00:00', ends: new Date(ends).toISOString(), state: 'active', requesters: 23,
    refused_by: 1, any_text: true, renewable: true,
  }
}

/** The section as a page opened at OPENED renders it, whatever time it is now: what it took when it opened is all it
 * could count from, if it counted from that. */
function shown(): string {
  vi.setSystemTime(OPENED)
  return renderToStaticMarkup(h(CompanyApprovedParts, { round: 0 }))
}

/** The list read again by the page's polling at ``at``: what the next render shows. */
async function readAt(at: number): Promise<void> {
  vi.setSystemTime(at)
  polled.data = await polled.load?.(new AbortController().signal)
}

afterEach(() => {
  vi.useRealTimers()
  polled.data = undefined
})

describe("the security team's approvals, polled", () => {
  test('a page left open marks a row entering its last 7 days at the next read', async () => {
    vi.useFakeTimers()
    listed.approved = [approval(OPENED + 10 * DAY)]
    shown()
    await readAt(OPENED)
    expect(shown()).not.toContain('data-ends-soon') // 10 days left when the page opened and read it
    await readAt(OPENED + 4 * DAY)
    const html = shown()
    expect(html).toContain('data-ends-soon') // 6 days left at the read four days on, the page open all along
    expect(html).toContain('data-ending-soon')
  })
})
