---
title: Latet on a server
description: Spaces, storage, shared settings and the trust boundary of a Latet server.
---

A Latet server receives protected requests from connected agents. In gateway mode it
masks requests before forwarding them to the model provider and restores the protected
return path; recognized Claude Code requests use the plugin and verify-only boundary
below. Original data can reach the Latet server. Using a server changes who must be trusted;
it does not make detection infallible or protect traffic that never reaches Latet.

## Connected clients

The computer must use the server route and keep its connection and credential bindings
private. Server-side masking covers gateway clients. Claude Code also needs its plugin:
on the supported connected Windows terminal, the private helper binding and trusted
settings select the server bridge. The helper's personal token travels through stdin;
the metadata binding is not a token store. An unsafe or missing binding stops that path.

For recognized Claude requests, the plugin masks tool descriptions, and the server's final
check reads the descriptions, parameter schemas and examples of the tools too: a value left in
clear in them stops the request. Request markers do not prove the plugin ran.
Read the [protection scope](../protection-scope/) for this narrow exception and the
separate output-schema checks. [Connect a computer](../../getting-started/server/)
covers apply, diagnostics, identity resend and disconnection.

If Latet is turned off in a folder, a request an instance receives for it before the plugin has told the server
so is masked as if Latet were on: it fails safe.

### A computer's token and key

When a computer connects, the server gives it two secrets, each shown once. The **token** goes to the
agents: Claude Code holds it in its settings and environment (`LATET_BRIDGE_TOKEN`), where every command
it runs can read it. From anywhere the server is reached, the token opens the plugin's bridge and the
space's proxy (whoever holds it can have texts masked in the space and the fakes they hold restored), says
whose it is and revokes itself. The **computer key** stays in the computer's
credential store, or in the private token file, and no agent is given it: the server asks for it as well
before it gives a sign-in link to the dashboard or adds to the person's identity, so the token alone never
opens the dashboard, where every original can be revealed, and never lowers the person's protection: the
only change it can make to their settings is adding a destination for an address, which lowers nothing.
The key stops a token that leaked (from the environment, the settings, a log or one `curl`) from opening
the dashboard; it does not stop a command written to read both from the credential store.
`latet dashboard` and `latet identity send` refuse to run inside an agent on a connected computer, and
`latet disconnect` forgets both.

### What stays on the computer

- **A repository's `latet.yaml` is not applied.** The server reads none of the computer's files: what a
  team shares in its project file (a stricter profile, its terms and recognizers) does not reach the
  requests of a connected person. In such a project `latet doctor` and `latet claude` say so. Set it in
  your dashboard: import the project's `latet.yaml` on **Rules** with **Import rules**.
- **The check of CLAUDE.md files**, which Claude Code gives its auto mode reviewer, runs on the
  computer, in `latet doctor`.
- **Claude Code through a server needs a Windows terminal** in this version. On Linux and macOS its
  plugin holds back every prompt, and Latet says so up front where it would apply it. Print mode
  (`claude -p`) is held back on every connected computer.

### Certificates and the agents' own connections

Each agent trusts the server's certificate through its own variable, which Latet sets: `NODE_EXTRA_CA_CERTS`
for Claude Code and OpenCode, `CODEX_CA_CERTIFICATE` for Codex. It adds to what the agent already trusts, and
the copy Latet writes keeps the certificates the person had named there, a company's authority for example.
A self-signed certificate reaches the agents only in the form `latet server certificate --make` gives it,
limited to the server's own name or address; a certificate from the company's authority works as it is.

When they start, the agents also call their own vendors, outside Latet: Claude Code `api.anthropic.com`, with its
API key, unless its non-essential traffic is turned off in its settings; Codex `chatgpt.com` and `api.github.com`
for its plugins; OpenCode the npm registry and GitHub. None of these calls carries the space's address, its route
key or the token. Where the server must be the only way to the models, block the model providers' hosts,
`api.anthropic.com` and `chatgpt.com` among them, and turn off Claude Code's non-essential traffic; Codex's
plugin listing then fails. For example:

```text
allow  latet.acme.lan:443                        # the Latet server
allow  api.github.com:443, github.com:443        # Codex's plugins and OpenCode's start-up, if wanted
allow  registry.npmjs.org:443                    # OpenCode's start-up, if wanted
deny   api.anthropic.com:443, chatgpt.com:443    # the models only through the server
deny   every other host of the AI providers
```

## Spaces and instances

Each person and each API key has a separate space, with its own vault, history and settings.
The computers of one person share that space. An API key represents a program, has no
personal dashboard and gets its settings from the administrator.

