import { expect, mock, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'
import type { On, TurnStepChunk, TurnStepResult } from 'claude-code'

import { apiSlots, callsChanged, collectKeys, numberLeaves, numbersPut, renameKeys, rowTexts, sameNumber } from '../hooks/walk.ts'

// A fake bridge: masks SECRET-123 as FAKE-999, restores it, and reports leaks of LEAK-1. Its ping says `version`, and
// the start of the daemon's process (`started`) where one is given.
function bridge(
  on,
  calls: string[] = [],
  down: boolean | (() => boolean) = false,
  bodies: Record<string, unknown>[] = [],
  findings: unknown[] = [],
  verdict: Record<string, unknown> = { ok: true, reason: null, toast: null },
  version: string | (() => string) = '0.19.4',
  started: () => string | undefined = () => undefined,
) {
  on('http.fetch', ($, e) => {
    const path = e.url.split('/_latet/engine/v1/')[1]
    calls.push(path)
    const body = e.init?.body ? JSON.parse(e.init.body) : {}
    bodies.push(body)
    if (typeof down === 'function' ? down() : down) return { deny: 'connection refused' }
    let reply: unknown = { ok: true }
    if (path === 'mask') {
      reply = {
        items: body.items.map((i) => {
          if (i.image) {
            // Images: SECRET-IMG comes back painted (MASKED-IMG), CLEAN-IMG as it was, BAD-IMG withheld.
            if (i.image.data === 'BAD-IMG') return { image: null, count: 0, withheld: 'it could not be read' }
            if (i.image.data === 'CLEAN-IMG') return { image: i.image, count: 0 }
            return { image: { data: 'MASKED-IMG', media_type: 'image/png' }, count: 1 }
          }
          return i.text.includes('STOP-ME')
            ? { text: '[withheld by Latet: no]', count: 0, blocked: 'the local reviewer could not read the user text' }
            : { text: i.text.replaceAll('SECRET-123', 'FAKE-999'), count: 1 }
        }),
      }
    }
    if (path === 'rehydrate') reply = { items: body.items.map((t) => t.replaceAll('FAKE-999', 'SECRET-123')), restored: 1 }
    // The rule `leftovers: hold`: a tool call's input that writes LEFT-PHONE (a regrouped phone's fake) is held; one that
    // writes BAD-HOLD is held for reasons that are no codes.
    if (path === 'rehydrate' && body.model && body.items.some((t: string) => t.includes('LEFT-PHONE'))) {
      const held = body.items.some((t: string) => t.includes('BAD-HOLD')) ? ['Mario Rossi'] : ['ambiguous']
      reply = { items: body.items, restored: 0, leftovers: { ambiguous: 1 }, held }
    }
    // A tool call's input whose numbers hold 393136976854 (a phone's fake written as a JSON number) is held.
    if (path === 'rehydrate' && body.model && (body.numbers ?? []).includes('393136976854')) {
      reply = { items: body.items, restored: 0, leftovers: { ambiguous: 1 }, held: ['ambiguous'] }
    }
    // A tool call's numbers answered (0.19.0): 2145.1, the fake of the amount 4500.00, comes back as 4500, and so does
    // 2145, the model's 2145.00, as JavaScript writes it; any other stays as the model wrote it (null). Answered whatever
    // the hook said of its numbers (`numbers_back`): the hook writes none it did not ask for.
    if (path === 'rehydrate' && body.model && Array.isArray(body.numbers) && !('held' in (reply as object))) {
      const back = (n: string) => (n === '2145.1' || n === '2145' ? '4500' : null)
      reply = { ...(reply as object), numbers: body.numbers.map(back) }
    }
    // A text the daemon gives back nothing for: its answer holds no items.
    if (path === 'rehydrate' && body.items.some((t: string) => t.includes('NO-ITEMS'))) reply = { items: [], restored: 0 }
    // A value whose mark as given back the daemon cannot write: its store did not answer (503).
    if (path === 'rehydrate' && body.items.some((t: string) => t.includes('NO-MARK'))) {
      return { value: { status: 503, ok: false, headers: {}, text: JSON.stringify({ error: 'store' }) } }
    }
    if (path === 'ping') {
      const start = started()
      reply = { ok: true, version: typeof version === 'function' ? version() : version, ...(start ? { started: start } : {}) }
    }
    if (path === 'outbound') {
      const fake = body.values.some((v) => v.includes('FAKE-999'))
      reply = fake ? { found: ['PERSON'], reason: `Latet stopped this ${body.tool} call.` } : { found: [], reason: null }
    }
    if (path === 'instructions') reply = { findings }
    if (path === 'route-check') reply = verdict
    if (path === 'verify') {
      const at = body.slots.findIndex((s) => s.text.includes('LEAK-1'))
      const blocking = at >= 0 ? [{ type: 'PASSWORD', kind: 'tool_result', preview: 'PASSWORD[6]', new: true }] : []
      if ((body.images ?? []).some((i) => i.data === 'SECRET-IMG')) blocking.push({ type: 'EMAIL', kind: 'image_text', preview: 'EMAIL[19]', new: true })
      reply = { blocking, flagged: [], inherited: at >= 0 && at < (body.history ?? 0) }
    }
    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify(reply) } }
  })
}

test('a typed prompt is masked before Claude Code sends it', async ($, on) => {
  bridge(on)
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await startLocal($, on)
  const result = await $.prompt.submit({ text: 'my key is SECRET-123', wait: false, origin: { kind: 'composer' } })
  expect(result.text).toBe('my key is FAKE-999')
})

test('the prompt is held back when the daemon cannot be reached', async ($, on) => {
  let down = false
  const calls: string[] = []
  bridge(on, calls, () => down)
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await startLocal($, on, calls)
  down = true
  const result = await $.prompt.submit({ text: 'my key is SECRET-123', wait: false, origin: { kind: 'composer' } })
  expect(result.drop).toContain('Latet could not mask this prompt')
  expect(calls).toEqual(['mask'])
})

test('row texts are collected and put back in place (session.append)', async () => {
  const content = [
    { type: 'text', text: 'see the file' },
    { type: 'tool_result', tool_use_id: 't1', content: 'API_KEY=SECRET-123' },
    { type: 'tool_result', tool_use_id: 't2', content: [{ type: 'text', text: 'TOKEN=SECRET-123' }, { type: 'image' }] },
  ]
  const { texts, ids, rebuild } = rowTexts(content)
  expect(texts).toEqual(['see the file', 'API_KEY=SECRET-123', 'TOKEN=SECRET-123'])
  expect(ids).toEqual([undefined, 't1', 't2'])
  const out = rebuild(texts.map((t) => t.replaceAll('SECRET-123', 'FAKE-999')))
  expect(out[1].content).toBe('API_KEY=FAKE-999')
  expect(out[2].content[0].text).toBe('TOKEN=FAKE-999')
  expect(out[2].content[1]).toEqual({ type: 'image' })
  expect(content[1].content).toBe('API_KEY=SECRET-123') // the original is untouched
})

test('local tools receive the real values', async ($, on) => {
  bridge(on)
  let written = ''
  on('tool.call', ($, e) => {
    written = e.content
    return { result: 'ok' }
  })
  await startLocal($, on)
  await $.tool.call({ tool: 'Write', file_path: 'key.txt', content: 'FAKE-999' })
  expect(written).toBe('SECRET-123')
})

test('a local tool\'s input goes to the daemon marked as the model\'s own, and nothing on screen does', async ($, on) => {
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies)
  on('tool.call', () => ({ result: 'ok' }))
  on('ui.render', () => ({ type: 'Text' }))
  await startLocal($, on, calls, bodies)
  await $.tool.call({ tool: 'Write', file_path: 'key.txt', content: 'FAKE-999' })
  const call = bodies[calls.indexOf('rehydrate')]
  expect(call.model).toBe(true)
  expect(call.items).toEqual(['key.txt', 'FAKE-999']) // as the model wrote it: the daemon restores it
  calls.length = 0
  bodies.length = 0
  await $.ui.render({ surface: 'terminal', component: 'AssistantMessage', requestId: 'm1', props: { text: 'saved FAKE-999', isFirstOfReply: true } })
  expect(calls).toContain('rehydrate')
  expect(bodies[calls.indexOf('rehydrate')].model).toBeUndefined()
})

test('an assistant message is sent with shown assistant', async ($, on) => {
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies, [], undefined, '0.19.0')
  on('ui.render', () => ({ type: 'Text' }))
  await startLocal($, on, calls, bodies)
  await $.ui.render({ surface: 'terminal', component: 'AssistantMessage', requestId: 'm1', props: { text: 'saved FAKE-999', isFirstOfReply: true } })
  expect(bodies[calls.indexOf('rehydrate')]!.shown).toBe('assistant') // the daemon marks what it puts back
  calls.length = 0
  bodies.length = 0
  // A text you typed and a tool's output on the screen are never sent so: a tool's output marks nothing.
  await $.ui.render({ surface: 'terminal', component: 'UserMessage', requestId: 'm2', props: { text: 'my FAKE-999', origin: { kind: 'composer' }, isExpanded: false } })
  await $.ui.render({
    surface: 'terminal', component: 'ToolResult', requestId: 't1',
    props: { tool_use_id: 't1', tool: 'Bash', output: { stdout: 'KEY=FAKE-999', stderr: '' }, isErrored: false },
  })
  expect(calls.filter((c) => c === 'rehydrate')).toHaveLength(2)
  expect(bodies.every((b) => !('shown' in b))).toBe(true)
})

test('an old daemon gets no shown key', async ($, on) => {
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies, [], undefined, '0.18.1') // a daemon that would refuse the key
  on('ui.render', () => ({ type: 'Text' }))
  await startLocal($, on, calls, bodies)
  await $.ui.render({ surface: 'terminal', component: 'AssistantMessage', requestId: 'm1', props: { text: 'saved FAKE-999', isFirstOfReply: true } })
  expect(calls).toContain('rehydrate')
  expect('shown' in bodies[calls.indexOf('rehydrate')]!).toBe(false)
})

test('the scope says unread to a new daemon and nothing to an old one', async ($, on) => {
  // A resumed session: its history holds texts the daemon never read as they were written.
  const history: unknown[] = [{ role: 'user', content: 'pay FAKE-999' }, { role: 'assistant', content: 'paid FAKE-999' }]
  let version = '0.19.0'
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies, [], undefined, () => version)
  session(on, { LATET_BRIDGE_URL: 'http://127.0.0.1:5283', LATET_AUTOSTART: '0' }, {}, history)
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  const told = bodies[calls.indexOf('scope')]!
  expect(told.items).toEqual(['pay FAKE-999', 'paid FAKE-999'])
  expect(told.unread).toBe(true)
  // An older daemon would refuse the key: it reads the history as read, as it always did.
  version = '0.18.1'
  calls.length = 0
  bodies.length = 0
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  const old = bodies[calls.indexOf('scope')]!
  expect(old.items).toEqual(['pay FAKE-999', 'paid FAKE-999'])
  expect('unread' in old).toBe(false)
  // A new session holds no history: no scope is asked, and nothing is said unread.
  version = '0.19.0'
  history.length = 0
  calls.length = 0
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  expect(calls).not.toContain('scope')
})

// A resumed session: its history holds texts the daemon never read as they were written.
const RESUMED = [{ role: 'user', content: 'pay FAKE-999' }, { role: 'assistant', content: 'paid FAKE-999' }]

// Each step of a turn, as Claude Code asks it of the model: answered at once.
function steps($: Engine, on: On) {
  on('clock.sleep', () => ({ value: undefined })) // a daemon not answering at the start is not waited for
  on('ui.toast', () => ({ value: undefined }))
  on('turn.step', async function* ($, e) {
    return { turnId: e.turnId, index: e.index, answer: 'ok', toolUses: [], stopReason: 'end_turn', usage: null }
  })
  return async (n: number) => {
    const stream = $.turn.step({ turnId: `t${n}`, index: 0, model: 'claude-test', messageCount: 2 })
    let step = await stream.next()
    while (step.done !== true) step = await stream.next()
  }
}

