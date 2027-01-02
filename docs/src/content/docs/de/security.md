---
title: Sicherheit und Bedrohungsmodell
description: Wogegen Latet schützt, wogegen nicht und wie es sich selbst schützt.
---

:::note[Eine Schutzschicht unter mehreren]
Latet maskiert, was seine Detektoren erkennen, und manche Agenten und Oberflächen sind konzeptionell
abgedeckt statt live getestet (welche, steht auf der Seite des jeweiligen Agenten). Machen Sie es nicht zu Ihrem
einzigen Schutz für Daten, die Ihren Rechner nie verlassen dürfen.
:::

## Was Latet schützt

Erkennbare geheime Werte und personenbezogene Daten in Ihrem Arbeitsbereich und Ihren
Unterhaltungen: API-Schlüssel, Tokens, Passwörter, private Schlüssel, Zugangsdaten in
Verbindungszeichenfolgen, E-Mail-Adressen, Telefonnummern, IBANs, Kartennummern,
Identifikations-, Steuer- und Umsatzsteuer-Identifikationsnummern, IP-Adressen, die Begriffe, die
Sie hinzufügen, und die Identität dieses Rechners. Die [Seite zur Erkennung](../concepts/detection/)
sagt genau, was erkannt wird.

## Vertrauensgrenzen

Bei einer verbundenen Bereitstellung gilt auch die [Vertrauensgrenze des Servers](../concepts/server/):
Originale können den Server und authentifizierte Dashboard-Ansichten erreichen.
Administratoren verwalten die Serverkonfiguration und die Einstellungen, die der Server teilt,
etwa seine Ziele und seinen Prüfer; Zertifikatsbindungen, Zugangsdaten und Agentenbindungen
bleiben auf den Rechnern. Beschränkungen des ausgehenden
Verkehrs zu den Anbietern setzen Sie separat durch, wenn der Server die Kontrollstelle des Unternehmens sein muss.
Ein Server wertet die Marker einer Anfrage nicht als Beleg dafür, dass das Plugin von Claude Code
lief: Er prüft auch die Beschreibungen, Schemas und Beispiele der Tools.

- **Ihr Rechner** gilt als vertrauenswürdig: der Agent, seine Tools, das Plugin und der Daemon von
  Latet und Ihre Dateien.
- **Dem Modellanbieter** werden diese Werte nicht anvertraut. Latet nimmt nichts darüber an,
  wie Anfragen protokolliert, aufbewahrt oder verwendet werden, sobald sie ankommen, und hält die
  Originale daher von ihm fern.
- **Das Netzwerk** dazwischen ist wie üblich durch TLS geschützt.

## Unterhaltungen, Projekte und Wiederherstellung

Unterhaltungs-IDs gruppieren Anfragen; sie authentifizieren keine Person und erstellen keinen
Tresor. Das Gateway verwendet den ersten nicht leeren Header in dieser Reihenfolge:
`x-claude-code-session-id`, `session-id`, `session_id`, `thread-id`, `x-session-id`. Bei der Responses
API folgt eine bekannte `previous_response_id`, dann ein `prompt_cache_key` als Zeichenkette.
Diese Namen werden im Bereich der aktuellen Serveridentität oder in der lokalen Instanz gesucht.

Ohne einen dieser Bezeichner leitet Latet einen Schlüssel aus dem Anfang des Anfrageverlaufs ab,
wobei nur die ersten 8.192 Zeichen seiner kompakten Serialisierung verwendet werden. Getrennte Chats
mit identischem Anfang oder Unterschieden erst nach diesem Präfix können deshalb dieselbe
Unterhaltung teilen. Das ist die Wiederverwendung derselben Eingabe, keine kryptografische
Hash-Kollision. Der Schlüssel hält zustandslose Folgeanfragen zusammen, kann aber nicht feststellen,
welchen logischen Chat der Client gemeint hat.

In dieser gemeinsamen Unterhaltung kann die Antwort Werte wieder einsetzen, die in einem der beiden
Chats erfasst wurden. Antwortet der Anbieter etwa in Chat B mit einem zuvor in Chat A ausgegebenen
Ersatzwert, kann Latet das Original aus A lokal wieder einsetzen. Unterschiedliche explizite IDs
vermeiden diese unbeabsichtigte Gruppierung, wenn der Client sie konsequent verwendet. Sie sind
keine Berechtigungsgrenze. Im Text gewöhnlicher HTTP-Anfragen wird ein vom Client eingefügter
Ersatzwert als neuer wörtlicher Wert maskiert; er bezeichnet nicht das Original, das er zuvor
vertrat. Eine Anbieterantwort mit einem unbekannten Ersatzwert gewährt keinen Zugriff auf die
Originale eines anderen Serverbereichs.

Jede Serveridentität besitzt ihren eigenen Tresor und ihre eigenen Unterhaltungsdatensätze.
Gleiche Header, Antwort-IDs, Cache-Schlüssel oder Anfänge überschreiten diese Grenze nicht. Dieselben
Ersatzwert-Bytes können in getrennten Tresoren vorkommen; beim Wiedereinsetzen gilt die Zuordnung des
empfangenden Tresors. Auf einem Rechner teilen Projekte einer Latet-Instanz deren Tresor: Wo das unterstützt wird,
wählt `x-latet-project` Projekteinstellungen,
keinen getrennten Speicher und keine neue Unterhaltung. Getrennt konfigurierte Datenordner und
Tresore bieten getrennte Speicher; verschiedene Repositorys allein reichen nicht. Siehe
[Projekte](../concepts/projects/) und [Latet auf einem Server](../concepts/server/).

