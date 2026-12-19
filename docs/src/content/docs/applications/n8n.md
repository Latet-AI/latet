---
title: Mask an n8n workflow's texts
description: The Latet nodes for n8n scan, mask, unmask and forget the texts of a workflow's items, through the applications API.
sidebar:
  label: n8n
---

The Latet nodes for n8n ([`@latet-ai/n8n-nodes-latet`](https://www.npmjs.com/package/@latet-ai/n8n-nodes-latet),
under the MIT license) call the [applications API](../) of a Latet server from a workflow. They scan,
mask, unmask and forget the texts of the workflow's items: a workflow masks what it sends to a model
or to a service, and unmasks what comes back. They need a Latet server, 0.10.0 or later (0.18.0 or
later for Unmask in node version 2, [below](#fakes-the-model-rewrote)), and an API key's token; a
person's computer token is refused.

**A node of version 1 with Latet 0.18.0.** A Latet node added to a workflow before version 1.1.0 of
the package is of node version 1, and works as it did: its Unmask puts back the fakes the model wrote
as they were given, and a fake the model rewrote (an IBAN regrouped, a first name alone) stays in the
text with nothing said. Add the node again to get version 2, or have the Latet server's administrator
check every unmask of the workflow's key (`latet server keys check-every-unmask`,
[every unmask of a key, checked](../#every-unmask-of-a-key-checked)): version 1 then gets most IBANs
and card numbers back from another layout too, as an unmask without a masked text does, while a phone
number in another layout or a first name alone stays the fake; and it still reads nothing of where a
fake may be left.

## Install the nodes

In n8n: **Settings > Community Nodes > Install**, then enter `@latet-ai/n8n-nodes-latet`. n8n's
[installation guide](https://docs.n8n.io/integrations/community-nodes/installation/) has the details.

## A token for the workflow

The administrator of the Latet server makes a token with the permissions the workflow uses and no
more ([API keys and tokens](../#api-keys-and-tokens)):

```sh
latet server --server https://latet.acme.lan keys add-token "Support desk" n8n --mask --unmask --out n8n.token
```

| Operation | Permission |
| --- | --- |
| Scan | `scan`, or `mask` |
| Mask | `mask` |
| Unmask | `unmask` |
| Forget | `forget`, which no other permission brings |

In n8n, the **Latet API** credentials hold the server's address (`https://latet.acme.lan`) and the
token, the content of `n8n.token`. Use an `https://` address: over `http://` the token and the texts
travel in clear. n8n tests the credentials with a scan of one word, which keeps nothing and needs
`scan` or `mask`: a token that may only unmask or forget fails the test and still works in the node.

## What each operation does

Each operation reads the text of each item from a field (**Text Field**, `text` by default) and sends
the items in calls of at most 1,000 texts.

- **Scan** says where the values are in each text, by type, and keeps nothing.
- **Mask** gives each text with fakes in place of its values, the same fake for the same value in
  every call of the key. **Kind** says what the texts are: **Prose** for text people wrote, **Data**
  for logs, records and a program's output ([prose and data](../#prose-and-data)).
- **Unmask** puts the real values back in place of the key's fakes, and in node version 2 says where
  a fake may be left ([below](#fakes-the-model-rewrote)). The server writes each unmask in its
  administration log.
- **Forget** takes values out of the key's vault, one per item (**Value Field**, `value` by default),
  written as they were masked ([forgetting values](../forget/)).

A text the server does not answer, because its local reviewer stopped it or its guard against dumps
withheld it, comes out with `blocked` and no text, so that the text in clear goes no further.

## A model that never sees the values

A workflow that answers support messages with a model:

1. A trigger receives the message.
2. **Latet: Mask**, kind **Prose**, masks the message.
3. The model's node (OpenAI, Anthropic, Gemini, an AI Agent) gets the masked message in its prompt.
4. **Latet: Unmask**, with **Text Field** set to the field that holds the model's answer and
   **Masked Text** to the masked text the model was given, puts the real values back.
5. The workflow sends the answers of the **Restored** output; those of **Needs Review** go to a
   person first.

The model sees fakes only, the same ones across the messages of one customer, and the customer reads
the real values. Where the model keeps a conversation (an AI Agent with memory), its memory should
hold the masked message and the answer as the model wrote it, never the output of Unmask: the
applications API does not mark the values it gives back, so a restored answer masked again can let a
value of strict data mode out in clear
([masked twice, unmasked twice](../#masked-twice-unmasked-twice)). Do not give an AI agent the Unmask
operation as a tool: it would hand the model the very values masking keeps from it, and an agent
reads only a node's first output, so the items of Needs Review would never reach it.

## Fakes the model rewrote

A model does not always write a fake back as it got it: it may regroup an IBAN, drop a phone number's
country code, or call a person by the first name alone. Latet 0.18.0 and later put such a fake back
where that is safe, and say where a fake may still be left, when the unmask asks for that check
([a model's answer](../#a-models-answer)). Unmask in node version 2 always asks for it, and reads
the answer.

A Latet node added to a workflow with version 1.1.0 of the package or later is of node version 2. A
node added before keeps version 1, which works as it did but for the fix of Continue On Fail, in
every operation (an item that failed goes on with `error` alone, below, where n8n passed on the item
it had received): one output, no Masked Text, nothing read of what may be left. Scan, Mask and
Forget are the same in both versions, with one output.

- **Masked Text**, below Text Field: the masked text the model was given for the item, as an
  expression that reads it from the node that masked it, such as `{{ $('Latet Mask').item.json.text }}`.
  With it, Latet also puts back the fakes of that text that the model rewrote (a first name alone, a
  phone number without its country code), checks for the others (the last digits of a card, a name
  with other accents, a city by its name in another language), and does not list the words that text
  holds in clear, such as the agent's own name in its instructions. Left empty, nothing is sent for
  it, and more items go to Needs Review. Filled, but giving no text for an item, it is sent as an
  empty text, so that a broken expression shows as `shownMismatch` wherever the answer holds a whole
  fake, instead of leaving those checks out.
- **Take it from the same item**, with the paired-item expression above (`.item`): another item's
  masked text is flagged only where the answer holds a whole fake, and an answer that names the
  customer by the first name alone could get another customer's real first name back. So the node
  stops on a Masked Text that reads another node's items by their place, with `.first()`,
  `.last()`, any `.all(` (`$('Latet Mask').all()[$itemIndex]` is the Mask node's item at this node's
  index, which a Filter or a failed item between the two moves), `.itemMatching(` of another index or
  `$node["Latet Mask"].json`; this node's input by its place (`$input.first()`, `.last()`, `.all()` other than
  `$input.all()[$itemIndex]`, `.itemMatching(` of another index); or `$items(`,
  with an error that says to read it with `.item` or `.itemMatching($itemIndex)`, or to turn on One
  Masked Text for All Items, quoting neither the expression nor a text. And when
  items of one run with different texts have the very same Masked Text, all of them go to Needs
  Review with `sharedMaskedText` set, each text sent with no masked text, so that no part of a name
  comes back alone in it and a first name alone stays a fake, listed `name-part`.
- **One Masked Text for All Items**, in the options, off by default: turn it on when every item was
  given the same masked text, a shared prompt or an answer split into items. The node then takes a
  Masked Text that reads another item, and sends the items that share one on as any other.
- **A Name Used Alone**, in the options: Latet puts a part of a person's name back alone (`Dear Luca,`
  for the fake `Luca Ferri`) only for the persons the item's Masked Text names, and `restoredParts`
  counts each such place. **Restore**, the default, lets the item go on; **Send to Needs Review**
  makes such an item one where a fake may be left.
- **Two outputs, Restored and Needs Review.** An item goes to Needs Review when a fake may be left in
  its restored text (`unrestored` is not empty, `not-checked` included), when its text holds a whole
  fake that its Masked Text does not (`shownMismatch`), when its Masked Text is also another text's
  (`sharedMaskedText`), or, with A Name Used Alone set to review, when a part of a name came back
  alone. No item goes to Restored unless the server checked its text.
- **If a Fake May Be Left**, in the options: **Send to Needs Review**, the default; **Mark the Item**,
  one output, every item going on with the fields below; or **Stop the Workflow**, an error that names
  the item's index and counts what may be left by reason, never quoting a text.
- **Fields**, beside `restored`: `restoredParts`, how many times a part of a person's name came back
  alone, each place counted (`null` from a server that does not count them); `unrestored`, the places
  of the restored text where a fake may be left, each `{type, class, start, end, reason}` with one of
  the seven reasons of [a model's answer](../#a-models-answer), empty when the whole text was checked
  and nothing was found; `shownMismatch`, `true` when the text holds a whole fake that its Masked
  Text does not (another item's masked text, the text in clear, an empty text), else `false`; and
  `sharedMaskedText`, `true` when another item of the run with another text has the same Masked
  Text, else `false`.

**An item that failed.** With Continue On Fail, an item that failed goes on with `error` alone, with
no text and no `unrestored`: one whose Masked Text, text field or options n8n could not read (an
expression whose node did not run, or whose item n8n cannot pair with this one), one whose call the
server refused, one that Stop the Workflow stopped (the other items go on), or every item when the
credentials or the options could not be read, or when the Masked Text reads another item. It goes to
Needs Review, or with Mark the Item or Stop the Workflow on the one output, where a filter that reads
`unrestored`, `shownMismatch` and `sharedMaskedText` must check `error` too. With **On Error** set to
*Continue (using error output)*, n8n itself puts the item the node received, the model's answer
unchecked, on the Error output: that branch must not reach a customer either.

**An older server.** An Unmask of node version 2 against a server before Latet 0.18.0, which does not
say what may be left, fails with an error that says so instead of passing its items on as checked:
upgrade the server, or use a node of version 1. Right after the server's upgrade to 0.18.0, until it
has made the vault's new keys, every item comes back `not-checked` and goes to Needs Review.

**Many items `not-checked`.** One call reads only so much of the key's vault, for its items in turn,
each text with its Masked Text, the two counted together: an item past that comes back
`not-checked`, with every item after it in the call, and goes to Needs Review; the items before it
are checked. An Unmask of node version 2 sends 100 items a call when **Batch Size**, in the options,
is not set. A call of 1,000 ordinary replies (about 115 words, with an amount, a date, a reference and
an IBAN each), each with its Masked Text (instructions, then a customer's message as long as the
reply), is checked whole, so the default leaves room. Lower Batch Size when items come back
`not-checked`, and send a very long text alone (Batch Size 1).

**Ask the model to keep values as they are.** Latet adds nothing to the model's prompt. A line such as
this one, in the prompt of the model's node, leaves fewer fakes for Needs Review:

```text
Copy names, numbers, e-mail addresses and IBANs exactly as written; do not reformat or translate them.
```

## Where the fakes are kept

The fakes, and the real values they stand for, are kept in the API key's vault on the Latet server
that the workflow's owner runs: in the server's PostgreSQL, encrypted with the key's identity key,
which the server's master key encrypts in turn
([what the server stores](../../concepts/server/#what-the-server-stores)). The nodes keep none of
them; n8n keeps only the items' texts as they pass through the workflow, in its saved executions, as
for any node.

- **A restart loses nothing**, of n8n or of the Latet server: a value keeps its fake, and a text
  masked last year still unmasks.
- **A value leaves the vault only by Forget, or with its key** (`latet server keys remove`). Values do
  not expire.
- **A server that does not answer makes the node fail** (a 503, or a call that does not go through)
  instead of letting a text through in clear: Mask gives no text, Unmask restores nothing. Under
  Continue On Fail the item goes on with `error` and no text; with *Continue (using error output)*,
  n8n puts the item the node received on the Error output, its text as it came in: keep that branch
  away from the model and from customers.
- **A lost master key makes the vault unreadable** for good: no fake of it can be unmasked again.
  Keep a copy of the master key safe, apart from the database's backups.

The package's [README](https://github.com/Latet-AI/n8n-nodes-latet#readme) lists every field the nodes
write and the errors they give.
