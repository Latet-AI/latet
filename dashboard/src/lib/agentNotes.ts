// What the daemon says on Protected agents (the notes on an agent, where its requests go, the health checks): each in
// English, with the code and parameters (a command, an address, a version, another message) the page words it with in
// the reader's language (`latet.integrations.notes`). A message the page cannot word so (a code it does not know, from
// a newer Latet; no code, from an older one; parameters its words do not have) is shown in the daemon's English.

import type { AgentIntegration, AgentNote } from '../api/types'
import { tk } from '../i18n'

type Translate = (key: string, options?: Record<string, unknown>) => string

// A note's code to the key of its words. Each command among its parameters is in backticks where the English has it so,
// which the page makes copyable, and never translated.
const NOTES: Record<string, string> = {
  'codex-outdated': tk('integrations.agentNotes.codexOutdated'),
  'codex-version-unknown': tk('integrations.agentNotes.codexVersionUnknown'),
  'codex-desktop': tk('integrations.agentNotes.codexDesktop'),
  'opencode-desktop': tk('integrations.agentNotes.opencodeDesktop'),
  'opencode-api-keys-only': tk('integrations.agentNotes.opencodeApiKeysOnly'),
  'gemini-auth-unchosen': tk('integrations.agentNotes.geminiAuthUnchosen'),
  'local-address': tk('integrations.agentNotes.localAddress'),
  'tutorial-agent': tk('integrations.agentNotes.tutorialAgent'),
}

// Where an agent's requests go, or why Latet cannot go in front of it: the route column.
const ROUTES: Record<string, string> = {
  'host-unreadable': tk('integrations.routeWords.hostUnreadable'),
  'route-unreadable': tk('integrations.routeWords.routeUnreadable'),
  'route-refused': tk('integrations.routeWords.routeRefused'),
  'destination-spaces': tk('integrations.routeWords.destinationSpaces'),
  'destination-scheme': tk('integrations.routeWords.destinationScheme'),
  'destination-credentials': tk('integrations.routeWords.destinationCredentials'),
  'destination-query': tk('integrations.routeWords.destinationQuery'),
  'destination-http': tk('integrations.routeWords.destinationHttp'),
  'route-already-latet': tk('integrations.routeWords.routeAlreadyLatet'),
  'route-local': tk('integrations.routeWords.routeLocal'),
  'route-gateway': tk('integrations.routeWords.routeGateway'),
  'route-anthropic': tk('integrations.routeWords.routeAnthropic'),
  'route-vertex': tk('integrations.routeWords.routeVertex'),
  'route-foundry': tk('integrations.routeWords.routeFoundry'),
  'route-openai': tk('integrations.routeWords.routeOpenai'),
  'claude-local-on-server': tk('integrations.routeWords.claudeLocalOnServer'),
  'claude-managed': tk('integrations.routeWords.claudeManaged'),
  'clouds-two': tk('integrations.routeWords.cloudsTwo'),
  'clouds-three': tk('integrations.routeWords.cloudsThree'),
  'foundry-unnamed': tk('integrations.routeWords.foundryUnnamed'),
  'bedrock-mantle': tk('integrations.routeWords.bedrockMantle'),
  'bedrock-fips': tk('integrations.routeWords.bedrockFips'),
  'bedrock-vpc-endpoint': tk('integrations.routeWords.bedrockVpcEndpoint'),
  'bedrock-region': tk('integrations.routeWords.bedrockRegion'),
  'route-bedrock-key': tk('integrations.routeWords.routeBedrockKey'),
  'route-bedrock-shell': tk('integrations.routeWords.routeBedrockShell'),
  'route-bedrock-server': tk('integrations.routeWords.routeBedrockServer'),
  'route-bedrock-profile': tk('integrations.routeWords.routeBedrockProfile'),
  'bedrock-shell-server': tk('integrations.routeWords.bedrockShellServer'),
  'bedrock-shell-only': tk('integrations.routeWords.bedrockShellOnly'),
  'bedrock-profile-server': tk('integrations.routeWords.bedrockProfileServer'),
  'bedrock-profile-name': tk('integrations.routeWords.bedrockProfileName'),
  'codex-unreadable': tk('integrations.routeWords.codexUnreadable'),
  'codex-local-on-server': tk('integrations.routeWords.codexLocalOnServer'),
  'codex-in-file': tk('integrations.routeWords.codexInFile'),
  'codex-provider': tk('integrations.routeWords.codexProvider'),
  'codex-provider-local': tk('integrations.routeWords.codexProviderLocal'),
  'gemini-api-key': tk('integrations.routeWords.geminiApiKey'),
  'gemini-vertex': tk('integrations.routeWords.geminiVertex'),
  'gemini-gateway': tk('integrations.routeWords.geminiGateway'),
  'gemini-unchosen': tk('integrations.routeWords.geminiUnchosen'),
  'gemini-google': tk('integrations.routeWords.geminiGoogle'),
  'route-tutorial': tk('integrations.routeWords.routeTutorial'),
}

