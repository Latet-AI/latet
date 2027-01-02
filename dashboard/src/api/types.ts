// The dashboard API contract (v1), as documented in docs/dashboard-api.md.

/** STRUCT: a value of a table, JSON or key=value in a tool's output (strict data mode, field rules). */
export type EntityClass = 'SECRET' | 'CUSTOM' | 'IDENTITY' | 'PII' | 'NER' | 'LLM' | 'STRUCT'
export type Mode = 'rewrite' | 'verify' | 'passthrough'
/** `tutorial-agent` is the tutorial's pretend agent (shown as "Tutorial Agent"): it exists in the tutorial's sandbox only. */
export type Agent = 'claude-code' | 'codex' | 'opencode' | 'gemini-cli' | 'tutorial-agent' | 'other'
/** The part of Latet that found a value (src/latet/engine/modules.py). */
export type Module =
  | 'secrets'
  | 'secret-structure'
  | 'personal'
  | 'ids'
  | 'identity'
  | 'terms'
  | 'recognizers'
  | 'names'
  | 'reviewer'
  | 'live'
  | 'fields'
  | 'data'
  | 'other'
/**
 * How a value was found in this text: by a detector, as a value already in the vault, as another
 * occurrence in the same text, as a surrogate the client sent back, masked by the Claude Code plugin
 * before the daemon saw the request, or restored in an answer.
 */
export type Via = 'detector' | 'known' | 'repeat' | 'echo' | 'plugin' | 'restore'

export interface Tokens {
  input: number
  output: number
  cache_read: number
  cache_write: number
}

export interface ExchangeSummary {
  id: string
  ts: number // unix seconds (float)
  session: string
  agent: Agent
  agent_version: string | null
  /** A built-in destination's name, or `custom` for one of your own (see `destination`). */
  upstream: string
  /** The list's alone: a destination of your own by its name in your settings, which the summary keeps as `custom`. */
  destination?: string
  /**
   * Where it went: a provider's public endpoint (bedrock-runtime.eu-west-1.amazonaws.com), or `custom` for any other
   * address; absent in older records.
   */
  host?: string | null
  /** Latet signed it for Amazon (`true`); older records: `aws-profile:<name>` or `aws-session`. */
  signed?: boolean | string | null
  path: string
  protocol: string | null
  mode: Mode
  /** "plugin": the Claude Code plugin's own final check stopped the request inside Claude Code. */
  transport: 'http' | 'ws' | 'plugin'
  model: string | null
  status: number | null
  latency_ms: number | null
  overhead_ms: number | null
  tokens: Tokens | null
  masked: number
  new_masked: number
  by_type: Record<string, number>
  /** Like by_type, counting only blocks new to the session. */
  new_by_type: Record<string, number>
  /** Values masked in this request, by class ("?" when a value's class was lost). Missing in older records. */
  by_class?: Record<string, number>
  /** Values masked in this request, by the module that found them. Missing in older records. */
  by_module?: Partial<Record<Module, number>>
  restored: number
  /**
   * The places of its answer where a fake may be left, by the guard's reason (`ambiguous`, `name-part`, `digits`,
   * `number`, `accents`, `translated`, `not-checked` for a part that could not be checked; `other` for a reason the
   * history does not know). Counted whatever the history keeps; the detail places those it can. Missing in older
   * records.
   */
  leftovers?: Record<string, number>
  flags: string[]
  verified: boolean
  /**
   * Why Latet stopped the request (blocked ones), by its category code (`refused`, `masking-failed`, `too-large`,
   * `credentials`, `envelope-…`, `body-new-…`: PartKind). The words it told the agent are in the full history's private view
   * (ExchangeDetail.sensitive); an older record may hold them here.
   */
  block_reason?: string | null
  /** The project of the session, when known (flag "project-off": Latet is off there; "project-claimed": a header or
   * a folder in its text named it, so that its rules that add protection alone applied). */
  project?: { id: string; name: string } | null
  /**
   * How much of it Latet read: every part (`complete-accounting`), parts sent unread by an older Latet
   * (`legacy-uninspected`), or not recorded (`unknown`: an older record, a WebSocket turn, a refusal). Missing in older
   * daemons.
   */
  coverage?: 'complete-accounting' | 'legacy-uninspected' | 'unknown'
  /** What its launch was decided as (P2-6a); null where none was. Missing in older daemons. */
  launch?: LaunchCategory | null
  /** What a request let through rested on besides a complete reading, by category; empty when every part was read. */
  passes?: PassCategory[]
  /**
   * How it read a member no request profile names, the mode that decided it (`unknown_members`): `check`, read whole
   * and checked; `ask`, held for your approval; `refuse`, refused. Null or missing in a record of an older Latet, or of
   * a check of the plugin's.
   */
  unknown_members?: UnknownMembers | null
  /** The request profile its envelope was admitted by (`anthropic.messages.1`). */
  profile?: string | null
  /** What its profile removed of it as removable (D4), counted. */
  removed?: { headers: number; members: number }
}

/** How Latet reads a request member no request profile names yet, or a new value (`unknown_members` in your settings),
 * in order of strictness: `check` reads it whole and sends it when nothing in it would be masked and it names nothing
 * the provider acts on; `ask` stops the request until you approve what is new; `refuse` refuses it, as Latet did before,
 * a member of text alone on a request it only checks (Claude Code, Bedrock, Vertex) included. */
export type UnknownMembers = 'check' | 'ask' | 'refuse'

/** What an agent's tool call where a fake may be left gets (`leftovers` in your settings, the rule hold): `report`
 * lets it run and marks the place on the exchange; `hold` stops it before it runs, and an answer, or the rest of one,
 * that Latet could not read to check. */
export type Leftovers = 'report' | 'hold'

/** What a request's launch was decided as: its launch key verified; a session Latet launched whose key it could not
 * verify (decided as claimed); the Claude Code plugin's binding of a hand-configured Claude Code; anything else. */
export type LaunchCategory = 'launched' | 'launched-key-missing' | 'trusted' | 'claimed'

/** What a request let through rested on besides a complete reading (the history's `passes`). */
export type PassCategory =
  | 'checked-only'
  /** A member no request profile names yet, read whole and checked by the final check (`unknown_members: check`). */
  | 'new-member'
  | 'image-remainder'
  | 'sent-before'
  | 'model-written'
  | 'provider-echo'
  | 'provider-encrypted'
  | 'exception'
  /** A new part you approved from its card (0.16.0), read with every detector before it was approved. */
  | 'approved'
  /** One your company's security team approved for everyone (Latet Enterprise). */
  | 'approved-company'

/** What a request carries that Latet does not know yet (notes/unknown-values-design.md §1): a field no request profile
 * names (`member`), a control value outside its list (`value`), an ID or a cache key outside the forms Latet knows,
 * with a shape it can name, or a new model of a family it reads. Blocked under `unknown_members: ask` (a new model
 * under `check` too) until its card is approved (`body-new-parts-waiting`), refused while a refusal of it lasts
 * (`body-new-part-refused`) or when no card could be opened (`body-new-parts-limit`); under `refuse`, refused by its
 * kind (`body-new-value`, `body-new-id`, `body-new-cache-key`, `body-new-model`, `envelope-new-model`). */
export type PartKind = 'member' | 'value' | 'id' | 'cache-key' | 'model'

/** A part's value as JSON writes it; `object` and `array`: an empty one. */
export type PartLeaf = 'string' | 'number' | 'boolean' | 'null' | 'object' | 'array'