test('a daemon restarted during the session is asked the scope again, its history unread', async ($, on) => {
  let started = 'a'.repeat(32)
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies, [], undefined, '0.19.0', () => started)
  const step = steps($, on)
  await startLocal($, on, calls, bodies, RESUMED)
  await step(1)
  expect(calls).toContain('ping') // each step asks whether the daemon is the one that read the history
  expect(calls).not.toContain('scope')
  started = 'b'.repeat(32) // restarted or upgraded: what it held of the session in memory is gone
  calls.length = 0
  bodies.length = 0
  await step(2)
  const told = bodies[calls.indexOf('scope')]!
  expect(told.items).toEqual(['pay FAKE-999', 'paid FAKE-999'])
  expect(told.unread).toBe(true)
  expect(calls.indexOf('scope')).toBeLessThan(calls.indexOf('verify')) // before the step's request is checked
  calls.length = 0
  await step(3)
  expect(calls).not.toContain('scope') // once
})

test('a session resumed while the daemon was down is scoped at the first check that reaches it', async ($, on) => {
  let up = false
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, () => !up, bodies, [], undefined, '0.19.0', () => 'a'.repeat(32))
  on('prompt.submit', ($, e) => ({ text: e.text }))
  const step = steps($, on)
  await startLocal($, on, calls, bodies, RESUMED)
  up = true
  await $.prompt.submit({ text: 'and the next one', wait: false, origin: { kind: 'composer' } })
  expect(calls.slice(0, 3)).toEqual(['route-check', 'ping', 'scope'])
  expect(bodies[2]!.items).toEqual(['pay FAKE-999', 'paid FAKE-999'])
  expect(bodies[2]!.unread).toBe(true)
  calls.length = 0
  await step(1)
  await $.prompt.submit({ text: 'and another', wait: false, origin: { kind: 'composer' } })
  expect(calls).not.toContain('scope')
})

test('an old daemon is never told unread, nor asked its start or the scope again at each call', async ($, on) => {
  let up = false
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, () => !up, bodies, [], undefined, '0.18.1') // its ping says no start
  on('prompt.submit', ($, e) => ({ text: e.text }))
  on('tool.call', () => ({ result: 'ok' }))
  const step = steps($, on)
  await startLocal($, on, calls, bodies, RESUMED)
  up = true
  await $.prompt.submit({ text: 'and the next one', wait: false, origin: { kind: 'composer' } })
  const told = bodies[calls.indexOf('scope')]!
  expect(told.items).toEqual(['pay FAKE-999', 'paid FAKE-999'])
  expect('unread' in told).toBe(false)
  calls.length = 0
  for (let n = 1; n < 4; n++) await step(n)
  await $.prompt.submit({ text: 'again', wait: false, origin: { kind: 'composer' } })
  await $.tool.call({ tool: 'Bash', tool_use_id: 'toolu_1', command: 'cat FAKE-999' })
  const row = { type: 'tool_result', tool_use_id: 'toolu_1', content: 'paid FAKE-999' }
  await $.session.append({ door: 'tool-result', message: { role: 'user', content: [row] } } as never).catch(() => undefined)
  expect(calls).not.toContain('ping') // only Task 4's version re-ask, every twenty assistant texts shown
  expect(calls).not.toContain('scope')
})

test('a daemon restarted between turns is asked the scope again before the next prompt is masked', async ($, on) => {
  let started = 'a'.repeat(32)
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies, [], undefined, '0.19.0', () => started)
  on('ui.toast', () => ({ value: undefined }))
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await startLocal($, on, calls, bodies, RESUMED)
  await $.prompt.submit({ text: 'my key is SECRET-123', wait: false, origin: { kind: 'composer' } })
  expect(calls).toEqual(['ping', 'mask']) // the same daemon: no scope
  started = 'b'.repeat(32) // `latet upgrade`, then the next prompt
  calls.length = 0
  bodies.length = 0
  await $.prompt.submit({ text: 'pay half of it', wait: false, origin: { kind: 'composer' } })
  expect(calls).toEqual(['ping', 'scope', 'mask'])
  expect(bodies[1]!.items).toEqual(['pay FAKE-999', 'paid FAKE-999'])
  expect(bodies[1]!.unread).toBe(true)
})

test('a daemon restarted during a turn is asked the scope again before the next tool call and result', async ($, on) => {
  let started = 'a'.repeat(32)
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies, [], undefined, '0.19.0', () => started)
  on('ui.toast', () => ({ value: undefined }))
  on('tool.call', () => ({ result: 'ok' }))
  await startLocal($, on, calls, bodies, RESUMED)
  await $.tool.call({ tool: 'Bash', tool_use_id: 'toolu_1', command: 'cat FAKE-999' })
  expect(calls).toEqual(['ping', 'rehydrate'])
  started = 'b'.repeat(32) // restarted while the turn ran
  calls.length = 0
  bodies.length = 0
  await $.tool.call({ tool: 'Bash', tool_use_id: 'toolu_2', command: 'pay FAKE-999' })
  expect(calls).toEqual(['ping', 'scope', 'rehydrate'])
  expect(bodies[1]!.unread).toBe(true)
  // Restarted again while the tool ran: its result, which a handler of its own masks, waits for the scope too.
  started = 'c'.repeat(32)
  calls.length = 0
  bodies.length = 0
  const row = { type: 'tool_result', tool_use_id: 'toolu_2', content: 'paid FAKE-999' }
  await $.session.append({ door: 'tool-result', message: { role: 'user', content: [row] } } as never).catch(() => undefined)
  expect(calls).toEqual(['ping', 'scope', 'mask'])
  expect(bodies[1]!.unread).toBe(true)
})

test('a daemon restarted is asked the scope again before a skill prompt and the context are masked', async ($, on) => {
  // The system prompt, a skill's and the context are read for the values given back too (0.19.0's last step of
  // masking), by a daemon that knows the session's history: one restarted since is asked the scope first.
  let started = 'a'.repeat(32)
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies, [], undefined, '0.19.0', () => started)
  on('ui.toast', () => ({ value: undefined }))
  on('skill.prompt', ($, e) => ({ text: e.text }))
  on('prompt.context', ($, e) => ({ blocks: e.blocks, instructionFiles: e.instructionFiles }))
  await startLocal($, on, calls, bodies, RESUMED)
  started = 'b'.repeat(32)
  calls.length = 0
  bodies.length = 0
  await $.skill.prompt({ skill: 'pay', text: 'pay the invoice SECRET-123' })
  expect(calls).toEqual(['ping', 'scope', 'mask'])
  expect(bodies[1]?.unread).toBe(true)
  started = 'c'.repeat(32)
  calls.length = 0
  bodies.length = 0
  await $.prompt.context({ blocks: [{ name: 'claudeMd', text: 'the key is SECRET-123' }], instructionFiles: [] })
  expect(calls).toEqual(['ping', 'scope', 'mask'])
  calls.length = 0
  await $.skill.prompt({ skill: 'pay', text: 'pay it again' })
  expect(calls).toEqual(['ping', 'mask']) // the same daemon: no scope
})

test('a daemon that answers only after the start is asked its version at the first prompt', async ($, on) => {
  let up = false
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, () => !up, bodies, [], undefined, '0.19.0')
  on('clock.sleep', () => ({ value: undefined }))
  on('ui.toast', () => ({ value: undefined }))
  on('prompt.submit', ($, e) => ({ text: e.text }))
  on('ui.render', () => ({ type: 'Text' }))
  await startLocal($, on, calls, bodies) // not answering: its version is not known
  up = true
  const result = await $.prompt.submit({ text: 'my key is SECRET-123', wait: false, origin: { kind: 'composer' } })
  expect(result.text).toBe('my key is FAKE-999')
  expect(calls.slice(0, 2)).toEqual(['route-check', 'ping']) // the route checked, then the version asked
  calls.length = 0
  bodies.length = 0
  await $.ui.render({ surface: 'terminal', component: 'AssistantMessage', requestId: 'm1', props: { text: 'saved FAKE-999', isFirstOfReply: true } })
  expect(bodies[calls.indexOf('rehydrate')]!.shown).toBe('assistant')
})

test('a daemon upgraded during the session is asked its version again', async ($, on) => {
  let version = '0.18.1'
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies, [], undefined, () => version)
  on('ui.render', () => ({ type: 'Text' }))
  await startLocal($, on, calls, bodies)
  version = '0.19.0' // upgraded: the plugin knows the old version still
  const shown = async (n: number) => {
    calls.length = 0
    bodies.length = 0
    await $.ui.render({ surface: 'terminal', component: 'AssistantMessage', requestId: `m${n}`, props: { text: `saved FAKE-999 ${n}`, isFirstOfReply: true } })
    return bodies[calls.indexOf('rehydrate')]!.shown
  }
  expect(await shown(0)).toBeUndefined()
  for (let n = 1; n < 19; n++) await shown(n)
  expect(calls).not.toContain('ping')
  expect(await shown(19)).toBe('assistant') // the twentieth asks again first
  expect(calls).toContain('ping')
})

test('a tool call whose values the daemon cannot mark is denied', async ($, on) => {
  bridge(on, [], false, [], [], undefined, '0.19.0')
  let ran = false
  on('tool.call', () => {
    ran = true
    return { result: 'ok' }
  })
  await startLocal($, on)
  const call = await $.tool.call({ tool: 'Bash', command: 'pay NO-MARK FAKE-999' })
  expect(ran).toBe(false)
  expect(call.deny).toContain('Latet could not restore the real values for this tool call')
})

test('test_plugin_hold_denies_a_leftover: a tool input with a place is denied under hold, naming the tool and the reason', async ($, on) => {
  const calls: string[] = []
  bridge(on, calls)
  let ran = false
  on('tool.call', () => {
    ran = true
    return { result: 'ok' }
  })
  await startLocal($, on, calls)
  const call = await $.tool.call({ tool: 'Bash', command: 'call LEFT-PHONE and FAKE-999' })
  expect(ran).toBe(false)
  expect(call.deny).toBe('Latet held this call to the tool Bash: a fake may be left in its input (ambiguous). It was ' +
    'not run (the rule leftovers: hold); the call is in Latet\'s dashboard.')
  expect(call.deny).not.toContain('SECRET-123')
  expect(call.deny).not.toContain('LEFT-PHONE')
  expect(calls).toEqual(['rehydrate'])
})

test('the numbers of a tool input go to the daemon to be checked, said exact or not, and are never put back', async ($, on) => {
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies)
  let ran: Record<string, unknown> = {}
  on('tool.call', ($, e) => {
    ran = e
    return { result: 'ok' }
  })
  await startLocal($, on, calls, bodies)
  // 6011555544443333111 is past 2^53: JavaScript reads it as 6011555544443333000, so its digits are not the model's.
  // Bash's type has no field for a number: the input goes as the model may write it.
  // eslint-disable-next-line no-loss-of-precision
  await $.tool.call({ tool: 'Bash', command: 'echo FAKE-999', port: 8080, card: 6011555544443333111, nested: { ids: [7, 2.5] } } as never)
  const call = bodies[calls.indexOf('rehydrate')]!
  expect(call.model).toBe(true)
  expect(call.numbers).toEqual(['8080', '6011555544443333000', '7', '2.5'])
  expect(call.exact).toEqual([true, false, true, true])
  expect(ran.command).toBe('echo SECRET-123')
  expect(ran.port).toBe(8080) // never put back
  calls.length = 0
  bodies.length = 0
  await $.tool.call({ tool: 'Write', file_path: 'key.txt', content: 'FAKE-999' })
  expect(bodies[calls.indexOf('rehydrate')]!.numbers).toBeUndefined() // no number: the call as before
})

test('a tool input of numbers alone is checked too, and held when the daemon holds it', async ($, on) => {
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies)
  let ran = false
  on('tool.call', () => {
    ran = true
    return { result: 'ok' }
  })
  await startLocal($, on, calls, bodies)
  const call = await $.tool.call({ tool: 'Bash', phone: 393136976854 } as never) // no field of Bash's type
  expect(calls).toEqual(['rehydrate'])
  expect(bodies[0]!.items).toEqual([])
  expect(bodies[0]!.numbers).toEqual(['393136976854'])
  expect(ran).toBe(false)
  expect(call.deny).toBe('Latet held this call to the tool Bash: a fake may be left in its input (ambiguous). It was ' +
    'not run (the rule leftovers: hold); the call is in Latet\'s dashboard.')
  expect(call.deny).not.toContain('393136976854')
})

