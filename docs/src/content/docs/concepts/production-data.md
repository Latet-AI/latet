---
title: Production data
description: Masking the results of queries, API answers and logs an agent reads, every value or field by field.
---

An agent looking into a bug often reads real data: a query on the production database, the answer
of a REST API, a log, a page in the browser. Latet's detectors find what has a recognizable shape
there, such as e-mail addresses, IBANs, tokens and ID numbers. A note, a salary or a contract
clause have no shape: in a table they would leave as they are.

Latet reads those outputs by their structure. A tool's output is often a table, a JSON document
or lines of `key=value` pairs, and the name of each column or key says what its values are. Three
things use that:

| | When | What it masks |
| --- | --- | --- |
| **Secret columns** | always | the values of columns and keys named like a secret: `password_hash`, `api_key`, `reset_token` |
| **Field rules** | when you write them | the values of the fields you name, as a type of yours |
| **Strict data mode** | with the `max` profile, or when you turn it on | every other value of the structure |

## The structures Latet reads

- **Tables:** psql, CSV, TSV and `;`-separated, markdown, HTML, and the tables of a browser's
  accessibility snapshot (`columnheader`, `cell`), and the tables drawn with box characters (Node's
  `console.table`, psql's unicode style).
- **`key=value` pairs:** two or more on a line, as in a log. A key a [field rule](#field-rules)
  names is read alone too, and in the other ways a value is written after a key, such as
  `pin = 580274`, `--pin 580274`, `pin: 580274`, `<pin>580274</pin>` or JSON written inside a
  string; without a rule, a pair alone is left as text, as a sentence holding an `=` is. An unquoted
  value ends at its first space, except a phone number that begins it, whose groups it takes in
  (`phone=+39 347 123 4567`).
- **JSON:** a whole document value by value, each with its path (`items[].sku`); a `"key": value`
  fragment inside other text, such as a log line, by its key.

A text of more than 2,000,000 characters is not read for structures; the keys your field rules name
are still looked for in it, and where it counts as data (strict data mode, or a file or an address a
rule names), each of its lines is masked whole.

## Secret columns

They are always on. A CSV of users:

```text
id,email,api_key,password_hash,reset_token,role
7,ops@acme-intra.com,ak_live_9fK2LmQx7Rt3vW8zB1nY5pD,$2b$12$Kq3v0rZQ8xGm1o5t,8f14e45fceea167a,admin
```

leaves as:

```text
id,email,api_key,password_hash,reset_token,role
7,oliver@consolidated-e55f.example,ak_live_3zF1ObRs6Wa1eH2mU6tO2fM,p5cp22yIa9h4bDH9pBx9p8n,a03c15f272977c30,admin
```

The key, the hash and the token are secrets because of their column, the e-mail address because
of its shape; `admin` is left alone. A secret column stays masked even when a field rule keeps
its field in clear.

## Strict data mode

The [`max` profile](../profiles/) turns it on. With the other profiles, or to say it outright:

```yaml
data: strict
```

`data: normal` turns it off with `max` too; leave `data` out and the profile decides. Turning it off
where it is on lowers protection: from an agent or the command line, it waits for your approval.

Every value of a table, a JSON document or `key=value` pairs in a tool's output is masked; the
names of columns and keys stay, except a key that is itself a value, such as an email address: it is
masked as values are everywhere. A query result:

```text
 id | status  | amount | note
----+---------+--------+-------------------------------
 17 | SHIPPED | 1250.5 | call back on +44 20 7946 0958
```

leaves as:

```text
 id | status  | amount | note
----+---------+--------+-------------------------------
 17 | QXWRLTE | 2939.3 | wkqp xoaj zd +44 20 3318 4452
```

- **The same value always gets the same fake.** Counts, groups and joins still work on what the
  model reads.
- **A query written with a fake runs with the real value.** The model writes
  `WHERE status = 'QXWRLTE'`; the tool runs `WHERE status = 'SHIPPED'`.
- **A fake keeps the value's shape.** A number stays a number of as many digits, an ISO date a valid
  date (within two years of the real one), a time a valid time. When a shape has no fake left, as
  with hundreds of three-digit ids in one output, the fake is a character longer.
- **A link stays a link.** A web address keeps its scheme (`https://`, `s3://`...); the rest of it is
  masked.
- **What names a value or says how a page looks stays in clear:** a placeholder of a template or a
  shell (`${from}`, `{{ subject }}`, `$MAIL_FROM`), and the `class` and `style` of markup a command
  prints, unless the style loads an address. A row of a table that does not fit its columns is masked
  whole.
- **A finding inside a value keeps its own type.** The phone number in the note gets a fake phone
  number; the rest of the note is masked as the note.
- **A value is masked in its structure, and where Latet gave it back.** `SHIPPED` is masked in the
  table, not in your code: strict data mode does not add its values to the ones masked everywhere.
  Once Latet has put a value back for the agent, in an answer or a tool call, it looks for it in the
  later requests too ([once a value is given back](#once-a-value-is-given-back)).
- **Values of one or two characters stay in clear,** such as `17` above: they say little, and a fake
  that short could not be told apart in an answer. Empty values and words that stand for none or for
  yes and no, such as `null`, `n/a`, `true` and `false`, stay in clear too.
- **A value longer than 16,384 characters is redacted,** not replaced with a fake: the model gets
  `[REDACTED:DATA]`, and nothing is put back.
- **Files are left alone.** The output of the tools that read files (Claude Code's `Read`, `Grep`,
  `Glob`, `LS`...) is code and documents, not data, unless a rule names the file
  ([files that count as data](#files-that-count-as-data)). The other detectors still apply to it,
  and so does what Latet gave back: a code or a phrase it put back for the agent is masked in a file
  too.
- **So are web results.** Search results and pages (`WebSearch`, `WebFetch`) are public content,
  not your data, and they come as JSON: strict data mode would turn every title and address into
  random letters, leaving the model nothing to read or cite. The other detectors still apply to
  them, so a key or an email address in a page is masked as anywhere else, and so is a code or a
  phrase Latet gave back. To cover a web page
  anyway, name its address in `data_hosts`
  ([web addresses that count as data](#web-addresses-that-count-as-data)). To cover a web tool, add
  it to `data_tools` together with every other tool strict data mode should cover: once `data_tools`
  is set, strict data mode covers only the tools it names, and `"*"` names every tool but the ones
  that read files.

### Which tools

Strict data mode covers the output of every tool, except the ones that read files and the web
tools. To cover only some, name them, with `*` for any characters:

```yaml
data: strict
data_tools: [mcp__postgres__*, Bash]
```

A tool of an MCP server is named after the server: `mcp__crm__*` names every tool of the server
`crm`.

A command you run with `!` in Claude Code counts as the `Bash` tool's output.

Codex reads files with shell commands, so in Codex strict data mode covers the files it reads too.
Name its database tool in `data_tools` to cover only that.

### Files that count as data

```yaml
data: strict
data_files: ["exports/**", "data/*.csv", ".env*"]
```

A file a pattern names is data whether strict data mode is on or off: naming it is enough. A file the agent reads whose path matches a pattern counts as data: every value in it is masked, as
in a tool's output. A pattern without a slash names a file by its name (`*.json`, `.env*`), one with
a slash the end of its path (`exports/**`, `**/*.csv`); `*` matches any characters, and case does not
matter. The values are found by the file's format:

- **JSON** (`.json`, `.jsonl`, or a file of another name that holds JSON): every string and number,
  by the path of its key, as in a tool's JSON output. The keys stay.
- **Tables** (`.csv`, `.tsv`): every cell, by its column.
- **`.env`, properties and ini files:** the value of each `KEY=value` line.
- **YAML:** every value, by its path (`servers[].host`); the keys and the structure stay.
- **Any other file:** the tables, `key=value` pairs and JSON fragments in it.

Each value is replaced where it is: the file keeps its lines, their numbers and its keys, so the
agent can still edit it by the text it read, and an edit written with a fake writes the real value.
Only the tools that return a file's text make it data (Claude Code's `Read` and `NotebookRead`): a
search's lines (`Grep`) and a listing (`Glob`, `LS`) stay as they are. When Claude Code's `Edit`,
`MultiEdit` or `Write` changes a file a pattern names, the lines it shows of the file, which the agent
may never have read, are masked as the file is, even when `data_tools` names other tools.

- **A broad pattern covers more than data.** `*.json` also covers `package.json` and `tsconfig.json`,
  whose values would then be masked everywhere in the conversation: name the folders that hold data
  (`exports/**`).
- **Markdown counts only when a pattern names it** (`*.md`, `docs/**/*.md`): agents read their
  instructions and documents in markdown, and a pattern for every file (`*`) leaves them alone. In a
  markdown file a pattern names, only its tables are masked, never its prose.
- **PDF files are not covered:** Latet does not read the text of a PDF, so a request that carries
  one as a document is not sent ([images](../images/)).

### Web addresses that count as data

```yaml
data: strict
data_hosts: [api.internal.example.com, "*.salesforce.com"]
```

An address a pattern names is data whether strict data mode is on or off. A page a web tool (`WebFetch`) fetches from a host that matches a pattern counts as data, as a tool's
output does: every value of its tables, JSON and `key=value` pairs is masked. `*` matches any
characters; case and the port do not matter. A pattern for every subdomain also names the domain
itself: `*.salesforce.com` names `salesforce.com` too. A host written with a final dot
(`example.com.`) is the same host as without it. A search (`WebSearch`) has no address of its own.
To cover searches, add `WebSearch` to `data_tools` with the other tools you want covered, or write
`data_tools: ["*"]` for every tool but the ones that read files: a `data_tools` that names
`WebSearch` alone covers searches only, and leaves your database and shell tools out. With strict
data mode on, setting `data_tools` where it was empty narrows it, so it waits for your approval.

Adding a pattern or an address applies at once; removing one covers less, which lowers protection:
from an agent or the command line, it waits for your approval. In the dashboard they are set in
**Rules** → **Protection** → **Production data**, beside the tools.

### In an exchange

Strict data mode is set in **Rules** → **Protection** → **Production data**, or in your settings for
a project; an exchange has no switch for it. While it is off for an exchange (in the exchange's
project, or in your global rules for an exchange of no project), the dashboard asks Latet whether
one of the request's ten most recent tool outputs holds a table, JSON or `key=value` pairs, read as
for [choosing the columns to keep in clear](#choosing-the-columns-to-keep-in-clear), and comes from
a tool strict data mode covers ([which tools](#which-tools): not one that reads files, nor a web
tool, unless a rule names the file, the address or the tool). When one does, a line above the request's blocks says so, with a
link to where strict data mode is set for that exchange: your settings for its project when they set
`data`, else **Rules** → **Protection** → **Production data**. Latet reads the outputs from the
texts the history keeps: with `history: metadata` or `off` there is no line.

## Field rules

A field rule names a column, a JSON key or a JSON path (`items[].sku`); `*` matches any characters,
and case does not matter. Every other character is taken as written, `?` and brackets included, so
`orders[].items[].sku` names that path. Its values are masked as the type you give, with strict data
mode or without:

```yaml
fields:
  - {name: note_*, type: NOTE}
  - {name: ral, type: SALARY}
  - {name: iban_fornitore, type: IBAN, secret: true}
```

- `secret: true` makes its values secrets: one that reaches a request in clear blocks it.
- `mask: false` keeps a field in clear in strict data mode. It belongs in your own settings, not in
  a project's `latet.yaml`, which can only add protection.

For a field, your first rule that matches it (your settings for a project first, then your global
rules) and the first of the project's `latet.yaml` that matches it are weighed: the stricter applies
(redacted, then masked, then in clear), yours when they are as strict.

A field typed `EMAIL` brings the domain of each of its addresses along, those of a list too (split
by commas, by lines or by `/`): the domain is masked wherever else it appears, in the same text and
in later ones. Where the stricter of the two rules applies to such a field in place of the one typed
`EMAIL`, yours or the `latet.yaml`'s, the addresses it finds there bring their domains along all the
same, whatever names the two rules have (`contact`, `user.contact`, `cont*`, `*email*`), and that
rule keeps its type. So do those of a field your company types `EMAIL` (Latet Enterprise, [locked
rules](../../enterprise/locked-rules/)), whichever rule takes it. A rule with a star or a broader
name (`contact` over `user.contact`) may name other fields too, which no rule types `EMAIL`: there
an address it finds brings its domain along where its last label is one a registry hands out or a
company gives its own hosts (`.corp`, or `.mycorp` where the address is the whole value).

In a text, a rule finds the value written after its key in any of these ways, alone on its line or
among other text:

| Written as | Under a rule for `pin` |
| --- | --- |
| A pair | `pin=580274`, `PIN='580274'`, `pin = "580274"`, `if pin == "580274"`, `pin := "580274"`, `PIN = b"580274"` |
| A command's option | `--pin=580274`, `-pin=580274`, `--pin 580274`, `java -Dpin=580274` |
| A key in quotes or brackets | `os.environ["PIN"] = "580274"`, `config['pin'] = '580274'`, `{'pin': '580274'}`, `'pin' => '580274'` |
| A key and its colon at the start of a line | `pin: 580274`, `PIN:580274`, `- pin: "580274"  # monthly`, `* PIN: 580274`, `1. PIN: 580274`, `**PIN:** 580274` |
| JSON written inside a string, its quotes escaped | `{\"pin\": \"580274\"}`, `{\"pin\":580274}`, `{\\\"pin\\\": \\\"580274\\\"}`, `pin=\"580274\"` |
| A tag of XML, on one line | `<pin>580274</pin>`, `<cfg:pin type="code">580274</cfg:pin>` |

`export PIN=`, `$env:PIN=`, `$pin =`, a web address's `?pin=` and an attribute are pairs too, and a
key with a path (`printer.pin`) is named by its last part, as a JSON key is. A key at the start of a
line may follow its indentation, a list's `- `, a markdown bullet (`*`, `+`, `1.`), the number a
read tool gives its line, and markdown's bold; its value runs to the end of the line or to its
comment. Inside a JSON string, the string's start and a line break written as `\n` begin a line too,
and the value ends with the string or with its line: `{"stdout": "pin: 580274"}`. A no-break space
around the `=` or the colon counts as a blank. A string with a prefix is the value, its prefix left
as written (`PIN = b"580274"`, `f'580274'`). A tag's value runs to the tag that closes it on the
same line; without one, the word written right after the tag is the value (`<pin>580274`, in a line
cut short). A value in quotes escaped with a backslash is read after a key a rule names, in any of
these forms, as in a command's string (`pin=\"580274\"`). Whatever a value looks like, it is the
rule's: under a rule for `pin`, the `int` of `pin: int` is masked too. What says nothing is not
treated as a value, as in any field: `null`, `None`, `nil`, `true`, `false`, `n/a` and dashes (`--`)
stay in clear. A rule whose name is also an element of HTML (`code`, `title`, `label`, `time`) masks
that element's text in a web page too, when it is on one line.

Under a secret rule, code or text that uses the field's name, such as a list item, can be read as
its value. With a secret rule for `password`, in the line `password: string;` of a TypeScript
interface, `string;` is read as the password; with a secret rule for `code`,
`<code>npm install</code>` gives `npm install`; with a secret rule for `token`, the list item
`1. Token: copy it from the settings page` gives `copy it from the settings page`. From then on that
text is a secret Latet knows: it is masked wherever it appears, and a request that still holds it in
clear is blocked, in other sessions too. To avoid this, name the rule more narrowly (`db_password`
rather than `password`), or keep the field masked rather than secret. If it has already happened,
change the rule so and *Forget* the value on the **Vault** page: Latet then stops masking and
blocking it.

Some ways of writing a value are not read, with a rule or without: a YAML block (`pin: |`, its value
on the lines below), a colon inside a line (`def check(pin: int)`, `Enter the pin: 580274`), a key
and its `=` on two lines, a key right after a `/` (`/pin:580274`, `/srv/pin=580274`), a tag whose
value is on lines of its own, `!=` (`if pin != "580274"`), a string in three quotes
(`PIN = """580274"""`) and a value in brackets (`pin=(580274)`). On a line of JSON, a value ends at
an escape that ends it once read: a line break, a tab or a quote (`\n`, `\t`, `\"`). So
`pin=C:\temp` there is read as `C:`, while another escape, such as `\/` for a slash, is part of the
value. A line that only begins with a bracket or a quote, as a log line (`[INFO] ...`) or a CSV row
does, is no line of JSON: a backslash there is part of the value. A key no rule names is read only
as before: in a run of pairs and in a `"key": value` fragment.

These keys are looked for in a text of any length, in one pass whatever the number of rules: above
2,000,000 characters, where tables, JSON and runs of pairs are no longer read, they are all that is.

## Once a value is given back

When the model writes a fake that strict data mode, a field rule or a file that counts as data gave
it, Latet puts the real value back before your agent reads the answer. A tool's output lists the
invoice `AFT-8659-3438` of `4500.00`; the model reads `KRW-2291-7406` and `2145.10`, and calls a
payment tool with them; the tool gets `AFT-8659-3438` and `4500.00`.

From then on the agent holds the real values, and sends them again in other forms: the model's
answer with a line the agent added, the summary of a compacted conversation, a sub-agent's prompt, a
memory file, a tool that prints the invoice again. Since Latet 0.19.0, Latet marks each value it
gives back, in the vault beside the value, before any part of the answer that holds it reaches the
agent, and looks for the marked values as the last step of masking each request. A mark that cannot
be written stops the answer there, with Latet's error, before the value goes out; marks that cannot
be read refuse the request, as a vault that cannot be read does. A value is marked once in the life of
the vault, and on a server for every instance within seconds. A secret is never marked: it is masked
everywhere already.

Values come back in four kinds:

- **Codes and phrases:** a code of 5 letters and digits or more, 4 of them digits, that holds a
  letter, a separator or a leading zero (`AFT-8659-3438`, `INV-1042`, `00123`); a phrase of 3 words
  or more, or of 16 characters or more with a space (`HIV positive, refused the treatment`). A number
  or an amount, alone or with its currency, a date and an IP address are neither. Such codes and
  phrases do not turn up by chance in other texts.
- **Amounts:** a number of 4 digits or more (`4500.00`, `12480`), but for a whole number of 4
  digits.
- **Whole numbers of 4 digits:** `4500`, but also a year, a port or a limit. The text says which it
  is, not the value: `2000.00`, once given back, does not mask a plain `2000` in other conversations.
- **The rest:** words, dates, short codes, numbers under 4 digits.

| Where it comes back | Codes and phrases | Amounts | Whole numbers of 4 digits | The rest |
| --- | --- | --- | --- | --- |
| The model's text, the strings and keys of its tool calls | masked | masked | masked where shown | masked where shown |
| A number in the model's tool calls | n/a | masked | masked where shown | n/a |
| A tool's output, text or JSON | masked | masked where shown (\*) | masked where shown (\*) | in clear |
| A line the model wrote, found in your text or the system prompt | masked | masked (\*) | masked (\*) | words and dates masked |
| Your text, the system prompt | masked | in clear | in clear | in clear |
| A tool's description | in clear | in clear | in clear | in clear |

- **Masked, or masked where shown.** *Masked* is every value given back, in any conversation where
  Latet looks for them (see *When nothing is looked for* below). *Where shown* is a value given back
  that this conversation's requests showed the model (with the Claude Code plugin, its session). A
  conversation whose beginning Latet did not read counts as shown every amount given back, in its
  tools' outputs: through the gateway, one that goes on from a `previous_response_id` Latet does not
  know, or that begins with a tool's output whose call is not in the request; in Claude Code, a
  session resumed, or one the daemon has not read since it started. A number under 4 digits is never
  put back in a tool call, so it never comes back there.
- **A line the model wrote.** Latet remembers each line of 16 characters or more that held a value
  it gave back, by a keyed hash and the values it gave back there, never by its text. Found again in
  another text, such as a compaction's summary, a sub-agent's prompt or the model's answer with a line
  added, it says which values to look for in it, words and dates included. The detectors still read
  the whole text, so a name or a password Latet learnt since that line was written is masked too.
- **(\*) What you or a tool wrote.** An amount, or a code of digits alone, that you or a tool wrote is
  masked only where its fake, written by the model as a number in a tool call of that conversation,
  would come back as the value ([numbers in a tool call](../restoring-answers/#numbers-in-a-tool-call)).
  Otherwise it stays as written: a sub-agent told *Order 120 pieces of AFT-8659-3438 for the store
  00123* orders 120 pieces for the store 00123, never for a fake's. Where the tool calls of a
  conversation put no number back, these stay as written too: with Gemini's API when a request asks
  for the arguments streamed in pieces (`streamFunctionCallArguments`), and in Claude Code with a
  plugin older than 0.19.0 or once its check of the calls stopped a request.
- **An amount you type stays.** The agent asks *Invoice AFT-8659-3438 is 4500.00: shall I pay
  it?*, and you answer *Yes, pay half of 4500.00*. Reckoned on the fake, the tool would pay half of
  `2145.10`, with no report; so your amount reaches the provider as you typed it. From that message
  on, the tool calls and the tools' outputs of the conversation keep that amount in clear too, so
  that the model reads what it was asked to pay, never a fake it did not write. What came before
  your message does not change.
- **Phone numbers and card numbers put back as digits alone**, as a number in JSON or in a string
  (`393389140233`), are looked for by their digits in every project, strict data mode or not: in the
  model's texts and calls, and in a tool's output where the tool calls put numbers back. The detectors
  do not find a phone number without its `+`, and a card number that a tool repeats as a JSON number
  would stop every later request.
- **When nothing is looked for.** Where no value was given back yet; where Latet is off; and, but
  for phone numbers and card numbers, in a project without strict data mode, field rules, or files
  and web addresses that count as data, in a conversation that was shown no value of theirs. A
  session with no project, such as a sub-agent's, is read as one that uses them when your global
  rules or any of your projects do. What Latet wrote itself, a fake of the conversation, is never
  read, nor what you let through: the allow list, *Always allow*, a field with `mask: false`.
- **What takes the value's place.** A code is masked by its fake, in the layout of the place it came
  back in. An amount is masked by its fake as it was given (`2145.10`), whatever layout it came back
  in (`4,500.00`): the model reads the same amount in another layout, and a call written with it
  gives the tool `4500.00`. In a JSON number the fake is written as a plain number. The value joins
  the conversation's, so that the answer puts it back and the dashboard shows it.
- **A number of the model's own.** An amount is looked for by its value: where `2000.00` was given
  back, the model's own `2000.0`, `2e3` or `2000.00` is masked too, and so is a whole number of 5
  digits or more of the model's own, such as a `timeout` of `10000` where `10,000.00` was given back.
  A call written with the fake gives the tool the same number.

What a conversation already sent keeps its bytes, so that the provider's cache holds: the model's
texts Latet restored go back to the model as it wrote them, and a text of yours or of a tool leaves as
it left, sent again to the same provider, even where it holds a value given back since. Sent to
another provider, such as after a change of the base URL, that text is masked anew. On a Latet
server these records, and the lines the model wrote, last a week after their last use, on every
instance.

### What stays in clear

- Everything strict data mode masked in a table, where strict data mode, field rules and files that
  count as data are not used, unless the conversation was shown such a value.
- An amount you type, and the same amount after it in that conversation.
- A number, or a code of digits alone, that a tool call would not put back, where you or a tool wrote
  it: under 4 digits, readable in two ways (`4,500`), past 2<sup>53</sup>, beginning with 0. And an
  amount written with another sign than the one Latet gave back: a refund given back as `-4500.05`
  that a tool writes without its minus, an amount given back as `4500.05` that a tool lists as a debit
  (`-4500.05`), and a minus that Latet does not read as one: after a space (`- 4500.05`, `-€ 4500.05`),
  after the number (`4500.05-`), an en dash, or brackets (`(4500.05)`).
- A whole number of 4 digits, outside the conversation that was shown it.
- Words, dates, short codes and numbers that a tool repeats, or that come in a text whose lines Latet
  does not know; in the model's own text after a restart, once the agent no longer sends the output
  that showed them.
- In an answer of the model that gave values back on more than 256 lines, the lines past the 256th:
  Latet remembers the first 256, and reads a later one as a line it does not know.
- After a restart, or on a server once the conversation's record is gone, in the first request of a
  conversation that goes on: an amount given back whose number is also the number of another value's
  fake (`4500.00` given back, `4500.0` the fake of another value) is taken for that fake, and stays
  in clear.
- A phrase that holds a digit, which the model wrote regrouped and Latet gave back with its letters
  and digits run together (`North warehouse bay 7` as `northwarehousebay7`), where it comes back that
  way; but for a phrase with 6 digits or more, 4 of them in a row (`Pier 7 Dock 448219`), which is
  looked for by its letters and digits too.
- An amount glued to a unit (`4500.00EUR`) or written with an exponent, in a text.
- A value a tool changed: a total, a date in another format. A value you pasted before it was given
  back, in the same conversation with the same provider.
- What was given back before Latet 0.19.0, in a conversation that goes on after the update: start a
  new one. A value given back after a backup that you then restore: the backup holds no mark of it.
- In Claude Code with a plugin older than 0.19.0, such as in a session left open through the update:
  a value that only the text of an answer shows you on the screen is not marked, and leaves in clear
  where it comes back in another text, such as yours. Start Claude Code again after the update.
- After a *Forget*, the value: nothing of it is kept, its mark included, and an old conversation that
  goes on may send it again. Start a new one.
- The values an API key's vault gives back, to an application or to the agents its token serves
  through the gateway: such a vault marks nothing
  ([the applications API](../../applications/#masked-twice-unmasked-twice)).

An amount of 3 digits or less in a tool call stays the fake, and is reported.

## Choosing the columns to keep in clear

Strict data mode masks every value, so the model cannot read a state or a date either: `SHIPPED`
becomes `QXWRLTE`, and an agent asked which orders shipped late has nothing to go on. Most tables
have columns that say nothing about a person, and the dashboard proposes them.

In an exchange, under a tool's output strict data mode masked, open *Choose the columns to keep in
clear*. Each column of the output comes with a proposal and its reason:

| Proposal | For |
| --- | --- |
| **Keep in clear** | a name that says ids or codes, dates of events (`created_at`, `order_date`), states (`status`, `state`), yes or no (`active`), counts (`qty`) |
| **Keep masked** | personal data or a secret found in its values; a name about people (`customer`, `created_by`, `doctor`), secrets (`api_key`), health, beliefs or private life (`hiv_status`, `marital_status`); free text; dates of birth or death |
| **Your call** | amounts; dates, yes or no, or a few values that repeat, when the name does not say what they are; the columns nothing tells about |

A column is proposed in clear only when its name says what it holds and nothing in its values is
personal data or a secret: the same detectors check them as everything else. The shape of the values
alone never puts a column in clear, since usernames repeat as states do. The proposals are a start:
look at the values shown beside each column before you apply.

The columns proposed in clear come checked. *Keep 2 columns in clear* adds a rule for each, such as
`{name: status, mask: false}`, at the top of your settings for the project (*This project*) or of your
global rules (*Everywhere*): of your rules, the first that matches wins, so a broader rule of yours
such as `note_*` does not mask it again; a rule of the project's `latet.yaml` that masks the column
still holds there, whatever you choose. The next outputs show those columns as they are. Nothing
applies until you click.

- **Worked out when you open the list.** The columns are read from the output the history keeps,
  on your machine, and nothing new is stored. With `history: metadata` or `off` there is no list.
- **The local reviewer's opinion, if you ask.** With the [local reviewer](../llm-review/) on, *Ask
  the local reviewer* sends it the column names and a few values of each, and shows its opinion
  beside the proposals. It is never applied by itself.
- **A project's own rules hold.** A column your settings for a project mask stays masked there
  whatever *Everywhere* adds: the list says so, and *This project* changes it. A column the
  project's `latet.yaml` masks stays masked there whatever you choose, and the list says which.
- **After a restart,** a project's settings load at its next session: until then the choice can go
  only in your global rules.
- **Codex and OpenCode** send the whole conversation with each request, and Latet masks it again
  each time: from the next request, the outputs already in it also go with those columns in clear.
  In Claude Code an output stays as the plugin masked it when it arrived.

For a single column, click one of its values: the inspector offers *Don't mask `status` in this
project*, and says when a column's name looks like an id, a date, a state or a count.

## The dump guard

```yaml
dump_guard: 50
```

A tool output holding more personal values than this (names, e-mail addresses, phone numbers, ID
numbers...) is withheld: the model receives a short note instead, telling it to ask for fewer rows
or for counts. The dashboard marks the exchange *Withheld*. Not set, or 0: no limit.

In the `max` profile, with the [local name model](../../getting-started/installation/) installed, a
tool output is also read for names and addresses: the texts and keys of a JSON output are read at
once, and one the model cannot read within five seconds is withheld the same way, with a note
telling the model to ask for fewer rows or fields. Nothing it would have found there leaves in clear.

## The browser

An agent driving a browser reads pages as tool outputs: accessibility snapshots, HTML, the results
of scripts, network responses. Strict data mode applies to them as to the rest, tables included.

Its screenshots are images: with [text recognition](../images/) installed, the text in them is
read and masked, and each value is covered with its fake. To send only the images Latet read and
masked in a project, or none:

```yaml
images: mask    # or block: no image or PDF is sent
```

## In a project

These keys work in [config.yaml](../../reference/configuration/), in a project's
[`latet.yaml`](../projects/) and in your own settings for a project. The project file can only
add protection:

| Key | In `latet.yaml` | In your settings for the project |
| --- | --- | --- |
| `data` | only `strict` | `strict` or `normal` |
| `data_tools` | ignored | added to yours |
| `data_files` | added | added to yours |
| `data_hosts` | added | added to yours |
| `fields` | only rules that mask, of a type masked there | any rule, `mask: false` included |
| `dump_guard` | only lower | any value; 0 turns it off |
| `images` | only fewer: `mask`, then `block` | `allow`, `mask` or `block` |
| `ocr` | only `auto` | `auto` or `off` |

A project whose profile is `max`, in its file or in your settings for it, has strict data mode on
unless `data` says otherwise there or in your global rules.
