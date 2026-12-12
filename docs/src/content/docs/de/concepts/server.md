---
title: Latet auf einem Server
description: Bereiche, Speicherung, gemeinsame Einstellungen und die Vertrauensgrenze eines Latet-Servers.
---

Ein Latet-Server empfängt geschützte Anfragen verbundener Agenten. Im Gateway-Modus
maskiert er sie vor der Weiterleitung an den Modellanbieter und setzt auf dem geschützten
Rückweg die echten Werte wieder ein; als Claude Code erkannte Anfragen nutzen das Plugin und die unten
beschriebene reine Prüfung. Originaldaten können den Latet-Server erreichen. Ein Server
verändert, wem Sie vertrauen müssen. Er macht die Erkennung nicht unfehlbar und schützt
keinen Verkehr, der Latet nicht erreicht.

## Verbundene Clients

Der Rechner muss die Serverroute verwenden und Verbindungs- und Zugangsdatenbindungen
privat halten. Die serverseitige Maskierung deckt Gateway-Clients ab. Claude Code braucht
zusätzlich das Plugin: Im unterstützten verbundenen Windows-Terminal wählen die private
Hilfsprozessbindung und vertrauenswürdige Einstellungen die Server-Bridge aus.
Das persönliche Token des Hilfsprozesses wird über stdin übergeben; die Metadatenbindung ist kein Tokenspeicher.
Eine fehlende oder unsichere Bindung stoppt diesen Weg.

Bei als Claude erkannten Anfragen maskiert das Plugin Tool-Beschreibungen, und die
abschließende Prüfung des Servers liest auch Beschreibungen, Parameterschemas und Beispiele
der Tools: Ein darin im Klartext gebliebener Wert stoppt die Anfrage. Anfragemarker belegen nicht,
dass das Plugin lief. Der [Schutzumfang](../protection-scope/) erklärt diese enge Ausnahme
und die getrennten Ausgabeschema-Prüfungen. [Einen Rechner verbinden](../../getting-started/server/)
beschreibt das Einrichten der Agenten, Diagnosen, erneutes Senden der Identität und Trennung.

Ist Latet in einem Ordner ausgeschaltet, wird eine Anfrage, die eine Instanz dafür erhält, bevor das Plugin es
dem Server mitgeteilt hat, so maskiert, als wäre Latet eingeschaltet: Im Zweifel schützt es.

### Token und Schlüssel eines Rechners

Wenn sich ein Rechner verbindet, gibt ihm der Server zwei Geheimnisse, jedes nur einmal angezeigt. Das
**Token** geht an die Agenten: Claude Code hält es in seinen Einstellungen und seiner Umgebung
(`LATET_BRIDGE_TOKEN`), wo jeder Befehl, den es ausführt, es lesen kann. Von überall, wo der Server
erreichbar ist, öffnet das Token die Bridge des Plugins und den Proxy des Bereichs (wer es besitzt, kann
im Bereich Texte maskieren und für deren Ersatzwerte die echten Werte wieder einsetzen lassen), sagt, wem
es gehört, und widerruft sich selbst. Der **Rechnerschlüssel** bleibt im Anmeldedatenspeicher des Rechners oder in
der privaten Tokendatei, und kein Agent erhält ihn: Der Server verlangt ihn zusätzlich, bevor er einen
Anmeldelink zum Dashboard ausgibt oder der Identität der Person etwas hinzufügt. So öffnet das Token
allein nie das Dashboard, in dem jedes Original angezeigt werden kann, und verringert nie den Schutz der
Person: Die einzige Änderung, die es an ihren Einstellungen vornehmen kann, ist, ein Ziel für eine
Adresse hinzuzufügen, was nichts verringert. Der Schlüssel hindert ein nach außen gelangtes Token (aus der
Umgebung, den Einstellungen, einem Log oder mit einem einzigen `curl`) daran, das Dashboard zu öffnen;
einen Befehl, der geschrieben wurde, um beide aus dem Anmeldedatenspeicher zu lesen, hält er nicht auf.
Auf einem verbundenen Rechner verweigern `latet dashboard` und `latet identity send` die Ausführung in
einem Agenten, und `latet disconnect` vergisst beides.