An instance is one running Latet server process. Several instances can serve the same
public HTTPS address behind a load balancer, using the same PostgreSQL database, Valkey
and master key, and one machine can run several of them, called workers. PostgreSQL holds
durable state; Valkey coordinates short-lived state. Requests do not need sticky sessions.
Adding instances does not create separate copies of a person's space. See
[Server operations](../server-operations/) for service requirements.

A person's vault is kept in PostgreSQL, as an API key's is. An instance that serves the person
holds it whole in memory when it has 35,000 values or fewer as the space is built; past that, it
holds the values the person used last, the prints of the vault's words and every value no word of a
text finds, and finds the others in PostgreSQL as a text needs them. Before each request it reads
in PostgreSQL what the other instances changed, so a value kept or forgotten on one instance before a
request starts is seen by that request on any other. A person whose vault holds values kept before
Latet 0.10.0 is served as 0.10.0 served them until their space is built again after their words are
made: their space holds their whole vault in memory, whatever its size, and reads no change counter, so a
value another instance keeps reaches it by its message, or, when the message is lost, by the beat's
next check.

## What the server stores

The values and surrogates in a vault, recorded text and images, and a space's settings
are encrypted with its identity key. That key is encrypted with the server's master key;
shared settings are encrypted with the master key. Keep the master key separate from
database backups. Without the matching key, encrypted data cannot be recovered.

Some metadata remains readable in PostgreSQL: identity names and email addresses,
external identifiers, token labels, permissions and times, vault rule names, counters and times, and
administration log actors, actions, targets, identifiers, counts and client addresses.
History project and conversation identifiers use keyed hashes. Every vault, a person's and an API
key's, also keeps the words of its values and fakes as keyed hashes, which find them in a text, and
beside each word its print, a 64-bit fingerprint under a key derived from the identity's own, which
the instances hold in memory, with the count of the change that wrote the row last. A hash or a print
shows no word: a database reader sees which rows of one identity share a word, how many do, and from
the counts which rows changed and in what order. Another identity's prints of the same word differ.
An API key's history rows and its local reviewer's remembered answers keep keyed hashes of the
vault's entries and values they name, so that a forget finds them: a database reader can tell which
rows name the same entry or value, never which value it is. A person's rows keep none.
Every vault keeps the keyed hash of each fake it retired (a forgotten value's, or one given anew), so
that no other value is given it: it shows how many fakes were retired, never which. Valkey uses keyed names, encrypted sensitive payloads and signed
coordination messages.

Since Latet 0.18.0 every vault also keeps loose keys, by which a checked unmask and an agent's
conversation find a fake that a model wrote in another layout
([restoring answers](../restoring-answers/)). For each entry of a phone number, an IBAN, a card
number, a VAT number or a national ID: the keyed hashes of the letters and digits of its fake and of
its value, in order, and of a phone number's national number, without its country code, each where
it holds a digit; a fake's row also keeps the keyed hash of its value's letters and digits, so that
two entries of one value in two layouts read as one. For each person: the keyed hash of each word of
3 letters or more of the fake, never of the value. Each kind of key (a fake's or a value's, a whole
number or a national one, a part of a name) is hashed under a label of its own, so two kinds never
give one hash. A fake that leaves its entry (its value forgotten, or the fake given anew) keeps its
keys as retired rows of no entry, so that no new fake takes them. An entry whose keys cannot be made
(one that does not open, a person whose fake has no word of 3 letters or more, a fake and a value of
letters alone) has one row that no key gives, so that the count of the entries whose keys are made
can be complete. These rows hold no value and no fake. Each has its print, as a word's row has, under
a key of its own kind, with the count of the change that wrote it last: the instances hold the prints
in memory and ask PostgreSQL only for a key that has one. From the rows a database reader learns,
within one identity, which entries hold one number written in different layouts, which the hashes
of their words do not show; which persons' fakes share a first or a last name; how many keys each
entry has, and of which kinds, as each row's kind is in clear (a value's key of kind
`value-national` says its real phone number was written with `+` or `00`); how many fakes were retired with theirs; and from the counts, which rows changed and in
what order. The prints show no more than the hashes do. As with the words, the hashes and the prints
are made with a key of the identity's own: another identity's of the same number differ.

Encryption at rest does not hide originals from the running server or its operator.
Authorized dashboard views receive originals in the browser. An administrator can issue
a person's enrollment code and use it to access that person's dashboard; this operation
is recorded. An administrator can also configure a reviewer service that receives original
text. Trust the server administrators, the deployment operator and that reviewer accordingly.
Encryption and signatures do not prevent a database writer from restoring an older valid state.

