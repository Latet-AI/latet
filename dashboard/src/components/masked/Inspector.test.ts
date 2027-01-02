import { createElement as h, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import type { LinkProps } from 'react-router'
import { expect, it, vi } from 'vitest'
import { vaultLink } from '../../lib/useVaultSearch'
import { SpanPopover } from './Inspector'
import type { SpanInfo } from './types'

// The markup of a link holds its address alone, and the text it carries beside it is what the Vault searches.
const links = vi.hoisted(() => [] as { to: unknown; state: unknown; text: ReactNode }[])
vi.mock('react-router', async (original) => ({
  ...(await original<typeof import('react-router')>()),
  Link: ({ to, state, children }: LinkProps) => {
    links.push({ to, state, text: children })
    return null
  },
}))

it("links a value's entry to the Vault on its fake, which the address does not hold", () => {
  const info: SpanInfo = {
    pair: 's-1',
    footnote: 1,
    type: 'EMAIL',
    cls: 'PII',
    rule: 'pii:email',
    module: 'personal',
    via: 'restore',
    entity: 'e1',
    original: 'giulia.conti@pec-studio.it',
    sent: 'marta.greco@gmail.com',
    redacted: false,
    known: true,
    json: false,
    side: 'sent',
  }
  const current = { el: null as unknown as HTMLElement, info, pinned: false, scope: null }
  renderToStaticMarkup(h(SpanPopover, { current, actions: false, onClose: () => undefined, onPointer: () => undefined }))
  const entry = links.find((link) => link.text === 'e1')
  expect(entry).toMatchObject({ to: '/vault', state: { search: 'marta.greco@gmail.com' } })
  expect({ to: entry?.to, state: entry?.state }).toEqual(vaultLink('marta.greco@gmail.com')) // as the Vault reads it
})
