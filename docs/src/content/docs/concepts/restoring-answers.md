---
title: Restoring answers
description: What comes back of the fakes a model rewrote, what Latet reports where a fake may be left, what it cannot see, and the rule that holds a tool call.
---

A model that was given fakes writes them in its answer, and Latet puts the real values back before
your agent, or your application, reads it. A model does not always write a fake as it got it: it may
regroup an IBAN, drop a phone number's country code, call a person by the first name alone or write
a city's name in its own language. Such a fake is no leak, since the real value never reached the
model, but left in the answer it gives a wrong value to whoever reads it: a file written with a fake
IBAN, a customer greeted by a fake name.

Since Latet 0.18.0, Latet puts such a fake back where that is safe, in the layout the model chose,
and reports each place where a fake may still be left. This page says what that covers in an agent's
conversation, through the gateway or the Claude Code plugin, and in an unmask of the
[applications API](../../applications/#a-models-answer), which has rules of its own for what it
restores (`shown`, `check`).

## What comes back

- **A fake as it was given**, in capitals or small letters too, or encoded in a link, as before.
- **A number in another layout.** A phone number, an IBAN, a card number, a VAT number or a national
  ID written with its letters and digits in order, but with other separators or in another case
  (an IBAN in groups of four, `347-555-1234`, a phone number without its country code): the value
  comes back in the model's layout and case. Where the run could be something else (another value of
  the vault has it, or a fake that was given up, or two values share it), where a letter or a digit
  is glued to it, or where a longer number continues it (`347 555 1234 99`), it stays as written and
  is reported `ambiguous`.
- **A part of a person's name.** A first name or a surname alone (`Dear Luca,` for the fake
  `Luca Ferri`), with `'s`, as `Ferri, Luca`, or with an initial (`L. Ferri` gives the real
  initial and surname). A part that is an ordinary word never comes back alone: with the fake
  `Luca Gentile`, `Gentile cliente` stays as written, as `the Green button` does. A fake of one
  word that is an ordinary word (`Serena`) comes back as written only: in small letters or
  capitals (`una giornata serena`, `SERENA`) it stays as written, reported `name-part` where
  that person is in scope. A part that two
  people's fakes share stays the fake and is reported `ambiguous`, and each full name still comes
  back. A first name the model translated (`Luke` for `Luca`) is not guessed: it stays as written.
