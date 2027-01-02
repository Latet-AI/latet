import { createElement as h } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import type { AgentIntegration, AgentNote, Check } from '../api/types'
import i18n from '../i18n'
import { integrations } from '../mock/fixtures'
import { AgentNotes, HealthCheck, RouteCell } from '../pages/IntegrationsPage'
import { agentNotes, messageWords, noteWords } from './agentNotes'
import { extractCommands, splitInlineCode } from './inlineCode'

// The notes on an agent as the daemon gives them (`latet.integrations.notes`): its English, and the code and parameters
// the page words it with in the reader's language. That the dashboard's English says each code in the daemon's words,
// and that every code has its words in the five languages, is tests/unit/test_agent_notes.py.

const OPENCODE: AgentNote = {
  code: 'opencode-desktop',
  params: { apply: 'latet agents apply opencode', start: 'latet opencode' },
  text:
    'OpenCode Desktop reads this configuration: `latet agents apply opencode` routes it once the app is restarted; ' +
    '`latet opencode` starts the command-line OpenCode only.',
}
const UNREAD: AgentNote = {
  code: 'codex-version-unknown',
  params: { check: 'codex --version', version: '0.115', command: 'npm i -g @openai/codex' },
  text:
    '`codex --version` gave no version, and a Codex older than 0.115 ignores openai_base_url: check that ' +
    '`codex --version` works, or update Codex (`npm i -g @openai/codex`).',
}
const COMMAND = 'latet config add upstreams "{name: local-proxy, url: http://localhost:4000}"'
const LOCAL: AgentNote = {
  code: 'local-address',
  params: { host: 'localhost:4000', command: COMMAND },
  text: `localhost:4000 is on this computer, so Latet leaves it alone; if it is a proxy to the cloud (such as LiteLLM), add it as a destination: \`${COMMAND}\``,
}

const agent = (id: string, notes: AgentNote[], route: AgentNote[] = [], status = 'not applied'): AgentIntegration => ({
  id,
  name: id,
  installed: true,
  version: null,
  status,
  notes: notes.map((note) => note.text),
  notes_coded: notes,
  route: { summary: null, problem: null, notes: route.map((note) => note.text), notes_coded: route },
})

