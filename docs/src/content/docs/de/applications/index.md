---
title: Die API für Anwendungen
description: Text aus Ihren eigenen Programmen analysieren, maskieren und wiederherstellen, mit einem API-Schlüssel eines Latet-Servers.
sidebar:
  label: Überblick
---

Latet schützt, was ein Agent an ein Modell sendet. Programme senden sensiblen Text aber auch an
andere Stellen: ihre Logs an Datadog, Splunk oder Elastic, ihre Dokumente an den Index einer
RAG-Anwendung. Mit der API für Anwendungen bittet ein Programm einen Latet-Server, mit dem Token
eines API-Schlüssels, darum:

- einen Text zu **analysieren** (`scan`): was darin sensibel ist, und wo;
- ihn zu **maskieren** (`mask`): derselbe Text mit realistischen Ersatzwerten anstelle seiner Werte;
- ihn **wiederherzustellen** (`unmask`): die echten Werte wieder anstelle der Ersatzwerte;
- Werte zu **vergessen** (`forget`): sie aus dem Tresor des Schlüssels zu entfernen, wenn eine Person
  verlangt, dass ihre Daten daraus entfernt werden ([Werte vergessen](forget/)).

Sie ist eine Funktion des Latet-Servers: API-Schlüssel und ihre Tokens gibt es nur dort, und ein
Rechner ohne Server hat nichts davon. Um sie auf Ihrem eigenen Rechner auszuprobieren, starten Sie
dort einen Community-Server mit dem Serverprofil von `compose.yaml`
([Serverbetrieb](../concepts/server-operations/)).

Was sie mehr bietet als eine Schwärzungsregel:

- **Jedes Mal derselbe Ersatzwert.** Ein Wert erhält in jedem Aufruf, auf jeder Instanz des Servers
  denselben Ersatzwert, solange der Tresor des Schlüssels ihn behält. In einem Log-Dienst
  funktionieren Diagramme und Suchen weiter, und ein Kunde lässt sich über Logs vieler Tage verfolgen,
  ohne dass jemand sieht, wer er ist. In einem RAG-Index bleibt eine Person über alle Dokumente
  dieselbe Person.
- **Ein Tresor für den ganzen Ablauf.** Dokumente und Fragen, die mit demselben Schlüssel maskiert
  werden, teilen ihre Ersatzwerte. So arbeitet ein Modell mit stimmigen Ersatzwerten, und `unmask`
  setzt die echten Werte in seine Antwort wieder ein.
- **Umkehrbar, unter Kontrolle.** Wiederherstellen ist eine eigene Berechtigung, es erreicht nur die
  Ersatzwerte des Schlüssels, und jede Wiederherstellung über die API für Anwendungen wird im
  Administrationsprotokoll des Servers festgehalten.