/** One part of a card, as you see it (`GET /new-parts`): only the parts your own requests met. */
export interface PartView {
  /** Its place on its card, which approving it part by part names. */
  index: number
  kind: PartKind
  /** A JSON pointer, array indices as `*`. */
  place: string
  /** The holding item's `<type>:<role>`, or "". */
  holder: string
  leaf: PartLeaf
  /** The value as it was sent (a word-like one), an ID's or a cache key's shape (`at_<uuid>`), a model's name; null
   * with your history off, and for a value no card shows (a text, a number). */
  shown: string | null
  /** Of an ID or a cache key, one your own requests sent, cut to its prefix (`at_0193…`). */
  example: string | null
  /** The length of your own value; null where it is not kept, and with your history off. */
  length: number | null
  people: number
  requests: number
  /** One requester alone met it. */
  alone: boolean
}

/** A card: the parts one request carried that Latet does not know yet, waiting for a decision. */
export interface CardView {
  id: string
  /** The agent, in Latet's words: "Your agent" unless a `latet <agent>` launch named it. */
  label: string
  destination: string
  /** The request profile in Latet's words ("ChatGPT Codex Responses API"), never the client's. */
  profile_label: string
  scope_kind: 'identity' | 'key' | 'company'
  waiting_for: 'you' | 'security' | 'administration' | 'controllers'
  parts: PartView[]
  /** The parts of the card you do not see: only other people's requests met them. */
  others: number
  /** ISO time. */
  opened: string
}

/** A refused part's record: while it lasts its requests are refused, and no card opens for it. */
export interface RefusedView {
  id: string
  kind: PartKind
  place: string
  holder: string
  /** Null with your history off. */
  shown: string | null
  destination: string
  profile_label: string
  /** ISO times: when it was refused, and when its record goes (30 days later). */
  refused: string
  until: string
  /** Asked about again already (once per record). */
  asked_again: boolean
  /** Who refused it: you, or on a server your security team, the server's administration or the people who control
   *  the API key (whom the cards of the list go to). */
  refused_by: 'you' | 'security' | 'administration' | 'controllers'
}

/** An approval's state now: `suspended`, a later version reads its place otherwise and it needs approval again;
 * `declared`, now known to Latet; `ended`, past its end (listed 30 days more); `refused-for-you`, your company's,
 * refused for you alone. */
export type ApprovedState = 'active' | 'suspended' | 'declared' | 'revoked' | 'ended' | 'refused-for-you'

/** An approved new part (`GET /approved-parts`): yours, and your company's. */
export interface ApprovedView {
  id: string
  kind: PartKind
  /** None for a new field your own requests did not meet (a company approval): its place is a name a client chose. */
  place: string | null
  holder: string
  /** Only where your own requests met it, with your history on. */
  shown: string | null
  destination: string
  profile_label: string
  scope_kind: 'identity' | 'key' | 'company'
  issued_by: 'you' | 'security' | 'administration' | 'controllers'
  /** ISO times; 90 days at most apart. */
  granted: string
  ends: string
  state: ApprovedState
  /** It lets any text through at a new field's place (approved with Approve any text here): it shows no value. */
  any_text: boolean
}

/** One component a request exception names: a header, a query parameter or a body member, by its exact name alone. */
export interface ExceptionComponent {
  kind: 'header' | 'query' | 'body'
  name: string
  /** `credential`: the destination's own credential, sent as it came and never read; `checked`: its value is checked. */
  role: 'credential' | 'checked'
  type: 'string' | 'number' | 'boolean' | 'null' | null
}

export type ExceptionState =
  | 'pending'
  | 'needs approval again (profile revised)'
  /** Latet Enterprise's `exceptions: company`: approved by someone else than the security team or the administration. */
  | 'not approved by the company'
  | 'expired'
  | 'expiring'
  | 'active'
  | 'permanent'
  | 'forbidden'

/** An exact, visible exception to the refusal of what no request profile names (D3, D4): `GET /exceptions`. */
export interface RequestException {
  /** Latet's, set as you approve it; null while it waits. */
  id: string | null
  destination: string
  profile: string
  /** For every request of yours (`identity`), or one project's, by its folder's name. */
  scope: 'identity' | 'project'
  project: string | null
  reason: 'destination-credential' | 'custom-header' | 'query-parameter' | 'other'
  components: ExceptionComponent[]
  days: number
  permanent: boolean
  /** Your own words on it. */
  description: string | null
  /** Who approved it: you on this computer, you on a server, a server's administration (for an API key), your
   * company's security team or another of an API key's controllers (Latet Enterprise); null while it waits. Missing
   * from an older daemon. */
  issuer?: 'owner' | 'person' | 'administration' | 'security' | 'controllers' | null
  /** With `security` or `controllers`, the name of the person who approved it. */
  approver?: string | null
  state: ExceptionState
  /** The day it ends (ISO), and the days left; null for a permanent one or one not approved. */
  ends: string | null
  days_left: number | null
  granted: string | null
}

/** An exception a waiting change adds, widens, renews or makes permanent: what an approval would let through. */
export type ExceptionChange = Omit<RequestException, 'state' | 'ends' | 'days_left' | 'granted'> & {
  how: 'added' | 'widened' | 'made permanent' | 'renewed'
}

/**
 * What the exceptions let through since this daemon started, kept in memory alone (M1; on a server, summed across
 * its instances, D2): each count row is `[key, revision, scope, uses, attempts, answers, active]`, `key` a number for
 * the built-in buckets or an opaque reference for an exception (never its id). `overflow`: uses not counted.
 */
export interface RequestStatus {
  schema: 1
  local: {
    counts: [number | string, number, number, number, number, number, number][]
    overflow: number
    partial: boolean
    removed_headers: number
    saturated: boolean
  }
  server: {
    available: boolean
    complete: boolean
    counts?: [number | string, number, number, number, number, number, number][] | null
    overflow: number | null
    saturated: boolean
  } | null
}

export interface Replacement {
  start: number
  end: number
  masked_start: number
  masked_end: number
  type: string
  class: EntityClass
  /** The detector rule that found the value (for one found again: the rule that found it first); null when unknown. */
  rule: string | null
  module?: Module
  via?: Via
  entity: string | null
  /**
   * False: no vault entry is linked to the value (forgotten, or one-way redacted); `original` then shows the masked
   * text for this span. A one-way redaction links none: the vault holds none for a value the detectors found, and
   * keeps one the local reviewer or the Live Reviewer found under `redact` sealed, with a fake that never leaves.
   */
  known: boolean
  /** Found in its JSON-escaped form (inside a JSON document). */
  json?: true
}

export type SlotKind =
  | 'system'
  | 'user_text'
  | 'assistant_text'
  | 'tool_input'
  | 'tool_result'
  | 'attachment'
  | 'tool_description'
  /** The input of a tool that runs outside this computer, as the model wrote it (stand-ins included). */
  | 'outbound_tool'
  /** The text read in an image of the request. */
  | 'image_text'
  /** A member no request profile names yet, read and checked: a leak's kind alone, never a slot's or a block's. */
  | 'new_member'
  | 'other'

export interface Slot {
  /** The block's id in the history (what the local reviewer's records point to). Missing in older daemons. */
  block?: string
  path: string
  kind: SlotKind
  from_model: boolean
  new: boolean
  /** Rebuilt from the vault when shown. Older daemons sent null when the original was unknown. */
  original: string | null
  masked: string
  replacements: Replacement[]
  /** The tool whose output a tool result is, when the request said. Null or missing in older records. */
  tool?: string | null
}

export type Header = [string, string]

/**
 * A place of an answer where a fake may be left (the guard's): the type and class of the value it may stand for ("" where
 * none is known), and why. Never its text: it is in the answer, which the page reads.
 */