/** The text of the markup, as it reads. */
function text(html: string): string {
  return html.replace(/<[^>]+>/g, '').replace(/&quot;/g, '"').replace(/&#x27;|&#39;/g, "'").replace(/&amp;/g, '&')
}

/** The commands offered to copy, in the order they are shown. */
function copyable(html: string): string[] {
  return [...html.matchAll(/<div class="well[^"]*">.*?<code[^>]*>(.*?)<\/code>/g)].map((m) => text(m[1] ?? ''))
}

afterEach(async () => {
  await i18n.changeLanguage('en')
})

describe('noteWords', () => {
  it("words a note from its code in the reader's language, its commands as the daemon gives them", async () => {
    for (const language of ['it', 'de', 'fr', 'es']) {
      await i18n.changeLanguage(language)
      const said = noteWords(i18n.t, OPENCODE)
      expect(said).toBe(i18n.t('integrations.agentNotes.opencodeDesktop', { replace: OPENCODE.params }))
      expect(said, language).not.toBe(OPENCODE.text)
      expect(extractCommands(said), language).toEqual(['latet agents apply opencode', 'latet opencode'])
      expect(noteWords(i18n.t, LOCAL), language).toContain(COMMAND) // a parameter's braces are its own, never words
    }
  })

  it('words it in English as the daemon does', () => {
    for (const note of [OPENCODE, UNREAD, LOCAL]) expect(noteWords(i18n.t, note)).toBe(note.text)
  })

  it("says the daemon's English for a code it does not know, and for a note without one", async () => {
    await i18n.changeLanguage('it')
    expect(noteWords(i18n.t, { code: 'a-newer-note', params: {}, text: 'What a newer Latet says.' })).toBe('What a newer Latet says.')
    expect(noteWords(i18n.t, { code: null, params: {}, text: 'What an older Latet says.' })).toBe('What an older Latet says.')
  })

  it("says the daemon's English when the parameters are not the ones its words need", async () => {
    await i18n.changeLanguage('de')
    expect(noteWords(i18n.t, { ...LOCAL, params: { host: 'localhost:4000' } })).toBe(LOCAL.text)
    expect(noteWords(i18n.t, { ...LOCAL, params: { host: 'localhost:4000', command: 4 } as never })).toBe(LOCAL.text)
    expect(noteWords(i18n.t, { ...LOCAL, params: undefined as never })).toBe(LOCAL.text)
  })
})

describe('agentNotes', () => {
  it("lists an agent's notes, then its route's, with their codes", () => {
    expect(agentNotes(agent('codex', [UNREAD], [LOCAL]))).toEqual([UNREAD, LOCAL])
  })

  it('reads the English alone from a daemon that gives no codes', () => {
    const older = { ...agent('codex', [UNREAD], [LOCAL]), notes_coded: undefined }
    older.route = { summary: null, problem: null, notes: [LOCAL.text] }
    expect(agentNotes(older)).toEqual([
      { code: null, params: {}, text: UNREAD.text },
      { code: null, params: {}, text: LOCAL.text },
    ])
    expect(agentNotes({ ...older, route: null })).toEqual([{ code: null, params: {}, text: UNREAD.text }])
  })
})

describe('AgentNotes', () => {
  it("shows an agent's notes in the reader's language, each command offered once", async () => {
    await i18n.changeLanguage('de')
    const html = renderToStaticMarkup(h(AgentNotes, { agent: agent('opencode', [OPENCODE]) }))
    const words = splitInlineCode(noteWords(i18n.t, OPENCODE))
      .map((part) => part.text)
      .join('')
    expect(text(html)).toContain(words)
    expect(text(html)).not.toContain('reads this configuration')
    // `latet agents apply opencode` is the command that routes it, shown once; then the note's other one.
    expect(copyable(html)).toEqual(['latet agents apply opencode', 'latet opencode'])
  })

  it('offers a command a note names twice once', async () => {
    await i18n.changeLanguage('fr')
    const html = renderToStaticMarkup(h(AgentNotes, { agent: agent('codex', [UNREAD], [LOCAL]) }))
    expect(copyable(html)).toEqual(['latet agents apply codex', 'codex --version', 'npm i -g @openai/codex', COMMAND])
    expect(text(html)).toContain(COMMAND)
  })

  it('says to correct the settings file of an agent whose file has a mistake, and offers no command', async () => {
    await i18n.changeLanguage('it')
    const html = renderToStaticMarkup(h(AgentNotes, { agent: agent('claude', [], [], 'unreadable') }))
    expect(text(html)).toBe(i18n.t('integrations.agents.unreadableFix'))
    expect(text(html)).toContain('correggi il file')
    expect(copyable(html)).toEqual([])
  })

  it('says none when there is no note and nothing to run', () => {
    const html = renderToStaticMarkup(h(AgentNotes, { agent: agent('claude', [], [], 'applied') }))
    expect(text(html)).toBe(i18n.t('common.none'))
  })
})

// The route column and the health checks: the same way, and a message may name another one as a parameter (an address
// refused for one of a destination's reasons, Codex's file around it), which the page words first, in the same language.

const REASON: AgentNote = {
  code: 'destination-http',
  params: {},
  text: 'a server outside your local network must be reached over https',
}
const REFUSED: AgentNote = {
  code: 'route-refused',
  params: { var: 'openai_base_url', host: 'llm.acme.com', reason: REASON },
  text: `openai_base_url sends to llm.acme.com, and ${REASON.text}`,
}
const IN_CODEX: AgentNote = {
  code: 'codex-in-file',
  params: { name: 'config.toml', problem: REFUSED },
  text: `in Codex's config.toml, ${REFUSED.text}`,
}
const SHELL_ONLY: AgentNote = {
  code: 'bedrock-shell-only',
  params: {},
  text:
    "your AWS credentials are only in this shell's variables, which Latet cannot read once it closes: name an AWS " +
    'profile (AWS_PROFILE) to install it for good, or start Claude Code with `latet claude`',
}
const GATEWAY: AgentNote = {
  code: 'route-gateway',
  params: { host: 'llm.acme.com' },
  text: "your company's gateway llm.acme.com: Latet goes in front of it",
}
const LOGIN: Check = {
  status: 'warn',
  title: 'Start at login',
  detail: 'not installed: `latet service install`',
  title_coded: { code: 'check-autostart', params: {}, text: 'Start at login' },
  detail_coded: { code: 'autostart-missing', params: {}, text: 'not installed: `latet service install`' },
}

describe('noteWords, of a message that names another', () => {
  it("words the message named first, in the reader's language, then the one around it", async () => {
    for (const language of ['it', 'de', 'fr', 'es']) {
      await i18n.changeLanguage(language)
      const reason = noteWords(i18n.t, REASON)
      const refused = noteWords(i18n.t, REFUSED)
      expect(reason, language).not.toBe(REASON.text)
      expect(refused, language).toBe(
        i18n.t('integrations.routeWords.routeRefused', { replace: { var: 'openai_base_url', host: 'llm.acme.com', reason } }),
      )
      expect(noteWords(i18n.t, IN_CODEX), language).toBe(
        i18n.t('integrations.routeWords.codexInFile', { replace: { name: 'config.toml', problem: refused } }),
      )
      expect(noteWords(i18n.t, IN_CODEX), language).not.toContain('local network')
    }
  })

  it('words it in English as the daemon does', () => {
    for (const message of [REASON, REFUSED, IN_CODEX, SHELL_ONLY, GATEWAY]) expect(noteWords(i18n.t, message)).toBe(message.text)
  })

  it("puts the English of a message named that it cannot word, in words of the reader's language around it", async () => {
    await i18n.changeLanguage('it')
    const newer: AgentNote = { code: 'a-newer-reason', params: {}, text: 'a reason a newer Latet gives' }
    const said = noteWords(i18n.t, { ...REFUSED, params: { ...REFUSED.params, reason: newer } })
    expect(said).toBe(
      i18n.t('integrations.routeWords.routeRefused', { replace: { var: 'openai_base_url', host: 'llm.acme.com', reason: newer.text } }),
    )
    expect(said).not.toBe(REFUSED.text)
  })

  it("says the daemon's English for a message named that is not one", async () => {
    await i18n.changeLanguage('fr')
    for (const reason of [4, null, { code: 'destination-http', params: {} }]) {
      expect(noteWords(i18n.t, { ...REFUSED, params: { ...REFUSED.params, reason } as never })).toBe(REFUSED.text)
    }
  })
})

describe('messageWords', () => {
  it("words a message from its code, else gives the daemon's English (an older daemon gives no code)", async () => {
    await i18n.changeLanguage('es')
    expect(messageWords(i18n.t, GATEWAY.text, GATEWAY)).toBe(noteWords(i18n.t, GATEWAY))
    expect(messageWords(i18n.t, GATEWAY.text, GATEWAY)).not.toBe(GATEWAY.text)
    expect(messageWords(i18n.t, GATEWAY.text, undefined)).toBe(GATEWAY.text)
    expect(messageWords(i18n.t, GATEWAY.text, null)).toBe(GATEWAY.text)
    expect(messageWords(i18n.t, 'repr of an error', { code: null, params: {}, text: 'repr of an error' })).toBe('repr of an error')
  })
})

describe('RouteCell', () => {
  it("shows where an agent goes in the reader's language", async () => {
    await i18n.changeLanguage('de')
    const route = { summary: GATEWAY.text, problem: null, notes: [], summary_coded: GATEWAY, problem_coded: null }
    const html = renderToStaticMarkup(h(RouteCell, { route }))
    expect(text(html)).toBe(noteWords(i18n.t, GATEWAY))
    expect(text(html)).toContain('llm.acme.com')
    expect(text(html)).not.toContain('goes in front of it')
  })

  it("shows why Latet cannot go in front of it in the reader's language, its commands as they are", async () => {
    await i18n.changeLanguage('it')
    const route = { summary: '', problem: SHELL_ONLY.text, notes: [], summary_coded: null, problem_coded: SHELL_ONLY }
    const html = renderToStaticMarkup(h(RouteCell, { route }))
    const words = splitInlineCode(noteWords(i18n.t, SHELL_ONLY))
      .map((part) => part.text)
      .join('')
    expect(text(html)).toBe(`${i18n.t('integrations.agents.routeProblem')} ${words}`)
    expect(html).toContain('<code')
    expect(text(html)).toContain('latet claude')
    expect(text(html)).not.toContain('only in this shell')
  })

  it('shows the English of an older daemon, and none when there is no route', async () => {
    await i18n.changeLanguage('fr')
    const older = renderToStaticMarkup(h(RouteCell, { route: { summary: GATEWAY.text, problem: null, notes: [] } }))
    expect(text(older)).toBe(GATEWAY.text)
    expect(text(renderToStaticMarkup(h(RouteCell, { route: null })))).toBe(i18n.t('common.none'))
  })
})

describe('HealthCheck', () => {
  it("shows a check's title and detail in the reader's language, and offers the command its detail names", async () => {
    await i18n.changeLanguage('fr')
    const html = renderToStaticMarkup(h(HealthCheck, { check: LOGIN }))
    const detail = noteWords(i18n.t, LOGIN.detail_coded!)
    expect(text(html)).toContain(noteWords(i18n.t, LOGIN.title_coded!))
    expect(text(html)).not.toContain('Start at login')
    expect(text(html)).not.toContain('not installed')
    expect(text(html)).toContain(i18n.t('integrations.fixWith'))
    expect(extractCommands(detail)).toEqual(['latet service install'])
    expect(copyable(html)).toEqual(['latet service install'])
  })

  it('shows the English of an older daemon', async () => {
    await i18n.changeLanguage('de')
    const older: Check = { status: 'ok', title: 'Daemon', detail: 'running on 127.0.0.1:5283, masking' }
    const html = renderToStaticMarkup(h(HealthCheck, { check: older }))
    expect(text(html)).toContain('running on 127.0.0.1:5283, masking')
    expect(text(html)).toContain('Daemon')
  })
})

describe('the masking self-test', () => {
  it('names its profile as the Rules page does, in each language', async () => {
    const [masking] = integrations.checks.filter((check) => check.title_coded?.code === 'check-masking')
    expect(masking?.detail_coded?.code).toBe('engine-ok')
    for (const language of ['en', 'it', 'de', 'fr', 'es']) {
      await i18n.changeLanguage(language)
      const said = noteWords(i18n.t, masking!.detail_coded!)
      if (language === 'en') expect(said).toBe('3 values masked and restored (balanced profile)')
      else expect(said, language).toContain(i18n.t('rules.profile.balanced.label'))
      expect(said.includes('balanced'), language).toBe(language === 'en')
    }
  })
})