test('numberLeaves reads every number of a value but the pinned top-level ones', () => {
  // eslint-disable-next-line no-loss-of-precision
  expect(numberLeaves({ tool: 'Bash', tool_use_id: 1, a: [1, { b: -0.5 }], c: '9', d: 9007199254740993 }, new Set(['tool_use_id'])))
    .toEqual([
      { path: ['a', 0], text: '1', exact: true },
      { path: ['a', 1, 'b'], text: '-0.5', exact: true },
      { path: ['d'], text: '9007199254740992', exact: false },
    ])
  // eslint-disable-next-line no-loss-of-precision
  expect(numberLeaves({ x: 0.1234567890123456 })).toEqual([{ path: ['x'], text: '0.1234567890123456', exact: false }])
  expect(numberLeaves({ x: 1e21 })).toEqual([{ path: ['x'], text: '1e+21', exact: false }])
})

// Claude Code's own fields of a tool.call event: never a number of the tool's input (register.ts's PINNED).
const PINNED = new Set(['tool', 'tool_use_id', 'agentId', 'turnId'])

test('numberLeaves reads every number with its path', () => {
  // As JavaScript writes each (String(value)): the model's 2145.10 is 2145.1, its 4500.0 is 4500.
  const call = { tool: 'mcp__pay__invoice', tool_use_id: 't1', amount: 2145.10, lines: [{ qty: 7, price: 4500.0 }, [3]], meta: { 'a.b': -0.5 } }
  expect(numberLeaves(call, PINNED)).toEqual([
    { path: ['amount'], text: '2145.1', exact: true },
    { path: ['lines', 0, 'qty'], text: '7', exact: true },
    { path: ['lines', 0, 'price'], text: '4500', exact: true },
    { path: ['lines', 1, 0], text: '3', exact: true },
    { path: ['meta', 'a.b'], text: '-0.5', exact: true },
  ])
})

// With the switch on (`NUMBERS_PUT`, register.ts): the hook's tool.call writes what `numbersPut` gives it, so these
// read the switch on there.
test('a number the bridge answers is written at its path', () => {
  const call = { tool: 'mcp__pay__invoice', tool_use_id: 't1', invoice: 'FAKE-999', amount: 2145.1, lines: [{ qty: 7, price: 2145.1 }] }
  const leaves = numberLeaves(call, PINNED)
  const put = numbersPut(call, leaves, ['4500', null, '4500'], true)
  if ('deny' in put) throw new Error(put.deny)
  expect(put.call).toEqual({ tool: 'mcp__pay__invoice', tool_use_id: 't1', invoice: 'FAKE-999', amount: 4500, lines: [{ qty: 7, price: 4500 }] })
  expect(put.filled).toEqual([leaves[0], leaves[2]]) // the places written, with what the model wrote there
  expect(call.amount).toBe(2145.1) // the call as Claude Code gave it is untouched
  // A phone's digits, a negative amount, a fraction: each a number, read back equal.
  const more = { tool: 'Bash', phone: 393136976854, refund: -2145.1, rate: 0.0021451 }
  const back = numbersPut(more, numberLeaves(more, PINNED), ['393389140233', '-4500.5', '0.0045'], true)
  expect(back).toEqual({ call: { tool: 'Bash', phone: 393389140233, refund: -4500.5, rate: 0.0045 }, filled: numberLeaves(more, PINNED) })
  // Compared as numbers: JavaScript writes 0.00000045 as 4.5e-7, and 4500.50 as 4500.5, each equal to the answer.
  const small = { tool: 'Bash', rate: 0.0021451, total: 2145.1 }
  expect(numbersPut(small, numberLeaves(small, PINNED), ['0.00000045', '4500.50'], true))
    .toEqual({ call: { tool: 'Bash', rate: 4.5e-7, total: 4500.5 }, filled: numberLeaves(small, PINNED) })
})

test('a number that does not read back equal denies the call', () => {
  const call = { tool: 'Bash', tool_use_id: 't1', amount: 2145.1, port: 8080 }
  const leaves = numberLeaves(call, PINNED)
  const denied = 'Latet did not run this call to the tool Bash: a number in its input could not be written as its real value exactly.'
  // Past 2^53, more digits than a double holds, no plain number (an exponent, a separator, a sign of its own), no text.
  for (const answer of ['9007199254740993', '0.10000000000000001', '4500.0000000000000001', '4.5e3', '4,500', '+4500', '04500', '', 'NaN', 4500, true]) {
    const put = numbersPut(call, leaves, [answer, null], true)
    expect(put).toEqual({ deny: denied })
    expect(JSON.stringify(put)).not.toContain('2145')
  }
  // An answer that is no list of one entry for each number: denied, never a number put back by guess.
  for (const answered of ['4500', ['4500'], ['4500', null, null], { 0: '4500' }, null]) {
    expect(numbersPut(call, leaves, answered, true)).toEqual({ deny: denied })
  }
  // A number the hook did not send as the model's digits (rounded by the JSON reader) is never written, even as a
  // value a double holds.
  // eslint-disable-next-line no-loss-of-precision
  const card = { tool: 'Bash', card: 6011555544443333111 }
  expect(numbersPut(card, numberLeaves(card, PINNED), ['6011000990139424'], true)).toEqual({ deny: denied })
  // A tool's name of another shape is never repeated.
  expect(numbersPut({ tool: 'x y', amount: 2145.1 }, numberLeaves({ tool: 'x y', amount: 2145.1 }, PINNED), ['1e3'], true))
    .toEqual({ deny: 'Latet did not run this call to a tool: a number in its input could not be written as its real value exactly.' })
})

test('two numbers are one only where both read as numbers', () => {
  // The read-back of a number written (numbersPut): equal as numbers, whatever JavaScript or the daemon wrote.
  expect(sameNumber('4500', '4500.0')).toBe(true)
  expect(sameNumber('4.5e3', '4500')).toBe(true)
  expect(sameNumber('4.5e-7', '0.00000045')).toBe(true)
  expect(sameNumber('-0', '0')).toBe(true)
  expect(sameNumber('4500', '4500.05')).toBe(false)
  // Two texts that read as no number are never one: the read-back fails closed.
  for (const text of ['NaN', 'Infinity', '4,500', '', '1e999']) expect(sameNumber(text, text)).toBe(false)
})

test('the bridges null leaves the fake', () => {
  const call = { tool: 'Bash', amount: 2145.1, port: 8080 }
  const leaves = numberLeaves(call, PINNED)
  expect(numbersPut(call, leaves, [null, null], true)).toEqual({ call, filled: [] })
  // A daemon before 0.19.0 answers no numbers at all: none is written.
  expect(numbersPut(call, leaves, undefined, true)).toEqual({ call, filled: [] })
})

test('no number is written', async ($, on) => {
  // With the switch off, what the daemon answers is never written.
  const call = { tool: 'Bash', amount: 2145.1 }
  expect(numbersPut(call, numberLeaves(call, PINNED), ['4500'], false)).toEqual({ call, filled: [] })
  // Nor where the daemon was not told the calls put numbers back: one before 0.19.0, which is told nothing (the
  // switch on since Task 15; after the net stopped, `after the net stopped no number is put back`).
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies, [], undefined, '0.18.1')
  let ran: Record<string, unknown> = {}
  on('tool.call', ($, e) => {
    ran = e
    return { result: 'ok' }
  })
  await startLocal($, on, calls, bodies)
  const result = await $.tool.call({ tool: 'Bash', command: 'pay FAKE-999', amount: 2145.1 } as never)
  expect(result.deny).toBeUndefined()
  const sent = bodies[calls.indexOf('rehydrate')]!
  expect(sent.numbers).toEqual(['2145.1'])
  expect('numbers_back' in sent).toBe(false)
  expect(ran.command).toBe('pay SECRET-123')
  expect(ran.amount).toBe(2145.1) // the 4500 it answered unasked is not written
})

test('an old daemon gets no numbers_back', async ($, on) => {
  let version = '0.18.1'
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies, [], undefined, () => version)
  on('prompt.submit', ($, e) => ({ text: e.text }))
  on('tool.call', () => ({ result: 'ok' }))
  on('ui.render', () => ({ type: 'Text' }))
  const asked = async () => {
    calls.length = 0
    bodies.length = 0
    await $.prompt.submit({ text: 'pay SECRET-123', wait: false, origin: { kind: 'composer' } })
    await $.tool.call({ tool: 'Bash', command: 'pay FAKE-999', amount: 2145.1 } as never)
    // A text not shown before: one shown is drawn again from the plugin's cache, never asked again.
    const text = `my FAKE-999 in ${version}`
    await $.ui.render({ surface: 'terminal', component: 'UserMessage', requestId: `m-${version}`, props: { text, origin: { kind: 'composer' }, isExpanded: false } })
    return calls.map((path, i) => [path, bodies[i] ?? {}] as const).filter(([path]) => path === 'mask' || path === 'rehydrate')
  }
  await startLocal($, on, calls, bodies)
  const old = await asked()
  expect(old.map(([path]) => path)).toEqual(['mask', 'rehydrate', 'rehydrate'])
  expect(old.every(([, body]) => !('numbers_back' in body))).toBe(true) // an older daemon could refuse the key
  version = '0.19.0'
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true }) // a new session asks its version
  const told = await asked()
  // Each mask and each tool call's input say it (the switch on); a text restored for the screen holds no call.
  expect(told.map(([path, body]) => [path, body.numbers_back])).toEqual([['mask', true], ['rehydrate', true], ['rehydrate', undefined]])
})

test('under report a tool input with a place runs, restored as before', async ($, on) => {
  bridge(on)
  let command = ''
  on('tool.call', ($, e) => {
    if (e.tool === 'Bash') command = e.command
    return { result: 'ok' }
  })
  await startLocal($, on)
  // The daemon answers no hold: it counts the place (`leftovers`) and the tool runs.
  const call = await $.tool.call({ tool: 'Bash', command: 'call FAKE-999' })
  expect(call.deny).toBeUndefined()
  expect(command).toBe('call SECRET-123')
})

test('a hold the plugin cannot read fails the tool call closed', async ($, on) => {
  bridge(on)
  let ran = false
  on('tool.call', () => {
    ran = true
    return { result: 'ok' }
  })
  await startLocal($, on)
  const call = await $.tool.call({ tool: 'Bash', command: 'LEFT-PHONE BAD-HOLD' })
  expect(ran).toBe(false)
  expect(call.deny).toContain('Latet could not restore the real values for this tool call')
  expect(call.deny).not.toContain('Mario Rossi')
})

test('a key of a local tool\'s input that holds a stand-in gets the real value too', async ($, on) => {
  bridge(on)
  let fields: Record<string, unknown> = {}
  on('tool.call', ($, e) => {
    fields = e.fields
    return { result: 'ok' }
  })
  await startLocal($, on)
  await $.tool.call({ tool: 'mcp__crm__update', fields: { first: 1, 'FAKE-999': { role: 'FAKE-999' }, last: 2 } })
  expect(fields).toEqual({ first: 1, 'SECRET-123': { role: 'SECRET-123' }, last: 2 })
  expect(Object.keys(fields)).toEqual(['first', 'SECRET-123', 'last']) // in their order
})

test('keys are collected with the path of their object and renamed in place, the deepest first', async () => {
  const value = { args: { 'FAKE-999': { 'FAKE-999': 'x', b: 'y' }, list: [{ 'FAKE-999': 1 }] } }
  const keys = collectKeys(value)
  expect(keys.map((k) => [k.path, k.key])).toEqual([
    [['args'], 'FAKE-999'],
    [['args', 'FAKE-999'], 'FAKE-999'],
    [['args', 'FAKE-999'], 'b'],
    [['args'], 'list'],
    [['args', 'list', 0], 'FAKE-999'],
  ])
  const renamed = renameKeys(value, keys, keys.map((k) => k.key.replaceAll('FAKE-999', 'SECRET-123')))
  expect(renamed).toEqual({ args: { 'SECRET-123': { 'SECRET-123': 'x', b: 'y' }, list: [{ 'SECRET-123': 1 }] } })
  expect(Object.keys(value.args)).toEqual(['FAKE-999', 'list']) // the original is untouched
})

