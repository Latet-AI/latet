import { createElement as h } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, test } from 'vitest'
import type { ExchangeDetail, ExchangeSummary } from '../api/types'
import { CoverageList, PASS_LABEL } from '../components/exchange/CoverageList'
import { PartsCard, partsCopy } from '../components/exchange/WhyBlocked'
import i18n from '../i18n'
import { Verdict } from '../pages/ExchangePage'
import { partsDecider, partsLimit } from './blocks'
import { coverageOutcome, PASS_ORDER, refusalCategory, remedyFor, remedyOf, showsVerified } from './coverage'

// What the exchange page says of a request that carried something Latet does not know yet (0.16.0): each new code by
// its category, the way through each (a card in Approvals, or the setting that refused it), and what an approved new
// value passes as. From the history's safe summary alone: codes and categories, never a value.

function summary(over: Partial<ExchangeSummary> = {}): ExchangeSummary {
  return {
    id: 'ex_1',
    ts: 1_800_000_000,
    session: 'hg:l1:abc',
    agent: 'codex',
    agent_version: '0.172.0',
    upstream: 'chatgpt',
    path: '/{destination}/backend-api/codex/responses',
    protocol: 'openai',
    mode: 'rewrite',
    transport: 'http',
    model: 'gpt-5.5-codex',
    status: 200,
    latency_ms: 900,
    overhead_ms: 12,
    tokens: null,
    masked: 0,
    new_masked: 0,
    by_type: {},
    new_by_type: {},
    restored: 0,
    flags: [],
    verified: true,
    block_reason: null,
    project: null,
    coverage: 'complete-accounting',
    launch: null,
    passes: [],
    unknown_members: 'ask',
    profile: 'chatgpt.codex.responses.1',
    removed: { headers: 0, members: 0 },
    ...over,
  }
}

const blocked = (code: string, over: Partial<ExchangeSummary> = {}) =>
  summary({ flags: ['blocked'], block_reason: code, overhead_ms: null, status: 400, ...over })

function render(of: ExchangeSummary): string {
  return renderToStaticMarkup(h(MemoryRouter, null, h(CoverageList, { summary: of })))
}

function text(html: string): string {
  return html.replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;/g, "'").replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/\s+/g, ' ').trim()
}

const say = (key: string, options?: Record<string, unknown>) => i18n.t(key, options).replace(/\s+/g, ' ')

describe('a request refused before its content was judged', () => {
  test.each([
    ['egress-refused', 'egress'],
    ['no-route', 'route'],
    ['no-signing-route', 'route'],
    ['envelope-state-unavailable', 'state'],
    ['conversation-unread', 'state'],
    ['settings-changed', 'settings'],
  ] as const)('%s says why, as %s', (code, category) => {
    expect(refusalCategory(code)).toBe(category)
    expect(text(render(blocked(code)))).toContain(say(`coverage.refusal.${category}`))
  })
})