export interface LeftoverPlace {
  type: string
  class: string
  reason: string
  /** Offsets in the text as the model wrote it. */
  masked_start: number
  masked_end: number
  /** Offsets of the same place in the text as your agent got it. */
  start: number
  end: number
}

export interface ToolCall {
  /** "" where the record does not know it (a tool's input the Claude Code plugin restored). */
  name: string
  args_masked: string
  args_restored: string
  /** masked_* offsets in args_masked, start/end in args_restored. Missing in older records. */
  spans?: Replacement[]
  /** Where a fake may be left in its arguments. Missing where there is none, and in older records. */
  leftovers?: LeftoverPlace[]
}

export interface ExchangeResponse {
  headers: Header[]
  text_masked: string
  text_restored: string
  /** masked_* offsets in text_masked, start/end in text_restored. Missing in older records. */
  text_spans?: Replacement[]
  tool_calls: ToolCall[]
  /** Where a fake may be left in its text. Missing where there is none, and in older records. */
  leftovers?: LeftoverPlace[]
}

export interface Leak {
  type: string
  kind: string
  preview: string
  new: boolean
  /** Auto mode review: the identity detail the value is. */
  detail?: ReviewDetail
  /** Auto mode review: let through to the reviewer, as the rules allow. */
  allowed?: boolean
  // Where the value is, when the history keeps texts: the block it is in (`Slot.block`) and its place in it
  // (code points). Never the value: it is in the block's text, which the page reads. Missing in older records.
  block?: string
  class?: EntityClass
  rule?: string | null
  /** Offsets in the block as it was sent (`Slot.masked`). */
  masked_start?: number
  masked_end?: number
  /** Offsets in the block as it is on this computer (`Slot.original`). */
  start?: number
  end?: number
}

/** An image of the request, as it was sent. */
export interface ExchangeImage {
  /** Where its bytes are kept (`GET /images/{id}`); null when it was not sent or is too large to keep. */
  id: string | null
  path: string
  /** masked: painted over where values were read; clean: nothing to mask; withheld: not sent. */
  state: 'masked' | 'clean' | 'withheld'
  /** The block of the text read in it. */
  block: string | null
  /** Its bytes are still kept (pruned with the history). */
  kept?: boolean
}

export interface ExchangeDetail {
  summary: ExchangeSummary
  request: { headers: Header[]; slots: Slot[]; images?: ExchangeImage[]; body_bytes: number }
  response: ExchangeResponse | null
  leaks: Leak[]
  /** See ExchangeSummary.block_reason. */
  block_reason?: string | null
  /** The full history's private view, the owner's alone; null when the history keeps no texts. */
  sensitive?: { block_reason?: string | null } | null
}

export interface Session {
  key: string
  agent: Agent
  first_ts: number
  last_ts: number
  exchanges: number
  masked: number
  blocked: number
}

/** What an upgrade copy may still hold of a value forgotten: `later`, one in use, cleaned at its next turn; `kept`, one that may keep it. */
export type CopiesLeft = 'later' | 'kept'

export interface VaultEntity {
  id: string
  type: string
  class: EntityClass
  surrogate: string
  created: number
  sessions: number
}

export type Profile = 'balanced' | 'max' | 'secrets'
export type Policy = 'mask' | 'redact' | 'allow'
/** What the dashboard keeps of each exchange: everything, counts/timings/flags only, or nothing. */
export type HistoryMode = 'full' | 'metadata' | 'off'
/** Local name and address detection: used once installed, or never. */
export type NerMode = 'auto' | 'off'
/** What Claude Code's auto mode reviewer is sent of this machine's identity. */
export type ReviewDetail = 'user_name' | 'paths' | 'host_name' | 'git_author'
/** A review carrying a blocked detail is stopped (Claude Code asks the user instead). */
export type ReviewChoice = 'block' | 'allow'
/** Per detail. `surrogate`: Claude Code is given the user name's surrogate, and the real one blocks. */
export type AutoModeReview = Record<Exclude<ReviewDetail, 'user_name'>, ReviewChoice> & {
  user_name: ReviewChoice | 'surrogate'
}

export interface NerStatus {
  /** The `ner` extra (the model runtime) is installed. */
  runtime: boolean
  /** The model is downloaded (`latet ner install`). */
  model: boolean
  /** The detector is in use now. */
  active: boolean
}

export interface Term {
  value: string
  type: string
  case_sensitive: boolean
  whole_word: boolean
}

export interface IdentityView {
  enabled: boolean
  usernames: string[]
  hostname: string | null
  /** Other host names, masked as `hostname` is: on a Latet server, those of the person's other computers. */
  hostnames?: string[]
  full_name: string | null
  /** Read-only. `provider`: `full_name` is the name your company's identity provider gives (Latet Enterprise), which
   * your settings cannot change; null: your own. */
  full_name_from?: 'provider' | null
  /** Read-only. Whether a change of the full name is refused: your company's identity provider names you, whichever
   * name is in use (where your settings mask names, your own stays in use and is not yours to change either). */
  full_name_locked?: boolean
  emails: string[]
}

/** A recognizer as written in config.yaml (a broken entry can hold anything). */
export interface RecognizerEntry {
  name?: string
  type?: string
  description?: string
  pattern?: string
  checksum?: string | WeightedChecksum
  context?: { words?: string[]; acronyms?: string[]; window?: number; header?: boolean }
  examples?: { match?: string[]; no_match?: string[] }
  class?: 'custom' | 'secret'
  policy?: Policy
  surrogate?: 'shape' | { keep: number }
  min_length?: number
  enabled?: boolean
  [key: string]: unknown
}

export interface WeightedChecksum {
  algorithm: 'weighted'
  weights: number[]
  modulus: number
  remainder?: number
}

/** How a recognizer stands after loading. */
export interface RecognizerStatus {
  name: string
  state: 'active' | 'off' | 'error'
  errors: string[]
  warnings: string[]
}

export interface RecognizerExample {
  text: string
  expect: 'match' | 'no_match'
  ok: boolean
  found: string[]
  /** Why the pattern's matches are not values (or "the pattern does not match"). */
  reason: string | null
}

/** POST /recognizers/test: the same report as `latet rules test`, and the Try it text. */
export interface RecognizerReport extends RecognizerStatus {
  type?: string
  class?: string
  examples?: RecognizerExample[]
  stdlib?: { matches: number; samples: string[] }
  try?: { found: string[]; reason: string | null; spans: { start: number; end: number }[] }
}

export interface ChecksumInfo {
  name: string
  description: string
}

export interface PiiCatalogEntry {
  type: string
  /** ISO 3166-1 alpha-2; null for the types of no particular country. */
  country: string | null
}

/** Strict data mode masks every value of the tables, JSON and key=value pairs of tool outputs. */
export type DataMode = 'normal' | 'strict'
/** block: a request carrying an image or a PDF is not sent. */
export type ImagesMode = 'allow' | 'mask' | 'block'
export type OcrMode = 'auto' | 'off'

/** A rule for the values of one field: a column, a JSON key or path (`items[].sku`), the key of key=value. */
export interface FieldRule {
  /** `*` matches any characters; case does not matter. */
  name: string
  /** The type its values are masked as (FIELD when not set). */
  type?: string | null
  /** False: its values are kept in clear in strict data mode (your own settings only). Default true. */
  mask?: boolean
  /** Its values are secrets: one in clear blocks the request. */
  secret?: boolean
}

/** Strict data mode, guided: what Latet proposes for a column of a tool's output (`ask`: your call). */
export type ColumnProposal = 'keep' | 'mask' | 'ask'
/**
 * Why: keep when its name says ids, dates of events, states, flags or counts; mask for secrets, people,
 * sensitive topics and free text; ask otherwise (dates, yes/no or repeating values whose name says nothing).
 */