### Was auf dem Rechner bleibt

- **Die `latet.yaml` eines Repositorys gilt nicht.** Der Server liest keine Datei des Rechners: Was
  ein Team in seiner Projektdatei teilt (ein strengeres Profil, seine Begriffe und Erkenner), erreicht
  die Anfragen einer verbundenen Person nicht. In einem solchen Projekt weisen `latet doctor` und
  `latet claude` darauf hin. Legen Sie es in Ihrem Dashboard fest: Importieren Sie die `latet.yaml` des
  Projekts unter **Regeln** mit **Regeln importieren**.
- **Die Prüfung der CLAUDE.md-Dateien**, die Claude Code seinem Prüfer des Auto-Modus gibt, läuft
  auf dem Rechner, in `latet doctor`.
- **Claude Code über einen Server braucht in dieser Version ein Windows-Terminal.** Unter Linux und
  macOS hält sein Plugin jeden Prompt zurück, und Latet weist schon beim Einrichten darauf hin. Der
  Print-Modus (`claude -p`) wird auf jedem verbundenen Rechner zurückgehalten.

### Zertifikate und eigene Verbindungen der Agenten

Jeder Agent vertraut dem Zertifikat des Servers über eine eigene Variable, die Latet setzt:
`NODE_EXTRA_CA_CERTS` für Claude Code und OpenCode, `CODEX_CA_CERTIFICATE` für Codex. Sie ergänzt das, dem der
Agent schon vertraut, und die Kopie, die Latet schreibt, behält die Zertifikate, die die Person dort angegeben hatte,
etwa die Zertifizierungsstelle ihres Unternehmens. Ein selbstsigniertes Zertifikat erreicht die Agenten nur in
der Form, die `latet server certificate --make` ihm gibt, beschränkt auf den eigenen Namen oder die Adresse des
Servers; ein Zertifikat der Zertifizierungsstelle des Unternehmens funktioniert so, wie es ist.

Beim Start rufen die Agenten auch ihre eigenen Hersteller auf, außerhalb von Latet: Claude Code `api.anthropic.com`
mit seinem API-Schlüssel, sofern sein nicht notwendiger Datenverkehr in seinen Einstellungen nicht abgeschaltet ist;
Codex `chatgpt.com` und `api.github.com` für seine Plugins; OpenCode die npm-Registry und GitHub. Keiner dieser
Aufrufe enthält die Adresse des Bereichs, seinen Routenschlüssel oder das Token. Wo der Server der einzige Weg zu
den Modellen sein muss, sperren Sie die Hosts der Modellanbieter, darunter `api.anthropic.com` und `chatgpt.com`,
und schalten Sie den nicht notwendigen Datenverkehr von Claude Code ab; die Plugin-Liste von Codex funktioniert dann
nicht. Zum Beispiel:

```text
allow  latet.acme.lan:443                        # the Latet server
allow  api.github.com:443, github.com:443        # Codex's plugins and OpenCode's start-up, if wanted
allow  registry.npmjs.org:443                    # OpenCode's start-up, if wanted
deny   api.anthropic.com:443, chatgpt.com:443    # the models only through the server
deny   every other host of the AI providers
```

## Bereiche und Instanzen

Jede Person und jeder API-Schlüssel hat einen eigenen Bereich mit Tresor, Verlauf und
Einstellungen. Die Rechner einer Person teilen diesen Bereich. Ein API-Schlüssel steht
für ein Programm, hat kein persönliches Dashboard und erhält seine Einstellungen vom Administrator.

Eine Instanz ist ein laufender Latet-Serverprozess. Mehrere Instanzen können dieselbe
öffentliche HTTPS-Adresse hinter einem Lastverteiler bedienen und dieselbe PostgreSQL-Datenbank,
Valkey und denselben Hauptschlüssel verwenden, und eine Maschine kann mehrere davon betreiben,
Worker genannt. PostgreSQL speichert dauerhaften Zustand; Valkey koordiniert kurzlebigen Zustand.
Anfragen benötigen keine Sitzungsbindung. Weitere Instanzen erzeugen keine getrennten Kopien des
Bereichs einer Person. Die Dienstanforderungen stehen unter [Serverbetrieb](../server-operations/).