describe('each new code, by its category', () => {
  test.each([
    ['body-new-value', 'new-value'],
    ['body-new-id', 'new-value'],
    ['body-new-cache-key', 'new-value'],
    ['body-new-model', 'new-value'],
    ['envelope-new-model', 'new-value'],
    ['body-new-parts-waiting', 'waiting'],
    ['body-new-part-refused', 'part-refused'],
    ['body-new-parts-limit', 'parts-limit'],
  ] as const)('%s is %s, never "other"', (code, category) => {
    expect(refusalCategory(code)).toBe(category)
    const shown = text(render(blocked(code)))
    expect(shown).toContain(say(`coverage.refusal.${category}`))
    expect(shown).not.toContain(say('coverage.refusal.other'))
  })

  test.each(['body-new-parts-waiting', 'body-new-part-refused', 'body-new-parts-limit'])(
    '%s: the way through is its card in Approvals, on a WebSocket too',
    (code) => {
      expect(remedyOf(blocked(code), refusalCategory(code))).toBe('approvals')
      expect(remedyOf(blocked(code, { transport: 'ws' }), refusalCategory(code))).toBe('approvals')
      const html = render(blocked(code))
      expect(html).toMatch(/<a[^>]*href="\/approvals#new"[^>]*>Review it in Approvals<\/a>/)
      expect(text(html)).not.toContain(say('coverage.remedy.exception'))
      expect(text(html)).not.toContain(say('coverage.remedy.websocket'))
    },
  )

  test.each(['body-new-value', 'body-new-id', 'body-new-cache-key', 'body-new-model', 'envelope-new-model'])(
    '%s, refused under unknown_members: refuse: the setting that refused it is named, with its docs, and no card',
    (code) => {
      const refused = blocked(code, { unknown_members: 'refuse' })
      expect(remedyFor(refusalCategory(code))).toBe('strict-new')
      expect(remedyOf(refused, refusalCategory(code))).toBe('strict-new')
      const html = render(refused)
      // The setting and its two values in code: the words read without the backticks that mark them.
      const flat = (words: string) => words.replaceAll('`', '').replace(/\s+([,.:])/g, '$1')
      expect(flat(text(html))).toContain(flat(say('coverage.remedy.strict-new')))
      expect(html).toContain('<code')
      expect(html).toMatch(/href="[^"]*getting-started\/upgrading-to-0-11\/#new-members-and-values"/)
      expect(html).not.toContain('/approvals#new')
    },
  )

  test("a body member's refusal under refuse keeps its own remedy", () => {
    const member = blocked('body-unknown-member', { unknown_members: 'refuse' })
    expect(remedyOf(member, refusalCategory('body-unknown-member'))).toBe('strict-exception')
  })

  test('in every language, each written natively', async () => {
    try {
      for (const lang of ['it', 'de', 'fr', 'es']) {
        await i18n.changeLanguage(lang)
        for (const key of [
          'coverage.refusal.new-value',
          'coverage.refusal.waiting',
          'coverage.refusal.part-refused',
          'coverage.refusal.parts-limit',
          'coverage.remedy.approvals',
          'coverage.remedy.strict-new',
          'coverage.pass.approved',
          'coverage.pass.approved-company',
        ]) {
          expect(i18n.exists(key)).toBe(true)
          expect(i18n.t(key)).not.toBe(i18n.getFixedT('en')(key))
        }
      }
    } finally {
      await i18n.changeLanguage('en')
    }
  })
})

describe('what an approved new value passes as', () => {
  test('each has its label, and never reads as checked only', () => {
    expect(say(PASS_LABEL.approved)).toBe('a new value you approved')
    expect(say(PASS_LABEL['approved-company'])).toBe('a new value your security team approved')
    for (const pass of ['approved', 'approved-company'] as const) {
      expect(PASS_ORDER).toContain(pass)
      const passed = summary({ passes: [pass] })
      expect(coverageOutcome(passed)).toEqual({ kind: 'passed', passes: [pass], unread: false })
      const html = render(passed)
      expect(html).toContain(`data-pass="${pass}"`)
      expect(text(html)).not.toContain(say('coverage.pass.checked-only'))
    }
  })

  test('read with every detector before it was approved: it may still be verified', () => {
    expect(showsVerified(summary({ passes: ['approved'] }))).toBe(true)
    expect(showsVerified(summary({ passes: ['approved-company', 'checked-only'] }))).toBe(true)
  })

  test('said in the order the passes are read', () => {
    const outcome = coverageOutcome(summary({ passes: ['sent-before', 'approved-company', 'approved', 'checked-only'] }))
    expect(outcome).toEqual({ kind: 'passed', passes: ['checked-only', 'approved', 'approved-company', 'sent-before'], unread: false })
  })
})

