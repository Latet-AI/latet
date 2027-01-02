---
title: Security & threat model
description: What Latet defends against, what it does not, and how it protects itself.
---

:::note[One layer of defence]
Latet masks what its detectors recognize, and some agents and surfaces are covered by design
rather than tested live (each agent's page says which). Do not make it your only safeguard for data
that must never leave your machine.
:::

## What Latet protects

Recognizable secrets and personal data in your workspace and conversations: API keys, tokens,
passwords, private keys, credentials in connection strings, emails, phone numbers, IBANs, card
numbers, national ID, tax and VAT numbers, IP addresses, the terms you add, and this machine's
identity. The [detection page](../concepts/detection/) says exactly what is recognized.

## Trust boundaries

For a connected deployment, the [server trust boundary](../concepts/server/) also applies:
originals can reach the server and authenticated dashboard views. Administrators own the
server configuration and the settings it shares, such as its destinations and its reviewer;
connection pins, credentials and agent bindings remain on each computer. Enforce provider egress
restrictions separately if the server must be the company's control point. A server does not take
a request's markers as proof that Claude Code's plugin ran: it checks the tools' descriptions,
schemas and examples too.

- **Your machine** is trusted: the agent, its tools, the Latet plugin and daemon, and your files.
- **The model provider** is not trusted with those values. Latet assumes nothing about how
  requests are logged, retained or used once they arrive, so it keeps the originals away from them.
- **The network** in between is protected by TLS as usual.

## Conversations, projects and restoration

Conversation IDs group requests; they do not authenticate a person or create a vault. The gateway
uses the first nonempty header in this order: `x-claude-code-session-id`, `session-id`, `session_id`,
`thread-id`, `x-session-id`. For the Responses API, a known `previous_response_id` comes next, then
a string `prompt_cache_key`. Those names are looked up within the current server identity's space
or local runtime.

Without one of these identifiers, Latet derives a key from the opening of the request's history,
using only the first 8,192 characters of its compact serialization. Separate chats with identical
openings, or with differences only after that prefix, can therefore share a conversation. This is
reuse of the same input, not a cryptographic hash collision. It keeps stateless follow-up requests
together, but cannot establish which logical chat the client intended.

Within that shared conversation, the response can restore values recorded by either chat. For
example, if the provider replies in chat B with a surrogate previously issued in chat A, Latet may
restore A's original locally. Distinct explicit IDs avoid this accidental grouping when the client
uses them consistently. They are not an authorization boundary. In ordinary HTTP request text, a
client-pasted surrogate is masked as a new literal value; it does not mean the original it once
represented. A provider's reply containing an unknown surrogate does not grant access to another
server space's originals.

Each server identity has its own vault and conversation records. Matching headers, response IDs,
cache keys or openings do not cross that boundary. The same surrogate bytes can exist in separate
vaults; restoration uses the receiving vault's own association. On a computer, projects in one Latet runtime
share its vault: where supported, `x-latet-project` selects project settings, not a separate store or a new
conversation. Separate configured data folders and vaults provide separate stores; merely working
in different repositories does not. See [Projects](../concepts/projects/) and
[Latet on a server](../concepts/server/).

**Which project's rules apply.** A folder a request names (the header `x-latet-project`, or the
working folder an agent writes into its requests) is only *claimed*: its project's rules that add
protection apply, its loosenings and its request exceptions do not, and a claimed project where Latet
is off is refused. A project is *trusted* only when Latet knows it for itself, from two sources:

- **The Claude Code plugin's binding.** The plugin binds a session to the project of a folder Latet
  knows; each of its calls keeps the binding, which ends after 30 minutes without one. This has an
  accepted limit: an Anthropic Messages request carrying the id of a live session of yours that the
  plugin bound is decided with that project, its loosenings and exceptions included, from whichever
  client of yours sends it. It is still read by the final check and never rewritten, and no other
  person's requests reach the binding. The calls Claude Code makes before the plugin's first call
  that binds the session (its start-up calls) are decided with your own rules alone, neither the
  project's added rules nor its loosenings.
- **A launch key.** An agent Latet starts carries a secret key of that launch, bound to the folder's
  project and to you; Latet checks it, takes it off before anything is sent on, and keeps only a
  keyed hash of it. Any program that holds the key counts as that launch: it runs as the same user,
  and Latet does not claim to bind a key to a process. A session `latet claude` started needs its
  key, so its session id alone reaches nothing of the project's loosenings.