**Welche Projektregeln gelten.** Ein Ordner, den eine Anfrage nennt (der Header `x-latet-project`
oder der Arbeitsordner, den ein Agent in seine Anfragen schreibt), ist *nur behauptet*: Die Regeln
seines Projekts, die Schutz hinzufügen, gelten, seine Lockerungen und seine Anfrageausnahmen nicht,
und ein behauptetes Projekt, in dem Latet aus ist, wird abgelehnt. Ein Projekt ist nur dann
*vertrauenswürdig*, wenn Latet es selbst kennt, aus zwei Quellen:

- **Die Bindung des Plugins von Claude Code.** Das Plugin bindet eine Sitzung an das Projekt eines
  Ordners, den Latet kennt; jeder seiner Aufrufe hält die Bindung, die nach 30 Minuten ohne Aufruf
  endet. Dabei gibt es eine bewusst in Kauf genommene Grenze: Eine Anthropic-Messages-Anfrage mit der ID einer laufenden
  Sitzung von Ihnen, die das Plugin gebunden hat, wird nach diesem Projekt entschieden, samt
  Lockerungen und Ausnahmen, welcher Ihrer Clients sie auch sendet. Sie wird trotzdem von der
  abschließenden Prüfung gelesen und nie umgeschrieben, und die Anfragen keiner anderen Person
  erreichen die Bindung. Die Aufrufe, die Claude Code vor dem ersten Aufruf des Plugins macht, der die
  Sitzung bindet (seine Startaufrufe), werden nur nach Ihren eigenen Regeln entschieden, weder nach den
  hinzugefügten Regeln des Projekts noch nach seinen Lockerungen.
- **Ein Startschlüssel.** Ein Agent, den Latet startet, führt einen geheimen Schlüssel dieses Starts
  mit, an das Projekt des Ordners und an Sie gebunden; Latet prüft ihn, entfernt ihn, bevor irgendetwas
  weitergesendet wird, und behält nur einen schlüsselabhängigen Hash davon. Jedes Programm,
  das den Schlüssel besitzt, zählt als dieser Start: Es läuft als derselbe Benutzer, und Latet
  gibt nicht vor, einen Schlüssel an einen Prozess zu binden. Eine Sitzung, die `latet claude`
  gestartet hat, braucht ihren Schlüssel, daher erreicht ihre Sitzungs-ID allein keine Lockerung des
  Projekts.