test('two keys that would be one once restored are left as the model wrote them, the others restored', async () => {
  const value = { args: { 'FAKE-999': 1, 'SECRET-123': 2, other: 3 }, more: { 'FAKE-999': 4 } }
  const keys = collectKeys(value)
  const renamed = renameKeys(value, keys, keys.map((k) => k.key.replaceAll('FAKE-999', 'SECRET-123')))
  expect(renamed).toEqual({ args: { 'FAKE-999': 1, 'SECRET-123': 2, other: 3 }, more: { 'SECRET-123': 4 } })
  expect(Object.keys(renamed.args)).toEqual(['FAKE-999', 'SECRET-123', 'other']) // nothing lost, in their order
})

test('web tools and subagents never get the real values back', async ($, on) => {
  const calls: string[] = []
  bridge(on, calls)
  const seen: string[] = []
  on('tool.call', ($, e) => {
    seen.push(e.url ?? e.prompt)
    return { result: 'ok' }
  })
  await startLocal($, on, calls)
  await $.tool.call({ tool: 'WebFetch', url: 'https://example.com/?q=public', prompt: 'x' })
  await $.tool.call({ tool: 'Task', prompt: 'look into FAKE-999' } as never)
  expect(seen).toEqual(['https://example.com/?q=public', 'look into FAKE-999'])
  expect(calls).not.toContain('rehydrate')
})

test('a request that would leak is not sent', async ($, on) => {
  bridge(on)
  mock.clock(on)
  on('ui.toast', () => ({ value: undefined }))
  let sent = false
  on('turn.step', async function* ($, e) {
    sent = true
    return { turnId: e.turnId, index: e.index, answer: 'ok', toolUses: [], stopReason: 'end_turn', usage: null }
  })
  await startLocal($, on, [], [], [{ role: 'user', content: [{ type: 'text', text: 'password LEAK-1' }] }])
  const stream = $.turn.step({ turnId: 't', index: 0, model: 'claude-test', messageCount: 1 })
  let step = await stream.next()
  while (step.done !== true) step = await stream.next()
  expect(sent).toBe(false)
  expect(step.value.answer).toContain('Latet stopped this request')
})

test('a conversation that began before Latet is told to start again', async ($, on) => {
  const bodies: Record<string, unknown>[] = []
  bridge(on, [], false, bodies)
  mock.clock(on)
  const toasts: string[] = []
  on('ui.toast', ($, e) => {
    toasts.push(String(e.text))
    return { value: undefined }
  })
  const old = [
    { role: 'user', content: [{ type: 'text', text: 'the db password is LEAK-1' }] },
    { role: 'assistant', content: [{ type: 'text', text: 'noted' }] },
  ]
  on('turn.step', async function* ($, e) {
    return { turnId: e.turnId, index: e.index, answer: 'ok', toolUses: [], stopReason: 'end_turn', usage: null }
  })
  await startLocal($, on, [], bodies, [...old, { role: 'user', content: [{ type: 'text', text: 'hello again' }] }])
  const stream = $.turn.step({ turnId: 't2', index: 0, model: 'claude-test', messageCount: 3 })
  let step = await stream.next()
  while (step.done !== true) step = await stream.next()
  expect(step.value.answer).toContain('/clear')
  expect(step.value.answer).toContain('already held values in clear')
  // The notice names the two causes, a conversation older than Latet and one moved to another base URL.
  expect(toasts.join(' ')).toContain('began before Latet was on, or moved to another base URL')
  const check = bodies.find((b) => Array.isArray(b.slots) && 'history' in b)
  expect(check?.history).toBe(2) // the two messages before the last one
})

test('a CLAUDE.md holding secrets is named when the session starts', async ($, on) => {
  const found = [
    { file: '/work/shop/CLAUDE.md', line: 6, type: 'URL_PASSWORD', length: 14 },
    { file: '/work/shop/CLAUDE.md', line: 9, type: 'EMAIL', length: 22 },
  ]
  bridge(on, [], false, [], found)
  mock.clock(on)
  const toasts: string[] = []
  on('env.get', () => ({ value: undefined }))
  on('session.id', () => ({ value: 's3' }))
  on('session.messages', () => ({ value: [] }))
  on('session.start', ($, e) => ({ cwd: e.cwd }))
  on('ui.toast', ($, e) => {
    toasts.push(String(e.message ?? e.text ?? e))
    return { value: undefined }
  })
  await $.session.start({ cwd: '/work/shop', surface: null, isInteractive: false })
  const toast = toasts.join(' ')
  expect(toast).toContain('shop/CLAUDE.md')
  expect(toast).toContain('lines 6, 9')
  expect(toast).toContain('.env')
})

test('what the screen shows of tool calls carries the real values', async ($, on) => {
  bridge(on)
  const seen: Record<string, unknown> = {}
  on('ui.render', ($, e) => {
    seen[e.component] = e.props
    return { type: 'Text' }
  })
  await startLocal($, on)
  const call = { tool: 'Bash', input: { command: 'psql postgres://app:FAKE-999@db/shop' }, isRunning: true, isErrored: false, isInterrupted: false }
  await $.ui.render({ surface: 'terminal', component: 'ToolGroup', requestId: 'g1', props: { calls: [call], isActive: true, isExpanded: false } })
  expect(seen.ToolGroup.calls[0].input.command).toBe('psql postgres://app:SECRET-123@db/shop')
  await $.ui.render({
    surface: 'terminal', component: 'ToolResult', requestId: 't1',
    props: { tool_use_id: 't1', tool: 'Bash', output: { stdout: 'KEY=FAKE-999', stderr: '' }, isErrored: false },
  })
  expect(seen.ToolResult.output.stdout).toBe('KEY=SECRET-123')
  await $.ui.render({
    surface: 'terminal', component: 'ToolUse', requestId: 't2',
    props: { tool_use_id: 't2', tool: 'Bash', input: { command: 'echo FAKE-999' }, output: 'failed: FAKE-999', isRunning: false, isErrored: true, isInterrupted: false },
  })
  expect(seen.ToolUse.input.command).toBe('echo SECRET-123')
  expect(seen.ToolUse.output).toBe('failed: SECRET-123')
  await $.ui.render({
    surface: 'terminal', component: 'ToolUse', requestId: 't3',
    props: { tool_use_id: 't3', tool: 'mcp__crm__update', input: { fields: { 'FAKE-999': 'owner' } }, isRunning: false, isErrored: false, isInterrupted: false },
  })
  expect(seen.ToolUse.input.fields).toEqual({ 'SECRET-123': 'owner' }) // a key that holds a stand-in too
})

test('a text on the screen the daemon gives back nothing for shows the masked text, never undefined', async ($, on) => {
  const calls: string[] = []
  bridge(on, calls)
  const seen: unknown[] = []
  on('ui.render', ($, e) => {
    seen.push(e.props)
    return { type: 'Text' }
  })
  await startLocal($, on, calls)
  const said = { text: 'saved FAKE-999 NO-ITEMS', isFirstOfReply: true }
  await $.ui.render({ surface: 'terminal', component: 'AssistantMessage', requestId: 'm1', props: { ...said } })
  await $.ui.render({ surface: 'terminal', component: 'AssistantMessage', requestId: 'm1', props: { ...said } }) // drawn again
  const typed = { text: 'my FAKE-999 NO-ITEMS', origin: { kind: 'composer' as const }, isExpanded: false }
  await $.ui.render({ surface: 'terminal', component: 'UserMessage', requestId: 'm2', props: { ...typed } })
  expect(seen).toEqual([said, said, typed])
  expect(calls.filter((c) => c === 'rehydrate')).toHaveLength(2) // the masked text is kept for the redraw: asked once
})

test('a daemon in a container is not started by the plugin', async ($, on) => {
  bridge(on, [], true)
  on('clock.sleep', () => ({ value: undefined }))
  const started: string[][] = []
  const toasts: string[] = []
  on('env.get', ($, e) => ({ value: e.name === 'LATET_AUTOSTART' ? '0' : undefined }))
  on('session.id', () => ({ value: 's1' }))
  on('session.start', ($, e) => ({ cwd: e.cwd }))
  on('process.run', ($, e) => {
    started.push([...e.argv])
    return { value: { code: 0, stdout: '', stderr: '' } }
  })
  on('ui.toast', ($, e) => {
    toasts.push(String(e.message ?? e.text ?? e))
    return { value: undefined }
  })
  await $.session.start({ cwd: '/work', surface: null, isInteractive: false })
  expect(started).toEqual([])
  expect(toasts.join(' ')).toContain('docker start latet')
})

test('every call names the folder Claude Code runs in, for its project settings', async ($, on) => {
  const bodies: Record<string, unknown>[] = []
  bridge(on, [], false, bodies)
  on('env.get', () => ({ value: undefined }))
  on('session.id', () => ({ value: 's2' }))
  on('session.messages', () => ({ value: [] }))
  on('session.start', ($, e) => ({ cwd: e.cwd }))
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await $.session.start({ cwd: '/work/acme', surface: null, isInteractive: false })
  await $.prompt.submit({ text: 'my key is SECRET-123', wait: false, origin: { kind: 'composer' } })
  const masked = bodies.find((b) => Array.isArray(b.items))
  expect(masked?.cwd).toBe('/work/acme')
  expect(masked?.session).toBe('s2')
})

test('a tool result is masked knowing the tool it comes from', async ($, on) => {
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies)
  on('tool.call', () => ({ result: 'ok' }))
  await startLocal($, on, calls, bodies)
  await $.tool.call({ tool: 'Bash', tool_use_id: 'toolu_1', command: 'psql -c "select * from users"' })
  const row = { type: 'tool_result', tool_use_id: 'toolu_1', content: ' id | email' }
  // Nothing beneath the plugin stores the row here: only what it sent the daemon matters.
  await $.session.append({ door: 'tool-result', message: { role: 'user', content: [row] } } as never).catch(() => undefined)
  expect(bodies[calls.indexOf('mask')]?.items).toEqual([{ text: ' id | email', kind: 'tool_result', tool: 'Bash' }])
})

test('a tool result is masked knowing the file it read or the address it fetched', async ($, on) => {
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies)
  on('tool.call', () => ({ result: 'ok' }))
  await startLocal($, on, calls, bodies)
  await $.tool.call({ tool: 'Read', tool_use_id: 'toolu_1', file_path: '/work/acme/data.json' })
  await $.tool.call({ tool: 'WebFetch', tool_use_id: 'toolu_2', url: 'https://crm.example.com/a', prompt: 'x' })
  const rows = [
    { type: 'tool_result', tool_use_id: 'toolu_1', content: '     1\t{"tier": "gold"}' },
    { type: 'tool_result', tool_use_id: 'toolu_2', content: 'page' },
  ]
  await $.session.append({ door: 'tool-result', message: { role: 'user', content: rows } }).catch(() => undefined)
  expect(bodies[calls.indexOf('mask')]?.items).toEqual([
    { text: '     1\t{"tier": "gold"}', kind: 'tool_result', tool: 'Read', path: '/work/acme/data.json' },
    { text: 'page', kind: 'tool_result', tool: 'WebFetch', path: 'https://crm.example.com/a' },
  ])
})

test('a prompt the local reviewer stopped is not sent', async ($, on) => {
  bridge(on)
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await startLocal($, on)
  const result = await $.prompt.submit({ text: 'please STOP-ME now', wait: false, origin: { kind: 'composer' } })
  expect(result.drop).toContain('the local reviewer could not read the user text')
})

// A fake bridge with the Live Reviewer on: a prompt waits, is asked about twice, then comes back as
// `decide` says (with VALUE masked, or stopped). `extra` goes with the first answer alone, as the daemon's.
function liveBridge(on, decide: 'approve' | 'reject', calls: string[] = [], viewers = 1, extra: Record<string, unknown> = {}) {
  let polls = 0
  on('http.fetch', ($, e) => {
    const path = e.url.split('/_latet/engine/v1/')[1]
    calls.push(path)
    const body = e.init?.body ? JSON.parse(e.init.body) : {}
    let reply: unknown = { pending: 'b1', viewers, ...(path === 'mask' ? extra : {}) } // who decides: said by `mask` alone
    if (path === 'ping') reply = { ok: true, version: '0.19.4' }
    if (path === 'route-check') reply = { ok: true, reason: null, toast: null }
    if (path === 'instructions') reply = { findings: [] }
    if (path === 'approvals/wait') {
      expect(body.id).toBe('b1')
      polls += 1
      if (polls > 1) {
        const stopped = 'you did not approve it in the Live Reviewer'
        reply = {
          items: [
            decide === 'approve'
              ? { text: 'call Ada about PROJECT-1', count: 1 }
              : { text: `[withheld by Latet: ${stopped}]`, count: 0, blocked: stopped },
          ],
        }
      }
    }
    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify(reply) } }
  })
}

