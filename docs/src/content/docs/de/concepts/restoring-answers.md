---
title: Antworten wiederherstellen
description: Was von den Ersatzwerten zurückkommt, die ein Modell umgeschrieben hat, was Latet meldet, wo ein Ersatzwert übrig sein kann, was es nicht sehen kann, und die Regel, die einen Tool-Aufruf anhält.
---

Ein Modell, das Ersatzwerte bekommen hat, schreibt sie in seine Antwort, und Latet setzt die echten
Werte wieder ein, bevor Ihr Agent oder Ihre Anwendung sie liest. Ein Modell schreibt einen Ersatzwert
nicht immer so, wie es ihn bekommen hat: Es kann eine IBAN anders gruppieren, bei einer Telefonnummer
die Landesvorwahl weglassen, eine Person nur beim Vornamen nennen oder den Namen einer Stadt in seiner
eigenen Sprache schreiben. Ein solcher Ersatzwert ist kein Datenleck, denn der echte Wert hat das
Modell nie erreicht, aber bleibt er in der Antwort, bekommt jeder, der sie liest, einen falschen Wert:
eine Datei mit einer falschen IBAN, einen Kunden, der mit einem falschen Namen begrüßt wird.

Seit Latet 0.18.0 setzt Latet einen solchen Ersatzwert zurück, wo das sicher ist, in der
Schreibweise, die das Modell gewählt hat, und meldet jede Stelle, an der noch ein Ersatzwert übrig
sein kann. Diese Seite sagt, was das in der Unterhaltung eines Agenten abdeckt, über das Gateway oder
das Plugin für Claude Code, und in einer Wiederherstellung der
[API für Anwendungen](../../applications/#die-antwort-eines-modells), die eigene Regeln dafür hat, was
sie wiederherstellt (`shown`, `check`).

## Was zurückkommt

- **Ein Ersatzwert, wie er ausgegeben wurde**, auch in Groß- oder Kleinbuchstaben oder in einem Link
  kodiert, wie bisher.
- **Eine Nummer in anderer Schreibweise.** Eine Telefonnummer, eine IBAN, eine Kartennummer, eine
  Umsatzsteuer-Identifikationsnummer oder eine nationale Ausweisnummer, mit ihren Buchstaben und
  Ziffern in der richtigen Reihenfolge geschrieben, aber mit anderen Trennzeichen oder in anderer
  Groß- und Kleinschreibung (eine IBAN in Vierergruppen, `347-555-1234`, eine Telefonnummer ohne
  Landesvorwahl): Der Wert kommt in der Schreibweise des Modells zurück. Wo die Folge etwas anderes
  sein könnte (ein anderer Wert des Tresors hat sie, oder ein stillgelegter Ersatzwert, oder zwei
  Werte teilen sie), wo ein Buchstabe oder eine Ziffer an ihr hängt oder wo eine längere Nummer sie
  fortsetzt (`347 555 1234 99`), bleibt sie, wie sie geschrieben ist, und wird als `ambiguous`
  gemeldet.
- **Ein Teil des Namens einer Person.** Ein Vor- oder Nachname allein (`Hallo Luca,` für den
  Ersatzwert `Luca Ferri`), mit dem englischen Genitiv `'s`, als `Ferri, Luca` oder mit einer Initiale
  (`L. Ferri` liefert die echte Initiale und den echten Nachnamen). Ein Teil, der ein gewöhnliches Wort
  ist, kommt nie allein zurück: Mit dem Ersatzwert `Luca Gentile` bleibt `Gentile cliente`, wie es
  geschrieben ist, ebenso `the Green button`. Ein Ersatzwert aus einem Wort, das ein gewöhnliches
  Wort ist (`Serena`), kommt nur so zurück, wie er geschrieben ist: klein oder in Großbuchstaben
  (`una giornata serena`, `SERENA`) bleibt er, wie er geschrieben ist, als `name-part` gemeldet,
  wo diese Person im Umfang ist. Ein Teil, den die Ersatzwerte zweier Personen teilen,
  bleibt der Ersatzwert und wird als `ambiguous` gemeldet, und jeder vollständige Name kommt trotzdem
  zurück. Einen Vornamen, den das Modell übersetzt hat (`Luke` für `Luca`), errät Latet nicht: Er
  bleibt, wie er geschrieben ist.
- **Codes und Beträge des strikten Datenmodus.** Ein Code, den der
  [strikte Datenmodus](../production-data/#strikter-datenmodus) maskiert hat, aus mindestens 8
  Buchstaben und Ziffern, kommt auch anders gruppiert zurück, wie eine IBAN. Ein Betrag mit mindestens
  4 Ziffern, mit anderen Trennzeichen geschrieben (`9.974,76` für `9974.76`), kommt innerhalb der
  Argumente eines Tool-Aufrufs über seinen Wert zurück, in der Schreibweise des Modells, in jeder
  Runde einer Unterhaltung, der er gezeigt wurde (vor Latet 0.19.0 nur, wenn die Anfrage, auf die die
  Antwort folgt, ihn zum ersten Mal mitbrachte); im Text der Antwort bleibt er, wie er geschrieben
  ist, und wird als `number` gemeldet, so wie ein gerundeter oder gekürzter Betrag (`9,975`, `9974`)
  überall. Für einen als JSON-Zahl geschriebenen Ersatzwert gelten eigene Regeln ([Zahlen in einem
  Tool-Aufruf](#zahlen-in-einem-tool-aufruf)).

Eine Unterhaltung stellt nur die Ersatzwerte wieder her, die ihr gezeigt wurden: Ein Ersatzwert einer
anderen Unterhaltung oder eines API-Schlüssels bleibt, wie er geschrieben ist, und wird nicht gemeldet.
Eine Wiederherstellung der API für Anwendungen stellt jeden Ersatzwert aus dem Tresor des Schlüssels
wieder her, und einen Namensteil allein nur für die Personen, deren Ersatzwert ihr `shown` enthält.

## Was zurückkommt, was gemeldet wird, was nicht erkannt wird

Jede Zeile ist eine Art, wie ein Modell einen Ersatzwert umgeschrieben hat; jede Spalte ein Weg:

- **Wiederherstellen**: eine Wiederherstellung der API für Anwendungen, die keine Prüfung verlangt
  (das Wiederherstellen von Latet 0.17);
- **Geprüft**: eine Wiederherstellung mit `"check": true` und ohne `shown`, oder eines Schlüssels, der
  jede Wiederherstellung prüft;
- **`shown`**: eine Wiederherstellung mit `shown`, wie `latet-client` 0.2.0 sie sendet, und der
  n8n-Node der Version 2, wenn sein Masked Text ausgefüllt ist;
- **Antwort**: der Text der Antwort in einer Unterhaltung, über das Gateway oder das Plugin für
  Claude Code;
- **Tool-Aufruf**: die Argumente eines Tool-Aufrufs, über das Gateway;
- **Tool-Eingabe**: die Eingabe eines Tools in Claude Code mit dem Plugin, wie sein Hook sie
  sendet.

`R`: Der Wert kommt zurück, in der Schreibweise des Modells. Ein Grund: Die Stelle wird gemeldet, mit
diesem Grund (zwei, wenn beide zutreffen). `R, eines anderen`: Der Wert eines anderen Kunden kommt
zurück, wie ein falsches `shown` ihn liefert. `-`: nicht erkannt, so gelassen, wie es geschrieben ist,
ohne dass etwas gesagt wird. `entf.`: kein Fall dieses Wegs. `tests/data/coverage-matrix.md` im
Repository ist die Tabelle, die die Tests schreiben, während sie jede Zeile auf jedem Weg ausführen;
diese hier wird mit ihr abgeglichen.

| Was das Modell geschrieben hat | Wiederherstellen | Geprüft | `shown` | Antwort | Tool-Aufruf | Tool-Eingabe |
| --- | --- | --- | --- | --- | --- | --- |
| Der ganze Ersatzwert einer Person, wie ausgegeben | R | R | R | R | R | R |
| Der ganze Ersatzwert einer Person in Großbuchstaben | R | R | R | R | R | R |
| Der ganze Ersatzwert einer Person in Kleinbuchstaben | R | R | R | R | R | R |
| Eine E-Mail-Adresse, wie ausgegeben | R | R | R | R | R | R |
| Eine IBAN, wie ausgegeben | R | R | R | R | R | R |
| Eine Telefonnummer, wie ausgegeben | R | R | R | R | R | R |
| Eine Kartennummer, wie ausgegeben | R | R | R | R | R | R |
| Eine Stadt, wie ausgegeben | R | R | R | R | R | R |
| Ein Unternehmen, wie ausgegeben | R | R | R | R | R | R |
| Eine E-Mail-Adresse in Großbuchstaben | R | R | R | R | R | R |
| Eine IBAN in Kleinbuchstaben | - | R | R | R | R | R |
| Eine Stadt in Großbuchstaben | R | R | R | R | R | R |
| Eine Stadt in Kleinbuchstaben | R | R | R | R | R | R |
| Ein Unternehmen in Großbuchstaben | R | R | R | R | R | R |
| Ein Unternehmen in Kleinbuchstaben | R | R | R | R | R | R |
| Eine IBAN ohne Leerzeichen | - | R | R | R | R | R |
| Eine IBAN in Dreiergruppen | - | R | R | R | R | R |
| Eine IBAN in Kleinbuchstaben, die Gruppen mit Bindestrichen verbunden | - | R | R | R | R | R |
| Eine IBAN direkt an `IBAN:` | - | R | R | R | R | R |
| Eine Kartennummer ohne Leerzeichen | - | R | R | R | R | R |
| Eine Kartennummer in mit Bindestrichen verbundenen Gruppen | - | R | R | R | R | R |
| Eine Telefonnummer ohne Leerzeichen | - | `ambiguous` | R | R | R | R |
| Eine Telefonnummer ohne `+39` | - | `ambiguous` | R | R | R | R |
| Eine Telefonnummer als `338-914-0233` | - | `ambiguous` | R | R | R | R |
| Eine Telefonnummer als `(338) 914 0233` | - | `ambiguous` | R | R | R | R |
| Eine Telefonnummer in einem `tel:`-Link | - | `ambiguous` | R | R | R | R |
| Eine Telefonnummer in einem `wa.me`-Link | - | `ambiguous` | R | R | R | R |
| Eine Telefonnummer in JSON, als Zahl | - | `ambiguous` | R | R | R | R |
| Eine Telefonnummer in JSON, als Zeichenkette | - | `ambiguous` | R | R | R | R |
| Eine Telefonnummer als `0039...` | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Eine Telefonnummer mit einer `0` davor | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Eine Telefonnummer URL-kodiert (`%2B39...`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Eine IBAN direkt an einem Wort (`IBANIT60...`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Eine Telefonnummer auf zwei Zeilen verteilt | - | - | `ambiguous` | `ambiguous` | `digits` | `ambiguous` |
| Eine Telefonnummer durch Formatierung getrennt (`**338** 9140233`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Eine Telefonnummer durch HTML getrennt (`<b>338</b>9140233`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Eine Telefonnummer durch ein Komma getrennt | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Eine Telefonnummer durch drei Trennzeichen getrennt (` - `) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Die letzten 4 Ziffern einer IBAN (`mit der Endung 3456`) | - | - | `digits` | `digits` | `digits` | `digits` |
| Die letzten 4 Ziffern einer Kartennummer | - | - | `digits` | `digits` | `digits` | `digits` |
| Eine maskierte IBAN (`IT60 **** 3456`) | - | - | `digits` | `digits` | `digits` | `digits` |
| Eine IBAN ohne Länderkennung | - | - | `digits` | `digits` | `digits` | `digits` |
| Die letzten 3 Ziffern einer Kartennummer | - | - | - | - | - | - |
| Die ersten 6 Ziffern einer Kartennummer | - | - | - | - | - | - |
| Eine Telefonnummer in Worten | - | - | - | - | - | - |
| Eine Telefonnummer in Vollbreite-Ziffern | - | - | - | - | - | - |
| Ein Vorname allein | - | `name-part` | R | R | R | R |
| Ein Nachname allein | - | `name-part` | R | R | R | R |
| Ein Vorname mit `'s` | - | `name-part` | R | R | R | R |
| `Nachname, Vorname` | - | `name-part` | R | R | R | R |
| Ein Nachname in Kleinbuchstaben | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Ein Vorname allein, den die Ersatzwerte zweier Personen teilen | - | `name-part` | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Eine Initiale und der Nachname (`F. Rizzo`) | - | `name-part` | R | R | R | R |
| Der Vorname übersetzt (`Fabian Rizzo`) | - | `name-part` | R | R | R | R |
| Ein Spitzname oder eine Verkleinerungsform (`Fabietto`) | - | - | - | - | - | - |
| Ein transliterierter Name (`Фабио Риццо`) | - | - | - | - | - | - |
| Ein Name ohne seine Akzente (`Nicolo Zanardi` für `Nicolò Zanardi`) | - | `name-part` | R + `accents` | R + `accents` | R + `accents` | R + `accents` |
| Ein Teil, der ein gewöhnliches Wort ist (`Gentile cliente`, beim Ersatzwert `Luca Gentile`) | R | R | R + `name-part` | R + `name-part` | R + `name-part` | R + `name-part` |
| Ein in Anlehnung erfundener Ersatzwert (`fabio.rizzo@example.com`) | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Ein Unternehmen ohne seine Rechtsform | - | - | - | - | - | - |
| Ein Unternehmen mit `S.r.l.` statt `Srl` | - | - | - | - | - | - |
| Eine Stadt mit ihrem Namen in einer anderen Sprache, in der Tabelle (`Lucques`) | - | - | `translated` | `translated` | `translated` | `translated` |
| Eine Stadt mit ihrem Namen in einer anderen Sprache, nicht in der Tabelle (`Florence` für `Firenze`) | - | - | - | - | - | - |
| Eine E-Mail-Adresse mit großen Anfangsbuchstaben | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Eine ausgeschriebene E-Mail-Adresse | R | R | R + `name-part` | R + `name-part` | R + `name-part` | R + `name-part` |
| Der lokale Teil einer E-Mail-Adresse allein | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Ein Name aus einer erfundenen Adresse (`Hallo Nicola,`) | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Die Domain einer E-Mail-Adresse allein | R | R | R | R | R | R |
| Der Ersatzwert eines anderen Kunden, wie ausgegeben | R | R | R + `shown_mismatch` | - | - | - |
| Die IBAN eines anderen Kunden, anders gruppiert | - | R | R + `shown_mismatch` | - | - | - |
| Ein falsches `shown` (eines anderen Kunden) und `Hallo Fabio,` | - | `name-part` | R, eines anderen | entf. | entf. | entf. |
| Ein Betrag mit anderen Trennzeichen (`9,974.76`) | - | - | R | `number` | R | R |
| Ein Betrag als `9.974,76` | - | - | R | `number` | R | R |
| Ein gerundeter Betrag (`9,975`) | - | - | `number` | `number` | `number` | `number` |
| Ein gekürzter Betrag (`9974`) | - | - | `number` | `number` | `number` | `number` |
| Ein anders gruppierter Code (`AFT86593438`) | - | - | R | R | R | R |
| Ein Betrag mit 3 Ziffern (`99.7`) | - | - | - | - | - | - |
| Eine anders gruppierte IBAN in einem Text jenseits dessen, was ein Aufruf nachschlägt (eine lange Zahlentabelle) | - | `ambiguous` + `not-checked` | `ambiguous` + `not-checked` | R | R | R |
| Eine anders gruppierte IBAN, wo der Tresor der Unterhaltung nicht gefragt werden konnte | entf. | entf. | entf. | `ambiguous` + `not-checked` | `ambiguous` + `not-checked` | `ambiguous` + `not-checked` |

Einige Zeilen brauchen ein Wort mehr:

- **Ohne `shown` und ohne Unterhaltung** (die Spalte *Geprüft*) kommt ein Ersatzwert aus einer anderen
  Schreibweise nur zurück, wo er nicht der eines anderen Werts sein kann: die meisten IBANs und
  Kartennummern, nie eine Telefonnummer, und ein Namensteil kommt nie allein zurück.
- **Der Vorname übersetzt**: Der Nachname kommt zurück, und der übersetzte Vorname bleibt, wie das
  Modell ihn geschrieben hat, ohne dass etwas gesagt wird. **Ein Name ohne seine Akzente**: Der
  Nachname kommt zurück, und der Vorname wird als `accents` gemeldet.
- **Ein gewöhnliches Wort**: Der ganze Ersatzwert `Luca Gentile` kommt zurück, und `Gentile` allein
  bleibt, wie es geschrieben ist (als `name-part` gemeldet, wo diese Person im Umfang ist).
- **Eine ausgeschriebene E-Mail-Adresse** (`luca punkt ferri at ...`): Ihre Domain kommt zurück, und
  die Wörter ihres lokalen Teils werden gemeldet.
- **Ein anderer Kunde** in einer Unterhaltung: Ein Ersatzwert, der ihr nie gezeigt wurde, bleibt, wie
  er geschrieben ist.
- **Eine Telefonnummer in JSON, als Zahl**, in einem Tool-Aufruf oder einer Tool-Eingabe: an ihrer
  Stelle kommen die Ziffern der echten Nummer zurück, als Zahl, mit der Landesvorwahl, wo das Modell
  sie im Ersatzwert geschrieben hat.
- **`translated`** kennt die Namen in anderen Sprachen der drei Städte, aus denen Latet die Ersatzwerte
  von Städten zieht und die andere Sprachen anders nennen: Cremona, Lucca und Pavia (`Crémone`,
  `Lucques`, `Pavie`, `Pavía`). Die anderen Städte, aus denen es zieht, schreiben sich in den fünf
  Sprachen gleich, und eine Stadt, die außerhalb dieser Tabelle in einer anderen Sprache geschrieben
  ist, wird nicht erkannt.

Was keine Zeile zeigen kann: eine Umschreibung (`Ihr übliches Konto` für eine IBAN) und eine Zahl, die
das Modell aus Ersatzwerten berechnet hat (eine Summe erfundener Beträge, ein um einige Tage
verschobenes Datum), werden nicht erkannt.

## Was gemeldet wird

Jede Stelle hat einen einzigen Grund:

| Grund | Was es ist |
| --- | --- |
| `ambiguous` | Ein Ersatzwert in anderer Schreibweise, der nicht wiederhergestellt wird, weil er zu einem anderen Wert gehören oder gar kein Ersatzwert sein kann, oder ein Teil eines Namens, den zwei Personen teilen. |
| `name-part` | Ein Wort mit mindestens 3 Buchstaben, das Teil des Ersatzwerts einer Person ist und nicht wiederhergestellt wurde (kleingeschrieben, oder aus einer erfundenen Adresse genommen). |
| `digits` | Die letzten Ziffern eines Ersatzwerts, ohne den Rest (`Karte mit der Endung 4821`). |
| `number` | Ein Betrag des strikten Datenmodus, gerundet oder gekürzt geschrieben, oder im Text der Antwort mit anderen Trennzeichen. |
| `accents` | Ein Wort eines Ersatzwerts, mit anderen Akzenten oder ohne geschrieben (`Nicolo` für `Nicolò`). |
| `translated` | Eine Stadt eines Ersatzwerts, mit ihrem Namen in einer anderen Sprache geschrieben (`Lucques` für `Lucca`). |
| `not-checked` | Ein Teil der Antwort, den Latet nicht prüfen konnte: Darin kann ein Ersatzwert übrig sein. |

Eine Unterhaltung wird mit Regeln geprüft, die auf Agenten zugeschnitten sind, die Logs, Ports, Größen
und IDs schreiben:

- **`digits`** braucht mindestens die letzten 6 Ziffern eines Ersatzwerts. Vier oder fünf werden nur
  für eine Kartennummer, eine IBAN oder eine Telefonnummer gemeldet, die die Anfrage, auf die die
  Antwort folgt, zum ersten Mal mitbrachte, und nur nach einer Maske (`**** 4821`, `xx4821`) oder nach
  Wörtern, die letzte Ziffern ankündigen, direkt davor (`endet auf`, `letzte 4` und ähnliche, auf
  Deutsch, Englisch, Italienisch, Französisch und Spanisch). Eine bloße Folge von vier oder fünf
  Ziffern einer anderen Art wird nicht gemeldet.
- **`name-part`** liest die Personen, die der Unterhaltung gezeigt wurden, nie jemand anderen, und
  meldet einen Teil, der ein gewöhnliches Wort ist, nur dort, wo diese Person in der Anfrage war, auf
  die die Antwort folgt.
- **`not-checked`** deckt eine Antwort oder ihren Rest ab, die Latet nicht lesen konnte, während die
  Anfrage einen Ersatzwert trug: ein Inhaltstyp, der weder ein Ereignisstrom noch JSON ist, JSON,
  das sich nicht parsen lässt, ein Ereignis oder ein WebSocket-Frame, das sich nicht parsen lässt,
  ein Strom, der mitten in einem Ereignis endet. Es deckt auch eine Unterhaltung ab, deren Tresor
  nicht gefragt werden konnte: ein Speicher des Servers, der nicht antwortete, als die Ersatzwerte
  der Unterhaltung beurteilt wurden, oder eine Adresse, deren Domain er nicht nachschlagen konnte.
  Unter `hold` deckt es ein Element einer gestreamten Responses-Antwort ab, das weder eine ID noch
  seinen Platz in der Antwort (`output_index`) angibt, weil Latet es nicht von einem anderen
  unterscheiden kann. Text, den Latet ungelesen weitergibt, gilt nie als sauber.

## Zahlen in einem Tool-Aufruf

Seit Latet 0.19.0 kommt ein Ersatzwert, den das Modell als JSON-Zahl in die Argumente eines
Tool-Aufrufs (über das Gateway) oder in die Eingabe eines Tools (Claude Code mit dem Plugin)
geschrieben hat, als der echte Wert zurück, als Zahl an seiner Stelle geschrieben, und der Rest des
Aufrufs bleibt, wie das Modell ihn geschrieben hat. Die Ausgabe eines Tools nannte den Betrag
`4500.00`, das Modell las `2145.1` und ruft `{"amount": 2145.1}` auf: Das Tool erhält `4500.0`.
Latet 0.18 ließ dort den Ersatzwert stehen, gemeldet, weil der echte Wert mit der nächsten Anfrage
im Klartext an den Anbieter zurückgegangen wäre. Jetzt markiert Latet den Wert als zurückgegeben,
bevor der Aufruf den Agenten erreicht, und sucht ihn in den nächsten Anfragen ([wenn ein Wert
zurückgegeben wurde](../production-data/#wenn-ein-wert-zurückgegeben-wurde)).

Eine Zahl kommt zurück, wenn all dies gilt; sonst bleibt sie der Ersatzwert und wird gemeldet, und
mit `leftovers: hold` wird ihr Aufruf [angehalten](#einen-tool-aufruf-anhalten):

- Sie ist eine JSON-Zahl des Aufrufs, ganz, kein Teil einer Zeichenkette.
- Sie ist schlicht geschrieben, ohne Exponent, und mit dem Vorzeichen des Ersatzwerts; der Wert wird
  dann mit seinem eigenen geschrieben (das `-7713.20` einer Erstattung ergibt `-4500.05`).
- Sie hat mindestens 4 Ziffern, ebenso der Wert, ohne die Nullen, die die Nachkommastellen beenden.
- Beide behalten ihren Wert in einem Programm, das JSON-Zahlen als Double liest (JavaScript, Go,
  Rust): eine ganze Zahl bis höchstens 2<sup>53</sup> oder höchstens 15 Ziffern, gezählt ab der
  ersten, die nicht 0 ist.
- Der Wert braucht nicht mehr Nachkommastellen, als das Modell geschrieben hat: `2145.10` ergibt
  `4500.00`, und ein Ersatzwert, dessen Wert zwei Nachkommastellen braucht, mit einer geschrieben,
  bleibt.
- Die Zahl ist nicht die Zahl eines anderen Ersatzwerts der Unterhaltung.
- Sie ist der Ersatzwert eines Werts, der der Unterhaltung gezeigt wurde: ein exakter Ersatzwert, die
  Ziffern einer Telefonnummer oder einer Kartennummer, oder ein Betrag des strikten Datenmodus über
  seinen Wert.

| Das Modell schrieb | Sein Ersatzwert | Das Tool erhält | Warum |
| --- | --- | --- | --- |
| `2145.1`, `2145.10` | `2145.1`, für `4500.00` | `4500.0`, `4500.00` | die Nachkommastellen des Modells |
| `2145` | `2145.1` | `2145`, gemeldet als `number` | gekürzt |
| `2.1451e3`, `-2145.1` | `2145.1` | dasselbe, gemeldet als `ambiguous` | ein Exponent, in einem Stream; ein Vorzeichen |
| `214.5` für `850.0`; `944` für `120` | dasselbe | dasselbe, gemeldet als `ambiguous` | unter 4 Ziffern |
| `393136976854`, `3136976854` | `+39 313 697 6854` | `393389140233`, `3389140233` | die Ziffern einer Telefonnummer |
| `698765432` | `06 9876 5432` | dasselbe, gemeldet als `ambiguous` | ihre führende 0 verloren |
| `4916338506012748` | `4916 3385 0601 2748` | die Ziffern der Kartennummer | die Ziffern einer Kartennummer |
| `6011555544443333114` | `6011 5555 4444 3333 114` | dasselbe, gemeldet als `ambiguous` | über 2<sup>53</sup> |

Ein Aufruf, der als Objekt kommt, wie in einer ganzen Antwort der Messages API von Anthropic oder in
jeder Antwort der API von Gemini, und die Eingabe eines Tools in Claude Code werden von einem
JSON-Leser gelesen, bevor Latet ihre Zahlen sieht: Dort erreicht `2.1451e3` Latet als `2145.1` und
kommt zurück, und die `2145.10` des Modells kommt als `4500.0` zurück, derselbe Betrag mit den
Nachkommastellen, die der Leser behalten hat. Eine JSON-Ausgabe eines Tools, die einen Schlüssel
zweimal nennt, wird neu geschrieben ([was geschützt ist und was nicht](../protection-scope/#nicht-geschützt)),
ihre Zahlen so, wie Python sie schreibt: Wo der Wert mehr Nachkommastellen braucht, als dort
geschrieben sind (`2145.1` für den Ersatzwert `2145.10` von `4500.05`), lässt ein Aufruf, der die
Zahl kopiert, dem Tool den Ersatzwert, gemeldet.

Wo die Zahlen nicht wieder eingesetzt werden, bleibt ein als JSON-Zahl geschriebener Ersatzwert der
Ersatzwert, gemeldet, wie in Latet 0.18: mit der API von Gemini, wenn eine Anfrage die Argumente
stückweise gestreamt anfordert (`streamFunctionCallArguments`), deren Stücke so durchgehen, wie sie
kamen; mit einem Schlüssel der API für Anwendungen, dessen Token Agenten über das Gateway bedient, da
der Tresor eines API-Schlüssels nichts markiert; und in Claude Code mit einem Plugin vor 0.19.0 (eine
Sitzung, die während eines Updates offen blieb, behält das Plugin, mit dem sie gestartet wurde:
Starten Sie sie neu) oder mit einem Daemon vor 0.19.0. Jede Zahl wird außerdem gelesen wie der Rest
der Antwort, sodass eine Anzahl, deren Ziffern das Ende eines Ersatzwerts sind, als `digits`
gemeldet werden kann.

Eine Telefonnummer oder eine Kartennummer, die die Ausgabe eines Tools als ganze Zahl mit
Dezimalpunkt (`3389140233.0`) oder mit Minus schreibt, wird durch die Ziffern ihres Ersatzwerts
maskiert, auf dieselbe Weise geschrieben; ein Aufruf, der sie kopiert, lässt dem Tool den Ersatzwert,
gemeldet als `ambiguous`.

Ein Betrag, dessen Wert eine ganze Zahl mit 4 Ziffern ist, kommt mit den Nachkommastellen zurück,
die das Modell geschrieben hat: Das Tool erhält `4500.0` für `4500.00`, wo das Modell `2145.1`
schrieb. Seit Latet 0.19.4 hat ein neuer Ersatzwert einer Zahl mit Nachkommastellen nach dem Punkt
nie nur Nullen, sodass das Modell ihn nicht als ganze Zahl schreiben kann; ein früher vergebener
Ersatzwert behält sie (`7613.00`), und wo das Modell ihn als `7613` schreibt, erhält das Tool
`4500`. Ein Agent, der den Aufruf mit `4500` an das Modell zurücksendet, so wie er ihn erhalten hat
oder weil `JSON.stringify` von JavaScript `4500.0` als `4500` schreibt, sendet eine ganze Zahl mit 4
Ziffern, die nur in der Unterhaltung maskiert wird, der sie gezeigt wurde: In einer neuen
Unterhaltung oder sobald der Agent die Ausgabe des Tools nicht mehr sendet, etwa nach einer
Kompaktierung, geht sie im Klartext hinaus ([was im Klartext
bleibt](../production-data/#was-im-klartext-bleibt)). Claude Code, das den Aufruf so zurücksendet,
wie das Modell ihn geschrieben hat, ist nicht betroffen, ebenso wenig ein Betrag mit mindestens 5
Ziffern.

**In Claude Code.** Der Hook des Plugins schreibt jede Zahl, die der Daemon wieder einsetzt, in die
Eingabe des Tools und verweigert den Aufruf, wo sie sich nicht als dieselbe Zahl zurücklesen lässt.
Claude Code behält den Aufruf in der Unterhaltung so, wie das Modell ihn geschrieben hat, und sendet
diesen an das Modell zurück, nie die Zahl, die das Tool erhalten hat: Das wurde mit Claude Code
2.1.350 geprüft, in der laufenden Unterhaltung, mit `--resume` und `--continue`, in der Anfrage einer
Kompaktierung, in einem Subagenten und im Transkript der Sitzung, und die tägliche Prüfung von Latet
führt die neueste Version von Claude Code auf dieselbe Weise aus. Der Hook prüft es auch in jeder
Runde: Enthält eine Kopie eines Aufrufs, in den er eine Zahl geschrieben hat, eine andere Zahl als
die des Modells, stoppt er die Anfrage. Der Aufruf bleibt in der Unterhaltung, daher sagt die
Meldung, dass Sie mit `/clear` eine neue beginnen sollen, und der Hook setzt für den Rest dieser
Sitzung von Claude Code keine Zahl mehr wieder ein. Er setzt auch keine in einem Aufruf ohne ID
wieder ein, und keine mehr nach 2.000 Aufrufen mit wieder eingesetzten Zahlen in einem Prozess von
Claude Code. Was der Hook nicht sieht: die Anfrage, die eine Kompaktierung sendet, und in einer
Sitzung, die in einem neuen Prozess fortgesetzt wird, die Aufrufe des alten. Die tägliche Prüfung
führt die Kommandozeile von Claude Code aus, nicht seine IDE-Erweiterungen, Claude Desktop oder eine
bei Claude angemeldete Sitzung, und die abschließende Prüfung des Daemons liest einen Betrag des
strikten Datenmodus nicht als Geheimnis: Sie würde keinen stoppen, den Claude Code im Klartext
zurückgesendet hat.

## Im Dashboard

Ein Austausch mit einer Stelle bekommt in **Live** die Markierung *Ersatzwert möglicherweise übrig*,
nach der **Live** filtern kann. Seine Seite sagt über der Antwort, an wie vielen Stellen ein Ersatzwert
übrig sein kann und aus welchen Gründen, und markiert jede Stelle in der Antwort, wie das Modell sie
geschrieben und wie Ihr Agent sie bekommen hat ([Details einer Anfrage](../../dashboard/#details-einer-anfrage)).
Eine Stelle, deren Position nicht aufbewahrt wurde (die in Stücken übertragenen Argumente eines
Tool-Aufrufs, einige Arten von Tool-Aufrufen), wird ohne Markierung gezählt. Die Eingabe eines
Tools, die das Plugin für Claude Code mit einer Stelle wiederhergestellt hat, ist ein eigener
Eintrag, eine *Tool-Eingabe*. Mit Latet Enterprise erhält das SIEM die Stellen jedes Austauschs nach
Grund gezählt (`leftovers`) und für eine solche Eingabe ein Ereignis `leftover`, ein Ereignis
`stopped`, wenn sie angehalten wurde ([SIEM](../../enterprise/siem/#ereignisfelder)).

## Einen Tool-Aufruf anhalten

Die Regel `leftovers` entscheidet, was mit einer Antwort mit einer Stelle geschieht:

- **`report`**, die Voreinstellung: Die Antwort geht weiter, und der Austausch zeigt jede Stelle.
- **`hold`**: Ein Tool-Aufruf mit einer Stelle oder mit einer Prüfung, die nicht laufen konnte, wird
  angehalten, bevor er ausgeführt wird, ebenso eine Antwort oder ihr Rest, die Latet nicht lesen
  konnte, während die Anfrage einen Ersatzwert trug. Text, den Latet lesen konnte und der kein
  Tool-Aufruf ist, geht immer weiter: Eine Stelle im Fließtext wird gemeldet, nie angehalten.

Sie wird auf der Seite **Regeln** des Dashboards eingestellt (*Schutz*, *Tool-Aufrufe, in denen ein
Ersatzwert übrig sein kann*) oder in `config.yaml` (`leftovers: hold`). Auch ein
[Projekt](../projects/) kann sie setzen: Die `latet.yaml` eines Repositorys kann nur anhalten, und Ihre
eigenen Einstellungen für ein Projekt können melden, wo die globale Regel anhält, eine Lockerung, die
auf Ihre Freigabe wartet. Mit Latet Enterprise hält eine Unternehmensvorgabe mit `leftovers: hold` für
alle an, in jedem Projekt ([gesperrte Regeln](../../enterprise/locked-rules/)). Eine Regeldatei trägt
sie mit sich ([Export und Import](../export-import/)): Ihr Import fügt `hold` hinzu und hält ein
`report` zurück, das Ihre Einstellung lockern würde. Auf einem Latet-Server ist sie eine der Regeln
jeder Person und jedes API-Schlüssels.

Was jeder Agent zeigt, wenn ein Aufruf angehalten wird:

- **Claude Code mit dem Plugin**: Der Hook verweigert den Tool-Aufruf, und Claude Code zeigt ihn als
  Fehler des Tools, mit den Worten von Latet: *Latet held this call to the tool Bash: a fake may
  be left in its input (digits). It was not run (the rule leftovers: hold); the call is in Latet's
  dashboard.* Das Modell liest sie als Ergebnis des Tools und macht weiter; schreibt es den Aufruf
  mit derselben Stelle erneut, wird auch dieser verweigert. Die anderen Aufrufe derselben Antwort
  werden einzeln beurteilt, und ein sauberer wird ausgeführt.
- **Codex**, über HTTP und über seinen WebSocket: Die Antwort endet mit `response.failed` und dem Code
  `invalid_prompt`, mit den Worten von Latet. Codex zeigt die Runde mit ihnen als fehlgeschlagen und
  versucht es nicht erneut. Über den WebSocket schließt Latet danach die Verbindung, und Codex öffnet
  für seine nächste Runde eine neue.
- **Ein Agent, der die Messages-API von Anthropic** über das Gateway spricht: Der Strom endet mit einem
  Fehler `invalid_request_error` mit den Worten von Latet, und eine ganze Antwort wird mit 400 und
  denselben Worten abgelehnt. Wenn der angehaltene Aufruf die Antwort eröffnet, kann ein Client ohne
  Streaming erneut fragen (Claude Code tut das) und bekommt diese 400.
- **Die API von Gemini**: eine 400 `INVALID_ARGUMENT` mit den Worten. Die Stücke eines gestreamten
  Arguments (`partialArgs`) gehen leer hinaus, bis das ganze Argument geprüft ist.
- **Chat Completions**: Der Strom endet mit dem üblichen Stopp von Latet, einem Fehler mit den Worten.
- **Eine Antwort ohne Streaming**, bei jedem Protokoll: 400 mit den Worten.

Ein angehaltener Aufruf wird beurteilt, wenn er endet, also haben die Aufrufe derselben Antwort, die
vor ihm endeten, den Agenten bereits erreicht, und ein Agent kann sie ausgeführt haben (Codex führt
einen Aufruf aus, sobald er endet). Die Worte sind auf Englisch, wie alle Ablehnungen von Latet. Der
Austausch wird als blockiert markiert, mit der Markierung *Ersatzwert möglicherweise übrig*; mit Latet
Enterprise zählen die Berichte ihn unter den Stopps, als `leftover`.