Siehe [Projekte](../concepts/projects/#vertrauenswürdig-und-behauptet).

## Im Geltungsbereich

- Versehentliche Weitergabe erkennbarer Werte an den Anbieter über Prompts, Dateien,
  Tool-Ausgaben und den Verlauf der Unterhaltung.
- Anfragen, die im Client-Modus mit einem sensiblen Wert im Klartext hinausgehen würden, zum
  Beispiel über einen Weg, den das Plugin nicht abdeckt: Die abschließende Prüfung des Plugins und
  der Daemon blockieren sie.
- Webseiten, die versuchen, den lokalen Daemon zu nutzen (DNS-Rebinding, Cross-Site-Anfragen).
- Ein Teil einer Anfrage, den Latet nicht liest: Pfad, Abfrage, Header und Body werden jeweils
  gelesen, durch eine festgelegte Regel entfernt oder durch eine von Ihnen genehmigte Ausnahme
  durchgelassen, sonst wird die Anfrage nicht gesendet, auf einem Rechner wie auf einem Server
  ([Jeder Teil einer Anfrage](../concepts/protection-scope/#jeder-teil-einer-anfrage)).
- Etwas, das eine neue Version eines Agenten sendet und Latet noch nicht kennt (ein neues Element,
  ein neuer Wert, eine ID oder ein Cache-Schlüssel in einer neuen Form, ein neues Modell): Es wird
  von jedem Detektor gelesen, ein Befund lehnt die Anfrage in jedem Modus ab, und unter
  `unknown_members: ask`, der Voreinstellung, verlässt nichts von der Anfrage den Rechner, bis eine
  Person freigibt, was neu ist. Freigeben braucht die Person: Über eine Karte wird nur in der
  Sitzung des Dashboards entschieden (auf einem Server mit der Anmeldung der Person), nie mit dem
  Startschlüssel eines Agenten. Auf einem Server mit Latet Enterprise und zentralen Freigaben
  entscheidet das Sicherheitsteam, für alle, und niemand gibt frei, was er selbst hätte erzeugen
  können, außer zwei andere Personen haben es ebenfalls gesendet, wie die wartenden Karten sie
  zählen (für jeden Text auch die Einträge abgelehnter Teile und die Freigaben in diesem Feld). Wer
  einen Teil gesendet hat, wird auch anhand einer Aufzeichnung gezählt, die Latet Enterprise führt:
  bis 30 Tage nach der letzten seiner Anfragen, die Latet wegen dieses Teils zurückgehalten oder mit
  einer Freigabe nur für diese Person oder diesen Schlüssel durchgelassen hat, was auch immer aus
  seiner Karte wurde, und für jeden Text anhand jedes Werts dieses Felds (ein Teil, den eine solche
  Freigabe für jeden Text durchlässt, wird nach seinem Feld aufgezeichnet, was nur dazu dient, die
  entscheidende Person zu finden). Die Aufzeichnung enthält keinen Wert und keinen Feldnamen, nur
  schlüsselabhängige Hashes davon, und niemand sieht sie. Wer mit seinen Anfragen in 30 Tagen mehr
  als 1.024 verschiedene neue Teile sendet, zählt für jeden weiteren so, als hätte er jeden Wert
  seines Felds gesendet, und jenseits von 1.024 Feldern so, als hätte er jeden Teil gesendet, aber
  nur, um die entscheidende Person unter den Anfragenden eines Teils zu finden, nie als eine der
  zwei anderen Personen für einen Teil, den er nicht gesendet hat. Die Administration kann eine
  geschlossene Aufzeichnung wieder öffnen (`latet server approvals reopen`, im
  Administrationsprotokoll festgehalten): Die neuen Felder, die gesendet wurden, während sie
  geschlossen war, wurden nie geschrieben und zählen nicht mehr, sobald die geschlossene
  Aufzeichnung endet; und die Regel bindet nie ein Administrationstoken, halten Sie diese Tokens
  also vom Sicherheitsteam fern ([Neue Elemente und
  Werte](../getting-started/upgrading-to-0-11/#neue-elemente-und-werte)).

## Außerhalb des Geltungsbereichs

- **Werte, die die Detektoren übersehen.** Siehe
  [Was geschützt ist und was nicht](../concepts/protection-scope/).
- **Ein kompromittierter Rechner.** Malware, andere Benutzer Ihres Kontos oder ein bösartiges
  Plugin oder ein bösartiger Agent können Ihre Dateien direkt lesen. Latet ist keine Sandbox.
- **Ein Agent, der entschlossen ist, den Schutz von Latet zu verringern, oder dazu verleitet wird.**
  Eine Änderung der Einstellungen, die den Schutz verringert, wartet auf Ihre Freigabe, ebenso eine
  Karte mit Neuem, und Befehle, die Latet ausschalten, verweigern in einem Agenten die Ausführung: eine
  Leitplanke gegen Fehler, kein Schloss. Ein Agent läuft unter Ihrem Benutzerkonto, daher kann einer,
  der es darauf anlegt, Latet zu umgehen, oder einer, der durch eine Prompt-Injection verleitet wird,
  lesen, was Latet liest, und über die lokale Schnittstelle des Daemons eine Sitzung des Dashboards
  öffnen und seine eigene Änderung freigeben, oder die Karte, die seine eigene Anfrage geöffnet hat.
  Eine echte Grenze erfordert [Latet auf einem Server](../concepts/server/), unter einem anderen
  Benutzer oder auf einem anderen Rechner, wo eine Karte nur in der angemeldeten Sitzung der Person
  freigegeben wird. Siehe [Agenten und Ihre Einstellungen](../concepts/agents-and-settings/).
- **Etwas Neues, einmal freigegeben.** Unter `unknown_members: ask` entscheidet eine Person über das,
  was eine neue Version eines Agenten sendet und Latet noch nicht kennt, und diese Risiken bleiben:
  - ein kurzes Wort, das kein Detektor erkennt, etwa der Codename eines Projekts in einem Wert, geht
    hinaus, sobald eine Person es freigibt: Die Person oder das Sicherheitsteam entscheidet über das,
    was sie sieht;
  - eine Person, die freigibt, ohne zu lesen, lässt es durch: Allein ist die prüfende Person die, die
    arbeitet; auf einem Server verlagern zentrale Freigaben die Entscheidung zum Sicherheitsteam;
  - ein Wert, den eine Karte nicht zeigen kann (alles, was nicht aus kleingeschriebenen Wörtern und
    Zahlen besteht), wird allein nach seiner Art freigegeben, ohne gesehen zu werden: Einmal
    freigegeben, geht jeder solche Wert an dieser Stelle durch, gleich welcher Länge, und jeder
    Detektor liest ihn bei jeder Anfrage;
  - ein neues Feld, das für jeden Text freigegeben ist (*Jeden Text hier freigeben*), lässt an
    dieser Stelle jeden Text durch, bei jeder Anfrage von jedem Detektor gelesen, aber von niemandem
    gesehen: Ein Wort, das kein Detektor erkennt, etwa der Codename eines Projekts, verlässt dieses
    Feld, wie unter einer von Hand geschriebenen Ausnahme;
  - bis jemand freigibt, bleibt der Agent stehen: Genau das ist der Zweck;
  - bei einer Anfrage, die Latet nur prüft (Claude Code, Bedrock, Vertex), geht ein Textfeld, das kein
    Anfrageprofil nennt, unter `check` allein mit der abschließenden Prüfung durch, die dort keine Namen
    sucht und keine Feldregeln anwendet; unter `ask` wird eines aus kleingeschriebenen Wörtern nach
    seinem Wert freigegeben und bei jeder Anfrage von jedem Detektor gelesen;
  - wer in die Datenbank des Tresors schreiben kann (auf einem Server in PostgreSQL), kann eine
    inzwischen widerrufene Freigabe zurückholen, indem er eine ältere Kopie der ganzen Datenbank
    zurückschreibt, oder eine Zeile mit der Zählerzeile ihrer Zeit: Die Versiegelung verhindert, dass
    jemand eine Freigabe fälscht oder sie für eine andere Person oder einen anderen API-Schlüssel
    kopiert.
- **Exfiltration über Tools.** In den Argumenten von Tool-Aufrufen werden die Originale wieder
  eingesetzt, damit die Arbeit des Agenten auf der Festplatte stimmt. Eine per Prompt-Injection
  eingeschleuste Anweisung könnte den Agenten dazu bringen, einen Ersatzwert an einen Befehl zu
  übergeben, der Daten über das Netzwerk sendet, etwa `curl`; das wieder eingesetzte Original würde
  den Rechner dann über diesen Befehl verlassen. Latet behält die Ersatzwerte in Web-Tools und
  claude.ai-Connectors bei, aber ein Shell-Befehl oder ein lokaler MCP-Server erhält den echten
  Wert. Lassen Sie die Berechtigungsabfragen Ihres Agenten für Netzwerkbefehle eingeschaltet.
- **Rückschlüsse aus dem Kontext.** Ersatzwerte behalten das Format des Originals, und der umgebende
  Text kann verraten, wofür ein Wert verwendet wird.
- **Oberflächen, die Latet nicht sieht**: Cloud-Sitzungen, Chat und Cowork in Claude Desktop,
  Cursor und die Ergebnisse von claude.ai-Connectors, die über die Server von Anthropic zurückkommen.

## Wie Latet sich selbst schützt

**Der Daemon und das Dashboard**

- Sie lauschen nur auf `127.0.0.1`, daher kann nichts in Ihrem Netzwerk sie erreichen.
- Anfragen, deren `Host`-Header keine lokale Adresse ist, werden abgelehnt, was DNS-Rebinding
  vereitelt.
- Anfragen, die von einer Webseite kommen (mit einem `Origin`-Header oder einem Cross-Site-Header
  `Sec-Fetch-Site`), werden auf den Proxy-Routen abgelehnt.
- Das Dashboard verlangt einen Einmal-Link zur Anmeldung, den `latet dashboard` erzeugt, danach ein
  Sitzungs-Cookie mit `HttpOnly` und `SameSite=Strict`, und jede Änderung verlangt einen Header, den
  andere Websites nicht senden können. Siehe die
  [Anleitung zum Dashboard](../dashboard/#der-datenschutz-des-dashboards-selbst).
- Das Plugin für Claude Code spricht mit dem Daemon über ein zufälliges Token, das mit `latet_brg_`
  beginnt und in `bridge.token` im Datenordner liegt (ein Token aus einer früheren Version hat kein
  Präfix und funktioniert wie bisher). Um es durch eines mit Präfix zu ersetzen, führen Sie
  `latet stop` aus, löschen Sie `bridge.token` im [Datenordner](../getting-started/uninstall/), führen
  Sie `latet start` aus (es legt ein neues an) und `latet agents apply`, das das neue Token in die
  Einstellungen Ihrer Agenten schreibt. Ohne das Token weigert sich der Daemon, irgendetwas zu
  maskieren, wieder einzusetzen oder zu prüfen.
- **Ihre Agenten erreichen den Daemon über einfaches http auf `127.0.0.1`, und das ist Absicht.**
  Dieser Verkehr erreicht nie eine Netzwerkkarte: Kein anderer Rechner, nicht einmal in Ihrem WLAN,
  kann ihn sehen. Ein Programm auf Ihrem Rechner, das ihn lesen könnte (mit Administratorrechten
  oder unter Ihrem Benutzerkonto), könnte den Tresor und Ihre Dateien direkt lesen, also würde eine Verschlüsselung es
  nicht aufhalten. Sie würde eine eigene Zertifizierungsstelle erfordern, die im Betriebssystem
  installiert ist und deren Schlüssel es jemandem, der ihn stiehlt, erlauben würde, sich auf Ihrem
  Rechner als jede beliebige Website auszugeben. Was Ihren Rechner verlässt, ist verschlüsselt: die
  Anfragen an Ihren Anbieter, so wie der Agent sie sendet, und an den lokalen Prüfer auf einem
  anderen Rechner (unten).

**Das Tutorial**

- `latet tutorial` betreibt seine Sandbox innerhalb des Befehls, auf `127.0.0.1` und einem freien
  Port, geschützt wie das Dashboard: ein Einmal-Link, dann ein eigenes Cookie, das nie die Anmeldung
  an Ihrem Dashboard ersetzt.
- Die Sandbox hat eigene Daten, Einstellungen und einen eigenen Tresor, in einem temporären Ordner,
  und keinen Ihrer Schlüssel oder Tokens. Ihre einzige Route führt zu einem simulierten Modell im
  selben Prozess, sodass keine Anfrage einen Anbieter erreicht; was nach außen reichen würde, etwa
  ein Ziel oder der Server eines lokalen Prüfers, wird dort abgelehnt. Siehe
  [Tutorial](../getting-started/tutorial/#eine-sandbox).

**Der lokale Prüfer auf einem anderen Rechner**

- Er erhält die Originaltexte, daher wird er über `https://` erreicht. Außerhalb Ihres lokalen
  Netzwerks wird nichts anderes akzeptiert.
- Einem eigenen Server mit einem selbstsignierten Zertifikat wird anhand seines Fingerabdrucks
  vertraut, den Sie einmal mit dem des Servers vergleichen (`latet llm trust` oder
  *Stimmt überein: vertrauen* im Dashboard). Ab dann wird nur dieses Zertifikat akzeptiert, geprüft,
  bevor irgendein Text gesendet wird, und dem Betriebssystem wird keine Zertifizierungsstelle
  hinzugefügt.
- In Ihrem lokalen Netzwerk wird `http://` weiterhin akzeptiert, für früher eingerichtete Server:
  Das Dashboard, `latet doctor` und das Log des Daemons warnen, dass die Texte Ihr Netzwerk
  unverschlüsselt durchqueren.

**Die Datei eines Projekts**

- Eine `latet.yaml` in einem Repository kann nur Schutz hinzufügen: ein strengeres Profil, mehr
  Begriffe und Erkenner. Was den Schutz verringern würde (Werte, die nie maskiert werden sollen,
  ausgeschaltete Regeln, Latet aus), wird ignoriert, sodass ein Repository, das Sie klonen, Ihre
  Einstellungen nicht schwächen kann. Siehe [Projekte](../concepts/projects/#die-projektdatei).
- Ihre Erkenner sind reguläre Ausdrücke, die RE2 in linearer Zeit zur Länge des Textes ausführt, und
  die Größe der Datei ist begrenzt: Eine bösartige Datei kann das Maskieren nicht zum Hängen bringen.

**Ihre Werte**

- Der Tresor verschlüsselt jedes Original auf der Festplatte mit AES-GCM. Der Schlüssel wird aus
  einem Root-Schlüssel pro Installation abgeleitet, der im Anmeldedatenspeicher Ihres
  Betriebssystems liegt (Windows-Anmeldeinformationsverwaltung, macOS-Schlüsselbund, der
  Schlüsselbund des Desktops unter Linux), oder in einer privaten Datei, `root.key`, wenn es keinen
  gibt.
- Ersatzwerte werden mit HMAC aus diesem Schlüssel der Installation abgeleitet: Ohne den Schlüssel
  kann niemand von einem Ersatzwert auf das Original zurückschließen.
- Ein Ersatzwert wird nur in der Unterhaltung wieder eingesetzt, der er gezeigt wurde, sodass eine
  andere Sitzung den Tresor nicht als Orakel benutzen kann.
- Der Verlauf des Dashboards bewahrt Anfragen so auf, wie sie Ihren Rechner verlassen haben, also
  bereits maskiert (blockierte so, wie sie ihn verlassen hätten), verschlüsselt mit demselben
  Schlüssel, standardmäßig 14 Tage lang. Setzen Sie `history: metadata` (nur Anzahlen und Zeiten)
  oder `history: off` in der [Konfiguration](../reference/configuration/), um weniger aufzubewahren.
- Eine Karte von *Neu in Anfragen*, der Eintrag eines abgelehnten Teils und eine Freigabe, die von
  einer Karte aus erteilt wurde, bewahren die Werte und Feldnamen auf, die die Karte von dem zeigt, was
  eine Anfrage enthielt (nur kleingeschriebene Wörter und Zahlen, die Form einer ID): Das sind neben
  den Worten an den Agenten die Orte, an denen Latet einen Namen oder Wert aufbewahrt, den der Client
  gewählt hat. Alle drei sind mit dem Schlüssel des Tresors versiegelt (auf einem Server mit dem
  Schlüssel der Identität, bei denen des Unternehmens mit dem Hauptschlüssel des Servers) und begrenzt.
  Eine Karte wird gelöscht, sobald über sie entschieden oder sie verworfen ist, was mit einer Karte,
  über die niemand entscheidet, 30 Tage nach ihrer Öffnung geschieht (von da an zeigt keine Liste sie,
  und ihre versiegelten Daten werden mit der nächsten Änderung der Karten gelöscht, mit denen sie
  aufbewahrt wird), der Eintrag eines abgelehnten Teils nach seinen 30 Tagen; eine Freigabe bleibt,
  solange sie gilt (höchstens 90 Tage), dann weitere 30 Tage als abgelaufen, widerrufen oder *Latet
  jetzt bekannt* aufgeführt. **Geschützte Agenten** zeigt den Wert einer Freigabe nur dort, wo Ihre
  eigenen Anfragen ihn enthielten, unter den ersten 64 Personen, deren Anfragen ihn enthielten, und
  nur, solange Ihr Verlauf nicht `off` ist. Nie in den Logs, im Verlauf oder im
  Administrationsprotokoll.

**Sicherungen**

`latet backup` schreibt [Ihre Installation](../concepts/export-import/#ihre-installation-für-einen-anderen-rechner)
in eine Datei:
- **Der Schlüssel stammt aus Ihrer Passphrase.** Er wird mit Argon2id (128 MiB Arbeitsspeicher,
  3 Durchläufe) und einem zufälligen Salt abgeleitet.
- **Der Inhalt wird in Chunks versiegelt.** Er ist ein tar-Stream, in Chunks von 1 MiB geschnitten,
  jeder mit AES-256-GCM versiegelt. Die Nonce eines Chunks besteht aus seiner Nummer und der Angabe, ob er
  der letzte ist, und der Header der Datei (ihr Format sowie die Parameter und das Salt des Schlüssels) wird mit
  jedem Chunk authentifiziert.
- **Was abgelehnt wird, bevor irgendetwas aus der Datei verwendet wird:**
  - eine andere Passphrase;
  - ein Chunk, der geändert, verschoben, entfernt oder hinzugefügt wurde;
  - eine abgeschnittene Datei oder ein geänderter Header;
  - Schlüsselparameter jenseits dessen, was Latet akzeptiert (eine Datei kann es nicht dazu bringen,
    den gesamten Arbeitsspeicher zu belegen);
  - alles darin außer den erwarteten Dateien.
- **Nichts liegt im Klartext auf der Festplatte.** Die Datenbanken werden so kopiert, wie sie sind
  (ihre Werte versiegelt), der Root-Schlüssel existiert nur innerhalb des verschlüsselten Streams,
  und die Datei wird vollständig geschrieben, nur für Sie lesbar.
- **Mit `--vault` enthält die Datei Ihre echten Werte und den Schlüssel dazu:** Bewahren Sie sie so
  auf, wie Sie die Werte aufbewahren würden.

`latet upgrade` kopiert, bevor es eine Version installiert, den Tresor, den Verlauf und die
Einstellungen nach `backups/before-<Version>-<Zeit>` im Datenordner von Latet
([Aktualisierung](../getting-started/installation/#aktualisierung)):
- **Versiegelt wie der Tresor.** Die Datenbanken werden so kopiert, wie sie sind, ihre Werte mit dem
  Schlüssel dieses Rechners versiegelt, der nicht mitkopiert wird; der Ordner ist nur für Sie
  lesbar.
- **Die Kopien folgen dem, was Sie entfernen**, solange Latet 0.9.10 oder eine spätere Version
  läuft. *Vergessen* entfernt einen Wert aus jeder Kopie, das Löschen des Verlaufs löscht auch
  ihren, und ihr Verlauf wird nicht länger aufbewahrt als Ihrer. Aus einer Kopie, die ein anderes
  Programm gerade benutzt, verschwindet das Entfernte innerhalb weniger Stunden, nachdem sie frei
  ist, solange Latet läuft, und in jedem Fall, bevor sie zurückgespielt wird. Eine Kopie, die sich
  nicht bereinigen lässt, wird gelöscht oder beiseitegelegt und nie wieder angeboten. Eine Kopie
  kann nur dann behalten, was entfernt wurde, wenn Latet sie weder bereinigen noch löschen kann,
  wenn sie nicht lesbar oder nicht erreichbar ist, wenn ein Absturz sie beim Anlegen unterbrochen
  hat (das nächste Upgrade löscht sie) oder wenn neben den Kopien nichts geschrieben werden kann
  (etwa bei voller Festplatte), während eine andere Aufgabe von Latet an ihnen arbeitet. daemon.log
  nennt die Kopien, die Latet nicht bereinigen konnte.
- **Das Dashboard sagt, wenn eine Kopie noch einen vergessenen Wert enthalten kann.** Nach einem
  *Vergessen* erscheint dann ein Hinweis auf der Seite Tresor. Ist die Kopie in Benutzung, schließen
  Sie das Programm, das sie benutzt, oder warten Sie: Latet bereinigt sie, sobald es das nächste Mal
  an den Kopien arbeitet. Kann eine Kopie den Wert behalten, löschen Sie in `backups`, im
  Datenordner von Latet, die Ordner `before-<Version>-<Zeit>`, die Sie nicht brauchen, und die,
  deren Name mit `.before-` beginnt: Jeder ist eine Kopie, die `latet upgrade` dann nicht mehr
  zurückspielen kann. Die anderen Ordner dort sind die Einstellungen Ihrer Agenten aus der Zeit vor
  Latet: Lassen Sie sie dort, denn `latet global-uninstall` und `latet disconnect` brauchen sie.
- **Höchstens drei, und die Rückkehr entscheiden Sie.** Das Zurückspielen einer Kopie wird nur in
  einem eigenen Terminal angeboten, und ein Agent kann `latet upgrade --to` auf eine ältere
  Version nicht ausführen.

**Der lokale Prüfer** (optional, [aus, bis Sie ihn einschalten](../concepts/llm-review/))

- Er läuft auf Ihrem eigenen Server: auf diesem Rechner oder auf einem anderen Rechner von Ihnen,
  sobald Sie das bestätigen (`remote: true`), außerhalb Ihres lokalen Netzwerks über https. Er liest
  den Originaltext, also betreiben Sie ihn nur auf einem Server, den Sie kontrollieren.
- Er kann zu dem, was maskiert wird, etwas hinzufügen, nie etwas wegnehmen; was er findet, wird am
  Text überprüft (ein Wert, den er erfindet, oder einer innerhalb eines Platzhalters wird verworfen).
- Eine Tool-Ausgabe mit Anweisungen an ihn kann ihn schlimmstenfalls weniger finden lassen; die
  Detektoren greifen weiterhin, und einer leeren Antwort auf einen Text, der sich an den Prüfer
  richtet, wird nicht vertraut (die Anfrage wird gestoppt).
- Der API-Schlüssel seines Servers liegt im Anmeldedatenspeicher des Betriebssystems (oder kommt aus
  einer Variable oder einer Datei), wird nur an diesen Server gesendet und nie in Logs, ins
  Dashboard oder in config.yaml geschrieben. Das Dashboard kann ihn speichern oder entfernen, nie
  anzeigen.
- Was er gefunden hat, wird versiegelt in der Datenbank des Tresors gespeichert, wie die Originale
  des Tresors.
- Bilder werden ihm nur gezeigt, wenn Sie das einschalten (`llm_review.images`): Wenn ein Agent
  darum bittet, sie einem Server auf einem anderen Rechner zu zeigen, wartet das auf Ihre Freigabe.

**Bilder** (mit der optionalen [Texterkennung](../concepts/images/))

- Bilder werden auf Ihrem Rechner gelesen; die Modelle werden einmal heruntergeladen, in einer
  festgelegten Revision, jede Datei wird gegen einen festgelegten SHA-256 geprüft, und danach laufen
  sie offline.
- Die Bilder, so wie sie gesendet wurden, werden nur mit `history: full` im Verlauf des Dashboards
  aufbewahrt, versiegelt (höchstens 10 MB pro Bild), und verschwinden mit ihrem Austausch.
- Was Sie im Live-Prüfer über ein Bild entscheiden, und ein Bild, das der lokale Prüfer
  zurückgehalten hat, werden versiegelt in der Datenbank des Tresors gespeichert, über einen
  schlüsselabhängigen Hash des Bildes.
- Ein Bild, das nicht gelesen werden kann, wird zurückgehalten, nie so gesendet, wie es war; bei
  einer Anfrage, die Latet nur prüft, wird stattdessen die Anfrage abgelehnt.

**Datenverkehr**

- Header mit Zugangsdaten (`Authorization`, API-Schlüssel, Cookies und Ähnliches) werden unverändert
  weitergeleitet, aber nie in Logs oder ins Dashboard geschrieben: Nur ihre Länge wird aufgezeichnet.
  Die eigenen Header von Latet (`x-latet-*`, von denen einer einen Ihrer Ordner nennt) werden nie an
  einen Anbieter weitergesendet.
- Der Startschlüssel, den Latet einem Agenten gibt, den es startet, in `x-latet-launch-key`, ist ein
  geheimer Wert wie das Token von Latet: geprüft, entfernt, nie protokolliert oder aufgezeichnet. Taucht er
  in der Ausgabe eines Tools oder in einer Nachricht auf, wird er maskiert; wo er sich nicht maskieren lässt, wird
  die Anfrage abgelehnt.
- Ein Header, den kein Profil nennt, wird abgelehnt: Sein Name wird nur dem Agenten genannt, und Logs
  und Verlauf behalten nur seine Art. Bei einer Anfrage, die Latet nur prüft (Claude Code, Bedrock,
  Vertex), geht ein neuer `anthropic-*`-Header oder `anthropic-beta`-Wert durch, sobald die
  abschließende Prüfung ihn gelesen hat, bei einem neuen Header sowohl seinen Namen als auch seinen Wert
  (ein geheimer Wert, ein Wert, den der Tresor kennt, oder einer, den die Prüfung in einem der beiden
  erkennt, führt zur Ablehnung der Anfrage), und ein neuer `x-claude-code-*`-Header wird entfernt.
  Kein Wort im Namen eines neuen Headers, zwischen seinen Bindestrichen, darf länger als 16 Zeichen
  sein. Der Name eines Headers kommt in Kleinbuchstaben an: Die abschließende Prüfung liest ihn in
  Kleinbuchstaben, in Großbuchstaben und mit großem Anfangsbuchstaben jedes Wortes. Ein Wert, der
  mit einer anderen Mischung aus Groß- und Kleinbuchstaben in den Namen eines Headers geschrieben
  ist, ob einer Ihrer Werte wie `ACME-Payroll-7731` oder ein geheimer Wert, dessen Form Groß- und
  Kleinbuchstaben mischt, wie ein Google-API-Schlüssel (`AIza…`), wird dort nicht gefunden:
  Abgelehnt wird der Name nur, wenn er eine der Grenzen eines neuen Headers überschreitet: ein Wort
  mit mehr als 16 Zeichen (wie es bei einem Schlüssel oder Token meist der Fall ist), mehr als 48
  Zeichen nach `anthropic-` oder ein Zeichen, das kein Kleinbuchstabe, keine Ziffer und kein
  Bindestrich ist. Bei einer Anfrage, die Latet
  umschreibt, werden sie abgelehnt, bevor etwas davon maskiert wird. Die Header, die ein Profil als entfernbar ausweist, werden
  entfernt und im Dashboard gezählt: Telemetrie und Tracing der SDKs (`x-stainless-*`,
  `traceparent`...) und die eigenen Header der Agenten, die freien Text enthalten können, etwa die
  IDs eines Subagenten von Claude Code oder die Rundenmetadaten von Codex, die Pfad und Remotes Ihres
  Repositorys enthalten ([Header, die Latet entfernt](../getting-started/upgrading-to-0-11/#header-die-latet-entfernt)). Bei einer Anfrage, die Latet nur
  prüft, sind sie die einzige Änderung: Der Body verlässt den Rechner Byte für Byte unverändert.
- Eine Ausnahme, wenn Sie Amazon Bedrock mit Ihrer AWS-Anmeldung nutzen: Claude Code sendet keine
  Zugangsdaten, und Latet signiert jede Anfrage für Amazon (SigV4) mit Ihrem AWS-Profil. Es liest
  das Profil so, wie die AWS CLI es tut, hält die Zugangsdaten nur im Arbeitsspeicher, schreibt sie
  nirgends hin und signiert nur Anfragen an Amazon Bedrock. Zugangsdaten, die nur in Ihrer Shell zu
  finden sind (aws-vault, exportierte Schlüssel), übergibt `latet claude` nur für seine eigene
  Sitzung: Latet vergisst sie, wenn diese Sitzung endet, auch wenn `latet claude` gewaltsam beendet
  wird, und wenn sie selbst ablaufen. Eine Route, die signiert, enthält einen Schlüssel, der aus dem
  eigenen Token von Latet erzeugt wird, sodass ein anderer Benutzer Ihres Rechners oder ein
  Programm, das Ihre Dateien nicht lesen kann, keine Anfragen in Ihrem Namen signieren lassen kann;
  ein Programm, das unter Ihrem Benutzerkonto läuft, kann dieses Token lesen, so wie es Ihre AWS-Dateien lesen kann.
  Der Schlüssel gelangt nie in ein Log. Siehe
  [Unternehmens-Endpunkte](../agents/company-endpoints/#amazon-bedrock).
- Ein Repository kann nicht entscheiden, wohin Ihre Anfragen gehen: Latet liest die Route eines
  Agenten aus Ihren eigenen Einstellungen, nie aus denen eines Projekts, und das Plugin für Claude
  Code stoppt die Prompts, wenn die Einstellungen eines Projekts festlegen, wohin sie gehen, oder
  einen Proxy für sie, selbst über Latet. Eine Adresse, die so geschrieben ist, dass zwei Programme
  sie unterschiedlich lesen könnten (mit einem Backslash, einem Leerzeichen, einem Benutzernamen
  darin), wird abgelehnt, nie erraten. Wenn das Plugin die Route einer Sitzung nicht prüfen kann,
  werden deren Prompts gestoppt.
- Anfragen von Claude Code oder mit dem Token eines Claude-Abonnements werden nie umgeschrieben, nur
  geprüft.
- Wenn das Maskieren fehlschlägt, wird die Anfrage abgelehnt statt gesendet: Ein Body, den Latet
  nicht dekodieren kann, ein erforderlicher Detektor, der einen Fehler meldet, oder ein Wert, den es
  nicht ersetzen kann, enden alle in einem Fehler, der sagt, dass nichts gesendet wurde. In Claude
  Code hält das Plugin Inhalte zurück, wenn der Daemon nicht erreichbar ist.
- Das TLS der ausgehenden Verbindungen wird gegen den Zertifikatsspeicher Ihres Betriebssystems
  geprüft, sodass ein Unternehmens-Proxy, dessen Root-Zertifikat dort installiert ist, weiter
  funktioniert.
- Der Rohmitschnitt von Austauschen zur Fehlersuche ist standardmäßig aus. Wenn Sie ihn
  einschalten (`latet serve --capture <folder>`), werden Header mit Zugangsdaten geschwärzt, aber
  die Mitschnitte enthalten trotzdem Inhalte der Unterhaltungen: Behalten Sie sie auf Ihrem
  Rechner. Die Logs von Latet, die Metadaten des Verlaufs und die Datensätze eines Servers über
  seine Entscheidungen enthalten feste Kategorien und Routenvorlagen, nie einen Wert, den Namen eines
  Headers oder eines Tools oder den Pfad, an den eine Anfrage ging: Inhalte enthalten der Mitschnitt
  und der vollständige Verlauf.

Der Daemon baut keine Netzwerkverbindungen auf, außer um die Anfragen Ihres Agenten an den Anbieter
(oder den Unternehmens-Endpunkt) weiterzuleiten, den Ihr Agent bereits nutzt, und, sofern Sie den lokalen Prüfer eingeschaltet
haben, um diesen auf diesem oder einem anderen Ihrer Rechner zu fragen. Wenn er
für Amazon Bedrock mit einem SSO-Profil signiert, kann die AWS CLI, die er ausführt, den
Anmeldedienst von AWS erreichen, um Ihre Anmeldung zu erneuern, so wie sie es tut, wenn Sie sie
selbst verwenden. Die Befehle greifen nur dann auf das Netzwerk zu, wenn Sie es verlangen:
`latet ner install` und `latet ocr install` laden ihre Modelle von huggingface.co herunter, und
`latet upgrade` sucht die neueste Version auf GitHub und lädt sie herunter. Es gibt keine Telemetrie
und keine Nutzungsanalyse, weder im Daemon noch im Dashboard noch auf dieser Dokumentationsseite.

**Auf einem Latet-Server** ([Latet auf einem Server](../concepts/server/))

- Die Administration antwortet nur über HTTPS und nur einem Programm: Eine Anfrage von einer Webseite
  wird abgelehnt, und ein Administrationstoken wird erst geprüft, nachdem feststeht, dass seine Adresse die
  Grenze für abgelehnte Versuche nicht überschritten hat.
- Der Server bewahrt keinen geheimen Wert auf, den er ausstellt: nur einen schlüsselabhängigen Hash
  jedes Tokens, Schlüssels und Codes. Der Schlüssel jedes Bereichs ist mit dem Hauptschlüssel des Servers
  versiegelt, der getrennt von den Sicherungen der Datenbank aufbewahrt wird.
- Jeder Administrationsaufruf wird in einem verketteten Protokoll erfasst, auch Lesezugriffe und
  Ablehnungen; `latet server log verify` prüft die Kette.
- Das Token, das die Agenten eines Rechners besitzen, öffnet die Bridge des Plugins und den Proxy des
  Bereichs, nie das Dashboard: Dafür braucht es außerdem den Rechnerschlüssel, den kein Agent erhält.
- Eine Anfrageausnahme gehört zu den eigenen Einstellungen einer Person und gilt, sobald diese Person
  sie genehmigt. Die Genehmigung einer dauerhaften schreibt einen Eintrag ins Administrationsprotokoll, nur
  mit ihrer ID und der Art ihres Geltungsbereichs, nie mit ihrer Beschreibung; `latet server status`
  listet die dauerhaften auf dieselbe Weise auf. Es liest sie aus einem Index, den PostgreSQL neben
  den versiegelten Einstellungen führt: für jede genehmigte Ausnahme ihre ID, die Art ihres
  Geltungsbereichs, ob sie dauerhaft ist, ihr Ende und ob sie in Kraft ist, nach einer Überarbeitung
  des Profils erneut auf Genehmigung wartet oder von der Edition nicht erlaubt ist; nie ihre
  Beschreibung, ihr Ziel, den Ordner eines Projekts oder das, was sie nennt.
- Bei ausgeschaltetem Verlauf werden die verwendeten Ausnahmen im Speicher gezählt und für das
  Dashboard über Valkey nach Instanz und Identität geteilt, nur IDs und Zahlen. Valkey, wie Latet es
  ausliefert, speichert nichts auf der Festplatte; ein Betreiber, der seine Persistenz einschaltet,
  schreibt diese Zählungen auf die Festplatte.
- Mit mehreren Workern unter Linux bleibt der Port die ganze Zeit für den Server belegt, auch
  solange kein Worker lauscht, und nur ein Programm, das unter dem Benutzer des Servers selbst
  läuft, kann neben den Workern auf ihm lauschen; ein solches Programm könnte seine Verbindungen
  übernehmen: Betreiben Sie den Server unter einem Benutzer, der nichts anderes ausführt
  ([Serverbetrieb](../concepts/server-operations/)).
- PostgreSQL speichert die Werte und Ersatzwerte jedes Tresors versiegelt mit dem Schlüssel der
  Identität, und neben jedem ihrer Wörter einen schlüsselabhängigen Hash und einen Fingerabdruck: einen
  64-Bit-Fingerabdruck unter einem vom Schlüssel der Identität abgeleiteten Schlüssel, den die
  Instanzen im Speicher halten, um die Werte eines Textes zu finden. Wer die Datenbank liest, erfährt
  daraus kein Wort, sieht aber, welche Zeilen einer Identität ein Wort gemeinsam haben, wie viele es
  sind und, an den Änderungszählern der Zeilen, welche Zeilen sich in welcher Reihenfolge geändert
  haben: Ein Fingerabdruck ist keine Verschlüsselung. Zwei Wörter können denselben Fingerabdruck
  haben, daher wird jeder Wert oder Ersatzwert, auf den ein Fingerabdruck zeigt, entschlüsselt und
  mit dem Text verglichen, bevor etwas maskiert oder wieder eingesetzt wird.
- Was Valkey für einen Tresor hält und überträgt, sind IDs, Arten, Zählungen und versiegelte Daten:
  kein Wert, Ersatzwert, Wort oder Fingerabdruck im Klartext und kein schlüsselabhängiger Hash des Tresors.
  Tests prüfen das an allem, was die Instanzen an Valkey senden, während sie Werte für einen
  API-Schlüssel und eine Person maskieren, wieder einsetzen und vergessen, die Fingerabdrücke eines
  Tresors neu bilden und ihre Heartbeats senden, und an den Logs. Seine Nachrichten sind
  signiert: Das zeigt, wer sie gesendet hat, hält aber nichts geheim; was geheim bleiben muss, ist
  versiegelt. Die Heartbeats der Instanzen enthalten Zahlen, boolesche Werte und die Version, nie eine
  Identität.

## Eine Sicherheitslücke melden

Bitte eröffnen Sie kein öffentliches Issue. Nutzen Sie die private Meldung von Sicherheitslücken auf
GitHub im [Repository von Latet](https://github.com/Latet-AI/latet/security).