export type ColumnReason =
  | 'dates'
  | 'ids'
  | 'states'
  | 'flags'
  | 'counts'
  | 'secret-name'
  | 'secret'
  | 'people'
  | 'person'
  | 'free-text'
  | 'birth-dates'
  | 'sensitive'
  | 'amounts'
  | 'dates-unclear'
  | 'flags-unclear'
  | 'repeats'
  | 'unclear'

/** One column of a tool's output (a table's, a JSON path's, a key's), as `GET /exchanges/{id}/columns` gives it. */
export interface OutputColumn {
  name: string
  /** How many of its values strict data mode masked in this output. */
  masked: number
  proposal: ColumnProposal
  reason: ColumnReason
  /** What was found in it (EMAIL), or the states seen. */
  detail: string | null
  /** A rule in effect there keeps it in clear already. */
  kept_now: boolean
  /** A rule for everywhere would change it there: false when a rule of the project's own holds it. */
  everywhere: boolean
  /** The project's latet.yaml masks it: no choice here changes it there (the stricter rule applies). */
  held_by_file: boolean
  /** Up to three of its values, in clear. */
  examples: string[]
}

export interface OutputColumns {
  columns: OutputColumn[]
  /** Strict data mode is on where the exchange was (its project, or the global rules). */
  strict: boolean
  /**
   * Strict data mode covers this tool's output, by the rule its masking follows: false for a file read that no rule of
   * `data_files` names, a web tool's result that neither `data_hosts` (its address) nor `data_tools` names, or a tool
   * `data_tools` leaves out.
   */
  applies: boolean
  /** `loaded: false`: Latet restarted since, and the project's settings load at its next session. */
  project: { id: string; name: string; loaded: boolean } | null
  /** The local reviewer is on: its opinion can be asked. */
  reviewer: boolean
}

/**
 * The light answer of `GET /exchanges/{id}/columns?slot=&shape=1`, what the exchange's notice needs: no proposal is
 * worked out for it (no detector runs), and the output is read for columns only when strict data mode covers the tool.
 */
export interface OutputShape {
  /** The names of the output's columns; none when strict data mode does not cover the tool (`applies` false). */
  columns: string[]
  /** Strict data mode is on where the exchange was (its project, or the global rules). */
  strict: boolean
  /** Strict data mode covers this tool's output (as `OutputColumns.applies`). */
  applies: boolean
}

/** The local reviewer's opinion on each column: shown beside the proposals, never applied. */
export interface ColumnOpinions {
  opinions: Record<string, { keep: boolean; why: string }>
}

/** What the local reviewer may read before a text leaves. */
export type ReviewKind = 'user_text' | 'attachment' | 'system' | 'tool_result' | 'tool_input' | 'tool_description' | 'image_text'
export type ReviewCategory =
  | 'person'
  | 'address'
  | 'phone'
  | 'email'
  | 'id'
  | 'health'
  | 'sensitive'
  | 'financial'
  | 'secret'
  | 'org'
  | 'confidential'
/** How much the reviewer reads in a project: nothing, after a text left, or before. */
export type ReviewMode = 'off' | 'background' | 'inline'

/** A server certificate, as shown to compare it: never trusted until you say so. */
export interface ServerCertificate {
  fingerprint: string
  /** AB:CD:..., as openssl and servers print it. */
  readable: string
}

/** The local reviewer: a language model on your own server (config.yaml `llm_review`). */
export interface LlmReviewSettings {
  enabled: boolean
  /** Its OpenAI-compatible server: on this machine, or on another one of yours with `remote`. */
  url: string
  /** The server is yours, on another machine: it is sent the original texts (https outside the local network). */
  remote: boolean
  /** null: the first model the server lists. */
  model: string | null
  /** The variable holding the server's API key (the key itself is never in the settings). */
  api_key_env: string
  api_key_file: string | null
  inline: ReviewKind[]
  /** null: a request waits as long as its review takes. */
  budget_ms: number | null
  on_failure: 'stop' | 'send'
  background: boolean
  /** null: what the server says. */
  slots: number | null
  /** sha256:<hex> of the server's own certificate you trust (self-signed, on a machine of yours); null: none. */
  certificate?: string | null
  block: boolean
  auto_mask: ReviewCategory[]
  chunk_chars: number
  /** It is shown the images too, with the text read in them (a model that sees images). */
  images?: boolean
  /** Your guidance, after Latet's own instructions (at most `ReviewerPrompt.max_guidance` characters); null: none. */
  guidance?: string | null
}

/** GET /reviewer/prompt: the reviewer's own instructions, the very text the daemon sends it (read-only). */
export interface ReviewerPrompt {
  system: string
  /** The sentence before your guidance, when there is some. */
  intro: string
  version: string
  /** The most characters of guidance: the global one, and a project's. */
  max_guidance: number
}

/** Whose space a dashboard on a Latet server is: a person's, or an API key's. */
export interface ServerIdentity {
  id: string
  name: string
  kind: 'person' | 'key'
}

/** On a Latet server: its address, and whose space this is. */
export interface ServerMe {
  url: string
  identity: ServerIdentity | null
}

export interface ConfigView {
  /** The settings in use as read (`latet.runtime.digest`): a save sends it back, and is refused (409, `settings_stale`)
   * when they changed since. On a Latet server a save without it is refused alike. */
  etag: string
  profile: Profile
  pii: string[] | null
  pii_available: string[]
  /** Read-only: every type, with its country, in display order. */
  pii_catalog: PiiCatalogEntry[]
  /** Read-only: the types of no particular country used by default. */
  pii_base: string[]
  /** Read-only: the types in use with the saved rules. */
  pii_effective: string[]
  /** Countries whose ID and tax numbers are recognised (the Max profile: all). */
  id_regions: string[]
  /** Read-only. */
  id_regions_available: string[]
  phone_regions: string[]
  include_private_ips: boolean | null
  terms: Term[]
  recognizers: RecognizerEntry[]
  /** Read-only: the saved recognizers, as loaded. */
  recognizer_status: RecognizerStatus[]
  /** Read-only: the check-digit algorithms a recognizer may name. */
  checksums: ChecksumInfo[]
  allow_values: string[]
  allow_patterns: string[]
  policies: Record<string, Policy>
  identity: IdentityView
  history: HistoryMode
  /** 1 to 365. */
  retention_days: number
  ner: NerMode
  /** Read-only. */
  ner_status: NerStatus
  auto_mode_review: AutoModeReview
  /** null: not set, the profile decides (Max turns strict data mode on). */
  data: DataMode | null
  /** Read-only: strict data mode as it applies, the profile's when `data` is not set. */
  data_effective: DataMode
  /** Strict data mode only for these tools (`*` matches any characters); empty: every tool. */
  data_tools: string[]
  /** The files strict data mode covers when a tool reads them (path patterns: `*.json`, `exports/**`). */
  data_files: string[]
  /** The web addresses strict data mode covers when a web tool fetches them (host patterns: `*.salesforce.com`). */
  data_hosts: string[]
  fields: FieldRule[]
  /** At most this many personal values in one tool output (null: no limit). */
  dump_guard: number | null
  images: ImagesMode
  /** How a member no request profile names yet is read (`check`, the default), held for your approval (`ask`) or
   * refused: your own value, what a save sends back; a company's policy that locks `ask` or `refuse` raises it in use
   * (`Locks.unknownMembers`). Missing from an older daemon. */
  unknown_members?: UnknownMembers
  /** What a tool call where a fake may be left gets: your own value, what a save sends back; a company's policy that
   * locks `hold` raises it in use (`Locks.leftovers`). Missing from an older daemon. */
  leftovers?: Leftovers
  /** Reading the text in images, once the models are installed. */
  ocr: OcrMode
  /** Read-only: the text recognition models, as `ner_status` for the name model. */
  ocr_status: NerStatus
  llm_review: LlmReviewSettings
  live_review: LiveReviewSettings
  /** Where agents' requests go after Latet, besides the providers it knows. */
  upstreams?: Destination[]
}

