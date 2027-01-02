---
title: Server administration
description: Administer a server from your own computer and keep its credentials private.
---

Run `latet server` in your own terminal. Commands that change administration refuse an agent;
`config get` and `rules export`, to the terminal or to a file, also refuse an agent because they can
print values in clear (an API key's terms, the reviewer's guidance).
Status, identity lists and the administration log contain no credentials.

Name the server and give its token at the hidden prompt:

```sh
latet server --server https://latet.acme.lan status
```

`status` lists every instance of the server that is alive, each worker of each machine on a line of its
own: its id, its worker number, whether it is ready, its memory and its vaults' indexes in MiB, its
spaces and its version; what an instance did not say is shown as unknown or left out, and one of a release
before 0.16.0, which cannot read `unknown_members: ask`, is told `stop it and start it with 0.16.0`. A
line of its own, `new request members:`,
says how a request member no request profile names yet, or a new value, is read for every identity:
`ask` (`unknown_members: ask`, where an identity's own settings may set `refuse`), `read and checked`
(`unknown_members: check`, where an identity's own settings may set `ask` or `refuse`), `refused for
every identity` where the company's policy locks `refuse`, or `cannot be said now` when the server cannot
read its shared settings or the policy at that moment ([New members and
values](../../getting-started/upgrading-to-0-11/#new-members-and-values)). Another, `new parts:`, says how
many cards wait, and of them how many for the administration (an API key's, which
`latet server new-parts list` shows) and for the people who control an API key. An instance of Latet 0.10 or
older says nothing of itself: when an instance of 0.11 answers, it lists one of 0.10 still alive by its
id, as Latet 0.10 or older; a server still on 0.10 answers with the instance that answered alone. Before
an upgrade, `latet server migrate` is the check: it changes no table while an instance of any version is
alive, one of 0.10 for 30 seconds after it stops, and says how many are alive and of which version. The
list comes from a bounded read of Valkey's keys: when that read was cut at its bound, `status` says
`instances: the list is partial, cut at its bound: an instance may be alive and not listed, and run
another release or edition`, and its answer's `instances_whole` is false (null when Valkey did not
answer).

On the server's machine, `latet server run --workers N` starts N instances, the workers, on the one
port, each a process of its own; `LATET_SERVER_WORKERS` or `workers` in `server.yaml` gives the same,
and `--workers` wins over both, the variable over the file. From 1 to 64, one by default. More than
one needs Linux or the container image: on Windows `latet server run` refuses them, and the Windows
service runs one ([several instances on one machine](../../concepts/server-operations/#several-instances-on-one-machine)).

Or use `--admin-token-file FILE`: a private UTF-8 file holding the token alone, or a
`{"url": "https://latet.acme.lan", "token": "<administration token>"}` record.
A record is accepted only for its server. On POSIX use `chmod 600 FILE` (or `0400` for the
account running a container), in a folder of yours or root's that other users cannot write; on
macOS a folder of yours must also be closed to them (`chmod 700`), and no entry of the folder's
access list may let another account in. On Windows the file and
its folder must allow only your account, SYSTEM and Administrators; follow the `icacls` fix
the command prints. `--admin-token-file -` reads one line from standard input.

On a computer where agents run, keep administration tokens out of shell profiles and the
account's environment: processes of the same user can read another process's environment.
`LATET_SERVER_ADMIN_TOKEN` is for a CI or container secret store, paired with
`LATET_SERVER_URL`; it is never sent to a different server.

`keys add`, `keys add-token`, `keys rotate` and `admin-token issue` accept `--out FILE`: the new private
file receives the secret and the command prints only its id and file. Never put a code, key or
administration token in a ticket, shared channel or agent conversation. A person's one-time
code lets whoever uses it connect a computer as that person and open their dashboard; issuing it is recorded.

Use `admin-token issue --label "Daniel's laptop" --days 30` for a token with an end date.
A `--never` token needs a label and can do everything an administrator can until revoked:
people and their codes, API keys, shared settings and administration tokens. A token issues others
that end no later than itself, so only a token that never expires can issue another that never
expires; on the server's machine, `latet server init --new-admin-token --never` makes one. Keep this
token apart, used only to issue others. A CI holding one gives that authority, for good, to whoever can
change its jobs; give CI a token with `--days` and issue it again before it ends.

Removals ask at your terminal even with `--yes`; scripts need `--yes`.
`config reset` replaces only a shared settings row the server cannot open, after confirmation.
`config get` and `rules export` can print values in clear: keep their output private.
`log verify` prints the chain's head; keep a copy elsewhere and compare it next time:
removing entries from the end leaves the remaining chain whole.

## Who administers, and losing a token

**The administrator is whoever holds an administration token.** There is no administrator account:
`latet server init` prints the first token to whoever initializes the server, and each token can issue
others. A token is not a person: the administration log names the token that did each thing
(`admin:a_3fk7…`), and an administrator needs no space of their own on the server, though they can be
added as a person like anyone else. Every administration token can do everything, in either
edition. With the Enterprise Edition, people of the company can be given roles in the dashboard, such as an auditor who
reads the reports and the administration log and changes nothing.

A token issued without `--days` or `--never` ends after `admin_token_days` (90 days unless the
server's settings say otherwise), or earlier when the token that issued it ends first; one with
`--days` ends after those days. Such a token, forgotten, stops working by itself. A `--never` token
works until it is revoked: list the tokens now and then with `admin-token list`, and revoke the ones
nobody uses.

**A token lost, with another one left:** from any computer, list them, revoke the lost one and issue
a new one:

```sh
latet server --server https://latet.acme.lan admin-token list
latet server --server https://latet.acme.lan admin-token revoke a_3fk7qz2mwd
latet server --server https://latet.acme.lan admin-token issue --label "Marco" --out marco.token
```

Without `--days`, the new token lasts the server's default, cut at the end of the token that issues
it. A token with `--days` cannot end after the token that issues it: the server refuses it, and
`admin-token list` shows when each token ends.

**No token left**, all lost or past their end: where the server's settings, its master key and its
database can be reached, `latet server init --new-admin-token` issues a new one (with `--never`, a
spare kept apart). In the Compose deployment, run the initialization's `docker run` from
[Server operations](../../concepts/server-operations/) again, ending in
`server init --new-admin-token`, with Docker's logging off as before. As there, a person runs
it, in a terminal of their own, never an AI agent: whoever runs it holds the new token, and inside
a container Latet's guard against agents cannot see who runs it. Revoke the lost ones afterwards,
if they have not ended. People, API keys, settings, vaults and history are unchanged
either way.

**A token that leaked**: revoke it at once from another token, then read what it did:

```sh
latet server --server https://latet.acme.lan log --actor admin:a_3fk7qz2mwd --since 30d
```

Losing the **master key** is worse than losing a token: it seals every space's key, and without it
no vault can be read again. Keep a copy apart from the database's backups, as
[Server operations](../../concepts/server-operations/) says.

## Forgetting values of an API key

When a person asks that their data leave an API key's vault, `keys forget` takes their values out of
it, with what the key's conversations and history keep of them, on every instance once the calls
already running there end:

```sh
latet server --server https://latet.acme.lan keys forget "Shop" --file erasure.txt
```

The file holds one value a line, in UTF-8; without `--file`, type the values in your terminal, an
empty line ending them. A value is never taken from the command line, which the shell keeps in its
history, and the command refuses an agent, as `config get` does. It asks before it sends them, at
your terminal even with `--yes`; a script needs `--yes`. Each value is found exactly as written: list
every form that should go, and an address's company domain too, which the vault keeps as a value of
its own. Each call, of 1,000 values at most, is a `key.forgotten` entry with how many values were
asked, forgotten and not in the vault, never a value. It works on a disabled key as well. An
application does the same with a token given `--forget` (`keys add-token "Shop" erasure --forget`),
which no other permission brings: see [forgetting values](../../applications/forget/).

## New parts of an API key

A program with an API key cannot approve what its requests carry that Latet does not know yet
([New members and values](../../getting-started/upgrading-to-0-11/#new-members-and-values)). Without
a license that lists `approvals` (Latet Enterprise), and for a key nobody controls, its cards wait for
the administration, which decides them from any computer:

```sh
latet server --server https://latet.acme.lan new-parts list --key "Shop"
latet server --server https://latet.acme.lan new-parts approve c3f1a9e2b70 --part 0
latet server --server https://latet.acme.lan new-parts approve c08d4b6a1e2 --any-text 1
latet server --server https://latet.acme.lan new-parts approved --key "Shop"
latet server --server https://latet.acme.lan new-parts revoke a7c2e91f0b3
```

`list` shows each card by kind, place and counts, never a value nor a new field's name: the
administration decides by those alone. `approve` and `refuse` decide a card whole, or one part for
each `--part`; an approval lets that key alone through, for 90 days at most, and a refusal refuses
the key's requests that carry it for 30 days. `--any-text` approves a new field holding a text (the
list says *a new field, a text*) for any text there: from then on whatever text the key sends at
that place passes, each value still read by every detector; the approval keeps no value, and is
listed as *any text*. `approved` lists the keys' approvals, newest first, with their state (`in
use`, or `now known to Latet` once a release of Latet knows the part), and `revoke` takes one away
at once, on every instance. Disabling a key leaves its approvals as they are, and `revoke` works on a
disabled key too, without enabling it again. Deciding and revoking refuse an agent, and each is in
the administration log (`approval.new_part`, `approval.new_part.revoked`). With a license that lists
`approvals`, a key that people control sends its cards to them, and under central approvals to the
security team.

## Reading the administration log

`latet server log --limit 100000 --json` reads successive pages, newest timestamp first,
then highest id when timestamps match. `--limit` accepts at most 1,000,000 entries. Each
request asks for at most 10,000; a shorter page can still have a continuation because pages
also have a byte limit. JSON output contains only entries, one per line; notices go to stderr.

`--since` includes its boundary and `--until` excludes it. `--actor` selects one identity or
administration token; `--action` selects an action, or a literal prefix ending in `*`.
Actions name what changed (`person.added`, `code.issued`, `token.added`, `token.revoked`, `key.rotated`,
`key.updated`, `settings.changed`, `shared.changed`, `admin-token.issued`, `admin-token.revoked`), and reads are
recorded under the call's name (`status.read`, `log.read`): `--action 'admin-token.*'` selects every
change of the administration tokens.

Two actions record how a request member no request profile names yet, or a new value, is read
(`unknown_members`), never a folder or a member's name. `setting.defaulted` is written once for the
server, by `server`, at the first start of a release that changed the default: its target
`unknown_members`, the value every identity moved to, and the version (`check` at 0.15.0's,
`{"value": "ask", "version": "0.16.0"}` at 0.16.0's). `setting.loosened` is an approval that moves a
person's or an API key's settings down from `refuse` to `ask`, or to `check`: the setting, the value,
the kind of its scope (`identity` when the settings themselves move, `project` when a project stops
refusing or asking) and how many projects; its actor is the identity whose change it is, or the person
who decided it for them. The administration's own save of an API key's settings is
`settings.changed`, as before.

Six actions concern what requests carried that Latet did not know yet, by kinds and places alone,
never a value nor a new field's name or place. `approval.new_part` is an approval of a card's part,
or its renewal: the approval's id, its kind, its place, its destination's name, its request profile,
its scope, who issued it, the decision (`approve`, `renew`) and `any_text` for one approved for any
text at a new field's place; its actor is whoever decided (a person, or the administration's token
for an API key's card). `approval.new_part.revoked` is a revoke, by whoever revoked it.
`approval.new_part.declared` is an approval a release of Latet made unneeded, written at its first
start by `server`, with the release that declared it (`since`). `approval.new_part.met_full` has as
its target a person or an API key whose record of who met each new part closed past its bounds
(Latet Enterprise), and is written by `server` with nothing else: until 30 days after the last
request past those bounds, the [requesters' rule](../../enterprise/approvals/#who-may-decide) counts
that person or key as having met every new part, but only to find the decider among a part's
requesters: for a part they did not meet, they are never one of the two other people a decider who
met it needs. `approval.new_part.met_reopened` is that record reopened with
`latet server approvals reopen`: its actor the administration token, its target the person or key,
with when their closed record was to end (`until`, `null` where it was not closed) and how many rows
the record holds for them (`rows`), never a part. `approval.opened`, of kind `new-parts`, is someone
of the security team opening a company card's values (Latet Enterprise): the card (`item`) and the
route, once an hour at most for each decider and card.

An API key's tokens are named by their id, never by their secret or their name: `token.added` gives
the new token and its permissions, `key.rotated` the token that stands (`token`) and the one it
replaced (`replaced`), and `key.updated` a change such as the key's vault limit (`vault_limit`) or
whether it checks every unmask (`check_every_unmask`, `true` or `false`), with the fields it changed
(`fields`). `apps.unmasked` is an unmask through the [applications API](../apps-api/): the token, how
many texts and how many values it restored, and for a checked unmask also how many texts came with
`shown`, values were restored from another layout (`loose`), parts of names came back alone
(`restored_parts`), places were listed in `unrestored`, texts were `not-checked` and texts had
`shown_mismatch`; never a text or a value. `--action apps.unmasked` lists who unmasked, and when.
`key.forgotten` and `apps.forgotten` are values taken out of an API key's vault, by `keys forget` and
through the applications API: how many values were asked, forgotten and not in
the vault, and for the API the token, never a value.

To resume, pass the printed log cursor with `--cursor` and exactly the same original filters.
Use absolute dates or exact epoch seconds when you need to resume later: a relative time such
as `7d` changes between invocations. Never replace `--until` with a rounded time from the
plain output. A cursor is a position, not a credential or proof that the log is unchanged.

Each invocation is bounded by 1,000 page requests, 128 MiB of received bodies including retry
responses, 128 MiB of rendered UTF-8 output, and 300 seconds of retrieval and processing.
Escaped JSON can be larger than the received body. Pages are validated and rendered before
printing; a page that cannot fit is not partly printed. These time checks cannot interrupt
an operating-system output pipe that is blocked.

A budget stop, invalid page or server failure exits nonzero, reports how many entries were
printed and says that retrieval is incomplete. A validated resume cursor, when available,
points after the last printed page. If the first page exceeds the output budget, request
fewer rows. A server refusal such as `log_entry_too_large` does not skip the offending row.
Reaching your requested row limit is a normal stop; the notice says when a continuation remains.

The first page fixes an insertion ceiling: later entries, even with earlier timestamps, do
not join that traversal. Retention or deletion can still remove unread entries. Exhaustion
only means that no more matching rows were visible to those reads; it is not an immutable
export or a chain check. Use `log verify` separately, retaining its missing-tail limitation above.

Latet Enterprise's term sync records four actions, with the names of sources and counts, never a term or a secret:

| Action | What it records |
| --- | --- |
| `terms.source.changed` | Term sync's sources were set (`added`, `removed`, `changed`: their names; `fields`: the fields that changed in each, never their values) |
| `terms.secret.changed` | A source's secret was set or removed (`saved`, `removed`: the sources' names) |
| `terms.removed` | Terms no longer in their source were removed (`count`, `by_type`, `source`; `unreadable` when they were those no key of the server opens and no source gives any more) |
| `terms.sync.asked` | A sync was asked for (`source`: its name, or none for every source) |

## Unread image metrics

`latet_ocr_unread_total{reason}` counts terminal unread OCR image occurrences on each
server instance, both when a checked request is refused and when a rewritten image is
withheld. Its only label is `reason`, with five normal values:

| Reason | Meaning |
| --- | --- |
| `busy` | The identity, reader or pool could not admit the image within its wait or queue bound. |
| `too_long` | Reading exceeded its time budget. |
| `too_many_tiles` | The image needed more tiles than OCR permits. |
| `too_wide` | A text line exceeded the recognizer's width bound. |
| `unavailable` | OCR was loading, failed to load, or encountered another handled execution failure. |

A later occurrence of the same original image counts again when it receives a cached OCR
failure. The counter measures unsuccessful image occurrences, not model calls, with one
exception: a request or WebSocket turn refused before any of its images is read, because
the text recognition is not available, counts `unavailable` once, however many images it
carries. Internal retries, tiles, batches and reader repairs without a submitted image
add nothing. Successful OCR, manual withholding, decoding or pixel-policy failures, OCR
off or uninstalled, exact replay of Latet's own painted image or placeholder, and a
computer's local OCR are excluded. Final checks of the same work do not count again. No
label contains image content, a path or an identity.