Clearing recorded history removes this space's recorded exchanges, not its vault. It does
not erase backups, agent transcripts, provider records or copies already received by a browser.

## Shared settings and own rules

The shared settings are what the server needs to run, the same for every space: the
destinations requests may go to, the shared local reviewer, text recognition, the history and
its retention. Administrators set them. Protection rules (terms, recognizers, the profile,
policies and the rest) are each identity's own: people set theirs in their dashboard, and an
administrator sets an API key's with `latet server config --key` and `latet server rules --key`.

A team shares its rules by hand: one person exports them (**Export rules** on the dashboard's
**Rules** page, or `latet rules export` on a computer not connected to a server) and each person
imports the file in their own dashboard. [Export and import](../export-import/) describes the
file. Rules set for everyone, which nobody can lower, are the [locked rules](../../enterprise/locked-rules/)
of the Enterprise Edition of a server.

A shared change that reduces protection, such as a destination moved or the reviewer turned
off, waits for the person's approval. Until then, their previously approved, stricter settings
remain in use. Saving personal edits does not approve the waiting shared change, even if the
save contains the same item. A personal save cannot silently remove a destination set for
everyone.

An API key has nobody to approve such a change: it reaches the key's space at once, a change that
lowers protection too, so check what a change to the shared settings does to your programs before
you make it.

Distinguish these save outcomes:

| Result | What it means |
| --- | --- |
| `409 settings_stale` | The settings changed since the page read them; nothing from this save was kept. Reload before editing again. |
| `409 settings_change_waits` | The waiting change cannot be combined with the approved settings now; nothing from this save was kept. |
| `409 settings_saved_change_pending`, `saved: true` | Your edits were kept, but refreshing the waiting proposal failed. Reload and inspect the pending change; do not blindly repeat the save. |
| `409 settings_terms_too_long` | A term exceeds the accepted length; nothing from this save was kept. |

Other limits and storage failures can also refuse a save. An HTTP error alone is not
proof that nothing was written; keep the returned reason and any partial-save indication.

### A person's own destinations

A destination a person sets in their own settings never leads into the server's own network. An address that is
private, unique-local, carrier-grade NAT, loopback, link-local, multicast or reserved is refused, written as an
address or as a name that resolves to one; so are the IPv6 forms that carry an IPv4 address or lead to a gateway
(6to4, Teredo, NAT64 prefixes). On a network with NAT64 the server learns its prefixes as RFC 7050 describes, and
until it has, it reaches no IPv6 address a NAT64 could translate: a name that also has an IPv4 address goes there.
A name is resolved again when the server connects, and the request goes to an address that was checked: the first
that answers, in the order the system gave them (one with a connection still open first), the next tried only when
the connection to the one before failed, before anything of the request was sent. No proxy is used for these
destinations. Only an administrator, in the shared settings, sets a destination inside the network.

An IPv6-only server behind DNS64 on the well-known prefix therefore reaches no IPv4-only destination of a
person's own.

## A space's limits

- **Rules:** a person's own settings hold at most 500 recognizers, 500 field rules and 500 patterns of values
  never to mask, counted over the settings and all their projects. A save past them is refused.
- **Projects:** at most 200 for each person.
- **Values:** a value longer than 16,384 characters is redacted rather than replaced with a fake, and is never
  kept nor restored; a term holds 8,192 characters at most.
- **Memory:** an instance, and each worker, gives its spaces a fixed 2 GiB, and one space uses at most half of
  it, with up to an eighth of that half more for its detectors (128 MiB). A space at its share learns no new
  value: a request that brings one is stopped with words that say so, until values are forgotten in the
  dashboard, rules or projects are fewer, or the server has more. No other person's space is closed to make
  room. What the detectors take more never stops a value.
- **Statistics** count the latest 100,000 exchanges, and a person keeps their ten newest dashboard sessions.

## The protection boundary

Latet can inspect only the supported requests routed through it. If company policy requires
all model traffic to pass through the server, the network must prevent computers from
reaching model providers directly. Configure and maintain that restriction at the network
boundary; Latet does not install or enforce it. Arbitrary tool network traffic is outside
this guarantee.

[What is and isn't protected](../protection-scope/) describes detection, image and protocol
limits. Unsupported content may be refused or withheld on a protected server path; a
historical flag or an available provider endpoint does not establish support. A server
cannot read a connected computer's repository merely because a project appears in its
dashboard. The project information it has is information supplied to it.

For administration commands, start with [Administer a Latet server](../../getting-started/server/).
