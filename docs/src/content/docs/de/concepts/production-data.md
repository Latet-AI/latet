---
title: Produktionsdaten
description: Abfrageergebnisse, API-Antworten und Logs maskieren, die ein Agent liest, jeden Wert oder Feld für Feld.
---

Ein Agent, der einem Bug nachgeht, liest oft echte Daten: eine Abfrage auf der Produktionsdatenbank,
die Antwort einer REST-API, ein Log, eine Seite im Browser. Die Detektoren von Latet finden darin,
was ein erkennbares Format hat, etwa E-Mail-Adressen, IBANs, Tokens und Identifikationsnummern. Eine
Notiz, ein Gehalt oder eine Vertragsklausel haben kein Format: In einer Tabelle würden sie
unverändert hinausgehen.

Latet liest diese Ausgaben anhand ihrer Struktur. Die Ausgabe eines Tools ist oft eine Tabelle, ein
JSON-Dokument oder Zeilen mit `key=value`-Paaren, und der Name jeder Spalte oder jedes Schlüssels
sagt, welche Werte darin stehen. Drei Dinge nutzen das:

| | Wann | Was es maskiert |
| --- | --- | --- |
| **Geheime Spalten** | immer | die Werte von Spalten und Schlüsseln, die wie ein geheimer Wert heißen: `password_hash`, `api_key`, `reset_token` |
| **Feldregeln** | wenn Sie sie schreiben | die Werte der Felder, die Sie nennen, als eigener Typ |
| **Strikter Datenmodus** | mit dem Profil `max` oder wenn Sie ihn einschalten | jeden anderen Wert der Struktur |

## Die Strukturen, die Latet liest

- **Tabellen:** psql, CSV, TSV und mit `;` getrennte, Markdown, HTML sowie die Tabellen im
  Accessibility-Snapshot eines Browsers (`columnheader`, `cell`) und mit Rahmenzeichen gezeichnete
  Tabellen (`console.table` von Node, der Unicode-Stil von psql).