Der Tresor einer Person liegt in PostgreSQL, wie der eines API-Schlüssels. Eine Instanz, die die
Person bedient, hält ihn ganz im Speicher, wenn er beim Aufbau des Bereichs 35.000 Werte oder weniger
hat; darüber hält sie die Werte, die die Person zuletzt verwendet hat, die Fingerabdrücke der Wörter
des Tresors und jeden Wert, den kein Wort eines Textes findet, und sucht die anderen in PostgreSQL,
sobald ein Text sie braucht. Vor jeder Anfrage liest sie in PostgreSQL, was die anderen Instanzen
geändert haben, sodass ein Wert, der auf einer Instanz gespeichert oder vergessen wurde, bevor eine
Anfrage beginnt, von dieser Anfrage auf jeder anderen gesehen wird. Eine Person, deren Tresor Werte
enthält, die vor Latet 0.10.0 gespeichert wurden, wird bedient, wie 0.10.0 sie bediente, bis ihr
Bereich neu aufgebaut wird, nachdem deren Wörter erzeugt sind: Ihr Bereich hält ihren ganzen Tresor im
Speicher, gleich wie groß, und liest keinen Änderungszähler, sodass ein Wert, den eine andere Instanz
speichert, ihn über seine Nachricht erreicht oder, wenn die Nachricht verloren geht, über die nächste
Prüfung des Heartbeats.

## Was der Server speichert

Werte und Ersatzwerte im Tresor, aufgezeichnete Texte und Bilder sowie die Einstellungen
eines Bereichs werden mit dessen Identitätsschlüssel verschlüsselt. Dieser Schlüssel
wird mit dem Hauptschlüssel des Servers verschlüsselt; gemeinsame Einstellungen ebenfalls
mit dem Hauptschlüssel. Bewahren Sie den Hauptschlüssel getrennt von Datenbanksicherungen
auf. Ohne den passenden Schlüssel lassen sich verschlüsselte Daten nicht wiederherstellen.

Einige Metadaten bleiben in PostgreSQL lesbar: Identitätsnamen und E-Mail-Adressen, externe Kennungen,
Tokenbezeichnungen, Berechtigungen und Zeitpunkte, Regelnamen im Tresor, Zähler und Zeitpunkte sowie Akteure,
Aktionen, Ziele, Kennungen, Anzahlen und Clientadressen des Administrationsprotokolls. Projekt- und
Unterhaltungskennungen im Verlauf verwenden schlüsselabhängige Hashes. Jeder Tresor, der einer Person wie der eines
API-Schlüssels, speichert außerdem die Wörter seiner Werte und Ersatzwerte als schlüsselabhängige Hashes, über die
ein Text sie findet, und neben jedem Wort seinen Fingerabdruck, einen 64-Bit-Fingerabdruck unter einem vom
Schlüssel der Identität abgeleiteten Schlüssel, den die Instanzen im Speicher halten, mit dem Zählerstand der
Änderung, die die Zeile zuletzt geschrieben hat. Ein Hash oder ein Fingerabdruck zeigt kein Wort: Wer die
Datenbank liest, sieht, welche Zeilen einer Identität ein Wort gemeinsam haben, wie viele es sind, und an den
Zählerständen, welche Zeilen sich in welcher Reihenfolge geändert haben. Die Fingerabdrücke desselben Wortes sind
bei einer anderen Identität andere. Die Zeilen des Verlaufs eines API-Schlüssels und die gemerkten Antworten
seines lokalen Prüfers speichern schlüsselabhängige Hashes der Einträge und Werte des Tresors, die sie nennen, damit
ein Vergessen sie findet: Wer die Datenbank liest, kann erkennen, welche Zeilen denselben Eintrag oder denselben
Wert nennen, nie, welcher Wert es ist. Die Zeilen einer Person speichern keine. Jeder Tresor speichert den
schlüsselabhängigen Hash jedes Ersatzwerts, den er stillgelegt hat (den eines vergessenen Werts oder einen ersetzten),
damit kein anderer Wert ihn erhält: Er zeigt, wie viele Ersatzwerte stillgelegt wurden, nie welche. Valkey
verwendet mit Schlüssel abgeleitete Namen, verschlüsselte sensible Nutzdaten und signierte
Koordinationsnachrichten.

