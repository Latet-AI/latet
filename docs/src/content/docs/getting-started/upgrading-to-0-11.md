---
title: Upgrading to 0.11
description: What Latet 0.11 refuses that 0.10 sent, what to check before you upgrade, and how to go back.
---

Latet 0.11.0 reads every part of a request before it sends it: the path, the query parameters, the
headers and the body. A request with a part that Latet neither inspects nor lets through by a rule or
an exception you approved is not sent. An empty body is no longer enough to let a request through.
The credentials your provider needs, and the parts a provider signs, keep their own rules. This is
the same on your computer and on a Latet server.

So a call that 0.10 sent without reading it may be refused now. This page lists what changes, what
`latet doctor` checks for you before and after the upgrade, and what to do for each case.

## What 0.11 refuses that 0.10 sent

**Calls without a body.** Listing the models and reading one model pass on every provider Latet
knows: Anthropic, OpenAI, OpenRouter, ChatGPT (Codex's model list), Gemini, and Bedrock's inference
profiles. Their query parameters are read too (`limit`, `after_id`, `pageToken`, `maxResults`...).
Any other call is refused: files and uploads, batches, audio, image generation, moderations,
reading or deleting a stored response, reading a Gemini cache, an account's endpoints. The agent is
told so, and nothing is sent:

```text
Latet: request envelope refused (envelope-route): route /{destination}/{unsupported-route}; this version of Latet does not support this call, so change the agent or its settings so that it does not make it. Nothing was sent; run `latet dashboard` to see where it was
```

An exception names a header, a query parameter or a member of the body, never a whole route: in
0.11.0 no exception lets one of these calls through. Change the agent's settings so that it does not
make the call, or make it without Latet, to the provider's own address, knowing that Latet does not
see what it sends.

**Query parameters.** A query parameter no profile names is refused, naming it to the agent, never
its value:

```text
Latet: request envelope refused (envelope-query-unknown): query parameter drift. Nothing was sent; run `latet dashboard` to see where it was
```

**Headers.** Each header is read by a rule of its own: a credential is sent as it came and never
logged; an agent's own header is held to the form its agent sends (a session id must be a UUID, for
example); a header that can hold free text, such as `user-agent`, passes the final check. A header
no profile names is refused, naming it to the agent, never its value:

```text
Latet: request envelope refused (envelope-header-unknown): header x-team. Nothing was sent; run `latet dashboard` to see where it was
```

On a request Latet only checks (Claude Code, Bedrock, Vertex), the headers Claude Code adds as it
gains new capabilities are let through, as its gateway guide asks: a new `anthropic-*` header, or an
`anthropic-beta` value of a new form, passes once the final check has read it, shown as *checked
only* in the dashboard, and a new `x-claude-code-*` header is taken off. Up to eight such
`anthropic-*` headers pass, each named with lowercase letters, digits and dashes, at most 48 after
`anthropic-` and no word between its dashes longer than 16, its value 1 to 1,024 printable
characters; a secret or a value of yours in one is still refused. On a request Latet rewrites,
such as an Anthropic SDK's, they are refused as any other header no profile names.

Some headers are taken off instead: the SDKs' telemetry and tracing headers, and a few of the
agents' own that can carry free text. [Headers Latet takes off](#headers-latet-takes-off) lists
them.

**Members of the body.** Every member of a request's body is read under its profile: masked, checked
by the final check, or held to the form the provider gives it (a model's id, a tool call's id, a
setting). In 0.11 a member no profile named was refused, saying where it is (`top-level`, `message
content block`, `tool definition`...), never its name or value:

```text
Latet: request body refused (unknown member in top-level). Nothing was sent; run `latet dashboard` to see where it was
```

