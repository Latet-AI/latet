// Pure helpers for the Latet hooks module: walking JSON values and Messages API content.
// No mods API ($) here, so they can be imported by register.ts and unit-tested on their own.

export type PathKey = string | number
export type StringLeaf = { path: PathKey[]; value: string }
export type Slot = { text: string; kind: string; from_model: boolean }

/** Every string inside a JSON value, with its path, skipping the given top-level keys. */
export function collectStrings(value: unknown, skipTopLevel: ReadonlySet<string> = new Set()): StringLeaf[] {
  const out: StringLeaf[] = []
  const walk = (v: unknown, path: PathKey[]): void => {
    if (typeof v === 'string') {
      out.push({ path, value: v })
    } else if (Array.isArray(v)) {
      v.forEach((x, i) => walk(x, [...path, i]))
    } else if (v !== null && typeof v === 'object') {
      for (const [k, x] of Object.entries(v as Record<string, unknown>)) {
        if (path.length === 0 && skipTopLevel.has(k)) continue
        walk(x, [...path, k])
      }
    }
  }
  walk(value, [])
  return out
}

export type NumberLeaf = { path: PathKey[]; text: string; exact: boolean }

/**
 * Every number inside a JSON value, with its path, skipping the given top-level keys, as its JSON text
 * (``String(value)``: the model's `2145.10` is `2145.1`, its `4500.0` is `4500`) and whether that text is the model's
 * own digits (``exact``): false for a whole number past 2^53, which Claude Code's JSON reader may have rounded, for a
 * fraction whose text still has more than 15 digits, and for one JavaScript writes with an exponent (`1e-7`). It cannot
 * see every form the reader changed: ``String(value)`` is the shortest text that reads back as the same double, so the
 * model's `2.1451e3`, or a fraction of more than 15 digits that rounds to a fake (`2145.1000000000000001`), comes as
 * the plain `2145.1`, exact, and is put back as the right value. The daemon checks them for fakes the model wrote as
 * numbers (a phone, a card, an amount), and answers each it puts back (``numbersPut``).
 */
export function numberLeaves(value: unknown, skipTopLevel: ReadonlySet<string> = new Set()): NumberLeaf[] {
  const out: NumberLeaf[] = []
  const walk = (v: unknown, path: PathKey[]): void => {
    if (typeof v === 'number') {
      if (!Number.isFinite(v)) return
      const text = String(v)
      const digits = text.replace(/^-/, '').replace(/[eE].*$/, '').replace('.', '').replace(/^0+/, '')
      const exact = Number.isInteger(v) ? Number.isSafeInteger(v) : !/[eE]/.test(text) && digits.length <= 15
      out.push({ path, text, exact })
    } else if (Array.isArray(v)) {
      v.forEach((x, i) => walk(x, [...path, i]))
    } else if (v !== null && typeof v === 'object') {
      for (const [k, x] of Object.entries(v as Record<string, unknown>)) {
        if (path.length === 0 && skipTopLevel.has(k)) continue
        walk(x, [...path, k])
      }
    }
  }
  walk(value, [])
  return out
}

// A number the daemon puts back, as it answers it: its value's plain text (design section 6, condition 2), ASCII
// digits, a `-` its only sign, no exponent and no zero before another digit at its start.
const PLAIN_NUMBER = /^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$/
// A tool's name as Latet's words may repeat it: one of another shape is never repeated.
export const TOOL_NAME = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/

/**
 * A JSON number's text as the decimal it writes: its exponent applied, without the zeros that begin it or end its
 * decimals, nor a sign on zero; null where the text is no JSON number (or its exponent is past any double's). What two
 * numbers are compared by, as numbers: `4500`, `4500.0` and `4.5e3` are one.
 */
function decimalOf(text: string): string | null {
  const found = /^(-?)([0-9]+)(?:\.([0-9]+))?(?:[eE]([+-]?[0-9]+))?$/.exec(text)
  if (!found) return null
  const [, sign = '', whole = '0', fraction = '', exponent = '0'] = found
  const shift = Number(exponent)
  if (!Number.isSafeInteger(shift) || Math.abs(shift) > 400) return null
  let digits = whole + fraction
  let point = whole.length + shift
  if (point < 0) {
    digits = '0'.repeat(-point) + digits
    point = 0
  }
  if (point > digits.length) digits += '0'.repeat(point - digits.length)
  const integer = digits.slice(0, point).replace(/^0+/, '') || '0'
  const decimals = digits.slice(point).replace(/0+$/, '')
  const plain = decimals ? `${integer}.${decimals}` : integer
  return plain === '0' ? plain : sign + plain
}