describe('what the exchange says first', () => {
  const verdict = (of: ExchangeSummary) => {
    const detail: ExchangeDetail = { summary: of, request: { headers: [], slots: [], body_bytes: 10 }, response: null, leaks: [] }
    return renderToStaticMarkup(h(MemoryRouter, null, h(Verdict, { detail })))
  }
  const card = (end: 'waiting' | 'refused' | 'limit', limit: 'hour' | 'full' | 'request' | null = null) =>
    renderToStaticMarkup(h(MemoryRouter, null, h(PartsCard, { end, limit })))

  test('a request that waits: Waiting for approval, with the way to its card', () => {
    const html = verdict(blocked('body-new-parts-waiting'))
    expect(text(html)).toContain('Waiting for approval')
    expect(html).toMatch(/<a[^>]*href="\/approvals#new"[^>]*>Review it in Approvals<\/a>/)
    // Never the words of a request Latet could not handle.
    expect(text(html)).not.toContain(say('exchange.why.other.title'))
    expect(text(html)).not.toContain('latet doctor')
  })

  test('one you refused: said undated, with the way to Approvals, where each refused part shows its day (R32)', () => {
    // The exchange names none of its parts: which refusal stopped it, and so until when, is not known here.
    const html = verdict(blocked('body-new-part-refused'))
    expect(text(html)).toContain('You refused this.')
    expect(text(html)).not.toMatch(/until|stays refused/)
    expect(html).toMatch(/<a[^>]*href="\/approvals#new"[^>]*>Review it in Approvals<\/a>/)
    expect(text(card('refused'))).toContain('You refused this.')
  })

  test('its coverage line says it in the past: whether the refusal lasts now is not known from an old exchange (R35)', () => {
    expect(say('coverage.refusal.part-refused')).toBe('It carried something you had refused.')
    const shown = text(render(blocked('body-new-part-refused')))
    expect(shown).toContain('It carried something you had refused.')
    expect(shown).not.toMatch(/still lasts|lasts/)
  })

  test('approving it is said to stop the next try no longer for this, never to let it through', () => {
    const shown = text(card('waiting'))
    expect(shown).toContain("the agent's next try is no longer stopped for this")
    expect(shown).not.toContain('goes through')
  })

  // The agent's words of each cause of body-new-parts-limit (gateway/forward.py: parts_limit_words), its code the same.
  const limitWords = {
    request: 'Latet stopped this request: Codex sent 70 things this version of Latet does not know yet, and nothing was sent. One request can hold at most 64 new things for review; split the work into smaller requests, then retry.',
    hour: 'Latet stopped this request: Codex sent 1 thing this version of Latet does not know yet, and nothing was sent. Too many new things have been held for review in the last hour; you can retry in an hour.',
    full: "Latet stopped this request: Codex sent 1 thing this version of Latet does not know yet, and nothing was sent. Too many new things are waiting: decide some in Latet's dashboard, under Approvals, then retry.",
  }
  const told = (words: string) => {
    const detail: ExchangeDetail = {
      summary: blocked('body-new-parts-limit'),
      request: { headers: [], slots: [], body_bytes: 10 },
      response: null,
      leaks: [],
      sensitive: { block_reason: words },
    }
    return text(renderToStaticMarkup(h(MemoryRouter, null, h(Verdict, { detail }))))
  }

  test('no card opened, by its cause in the words its agent was told (R49)', () => {
    expect(partsLimit(limitWords.request)).toBe('request')
    expect(partsLimit(limitWords.hour)).toBe('hour')
    expect(partsLimit(limitWords.full)).toBe('full')
    expect(partsLimit("…Too many new things are waiting for your security team; you can retry once they decide some.")).toBe('full')
    expect(partsLimit(null)).toBeNull()
  })

  test('too many waiting: decide some first', () => {
    expect(text(card('limit', 'full'))).toContain('Too many new things are waiting. Decide some first.')
    expect(told(limitWords.full)).toContain('Too many new things are waiting. Decide some first.')
  })

  test('past the hour\'s new cards: retry in an hour, never "decide some", which lifts nothing', () => {
    const shown = told(limitWords.hour)
    expect(shown).toContain(say('newParts.exchange.limitHour'))
    expect(shown).toContain('Retry in an hour')
    expect(shown).not.toMatch(/Decide some|once some are decided/)
  })

  test('more new things than a card takes: split the request, never "decide some"', () => {
    const shown = told(limitWords.request)
    expect(shown).toContain(say('newParts.exchange.limitRequest'))
    expect(shown).toContain('Split the work into smaller requests')
    expect(shown).not.toMatch(/Decide some|once some are decided|in an hour/)
  })

  test('the words not kept: each cause with what helps it, and no title that tells you to decide some', () => {
    const shown = text(verdict(blocked('body-new-parts-limit')))
    expect(shown).toContain(say('newParts.exchange.limitUnknown'))
    expect(shown).toContain(say('newParts.exchange.limitUnknownDetail'))
    expect(shown).not.toContain('Decide some first')
    expect(partsCopy('limit', null, null)).toEqual({ title: 'newParts.exchange.limitUnknown', detail: 'newParts.exchange.limitUnknownDetail' })
  })

  test('its coverage line names no single cause', () => {
    const line = say('coverage.refusal.parts-limit')
    expect(line).toContain('no card could be opened')
    expect(line).not.toContain('were waiting already.')
  })

  test('in every language', async () => {
    try {
      for (const lang of ['it', 'de', 'fr', 'es']) {
        await i18n.changeLanguage(lang)
        for (const key of [
          'newParts.exchange.waiting',
          'newParts.exchange.waitingDetail',
          'newParts.exchange.refused',
          'newParts.exchange.limit',
          'newParts.exchange.limitHour',
          'newParts.exchange.limitHourDetail',
          'newParts.exchange.limitRequest',
          'newParts.exchange.limitRequestDetail',
          'newParts.exchange.limitUnknown',
          'newParts.exchange.limitUnknownDetail',
        ]) {
          expect(i18n.exists(key)).toBe(true)
          expect(i18n.t(key)).not.toBe(i18n.getFixedT('en')(key))
        }
        expect(i18n.exists('newParts.exchange.refusedNoDate')).toBe(false)
      }
    } finally {
      await i18n.changeLanguage('en')
    }
  })
})