/** PUT /config takes any subset, with the etag of the GET /config it was made from; identity is merged field by field. */
type ReadOnlyConfig =
  | 'etag'
  | 'identity'
  | 'pii_available'
  | 'pii_catalog'
  | 'pii_base'
  | 'pii_effective'
  | 'id_regions_available'
  | 'ner_status'
  | 'ocr_status'
  | 'recognizer_status'
  | 'checksums'
  | 'data_effective'
export type ConfigUpdate = Partial<Omit<ConfigView, ReadOnlyConfig>> & {
  identity?: Partial<IdentityView>
}

export interface Percentiles {
  p50: number | null
  p95: number | null
}

export interface DayStats {
  day: string // YYYY-MM-DD
  exchanges: number
  masked: number
  blocked: number
}

export interface Stats {
  by_day: DayStats[]
  by_type: Record<string, number>
  by_agent: Record<string, number>
  latency_ms: Percentiles
  overhead_ms: Percentiles
  cache_read_ratio: number | null
  /** The period holds more exchanges than one read counts: these are the latest `latest` of them. */
  partial?: boolean
  latest?: number
}

export type CheckStatus = 'ok' | 'warn' | 'fail'

export interface Check {
  status: CheckStatus
  title: string
  detail: string
  /** The title and the detail with their codes (a daemon older than them gives none; null for an empty detail). */
  title_coded?: AgentNote | null
  detail_coded?: AgentNote | null
}

/** Where an agent's requests go, as its settings say: Anthropic, a company's gateway, Bedrock... */
export interface AgentRoute {
  summary: string | null
  /** Why Latet cannot go in front of it, when it cannot. */
  problem: string | null
  /** The summary and the problem with their codes (a daemon older than them gives none; null when there is none). */
  summary_coded?: AgentNote | null
  problem_coded?: AgentNote | null
  notes: string[]
  /** The same notes with their codes (a daemon older than them gives none). */
  notes_coded?: AgentNote[]
}

/** A note on an agent or its route, a route's summary or problem, a check's title or detail: the daemon's English, and
 * the code and parameters (a command, an address, a version, another message) the page words it with in your language
 * (`lib/agentNotes.ts`); `code` null: the English alone. */
export interface AgentNote {
  code: string | null
  params: Record<string, string | AgentNote>
  text: string
}

export interface AgentIntegration {
  id: string
  name: string
  installed: boolean
  version: string | null
  status: string // "applied" | "partial" | "not applied" | "unreadable" | "wrapper" (through Latet when run with its command)
  notes: string[]
  /** The same notes with their codes (a daemon older than them gives none). */
  notes_coded?: AgentNote[]
  route?: AgentRoute | null
}

/** A destination of your settings (`upstreams`): requests to `/<name>/` go to `url`. */
export interface Destination {
  name: string
  url: string
  /** The agent whose settings it was read from; null: written by you. */
  agent?: 'claude' | 'codex' | null
}

export interface DestinationUse extends Destination {
  /** Epoch seconds of the last exchange through it. */
  last_used: number | null
  /** Whether Claude Code or Codex uses it: its settings point at it (yours, your organization's, Codex's), or it was registered since the daemon started (`latet claude`, `latet codex`, `agents apply`, `global-install`). Another agent's use is not seen. */
  in_use: boolean
  /** Set for everyone on the Latet server: only an administrator removes it. */
  shared?: boolean
}

export interface Integrations {
  checks: Check[]
  agents: AgentIntegration[]
  destinations?: DestinationUse[]
}

export type LicenseState = 'none' | 'valid' | 'expiring' | 'grace' | 'paused' | 'trial-ended' | 'invalid'
export type LicenseNotice =
  | 'expiring'
  | 'grace'
  | 'paused'
  | 'trial-week'
  | 'trial-day'
  | 'trial-ended'
  | 'users-near'
  | 'users-over'
  | 'invalid'

/** What `/me` says of the license: enough for the menu and the notice bar. */
export interface LicenseSummary {
  state: Exclude<LicenseState, 'none'>
  licensee: string | null
  users: number | null
  /**
   * The enabled people and API keys a server counts; null for a person on a server, where the count is the
   * administrators'.
   */
  users_in_use: number | null
  /** The license's last day, YYYY-MM-DD (a UTC day). */
  expires: string | null
  days_left: number | null
  /** A trial license file (the file's `kind`): no grace, and at its end the Enterprise settings can be read, not changed. */
  trial: boolean
  notices: LicenseNotice[]
  /**
   * While a grace runs: the day reports, events and term sync pause (a trial has none). For a person on a server only
   * the day the license's end brings, never the users' grace's.
   */
  pauses_on: string | null
}

/**
 * /me.edition.policy (Latet Enterprise, locked rules): where the policy comes from, and what is wrong; null: none. A
 * person is told how many notices it has, never their words (`notices` is a count).
 */
export interface PolicySummary {
  sources: { source: 'managed' | 'server'; origin: string; received: number; notices: number }[]
  problems: { level: 'warn' | 'fail'; text: string }[]
}

/**
 * /me.edition.connected (Latet Enterprise, on a server): what a person's dashboard tells them of the computers connected
 * as them and the one-time codes made for them, for 14 days or until they say they saw it (`POST /ee/notices/told`,
 * from a session the company sign-in opened). Absent when there is nothing to tell. Never a token or a code.
 */
export interface ConnectedNotice {
  /** What `POST /ee/notices/told` sends back once the notice is on screen: the newest entry told. */
  until: number
  /** Each computer connected as them; `label` is null once it was disconnected since. `connected`: epoch seconds. */
  computers: { label: string | null; connected: number }[]
  /** Each code made for them, by an administrator or by themselves (`made`: epoch seconds). */
  codes: { made: number; by_administrator: boolean }[]
  /** How many of the codes they made themselves are left out beyond the newest ones listed. */
  more: number
}

/**
 * One of /me.edition.computers (Latet Enterprise, on a server): a computer connected to the person's account now. Never
 * a token. Times in epoch seconds.
 */
export interface ComputerOfYours {
  /** The name it was connected with (`latet connect`), empty when it gave none. */
  label: string
  connected: number
  /** When it last called the server; null: not yet. */
  last_used: number | null
  /** Whether the code it was connected with was made by an administrator; null when the server's log does not say. */
  by_administrator: boolean | null
}

/** What /me says of central approvals (Latet Enterprise): who decides on changes and on texts, by name. */
export interface ApprovalRoutes {
  changes: Decides
  live_review: Decides
  /** Who decides on the changes, when it is not you: 20 names at most, in their order. */
  deciders: string[]
  /** How many more decide on the changes than `deciders` names. */
  deciders_more?: number
  /** Who decides on the texts, when it is not you: 20 names at most, in their order. */
  text_deciders: string[]
  /** How many more decide on the texts than `text_deciders` names. */
  text_deciders_more?: number
}