/** Whether two JSON numbers' texts are one number (``decimalOf``): never where either reads as no number. */
export function sameNumber(a: string, b: string): boolean {
  const read = decimalOf(a)
  return read !== null && read === decimalOf(b)
}

/**
 * Whether the daemon's ``numbers`` answer a tool call's numbers (``sent``, those the hook sent): one entry for each,
 * the value's plain text or null.
 */
export function answersNumbers(answered: unknown, sent: unknown): boolean {
  const count = Array.isArray(sent) ? sent.length : 0
  return Array.isArray(answered) && answered.length === count &&
    answered.every((answer) => answer === null || (typeof answer === 'string' && PLAIN_NUMBER.test(answer)))
}

/** What Claude Code shows of a tool call a number of which could not be written as its value: never a value. */
function numberWords(tool: unknown): string {
  const named = typeof tool === 'string' && TOOL_NAME.test(tool) ? `the tool ${tool}` : 'a tool'
  return `Latet did not run this call to ${named}: a number in its input could not be written as its real value exactly.`
}

/**
 * A tool call's input (``call``) with each of its numbers (``leaves``, ``numberLeaves``) the daemon put back written at
 * its path (design section 6, "The plugin"), and the leaves written, with what the model wrote there; the call as it
 * came where ``on`` is false (the hook's switch, ``NUMBERS_PUT``) or the daemon answered nothing (one before 0.19.0).
 * ``answered``: the daemon's ``numbers``, one for each leaf, the value's plain text (`4500`) or null, where the number
 * stays as the model wrote it (the fake, which the daemon reported).
 *
 * The call is denied (``deny``, its words naming no value) where a number would not read back equal, as a number, to
 * what the daemon answered (past 2^53, more digits than a double holds, no plain number), where the daemon answered a
 * number the hook did not send as the model's digits, or where its answer is no list of one entry for each leaf: the
 * tool never gets another number than the value, nor the fake where the value was marked as given back.
 */
export function numbersPut<T>(
  call: T,
  leaves: readonly NumberLeaf[],
  answered: unknown,
  on: boolean,
): { call: T; filled: NumberLeaf[] } | { deny: string } {
  if (!on || answered === undefined) return { call, filled: [] }
  const denied = { deny: numberWords((call as { tool?: unknown } | null)?.tool) }
  if (!answersNumbers(answered, leaves)) return denied
  const answers = answered as (string | null)[]
  const put: { leaf: NumberLeaf; answer: string; last: PathKey }[] = []
  for (const [i, leaf] of leaves.entries()) {
    const answer = answers[i] ?? null
    if (answer === null) continue
    const last = leaf.path[leaf.path.length - 1]
    if (!leaf.exact || last === undefined) return denied
    put.push({ leaf, answer, last })
  }
  const filled = put.map(({ leaf }) => leaf)
  if (put.length === 0) return { call, filled }
  const copy = structuredClone(call) as unknown as Record<PathKey, unknown>
  for (const { leaf, answer, last } of put) {
    let node = copy
    for (const key of leaf.path.slice(0, -1)) node = node[key] as Record<PathKey, unknown>
    node[last] = Number(answer)
  }
  // Read back from the copy as the tool will get it: a number, equal to what the daemon answered (a double holds it:
  // not past 2^53, nor of more digits than it keeps), at the place the model wrote it.
  const reads = put.every(({ leaf, answer }) => {
    let node: unknown = copy
    for (const key of leaf.path) node = (node as Record<PathKey, unknown>)[key]
    return typeof node === 'number' && sameNumber(String(node), answer)
  })
  return reads ? { call: copy as unknown as T, filled } : denied
}