Seit Latet 0.18.0 speichert jeder Tresor außerdem kompakte Schlüssel, über die eine geprüfte
Wiederherstellung und die Unterhaltung eines Agenten einen Ersatzwert finden, den ein Modell in anderer
Schreibweise geschrieben hat ([Antworten wiederherstellen](../restoring-answers/)). Für jeden Eintrag
einer Telefonnummer, einer IBAN, einer Kartennummer, einer Umsatzsteuer-Identifikationsnummer oder einer
nationalen Ausweisnummer: die schlüsselabhängigen Hashes der Buchstaben und Ziffern seines Ersatzwerts
und seines Werts, in ihrer Reihenfolge, und der nationalen Nummer einer Telefonnummer, ohne
Landesvorwahl, jeder davon, wo er eine Ziffer enthält; die Zeile eines Ersatzwerts behält außerdem den
schlüsselabhängigen Hash der Buchstaben und Ziffern seines Werts, sodass zwei Einträge desselben Werts in
zwei Schreibweisen als einer gelesen werden. Für jede Person: der schlüsselabhängige Hash jedes Wortes
mit mindestens 3 Buchstaben des Ersatzwerts, nie des Werts. Jede Art von Schlüssel (eines Ersatzwerts
oder eines Werts, einer ganzen oder einer nationalen Nummer, eines Namensteils) wird unter einer eigenen
Bezeichnung gehasht, sodass zwei Arten nie denselben Hash ergeben. Ein Ersatzwert, der seinen Eintrag
verlässt (sein Wert vergessen oder der Ersatzwert neu vergeben), behält seine Schlüssel als
stillgelegte Zeilen ohne Eintrag, damit kein neuer Ersatzwert sie bekommt. Ein Eintrag, dessen
Schlüssel sich nicht erstellen lassen (einer, der sich nicht öffnen lässt, eine Person, deren
Ersatzwert kein Wort mit mindestens 3 Buchstaben hat, ein Ersatzwert und ein Wert nur aus Buchstaben),
hat eine Zeile, die kein Schlüssel ergibt, damit die Zählung der Einträge mit erstellten Schlüsseln
vollständig sein kann. Diese Zeilen enthalten keinen Wert und keinen Ersatzwert. Jede hat ihren
Fingerabdruck, wie die Zeile eines Wortes, den ihrer Art, mit dem Zählwert der Änderung, die sie
zuletzt geschrieben hat: Die Instanzen halten die Fingerabdrücke im Speicher und fragen PostgreSQL nur
nach einem Schlüssel, der einen hat. Aus den Zeilen erfährt, wer die Datenbank liest, innerhalb einer
Identität, welche Einträge dieselbe Nummer in verschiedenen Schreibweisen enthalten, was die Hashes
ihrer Wörter nicht zeigen; welche Ersatzwerte von Personen einen Vor- oder Nachnamen gemeinsam haben;
wie viele Schlüssel jeder Eintrag hat, und welcher Art, da die Art jeder Zeile im Klartext steht (ein
Schlüssel eines Werts der Art `value-national` sagt, dass seine echte Telefonnummer mit `+` oder `00` geschrieben
war); wie viele Ersatzwerte mit ihren Schlüsseln stillgelegt wurden;
und aus den Zählwerten, welche Zeilen sich geändert haben und in welcher Reihenfolge. Die
Fingerabdrücke zeigen nicht mehr als die Hashes. Wie bei den Wörtern werden die Hashes und die
Fingerabdrücke mit einem eigenen Schlüssel der Identität gebildet: Die derselben Nummer sind bei einer
anderen Identität andere.

Die Verschlüsselung gespeicherter Daten verbirgt Originale nicht vor dem laufenden
Server oder seinem Betreiber. Berechtigte Dashboardansichten erhalten Originale im
Browser. Ein Administrator kann den Einmalcode einer Person ausstellen und
damit auf ihr Dashboard zugreifen; dieser Vorgang wird protokolliert. Er kann auch einen
Prüfdienst konfigurieren, der Originaltext erhält. Vertrauen Sie entsprechend den
Serveradministratoren, dem Betreiber und diesem Prüfdienst. Verschlüsselung und Signaturen
verhindern nicht, dass jemand mit Datenbankschreibzugriff einen älteren gültigen Zustand wiederherstellt.

