// An exchange the rule hold stopped (`leftovers: hold`, block code `leftover-held`; final review, dashboard I1): the
// request went, masked, and Latet stopped the answer at a tool call where a fake may be left, or the Claude Code plugin
// denied a tool's input. Never explained as a request not sent, nor a tool input as nothing stopped.

import { createElement as h, Fragment, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ExchangeDetail } from '../api/types'
import { FlagBadge, TransportStatus } from '../components/badges'
import { WhyBlocked } from '../components/exchange/WhyBlocked'
import i18n from '../i18n'
import { explainBlock, isHeld } from '../lib/blocks'
import { parseFlags } from '../lib/flags'
import { MeContext, type MeState } from '../lib/me'
import { detailOf, heldExchanges, initialExchanges } from '../mock/fixtures'
import { ExchangeBody, Verdict } from '../pages/ExchangePage'
import { computer } from './eop35-fixtures'

vi.mock('../components/Floating', async (original) => ({
  ...(await original<typeof import('../components/Floating')>()),
  Tooltip: ({ content, children }: { content: ReactNode; children: ReactNode }) => h(Fragment, null, children, content),
}))

function render(children: ReactNode): string {
  const value: MeState = { me: computer, unreachable: false, customTypes: new Set(), reload: () => undefined, reloadConfig: () => undefined }
  return renderToStaticMarkup(h(MemoryRouter, null, h(MeContext.Provider, { value }, children)))
}

function text(html: string): string {
  return html.replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ').trim()
}

const [gateway, plugin] = heldExchanges().map(detailOf) as [ExchangeDetail, ExchangeDetail]
const untexted = (detail: ExchangeDetail): ExchangeDetail => ({ ...detail, response: null })
const t = (key: string, values?: Record<string, unknown>) => i18n.t(key, values)

beforeEach(async () => {
  await i18n.changeLanguage('en')
})

describe('an exchange the rule hold stopped', () => {
  it('is told by its code, whatever the history keeps', () => {
    expect(isHeld(gateway.summary) && isHeld(plugin.summary)).toBe(true)
    expect(explainBlock(gateway)).toMatchObject({ kind: 'held', held: ['digits'] })
    expect(explainBlock({ ...gateway, sensitive: { block_reason: 'Latet held this answer: ...' } })?.kind).toBe('held')
    expect(initialExchanges.some((x) => isHeld(x.summary))).toBe(false) // the sample's counts stay as the screenshots show
  })

  it('is explained as an answer stopped at a tool call, never as a request not sent', () => {
    const words = text(render(h(WhyBlocked, { detail: gateway })))
    expect(words).toContain(t('exchange.why.held.title'))
    expect(words).toContain(t('leftovers.reasons.digits.label'))
    expect(words).not.toContain(t('exchange.why.other.title'))
    expect(words).not.toContain('latet doctor')
    expect(words).not.toMatch(/Nothing left your (computer|machine)/)
  })

  it('shows no "Not sent" banner, its request as sent, and its own line where no response was kept', () => {
    const words = text(render(h(ExchangeBody, { detail: gateway })))
    // Nothing on the page says the request was not sent (re-review P2-41): the flow strip, the coverage lines, the
    // request's banner and panes.
    for (const key of [
      'exchange.request.notSent',
      'exchange.panes.wouldSend',
      'exchange.flow.notSent',
      'exchange.flow.blockedDetail',
      'coverage.blocked.before',
      'coverage.blocked.attempted',
      'coverage.refusal.other',
    ]) {
      expect(words, key).not.toContain(t(key))
    }
    expect(words).toContain(t('exchange.flow.sent'))
    expect(words).toContain(t('exchange.flow.heldDetail'))
    const attempted = text(render(h(ExchangeBody, { detail: { ...gateway, summary: { ...gateway.summary, overhead_ms: 12 } } })))
    expect(attempted).not.toContain(t('coverage.blocked.attempted'))
    const bare = text(render(h(ExchangeBody, { detail: untexted(gateway) })))
    expect(bare).toContain(t('exchange.response.held'))
    expect(bare).not.toContain(t('exchange.response.blocked'))
  })

  it('says, for an answer Latet could not read, that it could not check it, never that a tool call held a fake', () => {
    const unread: ExchangeDetail = { ...gateway, response: null, summary: { ...gateway.summary, leftovers: { 'not-checked': 1 } } }
    expect(explainBlock(unread)).toMatchObject({ kind: 'held', held: ['not-checked'] })
    const words = text(render(h(WhyBlocked, { detail: unread })))
    expect(words).toContain(t('exchange.why.heldUnread.title'))
    expect(words).not.toContain(t('exchange.why.held.title'))
    expect(words).not.toContain(t('exchange.why.held.meant'))
  })

  it('names, in its example of an answer not checked yet, both reasons: an upgrade and a vault that does not answer', () => {
    for (const key of ['exchange.why.heldUnread.happened', 'exchange.why.heldUnread.todo']) {
      const words = i18n.t(key, { lng: 'en' })
      expect(words).toContain('upgrade')
      expect(words).toContain("vault's database")
    }
  })

  it('says Blocked as a hold, never that nothing left', () => {
    const [blocked] = parseFlags(['blocked'])
    const held = text(render(h(FlagBadge, { flag: blocked!, held: true })))
    expect(held).toContain(t('flags.blocked.heldHelp'))
    expect(text(render(h(FlagBadge, { flag: blocked! })))).toContain(t('flags.blocked.help'))
  })
})