/** A copy of ``value`` with the strings at ``leaves`` replaced by ``replacements`` (same order). */
export function replaceStrings<T>(value: T, leaves: StringLeaf[], replacements: string[]): T {
  const copy = structuredClone(value) as unknown as Record<PathKey, unknown>
  leaves.forEach((leaf, i) => {
    if (leaf.path.length === 0) return
    let node: Record<PathKey, unknown> = copy
    for (const key of leaf.path.slice(0, -1)) node = node[key] as Record<PathKey, unknown>
    node[leaf.path[leaf.path.length - 1]] = replacements[i]
  })
  return copy as unknown as T
}

export type KeyLeaf = { path: PathKey[]; key: string }

/**
 * Every key of the objects inside a JSON value, with the path of its object: a key can hold a value (an address, a
 * name) that the daemon masks and restores as it does a string. The top level's own keys are not taken: a tool call's
 * arguments are named by its tool.
 */
export function collectKeys(value: unknown): KeyLeaf[] {
  const out: KeyLeaf[] = []
  const walk = (v: unknown, path: PathKey[]): void => {
    if (Array.isArray(v)) {
      v.forEach((x, i) => walk(x, [...path, i]))
    } else if (v !== null && typeof v === 'object') {
      for (const [k, x] of Object.entries(v as Record<string, unknown>)) {
        if (path.length > 0) out.push({ path, key: k })
        walk(x, [...path, k])
      }
    }
  }
  walk(value, [])
  return out
}

/**
 * A copy of ``value`` with the keys at ``keys`` named ``names`` (same order), each object's keys in their order. The
 * deepest objects go first, so that the path of each object still names its keys as they were. Two keys of an object
 * that would be named alike (a stand-in beside the value it stands for) each keep their own name: an object holds a
 * key once, and a value would be lost.
 */
export function renameKeys<T>(value: T, keys: KeyLeaf[], names: string[]): T {
  const copy = structuredClone(value) as unknown as Record<PathKey, unknown>
  const objects = new Map<string, { path: PathKey[]; names: Map<string, string> }>()
  keys.forEach((leaf, i) => {
    if (names[i] === leaf.key) return
    const id = JSON.stringify(leaf.path)
    const found = objects.get(id) ?? { path: leaf.path, names: new Map<string, string>() }
    found.names.set(leaf.key, names[i])
    objects.set(id, found)
  })
  const deepestFirst = [...objects.values()].sort((a, b) => b.path.length - a.path.length)
  for (const { path, names: given } of deepestFirst) {
    let parent: Record<PathKey, unknown> = copy
    for (const key of path.slice(0, -1)) parent = parent[key] as Record<PathKey, unknown>
    const last = path[path.length - 1]
    const object = parent[last] as Record<string, unknown>
    const own = Object.keys(object)
    let named = own.map((k) => given.get(k) ?? k)
    while (new Set(named).size !== named.length) {
      // What one key would be named, another is: those keep their own name.
      const counts = new Map<string, number>()
      for (const name of named) counts.set(name, (counts.get(name) ?? 0) + 1)
      named = named.map((name, i) => ((counts.get(name) ?? 0) > 1 ? own[i] : name))
    }
    parent[last] = Object.fromEntries(own.map((k, i) => [named[i], object[k]]))
  }
  return copy as unknown as T
}

type Block = { type?: string; text?: unknown; content?: unknown; input?: unknown; tool_use_id?: unknown; id?: unknown }
type ApiMessage = { role?: string; content?: unknown }

/**
 * The text a Messages API conversation sends: text blocks, tool results and tool inputs, a tool input's numbers too,
 * each by its path as the hook reads a call's (``numberLeaves``), written as JavaScript writes it: a number Latet wrote
 * for a tool that a request sent back (a phone's, a card's digits) is read by the daemon's final check as the input's
 * strings are.
 */