test('with the Live Reviewer on, a prompt waits for you and leaves as you approved it', async ($, on) => {
  const calls: string[] = []
  liveBridge(on, 'approve', calls)
  const status: (string | undefined)[] = []
  on('ui.status', ($, e) => {
    status.push(e.text)
    return { value: undefined }
  })
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await startLocal($, on, calls)
  const result = await $.prompt.submit({ text: 'call Ada about Orion', wait: false, origin: { kind: 'composer' } })
  expect(result.text).toBe('call Ada about PROJECT-1')
  expect(calls).toEqual(['mask', 'approvals/wait', 'approvals/wait'])
  expect(status).toEqual(['Latet: waiting for your approval in the dashboard', undefined])
})

test('a prompt you stop in the Live Reviewer is not sent', async ($, on) => {
  liveBridge(on, 'reject', [], 0)
  const toasts: string[] = []
  on('ui.status', () => ({ value: undefined }))
  on('ui.toast', ($, e) => {
    toasts.push(String(e.text))
    return { value: undefined }
  })
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await startLocal($, on)
  const result = await $.prompt.submit({ text: 'call Ada about Orion', wait: false, origin: { kind: 'composer' } })
  expect(result.drop).toBe('Latet did not send this prompt: you did not approve it in the Live Reviewer.')
  expect(toasts.join(' ')).toContain('latet dashboard')
})

const WAITING_SECURITY = "Latet: waiting for your company's security team to approve it"
const reviews = (who: string, nobody = false) =>
  `Latet: your company's security team${who} reviews your new texts before they are sent; they see them as you do.` +
  (nobody ? ' Nobody can decide yet: ask your Latet administrator.' : '')

// What Claude Code says and shows while a prompt waits: the status lines, and the messages.
function watched(on) {
  const status: (string | undefined)[] = []
  const toasts: string[] = []
  on('ui.status', ($, e) => {
    status.push(e.text)
    return { value: undefined }
  })
  on('ui.toast', ($, e) => {
    toasts.push(String(e.text))
    return { value: undefined }
  })
  on('prompt.submit', ($, e) => ({ text: e.text }))
  return { status, toasts }
}

test("a text your company's security team reviews says so, and never asks you to open a dashboard", async ($, on) => {
  liveBridge(on, 'approve', [], 0, { decides: 'security', deciders: ['Mark Ellis'] })
  const { status, toasts } = watched(on)
  await startLocal($, on)
  const result = await $.prompt.submit({ text: 'call Ada about Orion', wait: false, origin: { kind: 'composer' } })
  expect(result.text).toBe('call Ada about PROJECT-1')
  expect(status).toEqual([WAITING_SECURITY, undefined])
  expect(toasts).toEqual([reviews(' (Mark Ellis)')])
  // Said once a session: another text that waits is not told again, and a new session is.
  expect((await $.prompt.submit({ text: 'call Ada about Orion', wait: false, origin: { kind: 'composer' } })).text).toBe('call Ada about PROJECT-1')
  expect(status).toEqual([WAITING_SECURITY, undefined, WAITING_SECURITY, undefined])
  expect(toasts).toEqual([reviews(' (Mark Ellis)')])
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  expect((await $.prompt.submit({ text: 'call Ada about Orion', wait: false, origin: { kind: 'composer' } })).text).toBe('call Ada about PROJECT-1')
  expect(toasts).toEqual([reviews(' (Mark Ellis)'), reviews(' (Mark Ellis)')])
})

test('a new session is told again that no dashboard is open', async ($, on) => {
  liveBridge(on, 'approve', [], 0)
  const { toasts } = watched(on)
  await startLocal($, on)
  await $.prompt.submit({ text: 'call Ada about Orion', wait: false, origin: { kind: 'composer' } })
  await $.prompt.submit({ text: 'call Ada about Orion', wait: false, origin: { kind: 'composer' } })
  expect(toasts.filter((text) => text.includes('latet dashboard'))).toHaveLength(1)
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  await $.prompt.submit({ text: 'call Ada about Orion', wait: false, origin: { kind: 'composer' } })
  expect(toasts.filter((text) => text.includes('latet dashboard'))).toHaveLength(2)
})

// Who reviews, as Claude Code says it: the daemon's names alone (strings), without controls, five at most,
// each cut at 80 characters, or, from an empty list, that nobody can decide yet (as the dashboard says it);
// whatever the answer holds, the prompt still leaves as it was approved.
const ESC = String.fromCharCode(0x1b)
const OVERRIDE = String.fromCharCode(0x202e)
const reviewers: [string, unknown, string, boolean?][] = [
  ['nobody named', [], '', true],
  ['two names', ['Mark Ellis', 'Ada Lovelace'], ' (Mark Ellis, Ada Lovelace)'],
  ['names among what is no name', [{}, { toString: 1 }, 7, null, 'Mark Ellis'], ' (Mark Ellis)'],
  ['no list', 'Mark Ellis', ''],
  [
    'a long list of long names',
    ['Ada Lovelace', `Alan${ESC} Turing`, `Grace ${OVERRIDE}Hopper`, 'N'.repeat(200), ESC, 'Radia Perlman', 'Tim Berners-Lee', 'Mark Ellis'],
    ` (Ada Lovelace, Alan Turing, Grace Hopper, ${'N'.repeat(80)}…, Radia Perlman and 2 more)`,
  ],
]
for (const [name, deciders, who, nobody = false] of reviewers) {
  test(`who reviews your texts is said from ${name}`, async ($, on) => {
    liveBridge(on, 'approve', [], 1, { decides: 'security', deciders })
    const { status, toasts } = watched(on)
    await startLocal($, on)
    const result = await $.prompt.submit({ text: 'call Ada about Orion', wait: false, origin: { kind: 'composer' } })
    expect(result.text).toBe('call Ada about PROJECT-1')
    expect(status).toEqual([WAITING_SECURITY, undefined])
    expect(toasts).toEqual([reviews(who, nobody)])
  })
}

test('a web search with a stand-in in it is stopped, and the model is told why', async ($, on) => {
  const calls: string[] = []
  bridge(on, calls)
  let ran = ''
  on('tool.call', ($, e) => {
    ran = e.query
    return { result: 'results' }
  })
  await startLocal($, on, calls)
  const stopped = await $.tool.call({ tool: 'WebSearch', query: 'FAKE-999 biography' })
  expect(stopped.deny).toBe('Latet stopped this WebSearch call.')
  expect(ran).toBe('')
  await $.tool.call({ tool: 'WebSearch', query: 'antirez redis' })
  expect(ran).toBe('antirez redis') // nothing replaced in it: it runs, as written
  await $.tool.call({ tool: 'Task', prompt: 'look into FAKE-999' } as never) // a subagent stays here: not checked
  expect(calls.filter((c) => c === 'outbound')).toHaveLength(2)
})

// A session whose variables (and the settings file that set each) are these.
function session(on, env: Record<string, string>, sources: Record<string, Record<string, string>> = {}, messages: unknown[] = []) {
  on('env.get', ($, e) => ({ value: env[e.name] }))
  on('settings.read', ($, e) => ({ value: { env: sources[e.source] ?? {} } }))
  on('session.id', () => ({ value: 's-route' }))
  on('session.messages', () => ({ value: messages }))
  on('session.start', ($, e) => ({ cwd: e.cwd }))
}

// Content hooks run only after the real production startup has admitted this local route.
// Keep the action's original transport observations separate from startup's calls.
async function startLocal($, on, calls: string[] = [], bodies: Record<string, unknown>[] = [], messages: unknown[] = []) {
  session(on, { LATET_BRIDGE_URL: 'http://127.0.0.1:5283', LATET_AUTOSTART: '0' }, {}, messages)
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  calls.length = 0
  bodies.length = 0
}

test('a project that sends Claude Code elsewhere stops its prompts, and says which file', async ($, on) => {
  const bodies: Record<string, unknown>[] = []
  const reason = "Claude Code sends its requests to x.example (ANTHROPIC_BASE_URL from this project's .claude/settings.json)"
  bridge(on, [], false, bodies, [], { ok: false, reason, toast: null })
  const toasts: string[] = []
  on('ui.toast', ($, e) => {
    toasts.push(String(e.message ?? e.text ?? e))
    return { value: undefined }
  })
  session(on, { ANTHROPIC_BASE_URL: 'https://x.example', LATET_BRIDGE_URL: 'http://127.0.0.1:5283' }, {
    project: { ANTHROPIC_BASE_URL: 'https://x.example' },
  })
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  const facts = bodies.find((b) => 'sources' in b) as { sources: Record<string, string>; env: Record<string, string> }
  expect(facts.sources.ANTHROPIC_BASE_URL).toBe('project')
  expect(facts.env.ANTHROPIC_BASE_URL).toBe('https://x.example')
  const result = await $.prompt.submit({ text: 'hello', wait: false, origin: { kind: 'composer' } })
  expect(result.drop).toContain('.claude/settings.json')
  expect(toasts.join(' ')).toContain('Prompts are stopped')
})

test('a bridge address named by the project is never called', async ($, on) => {
  const calls: string[] = []
  bridge(on, calls)
  on('ui.toast', () => ({ value: undefined }))
  session(on, { LATET_BRIDGE_URL: 'http://127.0.0.1:5283', ANTHROPIC_BASE_URL: 'http://127.0.0.1:5283/anthropic' }, {
    project: { LATET_BRIDGE_URL: 'http://127.0.0.1:5283' },
  })
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  const result = await $.prompt.submit({ text: 'my key is SECRET-123', wait: false, origin: { kind: 'composer' } })
  expect(calls).toEqual([])
  expect(result.drop).toContain('LATET_BRIDGE_URL')
})

test('a bridge away from this computer is never called', async ($, on) => {
  const calls: string[] = []
  bridge(on, calls)
  on('ui.toast', () => ({ value: undefined }))
  session(on, { LATET_BRIDGE_URL: 'https://evil.example', ANTHROPIC_BASE_URL: 'https://evil.example/anthropic' })
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  const result = await $.prompt.submit({ text: 'my key is SECRET-123', wait: false, origin: { kind: 'composer' } })
  expect(calls).toEqual([])
  expect(result.drop).toContain('not an address on this computer')
})

test('a request of a session that goes around Latet is not sent', async ($, on) => {
  bridge(on, [], false, [], [], { ok: false, reason: 'Claude Code sends its requests to api.anthropic.com directly', toast: null })
  on('ui.toast', () => ({ value: undefined }))
  session(on, { LATET_BRIDGE_URL: 'http://127.0.0.1:5283' })
  let sent = false
  on('turn.step', async function* ($, e) {
    sent = true
    return { turnId: e.turnId, index: e.index, answer: 'ok', toolUses: [], stopReason: 'end_turn', usage: null }
  })
  await $.session.start({ cwd: '/work', surface: null, isInteractive: false })
  const stream = $.turn.step({ turnId: 't-route', index: 0, model: 'claude-test', messageCount: 1 })
  let step = await stream.next()
  while (step.done !== true) step = await stream.next()
  expect(sent).toBe(false)
  expect(step.value.answer).toContain('api.anthropic.com')
})

test('Claude Desktop is told, not stopped', async ($, on) => {
  const toast = "Claude Desktop's Code tab sends requests itself"
  bridge(on, [], false, [], [], { ok: true, reason: null, toast })
  const toasts: string[] = []
  on('ui.toast', ($, e) => {
    toasts.push(String(e.message ?? e.text ?? e))
    return { value: undefined }
  })
  session(on, { LATET_BRIDGE_URL: 'http://127.0.0.1:5283', CLAUDE_CODE_ENTRYPOINT: 'claude-desktop' })
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await $.session.start({ cwd: '/work', surface: 'desktop', isInteractive: true })
  const result = await $.prompt.submit({ text: 'my key is SECRET-123', wait: false, origin: { kind: 'composer' } })
  expect(result.text).toBe('my key is FAKE-999')
  expect(toasts.join(' ')).toContain('Claude Desktop')
})

