import { createElement as h, Fragment, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter, type InitialEntry } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api/client'
import i18n from '../i18n'
import { MeContext, type MeState } from '../lib/me'
import type { AsyncState } from '../lib/useAsync'
import { vaultLink } from '../lib/useVaultSearch'
import { computer, server } from '../test/eop35-fixtures'
import { CopiesNotice, VaultPage } from './VaultPage'

// The Vault page's search box as it renders. Which values a search finds, and what the listing shows, is the
// daemon's (tests/server and tests/ee); a search of an API key's vault is refused past 200 characters, so the box in
// a key's space takes no more.

const space = vi.hoisted(() => ({ open: null as string | null }))
// What the page has of its list, when a test gives it (the effect that asks for it does not run here).
const list = vi.hoisted(() => ({ has: null as Partial<AsyncState<unknown>> | null }))

vi.mock('../lib/useAsync', async (original) => {
  const real = await original<typeof import('../lib/useAsync')>()
  const given = { data: undefined, error: undefined, loading: false, stale: false, reload: () => undefined, mutate: () => undefined }
  return { ...real, useAsync: (...args: Parameters<typeof real.useAsync>) => (list.has ? { ...given, ...list.has } : real.useAsync(...args)) }
})

vi.mock('../api/client', async (original) => ({
  ...(await original<typeof import('../api/client')>()),
  currentSpace: () => space.open,
}))

vi.mock('../components/Floating', async (original) => ({
  ...(await original<typeof import('../components/Floating')>()),
  Tooltip: ({ children }: { children: ReactNode }) => h(Fragment, null, children),
}))

const signedIn = (me: MeState['me']): MeState => ({
  me,
  unreachable: false,
  customTypes: new Set(),
  reload: () => undefined,
  reloadConfig: () => undefined,
})

function page(me: MeState['me'], at: InitialEntry = '/vault'): string {
  return renderToStaticMarkup(
    h(MemoryRouter, { initialEntries: [at] }, h(MeContext.Provider, { value: signedIn(me) }, h(VaultPage))),
  )
}

function search(me: MeState['me'], at: InitialEntry = '/vault'): string {
  const html = page(me, at)
  const box = /<input[^>]*type="search"[^>]*>/.exec(html)
  expect(box, 'the search box').not.toBeNull()
  return box![0]
}

beforeEach(async () => {
  space.open = null
  list.has = null
  await i18n.changeLanguage('en')
})

describe('the Vault page search box', () => {
  it('takes no more than the 200 characters the server reads in an API key\'s space', () => {
    space.open = 'u_billingcix'
    expect(search(server('key'))).toContain('maxLength="200"')
  })

  it('is unbounded in your own space, on a computer and on a server', () => {
    expect(search(computer)).not.toMatch(/maxLength/i)
    expect(search(server('person'))).not.toMatch(/maxLength/i)
  })

  it("holds the fake the Inspector's link opens it on, and nothing of an address that holds a search", () => {
    const { to, state } = vaultLink('sara.serra@example.com')
    expect(search(computer, { pathname: String(to), state })).toContain('value="sara.serra@example.com"')
    expect(search(computer, '/vault?q=giulia.conti%40pec-studio.it')).toContain('value=""')
  })
})

describe('the Vault page when a search fails', () => {
  const earlier = {
    items: [{ id: 'e1', type: 'EMAIL', class: 'PII', surrogate: 'sara.serra@example.com', created: 1760000000, sessions: 2 }],
    total: 120, page: 1, per_page: 50, pages: 3, types: { EMAIL: 120 },
  }

  it('shows the error with its Try again, and nothing of what an earlier search found as its answer', () => {
    list.has = { data: earlier }
    const found = page(server('person'))
    expect(found).toContain('sara.serra@example.com')
    expect(found).toContain('of 120')
    expect(found).toContain('page=2')
    expect(found).not.toContain('role="alert"')

    list.has = { data: earlier, error: new ApiError(404, 'not found') }  // an instance that has no such route yet
    const failed = page(server('person'))
    expect(failed).toMatch(/role="alert"[\s\S]*404: not found[\s\S]*Try again/)
    expect(failed).not.toContain('sara.serra@example.com')
    expect(failed).not.toContain('120')
    expect(failed).not.toContain('page=2')
    expect(failed).toContain('<option value="EMAIL">') // the filter keeps the types it knows
  })
})

describe('the notice after a Forget that left a copy of the vault unclean', () => {
  const notice = (left: 'later' | 'kept') =>
    renderToStaticMarkup(
      h(MeContext.Provider, { value: signedIn(computer) }, h(CopiesNotice, { left, onDismiss: () => undefined })),
    )

  it('says what becomes of the value, or what to do, in every language, with its documentation', async () => {
    const said = new Set<string>()
    for (const lng of ['en', 'it', 'de', 'fr', 'es']) {
      await i18n.changeLanguage(lng)
      for (const left of ['later', 'kept'] as const) {
        const html = notice(left)
        expect(html).toMatch(/^<p role="status"/)
        expect(html).toContain('data-docs="why.upgradeCopies"')
        expect(html).toMatch(/<code[^>]*>latet upgrade<\/code>/)
        expect(/<code[^>]*>backups<\/code>/.test(html), `${lng} ${left}`).toBe(left === 'kept') // the folder to look in
        // Which of them: beside them are the agents' settings from before Latet, which a disconnect restores from.
        // A copy that a crash cut off is in a `.before-...` one.
        for (const name of [/<code[^>]*>before-\.\.\.<\/code>/, /<code[^>]*>\.before-\.\.\.<\/code>/])
          expect(name.test(html), `${lng} ${left}`).toBe(left === 'kept')
        said.add(html)
      }
    }
    expect(said.size).toBe(10)
  })
})
