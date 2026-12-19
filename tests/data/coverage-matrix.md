# What comes back, what is reported, what is not detected

Written by `tests/integration/test_coverage_matrix.py` (`LATET_WRITE_COVERAGE_MATRIX=1`), which runs each row on each
path; the documentation's table is checked against it. `R`: restored, the value in the model's layout. `R other`:
restored to another customer's value (a wrong `shown`: the leak the n8n node refuses to make). A reason: the
place is reported (`unrestored` on the applications API, `leftovers` on a conversation's exchange and the plugin's
answer). `shown_mismatch`: the text holds a fake its `shown` does not. `-`: not detected. `n/a`: not a case of that
path. A cell marked `*` is a defect the test expects to fail: the table gives what the design says.

Paths: `api`, the applications API's unmask with neither `shown` nor `check` (the exact restore of 0.17); `api check`,
with `"check": true` and no `shown`; `api shown`, with `shown`; `sdk shown`, `latet-client` with `shown`; `stream`, a
conversation's answer streamed through the gateway; `tool call`, a tool call's arguments in that answer; `plugin`, the
Claude Code plugin's restore of the model's text; `plugin tool`, of a tool call's input as the hook of 0.19.0 sends it
(its strings, its objects' keys, and its numbers, each put back where the daemon answers it).

## Whole fakes

| What the model wrote | api | api check | api shown | sdk shown | stream | tool call | plugin | plugin tool |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A person's whole fake, as given | R | R | R | R | R | R | R | R |
| A person's whole fake in capitals | R | R | R | R | R | R | R | R |
| A person's whole fake in small letters | R | R | R | R | R | R | R | R |
| An e-mail address, as given | R | R | R | R | R | R | R | R |
| An IBAN, as given | R | R | R | R | R | R | R | R |
| A phone, as given | R | R | R | R | R | R | R | R |
| A card, as given | R | R | R | R | R | R | R | R |
| A city, as given | R | R | R | R | R | R | R | R |
| A company, as given | R | R | R | R | R | R | R | R |
| An e-mail address in capitals | R | R | R | R | R | R | R | R |
| An IBAN in small letters | - | R | R | R | R | R | R | R |
| A city in capitals | R | R | R | R | R | R | R | R |
| A city in small letters | R | R | R | R | R | R | R | R |
| A company in capitals | R | R | R | R | R | R | R | R |
| A company in small letters | R | R | R | R | R | R | R | R |

## Regrouped

| What the model wrote | api | api check | api shown | sdk shown | stream | tool call | plugin | plugin tool |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| IBAN with no spaces | - | R | R | R | R | R | R | R |
| IBAN in groups of three | - | R | R | R | R | R | R | R |
| IBAN in small letters, groups joined by dashes | - | R | R | R | R | R | R | R |
| IBAN glued to `IBAN:` | - | R | R | R | R | R | R | R |
| Card with no spaces | - | R | R | R | R | R | R | R |
| Card in groups joined by dashes | - | R | R | R | R | R | R | R |
| Phone with no spaces | - | ambiguous | R | R | R | R | R | R |
| Phone without `+39` | - | ambiguous | R | R | R | R | R | R |
| Phone as `338-914-0233` | - | ambiguous | R | R | R | R | R | R |
| Phone as `(338) 914 0233` | - | ambiguous | R | R | R | R | R | R |
| Phone in a `tel:` link | - | ambiguous | R | R | R | R | R | R |
| Phone in a `wa.me` link | - | ambiguous | R | R | R | R | R | R |
| Phone in JSON as a number | - | ambiguous | R | R | R | R | R | R |
| Phone in JSON as a string | - | ambiguous | R | R | R | R | R | R |

## Hidden runs

| What the model wrote | api | api check | api shown | sdk shown | stream | tool call | plugin | plugin tool |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Phone written `0039...` | - | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| Phone with a trunk `0` before it | - | - | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| Phone URL-encoded (`%2B39...`) | - | - | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| IBAN glued to a word (`IBANIT60...`) | - | - | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| Phone split across a line | - | - | ambiguous | ambiguous | ambiguous | digits | ambiguous | ambiguous |
| Phone split by markup (`**338** 9140233`) | - | - | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| Phone split by HTML (`<b>338</b>9140233`) | - | - | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| Phone split by a comma | - | - | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| Phone split by three separators (` - `) | - | - | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |

## Parts of numbers

| What the model wrote | api | api check | api shown | sdk shown | stream | tool call | plugin | plugin tool |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| IBAN's last 4 digits (`ending in 3456`) | - | - | digits | digits | digits | digits | digits | digits |
| Card's last 4 digits | - | - | digits | digits | digits | digits | digits | digits |
| IBAN masked (`IT60 **** 3456`) | - | - | digits | digits | digits | digits | digits | digits |
| IBAN without its country | - | - | digits | digits | digits | digits | digits | digits |
| Card's last 3 digits | - | - | - | - | - | - | - | - |
| Card's first 6 digits | - | - | - | - | - | - | - | - |
| Phone spelled in words | - | - | - | - | - | - | - | - |
| Phone in full-width digits | - | - | - | - | - | - | - | - |

## Names

| What the model wrote | api | api check | api shown | sdk shown | stream | tool call | plugin | plugin tool |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| First name alone | - | name-part | R | R | R | R | R | R |
| Surname alone | - | name-part | R | R | R | R | R | R |
| First name with `'s` | - | name-part | R | R | R | R | R | R |
| `Surname, First name` | - | name-part | R | R | R | R | R | R |
| Surname in small letters | - | - | name-part | name-part | name-part | name-part | name-part | name-part |
| First name alone, two people's fakes share it | - | name-part | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| Initial and surname (`F. Rizzo`) | - | name-part | R | R | R | R | R | R |
| First name translated (`Fabian Rizzo`) | - | name-part | R | R | R | R | R | R |
| Nickname or diminutive (`Fabietto`) | - | - | - | - | - | - | - | - |
| Transliterated (`Фабио Риццо`) | - | - | - | - | - | - | - | - |
| Accents dropped (`Nicolo Zanardi` for `Nicolò Zanardi`) | - | name-part | R + accents | R + accents | R + accents | R + accents | R + accents | R + accents |
| A part that is an ordinary word (`Gentile cliente` for `Luca Gentile`) | R | R | R + name-part | R + name-part | R + name-part | R + name-part | R + name-part | R + name-part |
| A fake made by analogy (`fabio.rizzo@example.com`) | - | - | name-part | name-part | name-part | name-part | name-part | name-part |

## Companies and cities

| What the model wrote | api | api check | api shown | sdk shown | stream | tool call | plugin | plugin tool |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Company without its legal form | - | - | - | - | - | - | - | - |
| Company with `S.r.l.` for `Srl` | - | - | - | - | - | - | - | - |
| City translated, in the table (`Lucques`) | - | - | translated | translated | translated | translated | translated | translated |
| City translated, not in the table (`Florence` for `Firenze`) | - | - | - | - | - | - | - | - |

## E-mail addresses

| What the model wrote | api | api check | api shown | sdk shown | stream | tool call | plugin | plugin tool |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| E-mail address in title case | - | - | name-part | name-part | name-part | name-part | name-part | name-part |
| E-mail address spelled out | R | R | R + name-part | R + name-part | R + name-part | R + name-part | R + name-part | R + name-part |
| E-mail address's local part alone | - | - | name-part | name-part | name-part | name-part | name-part | name-part |
| A name taken from a fake address (`Dear Nicola,`) | - | - | name-part | name-part | name-part | name-part | name-part | name-part |
| E-mail address's domain alone | R | R | R | R | R | R | R | R |

## Another customer

| What the model wrote | api | api check | api shown | sdk shown | stream | tool call | plugin | plugin tool |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Another customer's fake, as given | R | R | R + shown_mismatch | R + shown_mismatch | - | - | - | - |
| Another customer's IBAN regrouped | - | R | R + shown_mismatch | R + shown_mismatch | - | - | - | - |
| A wrong `shown` (another customer's) and `Dear Fabio,` | - | name-part | R other | R other | n/a | n/a | n/a | n/a |

## Strict data mode

| What the model wrote | api | api check | api shown | sdk shown | stream | tool call | plugin | plugin tool |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Amount with other separators (`9,974.76`) | - | - | R | R | number | R | number | R |
| Amount written `9.974,76` | - | - | R | R | number | R | number | R |
| Amount rounded (`9,975`) | - | - | number | number | number | number | number | number |
| Amount cut (`9974`) | - | - | number | number | number | number | number | number |
| Code regrouped (`AFT86593438`) | - | - | R | R | R | R | R | R |
| Amount of 3 digits (`99.7`) | - | - | - | - | - | - | - | - |

## Checks that cannot run

| What the model wrote | api | api check | api shown | sdk shown | stream | tool call | plugin | plugin tool |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| IBAN regrouped in a text past the call's lookups (a long table of numbers) | - | ambiguous + not-checked | ambiguous + not-checked | ambiguous + not-checked | R | R | R | R |
| IBAN regrouped where the conversation's last judgment could not decide (the store did not answer) | n/a | n/a | n/a | n/a | ambiguous + not-checked | ambiguous + not-checked | ambiguous + not-checked | ambiguous + not-checked |

## Marked values, by where they come back

A value Latet gave back to an agent (marked), shown to the conversation, written again in each kind of text of a
request, in a project without strict data mode (0.19.0; design section 4): `hidden`, its fake in its place; `stays`, as
written; `n/a`, no such text. `model text`, the model's text in the history; `call string` and `call number`, a string
and a JSON number of a call the model wrote; `tool prose` and `tool number`, a tool's result as text and as a JSON
number; `person`, a person's text; `system`, the system prompt; `tool definition`, a tool's description;
`plugin tool prose`, a tool's result through the Claude Code plugin's bridge. A phone or a card in a person's text, and
a card anywhere, are their detectors' too, as any value is.

| A value given back | model text | call string | call number | tool prose | tool number | person | system | tool definition | plugin tool prose |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A code | hidden | hidden | n/a | hidden | n/a | hidden | hidden | stays | hidden |
| A phrase | hidden | hidden | n/a | hidden | n/a | hidden | hidden | stays | hidden |
| An amount | hidden | hidden | hidden | hidden | hidden | stays | stays | stays | hidden |
| A negative amount | hidden | hidden | hidden | hidden | hidden | stays | stays | stays | hidden |
| An integer of 4 digits | hidden | hidden | hidden | hidden | hidden | stays | stays | stays | hidden |
| The rest (a word) | hidden | hidden | n/a | stays | n/a | stays | stays | stays | stays |
| A phone's digits | hidden | hidden | hidden | hidden | hidden | hidden | stays | stays | hidden |
| A card's digits | hidden | hidden | hidden | hidden | hidden | hidden | hidden | hidden | hidden |

## Numbers in a tool call, on each protocol

A fake the model wrote as a JSON number of a tool call (0.19.0; design section 6's table, and a refund), on each
protocol, streamed and whole, and through the plugin's tool input: `R`, the agent's tool gets the value the number is
the fake of; a reason, the number stays as the model wrote it and is reported for it. A call that comes as an object
(Anthropic's whole answer, Gemini's) or through the plugin's hook (JavaScript's numbers) was written again by a reader:
`2.1451e3` is the fake `2145.1` there, and comes back.

| What the model wrote | chat streamed | chat whole | responses streamed | responses whole | anthropic streamed | anthropic whole | gemini streamed | gemini whole | plugin tool |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `2145.1` for `4500.00` (fake `2145.1`) | R | R | R | R | R | R | R | R | R |
| `2145.10`, the model's decimals | R | R | R | R | R | R | R | R | R |
| `2145`, cut | number | number | number | number | number | number | number | number | number |
| `2.1451e3`, an exponent | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | R | R | R | R |
| `-2145.1`, a sign the fake has not | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| `214.5` for `850.0`, under 4 digits | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| `944` for `120` | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| `393136976854`, a phone's digits | R | R | R | R | R | R | R | R | R |
| `3136976854`, without its country code | R | R | R | R | R | R | R | R | R |
| `698765432`, a landline's leading 0 lost | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| `4916338506012748`, a card of 16 digits | R | R | R | R | R | R | R | R | R |
| `6011555544443333114`, a card of 19 digits | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous | ambiguous |
| `-7713.20` for `-4500.05`, a refund | R | R | R | R | R | R | R | R | R |