Since 0.15.0 such a member is read whole and checked, and since 0.16.0 the request then waits until
you approve the member, or passes as it came under `unknown_members: check`, when nothing in it would
be masked and it names nothing the provider acts on: see [New members and values](#new-members-and-values).
It is still refused, with the same words, when it names a file, an address, a stored conversation or
a model, holds encoded content, or carries more than short tokens inside a provider's own item; and
with `unknown_members: refuse` it is refused as in 0.11.

An [exact exception](#approving-an-exact-exception) can name a refused member by its JSON pointer,
except where none can reach it: inside a provider's own item (`provider item`: thinking, reasoning),
in an image's source (`inline image`), and in any WebSocket frame. The agent is told the same words;
the dashboard records the refusal as `body-unknown-member-no-exception` instead of
`body-unknown-member`, and says *Its body held a member that no request profile names, where no
exception can reach it (inside a provider's item, an image's source, or a WebSocket turn).*

A request Latet only checks (Claude Code, Bedrock, Vertex) is never rewritten, so one more rule
applies there: under `unknown_members: check`, a new member whose value is a text or a list of texts
passes once the final check has read its name and its text, and the dashboard shows it as *checked
only*; under `ask` it waits for your approval, and under `refuse` it is refused. A nested or other new
member is read as [New members and values](#new-members-and-values) says. Codex's `client_metadata`, which
repeats the repository's path and remotes, is taken out of the request before it is masked.

**What the provider gave back.** The model's thinking signatures, encrypted reasoning, compactions
and web search results come back in every turn. They pass because Latet saw them come from the
provider in that conversation. Where it did not (a computer's daemon restarted, say), a built-in rule
lets the provider's own encrypted fields through, only in the model's turns and only to the
provider's own address; the dashboard shows them as *allowed by rule*. A conversation through a
[company gateway](#conversations-through-a-company-gateway) has no such rule.

**Images and documents.** An image is sent only once Latet has read its text. Without text
recognition, a request that carries an image is refused, with words that say to run
`latet ocr install` and to start a new conversation, since the image stays in its history.
`images: allow` no longer sends an image Latet did not read. PDFs and other documents, audio, and
images given by their address are refused, whatever `images` says. On a request Latet only checks
(Claude Code, Bedrock, Vertex) every byte of an image is accounted for, and a phone photo with a
location, a camera's maker notes, a thumbnail or a second image inside it (a depth map, the video
of a motion photo) is refused: see [Photos and their metadata](../../concepts/images/#photos-and-their-metadata).
An original WebP image is refused there too: export it as PNG. Requests Latet rewrites (Codex and
the others) send images written anew, without their metadata, and see no such refusal.

**A project where Latet is off** sends nothing: see [below](#a-project-where-latet-is-off).
**`latet serve --passthrough`** is gone: the flag stays hidden through 0.11, and exits at once with
a message, so a service that still names it stops where you can see it. Take it out of the service's
command, or of the script that starts Latet.

**A folder named by a request only adds protection:** see
[Folders a request names](#folders-a-request-names).

## Headers Latet takes off

Latet takes these headers off a request before it sends it, whichever agent sent them:

| Where | Headers |
| --- | --- |
| Every request: the SDKs' telemetry and tracing | `x-stainless-*`, `x-datadog-*`, `x-b3-*`, `traceparent`, `tracestate`, `baggage` |
| Claude Code, in Anthropic's format (Anthropic, Bedrock, Vertex, a company gateway) | `x-claude-code-agent-id` and `x-claude-code-parent-agent-id`, a subagent's ids, which can carry its name; `x-claude-remote-session-id`, `x-claude-remote-container-id`, `x-claude-remote-session-origin` and `x-client-app`, which Claude Code copies from its environment; `x-claude-code-prev-tool-durations`, a gateway hint that names the tools that ran (an MCP server's own names among them); any other `x-claude-code-*` header, one Latet does not name yet |
| Bedrock: the AWS SDK | `amz-sdk-*`, `x-amz-user-agent` |
| Gemini: Google's client library | `x-goog-api-client` |
| Codex, in OpenAI's format and ChatGPT's | `x-codex-turn-metadata`, which holds your repository's path, remotes and commit; `x-openai-subagent`, a subagent's kind or free label; `x-codex-exclude` and `x-codex-exclude-stream-fields`, by which Codex asks the provider to leave fields out of its answer |

Latet's own `x-latet-*` headers never reach a provider either. A credential is never taken off. On a request
Latet only checks (Claude Code, Bedrock, Vertex), the body leaves byte for byte: these headers are
the only change. Codex's `client_metadata`, the body's copy of `x-codex-turn-metadata`, is taken out
of the body of a request Latet rewrites.

Each exchange in the dashboard counts the headers and body members taken off it. When the provider
answers `401` or `403` to a request that had some taken off, the agent is told so, and the exchange
says the header may be one the provider needs:

```text
Latet: the provider answered 401 after Latet removed 2 SDK/tracing headers
```

## New members and values

A new version of an agent often sends something Latet does not know yet: a member of its requests that
no request profile names (a mode, a flag, a setting of its own), or a new value of a member Latet
knows: a control value outside its list (`"effort": "ultra"`), an ID or a cache key of a new form
(`at_` followed by a UUID), or a model Latet does not know yet in a family it reads (`gpt-6.3-sol`).
Before 0.15.0 Latet refused such a request until a release of Latet named what was new; 0.15.0 read a
new member and sent it once checked. Since 0.16.0 a request that carries something new is read as
before, then waits until you approve what is new in it: `unknown_members: ask`, the default.

Under `ask` and `check`, Latet reads a new member whole, every name and every value inside it, and a
new value with its key, and checks them as strictly as a text it masks, on every request: those Latet
only checks (Claude Code, Bedrock, Vertex) and those it rewrites (Codex, OpenCode, Gemini CLI, Hermes
Agent, the SDKs). What is new is never masked: it leaves as it came, or the request stops. Then:

| Mode | Something new, read and found clean |
| --- | --- |
| `ask`, the default | The request waits, and nothing of it is sent, until you approve what is new in it. Approved, it passes, read and checked on every request. |
| `check` | It passes once read and checked, as in 0.15.0, save a new model, which waits for your approval as under `ask`. |
| `refuse` | The request is refused, and nothing waits for an approval. |

**What can be approved, or passes under `check`:** a member of control values, such as
`{"mode": "compact", "level": 2, "on": true}`: a mode, a flag, a number, a short token, or an object or
a list of them; a new control value, ID form, cache key form or model.

**What still stops the request,** in every mode and with no approval that can let it through, with
the words and the codes of 0.11, wherever it is in the member:

- a web address or any other URI, a `data:` one included, or the id of a file, a conversation, a
  stored response or another resource the provider keeps (`file-…`, `conv_…`, `resp_…`, `gs://…`);
- a name that says it holds something the provider would act on, such as a file, an attachment, an
  image, a document, a web address, a server, an MCP server, a container, a conversation, a cache or
  a model;
- encoded content: a run of 64 characters of base64 or more that mixes digits, capitals and small
  letters, or of 48 hexadecimal digits;
- a number that is not finite, or more than Latet reads of one request;
- more than Latet reads of one request's new members: a name of more than 256 characters, more than
  4,096 different texts in all (each name and each value, a value once more for each field it stands
  in), more than 256 KiB of those texts, or members the local name model cannot read in the 5
  seconds it has for a document;
- inside a provider's own item (thinking, reasoning, a web search's results, an image's source),
  anything but short tokens: free text, a key or a value of more than 64 letters, digits, `_`, `.`,
  `:` or `-`, or more than 32 values or 2,048 bytes in all;
- a sensitive value: anything your rules would mask or redact in a text (a secret, a name, an e-mail
  address, a phone number, a value one of your field rules names, by its key or its path), or a
  value your vault holds. The request stops as it does for such a value in any other text, and the
  dashboard names the value's kind, *New request member*, never the member's name.

A text of such a member that left once passes again in the same conversation, as text sent before
does, even after Latet learns a value it holds: a conversation is never stuck on it. That never ends
the wait of something no longer approved. In the dashboard, an exchange lists among what let it
through *a field no request profile names yet, read and checked* (under `check`), *a new value you
approved* or *a new value your security team approved*. A member's name is never recorded, logged or
shown, save on its card.

### Approving what is new

A request that waits tells the agent so, in words written for you, not for the agent, with a count
alone, never a name or a value:

```text
Latet stopped this request: Codex sent 2 things this version of Latet does not know yet, and nothing was sent. You can review them in Latet's dashboard, under Approvals.
```

Its card waits on **Approvals**, under *New in requests*. A card is the exact set of new things one
request carried, to one destination with one request profile; the requests that carry the same set
join it, and the card says how many people and requests met each thing. For each one it shows its
kind (*a new value*, *a new ID form*, *a new cache key form*, *a new model*, *a new field*), its
place in the request (`/reasoning/effort`) and what was sent:

- a value made of lowercase words and numbers (`ultra`, `gpt-6.3-sol`), as it is;
- an ID or a cache key by its form (`trc_` followed by 24 letters and digits), with an example cut
  short;
- anything else by its kind and length (*a text of 41 characters, checked, nothing found*), and a
  number as *a number, checked*.

Each value is checked again with your rules and your vault when the card is shown and when you
decide: one a detector stops now leaves the card, and its request stays refused. With
`history: off`, a card shows kinds and places alone. Under `ask`, a new field whose name is anything
but letters, digits, `_`, `.`, `:` and `-` gets no card: its request is refused, as a new member was
before 0.15.0, and only an [exact exception](#approving-an-exact-exception) written by hand lets it
through, where one can reach it.

- **Approve all**, or **Approve** one part: the agent's next try is no longer stopped for it. What
  you did not approve waits again the next time a request carries it.
- **Approve any text here**, beside a new field whose value is a text: any text at that place passes
  from then on, as under an exception typed `string` written by hand, and every detector still reads
  each value on every request. A field whose short value changes with each request is approved once
  this way. A new value of a field Latet knows, an ID, a cache key and a model are approved by their
  value alone.
- **Refuse:** for 30 days, a request that carries it is refused, its agent told it was refused, and
  nothing waits for you. Under *Refused*, **Ask again**, once, has the next request that carries it
  wait for you again.

An approval lets through exactly what its card showed: a value by its value, an ID or a cache key by
its form, a model by its name, a new field by its place, the kind of its value and its value where
the card showed one, a value the card could not show (a long text, a number) by its kind alone, and
any text at a new field's place where you chose **Approve any text here**, which keeps no value;
every detector reads each value on every request. A new field whose value changes with each request
therefore waits again at each new value, unless you approve any text there ([What it does not
cover](#what-it-does-not-cover)). It applies to one
destination and one request profile, in every project of yours, over HTTP and in a Codex turn over a
WebSocket alike, for 90 days at most, and it is never written into your settings. **Protected
agents** lists the approvals under *Approved new values*, where **Revoke** takes one away from the
next request on, and **Renew** makes one last 90 days from then. When a release of Latet learns what
an approval let through, the approval says *Now known to Latet*: it lets nothing through any more,
since Latet knows the thing itself, and it leaves the list 30 days later. An approval whose place a
new revision of the request profile moved says *Needs approval again (profile revised)*, and a
request that carries it waits again. You hold 128 approvals at most: past them, revoke some first.

Approving needs you: a card is decided only in the dashboard, which a computer opens with
`latet dashboard` and a server with your sign-in, never with an agent's launch key, and the agent's
words name no command it could run. On a computer an agent runs as you, though, and could open the
dashboard through Latet's local interface: see [Security](../../security/#out-of-scope).

Cards are bounded, so that an agent that sends something new in every request cannot fill the page:
16 of your cards wait at once, the oldest leaving when another opens, and you open 12 new ones an hour
at most; with Latet Enterprise, the company holds 512, and while they are full your oldest leaves even
before you hold 16. A card nobody decides ends by itself 30 days after it opened, however many requests
joined it since, and approves nothing: the next request that carries what it held opens a new card,
one of the hour's 12. Past these bounds the request is refused, and its agent is told why: past the
hour's 12, *Too many new things have been held for review in the last hour*, so retry in an hour,
since deciding the cards that wait does not lift it; with the company's cards full of other people's,
*Too many new things are waiting*, until some are decided or end; with more than 64 new things in one
request, *One request can hold at most 64 new things for review*, so split the work into smaller
requests. `latet doctor` says how many cards wait, with a warning while one does.

On a Latet server each person decides their own cards in their dashboard, for their own requests. With
Latet Enterprise and [central approvals](../../enterprise/approvals/#new-in-requests), the security
team decides them instead, and one approval lets every person and API key of the server through. An
API key's cards wait for the people who control it, or for the server's administration, which
decides them with `latet server new-parts`.

### Choosing another mode

In `config.yaml`:

```yaml
unknown_members: check
```

or in the dashboard, under *New request members* in the production data of **Rules**: *Read and
checked*, *Ask: stop the request until I approve it*, or *Refused*. A move towards `refuse` (`check` to
`ask`, `ask` to `refuse`) applies at once. A move the other way lowers protection: made in
`config.yaml`, or by an agent, it waits for your approval on **Approvals**; made in the dashboard, the
save is your approval. On a Latet server whose [central approvals](../../enterprise/approvals/) (Latet
Enterprise) send such changes to your company's security team, it waits for them instead, a save in
the dashboard included. Where your company's policy locks `ask` or `refuse`, that value stays in force
whatever your settings say, and the dashboard offers it and the stricter ones alone.

A `config.yaml` written outside Latet, such as a template or a file a container mounts, that sets
`unknown_members: check` also sets `settings_revision: 1`: without it Latet reads the file as one a
release before 0.16.0 wrote, whose `check` was only the default then, and moves it to `ask` as it
starts. Latet writes `settings_revision` itself whenever it saves the file.

**`refuse` refuses Claude Code's new text fields.** On a request Latet only checks (Claude Code,
Bedrock, Vertex), a text field no request profile names waits for your approval under `ask`, like
anything new, and passes once the final check has read it under `check`. Under `refuse` it is refused,
so that `refuse` lets through nothing that `ask` stops: Claude Code stops at its next new text field
until a release of Latet names it. Set `ask` to approve such fields instead.

A request refused under `refuse` says in the dashboard that `unknown_members: refuse`, in your
settings, in the project's or in your company's policy, refuses what Latet does not know yet, and what
`check` or `ask` would do, with a link to this section; where an exact exception can reach a member,
it still says how to approve one, since an exception is read before this setting.

- **A project may only ask or refuse.** `ask` or `refuse` in your settings for a project (its entry
  under `projects` in `config.yaml`) or in its repository's `latet.yaml` applies in that project
  alone, where the stricter of it and your own value is in force. `check` is your settings' alone: a
  project's entry in `config.yaml` never takes it (a `check` written there by hand is left out, and
  `latet reload` and the daemon's log say which entry), and a `latet.yaml` that says `check` is listed
  under *What is not applied*.
- **A repository's value binds a trusted or claimed project.** Like every rule of a project that
  adds protection, it applies to the requests Latet places in that project, whether it trusts the
  project or a request claims it: a client that names another folder is not bound by it, unless its
  launch key binds it to the project (see [Folders a request names](#folders-a-request-names)).
- **On a Latet server**, each person and each API key has a value of their own, `ask` unless they set
  another, and `latet server status` says the value in force (`new request members: …`) and how many
  cards wait. With Latet Enterprise, the company's policy can lock `ask` or `refuse` for every person
  and API key ([Locked rules](../../enterprise/locked-rules/)); like every locked rule, it stays in
  force once the license ends.
- **`latet doctor`** says the value in force, under *New request members*, and how many cards wait.

### What it does not cover

- **What stays closed in every mode,** refused until a release of Latet reads it, as before: the
  type of an item or a block (`type`) and the role of a message (`role`), which say how the rest is
  read; the values that change how the data is handled or read (a media type, a cache's lifetime,
  the API version, an image's detail, a grammar's syntax); the IDs of resources a provider stores
  (`file-…`, `conv_…`, `resp_…`); a new family or vendor of models; and the models of an account or
  a project (`ft:` models, Bedrock ARNs, Vertex projects), which go in `request_resources`. So are
  an ID or a cache key with no form Latet can name, such as a cache key Codex makes of a new word, a
  colon and a UUID (as its `guardian:` keys are) or a new dated form like Hermes Agent's session IDs
  (`20261112_143005_a1b2c3`), and a control value that is not a short token.
- **A value a card cannot show,** such as one with capitals, is refused under `ask` when it is a
  control value, since such a value is approved by its value alone: Gemini's `taskType` values are
  all capitals, so a new one is refused under `ask` and `refuse`, and passes once checked under
  `check`.
- **The local reviewer**, the language model that reads texts for categories, does not read these
  members: Latet's detectors and your vault do.
- **Strict data mode** does not read these members: it covers the tool outputs, files and hosts it
  names, and a new member is none of them. Your field rules read them, by a value's key or its path,
  and so do Latet's detectors.
- **Encoded data is not decoded:** a secret in base64 shorter than the runs above, or written in a
  form of its own, is read as the text it is, as in any text Latet checks.
- **On a request Latet rewrites,** a sensitive value in such a member stops the request instead of
  leaving as a fake, each time it is sent again, unless it left before in that conversation. A client
  that copies the values Latet restored into a new member stops until a release of Latet names that
  member.
- **On a request Latet only checks,** under `check`, a new member whose value is a text or a list of
  texts, outside a provider's item, keeps the rule of 0.11 (*checked only*): the final check stops
  secrets, your terms, your identity and personal data in it, but looks for no names and applies
  neither your field rules nor strict data mode there. Under `ask` such a text is read as every new
  member is before it waits for your approval, and on each request an approval lets through.
- **A long conversation** whose every item carries an ID of a new form counts each one among what
  Latet reads of one request: past those bounds the request is refused, as one whose new members
  Latet cannot read whole.
- **A new field whose value changes with each request,** such as a short ID of lowercase letters and
  digits (`"ab12cd34"`), a date or a turn's number (`"turn-12"`), is something new each time while it
  is approved by its value: each value waits for an approval of its own, and an agent that sends a new
  one in every request soon reaches the 12 new cards of an hour. **Approve any text here**, on its
  card, approves any text at that place once ([Approving what is new](#approving-what-is-new)); a word
  no detector recognizes, such as a project's code name, then leaves from that field without anyone
  having seen it, as under an [exact exception](#approving-an-exact-exception) written by hand.
- **A repository's value** binds only the requests Latet places in its project, as above.
- **The upgrade to 0.16.0 moved every installation on `check` to `ask`**, servers included, without
  an approval, as 0.15.0 had moved every installation to `check`: if you want new members to pass once
  checked again, set `unknown_members: check`, a change that waits for your approval.

## What `latet doctor` checks

Run `latet doctor` before you upgrade, and again after. It lists, by kind and by count, never a
value:

- the projects where Latet is off (each one's requests will be refused);
- text recognition not installed, or turned off with `ocr: off` (each request that carries an
  image will be refused);
- `--passthrough` in an entry that starts Latet at login;
- the calls seen in your history that no profile covers, by their method and route template,
  never their path;
- your permanent request exceptions;
- the agents Latet launched whose requests arrived without their launch key, with the agent and
  its version.

The daemon says the same in its log when it first starts on 0.11.

## Install text recognition

```sh
latet ocr install   # about 31 MB, once
```

`latet upgrade` adds what the models run on to a Latet installed without it. In Docker:
`docker exec latet latet ocr install --yes`. On a Latet server, the administrators install the
models on each instance ([Recognition models on a server](../../concepts/server-operations/#recognition-models-on-a-server)).
See [Screenshots and images](../../concepts/images/).

## Headers you set for your agents

An agent configured with headers of your own sends them with every request, and 0.11 refuses them
until you let them through: Claude Code's `ANTHROPIC_CUSTOM_HEADERS`, Codex's `http_headers` and
`env_http_headers`, Copilot CLI's `COPILOT_PROVIDER_HEADERS`, OpenCode's `options.headers`, Gemini
CLI's `GEMINI_CLI_CUSTOM_HEADERS`. The refusal names the header. Let each one through with an exact
exception, as below, naming the destination it goes to; a company gateway's own key in a header is
named as a credential, which Latet sends as it came and never reads. Latet's own launch key, which
`latet claude` and the others add to these settings, is not yours to name: Latet takes it off before
anything is sent on.

One you set for Claude Code whose name starts with `anthropic-` needs no exception: it passes once
the final check has read it, as a new header of Claude Code's own does
([Headers](#what-011-refuses-that-010-sent)); one whose name starts with `x-claude-code-` is taken
off. A destination credential in such a header is still named with an exception, so that Latet
sends it as it came and never reads it. An exception that names such a header decides it even where
it does not apply: on a request of another project, or once the exception has ended, the header is
refused (naming it, or the exception and the day it ended), never read and sent in the exception's
place. Remove the exception if the header should pass checked everywhere.

## Approving an exact exception

An exception names exactly what it lets through, on one destination and one request profile: a
header, a query parameter, or a member of the JSON body. For example, to let Claude Code's
`x-team` header reach Anthropic:

```sh
latet config add request_exceptions '{destination: anthropic, profile: anthropic.messages.1, components: [{kind: header, name: x-team}], reason: custom-header}'
```

The same in `config.yaml`:

```yaml
request_exceptions:
  - destination: anthropic           # a provider's route, or one of your destinations
    profile: anthropic.messages.1    # one method, route and transport
    components:
      - {kind: header, name: x-team}                  # checked: its value passes the final check
    reason: custom-header
  - destination: llm-acme-com
    profile: openai.chat.1
    components:
      - {kind: header, name: x-acme-key, role: credential}   # sent as it came, never read
    reason: destination-credential
  - destination: openai
    profile: openai.responses.1
    components:
      - {kind: body, name: /metadata_x/team, type: string}  # an exact JSON pointer and its value's type
    reason: other
```

- **It waits for your approval.** An exception lowers protection, so it applies only once you
  approve it, on **Approvals** in the dashboard, under *Settings*. Latet then gives it an id
  (`x1a2b3c4d5e`) and its approval time. Removing one, or naming less, applies at once.
- **It lasts 30 days** from its approval by default, and 90 at most (`days`). The dashboard warns
  seven days before its end, and a request refused after it names the exception and the day it
  ended. Renewing it is a new approval.
- **Permanent, on purpose.** `permanent: true` makes one that never expires. It is approved like
  any exception, always marked *permanent* in the dashboard, and listed by `latet doctor` and, on a
  server, by `latet server status`; approving one on a server writes an entry in the administration
  log, with its id and the kind of its scope alone.
- **Whose requests.** An exception without `project` applies to every request of yours, whichever
  agent sends it, and the dashboard says so before you approve it. With `project: C:\dev\acme`, it
  applies only to requests whose project Latet trusts there: an agent it launched with its key, or
  Claude Code with the plugin (see
  [Projects](../../concepts/projects/#which-project-a-session-is-in)).
- **Never in a repository.** A project's `latet.yaml` cannot hold exceptions. At most 128, 32 for
  one project, each naming up to 64 components; `description` is for you alone, never in a log.
- **Not on a WebSocket.** In 0.11.0 an exception does not apply to a WebSocket: Codex signed in
  with ChatGPT, which talks over one, cannot send a header of yours. The dashboard offers none for a
  refusal there, and says *A WebSocket takes no request exception in this version of Latet.*
- **After an upgrade.** A later version that changes a part of a profile an exception names stops
  that exception until you approve it again; the dashboard shows it as *Needs approval again: its
  profile was revised*, and `latet doctor` says it needs approval again, permanent ones too; on a
  server, `latet server status` lists it once the identity's space has started on the new version.
  An upgrade never widens what an exception lets through.

The profile is the kind of call. One exception names one profile, so a header an agent sends on
every call needs one exception for each kind of call it makes:

| Calls | Profile |
| --- | --- |
| Anthropic Messages (Claude Code, Anthropic's SDK), token counting, the model list, one model and the call that opens Claude Code's connection as it starts (a HEAD with no body) | `anthropic.messages.1`, `anthropic.count_tokens.1`, `anthropic.models.1`, `anthropic.model.1`, `anthropic.hello.1` |
| OpenAI's format (OpenAI, OpenRouter, a company gateway): Chat Completions, older completions, Responses over HTTP, embeddings, the model list and one model | `openai.chat.1`, `openai.completions.1`, `openai.responses.1`, `openai.embeddings.1`, `openai.models.1`, `openai.model.1` |
| Codex signed in with ChatGPT, over HTTP: Responses and the model list | `chatgpt.codex.responses.1`, `chatgpt.codex.models.1` |
| Gemini, on the Gemini API or on Vertex AI: generating, streaming, counting, embeddings (one or a batch), the model list and one model, creating or changing a cache, the OpenAI-compatible chat and embeddings | `gemini.<version>.generateContent.1`, `gemini.<version>.streamGenerateContent.1`, `gemini.<version>.countTokens.1`, `gemini.<version>.embedContent.1`, `gemini.<version>.batchEmbedContents.1`, `gemini.<version>.models.1`, `gemini.<version>.model.1`, `gemini.<version>.cache-create.1`, `gemini.<version>.cache-patch.1`, `gemini.<version>.openai.completions.1`, `gemini.<version>.openai.embeddings.1` |
| Bedrock: invoking, streaming, counting tokens, the inference profiles and one of them | `bedrock.invoke.1`, `bedrock.invoke-with-response-stream.1`, `bedrock.count-tokens.1`, `bedrock.inference-profiles.1`, `bedrock.inference-profile.1` |
| Claude on Vertex AI | `vertex.anthropic.rawPredict.1`, `vertex.anthropic.streamRawPredict.1` |
| A company gateway in front of Bedrock or of Claude on Vertex AI | `company.bedrock.invoke.1`, `company.bedrock.invoke-with-response-stream.1`, `company.bedrock.count-tokens.1`, `company.vertex.rawPredict.1`, `company.vertex.streamRawPredict.1` |
| Azure OpenAI destinations | `azure-openai.chat.1`, `azure-openai.completions.1`, `azure-openai.responses.1`, `azure-openai.embeddings.1` |
| Microsoft Foundry destinations | `foundry.chat.1`, `foundry.embeddings.1` |

In a Gemini id, `<version>` is the one the request's path names: `v1` or `v1beta` on the Gemini
API, `v1` or `v1beta1` on Vertex AI (`gemini.v1beta.generateContent.1`).

On a Latet server, exceptions are part of each person's own settings, approved by that person in
the dashboard; an API key's are set through the administration.

## Bedrock and Vertex: what to list

A model id written in a provider's documented form passes on its own, in a path as in a body, and
so does a Bedrock inference profile defined by Amazon (`us.anthropic.claude-…`, `eu.`, `apac.`,
`global.`). What belongs to your account or your cloud project must be listed, in
`request_resources`, before a request that names it is sent: any ARN in a Bedrock path (an
application inference profile's ARN included), and the Vertex project. Each row names the
destination, its address, the role of the value and the value:

```yaml
request_resources:
  - destination: bedrock
    url: https://bedrock-runtime.us-east-1.amazonaws.com    # model calls; reads go to https://bedrock.us-east-1.amazonaws.com
    role: model                                             # inference-profile, to read one
    value: arn:aws:bedrock:us-east-1:123456789012:application-inference-profile/a1b2c3d4e5f6
  - destination: vertex
    url: https://us-east5-aiplatform.googleapis.com
    role: project
    value: acme-ml-prod
```

`latet config add request_resources '{...}'` adds one. A row lets through that exact value at that
destination and nothing else, and applies at once. Until it is there, such a request is refused
with `envelope-resource`. A model id outside the documented forms (a company gateway's own model
names) is listed the same way, with the role `model`.

On OpenRouter a model is named by its vendor. Anthropic's, OpenAI's and Google's pass on their own
when the part after the vendor is in that provider's documented form, with or without a variant
such as `:free` or `:thinking` (`anthropic/claude-sonnet-4.5`, `openai/gpt-4o`,
`google/gemini-2.5-pro`), and so does `openrouter/auto`. Any other vendor's model (`meta-llama/…`,
`deepseek/…`) is listed with the destination `openrouter`, the address `https://openrouter.ai` and
the role `model`.

## A project where Latet is off

In 0.10, a project where Latet was off sent its requests unmasked. In 0.11 Latet sends none of
them, over HTTP or a WebSocket, whether the project came from the agent's launch, the plugin or a
folder the request named. The agent is told:

```text
Latet is off in this project: Latet sends no request from there; turn it on for the project (`latet project on` in its folder, or the project's switch in the dashboard), or reach the provider directly for this folder by starting the agent without Latet's address. Nothing was sent; run `latet dashboard` to see where it was
```

When the project is only named by the request (claimed, below), the words begin
`request claimed a project where Latet is off:` and go on the same way.

`latet project off` and the dashboard's switch say so before they turn a project off. To work in
that folder without Latet, start the agent there without Latet's address: an agent you start with
`latet claude`, `latet codex` or another `latet` command starts on its own (`claude`, `codex`); one
whose own settings point at Latet (after `latet global-install`) goes through Latet wherever it
starts, so give it its provider's address for that session, as its own documentation says, or
`latet agents revert` it. Latet then sees nothing of what it sends. If you turned Latet off to let
personal data through, *Secrets only* does that and keeps protecting secrets
([Projects](../../concepts/projects/#secrets-only-or-latet-off-in-a-project)).

## Folders a request names

A request can name its folder: the header `x-latet-project`, or the working folder Codex, OpenCode
and Gemini CLI write into their requests. In 0.11 such a folder is *claimed*: its project's rules
that add protection apply, and its loosenings do not (values never to mask, secret rules turned off,
a weaker profile, `data_tools`, the local reviewer's guidance and images). A claimed project where
Latet is off is refused, as above. A project is *trusted* when Latet knows it for itself: from the
launch key of an agent it started, or from the Claude Code plugin. The dashboard shows each request's
project as trusted or claimed, and how its launch was decided. See
[Projects](../../concepts/projects/#which-project-a-session-is-in).

What this means for each agent:

- **Started by Latet** (`latet claude`, `latet codex`, `latet opencode`, `latet gemini`,
  `latet copilot`): trusted through its launch key, where the agent carries it. Codex on its
  built-in providers (signed in with ChatGPT, or OpenAI's own provider), Codex older than 0.115,
  OpenCode older than 1.19.5, Gemini CLI in ACP mode, Copilot CLI outside Chat Completions, and the
  programs `latet run` starts carry none: the launcher
  says so in a sentence, and their projects are claimed.
- **Claude Code with the plugin**, configured for good: trusted through the plugin.
- **Any other agent configured for good**: claimed. Your own rules and every exception without
  `project` still apply.

## Conversations through a company gateway

Claude Code through LiteLLM or another company gateway that relays thinking signatures relies on
Latet having seen those signatures come back. The built-in rule for the provider's encrypted fields
applies only to the provider's own address, never to a company route. After the daemon restarts, or
on a server once the conversation's records are gone, such a conversation is refused at its next
turn: start a new one.

## Going back to 0.10

```sh
latet upgrade --to 0.10.4
```

Going back to the release a copy of your data was taken under offers to put that copy back
([Upgrade](../installation/#upgrade)). Latet 0.10 ignores `request_exceptions` and
`request_resources`, and sends again what 0.11 refuses: unread parts of requests, the requests of
projects where Latet is off, and images it cannot read. Go back only knowing that.

One setting is one 0.10 does not know: `request_profile`, on a destination in `upstreams`. 0.11
writes it only for a destination where you chose a profile, in `config.yaml` and in
`config.reviewed.json`, the settings you approved last, in Latet's data folder. 0.10 does not start
with it in `config.yaml`, and reads a `config.reviewed.json` that holds it as no approved settings at
all: a change to `config.yaml` would then apply without waiting for your approval. If you chose one,
put back the copy the upgrade to 0.11 took, which holds both files as they were before it:
`latet upgrade --to` offers it as it goes back (it is in the data folder, in
`backups/before-<version>-<time>`, named after the version installed, for example
`before-0.18.2-…`). Without that copy (0.11 installed by the installer, which takes
none), take the key out of both files before you go back: the `request_profile:` lines in
`config.yaml`, and each `"request_profile": "…"` member in `config.reviewed.json`, keeping it valid
JSON.

On a Latet server, 0.11 adds tables to the database, and an instance refuses a database newer than
itself: going back means the database backup taken before the upgrade, with every instance stopped
([Upgrading and adding instances](../../concepts/server-operations/#upgrading-and-adding-instances)).