Das Leeren des aufgezeichneten Verlaufs entfernt die Aufzeichnungen dieses Bereichs,
nicht seinen Tresor. Sicherungen, Agententranskripte, Aufzeichnungen des Anbieters und
bereits an einen Browser gelieferte Kopien werden dadurch nicht gelöscht.

## Gemeinsame Einstellungen und eigene Regeln

Die gemeinsamen Einstellungen sind, was der Server zum Betrieb braucht, für jeden Bereich gleich:
die Ziele, an die Anfragen gehen dürfen, der gemeinsame lokale Prüfer, die Texterkennung, der
Verlauf und seine Aufbewahrung. Administratoren legen sie fest. Schutzregeln (Begriffe, Erkenner,
das Profil, Richtlinien und der Rest) gehören jeder Identität selbst: Personen legen ihre im
Dashboard fest, und ein Administrator legt die eines API-Schlüssels mit `latet server config --key`
und `latet server rules --key` fest.

Ein Team teilt seine Regeln von Hand: Eine Person exportiert sie (**Regeln exportieren** auf der
Seite **Regeln** des Dashboards oder `latet rules export` auf einem Rechner, der mit keinem Server
verbunden ist), und jede Person importiert die Datei in ihr eigenes Dashboard.
[Export und Import](../export-import/) beschreibt die Datei. Regeln, die für alle festgelegt sind
und die niemand lockern kann, sind die [gesperrten Regeln](../../enterprise/locked-rules/) der
Enterprise Edition eines Servers.

Eine gemeinsame Änderung, die den Schutz verringert, etwa ein auf eine andere Adresse verlegtes Ziel
oder ein ausgeschalteter Prüfer, wartet auf die Freigabe der Person. Bis dahin gelten ihre zuvor
freigegebenen, strengeren Einstellungen. Das Speichern eigener Änderungen gibt die wartende
gemeinsame Änderung nicht frei, auch wenn derselbe Eintrag enthalten ist. Ein persönlicher
Speichervorgang kann kein für alle festgelegtes Ziel unbemerkt entfernen.

Bei einem API-Schlüssel gibt es niemanden, der eine solche Änderung freigibt: Sie erreicht den
Bereich des Schlüssels sofort, auch eine Änderung, die den Schutz verringert. Prüfen Sie daher, was
eine Änderung an den gemeinsamen Einstellungen für Ihre Programme bedeutet, bevor Sie sie vornehmen.

Unterscheiden Sie diese Speicherergebnisse:

| Ergebnis | Bedeutung |
| --- | --- |
| `409 settings_stale` | Die Einstellungen wurden seit dem Laden der Seite geändert; von diesem Speichervorgang wurde nichts übernommen. Laden Sie vor weiteren Änderungen neu. |
| `409 settings_change_waits` | Die wartende Änderung lässt sich derzeit nicht mit den freigegebenen Einstellungen verbinden; von diesem Speichervorgang wurde nichts übernommen. |
| `409 settings_saved_change_pending`, `saved: true` | Ihre Änderungen wurden gespeichert, aber der wartende Vorschlag konnte nicht aktualisiert werden. Laden Sie neu und prüfen Sie die wartende Änderung; wiederholen Sie den Speichervorgang nicht ungeprüft. |
| `409 settings_terms_too_long` | Ein Begriff überschreitet die zulässige Länge; von diesem Speichervorgang wurde nichts übernommen. |

Auch andere Grenzen und Speicherfehler können einen Speichervorgang ablehnen. Ein
HTTP-Fehler allein belegt nicht, dass nichts geschrieben wurde. Bewahren Sie den
zurückgegebenen Grund und einen möglichen Hinweis auf teilweise gespeicherte Änderungen auf.

### Eigene Ziele einer Person

