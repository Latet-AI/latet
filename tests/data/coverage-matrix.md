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
Claude Code plugin's restore of the model's text; `plugin tool`, of a tool call's input as the hook sends it (its
strings, its objects' keys, and its numbers, which are checked and never put back).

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
| Phone in JSON as a number | - | ambiguous | R | R | R | ambiguous | R | ambiguous |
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