- **Codes and amounts of strict data mode.** A code that
  [strict data mode](../production-data/#strict-data-mode) masked, of 8 letters and digits or
  more, comes back regrouped as an IBAN does. An amount of 4 digits or more written with other
  separators (`9.974,76` for `9974.76`) comes back by its value inside a tool call's arguments, in
  the model's layout, at any turn of a conversation that was shown it (before Latet 0.19.0, only when
  the request the answer is to carried it for the first time); in the answer's text it stays as
  written and is reported `number`, as an amount rounded or cut (`9,975`, `9974`) is everywhere. A
  fake written as a JSON number has rules of its own ([numbers in a tool
  call](#numbers-in-a-tool-call)).

A conversation restores only the fakes it was shown: a fake of another conversation, or of an API
key, stays as written and is not reported. An unmask of the applications API restores every fake of
the key's vault, and a part of a name alone only for the persons whose fakes its `shown` holds.

## What comes back, what is reported, what is not detected

Each row is a way a model rewrote a fake; each column a path:

- **Unmask**: an unmask of the applications API that asks for no check (Latet 0.17's restore);
- **Checked**: an unmask with `"check": true` and no `shown`, or of a key that checks every unmask;
- **`shown`**: an unmask with `shown`, as `latet-client` 0.2.0 sends it, and the n8n node of version 2
  when its Masked Text is filled;
- **Answer**: the text of a conversation's answer, through the gateway or the Claude Code plugin;
- **Tool call**: a tool call's arguments, through the gateway;
- **Tool input**: a tool's input in Claude Code with the plugin, as its hook sends it.

`R`: the value comes back, in the model's layout. A reason: the place is reported, with that reason
(two when both apply). `R, another's`: another customer's value comes back, as a wrong `shown` gives
it. `-`: not detected, left as written with nothing said. `n/a`: not a case of that path.
`tests/data/coverage-matrix.md` in the repository is the table the tests write as they run each
row on each path; this one is checked against it.

| What the model wrote | Unmask | Checked | `shown` | Answer | Tool call | Tool input |
| --- | --- | --- | --- | --- | --- | --- |
| A person's whole fake, as given | R | R | R | R | R | R |
| A person's whole fake in capitals | R | R | R | R | R | R |
| A person's whole fake in small letters | R | R | R | R | R | R |
| An e-mail address, as given | R | R | R | R | R | R |
| An IBAN, as given | R | R | R | R | R | R |
| A phone number, as given | R | R | R | R | R | R |
| A card number, as given | R | R | R | R | R | R |
| A city, as given | R | R | R | R | R | R |
| A company, as given | R | R | R | R | R | R |
| An e-mail address in capitals | R | R | R | R | R | R |
| An IBAN in small letters | - | R | R | R | R | R |
| A city in capitals | R | R | R | R | R | R |
| A city in small letters | R | R | R | R | R | R |
| A company in capitals | R | R | R | R | R | R |
| A company in small letters | R | R | R | R | R | R |
| An IBAN with no spaces | - | R | R | R | R | R |
| An IBAN in groups of three | - | R | R | R | R | R |
| An IBAN in small letters, its groups joined by dashes | - | R | R | R | R | R |
| An IBAN glued to `IBAN:` | - | R | R | R | R | R |
| A card number with no spaces | - | R | R | R | R | R |
| A card number in groups joined by dashes | - | R | R | R | R | R |
| A phone number with no spaces | - | `ambiguous` | R | R | R | R |
| A phone number without `+39` | - | `ambiguous` | R | R | R | R |
| A phone number as `338-914-0233` | - | `ambiguous` | R | R | R | R |
| A phone number as `(338) 914 0233` | - | `ambiguous` | R | R | R | R |
| A phone number in a `tel:` link | - | `ambiguous` | R | R | R | R |
| A phone number in a `wa.me` link | - | `ambiguous` | R | R | R | R |
| A phone number in JSON, as a number | - | `ambiguous` | R | R | R | R |
| A phone number in JSON, as a string | - | `ambiguous` | R | R | R | R |
| A phone number written `0039...` | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| A phone number with a trunk `0` before it | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| A phone number URL-encoded (`%2B39...`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| An IBAN glued to a word (`IBANIT60...`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| A phone number split across two lines | - | - | `ambiguous` | `ambiguous` | `digits` | `ambiguous` |
| A phone number split by markup (`**338** 9140233`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| A phone number split by HTML (`<b>338</b>9140233`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| A phone number split by a comma | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| A phone number split by three separators (` - `) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| An IBAN's last 4 digits (`ending in 3456`) | - | - | `digits` | `digits` | `digits` | `digits` |
| A card number's last 4 digits | - | - | `digits` | `digits` | `digits` | `digits` |
| An IBAN masked (`IT60 **** 3456`) | - | - | `digits` | `digits` | `digits` | `digits` |
| An IBAN without its country | - | - | `digits` | `digits` | `digits` | `digits` |
| A card number's last 3 digits | - | - | - | - | - | - |
| A card number's first 6 digits | - | - | - | - | - | - |
| A phone number spelled in words | - | - | - | - | - | - |
| A phone number in full-width digits | - | - | - | - | - | - |
| A first name alone | - | `name-part` | R | R | R | R |
| A surname alone | - | `name-part` | R | R | R | R |
| A first name with `'s` | - | `name-part` | R | R | R | R |
| `Surname, First name` | - | `name-part` | R | R | R | R |
| A surname in small letters | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| A first name alone that two people's fakes share | - | `name-part` | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| An initial and the surname (`F. Rizzo`) | - | `name-part` | R | R | R | R |
| The first name translated (`Fabian Rizzo`) | - | `name-part` | R | R | R | R |
| A nickname or a diminutive (`Fabietto`) | - | - | - | - | - | - |
| A name transliterated (`Фабио Риццо`) | - | - | - | - | - | - |
| A name without its accents (`Nicolo Zanardi` for `Nicolò Zanardi`) | - | `name-part` | R + `accents` | R + `accents` | R + `accents` | R + `accents` |
| A part that is an ordinary word (`Gentile cliente`, the fake being `Luca Gentile`) | R | R | R + `name-part` | R + `name-part` | R + `name-part` | R + `name-part` |
| A fake made by analogy (`fabio.rizzo@example.com`) | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| A company without its legal form | - | - | - | - | - | - |
| A company with `S.r.l.` for `Srl` | - | - | - | - | - | - |
| A city by its name in another language, in the table (`Lucques`) | - | - | `translated` | `translated` | `translated` | `translated` |
| A city by its name in another language, not in the table (`Florence` for `Firenze`) | - | - | - | - | - | - |
| An e-mail address in title case | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| An e-mail address spelled out | R | R | R + `name-part` | R + `name-part` | R + `name-part` | R + `name-part` |
| An e-mail address's local part alone | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| A name taken from a fake address (`Dear Nicola,`) | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| An e-mail address's domain alone | R | R | R | R | R | R |
| Another customer's fake, as given | R | R | R + `shown_mismatch` | - | - | - |
| Another customer's IBAN, regrouped | - | R | R + `shown_mismatch` | - | - | - |
| A wrong `shown` (another customer's) and `Dear Fabio,` | - | `name-part` | R, another's | n/a | n/a | n/a |
| An amount with other separators (`9,974.76`) | - | - | R | `number` | R | R |
| An amount written `9.974,76` | - | - | R | `number` | R | R |
| An amount rounded (`9,975`) | - | - | `number` | `number` | `number` | `number` |
| An amount cut (`9974`) | - | - | `number` | `number` | `number` | `number` |
| A code regrouped (`AFT86593438`) | - | - | R | R | R | R |
| An amount of 3 digits (`99.7`) | - | - | - | - | - | - |
| An IBAN regrouped in a text past what a call looks up (a long table of numbers) | - | `ambiguous` + `not-checked` | `ambiguous` + `not-checked` | R | R | R |
| An IBAN regrouped where the conversation's vault could not be asked | n/a | n/a | n/a | `ambiguous` + `not-checked` | `ambiguous` + `not-checked` | `ambiguous` + `not-checked` |

Some rows need a word more:

- **Without `shown` or a conversation** (the *Checked* column), a fake comes back from another layout
  only where it cannot be another value's: most IBANs and card numbers, never a phone number, and a
  part of a name never comes back alone.
- **The first name translated**: the surname comes back, and the translated first name stays as the
  model wrote it, with nothing said. **A name without its accents**: the surname comes back, and the
  first name is reported `accents`.
- **An ordinary word**: the whole fake `Luca Gentile` comes back, and `Gentile` alone stays as written
  (reported `name-part` where that person is in scope).
- **An e-mail address spelled out** (`luca dot ferri (at) ...`): its domain comes back, and the words of
  its local part are reported.
- **Another customer** in a conversation: a fake the conversation was never shown stays as written.
- **A phone number in JSON, as a number**, in a tool call or a tool input: the real number's digits come
  back in its place, as a number, with the country code where the model wrote the fake's.
- **`translated`** knows the names in other languages of the three towns that Latet draws cities'
  fakes from and that other languages name otherwise: Cremona, Lucca and Pavia (`Crémone`, `Lucques`,
  `Pavie`, `Pavía`). The other towns it draws are written alike in the five languages, and a city
  written in another language outside that table is not detected.

What no row can show: a paraphrase (`your usual account` for an IBAN), and a number the model
computed from fakes (a total of fake amounts, a date moved by a few days), are not detected.

## What is reported

Each place has one reason:

| Reason | What it is |
| --- | --- |
| `ambiguous` | A fake in another layout that is not restored, as it may be another value's or no fake at all, or a part of a name two people share. |
| `name-part` | A word of 3 letters or more that is a part of a person's fake, not restored (written in small letters, or taken from a fake address). |
| `digits` | The last digits of a fake, the rest of it absent (`card ending in 4821`). |
| `number` | An amount of strict data mode, written rounded or cut, or in the answer's text with other separators. |
| `accents` | A word of a fake written with other accents or none (`Nicolo` for `Nicolò`). |
| `translated` | A city of a fake written by its name in another language (`Lucques` for `Lucca`). |
| `not-checked` | A part of the answer that Latet could not check: a fake may be left in it. |

A conversation is checked with rules sized for agents, which write logs, ports, sizes and ids:

- **`digits`** needs the last 6 digits of a fake, or more. Four or five are reported only for a card
  number, an IBAN or a phone number that the request the answer is to carried for the first time, and
  only after a mask (`**** 4821`, `xx4821`) or words that announce last digits just before them
  (`ending in`, `ends in`, `last 4` and the like, in English, Italian, German, French and Spanish). A
  bare run of four or five digits of another kind is not reported.
- **`name-part`** reads the people the conversation was shown, never anyone else, and reports a part
  that is an ordinary word only where that person was in the request the answer is to.
- **`not-checked`** covers an answer, or the rest of one, that Latet could not read while the
  request carried a fake: a content type that is neither a stream of events nor JSON, JSON that does
  not parse, an event or a WebSocket frame that does not parse, a stream that ends in the middle of
  an event. It also covers a conversation whose vault could not be asked: a server's store that did
  not answer when the conversation's fakes were judged, or an address whose domain it could not look
  up. Under `hold`, it covers an item of a streamed Responses answer that gives neither an ID nor
  its place in the answer (`output_index`), since Latet cannot tell it from another. Text Latet
  passes on unread is never answered clean.

## Numbers in a tool call

Since Latet 0.19.0, a fake the model wrote as a JSON number in a tool call's arguments (through the
gateway) or in a tool's input (Claude Code with the plugin) comes back as the real value, written as
a number in its place, the rest of the call as the model wrote it. A tool's output gave the amount
`4500.00`, the model read `2145.1`, and it calls `{"amount": 2145.1}`: the tool gets `4500.0`. Latet
0.18 left the fake there, reported, as the real value would have gone back to the provider in clear
with the next request. Latet now marks the value as given back before the call reaches the agent,
and looks for it in the next requests ([once a value is given
back](../production-data/#once-a-value-is-given-back)).

A number comes back when all of these hold; otherwise it stays the fake and is reported, and under
`leftovers: hold` its call is [held](#hold-a-tool-call):

- it is a JSON number of the call, whole, not a part of a string;
- it is written plainly, with no exponent, and with the fake's sign, the value then written with its
  own (a refund's `-7713.20` gives `-4500.05`);
- it has 4 digits or more, and so has the value, not counting the zeros that end the decimals;
- both keep their value in a program that reads JSON numbers as doubles (JavaScript, Go, Rust): a
  whole number of at most 2<sup>53</sup>, or at most 15 digits counted from the first that is not 0;
- the value needs no more decimals than the model wrote: `2145.10` gives `4500.00`, and a fake whose
  value needs two decimals, written with one, stays;
- the number is not the number of another fake of the conversation;
- it is the fake of a value the conversation was shown: an exact fake, a phone number's or a card
  number's digits, or an amount of strict data mode by its value.

| The model wrote | Its fake | The tool gets | Why |
| --- | --- | --- | --- |
| `2145.1`, `2145.10` | `2145.1`, for `4500.00` | `4500.0`, `4500.00` | the model's decimals |
| `2145` | `2145.1` | `2145`, reported `number` | cut |
| `2.1451e3`, `-2145.1` | `2145.1` | the same, reported `ambiguous` | an exponent, in a stream; a sign |
| `214.5` for `850.0`; `944` for `120` | the same | the same, reported `ambiguous` | under 4 digits |
| `393136976854`, `3136976854` | `+39 313 697 6854` | `393389140233`, `3389140233` | a phone number's digits |
| `698765432` | `06 9876 5432` | the same, reported `ambiguous` | its leading 0 lost |
| `4916338506012748` | `4916 3385 0601 2748` | the card number's digits | a card number's digits |
| `6011555544443333114` | `6011 5555 4444 3333 114` | the same, reported `ambiguous` | past 2<sup>53</sup> |

A call that comes as an object, as in a whole answer of Anthropic's Messages API or any answer of
Gemini's, and a tool's input in Claude Code, are read by a JSON reader before Latet sees their numbers:
there `2.1451e3` reaches Latet as `2145.1` and comes back, and the model's `2145.10` comes back as
`4500.0`, the same amount with the decimals the reader kept. A tool's JSON output that gives a key
twice is written anew ([what is and isn't protected](../protection-scope/#not-protected)), its
numbers as Python writes them: where the value needs more decimals than are written there (`2145.1`
for the fake `2145.10` of `4500.05`), a call that copies the number leaves the tool the fake,
reported.

Where the numbers are not put back, a fake written as a JSON number stays the fake, reported, as in
Latet 0.18: with Gemini's API when a request asks for the arguments streamed in pieces
(`streamFunctionCallArguments`), whose pieces pass as they came; with a key of the applications API
whose token serves agents through the gateway, since an API key's vault marks nothing; and in Claude
Code with a plugin older than 0.19.0 (a session left open through an upgrade keeps the plugin it
started with: start it again), or with a daemon older than 0.19.0. Each number is also read as the rest
of the answer is, so a count whose digits are the end of a fake can be reported `digits`.

A phone number or a card number that a tool's output writes as a whole number with a decimal point
(`3389140233.0`) or with a minus is masked as its fake's digits written the same way; a call that
copies it leaves the tool the fake, reported `ambiguous`.

An amount whose value is a whole number of 4 digits comes back to the tool with the decimals the
model wrote: `4500.0` for `4500.00` where the model wrote `2145.1`. Since Latet 0.19.4 a new fake of
a number with decimals never has only zeros after its point, so the model cannot write it as a whole
number; a fake Latet gave before keeps them (`7613.00`), and where the model writes it `7613` the
tool gets `4500`. An agent that sends the call back to the model with `4500`, as it got it or
because JavaScript's `JSON.stringify` writes `4500.0` as `4500`, sends a whole number of 4 digits,
which is masked only in the conversation that was shown it: in a new conversation, or once the agent
no longer sends the tool's output, such as after a compaction, it leaves in clear ([what stays in
clear](../production-data/#what-stays-in-clear)). Claude Code, which sends the call back as the
model wrote it, is not affected, and neither is an amount of 5 digits or more.

**In Claude Code.** The plugin's hook writes each number the daemon puts back in the tool's input,
and denies the call where it does not read back as the same number. Claude Code keeps the call in
the conversation as the model wrote it, and sends that back to the model, never the number the tool
got: this was checked with Claude Code 2.1.350 in the live conversation, with `--resume` and
`--continue`, in the request of a compaction, in a sub-agent and in the session's transcript, and
Latet's daily check runs the newest Claude Code the same way. The hook checks it at every turn too:
when a copy of a call it wrote a number in holds another number than the model's, it stops the
request. The call stays in the conversation, so the message says to start a new one with `/clear`,
and the hook puts no number back for the rest of that Claude Code session. It puts none back either
in a call with no ID, nor after 2,000 calls with numbers put back in one Claude Code process. What
the hook does not see: the request a compaction sends, and, in a session resumed in a new process,
the calls of the old one. The daily check runs Claude Code's command line, not its IDE extensions,
Claude Desktop or a session signed in to Claude, and the daemon's final check reads an amount of
strict data mode as no secret: it would not stop one that Claude Code sent back in clear.

## In the dashboard

An exchange with a place gets the flag *Fake may be left* in **Live**, which can filter by it. Its
page says, above the answer, in how many places a fake may be left and for which reasons, and marks
each place in the answer as the model wrote it and as your agent got it
([request detail](../../dashboard/#request-detail)). A place whose position was not kept (a tool
call's arguments streamed in pieces, some kinds of tool call) is counted without a mark. A tool's
input that the Claude Code plugin restored with a place is an entry of its own, a *Tool input*. With
Latet Enterprise, the SIEM receives each exchange's places counted by reason (`leftovers`) and a
`leftover` event for such a tool input, a `stopped` event when it was held
([SIEM](../../enterprise/siem/#event-fields)).

## Hold a tool call

The rule `leftovers` decides what happens to an answer with a place:

- **`report`**, the default: the answer goes on, and the exchange shows each place.
- **`hold`**: a tool call with a place, or whose check could not run, is stopped before it runs, and
  so is an answer, or the rest of one, that Latet could not read while the request carried a fake.
  Text that Latet could read and that is no tool call always goes on: a place in prose is reported,
  never held.

Set it in the dashboard's **Rules** page (*Protection*, *Tool calls where a fake may be left*) or in
`config.yaml` (`leftovers: hold`). A [project](../projects/) can set it too: a repository's
`latet.yaml` may only hold, and your own settings for a project may report where the global rule
holds, a loosening that waits for your approval. With Latet Enterprise, a company policy with
`leftovers: hold` holds for everyone, in every project ([locked rules](../../enterprise/locked-rules/)).
A rules file carries it ([export and import](../export-import/)): importing one adds `hold`, and
keeps back a `report` that would loosen yours. On a Latet server it is one of each person's rules,
and of each API key's.

What each agent shows when a call is held:

- **Claude Code with the plugin**: the hook denies the tool call, and Claude Code shows it as the
  tool's error, in Latet's words: *Latet held this call to the tool Bash: a fake may be left in its
  input (digits). It was not run (the rule leftovers: hold); the call is in Latet's dashboard.* The
  model reads them as the tool's result and goes on; if it writes the call again with the same place,
  that call is denied too. The other calls of the same answer are judged one by one, and a clean one
  runs.
- **Codex**, over HTTP and over its WebSocket: the answer ends with `response.failed` and the code
  `invalid_prompt`, carrying Latet's words. Codex shows the turn as failed with them and does not try
  again. Over the WebSocket, Latet then closes the connection, and Codex opens a new one for its next
  turn.
- **An agent that speaks Anthropic's Messages API** through the gateway: the stream ends with an
  `invalid_request_error` error carrying Latet's words, and a whole answer is refused with 400 and
  the same words. When the held call opens the answer, a client may ask again without streaming
  (Claude Code does) and gets that 400.
- **Gemini's API**: a 400 `INVALID_ARGUMENT` with the words. The pieces of a streamed argument
  (`partialArgs`) go out empty until the whole argument is checked.
- **Chat Completions**: the stream ends with Latet's usual stop, an error carrying the words.
- **An answer that is not streamed**, on every protocol: 400 with the words.

A held call is judged when it ends, so the calls of the same answer that ended before it have already
reached the agent, and an agent may have run them (Codex runs a call as soon as it ends). The words
are in English, as all of Latet's refusals are. The exchange is marked blocked, with the flag *Fake
may be left*; with Latet Enterprise, Reports count it among the stops, as `leftover`.
