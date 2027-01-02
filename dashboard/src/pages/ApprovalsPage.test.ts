import { createElement as h } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Batch } from '../api/types'
import i18n from '../i18n'
import { MeContext } from '../lib/me'
import { computer } from '../test/eop35-fixtures'

// What Approve all asks and sends while the queue changes under its dialog. The tests run in Node, where no component is
// mounted: the page is rendered here again and again by a stand-in for React's state, kept from one render to the next,
// with the queue, the keyboard and the dialog replaced by what records or gives what they hold.
const seen = vi.hoisted(() => ({
  slots: [] as unknown[],
  next: 0,
  queue: [] as unknown[],
  keys: {} as Record<string, () => void>,
  dialog: null as { open: boolean; title: string; confirmLabel: string; onConfirm: () => void } | null,
  sent: [] as unknown[][],
}))

vi.mock('react', async (original) => ({
  ...(await original<typeof import('react')>()),
  useState: <T>(initial: T | (() => T)) => {
    const at = seen.next++
    if (!(at in seen.slots)) seen.slots[at] = typeof initial === 'function' ? (initial as () => T)() : initial
    const set = (to: T | ((before: T) => T)) => {
      seen.slots[at] = typeof to === 'function' ? (to as (before: T) => T)(seen.slots[at] as T) : to
    }
    return [seen.slots[at], set]
  },
}))
vi.mock('../lib/approvals-context', async (original) => ({
  ...(await original<typeof import('../lib/approvals-context')>()),
  useApprovals: () => ({ batches: seen.queue, changes: [], loaded: true, stream: 'open', live: null, remove: () => undefined }),
}))
vi.mock('../lib/shortcuts', async (original) => ({
  ...(await original<typeof import('../lib/shortcuts')>()),
  useApprovalShortcuts: (_on: boolean, keys: Record<string, () => void>) => {
    seen.keys = keys
  },
}))
vi.mock('../components/Toast', () => ({ useToast: () => ({ show: () => undefined }) }))
vi.mock('../components/ui', async (original) => ({
  ...(await original<typeof import('../components/ui')>()),
  ConfirmDialog: (props: NonNullable<typeof seen.dialog>) => {
    seen.dialog = props
    return null
  },
}))
vi.mock('../api/client', async (original) => {
  const client = await original<typeof import('../api/client')>()
  const approveAll = (...sent: unknown[]) => {
    seen.sent.push(sent)
    return Promise.resolve({ approved: 0 })
  }
  return { ...client, api: { ...client.api, approveAll } }
})

const { ApprovalsPage } = await import('./ApprovalsPage')

const waiting = (id: string, project: string | null = null): Batch => ({
  id, project, session: 's', agent: 'codex', created: 0, expires: null, items: [],
})

/** The page as it is now, with these texts waiting: its dialog's question. */
function page(...queue: Batch[]) {
  seen.queue = queue
  seen.next = 0
  const state = { me: computer, unreachable: false, customTypes: new Set<string>(), reload: () => undefined, reloadConfig: () => undefined }
  renderToStaticMarkup(h(MemoryRouter, null, h(MeContext.Provider, { value: state }, h(ApprovalsPage))))
  return seen.dialog!
}

beforeEach(async () => {
  Object.assign(seen, { slots: [], sent: [], dialog: null })
  await i18n.changeLanguage('en')
})

describe('Approve all', () => {
  it('asks about the texts waiting as its dialog opens, and sends those, whatever comes or goes while it is open', () => {
    expect(page(waiting('b1'), waiting('b2')).open).toBe(false)
    seen.keys.approveAll!()
    const opened = page(waiting('b1'), waiting('b2'))
    expect([opened.open, opened.title]).toEqual([true, i18n.t('approvals.approveAllTitle', { count: 2 })])
    const later = page(waiting('b2'), waiting('b3'), waiting('b4')) // b1 was decided elsewhere, b3 and b4 came
    expect([later.title, later.confirmLabel]).toEqual([opened.title, opened.confirmLabel])
    later.onConfirm()
    expect(seen.sent).toEqual([[['b1', 'b2'], undefined]])
  })

  it('asks about the texts waiting now when it opens again', async () => {
    page(waiting('b1'))
    seen.keys.approveAll!()
    page(waiting('b1')).onConfirm()
    await new Promise((done) => setTimeout(done))
    expect(page(waiting('b2'), waiting('b3')).open).toBe(false)
    seen.keys.approveAll!()
    page(waiting('b2'), waiting('b3')).onConfirm()
    expect(seen.sent.at(-1)).toEqual([['b2', 'b3'], undefined])
  })
})