See [Projects](../concepts/projects/#trusted-and-claimed).

## In scope

- Accidental disclosure of recognizable values to the provider through prompts, files, tool output
  and conversation history.
- Requests that would leave with a sensitive value in clear in client mode, for example through a
  path the plugin does not cover: the plugin's final check and the daemon block them.
- Web pages trying to use the local daemon (DNS rebinding, cross-site requests).
- A part of a request Latet does not read: its path, query, headers and body are each read, taken
  off by a declared rule, or let through by an exception you approved, or the request is not sent, on
  a computer as on a server ([Every part of a request](../concepts/protection-scope/#every-part-of-a-request)).
- Something a new version of an agent sends that Latet does not know yet (a new member, a new value,
  an ID or a cache key of a new form, a new model): it is read with every detector, a finding
  refuses the request in every mode, and under `unknown_members: ask`, the default, nothing of the
  request leaves until a person approves what is new. Approving needs the person: a card is decided
  only in the dashboard's session (on a server, the person's sign-in), never with an agent's launch
  key. On a server with Latet Enterprise and central approvals, the security team decides, for
  everyone, and nobody approves what they could have made themselves, unless two other people met it
  too, as the cards that wait count them (for any text, the refused parts' records and the approvals
  at that field too). Who met a part is also counted from a record Latet Enterprise keeps for 30
  days after the last of their requests that Latet held back for it or let through by an approval
  for them alone, whatever became of their card, and for any text from every value of that field (a
  part such an approval lets through for any text is recorded by its field, which only finds the
  decider). The record keeps no value and no field's name, only keyed hashes of them, and nobody
  sees it. Someone whose requests meet more than 1,024 different new parts in 30 days counts, for
  each one past that, as having met every value of its field, and past 1,024 fields too as having
  met every part, but only to find the decider among a part's requesters, never as one of the two
  others for a part they did not meet. The administration can reopen a record that closed
  (`latet server approvals reopen`, in the administration log): the new fields met while it was
  closed were never written, and no longer count once the closed record ends; and the rule never
  binds an administration token, so keep those tokens away from the security team ([New members and
  values](../getting-started/upgrading-to-0-11/#new-members-and-values)).

## Out of scope

- **Values the detectors miss.** See [What is and isn't protected](../concepts/protection-scope/).
- **A compromised machine.** Malware, other users of your account, or a malicious plugin or agent
  can read your files directly. Latet is not a sandbox.
- **An agent determined to turn Latet down, or misled into it.** A change to the settings that
  lowers protection waits for your approval, so does a card of something new, and commands that turn
  Latet off refuse to run in an agent: a guardrail against mistakes, not a lock. An agent runs as you,
  so one set on getting around it, or misled by a prompt injection, can read what Latet reads and,
  through the daemon's local interface, open a dashboard session and approve its own change, or the
  card its own request opened. A real boundary needs [Latet on a server](../concepts/server/), run
  as another user or on another machine, where a card is approved only in the person's signed-in
  session. See [Agents and your settings](../concepts/agents-and-settings/).
- **Something new, once approved.** Under `unknown_members: ask`, a person decides on what a new
  version of an agent sends that Latet does not know yet, and these risks stay:
  - a short word no detector recognizes, such as a project's code name inside a value, leaves once a
    person approves it: the person, or the security team, decides on what they see;
  - a person who approves without reading lets it through: alone, the reviewer is the person who
    works; on a server, central approvals move the decision to the security team;
  - a value a card cannot show (anything but lowercase words and numbers) is approved by its kind
    alone, not seen: once approved, any such value at that place passes, whatever its length, read by
    every detector on each request;
  - a new field approved for any text (*Approve any text here*) lets any text at that place through,
    read by every detector on each request but seen by no one: a word no detector recognizes, such
    as a project's code name, leaves from that field, as it does under an exception written by hand;
  - until someone approves, the agent stops: that is the point;
  - on a request Latet only checks (Claude Code, Bedrock, Vertex), a text field no request profile
    names passes under `check` with the final check alone, which looks for no names and applies no
    field rules there; under `ask` one made of lowercase words is approved by its value, and read by
    every detector on each request;
  - whoever can write the vault's database (on a server, PostgreSQL) can bring back an approval
    revoked since, by writing back a whole older copy of the database, or a row with the counter row
    of its time: the sealing stops them from forging an approval or copying one to another person or
    API key.
- **Exfiltration through tools.** Originals are restored in tool-call arguments so the agent's work
  is correct on disk. A prompt-injected instruction could make the agent pass a surrogate to a
  command that sends data over the network, such as `curl`; the restored original would then leave
  through that command. Latet keeps the surrogates in web tools and claude.ai connectors, but a
  shell command or a local MCP server gets the real value. Keep your agent's permission prompts on
  for network commands.
- **Inference from context.** Surrogates keep the shape of the original, and surrounding text can
  reveal what a value is used for.
- **Surfaces Latet cannot see**: cloud sessions, Claude Desktop Chat and Cowork, Cursor, and the
  results of claude.ai connectors, which come back through Anthropic's servers.

## How Latet protects itself

**The daemon and the dashboard**

- They listen on `127.0.0.1` only, so nothing on your network can reach them.
- Requests whose `Host` header is not a local address are rejected, which defeats DNS rebinding.
- Requests that come from a web page (with an `Origin` header, or a cross-site `Sec-Fetch-Site`)
  are refused on the proxy routes.
- The dashboard needs a one-time login link from `latet dashboard`, then an `HttpOnly`,
  `SameSite=Strict` session cookie, and every change needs a header other sites cannot send. See
  the [dashboard guide](../dashboard/#privacy-of-the-dashboard-itself).
- The Claude Code plugin talks to the daemon with a random token that starts with `latet_brg_`,
  kept in `bridge.token` in the data folder (a token made by an earlier version has no prefix and
  works as before). To replace it with one that has the prefix, run `latet stop`, delete
  `bridge.token` in the [data folder](../getting-started/uninstall/), run `latet start` (it makes a
  new one) and `latet agents apply`, which writes the new token into your agents' settings.
  Without the token, the daemon refuses to mask, restore or check anything.
- **Your agents reach the daemon over plain http on `127.0.0.1`, and that is on purpose.** That
  traffic never reaches a network card: no other machine, not even on your Wi-Fi, can see it. A
  program on your computer that could read it (with administrator rights, or as you) could read the
  vault and your files directly, so encrypting it would not stop it. It would cost a certificate
  authority of your own installed in the operating system, whose key, if stolen, would let someone
  pass for any website on your computer. What leaves your computer is encrypted: the requests to
  your provider, as the agent sends them, and to the local reviewer on another machine (below).

**The tutorial**

- `latet tutorial` runs its sandbox inside the command, on `127.0.0.1` and a free port, guarded
  as the dashboard is: a one-time link, then a cookie of its own, which never takes the place of
  your dashboard's sign-in.
- The sandbox has its own data, settings and vault, in a temporary folder, and none of your keys
  or tokens. Its one route leads to a pretend model in the same process, so no request reaches a
  provider; what would reach outside it, such as a destination or a local reviewer's server, is
  refused there. See [Tutorial](../getting-started/tutorial/#a-sandbox).

**The local reviewer on another machine**

- It is sent the original texts, so it is reached over `https://`. Outside your local network
  nothing else is accepted.
- A server of yours with a self-signed certificate is trusted by its fingerprint, which you compare
  once with the server's (`latet llm trust`, or *It's the same: trust it* in the dashboard). From then on only
  that certificate is accepted, checked before any text is sent, and no authority is added to the
  operating system.
- On your local network `http://` is still accepted, for servers set up before: the dashboard,
  `latet doctor` and the daemon's log warn that the texts cross your network unencrypted.

**A project's file**

- A `latet.yaml` in a repository can only add protection: a stricter profile, more terms and
  recognizers. What would turn protection down (values never to mask, rules turned off, Latet off)
  is ignored, so a repository you clone cannot weaken your settings. See
  [Projects](../concepts/projects/#the-project-file).
- Its recognizers are regular expressions run by RE2, in time linear in the text, and the file is
  capped in size: a hostile file cannot make masking hang.

**Your values**

- The vault encrypts every original on disk with AES-GCM. The key is derived from a per-install
  root key kept in your operating system's credential store (Windows Credential Manager, macOS
  Keychain, the desktop keyring on Linux), or in a private file, `root.key`, when there is none.
- Surrogates are derived with HMAC from that per-install key: without the key, nobody can work
  back from a surrogate to the original.
- A surrogate is restored only in the conversation that was shown it, so another session cannot
  use the vault as an oracle.
- The dashboard history keeps requests as they left your machine, already masked (blocked ones as
  they would have left), encrypted under the same key, for 14 days by default. Set
  `history: metadata` (counts and timings only) or `history: off` in the
  [configuration](../reference/configuration/) to keep less.
- A card of *New in requests*, a refused part's record and an approval made from a card keep the
  values and field names the card shows of what a request carried (lowercase words and numbers alone,
  an ID's form): they are the places, besides the agent's error, where Latet keeps a name or a value
  the client chose. All three are sealed with the vault's key (on a server, with the identity's key,
  or the server's master key for the company's) and bounded. A card is deleted once decided or
  dropped, as one nobody decides is 30 days after it opened (no list shows it from then on, and its
  sealed data goes with the next change to the cards kept with it), and a refused part's record after
  its 30 days; an approval is kept while it lasts (90 days at most), then 30 more days listed as
  ended, revoked or *Now known to Latet*. **Protected agents** shows an approval's value only where
  your own requests carried it, among the first 64 people whose requests did, and only while your
  history is not `off`. Never in the logs, the history or the administration log.

**Backups**

`latet backup` writes [your installation](../concepts/export-import/#your-installation-for-another-machine)
to one file:
- **The key comes from your passphrase.** It is derived with Argon2id (128 MiB of memory, 3
  passes) and a random salt.
- **The body is sealed in chunks.** It is a tar stream cut in chunks of 1 MiB, each sealed with
  AES-256-GCM. A chunk's nonce is its number and whether it is the last, and the file's header (its
  format, and the key's parameters and salt) is authenticated with every chunk.
- **What is refused, before anything in the file is used:**
  - another passphrase;
  - a chunk changed, moved, removed or added;
  - a file cut short, or a header changed;
  - key parameters beyond what Latet accepts (a file cannot make it use all the memory);
  - anything inside but the expected files.
- **Nothing is in clear on disk.** The databases are copied as they are (their values sealed), the
  root key exists only inside the encrypted stream, and the file is written whole, readable by you
  alone.
- **With `--vault` the file holds your real values and the key to them:** keep it as you would keep
  the values.

`latet upgrade` copies, before it installs a release, the vault, the history and the settings into
`backups/before-<version>-<time>` in Latet's data folder
([Upgrade](../getting-started/installation/#upgrade)):
- **Sealed as the vault is.** The databases are copied as they are, their values sealed with this
  computer's key, which is not copied; the folder is readable by you alone.
- **They follow what you remove**, while Latet 0.9.10 or a later release runs. *Forget* takes a
  value out of every copy, clearing the history clears theirs, and their history is kept no longer
  than yours. A copy another program is using loses what you removed within a few hours of being
  free, while Latet runs, and always before it is put back. A copy that cannot be cleaned is
  deleted, or set aside and never offered back. A copy may keep what was removed only when Latet can
  neither clean it nor delete it, when it cannot be read or reached, when a crash cut it off while
  it was made (the next upgrade deletes it), or when nothing can be written beside the copies (a
  full disk, say) while another of Latet's tasks is working on them. daemon.log names the copies
  Latet could not clean.
- **The dashboard says when a copy may still hold a forgotten value.** After a *Forget*, a notice
  then shows on the Vault page. For a copy in use, close the program that is using it, or wait:
  Latet cleans it the next time it works on the copies. For a copy that may keep the value, delete
  from `backups`, in Latet's data folder, the folders `before-<version>-<time>` you do not need, and
  any whose name begins with `.before-`: each is one copy, which `latet upgrade` then can no longer
  put back. The other folders there are your agents' settings from before Latet: leave them, since
  `latet global-uninstall` and `latet disconnect` need them.
- **Three at most, and going back is yours.** Putting a copy back is offered only at a terminal of
  your own, and an agent cannot run `latet upgrade --to` an older release.

**The local reviewer** (optional, [off until you turn it on](../concepts/llm-review/))

- It runs on your own server: on this machine, or on another machine of yours once you confirm it
  (`remote: true`), over https outside your local network. It reads the original text, so give it
  only a server you control.
- It can add to what is masked, never take anything away; what it finds is checked against the
  text (a value it invents, or one inside a placeholder, is dropped).
- A tool output with instructions for it can at worst make it find less; the detectors still apply,
  and an empty answer to a text that speaks to the reviewer is not trusted (the request is stopped).
- Its server's API key is kept in the operating system's credential store (or comes from a variable
  or a file), is sent only to that server, and is never written to logs, to the dashboard or to
  config.yaml. The dashboard can save or remove it, never show it.
- What it found is remembered sealed in the vault's database, like the vault's originals.
- It is shown images only when you turn that on (`llm_review.images`): showing them to a server on
  another machine waits for your approval when an agent asks for it.

**Images** (with the optional [text recognition](../concepts/images/))

- Images are read on your machine; the models are downloaded once, at a pinned revision, each file
  checked against a pinned SHA-256, and then run offline.
- The images as they were sent are kept in the dashboard history, sealed, only with `history: full`
  (at most 10 MB each), and go with their exchange.
- What you decide on an image in the Live Reviewer, and an image the local reviewer withheld, are
  remembered sealed in the vault's database, by a keyed hash of the image.
- An image that cannot be read is withheld, never sent as it was; on a request Latet only checks,
  the request is refused instead.

**Traffic**

- Credential headers (`Authorization`, API keys, cookies and similar) are forwarded unchanged but
  never written to logs or to the dashboard: only their length is recorded. Latet's own headers
  (`x-latet-*`, one of which names a folder of yours) are never sent on to a provider.
- The launch key Latet gives an agent it starts, in `x-latet-launch-key`, is a secret like Latet's
  token: checked, taken off, never logged or recorded. Found in a tool's output or a message, it is
  masked; where it cannot be masked, the request is refused.
- A header no profile names is refused: its name is told to the agent alone, and logs and the
  history keep only its kind. On a request Latet only checks (Claude Code, Bedrock, Vertex), a new
  `anthropic-*` header or `anthropic-beta` value passes once the final check has read it, a new
  header's name as well as its value (a secret, a value the vault knows or one the check detects in
  either refuses the request), and a new `x-claude-code-*` header is taken off. No word of a new
  header's name, between its dashes, may be longer than 16 characters. A header's name arrives in
  lowercase: the final check reads it in lowercase, in capitals and with each word capitalised. A
  value written into a header's name in another mix of capitals is not found there, whether a value
  of yours such as `ACME-Payroll-7731` or a secret whose form mixes them, such as a Google API key
  (`AIza…`): the name is refused only when it breaks one of a new header's bounds, a word longer than
  16 characters (as is usual for a key or a token), more than 48 characters after `anthropic-`, or a
  character other than a lowercase letter, a digit or a dash. A request Latet rewrites has them
  refused before anything of it is masked. The
  headers a profile declares removable are taken off and counted in the dashboard: the SDKs'
  telemetry and tracing (`x-stainless-*`, `traceparent`...), and the agents' own that can carry free
  text, such as a Claude Code subagent's ids or Codex's turn metadata, which
  holds your repository's path and remotes ([Headers Latet takes off](../getting-started/upgrading-to-0-11/#headers-latet-takes-off)). On a request Latet only
  checks, they are the only change: its body leaves byte for byte.
- One exception, when you use Amazon Bedrock with your AWS login: Claude Code sends no credentials,
  and Latet signs each request for Amazon (SigV4) with your AWS profile. It reads the profile as the
  AWS CLI does, keeps the credentials in memory only, never writes them anywhere, and signs only
  requests to Amazon Bedrock. Credentials found only in your shell (aws-vault, exported keys) are
  handed over by `latet claude` for its session alone: Latet forgets them when that session ends,
  even if `latet claude` is killed, and at their own expiry. A route that signs carries a key made
  from Latet's own token, so another user of your computer, or a program that cannot read your
  files, cannot have requests signed in your name; a program running as you can read that token, as
  it can your AWS files. The key never reaches a log. See
  [Company endpoints](../agents/company-endpoints/#amazon-bedrock).
- A repository cannot decide where your requests go: Latet reads an agent's route from your own
  settings, never a project's, and the Claude Code plugin stops prompts when a project's settings set
  where they go, or a proxy for them, even through Latet. An address written so that two programs
  could read it differently (a backslash, a space, a user name in it) is refused, never guessed. When
  the plugin cannot check a session's route, its prompts are stopped.
- Requests from Claude Code, or carrying a Claude subscription token, are never rewritten, only
  checked.
- When masking fails, the request is refused instead of sent: a body Latet cannot decode, a
  required detector that errors, or a value it cannot replace all end in an error that says
  nothing was sent. In Claude Code, when the daemon cannot be reached, the plugin holds content back.
- Upstream TLS is verified against your operating system's certificate store, so a company proxy
  whose root certificate is installed there keeps working.
- Raw capture of exchanges for debugging is off by default. When you turn it on
  (`latet serve --capture <folder>`), credential headers are redacted, but the captures still
  hold conversation content: keep them on your machine. Latet's logs, the history's metadata and a
  server's records of its decisions keep fixed categories and route templates, never a value, a
  header's or a tool's name, or the path a request was sent to: the capture and the full history are
  the records that hold content.

The daemon makes no network connections other than forwarding your agent's requests to the
provider (or the company endpoint) your agent already uses, and, when you turn it on, asking the local
reviewer, on this machine or on another of yours. When it signs for Amazon Bedrock with an SSO profile, the AWS CLI it runs may
reach AWS's sign-in service to renew your login, as it does when you use it yourself. The commands
reach the network only for what you ask: `latet ner install` and `latet ocr install` download
their models from huggingface.co, and `latet upgrade` looks up the latest release on GitHub and
downloads it. There is no telemetry and no analytics, in the daemon, in the
dashboard or in this documentation site.

**On a Latet server** ([Latet on a server](../concepts/server/))

- The administration answers over HTTPS only, to a program: a request from a web page is refused, and
  an administration token is checked only after its address passes a limit of refused attempts.
- The server keeps no secret it issues: only a keyed hash of each token, key and code. Each space's
  key is sealed with the server's master key, kept apart from the database's backups.
- Every administration call is recorded in a chained log, reads and refusals too; `latet server log
  verify` checks the chain.
- The token a computer's agents hold opens the plugin's bridge and the space's proxy, never the
  dashboard: that also needs the computer key, which no agent is given.
- A request exception is part of a person's own settings and applies once that person approves it.
  Approving a permanent one writes an entry in the administration log with its id and the kind of its
  scope alone, never its description; `latet server status` lists the permanent ones the same way.
  It reads them from an index PostgreSQL keeps beside the sealed settings: for each approved
  exception its id, the kind of its scope, whether it is permanent, its end, and whether it is in
  force, waits for approval again after a profile revision or is not allowed by the edition; never
  its description, its destination, a project's folder or what it names.
- With the history off, the exceptions used are counted in memory, and shared through Valkey by
  instance and identity, ids and numbers alone, for the dashboard. Valkey as Latet ships it keeps
  nothing on disk; an operator who turns on its persistence writes these counts to disk.
- With several workers on Linux, the port stays held for the server the whole time, even while no
  worker listens, and only a program running as the server's own user can listen on it beside the
  workers; such a program could take its connections: run the server as a user that runs nothing
  else ([Server operations](../concepts/server-operations/)).
- PostgreSQL keeps each vault's values and fakes sealed with the identity's key, and beside each word
  of them a keyed hash and a print: a 64-bit fingerprint under a key derived from the identity's own,
  which the instances hold in memory to find a text's values. A reader of the database learns no word
  from them, but sees which rows of one identity share a word, how many do, and, from the change
  counts on the rows, which rows changed and in what order: a print is not encryption. Two words can
  share a print, so every value or fake a print points to is decrypted and compared with the text
  before it masks or restores anything.
- What Valkey holds and carries for a vault is ids, kinds, counts and sealed data: no value, fake,
  word or print in clear, and no keyed hash of the vault. Tests check this on everything the instances
  send Valkey while they mask, restore and forget values for an API key and a person, make a vault's
  prints again and send their beats, and on the logs. Its messages are signed, which says who sent
  them and keeps nothing secret; what must stay secret is sealed. The instances' beats carry numbers,
  booleans and the version, never an identity.

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting on the
[Latet repository](https://github.com/Latet-AI/latet/security).