// The health checks: each one's title and detail.
const CHECKS: Record<string, string> = {
  'check-daemon': tk('integrations.checkWords.checkDaemon'),
  'daemon-running': tk('integrations.checkWords.daemonRunning'),
  'daemon-tutorial': tk('integrations.checkWords.daemonTutorial'),
  'check-port': tk('integrations.checkWords.checkPort'),
  'port-free': tk('integrations.checkWords.portFree'),
  'port-latet': tk('integrations.checkWords.portLatet'),
  'port-free-at-risk': tk('integrations.checkWords.portFreeAtRisk'),
  'port-latet-at-risk': tk('integrations.checkWords.portLatetAtRisk'),
  'port-held-by-env': tk('integrations.checkWords.portHeldByEnv'),
  'port-held': tk('integrations.checkWords.portHeld'),
  'port-unusable': tk('integrations.checkWords.portUnusable'),
  'port-reserved': tk('integrations.checkWords.portReserved'),
  'port-in-use': tk('integrations.checkWords.portInUse'),
  'port-anothers-latet': tk('integrations.checkWords.portAnothersLatet'),
  'port-not-allowed': tk('integrations.checkWords.portNotAllowed'),
  'check-masking': tk('integrations.checkWords.checkMasking'),
  'engine-ok': tk('integrations.checkWords.engineOk'),
  'engine-leaked': tk('integrations.checkWords.engineLeaked'),
  'engine-restore-failed': tk('integrations.checkWords.engineRestoreFailed'),
  // A profile in the words the Rules page names it with (rules.profile.*.label), the same in each language.
  'profile-balanced': tk('integrations.checkWords.profileBalanced'),
  'profile-max': tk('integrations.checkWords.profileMax'),
  'profile-secrets': tk('integrations.checkWords.profileSecrets'),
  'check-autostart': tk('integrations.checkWords.checkAutostart'),
  'autostart-installed': tk('integrations.checkWords.autostartInstalled'),
  'autostart-missing': tk('integrations.checkWords.autostartMissing'),
  'check-server': tk('integrations.checkWords.checkServer'),
  'server-masking-for': tk('integrations.checkWords.serverMaskingFor'),
  'server-masking-you': tk('integrations.checkWords.serverMaskingYou'),
}

const WORDS: Record<string, string> = { ...NOTES, ...ROUTES, ...CHECKS }

const VARIABLE = /\{\{\s*(\w+)\s*\}\}/g

/** An agent's notes, then its route's, each with its code when the daemon gives one. */
export function agentNotes(agent: AgentIntegration): AgentNote[] {
  return [...notesOf(agent), ...(agent.route ? notesOf(agent.route) : [])]
}

function notesOf(of: { notes: string[]; notes_coded?: AgentNote[] }): AgentNote[] {
  if (Array.isArray(of.notes_coded)) return of.notes_coded
  return of.notes.map((text) => ({ code: null, params: {}, text }))
}

/** Whether a parameter is a message of its own: one with its English at least. */
function isMessage(value: unknown): value is AgentNote {
  return typeof value === 'object' && value !== null && typeof (value as { text?: unknown }).text === 'string'
}

/** A message in the reader's language, from its code and parameters; else the daemon's English. A parameter that is a
 * message of its own is worded first, in the same language (its English when the page cannot word it). */
export function noteWords(t: Translate, note: AgentNote): string {
  const key = typeof note.code === 'string' && Object.hasOwn(WORDS, note.code) ? WORDS[note.code] : undefined
  const params: Record<string, unknown> = note.params ?? {}
  if (key === undefined || typeof params !== 'object') return note.text
  const said: Record<string, string> = {}
  for (const match of t(key, { skipInterpolation: true }).matchAll(VARIABLE)) {
    const name = match[1] ?? ''
    const value = Object.hasOwn(params, name) ? params[name] : undefined
    if (typeof value === 'string') said[name] = value
    else if (isMessage(value)) said[name] = noteWords(t, value)
    else return note.text
  }
  return t(key, { replace: said })
}

/** A message the daemon gives in English and, from a daemon that knows codes, coded: in the reader's language. */
export function messageWords(t: Translate, text: string, coded: AgentNote | null | undefined): string {
  return isMessage(coded) ? noteWords(t, coded) : text
}