/** The edition that runs: the Community Edition, or the Enterprise Edition and its license. */
export interface Edition {
  name: 'community' | 'enterprise'
  license: LicenseSummary | null
  /** The Enterprise features the license switches on. */
  features: string[]
  /** The Enterprise pages this person may open (`license`, and each later part's). */
  pages: string[]
  /** This person's roles and what they may do (E3). */
  roles: string[]
  actions: string[]
  /** Locked rules (Latet Enterprise): where the policy comes from and what is wrong; null or absent: none. */
  policy?: PolicySummary | null
  /** The computers connected as this person and the codes made for them, until they say they saw them (E3). */
  connected?: ConnectedNotice
  /**
   * The computers connected to this person's account now, newest first, listed for good (E3): absent for an API key, on
   * a computer, in the Community Edition, while the license serves neither roles nor sso, and when it cannot be read.
   */
  computers?: ComputerOfYours[]
  /**
   * Whether this person's account holds the subject of their company sign-ins (E3, H1): their own, never what links it.
   * Absent for an API key, on a computer, in the Community Edition, and when the server could not read it: **Link my
   * company account** is offered only to `false`.
   */
  linked?: boolean
  /**
   * Who decides on this identity's changes that lower protection and on its Live Reviewer's texts (E5, on a server):
   * absent in the Community Edition, on a computer, and when it cannot be read.
   */
  approvals?: ApprovalRoutes | null
  /**
   * Whether what this identity's agents send that Latet does not know yet (new values and field names) goes to the
   * company's security team, who see it, values included, and approve it for everyone (0.16.0, on a server with central
   * approvals): the dashboard tells the person. Present where `approvals` is.
   */
  new_parts_to_security?: boolean
}

/** On a Latet server: how this dashboard's session was opened. `sso`: with the company's sign-in; `code`: with the one-time code `latet dashboard` asks for. */
export interface SessionMe {
  via: 'sso' | 'code'
}

export interface Me {
  version: string
  profile: Profile
  port: number
  data_dir: string
  /** Whether exchanges are being recorded for the dashboard. */
  recording: boolean
  /** Set when this is the tutorial's sandbox (`latet tutorial`), null or missing on a real daemon. */
  tutorial?: TutorialMe | null
  /** On a Latet server (null on a computer). */
  server?: ServerMe | null
  /** On a Latet server: how this session was opened (null on a computer; absent: an older server's answer). */
  session?: SessionMe | null
  /** The edition that runs; absent (an older answer, a test's `Me`): the Community Edition. */
  edition?: Edition
  /** This install serves the documentation of its own version at /_latet/docs/ (else the links go to docs.latet.ai). */
  docs: boolean
  /** What request exceptions let through since the daemon started, counted in memory alone; null when unreadable. */
  request_status?: RequestStatus | null
}

export interface Page<T> {
  items: T[]
  next: string | null
}

export interface ExchangeQuery {
  limit?: number
  before?: string
  session?: string
  agent?: string
  flag?: string
  project?: string
}

/** The masking keys of config.yaml, for one project. A repository file may set only REPO_KEYS. */
export interface ProjectSettings {
  profile?: Profile | null
  pii?: string[]
  id_regions?: string[]
  phone_regions?: string[]
  include_private_ips?: boolean | null
  ner?: NerMode | null
  terms?: Term[]
  recognizers?: RecognizerEntry[]
  allow_values?: string[]
  allow_patterns?: string[]
  policies?: Record<string, Policy>
  disabled_secret_rules?: string[]
  data?: DataMode | null
  data_tools?: string[]
  data_files?: string[]
  data_hosts?: string[]
  fields?: FieldRule[]
  dump_guard?: number | null
  images?: ImagesMode | null
  /** Reading the text in images there (`off`: not read). */
  ocr?: OcrMode | null
  /** A project, and its repository's file, may only ask about or refuse new request members (`check` is your
   * settings' alone). */
  unknown_members?: 'ask' | 'refuse' | null
  /** What a tool call where a fake may be left gets there; a repository file may only hold. */
  leftovers?: Leftovers | null
  llm_review?: ReviewMode | null
}

/**
 * Your own settings for a project; `enabled: false` turns Latet off there. `live_review` turns the
 * Live Reviewer on or off there (null: as in the global settings). `review_guidance`: your guidance to
 * the local reviewer there, after the global one (a repository file cannot set it).
 */
export type PersonalSettings = ProjectSettings & {
  enabled?: boolean
  live_review?: boolean | null
  review_guidance?: string | null
  /** The local reviewer is shown the images here (null: as in the global settings). */
  review_images?: boolean | null
}

export interface ProjectSummary {
  id: string
  name: string
  /** The project's folder. */
  root: string
  /** Its latet.yaml, when it has one. */
  repo_file: string | null
  has_personal: boolean
  enabled: boolean
  profile: Profile
  notice_count: number
  last_seen: number
}

export interface ProjectNotice {
  source: 'repo' | 'personal'
  key: string
  /** Not applied (`ignored`, `error`), or applied but not as written (`changed`: a latet.yaml recognizer laid under a
   * name and a type of its own). */
  level: 'ignored' | 'error' | 'changed'
  message: string
  /** Why, for a notice the dashboard words in your language (lib/refused.ts); its message is the daemon's English. */
  reason?: string
  /** What those words name (a recognizer's name and type in use), never a value. */
  detail?: Record<string, string>
}

export interface ProjectDetail extends ProjectSummary {
  repo: {
    /** Where the file is, or would go (null: the folder is not on this machine). */
    path: string | null
    exists: boolean
    settings: ProjectSettings
    /** What was read: a save over a file changed since is refused. */
    tag: string
    /** False when the file there could not be read (not a regular file, too large, refused): nothing is saved over it. */
    readable: boolean
    /** False in the container, when the folder is not on this machine, or when the file cannot be read. */
    writable: boolean
  }
  personal: PersonalSettings | null
  notices: ProjectNotice[]
  effective: {
    profile: Profile
    pii: string[]
    id_regions: string[]
    phone_regions: string[]
    include_private_ips: boolean | null
    ner: NerMode
    terms: number
    recognizers: number
    allow_values: number
    allow_patterns: number
    policies: Record<string, Policy>
    data: DataMode
    data_tools: string[]
    data_files: string[]
    data_hosts: string[]
    fields: FieldRule[]
    dump_guard: number | null
    images: ImagesMode
    /** How a member no request profile names yet is read there, every layer together. Missing from an older daemon. */
    unknown_members?: UnknownMembers
    /** What a tool call where a fake may be left gets there, every layer together. Missing from an older daemon. */
    leftovers?: Leftovers
    llm_review: ReviewMode
  }
  /** The project's recognizers as loaded (empty: the global rules apply as they are). */
  recognizer_status: RecognizerStatus[]
}

export interface SuggestShape {
  shape: string
  count: number
  distinct: number
  file_count: number
  files: string[]
  checksum: string | null
  labels: { word: string; values: number }[]
}

export interface SuggestResult {
  files: number
  shapes: SuggestShape[]
  drafts: RecognizerEntry[]
}

export interface VaultPage {
  /** One page of the matching entities, the newest first. */
  items: VaultEntity[]
  /** All matching entities. */
  total: number
  /** The page shown (a page past the last is the last), counted from 1, of `pages` (at least 1). */
  page: number
  pages: number
  per_page: number
  /** Every type the vault holds, with how many values of it: the filter's menu, which does not shrink as you filter. */
  types: Record<string, number>
}

/** What the Vault page asks for: a search, a type, a class and a page. */
export interface VaultQuery {
  q?: string
  type?: string
  class?: string
  page?: number
  perPage?: number
}

export interface PlaygroundResult {
  masked: string
  replacements: Replacement[]
}

/** The Live Reviewer: every new text waits for your approval in the dashboard (config.yaml `live_review`). */
export interface LiveReviewSettings {
  enabled: boolean
  /** What waits for you. */
  kinds: ReviewKind[]
  /** Send without asking a text in which neither Latet nor the local reviewer found anything. */
  auto_approve_clean: boolean
  /** Seconds a text waits before it is not sent (at least 10); null: until you answer. */
  timeout_s: number | null
}