describe("a tool's input the plugin denied", () => {
  it('has its own verdict and tag, never "nothing was sent or stopped"', () => {
    const verdict = text(render(h(Verdict, { detail: plugin })))
    expect(verdict).toContain(t('exchange.verdict.toolInputDenied'))
    expect(verdict).not.toContain(t('exchange.verdict.toolInputDetail'))
    const tag = text(render(h(TransportStatus, { summary: plugin.summary })))
    expect(tag).toContain(t('transport.toolInputDenied'))
    expect(tag).not.toContain(t('transport.toolInputHelp'))
  })
})

describe("a tool's input (dashboard minors M5, M6)", () => {
  const restored = initialExchanges.map(detailOf).find((x) => x.summary.path === '/plugin/tool-input' && !isHeld(x.summary))!

  it('shows no size and, its input not kept, says so rather than "no response"', () => {
    const words = text(render(h(ExchangeBody, { detail: untexted(restored) })))
    expect(words).not.toContain(t('exchange.meta.size'))
    expect(words).toContain(t('exchange.response.toolInputNone'))
    expect(words).not.toContain(t('exchange.response.none'))
    expect(text(render(h(Verdict, { detail: restored })))).toContain(t('exchange.verdict.toolInputDetail'))
  })
})

describe.each(['it', 'de', 'fr', 'es'])('in %s', (lng) => {
  it('every new string is its own, never the English', async () => {
    await i18n.changeLanguage(lng)
    const keys = [
      'exchange.why.held.title',
      'exchange.why.held.happened',
      'exchange.why.held.meant',
      'exchange.why.held.todo',
      'exchange.why.heldUnread.title',
      'exchange.why.heldUnread.happened',
      'exchange.why.heldUnread.meant',
      'exchange.why.heldUnread.todo',
      'exchange.flow.heldDetail',
      'exchange.verdict.toolInputDenied',
      'exchange.verdict.toolInputDeniedDetail',
      'transport.toolInputDenied',
      'transport.toolInputDeniedHelp',
      'flags.blocked.heldHelp',
      'exchange.response.held',
      'exchange.response.toolInputNone',
    ]
    for (const key of keys) expect(i18n.t(key)).not.toBe(i18n.t(key, { lng: 'en' }))
    const words = text(render(h(WhyBlocked, { detail: gateway })))
    expect(words).toContain(i18n.t('exchange.why.held.title'))
  })
})