export function apiSlots(messages: readonly ApiMessage[]): Slot[] {
  const slots: Slot[] = []
  for (const message of messages) {
    const fromModel = message.role === 'assistant'
    const kind = fromModel ? 'assistant_text' : 'user_text'
    const content = message.content
    if (typeof content === 'string') {
      slots.push({ text: content, kind, from_model: fromModel })
      continue
    }
    if (!Array.isArray(content)) continue
    for (const block of content as Block[]) {
      if (block.type === 'text' && typeof block.text === 'string') {
        slots.push({ text: block.text, kind, from_model: fromModel })
      } else if (block.type === 'tool_result') {
        if (typeof block.content === 'string') {
          slots.push({ text: block.content, kind: 'tool_result', from_model: false })
        } else if (Array.isArray(block.content)) {
          for (const inner of block.content as Block[]) {
            if (inner.type === 'text' && typeof inner.text === 'string') {
              slots.push({ text: inner.text, kind: 'tool_result', from_model: false })
            }
          }
        }
      } else if (block.type === 'tool_use') {
        for (const leaf of collectStrings(block.input)) {
          slots.push({ text: leaf.value, kind: 'tool_input', from_model: true })
        }
        for (const leaf of numberLeaves(block.input)) {
          slots.push({ text: leaf.text, kind: 'tool_input', from_model: true })
        }
      }
    }
  }
  return slots
}

/** A number the hook wrote in a tool call's input (``numbersPut``'s ``filled``): its place, by ``numberLeaves``'s path,
 * and what the model wrote there, as JavaScript writes it (``String(value)``: the model's `2145.10` is `2145.1`). */
export type NumberPut = { path: PathKey[]; written: string }

/**
 * The net (design section 6, "The plugin"): the ids of the tool calls in ``messages`` (Messages API) a copy of which
 * holds, at a place the hook wrote a number in (``put``, by the call's tool_use id), anything but the number the model
 * wrote there: another number (the value the tool got, `4500` or `4500.05` for the model's `2145.1`), a string, or
 * nothing. Read as numbers (``sameNumber``), by the paths ``numberLeaves`` gives: the model's `2145.10` and `2145.1` are
 * one, so are its `2145.00` and `2145`. A call no longer in ``messages`` is none (a compaction dropped it), and a
 * number the hook never wrote (the model's own `limit: 2000`) is never read. The ids alone: never a number.
 */
export function callsChanged(messages: readonly ApiMessage[], put: ReadonlyMap<string, readonly NumberPut[]>): string[] {
  const changed = new Set<string>()
  if (put.size === 0) return []
  for (const message of messages) {
    if (!Array.isArray(message.content)) continue
    for (const block of message.content as Block[]) {
      if (block?.type !== 'tool_use' || typeof block.id !== 'string') continue
      const filled = put.get(block.id)
      if (filled === undefined || changed.has(block.id)) continue
      const there = new Map(numberLeaves(block.input).map((leaf) => [JSON.stringify(leaf.path), leaf.text]))
      const holds = filled.every(({ path, written }) => {
        const text = there.get(JSON.stringify(path))
        return text !== undefined && sameNumber(text, written)
      })
      if (!holds) changed.add(block.id)
    }
  }
  return [...changed]
}

/**
 * The texts of the maskable blocks of one row's content, the tool_use id each tool result answers
 * (undefined for other text), and a function putting the texts back.
 */
export function rowTexts(content: readonly Block[]): {
  texts: string[]
  ids: Array<string | undefined>
  rebuild: (masked: string[]) => Block[]
} {
  const texts: string[] = []
  const ids: Array<string | undefined> = []
  const places: Array<{ block: number; inner?: number; whole?: boolean }> = []
  content.forEach((block, i) => {
    if (block.type === 'text' && typeof block.text === 'string') {
      texts.push(block.text)
      ids.push(undefined)
      places.push({ block: i })
    } else if (block.type === 'tool_result') {
      const id = typeof block.tool_use_id === 'string' ? block.tool_use_id : undefined
      if (typeof block.content === 'string') {
        texts.push(block.content)
        ids.push(id)
        places.push({ block: i, whole: true })
      } else if (Array.isArray(block.content)) {
        ;(block.content as Block[]).forEach((inner, j) => {
          if (inner.type === 'text' && typeof inner.text === 'string') {
            texts.push(inner.text)
            ids.push(id)
            places.push({ block: i, inner: j })
          }
        })
      }
    }
  })
  const rebuild = (masked: string[]): Block[] => {
    const copy = structuredClone(content) as Block[]
    places.forEach((place, k) => {
      const block = copy[place.block]
      if (place.whole) block.content = masked[k]
      else if (place.inner !== undefined) (block.content as Block[])[place.inner].text = masked[k]
      else block.text = masked[k]
    })
    return copy
  }
  return { texts, ids, rebuild }
}