/** What the local reviewer found in a waiting text and did not mask (offsets in `original`, code points). */
export interface LiveSuggestion {
  start: number
  end: number
  category: string
}

/** One new text of a batch waiting for your approval. */
export interface LiveItem {
  kind: SlotKind
  path: string | null
  tool: string | null
  /** Rebuilt from the vault, as on the Exchange page. */
  original: string
  /** What leaves when you approve it as it is. */
  masked: string
  /** Offsets on both sides, in code points, like a slot's. */
  replacements: Replacement[]
  suggestions: LiveSuggestion[]
  /** The local reviewer could not read it: you decide. */
  failed: string | null
  /** The image this text was read in (kind image_text). */
  image?: LiveImage
}

/** An image waiting in the Live Reviewer: where each line of its text is, and each masked value. */
export interface LiveImage {
  width: number
  height: number
  media_type: string
  /** Each line read: its box, and where its text is in `original` (code points). */
  lines: { box: [number, number, number, number]; start: number; end: number }[]
  /** Where each masked value is covered (offsets in `original`). */
  covered: { rect: [number, number, number, number]; start: number; end: number; type: string | null }[]
  /** Rectangles you drew on this image before (kept for it). */
  rects: [number, number, number, number][]
  withheld: boolean
}

/** What you did to one image of a batch. */
export interface ApprovalImage {
  item: number
  rects?: [number, number, number, number][]
  withhold?: boolean
}

/** What one request (gateway) or one plugin call brings that is new, waiting for you. */
export interface Batch {
  id: string
  session: string
  /** The session's project id. */
  project: string | null
  agent: Agent
  /** Epoch seconds. */
  created: number
  /** When it is not sent any more (live_review.timeout_s); null: it waits until you answer. */
  expires: number | null
  items: LiveItem[]
  /** Who decides on it: you (or missing), or your company's security team (Latet Enterprise): then you may stop it, not approve it. */
  decides?: Decides
  /** Who decides, by name: 20 at most, in their order (/me's `approvals.text_deciders_more` counts the others). */
  deciders?: string[]
}

/** Who decides on what waits: you, your company's security team, or the people who control an API key (Latet Enterprise). */
export type Decides = 'self' | 'security' | 'controllers'

/** How a batch left the queue. */
export type BatchState = 'approved' | 'rejected' | 'abandoned' | 'expired'

/** A value you masked by hand: offsets in that item's `original` (code points). */
export interface ApprovalMask {
  item: number
  start: number
  end: number
  /** The value at those offsets as you saw it: found again where it is now if the text was shown anew meanwhile. */
  value: string
  category: ReviewCategory
}

/** POST /approvals/{id}. */
export interface ApprovalDecision {
  action: 'approve' | 'reject'
  masks?: ApprovalMask[]
  images?: ApprovalImage[]
}

/**
 * A change to your settings that lowers protection: it does not apply until you approve it. Made by an
 * `latet` command an agent ran, config.yaml edited by hand, or found in config.yaml when Latet
 * started (it runs with the settings you approved until you decide); with Latet Enterprise on a server, also a save
 * in the dashboard that someone else decides on (`dashboard`). At most one waits.
 */
export interface SettingsChange {
  id: string
  /** Epoch seconds. */
  created: number
  source: 'command' | 'file' | 'start' | 'dashboard'
  /** The agent that ran the command (hermes, claude-code...); null when unknown. */
  agent: string | null
  /** What it lowers, one English sentence each, never a value. */
  loosened: string[]
  /** The top-level config.yaml keys it changes. */
  keys: string[]
  /** The local reviewer's guidance it writes, before and after: free text, to read before approving. */
  guidance?: GuidanceChange[]
  /** The destinations it moves or removes, with their addresses before and after (null: removed). */
  destinations?: DestinationChange[]
  /** Who decides on it: you (or missing), or someone else (Latet Enterprise): then you may undo it, not approve it. */
  decides?: Decides
  /** Who decides, by name: 20 at most, in their order (/me's `approvals.deciders_more` counts the others). */
  deciders?: string[]
  /** In an API key's space, the person who made it (who never approves it). */
  asked_by?: string | null
  /** The request exceptions it adds, widens, renews or makes permanent: what approving it lets through. */
  exceptions?: ExceptionChange[]
}

export interface DestinationChange {
  name: string
  before: string | null
  after: string | null
}

/** Where a change writes the reviewer's guidance: `where` null for the global one, else the project's name. */
export interface GuidanceChange {
  where: string | null
  before: string | null
  after: string | null
}

/** How a change to your settings stopped waiting. */
export type ChangeState = 'approved' | 'rejected' | 'stale' | 'superseded'

/** GET /approvals/stream: the queue first, then what changes. */
export type ApprovalEvent =
  | { type: 'snapshot'; batches: Batch[]; changes: SettingsChange[]; viewers: number }
  | { type: 'pending'; batch: Batch }
  /** A batch still waiting, masked again with the rules of now (they or the values masked changed): as it will leave. */
  | { type: 'updated'; batch: Batch }
  /** `by`: who decided, when it was not you (Latet Enterprise); null when it was you, or when nobody did. */
  | { type: 'settled'; id: string; state: BatchState; by?: string | null }
  | { type: 'change'; change: SettingsChange }
  /** `approved-unapplied`: approved by someone else, and your settings, changed meanwhile, did not take it (`by` set). */
  | { type: 'change_settled'; id: string; state: ChangeState | 'approved-unapplied'; by?: string | null }
  /** A text your company's security team approved, withheld as it left: masked then, it was not what they approved
   * (Latet Enterprise). Sent again, it waits for them again. */
  | { type: 'withheld'; id: string }
  | { type: 'viewers'; viewers: number }

/** One value the local reviewer found in a block: where it is in the block as it left, never the value. */
export interface ReviewFinding {
  category: ReviewCategory
  /** Masked by itself (its category is one it masks); otherwise only reported. */
  masked: boolean
  /** Left in clear because you marked the value Not sensitive (missing in older records). */
  allowed?: boolean
  /** The vault entry of a masked value. */
  entity: string | null
  /** Offsets in the block's masked text: the surrogate of a masked value, the value itself otherwise. */
  at: [number, number] | null
}

/** What the local reviewer said of one block (GET /reviews, and live as `review` events). */
export interface ReviewRecord {
  id: string
  ts: number
  session: string
  project: string | null
  block: string
  kind: SlotKind
  /** Reviewed before the request left (false: after, in the background). */
  inline: boolean
  findings: ReviewFinding[]
  /** Why the review did not happen or is not trusted: timeout, unreachable, unreadable, suspect, busy. */
  failed: string | null
  /** It asked to stop the text as a whole. */
  block_asked: boolean
  seconds: number
}

/** GET, PUT, DELETE /reviewer/key: where the reviewer server's API key comes from (never the key). */
export interface ReviewerKey {
  /**
   * `saved`: from the dashboard or `latet llm key`; `env`: from `variable`; `file`: from api_key_file; `server`: on a
   * Latet server, given by the server (its administrator sets it, for everyone).
   */
  source: 'saved' | 'env' | 'file' | 'server' | null
  variable: string | null
  /** After a PUT: where it was saved. */
  stored: 'keyring' | 'file' | null
}

/** POST /reviewer/test: the reviewer tried on a sample text (or one typed), with the settings given. */
export interface ReviewerTest {
  ok: boolean
  error: string | null
  models: string[]
  model: string | null
  slots: number | null
  n_ctx: number | null
  /** Its model sees images (llama.cpp with --mmproj); null: the server does not say. */
  vision?: boolean | null
  seconds: number | null
  text: string
  /** The text as the reviewer read it: the detectors' replacements as placeholders. */
  view: string
  findings: { text: string; category: ReviewCategory; masked: boolean }[]
  block: boolean
}