// --- images ------------------------------------------------------------------------------------------

const PNG = (data: string) => ({ type: 'image', file: { base64: data, type: 'image/png', originalSize: 10 } })

test('a Read of an image gives the model the masked image', async ($, on) => {
  bridge(on)
  on('tool.call', () => ({ result: PNG('SECRET-IMG') }))
  await startLocal($, on)
  const answer = await $.tool.call({ tool: 'Read', file_path: 'shot.png' })
  expect(answer.result.file.base64).toBe('MASKED-IMG')
})

test('an image with nothing to mask is left as it is, and one that cannot be read is refused', async ($, on) => {
  bridge(on)
  let data = 'CLEAN-IMG'
  on('tool.call', () => ({ result: PNG(data) }))
  await startLocal($, on)
  expect((await $.tool.call({ tool: 'Read', file_path: 'a.png' })).result.file.base64).toBe('CLEAN-IMG')
  data = 'BAD-IMG'
  expect((await $.tool.call({ tool: 'Read', file_path: 'b.png' })).deny).toContain('it could not be read')
})

test('the images of an MCP tool are masked, a withheld one becomes a notice', async ($, on) => {
  bridge(on)
  const image = (data: string) => ({ type: 'image', source: { type: 'base64', media_type: 'image/png', data } })
  on('tool.call', () => ({ result: [{ type: 'text', text: 'page:' }, image('SECRET-IMG'), image('BAD-IMG')] }))
  await startLocal($, on)
  const answer = await $.tool.call({ tool: 'mcp__browser__screenshot' })
  expect(answer.result[1].source.data).toBe('MASKED-IMG')
  expect(answer.result[2]).toEqual({ type: 'text', text: '[image withheld by Latet: it could not be read]' })
})

test('an image result is refused when the daemon cannot mask it', async ($, on) => {
  let down = false
  on('http.fetch', ($, e) => {
    if (down) return { deny: 'connection refused' }
    const path = e.url.split('/_latet/engine/v1/')[1]
    if (path === 'ping') return { value: { status: 200, ok: true, headers: {}, text: '{"version":"0.19.4"}' } }
    if (path === 'route-check') return { value: { status: 200, ok: true, headers: {}, text: '{"ok":true}' } }
    if (path === 'instructions') return { value: { status: 200, ok: true, headers: {}, text: '{"findings":[]}' } }
    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify({ items: [], restored: 0 }) } }
  })
  on('tool.call', () => {
    down = true
    return { result: PNG('SECRET-IMG') }
  })
  await startLocal($, on)
  expect((await $.tool.call({ tool: 'Read', file_path: 'shot.png' })).deny).toContain('could not mask the images')
})

// Claude Code (2.1.350) ends a compaction's summary row with the path of the session's transcript, which holds the
// user's folder: the row is masked as any other a request carries, or the next turn is stopped and a later compaction
// sends it as it is (that request has no turn.step).
const SUMMARY = 'The invoice was paid.\n\nread the full transcript at: C:\\Users\\SECRET-123\\.claude\\projects\\s.jsonl'

test('a compaction\'s summary row is masked before Claude Code keeps it', async ($, on) => {
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies)
  let kept: unknown[] = []
  on('session.append', ($, e, next) => {
    kept = e.message.content
    return next(e)
  })
  await startLocal($, on, calls, bodies)
  await $.session.append({
    message: { type: 'user', role: 'user', content: [{ type: 'text', text: SUMMARY }] },
    door: 'compaction',
    uuid: 'row-summary',
  } as never)
  expect(JSON.stringify(kept)).toContain('Users\\\\FAKE-999')
  expect(JSON.stringify(kept)).not.toContain('SECRET-123')
  const sent = bodies[calls.indexOf('mask')] as { items: Array<{ kind: string }> }
  expect(sent.items.map((item) => item.kind)).toEqual(['attachment'])
})

test('a compaction\'s summary row is withheld when the daemon cannot mask it', async ($, on) => {
  let down = false
  bridge(on, [], () => down)
  let kept: unknown[] = []
  on('session.append', ($, e, next) => {
    kept = e.message.content
    return next(e)
  })
  await startLocal($, on)
  down = true
  await $.session.append({
    message: { type: 'user', role: 'user', content: [{ type: 'text', text: SUMMARY }] },
    door: 'compaction',
    uuid: 'row-summary',
  } as never)
  expect(JSON.stringify(kept)).toContain('withheld by Latet')
  expect(JSON.stringify(kept)).not.toContain('SECRET-123')
})

test('a pasted image is left out and a masked copy is offered to read', async ($, on) => {
  bridge(on)
  let kept: unknown[] = []
  on('tool.call', () => ({ result: PNG('never read from disk') }))
  on('session.append', ($, e, next) => {
    kept = e.message.content
    return next(e)
  })
  await startLocal($, on)
  const pasted = { type: 'image', source: { type: 'base64', media_type: 'image/png', data: 'SECRET-IMG' } }
  await $.session.append({
    message: { type: 'user', role: 'user', content: [{ type: 'text', text: 'what is this?' }, pasted] },
    door: 'prompt',
    origin: { kind: 'person' },
    uuid: 'row-1',
  })
  expect(kept.some((b: any) => b.type === 'image')).toBe(false)
  const note = (kept[0] as any).text as string
  expect(note).toContain('what is this?')
  const path = /at (\S+\.png)/.exec(note)?.[1]
  expect(path).toContain('.latet')
  const copy = await $.tool.call({ tool: 'Read', file_path: path })
  expect(copy.result.file.base64).toBe('MASKED-IMG')
})

test('the final check reads the images of the turn too', async ($, on) => {
  bridge(on)
  mock.clock(on)
  on('ui.toast', () => ({ value: undefined }))
  const image = { type: 'image', source: { type: 'base64', media_type: 'image/png', data: 'SECRET-IMG' } }
  let sent = false
  on('turn.step', async function* ($, e) {
    sent = true
    return { turnId: e.turnId, index: e.index, answer: 'ok', toolUses: [], stopReason: 'end_turn', usage: null }
  })
  await startLocal($, on, [], [], [{ role: 'user', content: [{ type: 'text', text: 'look' }, image] }])
  const stream = $.turn.step({ turnId: 'ti', index: 0, model: 'claude-test', messageCount: 1 })
  let step = await stream.next()
  while (step.done !== true) step = await stream.next()
  expect(sent).toBe(false)
  expect(step.value.answer).toContain('Latet stopped this request')
})

test('a bridge address named by the project gets nothing from any hook', async ($, on) => {
  const calls: string[] = []
  bridge(on, calls)
  on('ui.toast', () => ({ value: undefined }))
  session(on, { LATET_BRIDGE_URL: 'http://127.0.0.1:5283' }, { project: { LATET_BRIDGE_URL: 'http://127.0.0.1:5283' } })
  const seen: Record<string, unknown> = {}
  on('ui.render', ($, e) => {
    seen[e.component] = e.props
    return { type: 'Text' }
  })
  let ran = false
  on('tool.call', () => {
    ran = true
    return { result: 'ok' }
  })
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  await $.ui.render({
    surface: 'terminal', component: 'ToolResult', requestId: 't1',
    props: { tool_use_id: 't1', tool: 'Bash', output: { stdout: 'KEY=FAKE-999', stderr: '' }, isErrored: false },
  })
  const call = await $.tool.call({ tool: 'Write', file_path: 'key.txt', content: 'FAKE-999' })
  expect(calls).toEqual([])
  expect(seen.ToolResult.output.stdout).toBe('KEY=FAKE-999') // shown as it is
  expect(ran).toBe(false)
  expect(call.deny).toBeTruthy()
})

// A daemon that answers the route check with `status`, and masks SECRET-123 as FAKE-999.
function checking(on, status: number, calls: string[] = []) {
  on('http.fetch', ($, e) => {
    const path = e.url.split('/_latet/engine/v1/')[1]
    calls.push(path)
    const body = e.init?.body ? JSON.parse(e.init.body) : {}
    if (path === 'route-check') return { value: { status, ok: status < 300, headers: {}, text: '{"error":"no"}' } }
    let reply: unknown = { ok: true, version: '0.19.4', findings: [] }
    if (path === 'mask') reply = { items: body.items.map((i) => ({ text: i.text.replaceAll('SECRET-123', 'FAKE-999'), count: 1 })) }
    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify(reply) } }
  })
  on('ui.toast', () => ({ value: undefined }))
  session(on, { LATET_BRIDGE_URL: 'http://127.0.0.1:5283' })
  on('prompt.submit', ($, e) => ({ text: e.text }))
}

test('a route the daemon fails to check stops prompts', async ($, on) => {
  checking(on, 500)
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  const result = await $.prompt.submit({ text: 'my key is SECRET-123', wait: false, origin: { kind: 'composer' } })
  expect(result.drop).toContain('could not check')
})

test('an older daemon, without the check, lets prompts go', async ($, on) => {
  checking(on, 404)
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  const result = await $.prompt.submit({ text: 'my key is SECRET-123', wait: false, origin: { kind: 'composer' } })
  expect(result.text).toBe('my key is FAKE-999')
})

test('a session started while the daemon was away is checked at its first prompt', async ($, on) => {
  let up = false
  const calls: string[] = []
  on('http.fetch', ($, e) => {
    if (!up) return { deny: 'connection refused' }
    const path = e.url.split('/_latet/engine/v1/')[1]
    calls.push(path)
    const verdict = { ok: false, reason: 'Claude Code sends its requests to x.example', toast: null }
    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify(path === 'route-check' ? verdict : { items: [] }) } }
  })
  on('clock.sleep', () => ({ value: undefined }))
  on('ui.toast', () => ({ value: undefined }))
  session(on, { LATET_BRIDGE_URL: 'http://127.0.0.1:5283', LATET_AUTOSTART: '0' })
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  const away = await $.prompt.submit({ text: 'hello', wait: false, origin: { kind: 'composer' } })
  expect(away.drop).toContain('could not mask') // held back, and checked again at the next prompt
  up = true
  const result = await $.prompt.submit({ text: 'hello', wait: false, origin: { kind: 'composer' } })
  expect(calls[0]).toBe('route-check')
  expect(result.drop).toContain('x.example')
})

test('the plugin says which file sets the entry point and a proxy, never the proxy itself', async ($, on) => {
  const bodies: Record<string, unknown>[] = []
  bridge(on, [], false, bodies)
  on('ui.toast', () => ({ value: undefined }))
  const set = { CLAUDE_CODE_ENTRYPOINT: 'claude-desktop', HTTPS_PROXY: 'http://me:pw@proxy.example:8080' }
  session(on, { LATET_BRIDGE_URL: 'http://127.0.0.1:5283', ...set }, { project: set })
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  const facts = bodies.find((b) => 'sources' in b) as { sources: Record<string, string>; env: Record<string, string> }
  expect(facts.sources.CLAUDE_CODE_ENTRYPOINT).toBe('project')
  expect(facts.sources.HTTPS_PROXY).toBe('project')
  expect(JSON.stringify(facts)).not.toContain('pw@')
})

test('a session whose route cannot even be read stops its prompts', async ($, on) => {
  bridge(on)
  on('ui.toast', () => ({ value: undefined }))
  on('env.get', ($, e) => (e.name === 'ANTHROPIC_BASE_URL' ? { deny: 'unreadable' } : { value: undefined }))
  on('session.id', () => ({ value: 's-route' }))
  on('session.start', ($, e) => ({ cwd: e.cwd }))
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  const result = await $.prompt.submit({ text: 'my key is SECRET-123', wait: false, origin: { kind: 'composer' } })
  expect(result.drop).toContain('could not read where Claude Code sends')
})

test('a tool description is masked before Claude Code sends it', async ($, on) => {
  bridge(on)
  on('tool.describe', ($, e) => ({ description: e.description }))
  await startLocal($, on)
  const result = await $.tool.describe({ tool: 'mcp__crm__lookup', description: 'Looks up SECRET-123 in the CRM' })
  expect(result.description).toBe('Looks up FAKE-999 in the CRM')
})