describe('on a server, where someone else decides (Latet Enterprise)', () => {
  // The words the agent was told name who decides (gateway/forward.py), and the exchange says it after them.
  const told = {
    security: 'Latet stopped this request: your agent sent something that was refused in Latet, and nothing was sent. Your security team refused it; it stays refused for 30 days.',
    controllers: 'Latet stopped this request: your agent sent 1 thing this version of Latet does not know yet, and nothing was sent. The people who control this API key review it; you can retry once they approve.',
    you: 'Latet stopped this request: your agent sent something that was refused in Latet, and nothing was sent. It stays refused for 30 days; you can ask again in Latet\'s dashboard, under Approvals.',
  }

  test('who decides, read from those words', () => {
    expect(partsDecider(told.security)).toBe('security')
    expect(partsDecider(told.controllers)).toBe('controllers')
    expect(partsDecider("…Too many new things are waiting for the server's administration; you can retry once it decides some.")).toBe('administration')
    expect(partsDecider(told.you)).toBeNull()
    expect(partsDecider(null)).toBeNull()
  })

  test('your security team refused it: the exchange and its coverage line say so', () => {
    const card = text(renderToStaticMarkup(h(MemoryRouter, null, h(PartsCard, { end: 'refused', by: 'security' }))))
    expect(card).toContain('Your security team refused this.')
    expect(card).not.toContain('You refused this.')
    const line = text(renderToStaticMarkup(h(MemoryRouter, null, h(CoverageList, { summary: blocked('body-new-part-refused'), partsBy: 'security' }))))
    expect(line).toContain('It carried something your security team had refused.')
  })

  test('a card that waits for the people who control an API key says whom it waits for', () => {
    expect(partsCopy('waiting', 'controllers').title).toBe('newParts.card.waitingControllers')
    const card = text(renderToStaticMarkup(h(MemoryRouter, null, h(PartsCard, { end: 'waiting', by: 'controllers' }))))
    expect(card).toContain('Waiting for the people who control this API key')
    expect(partsCopy('refused', null)).toEqual({ title: 'newParts.exchange.refused', detail: 'newParts.exchange.refusedDetail' })
  })

  test('too many waiting for someone else: whom they wait for, never "decide some first"', () => {
    for (const [by, words] of [
      ['security', 'Too many new things are waiting for your security team.'],
      ['administration', "Too many new things are waiting for the server's administration."],
      ['controllers', 'Too many new things are waiting for the people who control this API key.'],
    ] as const) {
      const card = text(renderToStaticMarkup(h(MemoryRouter, null, h(PartsCard, { end: 'limit', by, limit: 'full' }))))
      expect(card).toContain(words)
      expect(card).toContain('Retry once some are decided.')
      expect(card).not.toContain('Decide some first')
      expect(card).not.toContain('no room for it in Approvals')
      // The hour's limit and a request too large are lifted the same way, whoever decides.
      expect(partsCopy('limit', by, 'hour')).toEqual(partsCopy('limit', null, 'hour'))
      expect(partsCopy('limit', by, 'request')).toEqual(partsCopy('limit', null, 'request'))
    }
    expect(partsCopy('limit', null, 'full')).toEqual({ title: 'newParts.exchange.limit', detail: 'newParts.exchange.limitDetail' })
  })

  test('in every language', async () => {
    try {
      for (const lang of ['it', 'de', 'fr', 'es']) {
        await i18n.changeLanguage(lang)
        for (const key of [
          'newParts.exchange.refusedSecurity',
          'newParts.exchange.refusedControllers',
          'newParts.exchange.refusedOthersDetail',
          'coverage.refusal.part-refused-security',
          'newParts.refused.untilSecurity',
          'newParts.exchange.limitSecurity',
          'newParts.exchange.limitAdministration',
          'newParts.exchange.limitControllers',
          'newParts.exchange.limitOthersDetail',
        ]) {
          expect(i18n.t(key, { date: 'x' })).not.toBe(i18n.getFixedT('en')(key, { date: 'x' }))
        }
      }
    } finally {
      await i18n.changeLanguage('en')
    }
  })
})