/** GET /rules/export: your rules (or your own settings for a project) as a file, for a colleague. */
export interface RulesExport {
  /** The file name to save it as. */
  name: string
  /** The YAML text: terms are in it in clear. */
  file: string
  warnings: string[]
}

/** What importing a rules file does, one English sentence each. */
export interface RulesReport {
  /** Adds protection: applied at once. */
  added: string[]
  /** Yours already, or yours kept (the same name, the same field). */
  skipped: string[]
  /** Would lower protection: applied only with `all`. */
  held: string[]
  /** What in the file was not read. */
  notices: string[]
}

/** POST /rules/import: the report, and whether it was applied (`apply`). */
export interface RulesImport {
  report: RulesReport
  applied: boolean
  rules_version?: number | string
}

/** POST /recognizers/draft: a recognizer the reviewer's model drafted, and what `rules test` says of it. */
export interface RecognizerDraft {
  draft: RecognizerEntry
  report: RecognizerReport
}

// ---- The tutorial (`latet tutorial`): routes under /tutorial exist in its sandbox only --------------

/** What a step waits for the user to do in the real dashboard. `pin`: open a value (the page sees it); the others: the daemon sees the effect. */
export type TutorialWaitKind = 'pin' | 'term' | 'allow' | 'approve' | 'change' | 'fields' | 'guidance'

/** `watch`: press the button and see the effect; `do`: an action in the real dashboard; `read`: explanation only. */
export type TutorialStepKind = 'watch' | 'do' | 'read'

/** `GET /me`'s `tutorial`: where the sandbox is. */
export interface TutorialMe {
  /** The chapter in progress and its step; null at the menu, and once the last step of the chapter ran (it is done). */
  current: { chapter: string; number: number; title: string; step: number } | null
  /** The local reviewer works here: the Tutorial Reviewer, simulated, in a chapter that has it. Missing or false: the sandbox refuses it. */
  reviewer?: boolean
}

/** One chapter of the menu. */
export interface TutorialCard {
  id: string
  /** 1-based, in the order the chapters are meant to be done. */
  number: number
  title: string
  minutes: number
  /** What it teaches: three short lines. */
  learn: string[]
  phase: 1 | 2
  done: boolean
  /**
   * What the chapter needs that this computer does not have yet: `ocr`, text recognition's models. It cannot start until
   * they are there; the sandbox looks for them again at each call.
   */
  missing: string[]
}

/** A step as the page needs it before it runs (the explanation comes with the state). */
export interface TutorialStep {
  index: number
  kind: TutorialStepKind
  title: string
  /** What the agent is told, shown in its pane. */
  prompt: string | null
  /** The pane's button ("Send it", "Let it write"); null: the step starts by itself. */
  button: string | null
  wait: {
    kind: TutorialWaitKind
    hint: string
    /** `guidance`: the sentence written in for the reader. */
    text?: string
  } | null
  /**
   * The conversation the step resumes from before Latet was on, as the agent's pane shows it (a `system` line, then
   * what was said, `resumed`): on screen from the start of the step, as /resume shows it, and the same lines the log
   * holds once the step ran. Empty for a step that resumes none.
   */
  resumed: TutorialLine[]
}

export interface TutorialChapter extends TutorialCard {
  agent: { name: string; model: string }
  steps: TutorialStep[]
}

/**
 * GET /tutorial/chapters: the menu. `requested` is the chapter named on the command line, given once. `current` is
 * the chapter in progress, until its last step ran: then its card says `done` and it is not in progress (a chapter
 * done and begun again is in progress).
 */
export interface TutorialMenu {
  chapters: TutorialCard[]
  requested: string | null
  current: { chapter: string; step: number } | null
}

/** The step waiting for an action of the user. */
export interface TutorialWaiting {
  step: number
  kind: TutorialWaitKind
  /** The daemon saw the effect. For `pin` it never does: the page sees it and says so with `next`. */
  satisfied: boolean
}

export interface TutorialStepResult {
  index: number
  ran: boolean
  /** Two to four plain sentences, with what the model received filled in once the step ran. */
  explain: string
  /** Its request was not sent: the dashboard says so in the reader's language (`explain` is the English). */
  not_sent?: boolean
  /** What the right pane shows. A `do` step has it before it runs (what it asks to look at). */
  shown: TutorialShown | null
}

/** A system line the dashboard says in the reader's language: a conversation resumed, or a new one. */
export type TutorialNote = 'resumed' | 'cleared'

/** What the agent's pane shows, in order. */
export type TutorialLine = { step: number } & (
  /**
   * `resumed`: said in a conversation from before Latet was on, which the step resumes. `note`: a system line the
   * dashboard says in the reader's language (`text` is the English).
   */
  | { type: 'prompt' | 'agent' | 'model' | 'error' | 'system'; text: string; resumed?: boolean; note?: TutorialNote }
  | { type: 'tool'; name: 'Read' | 'Write' | 'Bash'; summary: string; output?: string; pending?: boolean }
  | { type: 'file'; path: string; content: string }
)

/**
 * What the right pane shows for a step, resolved by the daemon. `exchange` is an exchange id of the
 * sandbox's history. `highlight` lists ORIGINAL values (the invented ones): the page works out which
 * marks they are (`targetOf`). `approvals`, `changes` and `columns` embed the real Approvals queue, the
 * change waiting for the user, and the strict data mode columns panel of `exchange`'s block `slot`. `review` is
 * the request of `exchange` with the Local reviewer panel of its block `slot` under it; `images` is the request of
 * `exchange` with its image above it, first as it is on this computer (`original`), then as it was sent; `slot` names
 * the block of the text read in the image; `guidance` embeds Rules → Reviewers → Local reviewer → Your guidance.
 */
export interface TutorialShown {
  component: 'exchange' | 'why' | 'terms' | 'command' | 'approvals' | 'changes' | 'columns' | 'review' | 'images' | 'guidance' | 'none'
  exchange?: string
  part?: 'request' | 'response'
  /** Request: the index in the request's blocks. Response: the tool call's index, -1 for the text. */
  slot?: number
  highlight?: string[]
  /** `images`: the picture as it is on this computer, a path under the API (already percent-encoded: `api.tutorial.picture`). */
  original?: string
  /** `guidance`: the sentence written in for the reader. */
  text?: string
  focus?: 'values' | 'block' | 'why' | 'terms'
  command?: string
  snippet?: string
  rules?: string
}

/** The end of a chapter: what it taught, where that is in the dashboard (paths), and the chapter after. */
export interface TutorialEnd {
  learned: string[]
  where: { label: string; to: string }[]
  next: string | null
}

/** Where a chapter stands (GET /tutorial/chapters/{id}/state, and what `start` and `next` answer). */
export interface TutorialState {
  chapter: string
  /** Changes at each start: another tab can tell the chapter started over. */
  run: string
  /** The step that runs next (the number of steps once the chapter is finished). */
  next: number
  /** The agent is working: poll the state until it is not. A request held in the Live Reviewer is busy until you decide. */
  busy: boolean
  finished: boolean
  lines: TutorialLine[]
  /** One per step, in order. */
  steps: TutorialStepResult[]
  waiting: TutorialWaiting | null
  end: TutorialEnd | null
  error: string | null
  /** The step `error` is about: the one asked for last. The error stays until the next call, so it can outlive that step. */
  error_step: number | null
}

/** POST /tutorial/chapters/{id}/next: `seen: ["pin"]` says the page saw the value opened. */
export interface TutorialNext {
  step: number
  seen?: ['pin']
}