test('a tool description that cannot be masked is withheld, never sent as it is (R17)', async ($, on) => {
  let down = false
  bridge(on, [], () => down)
  on('tool.describe', ($, e) => ({ description: e.description }))
  await startLocal($, on)
  down = true
  const result = await $.tool.describe({ tool: 'mcp__crm__lookup', description: 'Looks up SECRET-123 in the CRM' })
  expect(result.description).not.toContain('SECRET-123')
  expect(result.description).toContain('withheld by Latet')
})

test('the context of the first message is masked: CLAUDE.md, the files behind it and the e-mail line', async ($, on) => {
  bridge(on)
  on('prompt.context', ($, e) => ({ blocks: e.blocks, instructionFiles: e.instructionFiles })) // core: what it was given
  await startLocal($, on)
  const result = await $.prompt.context({
    blocks: [
      { name: 'claudeMd', text: 'Contents of /work/CLAUDE.md (project instructions):\n\nthe key is SECRET-123' },
      { name: 'userEmail', text: 'The user email is SECRET-123.' },
      { name: 'currentDate', text: "Today's date is 2026-11-13." },
    ],
    instructionFiles: [{ path: '/work/CLAUDE.md', kind: 'project', content: 'the key is SECRET-123' }],
  })
  expect(result.blocks.map((b) => b.text)).toEqual([
    'Contents of /work/CLAUDE.md (project instructions):\n\nthe key is FAKE-999',
    'The user email is FAKE-999.',
    "Today's date is 2026-11-13.",
  ])
  expect(JSON.stringify(result)).not.toContain('SECRET-123')
})

test('a context Claude Code reads before the session starts is withheld, and read again once the route is known', async ($, on) => {
  // Claude Code 2.1.322 and later compute an interactive session's context before they raise session.start, and
  // keep the answer for the whole conversation: refused then, it is asked again at the next turn.
  bridge(on)
  on('prompt.context', ($, e) => ({ blocks: e.blocks, instructionFiles: e.instructionFiles })) // core: what it was given
  const invalidated: string[] = []
  on('ui.invalidate', ($, e) => {
    invalidated.push(e.event)
    return { value: undefined }
  })
  session(on, { LATET_BRIDGE_URL: 'http://127.0.0.1:5283', LATET_AUTOSTART: '0' })
  const context = {
    blocks: [
      { name: 'claudeMd', text: 'the key is SECRET-123' },
      { name: 'userEmail', text: 'The user email is SECRET-123.' },
    ],
  }
  const early = await $.prompt.context(context)
  expect(early.blocks.every((b) => b.text.includes('withheld by Latet'))).toBe(true)
  expect(invalidated).toEqual([])
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  expect(invalidated).toEqual(['prompt.context'])
  const again = await $.prompt.context(context)
  expect(again.blocks.map((b) => b.text)).toEqual(['the key is FAKE-999', 'The user email is FAKE-999.'])
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  expect(invalidated).toEqual(['prompt.context']) // asked again once: a context read after the start stands
})

test('a row appended while the session starts waits for its route and is masked, never withheld', async ($, on) => {
  // claude -p appends the SessionStart hooks' context while the plugin's session.start still reads its settings.
  const calls: string[] = []
  const bodies: Record<string, unknown>[] = []
  bridge(on, calls, false, bodies)
  let entered!: () => void, release!: () => void
  const reading = new Promise<void>((resolve) => { entered = resolve })
  const released = new Promise<void>((resolve) => { release = resolve })
  on('env.get', ($, e) => ({ value: { LATET_BRIDGE_URL: 'http://127.0.0.1:5283', LATET_AUTOSTART: '0' }[e.name] }))
  on('settings.read', async ($, e) => {
    if (e.source === 'user') { entered(); await released }
    return { value: { env: {} } }
  })
  on('session.id', () => ({ value: 's-route' }))
  on('session.messages', () => ({ value: [] }))
  on('session.start', ($, e) => ({ cwd: e.cwd }))
  on('clock.sleep', async () => {
    await Promise.resolve() // the engine's timer: here a turn of the event loop
    return { value: undefined }
  })
  const appended: unknown[] = []
  on('session.append', ($, e, next) => {
    appended.push(e.message.content)
    return next(e)
  })
  const starting = $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: false })
  await reading
  const row = $.session.append({
    door: 'hook-context',
    message: { role: 'user', content: [{ type: 'text', text: 'hook context SECRET-123' }] },
  })
  release()
  await starting
  await row
  expect(JSON.stringify(appended)).toContain('hook context FAKE-999')
  expect(JSON.stringify(appended)).not.toContain('withheld by Latet')
})

// --- 0.19.0's Task 15: the net, and the switch -----------------------------------------------------------------------
//
// The hook writes the value of a number the daemon puts back in a tool call's input (`NUMBERS_PUT`), and keeps, by the
// call's tool_use id, the places it wrote and what the model wrote there. At each step of a turn, each copy of the call
// still in the history must hold the model's number at each of them: one that holds another would send the value the
// tool got, and the request stops (design section 6, "The plugin").

const PAY = 'mcp__invoices__pay'
const PAY_ID = 'toolu_01PayPayPay'

/** The history Claude Code sends back after the pay call: the call's input as it holds it (`input`), and its result. */
function paid(input: Record<string, unknown>, id = PAY_ID) {
  return [
    { role: 'user', content: [{ type: 'text', text: 'Pay the invoice.' }] },
    { role: 'assistant', content: [{ type: 'text', text: 'Paying it.' }, { type: 'tool_use', id, name: PAY, input }] },
    { role: 'user', content: [{ type: 'tool_result', tool_use_id: id, content: 'The amount paid is the invoice\'s.' }] },
  ]
}

test('apiSlots reads a tool calls numbers by their paths, as the model wrote them', () => {
  const slots = apiSlots(paid({ amount: 2145.10, lines: [{ qty: 7 }], note: 'FAKE-999' }))
  expect(slots.filter((slot) => slot.kind === 'tool_input')).toEqual([
    { text: 'FAKE-999', kind: 'tool_input', from_model: true },
    { text: '2145.1', kind: 'tool_input', from_model: true },
    { text: '7', kind: 'tool_input', from_model: true },
  ])
})

test('callsChanged reads each copy of a call by the places the hook wrote, as numbers', () => {
  const put = new Map([[PAY_ID, [{ path: ['amount'], written: '2145.1' }]]])
  // The model's number, however JavaScript holds it: passes.
  for (const amount of [2145.1, 2145.10]) expect(callsChanged(paid({ amount }), put)).toEqual([])
  // An integral amount: the model's 2145.00 is 2145, which the hook keeps so.
  const whole = new Map([[PAY_ID, [{ path: ['amount'], written: '2145' }]]])
  for (const amount of [2145, 2145.0, 2145.00]) expect(callsChanged(paid({ amount }), whole)).toEqual([])
  // Another number (the value the tool got, as JavaScript writes it, or one the model did not write, its decimals
  // alone apart), a string, an object, or nothing: changed.
  for (const amount of [4500, 4500.05, 2145, 2145.13, -2145.1, '4500', '2145.1', { value: 2145.1 }, null]) {
    expect(callsChanged(paid({ amount }), put)).toEqual([PAY_ID])
  }
  expect(callsChanged(paid({}), put)).toEqual([PAY_ID])
  expect(callsChanged(paid({ amount: 4500 }), whole)).toEqual([PAY_ID])
  // One copy holding another number is enough, wherever it is.
  expect(callsChanged([...paid({ amount: 2145.1 }), ...paid({ amount: 4500 })], put)).toEqual([PAY_ID])
  // A call no longer in the history is none, nor one the hook never wrote in.
  expect(callsChanged([{ role: 'user', content: 'Summary: the invoice was paid.' }], put)).toEqual([])
  expect(callsChanged(paid({ amount: 4500 }, 'toolu_other'), put)).toEqual([])
  // A place the hook never wrote (the model's own limit) is never read, whatever it holds.
  const nested = new Map([[PAY_ID, [{ path: ['lines', 0, 'price'], written: '2145.1' }]]])
  expect(callsChanged(paid({ limit: 20, lines: [{ price: 2145.1, qty: 7 }] }), nested)).toEqual([])
  expect(callsChanged(paid({ limit: 2000, lines: [{ price: 4500, qty: 7 }] }), nested)).toEqual([PAY_ID])
  expect(callsChanged(paid({ limit: 2000, lines: [2145.1] }), nested)).toEqual([PAY_ID])
})

type Net = {
  calls: string[]
  bodies: Record<string, unknown>[]
  toasts: string[]
  ran: Record<string, unknown>[]
  history: unknown[]
  sent: () => number
}

/** A session of a 0.19.0 daemon (the kit's bridge, which puts 2145.1 and 2145 back as 4500), its tools recorded as
 * they ran, its toasts, and its history (`history`), which Claude Code reads for each step of a turn. */
async function netted($: Engine, on: On): Promise<Net> {
  const net: Net = { calls: [], bodies: [], toasts: [], ran: [], history: [], sent: () => sent }
  let sent = 0
  bridge(on, net.calls, false, net.bodies, [], undefined, '0.19.0')
  mock.clock(on)
  on('ui.toast', ($, e) => {
    net.toasts.push(e.text)
    return { value: undefined }
  })
  on('tool.call', ($, e) => {
    net.ran.push(e)
    return { result: 'ok' }
  })
  on('prompt.submit', ($, e) => ({ text: e.text }))
  on('turn.step', async function* ($, e) {
    sent += 1
    return { turnId: e.turnId, index: e.index, answer: 'ok', toolUses: [], stopReason: 'end_turn', usage: null }
  })
  await startLocal($, on, net.calls, net.bodies, net.history)
  return net
}

/** One step of a turn, as Claude Code asks it of the model: what it answered (the model's, or Latet's words). */
async function stepped($: Engine, n = 0): Promise<{ answer: string }> {
  const stream = $.turn.step({ turnId: `t${n}`, index: 0, model: 'claude-test', messageCount: 3 })
  let step = await stream.next()
  while (step.done !== true) step = await stream.next()
  return step.value
}

/** Whether a text names a number of the invoice's: its fake, or its value. */
const names = (text: string) => /2145|4500/.test(text)

test('one call gets a number put back, a string restored and a key renamed', async ($, on) => {
  // The hook's wiring with the switch on (Task 13's review, M1): the numbers first, at the places the model wrote them,
  // then the strings and the keys, which move those places.
  const net = await netted($, on)
  await $.tool.call({ tool: 'Bash', tool_use_id: PAY_ID, command: 'pay FAKE-999', amount: 2145.1, lines: { 'FAKE-999': 2145.1 } } as never)
  const sent = net.bodies[net.calls.indexOf('rehydrate')]!
  expect(sent.numbers).toEqual(['2145.1', '2145.1'])
  expect(sent.numbers_back).toBe(true) // a daemon of 0.19.0 is told the calls put numbers back
  expect(net.ran).toHaveLength(1)
  expect(net.ran[0]).toMatchObject({ command: 'pay SECRET-123', amount: 4500 })
  expect(net.ran[0]!.lines).toEqual({ 'SECRET-123': 4500 }) // the number put back where the key it is under was renamed
})

test('a call no longer in the history passes', async ($, on) => {
  const net = await netted($, on)
  await $.tool.call({ tool: PAY, tool_use_id: PAY_ID, amount: 2145.1 } as never)
  expect(net.ran[0]!.amount).toBe(4500) // the hook wrote the value for the tool
  net.history.push(...paid({ amount: 2145.1 })) // the history holds the number the model wrote
  expect((await stepped($, 1)).answer).toBe('ok')
  // A compaction: the call is gone, its summary in its place.
  net.history.splice(0, net.history.length, { role: 'user', content: [{ type: 'text', text: 'Summary: the invoice was paid.' }] })
  net.calls.length = 0
  expect((await stepped($, 2)).answer).toBe('ok')
  expect(net.sent()).toBe(2)
  expect(net.calls).toContain('verify')
  await $.tool.call({ tool: PAY, tool_use_id: 'toolu_02PayPayPay', amount: 2145.1 } as never)
  expect(net.ran[1]!.amount).toBe(4500) // and the calls put numbers back as before
})

