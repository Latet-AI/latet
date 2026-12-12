# latet-client

A light Python client for the applications API of a [Latet](https://latet.ai) server. An application masks its log
lines or its documents with an API key's token before they leave, and a person or a program with the right token
restores them later. The package only talks HTTP (`httpx`): it has no detector and no model, and the server does the
work.

It is released on its own, under the MIT license, so that any application can embed it. Latet itself is under its own
license: see [latet.ai](https://latet.ai).

## Install

```bash
pip install latet-client
pip install "latet-client[langchain]"   # with the LangChain transformer and runnables
```

Python 3.10 or newer. You need a Latet server, an API key on it, and a token of that key with the permissions of the
operations you call: `scan`, `mask`, `unmask` or `forget` (a token with `mask` can `scan` too; `forget` is given on its
own, and the key's first token does not have it).

## Use

```python
from latet_client import Latet

with Latet("https://latet.example.com", token) as latet:
    masked = latet.mask("Invoice 12 was paid by mario.rossi@acme.it")
    print(masked.text)  # Invoice 12 was paid by a fake address
    print(masked.counts)  # {'EMAIL': 1}

    lines = latet.mask(log_lines, kind="data")  # a list in, a list out, in the same order
    original = latet.unmask(lines[500].text)  # needs a token with the unmask permission
    print(original.text, original.restored)
```

One text in, one result out; a list in, a list out. `kind` is `"prose"` (text people wrote, the default) or `"data"`
(logs, records, a program's output).

- `scan(texts)` says where the server's rules find values, and keeps nothing: `ScanResult(findings, counts)`, each
  finding `Finding(type, entity_class, start, end)` with positions in the text you sent.
- `mask(texts)` gives each text with the fakes of the API key's vault in place of its values:
  `MaskResult(text, replacements, counts, blocked, degraded)`, the positions of the replacements in the text it
  answers. The same value gets the same fake in every call, on every instance of the server, for as long as the vault
  keeps it. When the server's local reviewer stops a text, `text` is `None` and `blocked` says why. `degraded` names
  what ran weaker on the call, if anything did.
- `unmask(texts, shown=None)` gives each text with every fake of the API key's vault replaced by its value, whichever
  call made it: `UnmaskResult(text, restored, unrestored, shown_mismatch, restored_parts)`. Every unmask asks the
  server to check each text (`"check": true`), which takes longer than a plain restore. `shown` is the masked text the
  model was given, and `unrestored` the places where a fake may still be (see below). The server writes each unmask in
  its administration log.
- `forget(values)` takes values out of the API key's vault: `ForgetResult(forgotten, unknown)`, how many the vault
  held and how many it did not (see below). The values may be a set, or a mapping's keys: one result answers them all.

`AsyncLatet` is the same with `await` (`async with AsyncLatet(url, token) as latet`, `await latet.mask(...)`), over
`httpx.AsyncClient`.

### Restoring a model's answer

A model that was given masked text may write a fake in another layout (an IBAN in groups of four, a phone number
without its country code) or only part of it (a person's first name). Pass the masked text the model was given as
`shown`, and check `unrestored` before the answer goes on:

```python
masked = latet.mask("Call Mario Rossi at +39 347 123 4567 about the refund.")
prompt = f"Write a short reply to this ticket: {masked.text}"
answer = ask_the_model(prompt)

found = latet.unmask(answer, shown=prompt)
print(found.text)  # the reply, with the real name and number
if found.unrestored is None:
    print("a server before Latet 0.18.0: nothing was checked")
else:
    for place in found.unrestored:
        print(place.type, place.start, place.end, place.reason)  # where a fake may still be, and why
```

`shown` is always named (`shown=`), so that an answer and its prompt cannot be swapped by mistake: that would give the
prompt back restored. It is one text for every text of the call, when they all answer that one prompt, or, when `texts`
is a list, a list as long as it with one entry for each, the prompt of its own answer (`None` where there is none).
Each entry goes to the server in the same call as its text. The server reads it only for the fakes it holds and the
words it holds in clear: it is never restored, answered, kept or written in the log. Those fakes are then in scope, so
the other layouts of their values and a person's first name alone come back too, and a word the entry holds in clear
(the agent's own name in its instructions) is not reported. Without `shown`, a fake in another layout comes back only
where it cannot be another value's (most IBANs and card numbers in groups of four do, a phone number without its
country code does not), and a part of a person's name is left as written.

`unrestored` lists the places of the answered `text` where a fake of the vault may still be, each
`Unrestored(type, entity_class, start, end, reason)` for `text[start:end]` (`entity_class` is the JSON's `class`, as in
`Finding`), with one reason:

- `ambiguous`: a fake in another layout that may be another value's, or no fake at all;
- `name-part`: a word of a person's fake;
- `digits`: the last digits of a fake that `shown` holds;
- `number`: a number that `shown` holds as a value of strict data mode (on a key that masks every value of a JSON
  document, a table or a text of kind `"data"`), rounded or cut (`9,975` or `9974` for `9974.76`); the same number in
  another layout comes back;
- `accents`: a word of a fake that `shown` holds, with other accents or none;
- `translated`: a city that `shown` holds, by its name in another language;
- `not-checked`: the text, or its `shown`, could not be read whole. One call may look up only so much in the vault,
  reading its texts in order, each with its `shown` entry: the texts past that point are `not-checked`, those before
  it are checked (see "Long lists" below, and send a long text in a call of its own). The place spans the whole text.

Each place is left as the model wrote it. An empty list means the whole text was checked and nothing was found; look
at the places of a non-empty one, or hold the text for review, before it reaches a person or another system. A server
before Latet 0.18.0 does not check: `unrestored` is then `None`.

`restored_parts` counts how many times a part of a person's fake came back alone (a first name, a surname, an initial
with its surname), each place counted: "Dear Ada" and "thanks, Ada" in one answer are two, where `restored` counts that
person once. It is not a count of values. Parts come back only for the persons whose fakes `shown` holds. It is `None`
from a server before Latet 0.18.0.

`shown_mismatch` is true when the text holds a fake that its `shown` does not: the `shown` given is not the masked text
this answer came from (another item's prompt, the text in clear, an empty one). The text is then restored and checked
as if no `shown` had been given. A wrong `shown` shows only so, where the text holds a whole fake that it does not: a
text that holds none (a customer named by the first name alone) is read as if the model had been given the wrong
`shown`, and a first name of another customer's fake can come back in it. Give each text the prompt of its own answer.

### Forgetting values

When a person asks that their data leave your logs' vault, a token with the `forget` permission takes their values out
of it:

```python
with Latet("https://latet.example.com", eraser_token) as latet:
    found = latet.forget(["mario.rossi@acme.it", "+39 347 123 4567"])
    print(found.forgotten, found.unknown)  # how many the vault held, how many it did not
```

Each value is found exactly as you write it: another case, other spaces or another written form (`%40` for `@`) is
another value, which the vault keeps as an entry of its own if it met it. A value forgotten goes with its fake: the
fake restores nothing from then on, and the value gets a new fake if a text holds it again. An address at a company's
domain keeps the domain as a value of its own (its fake is the domain of the address's fake): forget it too if it should
go. A list goes in calls of `max_texts` values at most, each value once, and the counts are summed. The server writes
each call in its administration log with its counts, never a value, and forgets nothing it cannot write there. A forget
is safe to repeat: a value already gone is counted as not held. When a call of a long list fails, its error is raised
and the counts of the calls before it are not returned: what they forgot stays forgotten, and sending the whole list
again forgets the rest. A key's first forget after the server's upgrade first indexes what the key's local reviewer
remembered and its history kept before it: on a key with much history it can take minutes, longer than the client's
`timeout` (90 seconds). Give the client a longer `timeout` for it, or send the list again after a `ConnectionFailed`:
what the server forgot meanwhile stays forgotten.

The answer says whether the vault held each value, so a token with `forget` learns which values the vault knows, as one
with `scan` or `mask` can: give it only to what needs it.

### Long lists

A list goes to the server in calls of at most `max_texts` texts (1000) and `max_bytes` bytes of JSON (8 MiB); a text
larger than `max_bytes` goes alone, and the server answers 413 if it is past its own limit. Every text is checked and
written before the first call: a text that cannot be written as UTF-8 (a lone surrogate, as a log read with
`errors="surrogateescape"` can hold) is a `ValueError` naming its place, and nothing is sent. A mapping or a set is not
a list of texts (its order is not the results'), and is a `TypeError`; `forget`, whose one result does not depend on the
order, takes either (a mapping's keys).

An unmask is checked, and one call of it looks up only so much in the vault (`not-checked` above). On Latet's own
measurements every text was checked in a call of 500 log lines, and in a call of 1,000 replies of about 115 words, sent
alone or each with its prompt as `shown`; longer or more varied texts, and longer prompts, leave room for fewer. When
`not-checked` places come back, unmask those texts again with a client whose `max_texts` is smaller
(`Latet(url, token, max_texts=100)`): the texts before them were checked.

The calls of one list are sent one after the other, in order. The texts of one call are masked together: a value that a
text of the call teaches the server is masked in the other texts of the call too. A value that only a later call
teaches is not applied to the texts of the calls before it, which are already masked and answered: if that matters,
keep the texts that must be masked together in one call (raise `max_texts` and `max_bytes`, up to what the server
takes).

### Errors and retries

The server's refusal is a `LatetError(status, message)`, with the server's words as `message`:

| Status | Class | Meaning |
| --- | --- | --- |
| 401 | `Unauthorized` | no token, or a token the server does not know |
| 403 | `Forbidden` | the token lacks the permission, or it is a person's token |
| 413 | `TooLarge` | the call is larger than the server takes |
| 429 | `RateLimited` | too many calls or refused tokens; `retry_after` is the seconds the server asked |
| 503 | `Unavailable` | a store of the server does not answer, its log did not take an unmask or a forget, or the key's settings were being applied as the call came or was answered |
| 507 | `VaultFull` | the key's vault holds the most values it may; nothing was masked |
| 0 | `ConnectionFailed` | the call did not go through: no connection, a broken one, a timeout |

Only a 429 and a 503 are tried again: `retries` times (3), after the `Retry-After` the server gave (seconds; 30 at most
each time; without it 1, 2, 4 seconds), and they are raised after that. Any other status is raised at once, and so is
`ConnectionFailed`: a 422 means the texts name more of the vault's values than one call may weigh (send fewer texts in a
call), and the call masked nothing; a 400, 404, 405 or 500 is a plain `LatetError`. A masking call is safe to repeat (the
same value gets the same fake), and so are an unmask and a forget, so a program may try again after a `ConnectionFailed`
if it wants to.

`ConnectionFailed` has status 0 and a message that names the kind of failure and the server's host
(`the call to latet.example.com did not go through (ConnectTimeout)`). It replaces `httpx`'s own error, which carries the
request and so its `Authorization` header, and it is raised without it as `__cause__` or `__context__`.

### The token

The token is in the `Authorization` header of each call and nowhere else: not in an exception's message, not in a
`repr`, not in a log line, and not in anything an error the client raises holds. Use an `https://` address for any
server that is not on your own computer: a plain `http://` address of another computer makes the client give a
`ClearTextWarning` (a Python warning), because the token and the texts then travel in clear. Pass your own `httpx.Client`
(a proxy, a certificate) as `client=`; the client closes only the one it made.

## LangChain and LangGraph

`latet_client.langchain` masks the documents of a RAG pipeline before they are indexed, masks the question, and
restores the model's answer:

```python
from langchain_core.runnables import RunnableLambda
from latet_client import Latet
from latet_client.langchain import LatetMasker, mask_runnable, unmask_runnable

latet = Latet("https://latet.example.com", token)

masked = LatetMasker(latet).transform_documents(documents)  # index these, not the originals
# each has metadata["latet_counts"]: how many values of each type were masked; a blocked document raises Blocked

chain = mask_runnable(latet) | RunnableLambda(ask_the_model) | unmask_runnable(latet)
answer = chain.invoke("What did mario.rossi@acme.it pay?")  # the model sees fakes, you read the real values
```

The masked documents and the masked question share their fakes, because they come from the same API key's vault, so the
model can tell that they speak of the same person. `unmask_runnable` takes a chat model's message (`AIMessage`) too,
and gives its text back restored. `mask_runnable` and `unmask_runnable` are plain runnables: use them as nodes of a
LangGraph graph as well. With an `AsyncLatet` the transformer has `atransform_documents` and the runnables
`ainvoke`. Only a document's text is masked, not its metadata.

`unmask_runnable` also takes a mapping `{"text": answer, "shown": masked prompt}`, and passes the prompt to `unmask` as
`shown` (see "Restoring a model's answer" above). The prompt is a text, a prompt template's value (`PromptValue`, sent
as its `to_string()`) or a message. Here `shown` is the masked question; when the model is given more (the retrieved
documents in a prompt), pass the whole prompt it was given:

```python
from langchain_core.runnables import RunnableParallel, RunnablePassthrough

chain = (
    mask_runnable(latet)
    | RunnableParallel(text=RunnableLambda(ask_the_model), shown=RunnablePassthrough())
    | unmask_runnable(latet)
)
```

The runnable gives the restored text alone. `unmask_runnable(latet, result=True)` gives the whole `UnmaskResult`,
with `unrestored`, `shown_mismatch` and `restored_parts`, for a chain that looks at where a fake may still be before
the answer goes on. With a prompt template and a chat model (`model`), pass the template's value as `shown`:

```python
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

prompt = ChatPromptTemplate.from_messages([("human", "Write a short reply to this ticket: {ticket}")])
chain = (
    {"ticket": mask_runnable(latet)}
    | prompt
    | RunnableParallel(text=model | StrOutputParser(), shown=RunnablePassthrough())
    | unmask_runnable(latet, result=True)
)
found = chain.invoke(ticket)  # an UnmaskResult: check found.unrestored before the reply goes on
```

## License

MIT, see `LICENSE`.