Ein Ziel, das eine Person in ihren eigenen Einstellungen festlegt, führt nie in das eigene Netz des Servers. Eine private,
Unique-Local-, Carrier-Grade-NAT-, Loopback-, Link-Local-, Multicast- oder reservierte Adresse wird abgelehnt, als
Adresse geschrieben oder als Name, der dorthin auflöst; ebenso die IPv6-Formen, die eine IPv4-Adresse tragen oder zu
einem Gateway führen (6to4, Teredo, NAT64-Präfixe). In einem Netz mit NAT64 erfährt der Server dessen Präfixe, wie
RFC 7050 es beschreibt, und bis dahin erreicht er keine IPv6-Adresse, die ein NAT64 übersetzen könnte: Ein Name, der
auch eine IPv4-Adresse hat, geht dorthin. Ein Name wird beim Verbinden erneut aufgelöst, und die Anfrage geht an
eine geprüfte Adresse: die erste, die antwortet, in der Reihenfolge, die das System angibt (eine mit noch offener
Verbindung zuerst); die nächste wird nur versucht, wenn die Verbindung zur vorigen scheiterte, bevor etwas von der
Anfrage gesendet wurde. Für diese Ziele wird kein Proxy verwendet. Nur ein Administrator legt in den gemeinsamen
Einstellungen ein Ziel innerhalb des Netzes fest.

Ein reiner IPv6-Server hinter DNS64 mit dem bekannten Präfix erreicht daher kein eigenes Ziel einer Person,
das nur über IPv4 erreichbar ist.

## Die Grenzen eines Bereichs

- **Regeln:** Die eigenen Einstellungen einer Person enthalten höchstens 500 Erkenner, 500 Feldregeln und 500
  Muster für Werte, die nie maskiert werden, gezählt über die Einstellungen und alle ihre Projekte. Ein
  Speichern darüber hinaus wird abgelehnt.
- **Projekte:** höchstens 200 pro Person.
- **Werte:** Ein Wert mit mehr als 16.384 Zeichen wird geschwärzt statt durch einen Ersatzwert ersetzt und
  weder aufbewahrt noch wieder eingesetzt; ein Begriff hat höchstens 8.192 Zeichen.
- **Speicher:** Eine Instanz, auch jeder Worker, gibt ihren Bereichen feste 2 GiB, und ein Bereich nutzt
  höchstens die Hälfte davon, dazu bis zu einem Achtel dieser Hälfte für seine Detektoren (128 MiB). Ein Bereich,
  der seinen Anteil ausschöpft, lernt keinen neuen Wert: Eine Anfrage, die einen bringt, wird mit einem Hinweis
  darauf gestoppt, bis im Dashboard Werte vergessen werden, Regeln oder Projekte weniger werden oder der Server
  mehr hat. Kein Bereich einer anderen Person wird geschlossen, um Platz zu schaffen. Was die Detektoren darüber
  hinaus belegen, stoppt nie einen Wert.
- **Statistiken** zählen die letzten 100.000 Austausche, und eine Person behält ihre zehn neuesten
  Dashboard-Sitzungen.

## Die Schutzgrenze

Latet kann nur unterstützte Anfragen prüfen, die durch Latet geleitet werden. Verlangt
die Firmenrichtlinie, dass sämtlicher Modellverkehr über den Server läuft, muss das
Netzwerk direkte Verbindungen der Rechner zu Modellanbietern verhindern. Richten Sie
diese Einschränkung an der Netzwerkgrenze ein und pflegen Sie sie dort; Latet installiert
und erzwingt sie nicht. Beliebiger Netzwerkverkehr von Tools ist von dieser Zusage nicht abgedeckt.

[Was geschützt ist und was nicht](../protection-scope/) beschreibt Erkennungs-, Bild-
und Protokollgrenzen. Nicht unterstützte Inhalte können auf einem geschützten Serverpfad
abgelehnt oder zurückgehalten werden. Eine historische Markierung oder ein verfügbarer
Anbieterendpunkt belegt keine Unterstützung. Ein Server kann das Repository eines
verbundenen Rechners nicht lesen, nur weil ein Projekt im Dashboard erscheint. Er kennt
nur die Projektinformationen, die ihm übermittelt wurden.

Für Administrationsbefehle beginnen Sie mit [Einen Latet-Server verwalten](../../getting-started/server/).
