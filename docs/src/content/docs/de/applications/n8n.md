---
title: Die Texte eines n8n-Workflows maskieren
description: Mit den Latet-Nodes für n8n werden die Texte der Items eines Workflows über die API für Anwendungen analysiert, maskiert, wiederhergestellt und vergessen.
sidebar:
  label: n8n
---

Die Latet-Nodes für n8n ([`@latet-ai/n8n-nodes-latet`](https://www.npmjs.com/package/@latet-ai/n8n-nodes-latet),
unter der MIT-Lizenz) rufen die [API für Anwendungen](../) eines Latet-Servers aus einem Workflow auf.
Mit ihnen werden die Texte der Items des Workflows analysiert, maskiert, wiederhergestellt und
vergessen: Ein Workflow maskiert, was er an ein Modell oder einen Dienst sendet, und stellt wieder her, was
zurückkommt. Sie brauchen einen Latet-Server ab 0.10.0 (ab 0.18.0 für Unmask in der Node-Version 2,
[siehe unten](#ersatzwerte-die-das-modell-umgeschrieben-hat)) und das Token eines API-Schlüssels; das
Rechnertoken einer Person wird abgelehnt.

**Ein Node der Version 1 mit Latet 0.18.0.** Ein Latet-Node, der einem Workflow vor Version 1.1.0 des
Pakets hinzugefügt wurde, hat die Node-Version 1 und arbeitet wie bisher: Sein Unmask setzt die
Ersatzwerte zurück, die das Modell so geschrieben hat, wie es sie bekommen hat, und ein Ersatzwert, den
das Modell umgeschrieben hat (eine anders gruppierte IBAN, ein Vorname allein), bleibt im Text, ohne
dass etwas es sagt. Fügen Sie den Node neu hinzu, um die Version 2 zu bekommen, oder lassen Sie den
Administrator des Latet-Servers jede Wiederherstellung des Schlüssels des Workflows prüfen
(`latet server keys check-every-unmask`,
[jede Wiederherstellung eines Schlüssels, geprüft](../#jede-wiederherstellung-eines-schlüssels-geprüft)):
Die Version 1 bekommt dann auch die meisten IBANs und Kartennummern aus einer anderen Schreibweise
zurück, wie eine Wiederherstellung ohne maskierten Text, während eine Telefonnummer in anderer
Schreibweise oder ein Vorname allein der Ersatzwert bleibt; und sie liest weiterhin nichts davon, wo
ein Ersatzwert übrig sein kann.

## Die Nodes installieren

In n8n: **Settings > Community Nodes > Install**, dann `@latet-ai/n8n-nodes-latet` eingeben. Die
[Installationsanleitung](https://docs.n8n.io/integrations/community-nodes/installation/) von n8n hat
die Einzelheiten.

## Ein Token für den Workflow

Der Administrator des Latet-Servers erstellt ein Token mit den Berechtigungen, die der Workflow
nutzt, und keiner weiteren ([API-Schlüssel und Tokens](../#api-schlüssel-und-tokens)):

```sh
latet server --server https://latet.acme.lan keys add-token "Support desk" n8n --mask --unmask --out n8n.token
```

| Operation | Berechtigung |
| --- | --- |
| Scan | `scan` oder `mask` |
| Mask | `mask` |
| Unmask | `unmask` |
| Forget | `forget`; keine andere Berechtigung schließt sie ein |

In n8n enthalten die Zugangsdaten **Latet API** die Adresse des Servers (`https://latet.acme.lan`) und
das Token, also den Inhalt von `n8n.token`. Verwenden Sie eine `https://`-Adresse: Über `http://`
werden das Token und die Texte im Klartext übertragen. n8n prüft die Zugangsdaten mit der Analyse eines Worts,
die nichts behält und `scan` oder `mask` braucht: Ein Token, das nur wiederherstellen oder vergessen
darf, besteht die Prüfung nicht und funktioniert im Node trotzdem.

## Was jede Operation tut

Jede Operation liest den Text jedes Items aus einem Feld (**Text Field**, standardmäßig `text`) und
sendet die Items in Aufrufen zu höchstens 1.000 Texten.

- **Scan** sagt, wo die Werte in jedem Text stehen, nach Typ, und behält nichts.
- **Mask** gibt jeden Text mit Ersatzwerten anstelle seiner Werte zurück, mit demselben Ersatzwert
  für denselben Wert in jedem Aufruf des Schlüssels. **Kind** sagt, was die Texte sind: **Prose** für
  Text, den Menschen geschrieben haben, **Data** für Logs, Datensätze und die Ausgabe eines
  Programms ([Prosa und Daten](../#prosa-und-daten)).
- **Unmask** setzt die echten Werte wieder anstelle der Ersatzwerte des Schlüssels ein und sagt in der
  Node-Version 2, wo ein Ersatzwert geblieben sein kann
  ([siehe unten](#ersatzwerte-die-das-modell-umgeschrieben-hat)). Der Server schreibt jede
  Wiederherstellung in sein Administrationsprotokoll.
- **Forget** entfernt Werte aus dem Tresor des Schlüssels, einen pro Item (**Value Field**,
  standardmäßig `value`), so geschrieben, wie sie maskiert wurden ([Werte vergessen](../forget/)).

Ein Text, den der Server nicht beantwortet, weil sein lokaler Prüfer ihn gestoppt oder sein
Dump-Schutz ihn zurückgehalten hat, kommt mit `blocked` und ohne Text heraus, damit der Text im
Klartext nicht weitergeht.

## Ein Modell, das die Werte nie sieht

Ein Workflow, der Support-Nachrichten mit einem Modell beantwortet:

1. Ein Trigger empfängt die Nachricht.
2. **Latet: Mask**, Kind **Prose**, maskiert die Nachricht.
3. Der Node des Modells (OpenAI, Anthropic, Gemini, ein AI Agent) bekommt die maskierte Nachricht in
   seinem Prompt.
4. **Latet: Unmask**, mit **Text Field** auf das Feld gesetzt, das die Antwort des Modells enthält,
   und **Masked Text** auf den maskierten Text, den das Modell bekommen hat, setzt die echten Werte
   wieder ein.
5. Der Workflow sendet die Antworten des Ausgangs **Restored**; die von **Needs Review** gehen zuerst
   an eine Person.

Das Modell sieht nur Ersatzwerte, dieselben über die Nachrichten eines Kunden hinweg, und der Kunde
liest die echten Werte. Wo das Modell eine Unterhaltung führt (ein AI Agent mit Memory), sollte
sein Memory die maskierte Nachricht und die Antwort so enthalten, wie das Modell sie geschrieben hat,
nie die Ausgabe von Unmask: Die API für Anwendungen markiert die Werte nicht, die sie zurückgibt,
daher kann eine wiederhergestellte und erneut maskierte Antwort einen Wert des strikten Datenmodus
im Klartext hinauslassen
([zweimal maskiert, zweimal wiederhergestellt](../#zweimal-maskiert-zweimal-wiederhergestellt)).
Geben Sie einem KI-Agenten die Operation Unmask nicht als Tool: Sie würde
dem Modell genau die Werte geben, die das Maskieren vor ihm verbirgt, und ein Agent liest nur den
ersten Ausgang eines Nodes, die Items von Needs Review würden ihn also nie erreichen.

## Ersatzwerte, die das Modell umgeschrieben hat

Ein Modell schreibt einen Ersatzwert nicht immer so zurück, wie es ihn bekommen hat: Es kann eine IBAN
anders gliedern, bei einer Telefonnummer die Landesvorwahl weglassen oder eine Person nur beim Vornamen
nennen. Latet ab 0.18.0 setzt einen solchen Ersatzwert zurück, wo das sicher ist, und sagt, wo noch ein
Ersatzwert geblieben sein kann, wenn die Wiederherstellung diese Prüfung verlangt
([die Antwort eines Modells](../#die-antwort-eines-modells)). Unmask in der Node-Version 2 verlangt sie
immer und liest die Antwort.

Ein Latet-Node, der einem Workflow mit Version 1.1.0 des Pakets oder später hinzugefügt wird, hat die
Node-Version 2. Ein vorher hinzugefügter Node behält die Version 1, die wie bisher arbeitet, bis auf
die Korrektur von Continue On Fail in jeder Operation (ein fehlgeschlagenes Item geht nur mit `error`
weiter, siehe unten, wo n8n das Item weitergab, das der Node bekommen hatte): ein Ausgang, kein Masked
Text, nichts gelesen von dem, was geblieben sein kann. Scan, Mask und Forget sind in beiden Versionen
gleich, mit einem Ausgang.

- **Masked Text**, unter Text Field: der maskierte Text, den das Modell für das Item bekommen hat, als
  Ausdruck, der ihn aus dem Node liest, der ihn maskiert hat, etwa
  `{{ $('Latet Mask').item.json.text }}`. Damit setzt Latet auch die Ersatzwerte dieses Texts zurück,
  die das Modell umgeschrieben hat (ein Vorname allein, eine Telefonnummer ohne Landesvorwahl), prüft
  auf die anderen (die letzten Ziffern einer Karte, einen Namen mit anderen Akzenten, eine Stadt mit
  ihrem Namen in einer anderen Sprache) und listet die Wörter nicht auf, die dieser Text im Klartext
  enthält, etwa den eigenen Namen des Agenten in seinen Anweisungen. Leer gelassen, wird dafür nichts
  gesendet, und mehr Items gehen an Needs Review. Ausgefüllt, aber ohne Text für ein Item, wird ein
  leerer Text gesendet, damit ein fehlerhafter Ausdruck überall dort als `shownMismatch` sichtbar wird,
  wo die Antwort einen ganzen Ersatzwert enthält, statt diese Prüfungen auszulassen.
- **Nehmen Sie ihn aus demselben Item**, mit dem Ausdruck des zugehörigen Items oben (`.item`): Der
  maskierte Text eines anderen Items wird nur dort markiert, wo die Antwort einen ganzen Ersatzwert
  enthält, und eine Antwort, die den Kunden nur beim Vornamen nennt, könnte den echten Vornamen eines
  anderen Kunden zurückbekommen. Deshalb hält der Node bei einem Masked Text an, der die Items eines
  anderen Nodes nach ihrer Stelle liest, mit `.first()`, `.last()`, jedem `.all(`
  (`$('Latet Mask').all()[$itemIndex]` ist das Item des Mask-Nodes an der Stelle dieses Nodes, die ein
  Filter oder ein fehlgeschlagenes Item dazwischen verschiebt), `.itemMatching(` eines anderen Index
  oder `$node["Latet Mask"].json`; die Eingabe dieses Nodes nach ihrer Stelle (`$input.first()`, `.last()`,
  `.all()` außer `$input.all()[$itemIndex]`, `.itemMatching(` eines anderen Index); oder mit
  `$items(`, mit einem Fehler, der sagt, ihn mit `.item` oder `.itemMatching($itemIndex)` zu lesen oder
  One Masked Text for All Items einzuschalten, ohne den Ausdruck oder einen Text zu zitieren. Und wenn Items einer Ausführung mit
  verschiedenen Texten genau denselben Masked Text haben, gehen sie alle mit gesetztem
  `sharedMaskedText` an Needs Review, jeder Text ohne maskierten Text gesendet, sodass darin kein
  Namensteil allein zurückkommt und ein Vorname allein ein Ersatzwert bleibt, als `name-part`
  aufgelistet.
- **One Masked Text for All Items**, in den Optionen, standardmäßig aus: Schalten Sie sie ein, wenn
  jedes Item denselben maskierten Text bekommen hat, einen gemeinsamen Prompt oder eine in Items
  aufgeteilte Antwort. Der Node nimmt dann einen Masked Text an, der ein anderes Item liest, und lässt
  die Items, die einen teilen, weitergehen wie alle anderen.
- **A Name Used Alone**, in den Optionen: Latet setzt einen Teil des Namens einer Person allein
  (`Hallo Luca,` für den Ersatzwert `Luca Ferri`) nur für die Personen zurück, die der Masked Text des
  Items nennt, und `restoredParts` zählt jede solche Stelle. **Restore**, der Standard, lässt das Item
  weitergehen; **Send to Needs Review** macht es zu einem Item, in dem ein Ersatzwert übrig sein kann.
- **Zwei Ausgänge, Restored und Needs Review.** Ein Item geht an Needs Review, wenn in seinem
  wiederhergestellten Text ein Ersatzwert geblieben sein kann (`unrestored` ist nicht leer,
  `not-checked` eingeschlossen), wenn sein Text einen ganzen Ersatzwert enthält, den sein Masked Text
  nicht enthält (`shownMismatch`), wenn sein Masked Text auch der eines anderen Texts ist
  (`sharedMaskedText`), oder, mit A Name Used Alone auf Prüfung, wenn ein Namensteil allein
  zurückkam. Kein Item geht an Restored, ohne dass der Server seinen Text geprüft hat.
- **If a Fake May Be Left**, in den Optionen: **Send to Needs Review**, der Standard; **Mark the
  Item**, ein Ausgang, auf dem jedes Item mit den Feldern unten weitergeht; oder **Stop the Workflow**,
  ein Fehler, der den Index des Items nennt und nach Grund zählt, was geblieben sein kann, ohne je einen
  Text zu zitieren.
- **Felder**, neben `restored`: `restoredParts`, wie oft ein Teil des Namens einer Person allein
  zurückkam, jede Stelle gezählt (`null` von einem Server, der sie nicht zählt); `unrestored`, die
  Stellen des wiederhergestellten Texts, an denen ein Ersatzwert geblieben sein kann, jede
  `{type, class, start, end, reason}` mit einem der sieben Gründe aus
  [der Antwort eines Modells](../#die-antwort-eines-modells), leer, wenn der ganze Text geprüft und
  nichts gefunden wurde; `shownMismatch`, `true`, wenn der Text einen ganzen Ersatzwert enthält, den
  sein Masked Text nicht enthält (der maskierte Text eines anderen Items, der Text im Klartext, ein
  leerer Text), sonst `false`; und `sharedMaskedText`, `true`, wenn ein anderes Item der Ausführung mit
  einem anderen Text denselben Masked Text hat, sonst `false`.

**Ein fehlgeschlagenes Item.** Mit Continue On Fail geht ein fehlgeschlagenes Item nur mit `error`
weiter, ohne Text und ohne `unrestored`: eines, dessen Masked Text, Textfeld oder Optionen n8n nicht
lesen konnte (ein Ausdruck, dessen Node nicht gelaufen ist, oder dessen Item n8n diesem nicht zuordnen
kann), eines, dessen Aufruf der Server abgelehnt hat, eines, das Stop the Workflow angehalten hat (die
anderen Items gehen weiter), oder jedes Item, wenn die Zugangsdaten oder die Optionen nicht gelesen
werden konnten oder wenn der Masked Text ein anderes Item liest. Es geht an Needs Review, oder mit Mark
the Item oder Stop the Workflow auf den einen Ausgang, wo ein Filter, der `unrestored`, `shownMismatch`
und `sharedMaskedText` liest, auch `error` prüfen muss. Mit **On Error** auf
*Continue (using error output)* legt n8n selbst das Item, das der Node bekommen hat, also die
ungeprüfte Antwort des Modells, auf den Ausgang Error: Auch dieser Zweig darf keinen Kunden erreichen.

**Ein älterer Server.** Unmask in der Node-Version 2 schlägt mit einem Server vor Latet 0.18.0, der
nicht sagt, was geblieben sein kann, mit einem Fehler fehl, der das sagt, statt seine Items als geprüft
weiterzugeben: Aktualisieren Sie den Server, oder verwenden Sie einen Node der Version 1. Direkt nach
dem Update des Servers auf 0.18.0, bis er die neuen Schlüssel des Tresors erstellt hat, kommt jedes Item
`not-checked` zurück und geht an Needs Review.

**Viele Items `not-checked`.** Ein Aufruf schlägt im Tresor des Schlüssels nur bis zu einer Grenze
nach, für seine Items der Reihe nach, jeden Text mit seinem Masked Text, beide zusammen gezählt: Ein
Item jenseits davon kommt `not-checked` zurück, mit allen Items danach im Aufruf, und geht an Needs
Review; die Items davor sind geprüft. Ein Unmask der Node-Version 2 sendet 100 Items pro Aufruf, wenn
**Batch Size** in den Optionen nicht gesetzt ist. Ein Aufruf mit 1.000 gewöhnlichen Antworten (je etwa
115 Wörter mit einem Betrag, einem Datum, einer Referenz und einer IBAN), jede mit ihrem Masked Text
(Anweisungen, dann die Nachricht eines Kunden, so lang wie die Antwort), wird ganz geprüft, der
Standard lässt also Spielraum. Setzen Sie Batch Size herab, wenn Items `not-checked` zurückkommen, und
senden Sie einen sehr langen Text allein (Batch Size 1).

**Bitten Sie das Modell, Werte unverändert zu lassen.** Latet fügt dem Prompt des Modells nichts hinzu.
Eine Zeile wie diese im Prompt des Modell-Nodes lässt weniger Ersatzwerte für Needs Review übrig:

```text
Übernimm Namen, Nummern, E-Mail-Adressen und IBANs genau so, wie sie geschrieben sind; formatiere sie nicht um und übersetze sie nicht.
```

## Wo die Ersatzwerte aufbewahrt werden

Die Ersatzwerte und die echten Werte, für die sie stehen, werden im Tresor des API-Schlüssels auf dem
Latet-Server aufbewahrt, den der Inhaber des Workflows betreibt: im PostgreSQL des Servers,
verschlüsselt mit dem Identitätsschlüssel des API-Schlüssels, den wiederum der Hauptschlüssel des
Servers verschlüsselt ([was der Server speichert](../../concepts/server/#was-der-server-speichert)).
Die Nodes bewahren keine davon auf; n8n bewahrt nur die Texte der Items so auf, wie sie durch den
Workflow gehen, in seinen gespeicherten Ausführungen, wie bei jedem Node.

- **Ein Neustart verliert nichts**, weder von n8n noch vom Latet-Server: Ein Wert behält seinen
  Ersatzwert, und ein Text, der letztes Jahr maskiert wurde, lässt sich noch wiederherstellen.
- **Ein Wert verlässt den Tresor nur über Forget oder mit seinem Schlüssel**
  (`latet server keys remove`). Werte verfallen nicht.
- **Ein Server, der nicht antwortet, lässt den Node fehlschlagen** (ein 503 oder ein Aufruf, der nicht
  durchgeht), statt einen Text im Klartext durchzulassen: Mask liefert keinen Text, Unmask stellt
  nichts wieder her. Mit Continue On Fail geht das Item mit `error` und ohne Text weiter; mit
  *Continue (using error output)* legt n8n das Item, das der Node bekommen hat, mit seinem Text, wie er
  ankam, auf den Ausgang Error: Halten Sie diesen Zweig vom Modell und von Kunden fern.
- **Ein verlorener Hauptschlüssel macht den Tresor für immer unlesbar**: Kein Ersatzwert daraus lässt
  sich mehr wiederherstellen. Bewahren Sie eine Kopie des Hauptschlüssels sicher auf, getrennt von den
  Sicherungen der Datenbank.

Die [README](https://github.com/Latet-AI/n8n-nodes-latet#readme) des Pakets listet jedes Feld, das die
Nodes schreiben, und die Fehler, die sie melden.