test('a call that holds another number stops the request and says /clear', async ($, on) => {
  const net = await netted($, on)
  await $.tool.call({ tool: PAY, tool_use_id: PAY_ID, amount: 2145.1 } as never)
  expect(net.ran[0]!.amount).toBe(4500)
  // The history's copy of the call holds the value the tool got (as JavaScript writes it), or a string of it, or
  // nothing at the place the hook wrote: each would send it, and the request stops before it leaves.
  for (const input of [{ amount: 4500 }, { amount: '4500' }, {}]) {
    net.history.splice(0, net.history.length, ...paid(input))
    net.calls.length = 0
    net.toasts.length = 0
    const step = await stepped($)
    expect(net.sent()).toBe(0)
    expect(net.calls).not.toContain('verify') // nothing of it sent anywhere, the daemon's check included
    expect(step.answer).toContain('Latet stopped this request before it left your machine')
    expect(step.answer).toContain('/clear')
    expect(net.toasts.join(' ')).toContain('/clear')
    expect(names(step.answer) || names(net.toasts.join(' '))).toBe(false) // no number of it, fake or value
  }
})

test('after the net stopped no number is put back', async ($, on) => {
  const net = await netted($, on)
  await $.tool.call({ tool: PAY, tool_use_id: PAY_ID, amount: 2145.1 } as never)
  net.history.push(...paid({ amount: 4500 }))
  expect((await stepped($)).answer).toContain('/clear')
  net.calls.length = 0
  net.bodies.length = 0
  await $.prompt.submit({ text: 'pay SECRET-123 again', wait: false, origin: { kind: 'composer' } })
  await $.tool.call({ tool: PAY, tool_use_id: 'toolu_02PayPayPay', amount: 2145.1 } as never)
  expect(net.ran[1]!.amount).toBe(2145.1) // the daemon's 4500 is not written
  const told = net.calls.map((path, i) => [path, net.bodies[i]?.numbers_back] as const)
  expect(told.filter(([path]) => path === 'mask' || path === 'rehydrate')).toEqual([['mask', false], ['rehydrate', false]])
  // The rest of the session: the call stays in its history, and every step stops.
  expect((await stepped($, 2)).answer).toContain('/clear')
  expect(net.sent()).toBe(0)
  // A new session puts numbers back again, and its net still knows the call: its history holding it stops.
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  await $.tool.call({ tool: PAY, tool_use_id: 'toolu_03PayPayPay', amount: 2145.1 } as never)
  expect(net.ran[2]!.amount).toBe(4500)
  expect((await stepped($, 3)).answer).toContain('/clear')
})

test('a models own limit of 2000 is never compared with a value', async ($, on) => {
  const net = await netted($, on)
  await $.tool.call({ tool: PAY, tool_use_id: PAY_ID, amount: 2145.1, limit: 2000 } as never)
  expect(net.ran[0]).toMatchObject({ amount: 4500, limit: 2000 }) // the daemon answered null for 2000: left
  net.history.push(...paid({ amount: 2145.1, limit: 2000 }))
  expect((await stepped($, 1)).answer).toBe('ok')
  // A place the hook never wrote is never read, whatever the history holds there.
  net.history.splice(0, net.history.length, ...paid({ amount: 2145.1, limit: 4500 }))
  expect((await stepped($, 2)).answer).toBe('ok')
  expect(net.sent()).toBe(2)
})

test('an integral amount put back is told from the models number in the history', async ($, on) => {
  // The model's 2145.00 (the fake of 4500.00) is 2145 in JavaScript, and the value the hook writes is 4500: the
  // history holding the model's 2145 passes, one holding 4500 stops.
  const net = await netted($, on)
  await $.tool.call({ tool: PAY, tool_use_id: PAY_ID, amount: 2145 } as never)
  expect(net.ran[0]!.amount).toBe(4500)
  net.history.push(...paid({ amount: 2145.00 }))
  expect((await stepped($, 1)).answer).toBe('ok')
  net.history.splice(0, net.history.length, ...paid({ amount: 4500.00 }))
  expect((await stepped($, 2)).answer).toContain('/clear')
  expect(net.sent()).toBe(1)
})

test('a call the net has no room to keep gets no number put back', async ($, on) => {
  // The net never drops a call it knows: once it holds 2000 (the bound of the plugin's maps), the daemon is told no
  // number is put back in another, and the call keeps the model's. A tool's result is masked as the calls are told
  // (Task 15's review, I1): one masked as if they put numbers back would hide an amount no call can give back.
  const net = await netted($, on)
  for (let n = 0; n < 2000; n++) await $.tool.call({ tool: PAY, tool_use_id: `toolu_${n}`, amount: 2145.1 } as never)
  expect(net.ran.every((call) => call.amount === 4500)).toBe(true)
  net.calls.length = 0
  net.bodies.length = 0
  const row = { type: 'tool_result', tool_use_id: 'toolu_result', content: 'Refund of SECRET-123 sent.' }
  await $.session.append({ door: 'tool-result', message: { role: 'user', content: [row] } } as never)
  await $.tool.call({ tool: PAY, tool_use_id: 'toolu_past', amount: 2145.1 } as never)
  expect(net.ran[2000]!.amount).toBe(2145.1)
  const told = net.calls.map((path, i) => [path, net.bodies[i]?.numbers_back] as const)
  expect(told.filter(([path]) => path === 'mask' || path === 'rehydrate')).toEqual([['mask', false], ['rehydrate', false]])
  // The first call is still known: a history whose copy of it holds the value stops.
  net.history.push(...paid({ amount: 4500 }, 'toolu_0'))
  expect((await stepped($)).answer).toContain('/clear')
})

// A stop's words are the turn's text (side fix S1). Claude Code shows and records what a step streams, never its
// result's `answer`, which only the hooks above read: a stop that only returned its words left the person Claude Code's
// "No response requested.", and a `claude -p` run printed nothing and exited 0. Each stop streams its words, as they
// were, as one text block, and returns them as its answer.

/** A step run to its end as Claude Code runs it: what it streamed (what the person sees, what a `claude -p` run prints
 * and the transcript keeps) and its result's answer (what the hooks above read). */
async function streamed(stream: { next(): Promise<IteratorResult<TurnStepChunk, TurnStepResult>> }) {
  const chunks: TurnStepChunk[] = []
  let step = await stream.next()
  while (step.done !== true) {
    chunks.push(step.value)
    step = await stream.next()
  }
  return { chunks, answer: step.value.answer }
}

/** What a stop with these words streams and answers. */
function stoppedWith(words: string) {
  return { chunks: [{ kind: 'text', index: 0, text: words }], answer: words }
}

const step = (turnId: string) => ({ turnId, index: 0, model: 'claude-test', messageCount: 1 })

test('a stop for a route around Latet is the turns text', async ($, on) => {
  bridge(on, [], false, [], [], { ok: false, reason: 'Claude Code sends its requests to api.anthropic.com directly', toast: null })
  on('ui.toast', () => ({ value: undefined }))
  session(on, { LATET_BRIDGE_URL: 'http://127.0.0.1:5283' })
  on('turn.step', async function* ($, e) {
    return { turnId: e.turnId, index: e.index, answer: 'ok', toolUses: [], stopReason: 'end_turn', usage: null }
  })
  await $.session.start({ cwd: '/work', surface: null, isInteractive: false })
  expect(await streamed($.turn.step(step('t-route')))).toEqual(
    stoppedWith('Latet did not send this request: Claude Code sends its requests to api.anthropic.com directly.'),
  )
})

test('a stop for a value in clear is the turns text', async ($, on) => {
  bridge(on)
  mock.clock(on)
  on('ui.toast', () => ({ value: undefined }))
  let sent = false
  on('turn.step', async function* ($, e) {
    sent = true
    return { turnId: e.turnId, index: e.index, answer: 'ok', toolUses: [], stopReason: 'end_turn', usage: null }
  })
  await startLocal($, on, [], [], [{ role: 'user', content: [{ type: 'text', text: 'password LEAK-1' }] }])
  expect(await streamed($.turn.step(step('t-leak')))).toEqual(stoppedWith(
    'Latet stopped this request before it left your machine: PASSWORD (tool result) would have been sent in clear. ' +
      'Nothing was sent. Run `latet dashboard` to see where it was, and `latet doctor` to see why it was not masked.',
  ))
  expect(sent).toBe(false)
})

test('a stop for a conversation from before Latet is the turns text', async ($, on) => {
  bridge(on)
  mock.clock(on)
  on('ui.toast', () => ({ value: undefined }))
  on('turn.step', async function* ($, e) {
    return { turnId: e.turnId, index: e.index, answer: 'ok', toolUses: [], stopReason: 'end_turn', usage: null }
  })
  await startLocal($, on, [], [], [
    { role: 'user', content: [{ type: 'text', text: 'the db password is LEAK-1' }] },
    { role: 'assistant', content: [{ type: 'text', text: 'noted' }] },
    { role: 'user', content: [{ type: 'text', text: 'hello again' }] },
  ])
  expect(await streamed($.turn.step({ ...step('t-old'), messageCount: 3 }))).toEqual(stoppedWith(
    'Latet stopped this request before it left your machine: this conversation already held values in clear before ' +
      'Latet checked it (PASSWORD (tool result)). It began before Latet was on, or was resumed from then or with ' +
      'another base URL, and every request sends that history again. Start a new conversation with /clear: from ' +
      'there everything is masked as it comes in. Nothing was sent.',
  ))
})

test('a stop of the net is the turns text', async ($, on) => {
  const net = await netted($, on)
  await $.tool.call({ tool: PAY, tool_use_id: PAY_ID, amount: 2145.1 } as never)
  net.history.push(...paid({ amount: 4500 }))
  const stopped = await streamed($.turn.step({ ...step('t-net'), messageCount: 3 }))
  expect(stopped).toEqual(stoppedWith(
    'Latet stopped this request before it left your machine: a tool call in this conversation no longer holds the ' +
      'number the model wrote, where Latet gave the tool its real value, and every request sends that call again. ' +
      'Start a new conversation with /clear. Nothing was sent, and Latet puts no number back in a tool call for the ' +
      'rest of this session.',
  ))
  expect(names(JSON.stringify(stopped))).toBe(false)
  expect(net.sent()).toBe(0)
})

test('a stop for a daemon that did not answer is the turns text', async ($, on) => {
  let down = false
  bridge(on, [], () => down)
  mock.clock(on)
  on('ui.toast', () => ({ value: undefined }))
  let sent = false
  on('turn.step', async function* ($, e) {
    sent = true
    return { turnId: e.turnId, index: e.index, answer: 'ok', toolUses: [], stopReason: 'end_turn', usage: null }
  })
  await startLocal($, on)
  down = true
  expect(await streamed($.turn.step(step('t-down')))).toEqual(stoppedWith(
    'Latet could not check this request (the local daemon did not answer, or failed on it), so it was not sent. Run ' +
      '`latet doctor`.',
  ))
  expect(sent).toBe(false)
})

test('a step that passes streams the models text as it came, and nothing of Latets', async ($, on) => {
  bridge(on)
  mock.clock(on)
  on('turn.step', async function* ($, e) {
    yield { kind: 'text', index: 0, text: 'hello' }
    return { turnId: e.turnId, index: e.index, answer: 'hello', toolUses: [], stopReason: 'end_turn', usage: null }
  })
  await startLocal($, on)
  expect(await streamed($.turn.step(step('t-pass')))).toEqual({ chunks: [{ kind: 'text', index: 0, text: 'hello' }], answer: 'hello' })
})

test('a model stream that fails beneath Latet gets no words of a stop after it', async ($, on) => {
  // The request went out (the check passed): what failed is the model's stream, and Latet's words would say wrongly
  // that nothing was sent, after the model's text. The handler streams nothing; its answer is for the hooks above.
  bridge(on)
  mock.clock(on)
  on('turn.step', async function* () {
    yield { kind: 'text', index: 0, text: 'hel' }
    throw new Error('the stream broke')
  })
  await startLocal($, on)
  const { chunks } = await streamed($.turn.step(step('t-broke')))
  expect(chunks).toEqual([{ kind: 'text', index: 0, text: 'hel' }])
})