Zwei Seiten führen durch die beiden Einsätze, für die sie gebaut wurde: [Logs](logs/) und
[RAG](rag/). Die [HTTP-Referenz](../reference/apps-api/) beschreibt den Vertrag für Programme in jeder
Sprache, und mit der [OpenAPI-Beschreibung](../../apps-api.openapi.json) der API lässt sich ein Client
dafür erzeugen. Python-Programme können das Paket [`latet-client`](https://pypi.org/project/latet-client/)
verwenden, das mit LangChain zusammenarbeitet, und n8n-Workflows die [Latet-Nodes für n8n](n8n/).

## Ein erster Aufruf

Ein Programm sendet eine Liste von Texten und erhält eine Liste zurück, in derselben Reihenfolge:

```sh
printf 'Authorization: Bearer %s' "$(cat shop.key)" | curl -sS -H @- \
  -H "Content-Type: application/json" \
  -d '{"texts": ["Bitte erstatten Sie die Bestellung von mario.rossi@acme.it auf IT60X0542811101000000123456."]}' \
  https://latet.acme.lan/_latet/apps/v1/mask
```

```json
{"results": [{"text": "Bitte erstatten Sie die Bestellung von tommaso.gallo@margie-6e5a.example auf IT17F3945471087320356678487.",
  "replacements": [{"type": "EMAIL", "class": "pii", "start": 39, "end": 72},
                   {"type": "IBAN", "class": "pii", "start": 77, "end": 104}],
  "counts": {"EMAIL": 1, "IBAN": 1}}]}
```

`shop.key` enthält das erste Token des Schlüssels, das `keys add` schreibt
([weiter unten](#api-schlüssel-und-tokens)).
`printf`, das die Shell selbst ausführt, übergibt den Header über die Standardeingabe an curl
(`-H @-`). So steht das Token nicht in der Befehlszeile von curl, wo andere Benutzer des Rechners es
lesen könnten. Die Ersatzwerte sind die des Schlüssels: Ein anderer Schlüssel oder ein anderer Server
liefert andere. Mit einem Token, das wiederherstellen darf, kommt derselbe Text, an
`/_latet/apps/v1/unmask` gesendet, so zurück, wie er war, mit `"restored": 2`; mit `"check": true`
gesendet, sagt die Antwort außerdem mit einem leeren `unrestored`, dass kein Ersatzwert darin
geblieben ist ([die Antwort eines Modells](#die-antwort-eines-modells)).

## API-Schlüssel und Tokens

Ein API-Schlüssel ist ein Bereich auf dem Server: seine Regeln, sein Tresor mit Ersatzwerten, sein
Verlauf. Er kann mehrere **Tokens** haben, die Geheimnisse, die in diesem Bereich handeln, und jedes
Token hat seine eigenen **Berechtigungen**:

| Berechtigung | Was das Token darf |
| --- | --- |
| `scan` | Sagen, was ein Text enthält und wo, ohne etwas zu ändern. |
| `mask` | Die Werte eines Textes durch die Ersatzwerte des Schlüssels ersetzen. Ein Token, das maskieren darf, darf auch analysieren. |
| `unmask` | Die echten Werte wieder anstelle der Ersatzwerte des Schlüssels einsetzen. |
| `forget` | Werte aus dem Tresor des Schlüssels entfernen ([Werte vergessen](forget/)). Keine andere Berechtigung schließt sie ein. |

Geben Sie jedem Programm nur, was es braucht. Eine Anwendung, die ihre Logs versendet, braucht
`mask`; das Support-Tool, das eine aus dem Log-Dienst kopierte Zeile liest, braucht `unmask`; eine
RAG-Anwendung, die ihre Dokumente maskiert und die Antwort des Modells wiederherstellt, braucht beides.

```sh
latet server --server https://latet.acme.lan keys add "Shop" --out shop.key
latet server --server https://latet.acme.lan keys add-token "Shop" shipper --mask --out shipper.token
latet server --server https://latet.acme.lan keys add-token "Shop" support --unmask --out support.token
latet server --server https://latet.acme.lan keys tokens "Shop"
```

Das erste Token eines Schlüssels, das `keys add` erzeugt, hat `scan`, `mask` und `unmask`, ebenso das
Token jedes Schlüssels, der angelegt wurde, bevor Tokens Berechtigungen hatten: Diese Schlüssel
funktionieren wie bisher. Keines davon darf vergessen: `forget` erhält ein eigenes Token
(`keys add-token "Shop" erasure --forget`). Das erste Token des Schlüssels hat außerdem eine Adresse
für Modelle, das [Gateway](../getting-started/server/#einem-programm-einen-api-schlüssel-geben), und
bedient darüber die Agenten des Schlüssels: `keys tokens` kennzeichnet es mit
`serves agents (has an address)`, damit es nicht anstelle eines Tokens widerrufen wird, das mit
denselben Berechtigungen hinzugefügt wurde. Ein Token, das mit `keys add-token` erstellt wurde, hat
keine Adresse, welche Berechtigungen es auch hat, `--mask --unmask` eingeschlossen: Das Gateway und
die Bridge des Plugins lehnen es ab (403), und es kann nur die API für Anwendungen aufrufen.

Jedes Token lässt sich einzeln stoppen: `keys tokens "Shop" --revoke t_4kxq2m7zap` widerruft eines
anhand der ID, die `keys tokens` auflistet, innerhalb von Sekunden auf jeder Instanz. `keys rotate
"Shop" --token t_4kxq2m7zap --out shipper.token` ersetzt dieses Token durch ein neues, mit neuem
Geheimnis und neuer ID, demselben Namen und denselben Berechtigungen; ein Schlüssel mit nur einem
Token braucht kein `--token`. Jede Änderung steht im Administrationsprotokoll (`token.added`,
`token.revoked`, `key.rotated`), mit den IDs der Tokens, nie mit einem Geheimnis.

Die API für Anwendungen nimmt nur Tokens von API-Schlüsseln an: Das Rechnertoken einer Person wird
abgelehnt (403), ebenso eine Anfrage, die eine Webseite stellt. Personen verwenden ihr Dashboard.

## Prosa und Daten

Für die Texte eines Aufrufs nehmen `scan` und `mask` eine Art (`kind`) an:

- `prose` (der Standard): Text, den Menschen geschrieben haben, etwa Nachrichten, Tickets und
  Dokumente. Er wird maskiert, wie das Gateway Ihre eigenen Nachrichten maskiert.
- `data`: Logs, Datensätze, die Ausgabe eines Programms. Sie werden maskiert, wie das Gateway die
  Ausgabe eines Tools maskiert.

Der Unterschied liegt in dem, was wahrscheinlich ist: Im Profil `balanced` werden Namen nur in Prosa
gesucht (mit dem auf dem Server installierten
[lokalen Namensmodell](../concepts/server-operations/#erkennungsmodelle-auf-einem-server)), und eine
Ziffernfolge zählt nur in Prosa als Telefonnummer, während sie in einem Log weit öfter eine ID ist. Mit
`phone_regions: [IT]` in den Regeln des Schlüssels erhält die Nummer in
`Rufen Sie mich morgen unter 3471234567 an.` als Prosa einen Ersatzwert und bleibt als Daten, wie sie
ist. Ein JSON-Dokument, das als Text gesendet wird, wird als Text maskiert und behält sein Layout,
sodass die Positionen in der Antwort Positionen darin sind.

## Was eine Maskierung liest

`scan` und `mask` verwenden die Einstellungen des Schlüssels, wie sie beim Eintreffen des Aufrufs
sind: die eigenen Regeln des Schlüssels über den gemeinsamen Einstellungen des Servers, wie es das
Gateway für die Anfragen des Schlüssels tut. Es gibt keine Regeln nur für die API. Sie werden mit
`latet server config --key` und `latet server rules --key` gesetzt
([gemeinsame Einstellungen und Regeln von API-Schlüsseln](../getting-started/server/#gemeinsame-einstellungen-und-regeln-von-api-schlüsseln-festlegen)).

- **Der lokale Prüfer** liest, wenn die Regeln des Schlüssels einen festlegen, jeden Text eines
  `mask`-Aufrufs vor der Antwort, was auch immer `llm_review.inline` für das Gateway sagt: Eine
  Anwendung hat keinen späteren Zeitpunkt. Er erhält `llm_review.budget_ms`, wenn gesetzt, sonst 30
  Sekunden. Ein Text, dessen Prüfung scheitert, folgt `llm_review.on_failure`: Mit `stop` (dem
  Standard) lautet die Antwort `blocked`, mit `send` kommt der Text so zurück, wie ihn die
  Regeln maskiert haben. Bei einem ausgefallenen Prüfer wird also jeder Text blockiert, bis er wieder
  antwortet.
- **`scan` führt den lokalen Prüfer nicht aus.** Der Prüfer bringt dem Tresor bei, was er findet, und
  eine Analyse mit `scan` ändert nichts. Bei einem Schlüssel mit Prüfer kann `scan` weniger melden,
  als `mask` ersetzt.
- **Der Live-Prüfer hält den Text einer Anwendung nie zurück.** Eine Anwendung kann nicht auf einen
  Menschen warten: Ein Text wird allein von den Regeln und dem lokalen Prüfer maskiert, auch wenn die
  Regeln des Schlüssels den Live-Prüfer einschalten.
- **Der Dump-Schutz** gilt für `data`-Texte wie für die Ausgabe eines Tools: Einer, der mehr
  personenbezogene Werte enthält, als `dump_guard` erlaubt, erhält `blocked`.

Ein blockierter Text kommt als `{"blocked": "<Grund>"}` ohne Text zurück, und der Grund nennt keinen
Wert. Wenn im Aufruf etwas eingeschränkt lief (ein Detektor, der einen Text nicht lesen konnte, eine
Prüfung, die nicht fertig wurde), sagt die Antwort das in `"degraded"`, mit den Namen dessen, was es
betraf, etwa `ner` oder `llm-review`.

## Zweimal maskiert, zweimal wiederhergestellt

`mask` hält jeden Wert, den es findet, für echt, auch die eigenen Ersatzwerte des Schlüssels: Niemand
kann einer Zeichenkette ansehen, ob sie ein Ersatzwert ist oder ein echter Wert, der wie einer aussieht.
Ein zweimal maskierter Text enthält Ersatzwerte von Ersatzwerten, und eine Wiederherstellung führt ihn
um einen Schritt zurück:

| Schritt | Text |
| --- | --- |
| Original | `Schreiben Sie an mario.rossi@acme.it` |
| Maskiert | `Schreiben Sie an tommaso.gallo@margie-6e5a.example` |
| Erneut maskiert | `Schreiben Sie an simone.desantis@humongous-0e54.example` |
| Einmal wiederhergestellt | `Schreiben Sie an tommaso.gallo@margie-6e5a.example` |

Maskieren Sie einen Text einmal, ausgehend vom Original. Das Gateway folgt derselben Regel: Ein Text,
der über die API maskiert und dann über das Gateway von Latet an ein Modell gesendet wird, wird dort
erneut maskiert, und die Antwort des Modells kommt mit den Ersatzwerten der API zurück. Eine
RAG-Anwendung sendet den maskierten Text deshalb direkt an das Modell und stellt die Antwort über die
API wieder her ([RAG](rag/)).

Wenn eine Unterhaltung mit dem Modell weitergeht, senden Sie ihm die maskierten Texte zurück: Ihre
maskierten Prompts und die Antworten des Modells, so wie es sie geschrieben hat, mit ihren
Ersatzwerten, nie die wiederhergestellten. Eine Anwendung hat beide Texte, daher markiert der Tresor
eines API-Schlüssels die Werte nicht, die er zurückgibt, wie es die Unterhaltung eines Agenten über
das Gateway tut ([wenn ein Wert zurückgegeben wurde](../concepts/production-data/#wenn-ein-wert-zurückgegeben-wurde)):
Erneut maskiert, würde eine wiederhergestellte Antwort als neuer Text maskiert, und ein Wert, den der
strikte Datenmodus in einer Tabelle maskiert hat, ginge in der Prosa im Klartext hinaus. Die
Agenten, die das Token eines API-Schlüssels über das Gateway bedient, teilen diesen Tresor: Auch was
ihnen zurückgegeben wird, wird nicht markiert, und ein Ersatzwert, den das Modell als JSON-Zahl in
einen Tool-Aufruf schreibt, bleibt der Ersatzwert, gemeldet, wie in Latet 0.18.

## Die Antwort eines Modells

Wiederherstellen setzt einen Ersatzwert dort zurück, wo der Text ihn so enthält, wie er ausgegeben
wurde, auch in Groß- oder Kleinbuchstaben oder in einem Link kodiert. Ein Modell schreibt ihn nicht
immer so: Es kann eine IBAN in Vierergruppen gliedern, bei einer Telefonnummer die Landesvorwahl
weglassen, eine Person nur beim Vornamen nennen oder den Namen einer Stadt in seiner eigenen Sprache
schreiben. Ein solcher Ersatzwert ist kein Datenleck, denn der echte Wert hat das Modell nie erreicht,
aber bleibt er in der Antwort, bekommt eine Person oder eine Datei einen falschen Wert: einen Kunden,
der mit dem Vornamen des Ersatzwerts begrüßt wird, eine falsche IBAN in einer Zahlungsanweisung.

Seit Latet 0.18.0 kann eine Wiederherstellung **geprüft** werden: Dann setzt sie einen solchen
Ersatzwert zurück, wo das sicher ist, in der Schreibweise, die das Modell gewählt hat, und listet die
Stellen auf, an denen noch ein Ersatzwert stehen kann. Eine Wiederherstellung wird geprüft, wenn sie
`"check": true` oder `shown` sendet (unten), oder wenn ein Administrator jede Wiederherstellung ihres
Schlüssels prüfen lässt ([weiter unten](#jede-wiederherstellung-eines-schlüssels-geprüft)); jede
andere wird so wiederhergestellt, wie Latet 0.17 es tat, jedes Ergebnis nur mit seinem Text und
`restored`, im selben Tempo. Eine geprüfte Wiederherstellung dauert länger: bei Logzeilen etwa doppelt
so lange ([wie schnell es ist](#wie-schnell-es-ist)).
[Antworten wiederherstellen](../concepts/restoring-answers/#was-zurückkommt-was-gemeldet-wird-was-nicht-erkannt-wird)
hat die Tabelle dessen, was zurückkommt, was aufgelistet und was nicht erkannt wird, hier und in den
Unterhaltungen von Agenten.

Senden Sie neben den Texten in `shown` den maskierten Text, den das Modell für jeden bekommen hat:

```sh
printf 'Authorization: Bearer %s' "$(cat support.token)" | curl -sS -H @- \
  -H "Content-Type: application/json" \
  -d '{"texts": ["Erledigt: Die Erstattung für tommaso.gallo@margie-6e5a.example geht auf IT17 F394 5471 0873 2035 6678 487.",
                 "Wir rufen Sie unter 351 555 0123 zurück."],
       "shown": ["Bitte erstatten Sie die Bestellung von tommaso.gallo@margie-6e5a.example auf IT17F3945471087320356678487.",
                 null]}' \
  https://latet.acme.lan/_latet/apps/v1/unmask
```

```json
{"results": [{"text": "Erledigt: Die Erstattung für mario.rossi@acme.it geht auf IT60 X054 2811 1010 0000 0123 456.",
              "restored": 2, "restored_parts": 0, "unrestored": []},
             {"text": "Wir rufen Sie unter 351 555 0123 zurück.", "restored": 0, "restored_parts": 0,
              "unrestored": [{"type": "PHONE", "class": "pii", "start": 20, "end": 32, "reason": "ambiguous"}]}]}
```

Die IBAN kommt in den Vierergruppen des Modells zurück. Die Telefonnummer des zweiten Texts, ohne
Landesvorwahl geschrieben und ohne maskierten Text gesendet, kann ein Ersatzwert des Schlüssels sein
oder jede andere Nummer: Sie bleibt, wie sie geschrieben ist, und ihre Stelle wird aufgelistet.

**Was aus einer anderen Schreibweise zurückkommt.** Die Ersatzwerte von Telefonnummern, IBANs,
Kartennummern, Umsatzsteuer-Identifikationsnummern und nationalen Ausweisnummern, mit ihren Buchstaben
und Ziffern in der richtigen Reihenfolge geschrieben (der kompakte Schlüssel des Ersatzwerts), aber in
anderer Groß- und Kleinschreibung oder mit anderen Trennzeichen (Leerzeichen, Bindestrichen, Punkten,
Schrägstrichen und Klammern, eines oder zwei zwischen zwei Zeichen, nie ein Zeilenumbruch), und eine
Telefonnummer auch ohne Landesvorwahl. Der Wert kommt in der Schreibweise und Groß- und Kleinschreibung
des Modells zurück. Ein Ersatzwert kommt so nur zurück, wenn all dies gilt, und wird sonst als
`ambiguous` aufgelistet:

- `shown` enthält ihn, und mindestens 8 seiner Buchstaben und Ziffern wurden zufällig gezogen (die,
  die Latet aus dem Wert übernimmt, etwa die Landesvorwahl und die erste Ziffer einer Telefonnummer,
  oder berechnet, etwa Prüfziffern, zählen nicht); oder, wo `shown` ihn nicht enthält, er ist eine
  IBAN oder eine Kartennummer mit mindestens 12 gezogenen Zeichen, mit all ihren Buchstaben und Ziffern geschrieben:
  die meisten IBANs und Kartennummern, nicht eine IBAN mit 15 Zeichen oder eine Kartennummer mit 13
  Ziffern, und nie eine Telefonnummer, eine Umsatzsteuer-Identifikationsnummer oder eine Ausweisnummer.
  Eine Ziffernfolge, die niemandem gehört (eine Bestellnummer, ein Datum), kann zufällig den Ziffern
  eines kurzen Ersatzwerts gleichen und käme sonst als die echte Nummer eines anderen Kunden zurück;
- sein kompakter Schlüssel ist der der Ersatzwerte eines einzigen Werts im Tresor des Schlüssels
  (dieselbe Nummer in zwei Schreibweisen zählt als einer), und nicht der eines Werts, den der Tresor
  kennt, oder eines Ersatzwerts, den er stillgelegt hat;
- die Folge enthält keinen Wert, den der Tresor kennt, gleich welcher Art, und hat so viele Buchstaben
  und Ziffern wie der Wert;
- kein Buchstabe und keine Ziffer hängt an ihr, und keine Zahl setzt sie über ein Trennzeichen hinweg
  fort (`347 555 1234 99` ist eine längere Nummer).

Mit `shown` kommt eine Person, deren Ersatzwert es enthält, auch über einen allein geschriebenen Teil
des Namens mit mindestens 3 Buchstaben zurück (`Hallo Luca,` für den Ersatzwert `Luca Ferri` liefert
den echten Vornamen), mit dem englischen Genitiv `'s`, als `Ferri, Luca` oder nach einer Initiale
(`L. Ferri` liefert die echte Initiale und den echten Nachnamen). Ein Teil, der ein gewöhnliches Wort
ist, kommt nie allein zurück: Mit dem Ersatzwert `Luca Gentile` bleibt `Gentile cliente`, wie es
geschrieben ist, und wird mit `shown` als `name-part` aufgelistet. Ohne `shown` kommt ein Name nur als
Ganzes zurück, denn ein Teil allein kann ein gewöhnliches Wort oder der Name einer anderen Person sein.
Ein Teil, den zwei Personen aus `shown` gemeinsam haben, oder eine Nummer, die zwei Werte
beanspruchen, wird nicht wiederhergestellt. Eine Anrede vor einem Namen (`Herr`, `Frau`, `Dr.`) wird
nie aufgelistet.

**Strikter Datenmodus.** Bei einem Schlüssel, dessen Regeln jeden Wert von JSON-Dokumenten, Tabellen
und `data`-Texten maskieren ([strikter Datenmodus](../concepts/production-data/#strikter-datenmodus)),
kommt ein Code aus mindestens 8 Buchstaben und Ziffern, den `shown` enthält, auch anders gruppiert
zurück, wie eine IBAN, und ein Betrag mit mindestens 4 Ziffern, den `shown` enthält, kommt über seinen
Wert zurück, wenn das Modell ihn mit anderen Trennzeichen geschrieben hat (`9.974,76` für `9974.76`),
in der Schreibweise des Modells. Derselbe Betrag gerundet oder gekürzt (`9,975` oder `9974`) wird als
`number` aufgelistet; ein Betrag mit 3 Ziffern oder weniger wird weder wiederhergestellt noch
aufgelistet.

Ein Ersatzwert ohne Ziffer hat keinen kompakten Schlüssel: Ein Wert ohne Ziffer in einem Feld, dem
Sie einen dieser Typen geben (eine Spalte `iban` mit `ZAHLUNG AUSGESETZT`, mit
`{name: iban, type: IBAN}`), bekommt einen Ersatzwert nur aus Buchstaben, der nur so zurückkommt, wie
er vergeben wurde, und in einer anderen Schreibweise bleibt, wie er geschrieben ist, ohne aufgelistet
zu werden.

**Was bleiben kann: `unrestored`.** Jedes Ergebnis listet die Stellen des zurückgegebenen Texts auf,
an denen noch ein Ersatzwert des Schlüssels stehen kann, nach ihrem Anfang geordnet:
`{"type", "class", "start", "end", "reason"}`, in Codepoints dieses Texts. `type` und `class` sind die
des Werts, für den der Ersatzwert stehen kann, leer, wo keiner bekannt ist. Der Text an der Stelle wird
nie geliefert, und jede Stelle hat einen einzigen Grund:

| Grund | Was es ist | Ohne `shown` |
| --- | --- | --- |
| `ambiguous` | Ein Ersatzwert in anderer Schreibweise, der nicht wiederhergestellt wird, weil er zu einem anderen Wert gehören oder gar kein Ersatzwert sein kann (eine Telefonnummer ohne `shown`, eine Nummer, die zwei Werte teilen), oder ein Teil eines Namens, den zwei Personen aus `shown` gemeinsam haben. | Aufgelistet |
| `name-part` | Ein Wort mit mindestens 3 Buchstaben, das Teil des Ersatzwerts einer Person ist und nicht wiederhergestellt wurde. Mit `shown` wird ein Wort, das `shown` im Klartext enthält, nicht aufgelistet. | Aufgelistet für die Wörter der Ersatzwerte von Personen, außer einem kleingeschriebenen Wort und einem gewöhnlichen Wort |
| `digits` | Die letzten 4 Ziffern oder mehr eines Ersatzwerts, den `shown` enthält, ohne den Rest (`Karte mit der Endung 4821`). | Nicht geprüft |
| `number` | Ein Betrag des strikten Datenmodus, den `shown` enthält, mit mindestens 4 Ziffern, gerundet oder gekürzt geschrieben (`9,975` oder `9974` für `9974.76`). | Nicht geprüft |
| `accents` | Ein Wort eines Ersatzwerts, den `shown` enthält, mit anderen Akzenten oder ohne geschrieben (`Nicolo` für `Nicolò`). | Nicht geprüft |
| `translated` | Eine Stadt aus `shown`, mit ihrem Namen in einer anderen Sprache geschrieben (`Lucques` für `Lucca`). | Nicht geprüft |
| `not-checked` | Der Text oder sein Eintrag in `shown` konnte nicht ganz gelesen werden: Die Stelle umfasst den ganzen zurückgegebenen Text, mit leerem `type` und `class`. | Aufgelistet |

Ein leeres `unrestored` bedeutet, dass der ganze Text geprüft und nichts gefunden wurde. Jede Stelle
bleibt, wie das Modell sie geschrieben hat: Geben Sie einen Text mit Stellen einer Person zum Lesen,
bevor er einen Kunden oder eine Datei erreicht.

**`not-checked`.** Ein Aufruf schlägt im Tresor des Schlüssels nur bis zu einer Grenze nach, und ein
teilweise gelesener Text gilt nie als geprüft. Seine Texte werden in ihrer Reihenfolge gelesen, jeder
mit seinem Eintrag in `shown` direkt danach, und von ihren Buchstaben und Ziffern werden nur die
Abschnitte nachgeschlagen, die eine Ziffer enthalten, denn jeder kompakte Schlüssel enthält eine. Ein
Text und sein Eintrag in `shown` zählen zusammen. Ein Aufruf mit 1.000 gewöhnlichen Antworten (je etwa
115 Wörter mit einem Betrag, einem Datum, einer Referenz und einer IBAN) wird ganz geprüft, allein
gesendet oder jede mit ihrem Prompt als `shown` (Anweisungen, für jeden Text dieselben oder jeweils
eigene, dann die Nachricht eines Kunden, so lang wie die Antwort). Längere oder vielfältigere Texte und
Prompts ergeben weniger. Jenseits der Grenze des Aufrufs sind ein Text und alle Texte danach
`not-checked`, wiederhergestellt ohne einen Ersatzwert aus einer anderen Schreibweise; die vorher
gelesenen Texte bleiben geprüft. Senden Sie einen sehr langen Text in einem eigenen Aufruf, und senden
Sie weniger Texte in einem Aufruf, wenn Stellen `not-checked` zurückkommen. Eine fehlgeschlagene
Prüfung macht jeden Text des Aufrufs `not-checked`, ebenso so viele oder so lange Texte, dass die
Nachschlagevorgänge des Aufrufs nach
den Ersatzwerten, wie sie vergeben wurden, ihre Grenzen überschreiten; und ebenso ist es jeder Text
direkt nach dem Update auf 0.18.0, bis der Server die neuen Schlüssel des Tresors erstellt hat
([einen Server aktualisieren](#einen-server-aktualisieren)).

**`shown`.** Eine Liste so lang wie `texts`: für jeden Text der maskierte Text, den das Modell bekommen
hat, sein Prompt, oder `null`, wo es keinen gibt. Lassen Sie den Schlüssel weg, wenn kein Text einen
hat: `"shown": null` wird abgelehnt (400). Eine leere Zeichenkette ist ein Eintrag wie jeder andere.
`shown` zählt zur Größengrenze des Aufrufs. Latet liest einen Eintrag nur auf die Ersatzwerte hin, die
er so enthält, wie sie ausgegeben wurden, und auf die Wörter, die er im Klartext enthält: Nichts davon
wird wiederhergestellt, zurückgegeben, gespeichert oder protokolliert. `shown` fügt Wiederherstellungen
und Prüfungen für die Ersatzwerte hinzu, die es enthält: Jeder Text wird weiterhin aus dem ganzen
Tresor wiederhergestellt und geprüft, ob `shown` angegeben ist oder nicht. Ohne `shown` wird eine
Telefonnummer in anderer Schreibweise aufgelistet statt
wiederhergestellt, und in einem Tresor mit vielen Personen sind die meisten gängigen Vornamen Teil
irgendeines Ersatzwerts, sodass eine Antwort, die jemanden nennt, etwa eine Supportkraft, die mit
einem Vornamen unterschreibt, eine Stelle `name-part` bekommt. Mit `shown` werden die Wörter, die es im
Klartext enthält, etwa dieser Name in den Anweisungen an das Modell, nicht aufgelistet.

**Ein Eintrag zum selben Text.** Jeder Eintrag muss der maskierte Text sein, den das Modell für genau
diesen Text bekommen hat. Ein falscher Eintrag fällt als `shown_mismatch` (unten) nur dort auf, wo die
Antwort einen ganzen Ersatzwert des Schlüssels enthält, den der Eintrag nicht enthält. Eine Antwort, die
keinen enthält, etwa eine, die den Kunden nur beim Vornamen nennt, wird gelesen, als hätte das Modell
den falschen Eintrag bekommen: Ein Vorname oder eine Nummer in anderer Schreibweise aus dem Ersatzwert
eines anderen Kunden kann darin als der echte Wert dieses Kunden zurückkommen, und ein Wort, das der
falsche Eintrag im Klartext enthält, wird nicht aufgelistet.

**`shown_mismatch`.** Ein Ergebnis sagt `"shown_mismatch": true`, wenn sein Text einen ganzen
Ersatzwert des Schlüssels enthält, den sein Eintrag in `shown` nicht enthält: Der Eintrag ist nicht der
maskierte Text, aus dem diese Antwort stammt (der eines anderen Items, der Text im Klartext, ein leerer).
Wo das markiert wird, wird der Text wie ohne `shown` wiederhergestellt und geprüft, sodass die
Namensteile eines anderen Texts nie darin landen. Ein Text ohne Ersatzwert und ein Eintrag ohne
passen zusammen: Ein Ticket ohne personenbezogene Daten wird nicht markiert. Sonst fehlt das Feld.

**`restored_parts`.** Ein geprüftes Ergebnis zählt außerdem die Stellen, an denen ein Teil des
Ersatzwerts einer Person allein zurückkam (ein Vorname, ein Nachname, eine Initiale mit dem
Nachnamen): `Hallo Luca` und `danke, Luca` in einem Text sind zwei, wo `restored` diese Person einmal
zählt. Ein Teil kommt nur für die Personen aus `shown` allein zurück: Eine Anwendung, die eine solche
Antwort zuerst von einer Person lesen lassen will, schickt sie zur Prüfung, wenn die Zählung über 0
liegt, wie es die Option *A Name Used Alone* des n8n-Nodes tut.

**Bitten Sie das Modell, Werte unverändert zu lassen.** Latet fügt dem Prompt eines Modells nichts
hinzu. Eine Zeile wie diese in Ihrem eigenen Prompt lässt weniger Ersatzwerte zum Wiederherstellen oder
Auflisten übrig:

```text
Übernimm Namen, Nummern, E-Mail-Adressen und IBANs genau so, wie sie geschrieben sind; formatiere sie nicht um und übersetze sie nicht.
```

`latet-client` 0.2.0 verlangt bei jeder Wiederherstellung die Prüfung, sendet `shown` und liest diese
Felder ([RAG](rag/)), und die n8n-Nodes der Version 2 tun dasselbe und schicken ein Item, das einen
Ersatzwert enthalten kann, an einen Ausgang Needs Review ([n8n](n8n/)). Ein Server vor Latet 0.18.0
liefert weder `unrestored` noch `restored_parts` noch `shown_mismatch`.

### Jede Wiederherstellung eines Schlüssels, geprüft

Eine für Latet 0.17 geschriebene Anwendung, etwa ein n8n-Node der Version 1 oder `latet-client` 0.1.0,
sendet weder `check` noch `shown`: Ihre Wiederherstellung wird nicht geprüft, also bleibt ein
Ersatzwert, den das Modell umgeschrieben hat, im Text, und nichts sagt es. Ein Administrator kann
jede Wiederherstellung ihres Schlüssels prüfen lassen, ohne die Anwendung zu ändern:

```sh
latet server --server https://latet.acme.lan keys check-every-unmask "Shop" on
```

Jede Wiederherstellung des Schlüssels stellt dann wieder her, wie es `"check": true` tut, und liefert
`unrestored`; ein älterer Client liest den Text und `restored` und lässt die übrigen Felder ungelesen,
sodass eine Stelle, an der ein Ersatzwert stehen kann, unbemerkt weitergeht. Besser ist ein Client,
der sie liest: Nutzen Sie diese Einstellung für die Zeit des Umstiegs auf einen solchen. `off` nimmt
sie zurück. `keys list` kennzeichnet einen solchen Schlüssel mit `checks every unmask`, jede Instanz
übernimmt die Änderung innerhalb von Sekunden, und das Administrationsprotokoll hält sie fest
(`key.updated`, mit `check_every_unmask`).

## Wer was erfahren kann

**Wiederherstellen** liefert die echten Werte zu den Ersatzwerten des Schlüssels, gleich welcher Aufruf oder
welche Unterhaltung des Schlüssels sie erzeugt hat, auch die vom letzten Jahr. Es erreicht keine
Ersatzwerte eines anderen Schlüssels und keine einer Person: Text, der kein Ersatzwert des Schlüssels
ist, bleibt, wie er ist. Der Name einer Person kommt nur als Ganzes zurück, oder über einen Teil, wo
das `shown` des Aufrufs den Ersatzwert dieser Person enthält: Ein Teil davon allein (ein Vorname) kann
ein gewöhnliches Wort oder der Name einer anderen Person sein. Jede Wiederherstellung wird im
Administrationsprotokoll festgehalten, bevor ihre Antwort gesendet wird (`apps.unmasked`, mit dem
Token und Zählungen: die Texte und die wiederhergestellten Werte, und bei einer geprüften
Wiederherstellung die mit `shown` gesendeten Texte, die aus einer anderen Schreibweise
wiederhergestellten Werte, die allein wiederhergestellten Namensteile, die in `unrestored`
aufgelisteten Stellen, die Texte `not-checked` und die mit `shown_mismatch`; nie ein Text oder ein
Wert), und ein Protokoll,
das sie nicht aufnehmen kann, lehnt den Aufruf ab (503). Das erste Token des
Schlüssels, das analysieren, maskieren und wiederherstellen darf, bedient auch Agenten über das
Gateway: In ihren Antworten werden die echten Werte wie bei jedem Agenten wieder eingesetzt, ohne einen
Eintrag im Administrationsprotokoll für jede Wiederherstellung. Ein Token, das mit `keys add-token`
erstellt wurde, tut das nie, daher ist jede seiner Wiederherstellungen ein Eintrag `apps.unmasked`.
Geben Sie `unmask` den Tools der Personen, die die echten Daten sehen dürfen, und lesen Sie das
Protokoll mit `latet server log --action apps.unmasked`.

**Was `unrestored` verrät.** Ein Token, das nur wiederherstellen darf, erfährt daraus, welche Wörter
eines Texts Teil des Ersatzwerts irgendeiner Person des Schlüssels sind (`name-part`), und dass eine
Nummer einer seiner Ersatzwerte in anderer Schreibweise sein kann (`ambiguous`): nie welcher Ersatzwert,
noch warum er nicht wiederhergestellt wurde, denn jede Stelle hat einen einzigen Grund und nicht mehr.
Das ist wenig neben dem, was dasselbe Token schon kann: eine Liste geratener Ersatzwerte
wiederherstellen und sehen, welche zurückkommen. `shown` gibt ihm nichts weiter: Die Teile eines
Namens, die es zurückbringt, bekommt das Token, indem es den ganzen Namen wiederherstellt.

**Auch Maskieren verrät etwas.** Mit einem Token, das maskieren darf, und Zugriff auf die maskierten
Logs kann jemand eine Vermutung bestätigen: `mario.rossi@acme.it` maskieren und in den Logs nach dem
Ersatzwert suchen. Ist er da, ist Mario Rossi ein Kunde. Geben Sie `mask` deshalb nur den Programmen,
die es brauchen, bewahren Sie das Token dort auf, wo sie ihre Geheimnisse aufbewahren, und behandeln
Sie die maskierten Logs als pseudonyme Daten, nicht als anonyme.

**Auch Analysieren verrät etwas.** Es erzeugt keinen Ersatzwert und ändert nichts, meldet aber die
Werte, die der Tresor des Schlüssels schon kennt, wo immer sie stehen. Ein Token, das nur analysieren
darf, kann also bestätigen, dass ein Wert, den kein Detektor von sich aus finden würde (ein Name in
einem `data`-Text, ein Wert, den eine Regel des Schlüssels fand, bevor sie entfernt wurde), einer des
Schlüssels ist. Vergeben Sie `scan` mit derselben Sorgfalt wie `mask`.

**Auch Vergessen verrät etwas.** Seine Antwort sagt, wie viele der Werte der Tresor des Schlüssels
enthielt; ein Token, das vergessen darf, kann also bestätigen, dass ein Wert einer des Schlüssels ist,
wie eines, das analysieren darf. Geben Sie `forget` nur dem Prozess, der Löschanfragen bearbeitet;
jedes Vergessen steht im Administrationsprotokoll (`apps.forgotten`, mit dem Token und den Zahlen, nie
mit einem Wert).

## Der Tresor eines Schlüssels

Der Tresor eines Schlüssels behält jeden Wert, den er maskiert hat, mit seinem Ersatzwert, solange
der Schlüssel besteht: Eine Wiederherstellung funktioniert mit einer Logzeile vom letzten Jahr, und
ein Kunde behält jahrelang denselben Ersatzwert. Werte laufen nicht ab: Ein Wert verlässt den Tresor,
wenn er vergessen wird ([Werte vergessen](forget/)), und alle Werte gehen mit dem Schlüssel, denn
`latet server keys remove` löscht seinen Bereich und damit seinen Tresor. Ein einmal
gefundener Wert wird von da an überall maskiert, wo er auftaucht, auch dort, wo kein Detektor ihn
wieder finden würde: Die Adresse eines Kunden, die eine inzwischen entfernte Regel des Schlüssels
einmal gefunden hat, bleibt maskiert.

Ein Log-Bereich kann Millionen von Werten enthalten, deshalb hält eine Instanz den Tresor eines
Schlüssels nicht im Speicher. Sie behält die Werte, die der Schlüssel zuletzt verwendet hat
(`key_working_values`, standardmäßig 5.000, etwa 10 MiB pro Schlüssel), und die Fingerabdrücke des
ganzen Tresors: einen 64-Bit-Fingerabdruck jedes Wortes seiner Werte und Ersatzwerte, mit einem
geheimen Schlüssel gebildet, etwa 15 MB für eine Million Werte. Die Wörter eines Aufrufs werden
zuerst unter den Fingerabdrücken gesucht: Ein Wort ohne Fingerabdruck gehört zu keinem Wert und
keinem Ersatzwert, und PostgreSQL wird nicht danach gefragt. Die Werte und Ersatzwerte, deren Wörter
einen haben, werden aus PostgreSQL gelesen, alle des Aufrufs auf einmal, und jeder wird entschlüsselt
und mit dem Text verglichen, bevor er etwas maskiert oder wiederherstellt, denn zwei Wörter können
denselben Fingerabdruck haben. Weder die Fingerabdrücke noch der Index der Wörter in PostgreSQL
enthalten ein Wort im Klartext. Seit Latet 0.18.0 enthalten die Fingerabdrücke auch die kompakten
Schlüssel des Tresors, über die eine geprüfte Wiederherstellung einen Ersatzwert in anderer
Schreibweise findet ([die Antwort eines Modells](#die-antwort-eines-modells)): Eine Folge ohne
Fingerabdruck gehört keinem Eintrag, und PostgreSQL wird nur nach den anderen gefragt. Vor jedem
Aufruf liest die Instanz in PostgreSQL den Änderungszähler
des Schlüssels und übernimmt, was die anderen Instanzen seither gespeichert oder vergessen haben;
ein Wert, der auf einer Instanz gespeichert wurde, bevor ein Aufruf beginnt, wird also von diesem
Aufruf auf jeder anderen gefunden, auch wenn die Nachricht darüber verloren ging. Ein Schlüssel mit
wenigen Werten arbeitet genauso: Nur der Tresor einer Person mit 35.000 Werten oder weniger wird ganz
im Speicher gehalten ([Serverbetrieb](../concepts/server-operations/)).

**Geheimnisse, an die andere Buchstaben grenzen.** In PostgreSQL wird ein Geheimnis, das als eine einzige Folge
von Buchstaben und Ziffern ohne Leerzeichen oder Satzzeichen geschrieben ist, über sein Wort gefunden, und über
seine ersten und letzten sechs Zeichen, wenn andere Buchstaben oder Ziffern an es grenzen: auf einer Seite am
Rand der Folge des Textes, die es enthält, und auf beiden Seiten (`xhunter2y`) in dieser Folge, die ein Aufruf
sechs Zeichen auf einmal liest. Ein Aufruf liest höchstens eine Million solcher Positionen: Darüber hinaus
werden seine späteren Folgen nur über ihre Wörter und Ränder gelesen. Ein Geheimnis von sechs Zeichen oder
weniger, oder eines, dessen Wort an einem angrenzenden Rand sechs Zeichen oder weniger hat, wird über kein Wort
des Textes gefunden, wenn etwas an es grenzt. Darum hält eine Instanz die kurzen Geheimnisse eines Schlüssels
dauerhaft im Speicher, also die, die aus einer einzigen Folge von 16 Zeichen oder weniger bestehen oder ein so
kurzes Wort am Rand haben: die neuesten `key_held_secrets` davon (1.000, sofern die Einstellungen des Servers
nichts anderes sagen), die gefunden werden, wie auch immer etwas an sie grenzt, auch jenseits der Million
Positionen eines Aufrufs. Ein älteres oder ein längeres wird gefunden, wo nichts an es grenzt; wo etwas auf einer
Seite angrenzt, wenn das Wort an diesem Rand sieben Zeichen oder mehr hat; und wo etwas auf beiden Seiten
angrenzt, wenn es eine einzige Folge von sieben Zeichen oder mehr ist, innerhalb der Million Positionen des
Aufrufs. Erhöhen Sie `key_held_secrets` für einen Schlüssel, der viele
kurze Geheimnisse sieht, etwa ein Sitzungstoken in jeder Logzeile: Jedes gehaltene belegt etwa 23 KB auf jeder
Instanz, die den Schlüssel bedient, das meiste davon im Detektor, der es findet, und jeder Text, den der
Schlüssel maskiert oder wiederherstellt, wird danach durchsucht, was seine Aufrufe etwas verlangsamt. Gemessen
mit Latet 0.10.0 auf dem Rechner aus [Wie schnell es ist](#wie-schnell-es-ist), mit einem eigenen Sitzungstoken
in jeder Zeile (ein Wert mehr, der in jeder aufzubewahren ist), maskierte ein neuer Schlüssel mit 1.000
gehaltenen solchen Geheimnissen 73 Zeilen pro Sekunde und stellte 1.935 wieder her, gegenüber 75 und 2.103 ohne
gehaltene. Ein Ersatzwert wird gefunden, wo etwas an ihn grenzt, wie sein Geheimnis: Er behält dessen
Sonderzeichen an ihrer Stelle, sodass ein Ersatzwert, an den so etwas grenzt, dass keines seiner Wörter für sich
steht, der eines im Speicher gehaltenen Geheimnisses ist, und gefunden wird, solange das Geheimnis gehalten
wird. Wie überall in Latet wird ein Wert ab vier Zeichen wiedererkannt, der Name einer Person ab drei ([bekannte
Werte](../concepts/detection/#bekannte-werte)).

**Kurze Geheimnisse.** Ein Geheimnis mit weniger als zwölf Zeichen (`password=1234`, ein kurzes
Token) erhält einen längeren Ersatzwert aus denselben Zeichenarten, seine Sonderzeichen an ihrer Stelle:
fünfzehn Ziffern für eine Zahl (mit ihrem Vorzeichen und ihrem Dezimalpunkt, damit eine JSON-Zahl
eine Zahl bleibt), zwölf Hexadezimalziffern für einen hexadezimalen Wert, sonst zwölf Buchstaben und
Ziffern. Ein Ersatzwert, so kurz wie sein Wert, käme zufällig in den IDs und Zahlen anderer
Logzeilen vor, und eine Wiederherstellung würde Zeilen verändern, die das Geheimnis nie enthielten.

Ein kurzer Ersatzwert, den der Tresor eines Schlüssels vor Latet 0.10.2 vergeben hat (acht Zeichen
oder weniger), bleibt, wie jeder Ersatzwert. `unmask`, das jeden Ersatzwert des Tresors des
Schlüssels liest, setzt nur dort den Wert für ihn ein, wo er als ganzes Wort steht, ohne Buchstabe,
Ziffer oder Unterstrich daneben. Der Preis: Wo der Wert eines solchen Geheimnisses in einem längeren
Wort oder einer längeren Zahl maskiert wurde (`postgres` in `postgresql://`, `1234` in
`order_id=9912343`), lässt `unmask` dort seinen Ersatzwert stehen. Eine Unterhaltung des ersten
Tokens des Schlüssels, über das Gateway oder das Plugin, stellt ihn wie bisher wieder her, auch
innerhalb eines Wortes, da sie nur die Ersatzwerte wiederherstellt, die ihr gezeigt wurden. Solange
eine Instanz des Servers noch 0.10.0 ausführt, gibt sie neuen kurzen Geheimnissen kurze Ersatzwerte,
und auch diese bleiben: Aktualisieren Sie jede Instanz.

**Was ein gescheiterter Aufruf behält.** Ein `mask`-Aufruf, der beim Maskieren scheitert (ein 507, ein
Commit, der PostgreSQL nicht erreicht), behält keinen seiner neuen Werte, wenn er dafür eine der
Transaktionen der Instanz hielt, von denen es mit dem standardmäßigen `database_pool` drei
gleichzeitig gibt: Der Bereich des Schlüssels vergisst sie. Waren diese belegt, hat der Aufruf jeden
neuen Wert sofort gespeichert, und diese bleiben im Tresor des Schlüssels. Ein Fehler nach dem
Maskieren, in der lokalen Prüfung oder beim Erstellen der Antwort, kommt nach dem Commit; auch dann
bleiben die neuen Werte des Aufrufs. Die Texte
erneut zu maskieren ist in jedem Fall sicher: Ein Wert, den der Tresor behalten hat, hat seinen
Ersatzwert, und einer, den er vergessen hat, erhält wieder einen. Ein Agent desselben Schlüssels, der
einen vergessenen Wert inzwischen über das Gateway verwendet hat, hat dessen Ersatzwert bereits
gesendet, den keine spätere Wiederherstellung zurückverwandelt.

## Grenzen

- **Der Tresor.** Der Tresor eines Schlüssels fasst die `vault_limit` Werte des Servers (200.000, wenn
  die Einstellungen des Servers nichts anderes sagen), oder eine eigene Grenze:
  `latet server keys limit "Shop" 5000000` (von 1.000 bis 100.000.000; `default` gibt ihm wieder die
  des Servers). Ein voller Tresor weist den `mask`-Aufruf, der einen Wert hinzufügen würde, mit 507
  ab: Vom Aufruf kommt nichts zurück, und nichts geht im Klartext hinaus. Der Status des
  Servers listet die Identitäten bei 90 % ihrer Grenze auf, und die Metrik `latet_vault_near_limit`
  zählt sie; heben Sie eine Grenze also an, bevor sie erreicht ist. Jede Instanz zählt die neuen Werte
  eines Aufrufs, bevor sie sie festschreibt: Zwei Instanzen, oder ein Aufruf und ein Agent desselben
  Schlüssels, können die Grenze um die neuen Werte je eines Aufrufs überschreiten, bevor der nächste
  Wert abgelehnt wird. Ein Index der Fingerabdrücke eines Tresors wird bis zu 16.777.216
  Fingerabdrücken aufgebaut, etwa acht Millionen Werten der Art, die
  [Wie schnell es ist](#wie-schnell-es-ist) misst: Darüber wird kein Index aufgebaut, solange der
  Bereich des Schlüssels besteht, und seine Aufrufe suchen ihre Wörter allein in PostgreSQL,
  langsamer. Seit Latet 0.18.0 zählen die kompakten Schlüssel mit: Eine Telefonnummer fügt bis zu vier
  Fingerabdrücke hinzu, eine IBAN oder eine Kartennummer zwei, eine Person einen für jedes Wort mit
  mindestens 3 Buchstaben ihres Ersatzwerts (zwei oder drei). Ein Tresor, dessen Wörter passen, dessen
  Wörter und kompakte Schlüssel zusammen aber nicht, bekommt einen Index nur seiner Wörter, und seine
  kompakten Schlüssel werden in PostgreSQL nachgeschlagen.
- **Ein Aufruf** nimmt höchstens 1.000 Texte und das `apps_request_mb` des Servers (8 MiB, wenn seine
  Einstellungen nichts anderes sagen, nie mehr als sein `max_request_mb`; das `shown` einer
  Wiederherstellung zählt dazu): Ein Aufruf wartet im
  Speicher auf den Thread des Schlüssels, und `latet-client` teilt eine längere Liste in Aufrufe von
  höchstens 8 MiB auf. Texte, deren Wörter mehr als 100.000 Werte oder Ersatzwerte des
  Tresors nennen, werden ganz mit 422 abgelehnt, in festen Worten, die keinen Wert nennen: Vom
  Aufruf wird nichts maskiert oder wiederhergestellt, senden Sie also weniger Texte pro Aufruf. Ein
  503 ist etwas anderes: Ein Speicher des Servers (PostgreSQL, Valkey) hat nicht geantwortet, oder die
  Einstellungen des Schlüssels wurden noch angewendet, als der Aufruf kam oder beantwortet wurde
  (`the settings of this space changed while the call was answered: send it again`), und derselbe
  Aufruf kann später erneut gesendet werden ([HTTP-Referenz](../reference/apps-api/)).
- **Gleichzeitige Aufrufe.** Ein Schlüssel hat höchstens `requests_in_flight` Anwendungsanfragen auf
  einer Instanz (16, wenn die Einstellungen nichts anderes sagen); darüber hinaus 429 mit
  `Retry-After`.

## Wie schnell es ist

Die Aufrufe eines Schlüssels laufen auf einer Instanz nacheinander, im Thread seines Bereichs; Aufrufe
verschiedener Schlüssel und Aufrufe, die verschiedene Instanzen erreichen, laufen nebeneinander. Um
mit einem Schlüssel schneller zu werden, betreiben Sie mehr Instanzen hinter dem Lastverteiler, oder
mehrere Worker auf einer Linux-Maschine
([mehrere Instanzen auf einer Maschine](../concepts/server-operations/#mehrere-instanzen-auf-einer-maschine)).

Gemessen mit Latet 0.11 auf einer Instanz (Intel i9-10850K, 64 GB, Windows 10, PostgreSQL 18 in
Docker Desktop auf demselben Rechner, die Standardeinstellungen des Servers): 40.000 Logzeilen von
etwa 200 Zeichen mit je einer E-Mail-Adresse und einer öffentlichen IPv4-Adresse, von denen die
Hälfte einen bereits gesehenen Kunden nennt, in Aufrufen zu 500 als `data`; danach 50 Dokumente von
etwa 20 KB Prosa mit je zehn Werten, eines pro Aufruf. Zeilen pro Sekunde sind die Zeilen geteilt
durch die Zeit, die ihre Aufrufe brauchten; die Zeit eines Dokuments ist der Median seiner 50
Aufrufe:

| Der Tresor des Schlüssels | Maskieren, Zeilen pro Sekunde | Wiederherstellen, Zeilen pro Sekunde | Ein Dokument, maskieren / wiederherstellen |
| --- | ---: | ---: | ---: |
| Neu, lernt seine Werte nach und nach | 191 | 2.894 | 126 / 31 ms |
| 200.000 Werte | 871 | 2.960 | 117 / 32 ms |
| 1.000.000 Werte | 773 | 2.967 | 124 / 32 ms |

Jedes Dokument bringt Werte mit, die für den Schlüssel neu sind und die er beim Maskieren in PostgreSQL
schreibt: Dieselben 50 Dokumente, erneut maskiert, mit bekannten Werten, brauchten 16,6 ms bei 200.000 Werten
und 16,4 ms bei 1.000.000 (Wiederherstellen jeweils 23 ms). Auch ein neuer Schlüssel schreibt die meisten Werte
seiner Zeilen, darum maskiert er weniger.

Latet 0.10.0, auf dieselbe Weise auf demselben Rechner gemessen, maskierte 350 und 304 Zeilen pro
Sekunde bei 200.000 und 1.000.000 Werten und 153 für einen neuen Schlüssel, stellte 2.114 und 2.014
wieder her und maskierte ein Dokument in 163 bis 182 ms. Latet 0.11 hatte sich vorgenommen, auf einer
Instanz mindestens 1.000 solcher Zeilen pro Sekunde bei 200.000 und bei 1.000.000 Werten zu maskieren,
und ein Dokument in 30 ms oder weniger: Es maskiert 871 und 773, und ein Dokument in 30 ms nur dann,
wenn der Schlüssel seine Werte schon kennt. Der größte Teil der Zeit eines Maskierungsaufrufs geht an
die Detektoren, ein Teil an das Warten auf PostgreSQL.

Eine Instanz findet die Werte eines Schlüssels über die Fingerabdrücke der Wörter seines Tresors ([der Tresor
eines Schlüssels](#der-tresor-eines-schlüssels)), die etwa 15 MB für eine Million Werte belegen (14,77 MB bei
1.000.000) und im Hintergrund aufgebaut werden, während sich der Bereich des Schlüssels öffnet: in 1,5 Sekunden
bei 1.000.000 Werten (der Median von drei Öffnungen, 1,42 bis 1,62 s). Bis sie bereit sind, suchen die Aufrufe
des Schlüssels ihre Wörter allein in PostgreSQL: In einer früheren Messung mit Latet 0.11, mit abgeschalteten
Fingerabdrücken, maskierte der Schlüssel mit 200.000 Werten 494 Zeilen pro Sekunde und stellte 1.382 wieder her.
Jeder Aufruf liest zuerst den Änderungszähler des Schlüssels, 0,51 ms im Median, und übernimmt, was sich seither
geändert hat: 1,87 ms für einen neuen Wert und 2,11 ms für 100, ebenfalls im Median. Seit Latet 0.18.0 enthält
der Index auch die Fingerabdrücke der kompakten Schlüssel des Tresors ([Grenzen](#grenzen)), die ein Tresor mit
Adressen wie dieser nicht hat: Ein Tresor mit Telefonnummern oder IBANs belegt mehr.

In einem Aufruf bereits maskierter Texte werden nur die neuen erneut gelesen, aber jeder der anderen
wird trotzdem nachgeschlagen und mit dem verglichen, was der Schlüssel maskiert hat: 500 bereits
maskierte Texte und ein neuer brauchten 168 ms, der neue allein 6,1 ms (Mediane von drei Läufen).

Eine geprüfte Wiederherstellung ([die Antwort eines Modells](#die-antwort-eines-modells)) liest mehr
als die Ersatzwerte, wie sie ausgegeben wurden. Gemessen mit Latet 0.18.0 auf demselben Rechner, mit
einem Schlüssel von 200.000 Werten, den Zeilen und Dokumenten von oben, gegen die vorherige Version,
in drei Runden (Mediane von drei): Eine nicht geprüfte Wiederherstellung schaffte 2.775 Zeilen pro
Sekunde, einen Aufruf mit 500 Zeilen in 178 ms und ein Dokument in 32 ms (die vorherige Version:
2.970, 166 und 32); geprüft 1.278 Zeilen pro Sekunde, 376 ms und 47 ms. Ein Aufruf mit 100 Antworten
von etwa 115 Wörtern, jede mit ihrem Prompt als `shown`, brauchte 362 ms, wo die vorherige Version
dieselben Antworten in 69 ms wiederherstellte. Ein Maskierungsaufruf, der 100 neue IBANs speichert,
brauchte 900 ms gegenüber 672: Jeder neue Ersatzwert einer Telefonnummer, einer IBAN, einer
Kartennummer, einer Umsatzsteuer-Identifikationsnummer oder einer Ausweisnummer wird beim Ziehen in
PostgreSQL geprüft, damit er nie den kompakten Schlüssel eines anderen Eintrags bekommt.

Auf einer Linux-Maschine addieren sich die Worker. Gemessen in Docker auf demselben Rechner (eine
virtuelle Linux-Maschine mit 20 Prozessoren und 16 GB, PostgreSQL 18.6 und Valkey 9.1.2 in Containern
daneben), mit `latet server run --workers` und einem API-Schlüssel mit 200.000 Werten: 200.000
verschiedene Zeilen der oben beschriebenen Art in Aufrufen zu 62, vier Verbindungen pro Worker, jede
Worker-Anzahl 20 Sekunden lang, der Median von drei Runden; der Speicher ist der residente Speicher jedes
Workers nach den Runden:

| Worker | Maskieren, Zeilen pro Sekunde | Wiederherstellen, Zeilen pro Sekunde | Speicher pro Worker |
| ---: | ---: | ---: | ---: |
| 1 | 1.190 | 1.947 | 227 MB |
| 2 | 2.260 | 3.711 | 227 MB |
| 4 | 4.253 | 6.594 | 216 MB |
| 8 | 7.477 | 10.147 | 185 MB |

Acht Worker maskierten das 6,28-Fache dessen, was einer maskierte, und stellten das 5,21-Fache wieder
her, wo sich Latet 0.11 mindestens das 5-Fache für beides vorgenommen hatte; keine Runde mit acht
Workern stellte weniger als das 5,07-Fache wieder her. Der Kernel teilt die Verbindungen den Workern
nach einem Hash zu, nicht der Reihe nach, sodass manche Worker mehr davon bekommen als andere: 1 bis
10 der 32 in einer Runde mit acht Workern. Der Prozess, der die Worker startet, belegte daneben 47 bis
48 MB. Diese Aufrufe kommen von mehreren Verbindungen zugleich; vergleichen Sie die Zeilen dieser
Tabelle also miteinander, nicht mit der ersten Tabelle.

Neue Werte zu schreiben braucht Verbindungen zu PostgreSQL: Eine Instanz, und jeder Worker, hält
höchstens `database_pool` davon (10, sofern die Einstellungen des Servers nichts anderes sagen) für
die Arbeit aller Identitäten und lässt drei Zehntel davon (drei von zehn) von Aufrufen halten, die
ihre neuen Werte in je einer Transaktion speichern; die übrigen speichern jeden Wert einzeln, was
langsamer ist. Erhöhen Sie `database_pool` für eine Instanz, die für viele neue Schlüssel
gleichzeitig maskiert, und mit ihm `max_connections` von PostgreSQL
([Serverbetrieb](../concepts/server-operations/#verbindungen-grenzen-und-vertrauen)).
`scripts/bench_apps.py` im Repository misst Ihren eigenen Server so, wie die erste Tabelle gemessen
wurde.

## Einen Server aktualisieren

Latet 0.11 ändert die Tabellen. Stoppen Sie jede Instanz und jeden Worker auf jeder Maschine, führen
Sie `latet server migrate` einmal mit 0.11 aus und starten Sie dann alle damit
([Aktualisieren](../concepts/server-operations/#aktualisieren-und-instanzen-hinzufügen)). Eine Instanz
startet nicht auf Tabellen einer anderen Version, daher wird zwischen dem Stopp und dem Start kein
Aufruf beantwortet, und `latet server migrate` ändert nichts, solange eine Instanz läuft, eine von
0.10 noch 30 Sekunden nach ihrem Stopp. Die Migration gibt jeder Wortzeile jedes Tresors einen leeren
Platz für ihren Fingerabdruck und für die Zählung der Änderung, die sie zuletzt geschrieben hat, mit
ihren Indizes: Auf einer Datenbank mit großen Tresoren dauert sie länger als frühere Migrationen, und
die Fingerabdrücke selbst werden später gebildet, im Hintergrund.

Ein Tresor, den Latet 0.10 gespeichert hat, hat noch keine Fingerabdrücke. Nach dem Neustart beantwortet die
erste Instanz, die den Bereich eines Schlüssels aufbaut, dessen Aufrufe sofort, indem sie ihre Wörter in
PostgreSQL sucht, wie 0.10 es tat, und bildet die Fingerabdrücke des Tresors im Hintergrund, einmal, eine
Instanz nach der anderen; jede Instanz baut dann ihren eigenen Index daraus auf und nutzt ihn. Bis dahin
maskieren die Aufrufe des Schlüssels dieselben Werte, langsamer ([Wie schnell es ist](#wie-schnell-es-ist): 494
Zeilen pro Sekunde bei 200.000 Werten mit abgeschalteten Fingerabdrücken, in einer früheren Messung), und keiner
wird deswegen abgelehnt. Wenn die Fingerabdrücke noch nicht alle gebildet sind oder ein Index nicht aufgebaut
werden kann (PostgreSQL oder Valkey antworten nicht, ein fehlgeschlagenes Nachführen des Index), bleiben die
Aufrufe bei der Suche in PostgreSQL, bis der Index erneut aufgebaut ist: sofort, wenn die Fingerabdrücke
gebildet sind, von dieser oder einer anderen Instanz, sonst 10, 20 und 30 Sekunden nach jedem Versuch und dann
einmal pro Minute. Das Log sagt einmal, wenn ein Index nicht mehr genutzt wird, und einmal, wenn er wieder
genutzt wird. Ein Tresor über der Größe, für die ein Index aufgebaut wird ([Grenzen](#grenzen)), bleibt bei der
Suche in PostgreSQL, solange sein Bereich besteht. Die Wörter selbst bleiben, wie 0.10 sie gebildet hat: 0.11
bildet sie nicht neu.

Eine Version, die ändert, wie die Wörter eines Tresors gebildet werden (das Changelog sagt es),
bildet die Wörter eines Schlüssels in der ersten Instanz neu, die seinen Bereich aufbaut, bevor dieser
Bereich den ersten Aufruf des Schlüssels beantwortet: Latet 0.10.0 brauchte dafür etwa 40 Sekunden für
200.000 Werte und viereinhalb Minuten für 1.000.000 auf dem oben genannten Rechner. Ein Aufruf, der in
der Zwischenzeit eintrifft, wartet, und eine Instanz baut vier Bereiche gleichzeitig auf; einige große
Schlüssel verzögern also die ersten Aufrufe der anderen Schlüssel auf ihr: Senden Sie nach einer
solchen Version jedem großen Schlüssel einen Aufruf mit ausreichend langem Timeout, bevor seine
Programme wieder starten.

Solange Instanzen zweier Versionen nebeneinander laufen, was eine Version erlaubt, die die Tabellen
gleich lässt, wird ein Wert, den eine ältere Instanz schreibt, von den neueren gefunden, solange sie
ihn im Speicher halten, aber nicht in PostgreSQL, bis der Bereich des Schlüssels neu aufgebaut wird.
Wenn die API für Anwendungen genutzt wird, stoppen Sie jede ältere Instanz, bevor die neuen starten,
auch wenn die Tabellen gleich bleiben.

Latet 0.18.0 ändert die Tabellen ebenfalls: Migration 020 fügt eine Tabelle für die kompakten
Schlüssel der Tresore hinzu (die, über die [die Antwort eines Modells](#die-antwort-eines-modells)
einen Ersatzwert in anderer Schreibweise findet), und einen Index der Einträge jedes Tresors nach Typ,
den sie beim Laufen aufbaut: etwa 5 s für 2 Millionen Einträge, 10 bis 25 s für 10 Millionen, 1 bis 2
Minuten auf langsamen Festplatten; Migration 021 gibt jedem API-Schlüssel die Einstellung
`check_every_unmask`, ausgeschaltet. Stoppen Sie jede Instanz, führen Sie `latet server migrate` einmal
mit 0.18.0 aus und starten Sie dann alle damit
([aktualisieren](../concepts/server-operations/#aktualisieren-und-instanzen-hinzufügen)). Die erste
Instanz, die den Bereich eines Schlüssels aufbaut, erstellt danach die kompakten Schlüssel seines
Tresors im Hintergrund, einmal. Bis sie erstellt sind, wird jeder Text, den eine Wiederherstellung
dieses Schlüssels prüft, mit `not-checked` beantwortet, ohne einen Ersatzwert aus einer anderen
Schreibweise, und eine nicht geprüfte Wiederherstellung arbeitet wie zuvor: Ein n8n-Workflow mit
Unmask in der Node-Version 2 schickt seine Items so lange an Needs Review.