- **`key=value`-Paare:** zwei oder mehr in einer Zeile, wie in einem Log. Einen Schlüssel, den eine
  [Feldregel](#feldregeln) nennt, liest Latet auch allein und in den anderen Schreibweisen eines Werts
  nach seinem Schlüssel, etwa `pin = 580274`, `--pin 580274`, `pin: 580274`, `<pin>580274</pin>`
  oder JSON in einem String; ohne eine solche Regel bleibt ein einzelnes Paar Text, wie ein Satz, der
  ein `=` enthält. Ein Wert ohne Anführungszeichen endet am ersten Leerzeichen, außer eine
  Telefonnummer steht am Anfang: Deren Gruppen gehören dann dazu (`phone=+39 347 123 4567`).
- **JSON:** ein ganzes Dokument Wert für Wert, jeder mit seinem Pfad (`items[].sku`); ein Fragment
  `"key": value` in anderem Text, etwa in einer Log-Zeile, anhand seines Schlüssels.

Einen Text von mehr als 2.000.000 Zeichen liest Latet nicht nach Strukturen; die Schlüssel, die Ihre
Feldregeln nennen, sucht es darin trotzdem, und wo er als Daten gilt (im strikten Datenmodus oder
als Datei oder Adresse, die eine Regel nennt), wird jede seiner Zeilen ganz maskiert.

## Geheime Spalten

Die geheimen Spalten sind immer aktiv. Eine CSV-Datei mit Benutzern:

```text
id,email,api_key,password_hash,reset_token,role
7,ops@acme-intra.com,ak_live_9fK2LmQx7Rt3vW8zB1nY5pD,$2b$12$Kq3v0rZQ8xGm1o5t,8f14e45fceea167a,admin
```

geht so hinaus:

```text
id,email,api_key,password_hash,reset_token,role
7,oliver@consolidated-e55f.example,ak_live_3zF1ObRs6Wa1eH2mU6tO2fM,p5cp22yIa9h4bDH9pBx9p8n,a03c15f272977c30,admin
```

Der Schlüssel, der Hash und das Token sind geheime Werte wegen ihrer Spalte, die E-Mail-Adresse
wegen ihres Formats; `admin` bleibt unberührt. Eine geheime Spalte bleibt maskiert, auch wenn eine
Feldregel ihr Feld im Klartext lässt.

## Strikter Datenmodus

Das [Profil `max`](../profiles/) schaltet ihn ein. Mit den anderen Profilen, oder um es ausdrücklich
festzulegen:

```yaml
data: strict
```

`data: normal` schaltet ihn auch mit `max` aus; lassen Sie `data` weg, entscheidet das Profil. Ihn
dort auszuschalten, wo er eingeschaltet ist, verringert den Schutz: Kommt das von einem Agenten
oder über die Befehlszeile, wartet die Änderung auf Ihre Freigabe.

Jeder Wert einer Tabelle, eines JSON-Dokuments oder von `key=value`-Paaren in der Ausgabe eines
Tools wird maskiert; die Namen von Spalten und Schlüsseln bleiben, außer einem Schlüssel, der selbst
ein Wert ist, etwa eine E-Mail-Adresse: Er wird maskiert wie Werte überall. Ein Abfrageergebnis:

```text
 id | status  | amount | note
----+---------+--------+-------------------------------
 17 | SHIPPED | 1250.5 | call back on +44 20 7946 0958
```

geht so hinaus:

```text
 id | status  | amount | note
----+---------+--------+-------------------------------
 17 | QXWRLTE | 2939.3 | wkqp xoaj zd +44 20 3318 4452
```

- **Derselbe Wert erhält immer denselben Ersatzwert.** Zählungen, Gruppierungen und Joins
  funktionieren weiterhin mit dem, was das Modell liest.
- **Eine Abfrage, die mit einem Ersatzwert geschrieben wurde, läuft mit dem echten Wert.** Das
  Modell schreibt `WHERE status = 'QXWRLTE'`; das Tool führt `WHERE status = 'SHIPPED'` aus.
- **Ein Ersatzwert behält das Format des Werts.** Eine Zahl bleibt eine Zahl mit ebenso vielen
  Ziffern, ein ISO-Datum ein gültiges Datum (höchstens zwei Jahre vom echten entfernt), eine Uhrzeit
  eine gültige Uhrzeit. Wenn es für ein Format keinen freien Ersatzwert mehr gibt, etwa bei
  Hunderten dreistelliger IDs in einer Ausgabe, ist der Ersatzwert ein Zeichen länger.
- **Ein Link bleibt ein Link.** Eine Webadresse behält ihr Schema (`https://`, `s3://`...), der Rest
  wird maskiert.
- **Was einen Wert nur benennt oder sagt, wie eine Seite aussieht, bleibt im Klartext:** ein
  Platzhalter einer Vorlage oder einer Shell (`${from}`, `{{ subject }}`, `$MAIL_FROM`) sowie
  `class` und `style` von Markup, das ein Befehl ausgibt, außer der Stil lädt eine Adresse. Eine
  Tabellenzeile, die nicht zu ihren Spalten passt, wird ganz maskiert.
- **Ein Fund innerhalb eines Werts behält seinen eigenen Typ.** Die Telefonnummer in der Notiz
  erhält eine erfundene Telefonnummer; der Rest der Notiz wird als Notiz maskiert.
- **Ein Wert wird in seiner Struktur maskiert, und dort, wo Latet ihn zurückgegeben hat.**
  `SHIPPED` wird in der Tabelle maskiert, nicht in Ihrem Code: Der strikte Datenmodus fügt seine
  Werte nicht zu denen hinzu, die überall maskiert werden. Sobald Latet einen Wert für den Agenten
  wieder eingesetzt hat, in einer Antwort oder einem Tool-Aufruf, sucht es ihn auch in den späteren
  Anfragen ([wenn ein Wert zurückgegeben wurde](#wenn-ein-wert-zurückgegeben-wurde)).
- **Werte aus einem oder zwei Zeichen bleiben im Klartext,** etwa `17` oben: Solche Werte sagen
  wenig aus, und ein so kurzer Ersatzwert ließe sich in einer Antwort nicht unterscheiden. Leere
  Werte und Wörter, die für nichts oder für Ja und Nein stehen, etwa `null`, `n/a`, `true` und
  `false`, bleiben ebenfalls im Klartext.
- **Ein Wert von mehr als 16.384 Zeichen wird geschwärzt,** nicht durch einen Ersatzwert ersetzt:
  Das Modell erhält `[REDACTED:DATA]`, und nichts wird wieder eingesetzt.
- **Dateien bleiben unberührt.** Die Ausgabe der Tools, die Dateien lesen (`Read`, `Grep`, `Glob`,
  `LS`... von Claude Code), ist Code und Dokumente, keine Daten, es sei denn, eine Regel nennt die
  Datei ([Dateien, die als Daten gelten](#dateien-die-als-daten-gelten)). Die anderen Detektoren
  gelten trotzdem dafür, ebenso das, was Latet zurückgegeben hat: Ein Code oder eine Wortfolge, die
  es für den Agenten wieder eingesetzt hat, wird auch in einer Datei maskiert.
- **Ebenso Web-Ergebnisse.** Suchergebnisse und Seiten (`WebSearch`, `WebFetch`) sind öffentliche
  Inhalte, nicht Ihre Daten, und sie kommen als JSON: Der strikte Datenmodus würde jeden Titel und
  jede Adresse in zufällige Buchstaben verwandeln und dem Modell nichts zum Lesen oder Zitieren
  lassen. Die anderen Detektoren gelten trotzdem dafür, sodass ein Schlüssel oder eine
  E-Mail-Adresse in einer Seite maskiert wird wie überall sonst, ebenso ein Code oder eine
  Wortfolge, die Latet zurückgegeben hat. Um eine Webseite dennoch
  abzudecken, nennen Sie ihre Adresse in `data_hosts`
  ([Webadressen, die als Daten gelten](#webadressen-die-als-daten-gelten)). Um ein Web-Tool
  abzudecken, nehmen Sie es zusammen mit jedem anderen Tool, das der strikte Datenmodus abdecken
  soll, in `data_tools` auf: Sobald `data_tools` gesetzt ist, deckt der strikte Datenmodus nur noch
  die Tools ab, die es nennt, und `"*"` nennt jedes Tool außer denen, die Dateien lesen.

### Welche Tools

Der strikte Datenmodus deckt die Ausgabe jedes Tools ab, außer den Tools, die Dateien lesen, und den
Web-Tools. Um nur einige abzudecken, nennen Sie sie, mit `*` für beliebige Zeichen:

```yaml
data: strict
data_tools: [mcp__postgres__*, Bash]
```

Ein Tool eines MCP-Servers trägt den Namen des Servers: `mcp__crm__*` nennt jedes Tool des Servers
`crm`.

Ein Befehl, den Sie in Claude Code mit `!` ausführen, zählt als Ausgabe des Tools `Bash`.

Codex liest Dateien mit Shell-Befehlen, daher deckt der strikte Datenmodus in Codex auch die
Dateien ab, die es liest. Nennen Sie sein Datenbank-Tool in `data_tools`, um nur dieses abzudecken.

### Dateien, die als Daten gelten

```yaml
data: strict
data_files: ["exports/**", "data/*.csv", ".env*"]
```

Eine Datei, die ein Muster nennt, gilt als Daten, ob der strikte Datenmodus eingeschaltet ist oder nicht: Sie zu nennen genügt. Eine Datei, die der Agent liest und deren Pfad zu einem Muster passt, gilt als Daten: Jeder Wert
darin wird maskiert, wie in der Ausgabe eines Tools. Ein Muster ohne Schrägstrich nennt eine Datei
bei ihrem Namen (`*.json`, `.env*`), eines mit Schrägstrich das Ende ihres Pfads (`exports/**`,
`**/*.csv`); `*` steht für beliebige Zeichen, und Groß- und Kleinschreibung spielen keine Rolle. Die
Werte werden nach dem Format der Datei gefunden:

- **JSON** (`.json`, `.jsonl` oder eine Datei mit anderem Namen, die JSON enthält): jede
  Zeichenkette und jede Zahl, nach dem Pfad ihres Schlüssels, wie in der JSON-Ausgabe eines Tools.
  Die Schlüssel bleiben.
- **Tabellen** (`.csv`, `.tsv`): jede Zelle, nach ihrer Spalte.
- **`.env`-, Properties- und ini-Dateien:** der Wert jeder Zeile `KEY=value`.
- **YAML:** jeder Wert, nach seinem Pfad (`servers[].host`); die Schlüssel und die Struktur bleiben.
- **Jede andere Datei:** die Tabellen, `key=value`-Paare und JSON-Fragmente darin.

Jeder Wert wird dort ersetzt, wo er steht: Die Datei behält ihre Zeilen, deren Nummern und ihre
Schlüssel, sodass der Agent sie weiterhin anhand des gelesenen Texts bearbeiten kann, und eine mit
einem Ersatzwert geschriebene Änderung schreibt den echten Wert. Nur die Tools, die den Text einer
Datei zurückgeben, machen sie zu Daten (`Read` und `NotebookRead` von Claude Code): Die Zeilen einer
Suche (`Grep`) und eine Auflistung (`Glob`, `LS`) bleiben, wie sie sind. Ändert `Edit`, `MultiEdit`
oder `Write` von Claude Code eine Datei, die ein Muster nennt, werden die Zeilen der Datei, die das
Tool zeigt und die der Agent vielleicht nie gelesen hat, wie die Datei maskiert, auch wenn
`data_tools` andere Tools nennt.

- **Ein breites Muster deckt mehr als Daten ab.** `*.json` deckt auch `package.json` und
  `tsconfig.json` ab, deren Werte dann überall in der Unterhaltung maskiert würden: Nennen Sie die Ordner,
  die Daten enthalten (`exports/**`).
- **Markdown gilt nur, wenn ein Muster es nennt** (`*.md`, `docs/**/*.md`): Agenten lesen ihre
  Anweisungen und Dokumente in Markdown, und ein Muster für jede Datei (`*`) lässt sie unberührt. In
  einer Markdown-Datei, die ein Muster nennt, werden nur die Tabellen maskiert, nie der Fließtext.
- **PDF-Dateien sind nicht abgedeckt:** Latet liest den Text eines PDF nicht, daher wird eine
  Anfrage, die eines als Dokument enthält, nicht gesendet ([Bilder](../images/)).

### Webadressen, die als Daten gelten

```yaml
data: strict
data_hosts: [api.internal.example.com, "*.salesforce.com"]
```

Eine Adresse, die ein Muster nennt, gilt als Daten, ob der strikte Datenmodus eingeschaltet ist oder nicht. Eine Seite, die ein Web-Tool (`WebFetch`) von einem Host abruft, der zu einem Muster passt, gilt als
Daten, wie die Ausgabe eines Tools: Jeder Wert ihrer Tabellen, ihres JSON und ihrer
`key=value`-Paare wird maskiert. `*` steht für beliebige Zeichen; Groß- und Kleinschreibung und der
Port spielen keine Rolle. Ein Muster für jede Subdomain nennt auch die Domain selbst:
`*.salesforce.com` nennt auch `salesforce.com`. Ein Host mit einem Punkt am Ende (`example.com.`) ist
derselbe Host wie ohne ihn. Eine Suche (`WebSearch`) hat keine eigene Adresse. Um Suchen abzudecken,
nehmen Sie `WebSearch` zusammen mit den anderen Tools, die Sie abdecken wollen, in `data_tools` auf,
oder schreiben Sie `data_tools: ["*"]` für jedes Tool außer denen, die Dateien lesen: Ein
`data_tools`, das nur `WebSearch` nennt, deckt nur Suchen ab und lässt Ihre Datenbank- und
Shell-Tools aus. Ist der strikte Datenmodus eingeschaltet, schränkt ihn das Setzen von `data_tools`,
wo es leer war, ein; diese Änderung wartet daher auf Ihre Freigabe.

Ein Muster oder eine Adresse hinzuzufügen gilt sofort; eines zu entfernen deckt weniger ab und
verringert damit den Schutz: Kommt das von einem Agenten oder über die Befehlszeile, wartet die
Änderung auf Ihre Freigabe. Im Dashboard werden sie unter **Regeln** → **Schutz** →
**Produktionsdaten** festgelegt, neben den Tools.

### In einem Austausch

Der strikte Datenmodus wird unter **Regeln** → **Schutz** → **Produktionsdaten** oder in Ihren
Einstellungen für ein Projekt festgelegt; ein Austausch hat keinen Schalter dafür. Solange er für
einen Austausch ausgeschaltet ist (im Projekt des Austauschs oder, bei einem Austausch ohne Projekt,
in Ihren globalen Regeln), fragt das Dashboard Latet, ob eine der zehn neuesten Tool-Ausgaben der
Anfrage eine Tabelle, JSON oder `key=value`-Paare enthält, gelesen wie beim
[Wählen der Spalten, die im Klartext bleiben](#die-spalten-wählen-die-im-klartext-bleiben), und von
einem Tool stammt, das der strikte Datenmodus abdeckt ([welche Tools](#welche-tools): keines, das
Dateien liest, und kein Web-Tool, es sei denn, eine Regel nennt die Datei, die Adresse oder das Tool). Ist das bei einer der Fall, sagt
eine Zeile über den Blöcken der Anfrage das, mit einem Link dorthin, wo der strikte Datenmodus für
diesen Austausch festgelegt wird: Ihre Einstellungen für sein Projekt, wenn sie `data` festlegen,
sonst unter **Regeln** → **Schutz** → **Produktionsdaten**. Latet liest die Ausgaben aus den Texten,
die der Verlauf aufbewahrt: Mit `history: metadata` oder `off` gibt es keine Zeile.

## Feldregeln

Eine Feldregel nennt eine Spalte, einen JSON-Schlüssel oder einen JSON-Pfad (`items[].sku`); `*`
steht für beliebige Zeichen, und Groß-/Kleinschreibung spielt keine Rolle. Jedes andere Zeichen wird
so genommen, wie es geschrieben ist, `?` und Klammern eingeschlossen, daher nennt
`orders[].items[].sku` genau diesen Pfad. Die Werte des Felds werden mit dem Typ maskiert, den Sie
angeben, mit oder ohne strikten Datenmodus:

```yaml
fields:
  - {name: note_*, type: NOTE}
  - {name: ral, type: SALARY}
  - {name: iban_fornitore, type: IBAN, secret: true}
```

- `secret: true` macht die Werte des Felds zu geheimen Werten: Ein solcher Wert, der eine Anfrage
  im Klartext erreicht, blockiert sie.
- `mask: false` lässt ein Feld im strikten Datenmodus im Klartext. Das gehört in Ihre eigenen
  Einstellungen, nicht in die `latet.yaml` eines Projekts, die nur Schutz hinzufügen kann.

Für ein Feld werden Ihre erste Regel, die darauf passt (zuerst Ihre Einstellungen für ein Projekt,
dann Ihre globalen Regeln), und die erste der `latet.yaml` des Projekts, die darauf passt,
verglichen: Es gilt die strengere (geschwärzt, dann maskiert, dann im Klartext), bei gleicher
Strenge Ihre.

Ein Feld vom Typ `EMAIL` bringt die Domain jeder seiner Adressen mit, auch die einer Liste (getrennt
durch Kommas, Zeilen oder `/`): Die Domain wird überall sonst maskiert, wo sie vorkommt, im selben
Text und in späteren. Wo für ein solches Feld statt der Regel vom Typ `EMAIL` die strengere der
beiden Regeln gilt, Ihre oder die der `latet.yaml`, bringen die Adressen, die sie dort findet, ihre
Domains trotzdem mit, welche Namen die beiden Regeln auch haben (`contact`, `user.contact`, `cont*`,
`*email*`), und diese Regel behält ihren Typ. Ebenso bringen die Adressen eines Felds des
Unternehmens vom Typ `EMAIL` (Latet Enterprise, [gesperrte Regeln](../../enterprise/locked-rules/))
ihre Domains mit, welche Regel es auch übernimmt. Eine Regel mit Sternchen oder mit einem
allgemeineren Namen (`contact` statt `user.contact`) kann auch andere Felder nennen, denen keine
Regel den Typ `EMAIL` gibt: Dort bringt eine Adresse, die sie findet, ihre Domain mit, wo das letzte
Label eines ist, das eine Registry vergibt oder ein Unternehmen seinen eigenen Hosts gibt (`.corp`,
oder `.mycorp`, wo die Adresse der ganze Wert ist).

In einem Text findet eine Regel den Wert nach ihrem Schlüssel in jeder dieser Schreibweisen, allein
in seiner Zeile oder inmitten von anderem Text:

| Geschrieben als | Bei einer Regel für `pin` |
| --- | --- |
| Paar | `pin=580274`, `PIN='580274'`, `pin = "580274"`, `if pin == "580274"`, `pin := "580274"`, `PIN = b"580274"` |
| Option eines Befehls | `--pin=580274`, `-pin=580274`, `--pin 580274`, `java -Dpin=580274` |
| Schlüssel in Anführungszeichen oder eckigen Klammern | `os.environ["PIN"] = "580274"`, `config['pin'] = '580274'`, `{'pin': '580274'}`, `'pin' => '580274'` |
| Schlüssel mit Doppelpunkt am Anfang einer Zeile | `pin: 580274`, `PIN:580274`, `- pin: "580274"  # monatlich`, `* PIN: 580274`, `1. PIN: 580274`, `**PIN:** 580274` |
| JSON in einem String, mit `\` vor den Anführungszeichen | `{\"pin\": \"580274\"}`, `{\"pin\":580274}`, `{\\\"pin\\\": \\\"580274\\\"}`, `pin=\"580274\"` |
| XML-Tag in einer Zeile | `<pin>580274</pin>`, `<cfg:pin type="code">580274</cfg:pin>` |

Auch `export PIN=`, `$env:PIN=`, `$pin =`, das `?pin=` einer Webadresse und ein Attribut sind Paare,
und einen Schlüssel mit einem Pfad (`printer.pin`) nennt die Regel über seinen letzten Teil, wie bei
einem JSON-Schlüssel. Vor einem Schlüssel am Anfang einer Zeile dürfen seine Einrückung, das `- `
einer Liste, ein Aufzählungszeichen von Markdown (`*`, `+`, `1.`), die Nummer, die ein Lesewerkzeug
der Zeile gibt, und der Fettdruck von Markdown stehen; sein Wert reicht bis zum Ende der Zeile oder
bis zu ihrem Kommentar. In einem JSON-String beginnen auch sein Anfang und ein als `\n`
geschriebener Zeilenumbruch eine Zeile, und der Wert endet mit dem String oder mit seiner Zeile:
`{"stdout": "pin: 580274"}`. Ein geschütztes Leerzeichen um das `=` oder den Doppelpunkt zählt als
Leerzeichen. Bei einem String mit Präfix ist der String der Wert, das Präfix bleibt, wie es ist
(`PIN = b"580274"`, `f'580274'`). Der Wert eines Tags reicht bis zu dem Tag, das ihn in derselben
Zeile schließt; fehlt dieses, gilt das Wort direkt nach dem Tag als Wert (`<pin>580274` in einer
abgeschnittenen Zeile). Einen Wert in Anführungszeichen mit `\` davor liest Latet nach einem
Schlüssel, den eine Regel nennt, in jeder dieser Schreibweisen, wie im String eines Befehls
(`pin=\"580274\"`). Wie ein Wert auch aussieht, er gehört der Regel: Bei einer Regel für `pin` wird
auch das `int` von `pin: int` maskiert. Was nichts aussagt, behandelt Latet nicht als Wert, wie in
jedem Feld: `null`, `None`, `nil`, `true`, `false`, `n/a` und Striche (`--`) bleiben im Klartext.
Eine Regel, deren Name auch ein HTML-Element ist (`code`, `title`, `label`, `time`), maskiert den
Text dieses Elements auch auf einer Webseite, wenn er in einer Zeile steht.

Bei einer geheimen Regel können Code oder Text, die den Namen des Felds verwenden, etwa ein
Listenpunkt, als dessen Wert gelesen werden. Bei einer geheimen Regel für `password` liest Latet in
der Zeile `password: string;` eines TypeScript-Interfaces `string;` als Passwort; bei einer geheimen
Regel für `code` liest es aus `<code>npm install</code>` den Text `npm install`; bei einer geheimen
Regel für `token` liest es aus dem Listenpunkt `1. Token: copy it from the settings page` den Text
`copy it from the settings page`. Von da an ist dieser Text ein Geheimnis, das Latet kennt: Er wird
überall maskiert, wo er vorkommt, und eine Anfrage, die ihn noch im Klartext enthält, wird
blockiert, auch in anderen Sitzungen. Um das zu vermeiden, benennen Sie die Regel enger
(`db_password` statt `password`) oder lassen Sie das Feld maskiert statt geheim. Ist es schon
geschehen, ändern Sie die Regel so und wählen Sie für den Wert auf der Seite **Tresor** *Vergessen*:
Dann maskiert und blockiert Latet ihn nicht mehr.

Manche Schreibweisen liest Latet nicht, mit Regel oder ohne: einen YAML-Block (`pin: |`, der Wert in
den Zeilen darunter), einen Doppelpunkt mitten in einer Zeile (`def check(pin: int)`,
`Enter the pin: 580274`), einen Schlüssel und sein `=` in zwei Zeilen, einen Schlüssel direkt nach
einem `/` (`/pin:580274`, `/srv/pin=580274`), ein Tag, dessen Wert in eigenen Zeilen steht, `!=`
(`if pin != "580274"`), einen String in drei Anführungszeichen (`PIN = """580274"""`) und einen Wert
in Klammern (`pin=(580274)`). In einer JSON-Zeile endet ein Wert an einer Escape-Sequenz, die ihn
beendet, sobald sie gelesen ist: einem Zeilenumbruch, einem Tabulator oder einem Anführungszeichen
(`\n`, `\t`, `\"`). `pin=C:\temp` wird dort also als `C:` gelesen, während eine andere
Escape-Sequenz, etwa `\/` für einen Schrägstrich, zum Wert gehört. Eine Zeile, die nur mit einer
eckigen Klammer oder einem Anführungszeichen beginnt, wie eine Logzeile (`[INFO] ...`) oder eine
CSV-Zeile, ist keine JSON-Zeile: Ein Backslash gehört dort zum Wert. Einen Schlüssel, den keine
Regel nennt, liest Latet nur wie bisher: in einer Folge von Paaren und in einem Fragment
`"key": value`.

Diese Schlüssel sucht Latet in einem Text jeder Länge, in einem einzigen Durchgang, wie viele Regeln
es auch gibt: Über 2.000.000 Zeichen, wo Tabellen, JSON und Folgen von Paaren nicht mehr gelesen
werden, sind sie alles, was gesucht wird.

## Wenn ein Wert zurückgegeben wurde

Schreibt das Modell einen Ersatzwert, den der strikte Datenmodus, eine Feldregel oder eine Datei, die
als Daten gilt, vergeben hat, setzt Latet den echten Wert wieder ein, bevor Ihr Agent die Antwort
liest. Die Ausgabe eines Tools listet die Rechnung `AFT-8659-3438` über `4500.00`; das Modell liest
`KRW-2291-7406` und `2145.10` und ruft damit ein Zahlungstool auf; das Tool erhält `AFT-8659-3438`
und `4500.00`.

Ab dann hat der Agent die echten Werte und sendet sie in anderen Formen erneut: die Antwort des
Modells mit einer Zeile, die der Agent hinzugefügt hat, die Zusammenfassung einer kompaktierten
Unterhaltung, den Prompt eines Subagenten, eine Memory-Datei, ein Tool, das die Rechnung erneut
ausgibt. Seit Latet 0.19.0 markiert Latet jeden Wert, den es zurückgibt, im Tresor neben dem Wert,
bevor irgendein Teil der Antwort, der ihn enthält, den Agenten erreicht, und sucht die markierten
Werte als letzten Schritt der Maskierung jeder Anfrage. Kann eine Markierung nicht geschrieben werden,
endet die Antwort an dieser Stelle mit dem Fehler von Latet, bevor der Wert hinausgeht; können die
Markierungen nicht gelesen werden, wird die Anfrage abgelehnt, wie bei einem Tresor, der sich nicht
lesen lässt. Ein Wert wird einmal im Leben des Tresors markiert, auf einem Server innerhalb weniger
Sekunden für alle Instanzen. Ein Geheimnis wird nie markiert: Es wird ohnehin überall maskiert.

Werte kommen in vier Arten zurück:

- **Codes und Wortfolgen:** ein Code aus mindestens 5 Buchstaben und Ziffern, davon 4 Ziffern, der
  einen Buchstaben, ein Trennzeichen oder eine führende Null enthält (`AFT-8659-3438`, `INV-1042`,
  `00123`); eine Wortfolge aus mindestens 3 Wörtern oder aus mindestens 16 Zeichen mit einem
  Leerzeichen (`HIV positive, refused the treatment`). Eine Zahl oder ein Betrag, allein oder mit
  Währung, ein Datum und eine IP-Adresse sind keines von beiden. Solche Codes und Wortfolgen tauchen
  in anderen Texten nicht zufällig auf.
- **Beträge:** eine Zahl mit mindestens 4 Ziffern (`4500.00`, `12480`), außer einer ganzen Zahl mit
  4 Ziffern.
- **Ganze Zahlen mit 4 Ziffern:** `4500`, aber auch eine Jahreszahl, ein Port oder ein Limit. Was es
  ist, sagt der Text, nicht der Wert: `2000.00` maskiert, einmal zurückgegeben, keine einfache `2000`
  in anderen Unterhaltungen.
- **Der Rest:** Wörter, Datumsangaben, kurze Codes, Zahlen unter 4 Ziffern.

| Wo er zurückkommt | Codes und Wortfolgen | Beträge | Ganze Zahlen mit 4 Ziffern | Der Rest |
| --- | --- | --- | --- | --- |
| Der Text des Modells, die Zeichenketten und Schlüssel seiner Tool-Aufrufe | maskiert | maskiert | maskiert, wo gezeigt | maskiert, wo gezeigt |
| Eine Zahl in den Tool-Aufrufen des Modells | entf. | maskiert | maskiert, wo gezeigt | entf. |
| Die Ausgabe eines Tools, Text oder JSON | maskiert | maskiert, wo gezeigt (\*) | maskiert, wo gezeigt (\*) | im Klartext |
| Eine Zeile, die das Modell geschrieben hat, in Ihrem Text oder im System-Prompt | maskiert | maskiert (\*) | maskiert (\*) | Wörter und Datumsangaben maskiert |
| Ihr Text, der System-Prompt | maskiert | im Klartext | im Klartext | im Klartext |
| Die Beschreibung eines Tools | im Klartext | im Klartext | im Klartext | im Klartext |

- **Maskiert, oder maskiert, wo gezeigt.** *Maskiert* gilt für jeden zurückgegebenen Wert, in jeder
  Unterhaltung, in der Latet nach ihnen sucht (siehe *Wann nichts gesucht wird* weiter unten). *Wo
  gezeigt* gilt für einen zurückgegebenen Wert, den die Anfragen dieser Unterhaltung dem Modell
  gezeigt haben (mit dem Plugin für Claude Code: seine Sitzung). Eine Unterhaltung, deren Anfang
  Latet nicht gelesen hat, gilt in den Ausgaben ihrer Tools so, als wäre ihr jeder zurückgegebene
  Betrag gezeigt worden: über das Gateway eine, die an eine `previous_response_id` anschließt, die
  Latet nicht kennt, oder die mit der Ausgabe eines Tools beginnt, dessen Aufruf nicht in der
  Anfrage steht; in Claude Code eine fortgesetzte Sitzung oder eine, die der Daemon seit seinem
  Start nicht gelesen hat. Eine Zahl unter 4 Ziffern wird in einem Tool-Aufruf nie wieder
  eingesetzt, sie kommt dort also nie zurück.
- **Eine Zeile, die das Modell geschrieben hat.** Latet merkt sich jede Zeile aus mindestens 16
  Zeichen, die einen zurückgegebenen Wert enthielt, über einen schlüsselabhängigen Hash und die Werte,
  die es dort zurückgegeben hat, nie über ihren Text. In einem anderen Text wiedergefunden, etwa in der
  Zusammenfassung einer Kompaktierung, im Prompt eines Subagenten oder in der Antwort des Modells mit
  einer hinzugefügten Zeile, sagt sie, welche Werte dort zu suchen sind, Wörter und Datumsangaben
  eingeschlossen. Die Detektoren lesen weiterhin den ganzen Text, sodass auch ein Name oder ein
  Passwort maskiert wird, das Latet erst nach dieser Zeile gelernt hat.
- **(\*) Was Sie oder ein Tool geschrieben haben.** Ein Betrag oder ein Code nur aus Ziffern, den Sie
  oder ein Tool geschrieben haben, wird nur dort maskiert, wo sein Ersatzwert, vom Modell als Zahl in
  einem Tool-Aufruf dieser Unterhaltung geschrieben, als der Wert zurückkäme
  ([Zahlen in einem Tool-Aufruf](../restoring-answers/#zahlen-in-einem-tool-aufruf)). Sonst bleibt er,
  wie er geschrieben ist: Ein Subagent, dem gesagt wird *Bestelle 120 Stück von AFT-8659-3438 für die
  Filiale 00123*, bestellt 120 Stück für die Filiale 00123, nie für die eines Ersatzwerts. Wo die
  Tool-Aufrufe einer Unterhaltung keine Zahl wieder einsetzen, bleiben auch diese, wie sie geschrieben
  sind: mit der API von Gemini, wenn eine Anfrage die Argumente stückweise gestreamt anfordert
  (`streamFunctionCallArguments`), und in Claude Code mit einem Plugin vor 0.19.0 oder sobald seine
  Prüfung der Aufrufe eine Anfrage gestoppt hat.
- **Ein Betrag, den Sie tippen, bleibt.** Der Agent fragt *Rechnung AFT-8659-3438 beträgt 4500.00:
  Soll ich sie bezahlen?*, und Sie antworten *Ja, zahle die Hälfte von 4500.00*. Auf den Ersatzwert
  gerechnet, würde das Tool die Hälfte von `2145.10` zahlen, ohne Meldung; daher erreicht Ihr Betrag
  den Anbieter so, wie Sie ihn getippt haben. Ab dieser Nachricht lassen auch die Tool-Aufrufe und
  die Ausgaben der Tools der Unterhaltung diesen Betrag im Klartext, damit das Modell liest, was es
  zahlen soll, nie einen Ersatzwert, den es nicht geschrieben hat. Was vor Ihrer Nachricht kam,
  ändert sich nicht.
- **Telefonnummern und Kartennummern, die als bloße Ziffern wieder eingesetzt wurden**, als Zahl in
  JSON oder in einer Zeichenkette (`393389140233`), werden in jedem Projekt über ihre Ziffern
  gesucht, mit oder ohne strikten Datenmodus: in den Texten und Aufrufen des Modells, und in der
  Ausgabe eines Tools, wo die Tool-Aufrufe Zahlen wieder einsetzen. Die Detektoren finden eine
  Telefonnummer ohne ihr `+` nicht, und eine Kartennummer, die ein Tool als JSON-Zahl wiederholt,
  würde jede spätere Anfrage stoppen.
- **Wann nichts gesucht wird.** Wo noch kein Wert zurückgegeben wurde; wo Latet aus ist; und, außer
  bei Telefon- und Kartennummern, in einem Projekt ohne strikten Datenmodus, Feldregeln oder Dateien
  und Webadressen, die als Daten gelten, in einer Unterhaltung, der keiner ihrer Werte gezeigt
  wurde. Eine Sitzung ohne Projekt, etwa die eines Subagenten, wird als eine gelesen, die sie nutzt,
  sobald Ihre globalen Regeln oder eines Ihrer Projekte sie nutzen. Was Latet selbst geschrieben
  hat, ein Ersatzwert der Unterhaltung, wird nie gelesen, ebenso wenig, was Sie durchlassen: die
  Zulassungsliste, *Nicht sensibel: immer zulassen*, ein Feld mit `mask: false`.
- **Was an die Stelle des Werts tritt.** Ein Code wird durch seinen Ersatzwert maskiert, in der
  Schreibweise der Stelle, an der er zurückkam. Ein Betrag wird durch seinen Ersatzwert maskiert, so
  wie dieser vergeben wurde (`2145.10`), in welcher Schreibweise er auch zurückkam (`4,500.00`): Das
  Modell liest denselben Betrag in einer anderen Schreibweise, und ein damit geschriebener Aufruf gibt
  dem Tool `4500.00`. In einer JSON-Zahl wird der Ersatzwert als einfache Zahl geschrieben. Der Wert
  kommt zu denen der Unterhaltung hinzu, damit die Antwort ihn wieder einsetzt und das Dashboard ihn
  zeigt.
- **Eine eigene Zahl des Modells.** Ein Betrag wird über seinen Wert gesucht: Wo `2000.00`
  zurückgegeben wurde, wird auch die eigene `2000.0`, `2e3` oder `2000.00` des Modells maskiert, und
  ebenso eine eigene ganze Zahl des Modells mit mindestens 5 Ziffern, etwa ein `timeout` von `10000`,
  wo `10,000.00` zurückgegeben wurde. Ein mit dem Ersatzwert geschriebener Aufruf gibt dem Tool
  dieselbe Zahl.

Was eine Unterhaltung bereits gesendet hat, behält seine Bytes, damit der Cache des Anbieters hält:
Die Texte des Modells, die Latet wiederhergestellt hat, gehen so an das Modell zurück, wie es sie
geschrieben hat, und ein Text von Ihnen oder von einem Tool geht so hinaus, wie er hinausging, erneut
an denselben Anbieter gesendet, auch wo er einen Wert enthält, der seither zurückgegeben wurde. An
einen anderen Anbieter gesendet, etwa nach einem Wechsel der Base-URL, wird dieser Text neu maskiert.
Auf einem Latet-Server halten diese Aufzeichnungen, und die Zeilen, die das Modell geschrieben hat,
eine Woche nach ihrer letzten Verwendung, auf jeder Instanz.

### Was im Klartext bleibt

- Alles, was der strikte Datenmodus in einer Tabelle maskiert hat, wo strikter Datenmodus, Feldregeln
  und Dateien, die als Daten gelten, nicht verwendet werden, es sei denn, der Unterhaltung wurde ein
  solcher Wert gezeigt.
- Ein Betrag, den Sie tippen, und derselbe Betrag danach in dieser Unterhaltung.
- Eine Zahl oder ein Code nur aus Ziffern, den ein Tool-Aufruf nicht wieder einsetzen würde, wo Sie
  oder ein Tool ihn geschrieben haben: unter 4 Ziffern, auf zwei Arten lesbar (`4,500`), über
  2<sup>53</sup>, mit 0 am Anfang. Und ein Betrag mit einem anderen Vorzeichen als dem, das Latet
  zurückgegeben hat: eine als `-4500.05` zurückgegebene Erstattung, die ein Tool ohne ihr Minus
  schreibt, ein als `4500.05` zurückgegebener Betrag, den ein Tool als Belastung (`-4500.05`) listet,
  und ein Minus, das Latet nicht als solches liest: nach einem Leerzeichen (`- 4500.05`,
  `-€ 4500.05`), nach der Zahl (`4500.05-`), ein Halbgeviertstrich oder Klammern (`(4500.05)`).
- Eine ganze Zahl mit 4 Ziffern außerhalb der Unterhaltung, der sie gezeigt wurde.
- Wörter, Datumsangaben, kurze Codes und Zahlen, die ein Tool wiederholt oder die in einem Text
  kommen, dessen Zeilen Latet nicht kennt; im eigenen Text des Modells nach einem Neustart, sobald der
  Agent die Ausgabe, die sie gezeigt hat, nicht mehr sendet.
- In einer Antwort des Modells, die auf mehr als 256 Zeilen Werte zurückgegeben hat, die Zeilen nach
  der 256.: Latet merkt sich die ersten 256 und liest eine spätere als Zeile, die es nicht kennt.
- Nach einem Neustart, oder auf einem Server, sobald die Aufzeichnung der Unterhaltung fehlt, in der
  ersten Anfrage einer Unterhaltung, die weitergeht: Ein zurückgegebener Betrag, dessen Zahl auch
  die Zahl des Ersatzwerts eines anderen Werts ist (`4500.00` zurückgegeben, `4500.0` der Ersatzwert
  eines anderen Werts), wird für diesen Ersatzwert gehalten und bleibt im Klartext.
- Eine Wortfolge mit einer Ziffer, die das Modell anders gruppiert geschrieben und Latet mit ihren
  Buchstaben und Ziffern in einem Stück zurückgegeben hat (`North warehouse bay 7` als
  `northwarehousebay7`), wo sie so zurückkommt; außer einer Wortfolge mit mindestens 6 Ziffern,
  davon 4 hintereinander (`Pier 7 Dock 448219`), die auch nach ihren Buchstaben und Ziffern gesucht
  wird.
- Ein Betrag, an dem eine Einheit klebt (`4500.00EUR`) oder der mit einem Exponenten geschrieben ist,
  in einem Text.
- Ein Wert, den ein Tool verändert hat: eine Summe, ein Datum in einem anderen Format. Ein Wert, den
  Sie eingefügt haben, bevor er zurückgegeben wurde, in derselben Unterhaltung mit demselben Anbieter.
- Was vor Latet 0.19.0 zurückgegeben wurde, in einer Unterhaltung, die nach dem Update weitergeht:
  Beginnen Sie eine neue. Ein Wert, der nach einem Backup zurückgegeben wurde, das Sie dann
  wiederherstellen: Das Backup enthält keine Markierung von ihm.
- In Claude Code mit einem Plugin vor 0.19.0, etwa in einer Sitzung, die über das Update offen
  blieb: Ein Wert, den Ihnen nur der Text einer Antwort auf dem Bildschirm zeigt, wird nicht
  markiert und bleibt im Klartext, wo er in einem anderen Text zurückkommt, etwa in Ihrem. Starten
  Sie Claude Code nach dem Update neu.
- Nach einem *Vergessen* der Wert: Nichts von ihm wird aufbewahrt, seine Markierung eingeschlossen,
  und eine alte Unterhaltung, die weitergeht, kann ihn erneut senden. Beginnen Sie eine neue.
- Die Werte, die der Tresor eines API-Schlüssels zurückgibt, an eine Anwendung oder an die Agenten,
  die sein Token über das Gateway bedient: Ein solcher Tresor markiert nichts
  ([die API für Anwendungen](../../applications/#zweimal-maskiert-zweimal-wiederhergestellt)).

Ein Betrag mit 3 Ziffern oder weniger in einem Tool-Aufruf bleibt der Ersatzwert und wird gemeldet.

## Die Spalten wählen, die im Klartext bleiben

Der strikte Datenmodus maskiert jeden Wert, daher kann das Modell auch keinen Status und kein Datum
lesen: `SHIPPED` wird zu `QXWRLTE`, und ein Agent, der herausfinden soll, welche Bestellungen
verspätet versandt wurden, hat keine Anhaltspunkte. Die meisten Tabellen haben Spalten, die nichts
über eine Person aussagen, und das Dashboard schlägt sie vor.

Öffnen Sie in einem Austausch unter einer Tool-Ausgabe, die der strikte Datenmodus maskiert hat,
*Spalten auswählen, die im Klartext bleiben*. Jede Spalte der Ausgabe kommt mit einem Vorschlag und
seiner Begründung:

| Vorschlag | Für |
| --- | --- |
| **Im Klartext lassen** | ein Name, der auf IDs oder Codes hinweist, Datumsangaben von Ereignissen (`created_at`, `order_date`), Status (`status`, `state`), Ja oder Nein (`active`), Anzahlen (`qty`) |
| **Maskiert lassen** | in ihren Werten gefundene personenbezogene Daten oder ein geheimer Wert; ein Name, der Personen betrifft (`customer`, `created_by`, `doctor`), geheime Werte (`api_key`), Gesundheit, Überzeugungen oder Privatleben (`hiv_status`, `marital_status`); Freitext; Geburts- oder Sterbedaten |
| **Ihre Entscheidung** | Beträge; Datumsangaben, Ja oder Nein oder wenige Werte, die sich wiederholen, wenn der Name nicht sagt, was sie sind; die Spalten, zu denen es keinen Hinweis gibt |

Eine Spalte wird nur dann im Klartext vorgeschlagen, wenn ihr Name sagt, was sie enthält, und nichts
in ihren Werten personenbezogene Daten oder ein geheimer Wert ist: Dieselben Detektoren prüfen sie
wie alles andere. Das Format der Werte allein bringt eine Spalte nie in den Klartext, denn
Benutzernamen wiederholen sich genauso wie Status. Die Vorschläge sind ein Anfang: Sehen Sie sich
die Werte an, die neben jeder Spalte angezeigt werden, bevor Sie die Auswahl anwenden.

Die Spalten, die im Klartext vorgeschlagen werden, sind bereits angehakt.
*2 Spalten im Klartext lassen* fügt für jede eine Regel hinzu, etwa `{name: status, mask: false}`,
ganz oben in Ihren Einstellungen für das Projekt (*Dieses Projekt*) oder in Ihren globalen Regeln
(*Überall*): Von Ihren Regeln gewinnt die erste passende, daher maskiert eine allgemeinere Regel von
Ihnen wie `note_*` sie nicht wieder; eine Regel der `latet.yaml` des Projekts, die die Spalte
maskiert, gilt dort weiterhin, was auch immer Sie wählen. Die nächsten Ausgaben zeigen diese Spalten
unverändert. Nichts gilt, bevor Sie klicken.

- **Ermittelt, wenn Sie die Liste öffnen.** Die Spalten werden aus der Ausgabe gelesen, die der
  Verlauf aufbewahrt, auf Ihrem Rechner, und nichts Neues wird gespeichert. Mit `history: metadata`
  oder `off` gibt es keine Liste.
- **Die Einschätzung des lokalen Prüfers, wenn Sie fragen.** Ist der [lokale Prüfer](../llm-review/)
  eingeschaltet, sendet ihm *Lokalen Prüfer fragen* die Spaltennamen und einige Werte jeder Spalte
  und zeigt seine Einschätzung neben den Vorschlägen an. Sie wird nie von selbst übernommen.
- **Die eigenen Regeln eines Projekts bleiben.** Eine Spalte, die Ihre Einstellungen für ein Projekt
  maskieren, bleibt dort maskiert, was auch immer *Überall* hinzufügt: Die Liste weist darauf hin,
  und *Dieses Projekt* ändert sie. Eine Spalte, die die `latet.yaml` des Projekts maskiert, bleibt
  dort maskiert, was auch immer Sie wählen, und die Liste sagt, welche.
- **Nach einem Neustart** werden die Einstellungen eines Projekts bei seiner nächsten Sitzung
  geladen: Bis dahin kann die Auswahl nur in Ihre globalen Regeln gehen.
- **Codex und OpenCode** senden mit jeder Anfrage die ganze Unterhaltung, und Latet maskiert sie
  jedes Mal neu: Ab der nächsten Anfrage gehen auch die Ausgaben, die schon darin stehen, mit diesen
  Spalten im Klartext hinaus. In Claude Code bleibt eine Ausgabe so, wie das Plugin sie bei ihrem
  Eintreffen maskiert hat.

Für eine einzelne Spalte klicken Sie auf einen ihrer Werte: Das Fenster, das sich dann öffnet,
bietet *`status` in diesem Projekt nicht maskieren* an und sagt, wenn der Name einer Spalte nach
einer ID, einem Datum, einem Status oder einer Anzahl aussieht.

## Der Dump-Schutz

```yaml
dump_guard: 50
```

Eine Tool-Ausgabe, die mehr personenbezogene Werte enthält als diese Zahl (Namen, E-Mail-Adressen,
Telefonnummern, Identifikationsnummern...), wird zurückgehalten: Das Modell erhält stattdessen einen
kurzen Hinweis, der es auffordert, weniger Zeilen oder Zählungen abzufragen. Das Dashboard markiert
den Austausch mit *Zurückgehalten*. Nicht gesetzt oder 0: keine Grenze.

Im Profil `max` wird eine Tool-Ausgabe, wenn das [lokale Namensmodell](../../getting-started/installation/)
installiert ist, auch nach Namen und Anschriften gelesen: Die Texte und Schlüssel einer JSON-Ausgabe
werden auf einmal gelesen, und eine, die das Modell nicht innerhalb von fünf Sekunden lesen kann, wird
ebenso zurückgehalten, mit einem Hinweis, der das Modell auffordert, weniger Zeilen oder Felder
abzufragen. Nichts, was es darin gefunden hätte, geht im Klartext hinaus.

## Der Browser

Ein Agent, der einen Browser steuert, liest Seiten als Tool-Ausgaben: Accessibility-Snapshots, HTML,
die Ergebnisse von Skripten, Netzwerkantworten. Der strikte Datenmodus gilt für sie wie für alles
andere, Tabellen eingeschlossen.

Seine Screenshots sind Bilder: Ist die [Texterkennung](../images/) installiert, wird der Text darin
gelesen und maskiert, und jeder Wert wird mit seinem Ersatzwert überdeckt. Um in einem Projekt nur
die Bilder zu senden, die Latet gelesen und maskiert hat, oder gar keine:

```yaml
images: mask    # or block: no image or PDF is sent
```

## In einem Projekt

Diese Schlüssel funktionieren in [config.yaml](../../reference/configuration/), in der
[`latet.yaml`](../projects/) eines Projekts und in Ihren eigenen Einstellungen für ein Projekt. Die
Projektdatei kann nur Schutz hinzufügen:

| Schlüssel | In `latet.yaml` | In Ihren Einstellungen für das Projekt |
| --- | --- | --- |
| `data` | nur `strict` | `strict` oder `normal` |
| `data_tools` | ignoriert | zu Ihren hinzugefügt |
| `data_files` | hinzugefügt | zu Ihren hinzugefügt |
| `data_hosts` | hinzugefügt | zu Ihren hinzugefügt |
| `fields` | nur Regeln, die maskieren, mit einem dort maskierten Typ | jede Regel, `mask: false` eingeschlossen |
| `dump_guard` | nur niedriger | jeder Wert; 0 schaltet ihn aus |
| `images` | nur weniger Bilder: `mask`, dann `block` | `allow`, `mask` oder `block` |
| `ocr` | nur `auto` | `auto` oder `off` |

Ein Projekt, dessen Profil `max` ist, in seiner Datei oder in Ihren Einstellungen dafür, hat den
strikten Datenmodus eingeschaltet, sofern `data` dort oder in Ihren globalen Regeln nichts anderes
festlegt.
