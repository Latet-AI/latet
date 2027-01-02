---
title: Änderungsprotokoll
description: Die wichtigen Änderungen an Latet, die neuesten zuerst.
---

Latet folgt der [semantischen Versionierung](https://semver.org). Änderungen, die noch in keiner
Version sind, stehen unter **Noch nicht veröffentlicht**; jede Version listet ihre Änderungen, die
neuesten zuerst.

Diese Seite enthält die noch nicht veröffentlichten Änderungen und die Versionen ab 0.10.2. Die
früheren Versionen, von 0.10.0 an zurück, stehen im
[englischen Änderungsprotokoll](../../changelog/#0100-2026-10-27).

## Noch nicht veröffentlicht

Was als Nächstes kommt, steht auf der [Roadmap](../roadmap/): eine klare Ablehnung durch den
Auto-Modus, MCP-Tools maskiert, bevor Claude Code sie liest, ein signiertes Installationsprogramm
für Windows, eigene Namensmodelle, weitere Agenten und die Dokumentation in weiteren Sprachen.

## 0.20.0 (2027-01-02)

Latet 0.20.0 bringt, was eine vollständige Durchsicht seines Codes ergeben hat. Text geht nicht mehr
im Klartext hinaus, wenn die Erkennung personenbezogener Daten ausfällt oder eine Zeile einen
`gitleaks:allow`-Kommentar trägt; Latet legt nie einen neuen Root-Schlüssel über einem Tresor an,
den es nicht öffnen kann, und sagt, was zu tun ist; Einstellungsdateien werden ganz oder gar nicht
geschrieben, und nach einem abgebrochenen Rückgängigmachen oder Wiederherstellen sind Ihre Dateien
wieder wie zuvor; mit `sudo` ausgeführte Befehle hinterlassen keine Dateien von root mehr in Ihrem
Home-Ordner; und ein Latet-Server gibt den Platz jedes beendeten Agenten wieder frei. Startet Latet
nicht, sagt es jetzt, warum.

- **Schlägt der Detektor für personenbezogene Daten fehl, hält Latet die Anfrage an.** Ein Fehler in
  einer seiner Suchen ließ den Text durch, als enthielte er keine personenbezogenen Daten: Jede
  E-Mail-Adresse, Telefonnummer, IBAN und Kartennummer darin ging im Klartext hinaus, und die
  abschließende Prüfung ließ sie passieren. Jetzt hält Latet die Anfrage an, wie schon, wenn ein
  anderer Detektor fehlschlug.
- **Ein Kommentar `gitleaks:allow` lässt die Schlüssel in seiner Zeile nicht mehr im Klartext
  hinaus.** Der Kommentar sagt einem Scan des Repositorys, einen absichtlich eingecheckten Schlüssel
  zu übergehen, und Latet hielt sich ebenfalls daran: Ein solcher Kommentar in einer Datei, die ein
  Agent las, oder in der Ausgabe eines Befehls genügte, um einen Schlüssel von GitHub, AWS oder
  Stripe in derselben Zeile im Klartext an den Anbieter zu senden. Jetzt maskiert Latet diese
  Schlüssel wie alle anderen.
- **Der strikte Datenmodus maskiert einen Text von mehr als 2.000.000 Zeichen Zeile für Zeile.** Die
  Ausgabe eines Werkzeugs oder ein JSON-Wert dieser Länge wird nicht nach Strukturen gelesen, und
  der strikte Datenmodus maskierte darin nichts: Ein großer Export ging mit jedem Namen, jeder
  Adresse und jedem Gehalt im Klartext hinaus. Jetzt wird jede seiner Zeilen ganz maskiert, wie
  schon bei einer Datei, die eine Regel nennt
  ([Produktionsdaten](../concepts/production-data/#die-strukturen-die-latet-liest)).
- **Ein Text, der während einer Änderung Ihrer Einstellungen geprüft oder maskiert wird, wird unter
  den neuen erneut geprüft und maskiert.** Trat eine Änderung Ihrer Einstellungen (etwa ein Begriff
  oder eine Feldregel, die Sie hinzufügen) in Kraft, während eine Anfrage geprüft wurde, galt, was
  diese Prüfung unter den alten Regeln als sauber befunden hatte, auch unter den neuen als sauber,
  und derselbe Text wurde nicht erneut geprüft: In Claude Code, wo die abschließende Prüfung jede
  Anfrage liest, bevor sie gesendet wird, konnte ein Wert, den die neuen Regeln anhalten, im
  Klartext hinausgehen. Ein Text, der in diesem Moment unter den alten Regeln maskiert wurde, konnte
  zudem unter den neuen wiederverwendet werden, mit dem, was diese maskieren, im Klartext. Was eine
  Prüfung oder eine Maskierung findet, wird jetzt unter den Regeln festgehalten, mit denen sie lief.
  Eine aus diesem Grund neu vorbereitete Anfrage wird nicht mehr abgelehnt, weil sie Elemente des
  Anbieters zurückschickt (etwa Thinking-Signaturen oder verschlüsseltes Reasoning): Die erste
  Vorbereitung behielt ihren Platz in dem Raum, den Latet für die Aufzeichnung solcher Elemente
  vorhält, während die zweite sich ebenfalls einen nahm, und war dieser Raum fast voll, wurde die
  Anfrage abgelehnt und nie gesendet.
- **OpenCode bleibt unverändert, wenn einer seiner Anbieter schon eine eigene Adresse hat.** Eine
  `baseURL` für Anthropic, OpenAI oder OpenRouter in der `opencode.json` von OpenCode, etwa die des
  Gateways Ihres Unternehmens, wurde mit der von Latet überschrieben: Die Anfragen von OpenCode
  gingen dann über Latet direkt an den Anbieter, am Gateway vorbei, mit dem Schlüssel des Gateways.
  Wie bei Codex und einer Adresse, der Latet nicht vorgeschaltet werden kann, lassen
  `latet agents apply opencode`, `latet global-install` und `latet upgrade` OpenCode jetzt
  unverändert und nennen die Adresse, und OpenCode sendet seine Anfragen weiter dorthin, nicht über
  Latet. Um es über Latet zu leiten, entfernen Sie diese `baseURL`. Auch wenn die Datei von OpenCode
  einen Fehler enthält, der Latet am Lesen hindert, etwa aus einer Bearbeitung von Hand, bleibt
  OpenCode unverändert, und dieselben Befehle sagen, die Datei zu korrigieren. Außerdem liest Latet
  die Datei von OpenCode genau so, wie OpenCode sie liest: Ein Komma vor `]` oder `}` in einem
  Textwert (`"a, ]b"`) fiel weg, und von diesem Lesen hängt ab, ob der Datei der Startschlüssel von
  `latet opencode` anvertraut werden kann. Latet in OpenCode rückgängig zu machen, entfernt keine
  `baseURL` mehr, die Sie nach dem Anwenden gesetzt haben. Hat eine frühere Version Ihre Adresse
  überschrieben, stellt `latet agents revert opencode` sie wieder her, wenn Sie die Datei von
  OpenCode seither nicht bearbeitet haben; sonst tragen Sie sie von Hand wieder ein
  ([OpenCode](../agents/opencode/)).
- **Ein Bild aus dem Verlauf öffnet sich, ohne dass etwas darin ausgeführt wird.** Mit
  `history: full` öffnete sich ein Bild, das ein Agent gesendet hatte und das als SVG gespeichert
  war, als eine Seite des Dashboards selbst: Ein Skript darin konnte die API des Dashboards mit
  Ihrer Sitzung aufrufen. Solche Bilder werden jetzt mit dem Typ ausgeliefert, den ihre Bytes
  wirklich haben (PNG, JPEG, WebP oder GIF), nie mit dem, den ihre Anfrage angab, und unter einer
  Richtlinie, die nichts darin ausführen lässt, wie schon ein Bild, das im Live-Prüfer wartet; alles
  andere wird als Datei zum Speichern angeboten.
- **Eine Anfrage an das Dashboard, die Latet nicht lesen kann, wird abgelehnt, nie als leer
  gelesen.** Eine Anfrage, deren Body kein JSON-Objekt war, abgeschnitten oder größer als 8 MB war,
  wurde als leer gelesen: Alle wartenden Texte eines Projekts freizugeben, mit abgeschnittenem Body,
  gab jeden im Live-Prüfer wartenden Text frei, aus allen Projekten, wie es eine leere Anfrage
  absichtlich tut. Eine solche Anfrage wird jetzt abgelehnt, und nichts ändert sich.
- **Ein Wert, den Latet findet, steht nie in einer Log-Zeile oder einem Traceback.** Eine Log-Zeile,
  die Meldung eines Fehlers oder ein Traceback, die einen der von Latet gefundenen oder maskierten
  Werte nannten, konnten den Wert selbst zeigen. Jetzt zeigen sie seinen Typ und seinen Ersatzwert,
  nie den Wert.
- **Eine Anfrage, die größer ist, als Latet liest, wird wegen ihrer Größe abgelehnt, auch wenn erst
  die Maskierung sie vergrößert.** Über einen WebSocket, wie ihn Codex mit Anmeldung über ChatGPT
  nutzt, wurde eine Runde, die größer war, als Latet liest (standardmäßig 32 MiB, auf einem Server
  sein `max_request_mb`), als Textframe abgelehnt, der kein JSON ist, und eine, die ihre Ersatzwerte
  vergrößerten, schloss die Verbindung. Über HTTP wie über einen WebSocket endete eine Anfrage, die
  die Masken des lokalen Prüfers oder Ihre im Live-Prüfer vergrößerten, mit einem Serverfehler oder
  schloss den WebSocket. Jetzt wird jede mit der Größe abgelehnt, die sie nicht überschreiten darf,
  ohne dass etwas gesendet wird, wie schon eine Anfrage, die über HTTP zu groß ankam.
- **Ein Doppelklick unter Unternehmensfreigaben entscheidet nicht mehr ungelesen über das nächste
  Element, mit Latet Enterprise.** Verließ eine Änderung an Einstellungen oder ein Text des
  Live-Prüfers nach der Entscheidung die Liste, rückte das nächste Element unter den Mauszeiger, und
  der zweite Klick eines Doppelklicks gab es ungelesen frei; ebenso, wenn eine Änderung oberhalb
  eines geöffneten Texts die Liste verließ und dessen *Freigeben* unter den Mauszeiger rückte. Eine
  Entscheidung unter **Unternehmensfreigaben**, über eine Änderung, einen Text oder eine Karte unter
  *Neu in Anfragen*, zählt jetzt erst, wenn die ganze Liste und der geöffnete Text 400 ms lang
  unverändert zu sehen waren, wie schon unter **Freigaben**.
- **Die Einstellungen von Latet und die Ihrer Agenten werden ganz oder gar nicht geschrieben.** Ein
  Stromausfall oder ein Bluescreen direkt nachdem Latet `config.yaml` oder `config.reviewed.json`
  geschrieben hatte, konnte die Datei leer oder voller Nullen hinterlassen: Jede ist jetzt auf der
  Festplatte, bevor sie ihren Namen erhält. Die `config.toml` von Codex, die `opencode.json` von
  OpenCode und die `settings.json` von Claude Code wurden beim Anwenden, Rückgängigmachen oder
  Trennen (`latet disconnect`) direkt überschrieben, und eine volle Festplatte oder ein Absturz
  konnte eine davon halb geschrieben hinterlassen, sodass weder der Agent noch das nächste
  Rückgängigmachen sie lesen konnte. Jetzt werden auch sie ganz geschrieben, jede mit ihren
  Berechtigungen, und ein Link auf eine davon, wie ihn Dotfile-Manager anlegen, bleibt ein Link.
  Jetzt werden auch der Root-Schlüssel in `root.key`, der Schlüssel des lokalen Prüfers und das
  Bridge-Token des Plugins von Claude Code ganz geschrieben, und nur für Sie lesbar, bevor der
  Schlüssel darin steht: Ein Absturz zwischen dem Anlegen der Datei und dem Schreiben hinterließ ein
  leeres Bridge-Token, das die Bridge des Plugins dauerhaft abschaltete, und der Schlüssel lag in
  einer Datei mit den Berechtigungen jeder neuen Datei, bis Latet sie einen Moment später privat
  machte, oder dauerhaft, wo das Dateisystem das nicht zulässt. Ein leeres Bridge-Token wird jetzt
  neu angelegt.
- **Latets, die im selben Moment zum ersten Mal starten, verwenden dieselben Schlüssel.** Der Daemon
  bei der Anmeldung, der Wrapper eines Agenten und ein Plugin können gleichzeitig starten, und jeder
  legte ein eigenes Bridge-Token und einen eigenen Root-Schlüssel an (in `root.key` oder im
  Schlüsselbund des Systems). Der Daemon konnte dann `latet stop` und das Plugin von Claude Code
  abweisen, bis Sie ihn neu starteten, oder den Tresor mit einem Schlüssel versiegeln, den er beim
  nächsten Start nicht mehr fand. Jetzt verwenden alle die des ersten, auch auf einem
  Netzlaufwerk, das keine Sperren zulässt. `latet server init` macht es mit der Datei des
  Hauptschlüssels genauso.
- **Ein abgebrochenes Anwenden lässt sich rückgängig machen.** `latet agents apply` hielt erst nach
  dem Schreiben einer Datei fest, wie sie rückgängig zu machen ist: Brach es an einer Datei ab, die
  es nicht schreiben konnte, oder an einer vollen Festplatte, blieb kein Eintrag, und die Adresse
  von Latet konnte für immer in den Einstellungen eines Agenten stehen bleiben (etwa in der
  `config.toml` von Codex), vom nächsten Anwenden als Ihre eigene gelesen. Jetzt wird das
  Rückgängigmachen jeder Datei festgehalten, bevor sie geschrieben wird, und das von Claude Code,
  bevor sein Plugin installiert wird; `latet agents apply` nennt dann die Datei, die es nicht
  schreiben konnte, in einem Satz statt mit einem Traceback, und sagt, dass `latet agents revert`
  rückgängig macht, was es geändert hat.
- **Das Zurücksetzen eines Agenten sagt, was es nicht zurücksetzen konnte, und macht mit dem Rest
  weiter.** `latet agents revert` und `latet global-uninstall` hielten bei der ersten
  Einstellungsdatei an, die sie nicht lesen konnten, und meldeten `not applied` für einen Agenten,
  dessen Einstellungen noch zu Latet führten, ohne dass Latet das verzeichnet hatte. Jetzt setzen sie
  alle anderen Agenten zurück, nennen die Datei, sagen, wie es zu Ende geht, und enden mit 1, und auch
  `latet disconnect` nennt den Grund. Und ein Agent, den ein Upgrade nicht erneut einrichten kann,
  läuft weiter über Latet: Manche sendeten danach direkt an ihren Anbieter.
- **`latet upgrade` wartet, bis der Daemon beendet ist, bevor es installiert.** Es machte weiter,
  sobald der Port des Daemons geschlossen war, während der Daemon noch seinen Tresor und seinen
  Verlauf schloss: Unter Windows konnte das Ersetzen der Dateien eines noch laufenden Latet die
  Installation halb entfernt zurücklassen. Jetzt wartet es, bis der Prozess des Daemons beendet ist,
  wie es `latet restore` schon tat, und kopiert erst dann Ihren Tresor, Ihren Verlauf und Ihre
  Einstellungen; endet er nicht, kopiert es nichts, installiert nichts und sagt, es erneut zu
  versuchen. Ein Update, das abbricht, nachdem es den Daemon angehalten hat, mit Strg+C oder wegen
  eines Fehlers beim Kopieren, startet den Daemon wieder und sagt es, wenn er nicht wieder startet:
  Der Daemon konnte angehalten bleiben, ohne dass etwas gemeldet wurde, und die Anfragen der Agenten
  schlugen fehl, bis Sie `latet start` ausführten.
- **Ein beschäftigtes Latet gilt nicht mehr als anderes Programm und nicht mehr als beendet.**
  Antwortete Latet einige Sekunden lang nicht, verlegte `latet global-install` Ihre Agenten auf einen
  zweiten Port, auf dem ein zweites Latet mit denselben Daten startete, und `latet upgrade` und `latet
  restore` ersetzten Dateien, die es geöffnet hatte. Jetzt sagt jeder dieser Befehle, was im Weg
  steht, und ändert nichts; und zwei gleichzeitig gestartete Latets verlieren das laufende nicht mehr
  aus dem Blick.
- **Latet legt keinen neuen Root-Schlüssel mehr über einem Tresor an, den es nicht öffnen kann.**
  Antwortete der Schlüsselbund des Systems beim Start nicht (ein gesperrter Schlüsselbund oder eine
  Sitzung ohne einen) oder hatte er den Schlüssel verloren (etwa weil er zurückgesetzt wurde), legte
  Latet über dem vorhandenen Tresor einen neuen Root-Schlüssel an, sodass Tresor und Verlauf auf
  zwei Schlüssel verteilt waren; und ein beschädigt aufbewahrter Root-Schlüssel (in
  `LATET_ROOT_KEY`, in der Datei, die `LATET_ROOT_KEY_FILE` nennt, im Schlüsselbund oder in
  `root.key`) wurde so verwendet, wie er war, oder hielt den Start an, ohne zu sagen, wo er
  aufbewahrt wird, und eine leere `root.key` ergab einen leeren Schlüssel. Jetzt startet der Daemon
  nicht und sagt, wo der Schlüssel aufbewahrt wird und dass er keine 32 Byte in Base64 enthält, oder
  dass der Schlüsselbund nicht geantwortet hat oder keinen Schlüssel zeigt, und was dann zu tun ist.
- **Was `latet restore` mit `LATET_KEYRING=off` wiederherstellt, lässt sich öffnen, sobald der
  Schlüsselbund wieder verwendet wird.** Genau das empfiehlt der Befehl dort, wo er den Schlüsselbund
  des Systems nicht erreicht (etwa über SSH). Lag im Schlüsselbund noch ein älterer Root-Schlüssel,
  las das nächste Latet, das ihn erreichte, diesen, und die wiederhergestellten Werte ließen sich
  nicht öffnen. Jetzt wird der in `root.key` wiederhergestellte Schlüssel gelesen.
- **Ein Datenordner hat einen einzigen Root-Schlüssel, wie auch immer Latet gestartet wird.**
  Erreichte ein Start den Schlüsselbund des Systems und ein anderer nicht (Ihr Desktop und eine
  SSH-Sitzung, `LATET_KEYRING=off` in nur einer Shell oder ein Schlüsselbund, der nichts aufbewahrt,
  für ein anderes Programm in `PYTHON_KEYRING_BACKEND` eingestellt), konnte jeder einen eigenen
  Root-Schlüssel anlegen, und was mit dem einen versiegelt war, ließ sich mit dem anderen nicht
  öffnen. Der erste Start hält jetzt im Datenordner in `root.key.first` fest, wo der Schlüssel
  aufbewahrt wird. Ein Latet, das ihn dort nicht lesen kann, legt keinen weiteren mehr an: Es
  startet nicht und sagt, was zu tun ist. `latet backup --vault` sichert dann nichts, während es
  zuvor den Tresor mit einem Schlüssel sicherte, der ihn nicht öffnete.
- **`latet restore --abort` stellt die Dateien dieses Rechners so wieder her, wie sie waren.** Auf
  einem Rechner ohne `config.yaml`, etwa nach einer Neuinstallation, blieben nach dem
  Rückgängigmachen die Einstellungen der Sicherung in Kraft, ohne dass etwas darauf hinwies: Stand
  darin das Profil `secrets`, erreichten personenbezogene Daten den Anbieter. Und brach eine
  Wiederherstellung ab, während sie den Tresor dieses Rechners beiseitelegte, oder brach ihr
  Rückgängigmachen ab, konnte das Rückgängigmachen `latet.db-wal` löschen, die Datei, in der SQLite
  aufbewahrt, was es gerade geschrieben hat, und mit ihr die zuletzt gefundenen Werte. Die
  Einstellungen, der Tresor, der Verlauf und `root.key` kommen jetzt so zurück, wie sie waren.
- **Ein vergessener Wert kommt nicht mehr aus einer Kopie zurück, die gerade verwendet wird.** Traf
  *Vergessen* auf eine Kopie von `latet upgrade`, die ein anderes Programm hielt, und konnte es
  neben den Kopien nicht festhalten, was später mit ihr zu tun ist (etwa bei voller Festplatte),
  behielt die Kopie den Wert, und sie mit `latet upgrade --to` zurückzuspielen brachte den Wert
  zurück; das Log konnte sogar melden, es werde beim nächsten Mal erledigt. Eine solche Kopie wird
  jetzt gelöscht, oder beiseitegelegt und nie wieder angeboten, wo sie sich nicht löschen lässt, und
  das Log sagt, warum ([Sicherheit und
  Bedrohungsmodell](../security/#wie-latet-sich-selbst-schützt)).
- **Ein unerwarteter Fehler des lokalen Prüfers zählt wie ein Server, der nicht antwortet.** Ein
  Fehler, den keine Prüfung vorsieht (ein Server, dessen Modellliste kein JSON-Objekt ist, oder ein
  Fehler in Latet), beendete die Anfrage mit einem Serverfehler; im Hintergrund (`background`) blieb
  der Text ohne Antwort, und der Prüfer hielt an, bis der nächste Text kam, und ein lokaler Server,
  dessen Zahl der Slots keine Zahl ist, hielt den Prüfer im Hintergrund beim ersten Text an, sodass
  alle folgenden ungeprüft blieben. Eine solche Prüfung schlägt jetzt fehl wie eine, deren Server
  nicht antwortet: Die Anfrage folgt `on_failure`, der Prüfer im Hintergrund macht mit dem nächsten
  Text weiter, und eine Zahl der Slots, die er nicht lesen kann, zählt als eins.
- **`latet stop` beendet nie ein anderes Programm als den Daemon von Latet.** Lehnte das, was auf
  dem Port von Latet antwortete, das Token dieses Datenordners ab (das Latet eines anderen Ordners
  oder ein anderes Programm), während `daemon.pid` noch die Nummer eines alten Prozesses enthielt,
  beendete `latet stop` gewaltsam das Programm, das jetzt diese Nummer hatte; und ein
  fehlgeschlagenes Anhalten löschte `daemon.pid`, das das nächste brauchte. Jetzt beendet es den
  Prozess des Daemons nur, wenn dieser Daemon dem Anhalten zugestimmt hat und nicht rechtzeitig
  beendet ist, behält `daemon.pid`, solange auf dem Port etwas antwortet, und sagt wie
  `latet connect`, dass das, was dort antwortet, das Token dieses Ordners abgelehnt hat und nichts
  angehalten wurde, statt zu melden, Latet laufe noch, und `latet stop` anzubieten. Ein anderes
  Programm auf dem Port von Latet gilt nicht mehr als Latet.
- **Das Latet eines anderen Kontos gilt nicht mehr als Ihres.** Auf einem Computer mit mehreren
  Konten meldeten `latet start` und `latet status` ein laufendes Latet auch dann, wenn das Latet auf
  dem Port einer anderen Person gehörte, und `latet reload`, `latet stop` und andere Befehle gaben ihm
  Ihr Token. Jetzt melden sie, dass der Port `in use by another account's Latet` ist, und geben Ihr
  Token keinem Programm eines anderen Kontos, `latet global-install` verlegt Ihres auf einen freien
  Port, und `latet stop` meldet `Latet stopped.` nur, wenn ein Latet beendet wurde
  ([Fehlerbehebung](../troubleshooting/#port-5283-ist-bereits-belegt)).
- **Mit eingeschaltetem lokalem Prüfer hält *Vergessen* nicht mehr die Antworten aller Agenten
  auf.** Der lokale Prüfer las und schrieb die Antworten, die er sich merkt und die im Tresor
  liegen, in der Hauptschleife des Daemons: Solange *Vergessen* den Tresor hielt, manchmal
  sekundenlang, wartete jede Antwort, die der Daemon gerade streamte. Jetzt geschieht das in einem
  eigenen Thread; auf einem Server halten seine Schreibvorgänge in PostgreSQL die Anfragen aller auf
  der Instanz nicht mehr auf.
- **Ein Agent, dessen Einstellungsdatei einen Fehler enthält, wird als solcher angezeigt.** Enthielt
  die Einstellungsdatei von Claude Code oder OpenCode einen Fehler (ein Komma am Ende oder ein `env`
  oder einen Anbieter, der kein Objekt ist), brach `latet agents status` mit einem Traceback ab,
  **Geschützte Agenten** konnte die Agenten nicht anzeigen, und `latet doctor` meldete jeden Agenten
  als fehlerhaft. Ein solcher Agent steht jetzt im Dashboard als *Einstellungen unlesbar*, mit dem
  Hinweis, die Datei zu korrigieren, und ohne `latet agents apply`, das sie ebenfalls nicht lesen
  könnte; `latet agents status` zeigt ihn als unlesbar, und `latet doctor` sagt, seine
  Einstellungsdatei zu korrigieren.
- **Ein Fehler in einer Einstellungsdatei wird in einem Satz gemeldet, ohne die Datei zu zitieren.**
  Waren `config.yaml`, eine Regeldatei oder ein Wert für `latet config set`, `latet config add` oder
  `latet server config` kein gültiges YAML, endeten einige Befehle mit einem Traceback, mit dem bloßen
  Namen eines Fehlers oder mit den Worten des YAML-Lesers, die die Zeile zitieren und ein Geheimnis
  darin zeigen können. Jetzt sagt jeder Befehl, was nicht stimmt und in welcher Zeile, und nichts von
  dem, was dort steht.
- **Ein WebSocket, der scheitert, bevor sein Anbieter antwortet, steht im Log des Daemons.** Er
  wurde geschlossen, als sei der Anbieter nicht erreichbar, ohne eine Zeile, die sagte, warum,
  sodass ein Fehler in Latet wie ein Ausfall des Anbieters aussah. Das Log nennt den Fehler jetzt
  nach seinem Typ, wie bei einer HTTP-Anfrage.
- **Auf einem Server kann eine Person nicht mehr alle Starteinträge belegen.** Jeder Agent, den eine
  Person über Latet gestartet hatte (etwa `latet claude`), behielt nach seinem Ende seinen Eintrag,
  wenn sein Beenden nicht bestätigt war, und eine einzige Person konnte die 4.096 Einträge des
  Servers füllen: Die Starts aller anderen wurden dann abgelehnt. Jetzt behält jede Person höchstens
  256.
- **Auf einem Server hält ein geöffnetes Dashboard die Anfragen aller nicht mehr auf.** Die Zahl der
  geöffneten Dashboards, die der Live-Prüfer liest, und die wartenden Änderungen an Einstellungen
  wurden in der Schleife, die die Anfragen aller Personen bedient, aus Valkey oder PostgreSQL
  gelesen, und diese Anfragen warteten jeden Hin- und Rückweg ab; jetzt werden sie in einem eigenen
  Thread gelesen.
- **Das Log eines Servers sagt, wenn seine Datenbank oder Valkey bei einem Start versagen.** Ein
  Fehler der Datenbank oder von Valkey bei der Arbeit eines Starts oder mit dem, was eine Anfrage in
  Valkey ablegt, den Latet nicht vorsah, wurde als nicht verfügbar oder nicht vorhanden behandelt,
  ohne etwas im Log, dem ein Betreiber hätte folgen können. Jetzt nennt das Log jeden nach dem Typ
  des Fehlers, höchstens einmal pro Minute für jeden. Eine Zeile zu den Schreibvorgängen der Texte
  des Modells, die Valkey nicht rechtzeitig angenommen hat, zählt jetzt jeden der gemeinsam
  verworfenen Schreibvorgänge, wo sie sie als einen zählte und den Rest eine Minute später oder nie
  meldete.
- **Das Log eines Servers sagt, was folgte, wenn ein Schritt seiner Arbeit nicht fertig wurde.**
  Wenn PostgreSQL oder Valkey nicht antwortete, endete die Zeile immer mit "the request was refused"
  (die Anfrage wurde abgewiesen), auch wo keine Anfrage abgewiesen wurde: Ein Computer, der sein
  Token zurückgab, bekam zum Beispiel seine Antwort, und das Beenden der Sitzungen der Person wurde
  erneut versucht, sofort und dann alle zehn Sekunden. Die Zeile sagt jetzt nur noch dort, dass eine
  Anfrage abgewiesen wurde, wo es so war.
- **Ein beim Start von Latet neu gezogener Ersatzwert folgt den Regeln eines neuen.** Für einen
  Wert, der so aufbewahrt wird, wie er in Escapes geschrieben ist (`Mario%20Rossi`, `Niccol&#242;`),
  und dessen Ersatzwert ihn enthielt, entstand der an seiner Stelle gezogene Ersatzwert aus den
  Escapes, wie sie geschrieben sind, nicht aus dem, wofür sie stehen: Er war nicht in den Escapes
  des Werts geschrieben, konnte den Wert, wie er sich liest, noch enthalten, und die Domain einer
  Adresse konnte einen anderen Ersatzwert bekommen als den, den sie anderswo hat. Jetzt wird er wie
  der Ersatzwert eines neuen Werts gezogen und geprüft.
- **Eine Anfrage macht ein zwischendurch ausgeführtes *Vergessen* nicht mehr rückgängig, und
  umgekehrt.** Änderten *Vergessen* und eine Anfrage derselben Unterhaltung gleichzeitig die Werte,
  von denen Latet sich merkt, dass Sie sie dort im Klartext geschrieben haben, und die es von da an
  im Klartext lässt, konnte auf einem Computer oder einem Server die eine Änderung die andere
  zunichtemachen: Ein vergessener Wert konnte in der Liste bleiben, oder die Werte, die die Anfrage
  hinzufügte, konnten verloren gehen. Jetzt bleiben beide Änderungen erhalten.
- **Der Start bei der Anmeldung funktioniert aus einem Ordner, dessen Pfad ein Leerzeichen, `&`,
  `<`, `%` oder `$` enthält.** Unter macOS und Linux bekam ein Latet, das unter einem solchen Pfad
  installiert war (etwa ein persönlicher Ordner mit einem Leerzeichen im Namen), einen
  Autostart-Eintrag, den das System nicht lesen konnte oder der einen zerstückelten Pfad ausführte,
  während `latet service install` meldete, er sei installiert: Der Daemon startete bei der Anmeldung
  nicht. Führen Sie `latet service install` erneut aus.
- **Unter macOS sagt `latet service install`, wenn launchd den Autostart-Eintrag von Latet nicht
  geladen hat.** `latet service install` und `latet global-install` übergaben den Eintrag an
  launchd, das unter macOS Programme bei der Anmeldung startet, und beachteten dessen Antwort nicht:
  `latet service install` meldete ihn als installiert, auch wenn launchd ihn abgelehnt hatte. Jetzt
  fragen beide bei launchd nach, ob der Eintrag geladen ist. Ist er es nicht und ist eine
  Desktop-Sitzung von Ihnen offen, endet `latet service install` mit dem Exit-Code 1 und dem Grund,
  den launchd nennt, und `latet global-install` nennt den Grund und macht mit dem Rest weiter. Ist
  keine Desktop-Sitzung von Ihnen offen, etwa über SSH, sagen beide, dass Latet bei Ihrer nächsten
  Anmeldung startet. Als root (mit `sudo`) brechen beide ab, bevor sie etwas schreiben, wie der
  nächste Punkt erklärt.
- **Latets Befehle laufen nicht mehr mit `sudo` in Ihrem persönlichen Ordner.** Unter macOS, und
  unter Linux mit `sudo -E`, behält `sudo` Ihren persönlichen Ordner bei: Was `latet config set`,
  `latet service install` oder ein anderer Befehl dort schrieb, gehörte root, und Ihr eigenes Latet
  konnte es nicht mehr ändern oder startete gar nicht erst. Jeder Befehl bricht jetzt ab, bevor er
  etwas tut, endet mit dem Exit-Code 2 und bittet Sie, ihn unter Ihrem eigenen Konto auszuführen,
  ohne `sudo`; `latet claude` und die anderen Wrapper starten keinen Agenten. Nur `latet server`,
  `latet stop`, `latet env`, `latet version` und, bei einem Latet, das root für den ganzen Computer
  installiert hat, `latet upgrade` laufen weiterhin. `latet server` verlangt `sudo -H`, wenn es die
  Verbindung oder ein Zertifikat aus Ihrem persönlichen Ordner bräuchte, und `latet upgrade` sagt
  zuerst, dass es keine Kopie Ihres Tresors anlegt, und stoppt Ihren Daemon. Hat ein früheres `sudo`
  eine Datei oder einen Ordner von root hinterlassen, nennt der Befehl ohne `sudo`, der darauf
  stößt, den Pfad und den Befehl `sudo chown`, mit dem er wieder Ihnen gehört.
- **Ein Daemon, den ein früheres `sudo` gestartet hat, macht Ihrem eigenen Platz.** Sobald sein
  Ordner wieder Ihnen gehört, stoppen `latet start`, `latet claude` und die anderen Wrapper sowie
  `latet dashboard` den Daemon von root, starten Ihren an seiner Stelle und sagen es Ihnen. In der
  Zwischenzeit schlagen die Anfragen Ihrer Agenten an der Adresse von Latet fehl und gehen nirgendwo
  anders hin. Könnte Ihr eigener nicht starten, schützt der von root Ihre Agenten weiter, und der
  Befehl sagt, was zu tun ist. Läuft der von root neben Ihrem weiter, etwa weil Sie den Port
  inzwischen geändert haben, oder belegt er den Port und antwortet nicht, nennt der Befehl das
  `sudo kill`, das ihn beendet; kann Latet nicht erkennen, ob der von root den Port belegt, nennt
  der Befehl den Aufruf, der es Ihnen zeigt. `latet status` zeigt an, wenn der Daemon root gehört.
- **Ein fehlgeschlagenes `latet env` lässt die Agenten einer Shell nicht mehr ohne Latet.** Konnte
  es `config.yaml` oder die Verbindung dieses Computers zu einem Server nicht lesen, gab es keine
  Variable aus, und die Agenten aus einer Shell, deren Profil es ausführt, gingen direkt zu ihrem
  Anbieter. Es schlägt weiterhin fehl und nennt den Grund, gibt jetzt aber die Adressen dieses
  Computers aus, sodass diese Agenten Latet erreichen oder niemanden.
- **`latet global-uninstall` nennt einen Agenten, der noch über Latet läuft.** Hatte Latet keinen
  Eintrag darüber, dass es die Einstellungen eines Agenten geändert hat, weil Sie sie von Hand
  zusammengeführt haben oder sie mit einem anderen Datenordner geschrieben wurden, meldete es "not
  applied" und endete, als wäre alles erledigt. Jetzt nennt es die Datei, die noch zu Latet führt,
  lässt sie unverändert und endet mit dem Exit-Code 1.
- **Ein Eintrag im Verlauf, für den die Festplatte keinen Platz hat, meldet eine volle Festplatte.**
  Bei voller Festplatte schlug das Schreiben eines Austauschs in den Verlauf mit dem Fehler "no
  transaction is active" fehl, der die Ursache verbarg.
- **Eine Anfrage steht im Verlauf, auch wenn Latet sich nicht darauf vorbereiten kann, ihre Antwort
  zu lesen.** Hielt ein unerwarteter Fehler Latet an, während es sich darauf vorbereitete, eine
  Antwort zu lesen (etwa um Ihre Werte anstelle ihrer Ersatzwerte wieder einzusetzen), hatte die
  Anfrage den Anbieter zwar erreicht, fehlte aber im Verlauf, und die Antwort des Anbieters blieb
  offen, bis Latet das nächste Mal seinen Speicher freigab. Jetzt wird die Antwort sofort
  geschlossen, und die Anfrage steht im Verlauf mit dem Status des Anbieters, der Markierung
  *Fehler* und ohne Antwort, da keine bei Ihrem Agenten ankam.
- **`NaN`, `Infinity` und `-Infinity` in einer Anfrage an Latets eigene API werden abgelehnt.** Sie
  sind kein JSON, doch die API des Dashboards, die Aufrufe der Plugins der Agenten, die API für
  Anwendungen, das Tutorial und die Verwaltung eines Servers lasen sie als Zahlen, und eine Grenze,
  die mit einer davon verglichen wird, begrenzt nichts. Jeder dieser Aufrufe antwortet jetzt mit
  400, auch bei einer Zahl, die zu groß ist, um sie darzustellen, etwa `1e999`, wie es die Aufrufe
  von Latet Enterprise schon taten. Was ein Agent an sein Modell sendet, wird wie bisher gelesen.
- **Ein Hinweis auf einen Begriff, der sich nicht maskieren lässt, wiederholt den Begriff nie.**
  Enthielt die `latet.yaml` eines Projekts oder seine Einstellungen einen Begriff ohne Buchstaben
  und Ziffern, zitierte ihn der Hinweis auf der Seite des Projekts, und ein Begriff ist ein Wert von
  Ihnen. Jetzt nennt er den Eintrag („entry 2 left out“), wie es die Hinweise auf zu lange Begriffe
  und auf Muster schon taten. Ein Import sagt es mit denselben Worten. Ein Fehler im YAML einer
  `latet.yaml` oder einer importierten Datei wird jetzt mit Zeile und Spalte genannt, nie mit seinem
  Text: Ein Begriff ohne Anführungszeichen, der mit `!` beginnt, wurde ganz zitiert.
- **Verhindert ein interner Fehler, dass ein Startschlüssel geöffnet wird, sagt es das Terminal.**
  Der Agent startete ohne den Schlüssel, und das Terminal meldete, Latet habe nicht rechtzeitig
  geantwortet, was nicht die Ursache war. Eine Zeile nennt jetzt den Typ des Fehlers, nie seinen
  Wortlaut, der einen Ordner oder ein Token enthalten könnte, und der Satz danach gibt keine Ursache
  mehr an, die er nicht kennt. Auch ein Schritt des Tutorials, der nicht ausgeführt werden konnte,
  zeigt jetzt den Typ des Fehlers statt seines Wortlauts.
- **Wonach Sie im Tresor suchen, bleibt aus der Adresse der Seite heraus.** Das Dashboard schrieb
  die Suche, oft einen echten Wert, in die Adresse, und der Browser behielt sie in seinem Verlauf.
  Die Adresse enthält jetzt nur noch den Typ, die Klasse und die Seite. Ein früher gespeicherter
  Link mit einer Suche öffnet den Tresor ohne sie und entfernt sie aus der Adresse, doch beim Öffnen
  hält Ihr Browser ihn noch einmal in seinem Verlauf fest; Einträge, die schon dort stehen, bleiben,
  bis Sie sie löschen. Wenn Sie die Seite neu laden oder in einem neuen Tab öffnen, beginnt sie ohne
  die Suche.
- **Wonach Sie im Tresor suchen, steht auch in keiner Adresse mehr, die das Dashboard abfragt.** Die
  Seite schickte die Suche in der Adresse ihrer Anfrage an Latet. Die Adresse einer Anfrage ist das,
  was ein Proxy in sein Zugriffslog schreibt: Der Proxy eines Unternehmens vor einem Latet-Server
  konnte so die echten Werte behalten, nach denen gesucht wurde. Das Dashboard schickt die Suche
  jetzt im Inhalt der Anfrage. Einträge, die schon in einem solchen Log stehen, bleiben, bis Sie sie
  löschen; laden Sie ein Dashboard neu, das während des Upgrades offen geblieben ist.
- **Auf einem Server gibt ein auf halbem Weg stehen gebliebener Start seinen Platz zurück.** Ging
  die Antwort von Valkey verloren, während Latet den Start eines Agenten öffnete oder erneuerte,
  oder hielt die Instanz mittendrin an, behielt der Start seinen Platz für immer: einen der 64 der
  Person und einen der 1.024 des Servers. Nur die Instanz, die den Schritt begonnen hatte, konnte
  ihn freigeben, und eine angehaltene tat das nie. Jetzt beendet eine beliebige Instanz einen
  solchen Start etwa sechs Minuten später und gibt seinen Platz frei. Eine Antwort, die erst danach
  eintrifft, ändert nichts: Ein beendeter Start kommt nie zurück.
- **Auf einem Server wird ein beendeter Start nach einem Tag vergessen, wie auf einem Rechner.**
  Wurde das Ende eines Agenten nie bestätigt (etwa weil sein Terminal geschlossen wurde), hinterließ
  sein Start für immer einen Eintrag auf dem Server, einen der 4.096, die er fasst (256 pro Person,
  ab dieser Version). Jetzt entfernt eine beliebige Instanz den Eintrag einen Tag nach dem Ende des
  Starts oder sobald das Ende des Agenten bestätigt ist. Beim nächsten Mal öffnet der Agent einen
  eigenen Start mit einem neuen Schlüssel
  ([Startschlüssel](../concepts/projects/#startschlüssel)).
- **Auf einem Server hinterlässt ein Agent, der von selbst endet, keinen Eintrag mehr.** Der Befehl,
  der den Agenten gestartet hat, meldet dessen Ende, während der Server den Start noch schließt, und
  der Server nahm die Meldung nicht an. So hinterließ jedes gewöhnliche Ende dort für immer einen
  Eintrag. Jetzt wartet der Server höchstens zwei Sekunden, bis der Start geschlossen ist, und
  entfernt dann seinen Eintrag.
- **Auf einem Server wird ein Startschlüssel, den Latet nicht kennt, abgelehnt.** Eine Anfrage mit
  einem Startschlüssel, den der Server nicht kannte (von einem anderen Server oder von einem Start,
  den er vergessen hatte), wurde als nur behauptet entschieden: Nannte sie keinen Ordner, ging sie
  ohne die eigenen Begriffe ihres Projekts hinaus, sogar aus einem Projekt, in dem Latet
  ausgeschaltet ist. Ein Server bewahrt seine offenen Starts in der Datenbank auf; ein Schlüssel,
  den er nicht kennt, gehört also zu keinem von ihnen. Jetzt wird die Anfrage abgelehnt, wie kurz
  nach dem Ende des Starts, und dem Agenten wird gesagt, dass er geschlossen und in einem neuen
  Terminal neu gestartet werden muss. Eine Anfrage ohne Startschlüssel und Latet auf dem eigenen
  Rechner verhalten sich wie bisher ([Startschlüssel](../concepts/projects/#startschlüssel)).
- **Ein Agent, der sich nicht einrichten lässt, hält `latet global-install` nicht mehr auf.** Der
  Befehl endete mit einem Traceback: die Einstellungen schon gespeichert, die anderen Agenten nicht
  eingerichtet, der Daemon nicht gestartet. Jetzt macht er weiter, führt die übrigen Schritte zu
  Ende, nennt am Schluss jeden gescheiterten Agenten mit dem Grund und dem Befehl für einen neuen
  Versuch und endet mit dem Exit-Code 1. Er sagt auch, dass ein solcher Agent ohne Latet zu seinem
  Anbieter gehen kann, bis er eingerichtet ist. Eine `settings.json` von Claude Code, die kein
  gültiges JSON ist, wird genannt, und für diesen Agenten ändert sich nichts. `latet agents apply`
  macht ebenso weiter.
- **`latet global-install` verlegt den Port nicht mehr wegen eines Daemons von root.** Hielt ein von
  einem früheren `sudo` gestartetes Latet den Port und antwortete einen Moment lang nicht, galt es
  als anderes Programm, und Ihre Agenten wurden auf einen anderen Port umgestellt. Der Befehl hält
  jetzt an, ohne etwas zu ändern, und nennt den Befehl, der diesen Daemon beendet.
- **Was an Latets Stelle auf seinem Port antwortet, bringt keinen Befehl mehr zum Absturz.** Lauschte
  dort ein anderes Programm und sendete etwas, das Latet nicht sendet, endeten einige Befehle mit
  einem Traceback oder lasen die Antwort, solange sie dauerte. Jede Antwort wird jetzt nur bis zu
  einer Grenze gelesen, und eine, die nicht von Latet ist, gilt als keine Antwort.
- **Wenn Latet nicht startet, sagt es, warum.** `latet start`, `latet claude` und die anderen
  Befehle, die es starten, meldeten nur, dass es beim Start beendet wurde, und `latet doctor` riet zu
  `latet start`. Jetzt nennen sie den Grund, den Latet selbst angegeben hat, etwa einen
  Root-Schlüssel, der sich nicht lesen lässt, und was zu tun ist; `latet doctor` sagt auch, wann das
  war.
- **`latet doctor` beschreibt, was Latet jetzt tut.** Was unter „Stops in 0.11“ stand, hat eigene
  Titel: Projekte, in denen Latet aus ist, Aufrufe, die Latet nicht unterstützt, Agenten ohne
  Startschlüssel. Gezählt werden jetzt, nach Ziel, die Anfragen in Ihrem Verlauf, die wegen eines
  nicht unterstützten Aufrufs abgelehnt wurden: Bisher suchte der Befehl nach Pfaden, die der Verlauf
  nicht aufbewahrt, und fand deshalb keine. Ein Bild, das niemand liest, wird nur einmal gemeldet,
  unter *Text in images*. Der Daemon sucht beim ersten Start nicht mehr danach.
- **Ein Dienst, der noch `latet serve --passthrough` ausführt, startet wieder.** Seit 0.11 endete er
  sofort mit einer Meldung. Jetzt startet er wie ohne die Option, jede Anfrage wird maskiert, und er
  sagt, dass die Option nichts bewirkt: Entfernen Sie sie.
- **Unter macOS wird der Ordner des Administrationstokens eines Servers, und der eines mit `--out`
  geschriebenen Schlüssels, wie jeder andere private Ordner geprüft.** Ein Ordner von Ihnen muss für
  andere Benutzer geschlossen sein (`chmod 700`), und kein Eintrag seiner Zugriffsliste darf ein
  anderes Konto einlassen. Ein Ordner von root, den nur root beschreiben kann, wird weiterhin
  akzeptiert.
- **Ein *Vergessen* geht dem vor, was der lokale Prüfer gerade liest.** Latet bewahrt auf, was der
  lokale Prüfer geantwortet hat, um denselben Text nicht zweimal zu lesen, und lernt, was er im
  Hintergrund findet. Eine Antwort, die genau dann eintraf, als Sie einen darin enthaltenen Wert
  vergessen ließen, konnte den Wert in den Tresor zurückbringen. Jetzt bleibt der Wert draußen. Auf
  einem Server kann eine solche Antwort noch aufbewahrt werden, wenn ihr Text in diesem Moment an
  anderer Stelle gelesen wird, und die verschlüsselten Antworten, die für eine Person bereits
  aufbewahrt sind, werden nicht durchsucht: Jede wird gelöscht, sobald ihr Text 90 Tage lang nicht
  gesendet wurde. Der Zeitpunkt, zu dem eine Antwort zuletzt verwendet wurde, wird höchstens einmal
  am Tag geschrieben, nicht mehr bei jedem Lesen.
- **Jede Anfrage, die Latet nach dem Lesen ablehnt, steht im Verlauf**, über HTTP und über einen
  WebSocket. Einige Ablehnungen hinterließen dort keine Spur: eine Anfrage an eine Adresse, an die
  Latet nicht sendet, eine, die ankam, während die Einstellungen nicht lesbar waren, eine aus einer
  Unterhaltung, die nicht lesbar war, und mehrere Ablehnungen über einen WebSocket. Jetzt hat jede
  ihre Zeile, die sagt, warum sie abgelehnt wurde, und nichts von ihrem Text enthält. Die Adresse,
  derentwegen eine Anfrage abgelehnt wurde, steht nie darin. Eine Anfrage über HTTP, deren
  Unterhaltung nicht lesbar ist, wird jetzt mit dem Grund von Latet und dem Fehler 503 abgelehnt,
  nicht mehr mit einem bloßen Fehler 500.
- **Ein *Vergessen* sagt, wenn eine Kopie des Tresors den Wert noch enthalten kann.**
  `latet upgrade` bewahrt Kopien des Tresors auf, und ein *Vergessen* bereinigt auch sie. War eine
  Kopie in Benutzung oder ließ sie sich weder bereinigen noch löschen, sagte es nur das Protokoll.
  Jetzt zeigt die Seite Tresor einen Hinweis, und die
  [Seite zur Sicherheit](../security/#wie-latet-sich-selbst-schützt) sagt, was Sie tun können.
- **Alle wartenden freigeben gibt nur die Anfragen frei, die die Rückfrage gezählt hat.** Im
  Live-Prüfer wurde eine Anfrage, die vor Ihrer Bestätigung ankam, mit den anderen freigegeben,
  selbst wenn die Rückfrage schon offen war. Jetzt werden die Anfragen freigegeben, die beim Klick
  auf die Schaltfläche warten, so viele, wie die Rückfrage nennt. Eine, die später ankommt, wartet
  weiter auf Sie. Ein Programm, das die API des Dashboards aufruft, ohne die Anfragen zu nennen,
  gibt wie bisher alle wartenden frei.

## 0.19.7 (2026-12-29)

Latet 0.19.7 behebt ein erneutes Anwenden, das Claude Code für eine von Latet abgelehnte Adresse
rückgängig machte, eine Änderung, die angewendet wurde, obwohl Latet sie nicht als freigegeben
festhalten konnte, VPC-Endpunkte anderer Dienste, die als Bedrock abgelehnt wurden, ein Codex mit
unlesbarer Version, das als aktuell galt, und den Daemon und eine Serverinstanz, die mit verbundenen
Agenten nur langsam anhielten. Die Hinweise zu den Agenten, das Ziel ihrer Anfragen und die
Prüfungen unter Geschützte Agenten stehen jetzt in der Sprache des Dashboards.

- **Ein erneutes Anwenden macht Claude Code nicht mehr rückgängig, wenn Latet die Adresse
  ablehnt.** Hatten Sie die Adresse in der `settings.json` von Claude Code von Hand geändert,
  nachdem Latet seine eigene eingetragen hatte, prüften `latet agents apply claude` und
  `latet upgrade` die Adresse, die Latet ersetzt hatte, nicht Ihre. Bei einer Adresse, die Latet
  ablehnt (einfaches `http` zu einem Server im Internet), deinstallierten sie das Plugin und
  meldeten dann, Claude Code sei unverändert geblieben, während seine Anfragen direkt an diese
  Adresse gingen. Jetzt lehnen sie ab, bevor sie etwas rückgängig machen, und eine Adresse von
  Ihnen, die Latet annimmt, wird nicht mehr wegen der ersetzten abgelehnt.
- **Eine Änderung, die Latet nicht als freigegeben festhalten kann, wird nicht mehr angewendet.**
  Konnte `config.reviewed.json` nicht geschrieben werden (von einem anderen Programm gesperrt, etwa
  einem Virenscanner oder OneDrive), meldete Latet das nur in seinem Log und wog die nächste
  Änderung gegen den älteren Stand ab: Was Sie gerade freigegeben hatten, rückgängig zu machen,
  wurde ohne Rückfrage angewendet, ebenso eine `config.yaml`, die zurückgesetzt wurde, während
  Latet nicht lief. Jetzt schreibt Latet `config.reviewed.json` zuerst und versucht es etwa zwei
  Sekunden lang erneut; bleibt die Datei gesperrt, wird nichts angewendet, das Dashboard und der
  Befehl nennen den Grund, und eine Änderung, die Sie freigeben, wartet weiter auf Sie.
- **Nur ein VPC-Endpunkt eines Dienstes von Amazon Bedrock wird als Bedrock abgelehnt.** Mit
  Ihrer AWS-Anmeldung wurde eine `ANTHROPIC_BEDROCK_BASE_URL` auf einem beliebigen VPC-Endpunkt
  (`….vpce.amazonaws.com`) als Amazon Bedrock über einen VPC-Endpunkt abgelehnt, und Latet startete
  Claude Code nicht, auch bei PrivateLink zum Gateway Ihres Unternehmens oder beim Endpunkt einer
  privaten API von API Gateway. Jetzt werden nur die Endpunkte der Dienste von Bedrock abgelehnt
  (der Runtime, `vpce-….bedrock-runtime.<region>.vpce.amazonaws.com`, und der anderen wie
  `bedrock-agent-runtime`, auch zonale und FIPS-Endpunkte); der Endpunkt eines anderen Dienstes ist
  ein Ziel wie jede Adresse eines Unternehmens
  ([Unternehmens-Endpunkte](../agents/company-endpoints/#wo-sich-latet-nicht-davorschalten-kann)).
- **Ein Codex, dessen Version Latet nicht lesen kann, gilt nicht mehr als aktuell.** Wenn
  `codex --version` fehlschlug oder nicht rechtzeitig antwortete, behandelte Latet Codex wie Version
  0.115 oder neuer. Bei einem älteren Codex gab `latet codex` die Adresse dann nur in einer Option
  weiter, die ein solches Codex ignoriert, sodass seine Anfragen an Latet vorbeiliefen, und
  `latet agents apply codex` schrieb in `config.toml` eine Adresse, die es nie liest. Jetzt übergibt
  `latet codex` ihm die Adresse zusätzlich in `OPENAI_BASE_URL`, der einzigen, die ein älteres Codex
  liest, und startet es mit einem eigenen Anbieter nicht; `latet agents apply codex` und
  `latet global-install` lassen es, wie es ist, und raten wie `latet doctor` zu prüfen, ob
  `codex --version` funktioniert ([Codex](../agents/codex/)).
- **Der Daemon hält sofort an, auch wenn ein Agent oder ein Dashboard verbunden ist.** Lief ein
  über Latet gestarteter Agent (etwa `latet claude`), war ein Dashboard geöffnet oder wartete
  Claude Code auf Ihre Entscheidung im Live-Prüfer, wartete das Anhalten des Daemons (zum Beispiel
  mit `latet stop`) drei Sekunden auf diese Verbindungen, die offen bleiben, solange sie dauern,
  trennte sie dann und schrieb zwei Fehler in sein Log, einen davon mit einem Traceback
  ("Exception in ASGI application"). Jetzt enden sie, sobald der Daemon keine neuen Verbindungen
  mehr annimmt, und das Warten auf Ihre Entscheidung erhält die Antwort, dass sie noch aussteht:
  Der Daemon hält sofort an und protokolliert keinen Fehler, und Agenten und Dashboards verbinden
  sich wie bisher wieder mit dem Daemon, der als Nächstes startet. Eine Antwort eines Modells, die
  noch läuft, hat wie bisher drei Sekunden, um fertig zu werden, und eine, die länger dauert, wird
  weiterhin mit diesen zwei Fehlern getrennt.
- **Eine Instanz eines Latet-Servers hält sofort an, auch wenn Agenten oder Dashboards verbunden
  sind.** Das Anhalten einer Instanz (etwa um sie bei einem Update zu ersetzen) wartete ihre 30
  Sekunden auf die Streams der Dashboards und auf die Verbindungen, die über Latet gestartete
  Agenten offen halten, und trennte sie dann, mit Fehlern und Tracebacks in ihrem Log. Bei einem so
  getrennten Agenten endete der Startschlüssel auf jeder Instanz, sodass jede seiner Anfragen
  abgelehnt wurde, bis er neu gestartet wurde, und `latet claude` verlor die übergebene AWS-Sitzung.
  Diese Verbindungen und das Warten von Claude Code auf Ihre Entscheidung im Live-Prüfer enden
  jetzt, sobald die Instanz keine neuen Verbindungen mehr annimmt, und ihre Clients verbinden sich
  über den Lastverteiler wieder mit einer anderen Instanz, die den Startschlüssel des Agenten und
  seine AWS-Sitzung übernimmt; `latet claude` hält die Sitzung dort wieder, sodass sie weiterhin mit
  ihm endet. Ein Text, den Sie genau beim Anhalten der Instanz freigeben, erreicht Claude Code jetzt
  über die nächste Instanz; bisher konnte er verloren gehen, und Claude Code hielt ihn zurück. Eine
  Antwort eines Modells, die noch läuft, hat wie bisher 30 Sekunden, um fertig zu werden
  ([Serverbetrieb](../concepts/server-operations/#aktualisieren-und-instanzen-hinzufügen)).
- **Die Hinweise zu den Agenten, das Ziel ihrer Anfragen und die Prüfungen unter Geschützte Agenten
  stehen in der Sprache des Dashboards.** Die Hinweise neben jedem Agenten (ein älteres Codex,
  gefundenes Codex Desktop oder OpenCode Desktop, eine Adresse auf diesem Rechner, bei der Latet
  nicht eingreift, und die übrigen), wohin die Anfragen jedes Agenten gehen oder warum Latet ihm
  nicht vorgeschaltet werden kann, und die Prüfungen über der Tabelle standen auf Englisch, gleich
  welche Sprache im Dashboard eingestellt war. Jetzt stehen sie in seiner Sprache, die Befehle
  darin unverändert und weiterhin zum Kopieren angeboten, jeder nur einmal; der Befehl, der ein
  älteres Codex aktualisiert, und der, der eine Adresse auf diesem Rechner als Ziel hinzufügt,
  werden jetzt ebenfalls zum Kopieren angeboten. `latet doctor` und `latet agents status` geben sie
  wie bisher auf Englisch aus.

## 0.19.6 (2026-12-27)

Latet 0.19.6 behebt einen Import, der ganz abgelehnt wurde: Eine Feldregel, die den Schutz
verringern würde, wird jetzt mit dem ausgelassen, was ihn verringern würde, und der Rest des Imports
wird hinzugefügt.

- **Ein Import wird nicht mehr wegen einer einzigen Feldregel ganz abgelehnt.** Ein Import lässt
  aus, was den Schutz verringern würde, und fügt den Rest hinzu. Eine Feldregel, die einer geheimen
  oder einer `EMAIL`-Regel ein Feld abnehmen und so den Schutz verringern konnte, wurde nur zusammen
  mit dem Rest des Imports abgewogen: Der ganze Import wurde abgelehnt, und mit ihm die Regeln, die
  nur Schutz hinzufügen. Im Dashboard, das einen Import in den Repositorys mit einer eigenen
  `latet.yaml` abwägt, die Latet gesehen hat, war das eine Feldregel, die dort der geheimen oder der
  `EMAIL`-Regel der Datei ein Feld abnehmen konnte (ein `contact` eines anderen Typs neben dem
  `contact` der Datei vom Typ `EMAIL`); mit `latet rules import --project` eine, die einer Ihrer
  globalen Regeln ein Feld abnehmen konnte (`x.contact` neben Ihrem `contact` vom Typ `EMAIL`).
  Jetzt wird eine solche Regel mit dem ausgelassen, was den Schutz verringern würde, `--all` oder
  *Auch diese anwenden* wendet sie ebenfalls an, und der Rest wird hinzugefügt. Ein Import, dessen
  Ergänzungen den Schutz nur zusammen verringern oder der zu viele Ergänzungen hat, um die zu
  finden, die ihn für sich allein verringern, wird weiterhin abgelehnt ([Export und
  Import](../concepts/export-import/)).

## 0.19.5 (2026-12-25)

Latet 0.19.5 bringt zwei Korrekturen an den Domains von Adressen. Wo eine strengere Regel ein Feld
vom Typ `EMAIL` übernimmt, geht die Domain der Adresse an anderer Stelle im Text nicht mehr im
Klartext hinaus, und jede Adresse einer Liste in einem solchen Feld bringt jetzt ihre Domain mit.
Auch mehr Formen einer Adresse bringen ihre Domain mit: im Query-String eines Links, mit einem
lokalen Teil in Anführungszeichen, in einer Schrift mit kombinierenden diakritischen Zeichen und in
JSON innerhalb eines längeren Textes.

- **Die Domain einer Adresse geht nicht mehr im Klartext hinaus, wo eine strengere Regel ein Feld
  vom Typ `EMAIL` übernimmt, noch aus einer Liste von Adressen.** Ein Feld vom Typ `EMAIL` bringt
  die Domain seiner Adresse mit: Die Domain wird überall sonst maskiert, wo sie vorkommt. In einem
  Projekt gilt von Ihrer ersten Regel für ein Feld und der ersten der `latet.yaml` des Repositorys
  die strengere; wo eine der beiden dem Feld den Typ `EMAIL` gab und die andere, strengere
  (geschwärzt oder ein Geheimnis), an ihrer Stelle galt, wurde die Adresse maskiert, wie es diese
  Regel sagt, und ihre Domain ging an anderer Stelle im Text im Klartext hinaus, etwa in einer Notiz
  daneben. Mit Latet Enterprise geschah dasselbe mit einer strengeren Regel einer `latet.yaml` über
  einem Feld des Unternehmens vom Typ `EMAIL`. Und von einer Liste von Adressen in einem Feld vom
  Typ `EMAIL`, getrennt durch Kommas, `/` oder Zeilen, wurde nur die Domain der letzten maskiert;
  ohne `EMAIL` in `pii` nicht einmal die einer Adresse nach einem Namen (`Ops desk
  <ops@acme.example>`). Jetzt wird auch die Domain jeder Adresse eines Felds vom Typ `EMAIL`
  maskiert, im selben Text und in späteren, was auch immer der Wert sonst enthält. Wo eine strengere
  Regel ein solches Feld übernimmt, Ihre oder die der `latet.yaml`, bringen die Adressen, die sie
  dort findet, ihre Domains trotzdem mit, welche Namen die beiden Regeln auch haben (`contact`,
  `user.contact`, `cont*`, `*email*`), und diese Regel behält ihren Typ; ebenso die Adressen eines
  Felds des Unternehmens vom Typ `EMAIL` (Latet Enterprise), welche Regel es auch übernimmt. Eine
  Regel mit Sternchen oder mit einem allgemeineren Namen (`contact` statt `user.contact`) kann auch
  andere Felder nennen, denen keine Regel den Typ `EMAIL` gibt: Dort bringt eine Adresse, die sie
  findet, ihre Domain mit, wo das letzte Label eines ist, das eine Registry vergibt oder ein
  Unternehmen seinen eigenen Hosts gibt (`.corp`, oder `.mycorp`, wo die Adresse der ganze Wert ist)
  ([Feldregeln](../concepts/production-data/#feldregeln)).
- **Mehr Formen einer Adresse bringen ihre Domain mit.** Jede Adresse eines Felds vom Typ `EMAIL`
  bringt ihre Domain mit, ob die Regel, die ihm diesen Typ gibt, Ihre ist, die der `latet.yaml` oder
  die Ihres Unternehmens (Latet Enterprise, [gesperrte Regeln](../enterprise/locked-rules/)), und
  welche Regel das Feld auch übernimmt. Das tun sie jetzt auch im Query-String eines Links
  (`?to=ops@acme.example`), mit einem lokalen Teil in Anführungszeichen, in einer Domain in einer
  Schrift mit kombinierenden diakritischen Zeichen (Devanagari, Thai) und in JSON innerhalb eines
  längeren Textes, dessen Escapes unverändert stehen (`\n`). In den anderen Feldern, die eine Regel
  mit Sternchen oder mit einem allgemeineren Namen nennen kann, bringt eine Adresse ihre Domain auch
  dort mit, wo die Adresse der ganze Wert ist und das letzte Label ihrer Domain eines, das ein
  Unternehmen seinen eigenen Hosts gab (`acme.mycorp`). Gibt keine Regel dem Feld den Typ `EMAIL`,
  bringt eine Version (`node@20.11.1`), ein Branch (`origin@main`) oder eine Datei wie
  `logo@retina.svg` oder `getty@tty1.service` weiterhin nichts mit.

## 0.19.4 (2026-12-24)

Latet 0.19.4 bringt zwei Korrekturen. Ein neuer Ersatzwert eines Betrags mit Nachkommastellen endet
nach dem Punkt nie nur auf Nullen, sodass ein Modell ihn nicht mehr als ganze Zahl schreiben kann,
die dem Tool den Wert gibt. Mit Latet Enterprise bringt eine Adresse, die eine Feldregel von Ihnen
in einem Feld des Unternehmens vom Typ `EMAIL` findet, ihre Domain mit, die überall sonst maskiert
wird, wo sie vorkommt.

- **Ein neuer Ersatzwert eines Betrags endet nicht mehr nach dem Punkt nur auf Nullen.** Latet gibt
  einer Zahl mit Nachkommastellen einen Ersatzwert mit ebenso vielen, zufällig gezogenen
  Nachkommastellen, sodass etwa 1 Betrag von 100 einen Ersatzwert wie `7613.00` für `4500.00` oder
  `8,866.00` für `1,382.00` erhielt, und 1 von 10 derer mit einer Nachkommastelle (`7695.0` für
  `4500.0`). Ein Modell, das einen solchen Ersatzwert in einem Tool-Aufruf ohne seine Nullen schrieb
  (`7613`), gab dem Tool `4500`, eine ganze Zahl mit 4 Ziffern, die nur in der Unterhaltung maskiert
  wird, der sie gezeigt wurde, und ein Betrag mit eigenen Nachkommastellen, etwa `4500.05`, ließ dem
  Tool den Ersatzwert. Ein neuer Ersatzwert hat jetzt immer eine Nachkommastelle ungleich 0; ein
  Ersatzwert, den Latet einem Wert schon gegeben hat, bleibt, wie er ist ([Zahlen in einem
  Tool-Aufruf](../concepts/restoring-answers/#zahlen-in-einem-tool-aufruf)).
- **Eine Feldregel von Ihnen lässt die Domain einer Adresse des Unternehmens nicht mehr im Klartext,
  mit Latet Enterprise.** Unter den [gesperrten Regeln](../enterprise/locked-rules/) des
  Unternehmens bringt ein Feld, dem das Unternehmen den Typ `EMAIL` gibt, die Domain seiner Adresse
  mit: Die Domain wird überall sonst maskiert, wo sie vorkommt. Hatte eine Feldregel von Ihnen den
  Namen dieses Felds, etwa `contact` mit dem Typ `MYTYPE`, oder konnte sie es zuerst nennen, etwa
  `cont*`, wurde die Adresse mit Ihrem Typ maskiert, und ihre Domain ging an anderer Stelle im Text
  im Klartext hinaus, etwa in einer Notiz daneben. Eine Adresse, die Ihre Regel dort findet, bringt
  ihre Domain jetzt ebenfalls mit, in diesem Text und in späteren, in beiden Ausnahmemodi; Ihre
  Regel behält ihren Typ, und ihre Werte werden maskiert, wie es Ihre Einstellungen sagen.

## 0.19.3 (2026-12-24)

Latet 0.19.3 bringt zwei Korrekturen. Mit Latet Enterprise lässt eine Feldregel von Ihnen mit dem
Namen eines Felds des Unternehmens dessen Werte nicht mehr über einen eigenen Typ im Klartext, den
Ihre Richtlinien durchlassen. Eine Anfrage, die nur ihren Ordner nennt, übernimmt nicht mehr Ihre
Einstellungen für diesen Ordner, die aufheben, was die `latet.yaml` des Repositorys hinzufügt.

- **Eine Feldregel von Ihnen mit dem Namen eines Felds des Unternehmens lässt es nicht mehr wegen
  ihres Typs im Klartext, mit Latet Enterprise.** Unter den [gesperrten
  Regeln](../enterprise/locked-rules/) des Unternehmens mit `exceptions: personal`, der
  Voreinstellung, wird eine Feldregel von Ihnen mit dem Namen einer Regel des Unternehmens mit
  dieser zusammengeführt, und das Feld wird maskiert. Gab Ihre Regel dem Feld einen eigenen Typ,
  etwa `ledger_code` mit dem Typ `MYTYPE`, und ließen Ihre Richtlinien, die eines Projekts oder ein
  Erkenner von Ihnen `MYTYPE` durch, gingen die Werte des Felds im Klartext hinaus, auch die eines
  Felds, das das Unternehmen geheim hält. Ihr Typ wird jetzt mindestens so streng maskiert wie das
  Feld des Unternehmens, wie schon bei einer Regel von Ihnen, die das Feld zuerst nennen kann, etwa
  `customer.*`: Auch ein Begriff oder ein Erkenner von Ihnen mit diesem Typ lässt nicht mehr im
  Klartext, was er findet. Mit `exceptions: company` ändert sich nichts: Das Feld war schon
  maskiert.
- **Ein Ordner, den nur die Anfrage nennt, übernimmt nicht mehr Ihre Einstellungen, die die
  `latet.yaml` seines Repositorys aufheben.** Eine Anfrage, die nur ihren Ordner nennt, mit dem
  Header `x-latet-project` oder mit dem Arbeitsordner, den Codex, OpenCode und Gemini CLI in ihre
  Anfragen schreiben, erhält die Regeln des [Projekts](../concepts/projects/), die Schutz
  hinzufügen, nie seine Lockerungen. Ihre Einstellungen für einen Ordner, die aufhoben, was seine
  `latet.yaml` hinzufügt, etwa `profile: balanced`, wo die Datei `profile: max` setzt, senkten
  gegenüber Ihren globalen Regeln nichts und galten nicht als Lockerung: Eine solche Anfrage erhielt
  sie, und eine private IP-Adresse, die das Profil der Datei maskiert, ging im Klartext hinaus. Sie
  werden jetzt gegen Ihre globalen Regeln samt denen der Datei abgewogen, und eine solche Anfrage
  erhält die Regeln der Datei. Im Klartext ging nichts hinaus, was Ihre globalen Regeln allein
  maskieren, und ein an den Ordner gebundener Agent, durch das Plugin oder von Latet darin
  gestartet, erhält Ihre Einstellungen weiterhin vollständig.

## 0.19.2 (2026-12-22)

Latet 0.19.2 bringt Korrekturen, die während der Arbeit an 0.19.0 und 0.19.1 zurückgestellt wurden.
Im strikten Datenmodus hält eine Zahl mit Tausenden von Nachkommastellen in dem, was ein Agent
liest, Latet nicht mehr sekundenlang auf. Eine Änderung Ihrer Feldregeln oder Richtlinien, die den
Schutz durch die `latet.yaml` eines Repositorys verringerte, indem sie Ihre Regeln in einem
Repository verschob, dessen `latet.yaml` ihren Typ auf `redact` setzt, oder eine Regel der Datei für
Geheimnisse oder Adressen außer Kraft setzte, galt ohne Rückfrage: Jetzt wartet sie auf Ihre
Freigabe. Eine Änderung Ihrer Feldregeln durch einen Befehl, wie ein Agent sie macht, wird jetzt in
jedem Repository abgewogen, das Latet sich merkt, nicht nur in denen, die eine Unterhaltung seit dem
Start des Daemons erreicht hat. Feldregeln über einer langen Liste einzufügen oder die Liste zu
sortieren, wartet nicht mehr auf Freigabe, wenn dadurch kein Feld weniger maskiert wird; eine
Änderung, die viele Regeln an vielen anderen vorbeischiebt, wartet weiterhin darauf, ohne verglichen
zu werden. Auf einem Server wird jede Markierung eines zurückgegebenen Werts jetzt einmal statt
zweimal geschrieben; die Tabellen bleiben gleich, und die Instanzen werden nacheinander ersetzt
([Serverbetrieb](../concepts/server-operations/#aktualisieren-und-instanzen-hinzufügen)).

- **Eine Zahl mit Tausenden von Nachkommastellen hält Latet nicht mehr auf.** Im strikten Datenmodus
  hielt eine Zahl mit Tausenden von Nachkommastellen in dem, was ein Agent liest, etwa in einer
  Seite, einer Datei oder der Antwort eines Tools, Latet sekundenlang auf und belegte Hunderte MB,
  während Latet sich darauf vorbereitete, die Antworten der Unterhaltung auf übrig gebliebene
  Ersatzwerte zu prüfen. Eine Zahl mit 16.000 Nachkommastellen brauchte 7,1 s und 500 MB, jetzt sind
  es etwa 20 ms und weniger als 1 MB. Mit einer Zahl mit 3.000 Nachkommastellen in der Unterhaltung
  dauerte die Prüfung eines Teils einer Antwort voller Zahlen bis zu 25-mal so lange, jetzt etwa so
  lange wie ohne sie; eine geprüfte Wiederherstellung der API für Anwendungen mit dieser Zahl im
  `shown` der Wiederherstellung brauchte 230 ms, jetzt etwa 8 ms. Die Antworten werden wie bisher
  geprüft, und es werden dieselben Stellen gemeldet. Dadurch ist kein Wert im Klartext
  hinausgegangen: Es ändern sich nur die Zeit und der Speicher.
- **Eine Änderung, die Ihre Feldregeln in einem Repository verschiebt, dessen `latet.yaml` ihren Typ
  auf `redact` setzt, wartet auf Freigabe.** In einem Repository, dessen `latet.yaml` einen Typ auf
  `redact` setzt und eine eigene Feldregel hat, folgt ein Feld der strengeren von Ihrer Regel und
  der Regel der Datei, bei gleicher Strenge Ihrer. Eine Änderung, die eine Ihrer Regeln dieses Typs
  unter eine andere Ihrer Regeln mit einer weniger strengen Richtlinie verschob, etwa `*` über Ihre
  Regel `iban` vom Typ `IBAN`, wo die Datei `IBAN` auf `redact` setzt und eine eigene Regel `iban`
  hat, machte in diesem Repository aus `[REDACTED:IBAN]` einen Ersatzwert und galt ohne Rückfrage:
  Ihre Regeln wurden als eine einzige Liste mit denen der Datei verglichen, deren Regel mit
  demselben Namen Ihre verdeckte. Jetzt werden Ihre Regeln getrennt von denen der Datei verglichen,
  und eine solche Änderung wartet auf Ihre Freigabe, mit dem Grund `field rules: changed or removed`
  für dieses Projekt. Dadurch ist kein Wert im Klartext hinausgegangen: Der Wert blieb maskiert, als
  Ersatzwert statt `[REDACTED:IBAN]`. Wo eine Regel der Datei das Feld gleich streng hält, wartet
  die Änderung trotzdem auf Freigabe, obwohl sie dort nichts verringert. Auch die eigenen Regeln
  der Datei werden getrennt von Ihren verglichen: Wo Ihre Einstellungen für dieses Projekt `IBAN`
  auf `allow` setzen, was die Regel `iban` vom Typ `IBAN` der Datei beiseitelegt, sodass ihre Regel
  `*` gilt, die Werte zu Geheimnissen macht, machte eine Änderung, die `IBAN` nicht mehr auf `allow`
  setzte, aus dem Wert einen einfachen Ersatzwert statt eines Geheimnisses und galt ohne Rückfrage,
  wo Sie eine eigene Regel `*` hatten. Jetzt wartet auch sie auf Freigabe.
- **Feldregeln über einer langen Liste einzufügen oder die Liste zu sortieren, wartet nicht mehr auf
  Freigabe, wenn dadurch kein Feld weniger maskiert wird.** Seit 0.19.0 wird eine Änderung, die
  Feldregeln in eine neue Reihenfolge bringt, Paar für Paar verglichen: jede Regel, die über einer
  anderen steht, die dasselbe Feld benennen kann. Bis 0.19.1 zählte jede Regel, die über eine andere
  kam, als Paar, ob die beiden dasselbe Feld benennen konnten oder nicht, und bei mehr als 20.000
  Paaren wartete die Änderung auf Ihre Freigabe, ohne verglichen zu werden: 41 Regeln über einer
  Liste von 500 oder 11 über einer Liste von 2.000 einzufügen, 500 Regeln nach Namen zu sortieren
  oder eine Liste von mehr als 200 maskierenden Regeln umzudrehen, wartete mit dem Grund
  `field rules: changed or removed` auf Freigabe, obwohl kein Feld weniger maskiert wurde. Jetzt
  zählen nur die Regeln, die dasselbe Feld benennen können, und eine solche Änderung gilt sofort,
  auch eine umgedrehte Liste von bis zu etwa 450 Regeln. Eine darüber eingefügte Regel, die ein Feld
  weniger maskiert, etwa `*` mit `mask: false`, wartet weiterhin auf Freigabe. Eine Änderung, die
  viele Regeln an vielen anderen vorbeischiebt, etwa eine Liste von 2.000 maskierenden Regeln, nach
  Namen sortiert, oder von etwa 450 oder mehr, umgedreht, wartet weiterhin auf Freigabe, ohne
  verglichen zu werden. Eine umgedrehte Liste von Regeln, die Werte im Klartext lassen
  (`mask: false`), gilt wie bisher bis zu etwa 6.300 Regeln; eine längere wartet jetzt sofort auf
  Freigabe, wo sie nach bis zu mehr als einer Sekunde Vergleich galt (1,2 s für 60.000 Regeln, jetzt
  etwa 25 ms).
- **Ein Server schreibt die Markierung jedes zurückgegebenen Werts nur einmal.** Auf einem Server
  dauert es etwa 25 ms, die Markierungen von 200 neuen zurückgegebenen Werten einer Antwort in
  PostgreSQL zu schreiben, etwa 6 ms weniger als vorher auf demselben Rechner (31 ms): Jede
  Markierung wurde geschrieben und dann noch einmal mit der Zahl, nach der die anderen Instanzen sie
  lesen; jetzt wird sie einmal geschrieben, mit dieser Zahl. Die anderen Instanzen lesen die
  Markierungen wie bisher.
- **Eine Änderung Ihrer Feldregeln oder Richtlinien, die eine Regel eines Repositorys für
  Geheimnisse oder Adressen außer Kraft setzt, wartet auf Freigabe.** In einem Repository, dessen
  `latet.yaml` eigene Feldregeln hat, folgt ein Feld der strengeren von Ihrer Regel und der Regel
  der Datei, bei gleicher Strenge Ihrer. Eine Ihrer Regeln, gleich streng oder strenger, nahm der
  Regel der Datei das Feld ab, und die Änderung galt ohne Rückfrage, auch wo die Regel der Datei
  Werte zu Geheimnissen macht und Ihre nicht, oder vom Typ `EMAIL` ist und Ihre von einem anderen
  Typ. Wo die Datei `customer.*` den Typ `EMAIL` gibt und Sie `*notes` vom Typ `CUSTOMER`
  hinzufügen, beide maskiert, folgte das Feld `customer.notes` Ihrer Regel: Sein Wert blieb
  maskiert, als Ersatzwert eines anderen Typs, aber die Domain einer Adresse darin, die eine Regel
  vom Typ `EMAIL` auch überall sonst maskiert, wo sie vorkommt, blieb im Profil `secrets`, das
  selbst keine Adressen findet, im übrigen Text im Klartext. Ebenso bei einer Ihrer Regeln, die
  `*.email` im Klartext ließ und zu einem Geheimnis gemacht wurde, sodass sie die Regel `email` vom
  Typ `EMAIL` der Datei übertraf, und bei einer Ihrer Richtlinien, die strenger gesetzt wurde,
  sodass eine Regel der Datei eine Ihrer Regeln übertraf, die Werte zu Geheimnissen macht. Eine
  solche Änderung wartet jetzt auf Ihre Freigabe, mit dem Grund `field rules: changed or removed`
  für dieses Projekt. Wo Latet nicht erkennen kann, ob die beiden Regeln für dasselbe Feld gelten,
  etwa bei zwei Namen mit Stern, wartet die Änderung trotzdem auf Freigabe, ebenso eine, die sehr
  viele Ihrer Regeln an solchen Regeln der Datei vorbeischiebt.
- **Eine Änderung Ihrer Feldregeln durch einen Befehl wird in jedem Repository abgewogen, das Latet
  sich merkt.** Eine Änderung allein Ihrer Feldregeln, mit `latet config` oder `latet reload`
  gemacht, den Befehlen, die ein Agent nutzt, wurde nur in den Repositorys abgewogen, die eine
  Unterhaltung seit dem Start des Daemons erreicht hatte, nicht in den anderen Repositorys mit einer
  eigenen `latet.yaml`, die Latet sich merkt. Wo sie den Schutz nur in einem davon verringerte, galt
  sie ohne Rückfrage, und dieses Repository folgte ihr, sobald eine Unterhaltung es erreichte. So
  war es bei einer Änderung, die Ihre Feldregeln in einem Repository verschiebt, dessen `latet.yaml`
  ihren Typ auf `redact` setzt, oder die eine Regel eines Repositorys für Geheimnisse oder Adressen
  außer Kraft setzt (beide oben), und seit 0.19.0 bei einer Ihrer Regeln, die ohne Typ gelassen
  wurde, etwa `acct` vom Typ `IBAN` in einem Repository, dessen `latet.yaml` `IBAN` auf `redact`
  setzt: Aus `[REDACTED:IBAN]` wurde dort ein Ersatzwert. Eine solche Änderung wird jetzt in jedem
  Repository abgewogen, das Latet sich merkt, und wartet auf Ihre Freigabe wie beim Speichern im
  Dashboard; ein Start, der sie in der `config.yaml` findet, wägt sie dort ebenfalls ab. Solange
  sich eines dieser Repositorys nicht lesen lässt, ändert `latet reload` nichts und sagt das, wie
  bei einer Änderung Ihrer Richtlinien.
- **Aktualisieren.** Auf einem Server bleiben die Tabellen gleich: Ersetzen Sie die Instanzen
  nacheinander. Solange eine Instanz von 0.19.0 oder 0.19.1 noch neben einer dieser Version läuft,
  können beide denselben zurückgegebenen Wert im selben Moment markieren, und PostgreSQL bricht dann
  einen der beiden Schreibvorgänge nach etwa einer Sekunde ab (sein `deadlock_timeout`). Bricht es
  den dieser Version ab, wird die Markierung noch einmal versucht, und die Antwort kommt etwa eine
  Sekunde später zurück; bricht es den der älteren Instanz ab, lehnt diese Instanz ihre Antwort ab
  (503). Sobald alle Instanzen diese Version ausführen, kommt das nicht mehr vor.

## 0.19.1 (2026-12-21)

Latet 0.19.1 beschleunigt das Lesen, das 0.19.0 hinzugefügt hat und mit dem Latet in jeder Anfrage
nach den Werten sucht, die es zurückgegeben hat. Es gehen dieselben Bytes hinaus wie mit 0.19.0:
Jede Anfrage wird genau wie zuvor maskiert und jede Antwort genau wie zuvor wiederhergestellt. Die
Tabellen eines Servers bleiben gleich
([Serverbetrieb](../concepts/server-operations/#aktualisieren-und-instanzen-hinzufügen)).

- **Was schneller ist.** Gemessen auf einem einzigen Rechner gegen 0.19.0, neben 100.000
  zurückgegebenen Werten, im Median von drei Läufen. Mit eingeschaltetem striktem Datenmodus liest
  der letzte Schritt der Maskierung ein Tool-Ergebnis von 1,1 MB mit 24.000 Zahlen in 37,5 ms,
  während 0.19.0 45,8 brauchte; ein Verlauf von 1.400 Tool-Aufrufen braucht beim ersten Maskieren
  6 bis 9 % weniger Zeit (10,0 s gegenüber 11,0) und 9 bis 13 % weniger, wenn er mit zwei weiteren
  Runden erneut gesendet wird (1,37 s gegenüber 1,57). Die 200 Werte einer Antwort auf einem Rechner
  zu markieren, in einem Tresor, der bereits 100.000 markiert hat, dauert 5,4 ms statt 6,6. Mit
  ausgeschaltetem striktem Datenmodus brauchen das Tool-Ergebnis von 1,1 MB (einmal oder erneut
  gesendet, in einer Unterhaltung, der kein Wert gezeigt wurde, den der strikte Datenmodus maskiert)
  und eine gestreamte Antwort etwa 2 % weniger Zeit als mit 0.19.0, und der erneut gesendete Verlauf
  etwa gleich lang.
- **Was langsamer ist als mit 0.19.0.** Auf einem Server dauert es etwa 33 ms, die Markierungen der
  200 Werte einer Antwort in PostgreSQL zu schreiben, während 0.19.0 auf demselben Rechner 30
  brauchte: Der Code von Latet für diesen Schreibvorgang ist derselbe wie in 0.19.0, eine Ursache
  wurde nicht gefunden, und er bleibt unter den 50 ms, die Latet ihm zugesteht. Sobald auf einem
  Server einer Unterhaltung ein Wert gezeigt wurde, den der strikte Datenmodus maskiert, schreibt
  Latet das jetzt bei jedem Text, der der Unterhaltung neue Einträge zeigt, erneut in Valkey, damit
  jede Instanz es weiterhin weiß, wenn Valkey die Unterhaltung inzwischen verloren hat. Bei einer
  Unterhaltung, die 8.000 Einträge in Valkey hält (mehr bewahrt Valkey von einer Unterhaltung nicht
  auf), kostet das etwa 0,7 ms mehr pro Text dieser Art als mit 0.19.0. Und zwei Messwerte liegen
  1 bis 4 % über denen von 0.19.0, innerhalb des Rauschens dieses Rechners: mit ausgeschaltetem
  striktem Datenmodus ein Verlauf von 1.400 Tool-Aufrufen beim ersten Maskieren, und ein
  Tool-Ergebnis von 1,1 MB, erneut gesendet, nachdem der Unterhaltung ein Wert gezeigt wurde, den
  der strikte Datenmodus maskiert.
- **Was gegenüber 0.18.2 weiterhin langsamer ist.** 0.18.2 sucht nicht nach den zurückgegebenen
  Werten. Mit ausgeschaltetem striktem Datenmodus, in einer Unterhaltung, der kein Wert gezeigt
  wurde, den der strikte Datenmodus maskiert, braucht eine Anfrage das 1,05- bis 1,20-Fache der Zeit
  von 0.18.2, während Latet höchstens das 1,05-Fache anstrebt: der Verlauf von 1.400 Tool-Aufrufen
  beim ersten Mal das 1,06-Fache und erneut gesendet das 1,14-Fache, das Tool-Ergebnis von 1,1 MB
  knapp mehr als das 1,05-Fache und erneut gesendet das 1,20-Fache. Eine über das Gateway gestreamte
  Antwort braucht das 1,10-Fache, während Latet das 1,05-Fache anstrebt. Mit eingeschaltetem
  striktem Datenmodus braucht der Verlauf beim ersten Mal das 1,125-Fache, während Latet das
  1,1-Fache anstrebt. In Claude Code stellt das Plugin eine Antwort in der Zeit wieder her, die es
  mit 0.18.2 brauchte.
- **Mehr Speicher auf einem Rechner.** Die SQLite-Datenbank des Tresors hält jetzt bis zu 32 MiB
  ihrer Seiten im Speicher statt der etwa 2 MB, die SQLite standardmäßig vorsieht, damit das
  Markieren der Werte einer Antwort die Seiten, die es schreibt, im Speicher findet. Ein Daemon hält
  eine einzige Verbindung zu seinem Tresor und kann also bis zu 32 MiB mehr Speicher belegen. Ein
  Daemon hält außerdem für bis zu 60.000 Texte fest, dass der letzte Schritt der Maskierung keinen
  Ersatzwert in sie geschrieben hat, samt den markierten Werten, die er darin gefunden hat, damit
  ein solcher Text nicht erneut vollständig gelesen werden muss, sobald seiner Unterhaltung weitere
  Werte gezeigt wurden: Nach der eigenen Rechnung von Latet belegt das bis zu etwa 46 MB, dazu
  120 Bytes für jeden gefundenen markierten Wert. Die Tresore eines Servers liegen in PostgreSQL und
  ändern sich nicht. Die Lesestrukturen von 100.000 markierten Werten belegen weiterhin etwa 18 MB.
- **Was Latet vorausliest, belegt höchstens 64 MiB.** Auf einem Rechner liest Latet, während das
  Modell antwortet, die Texte, die die nächste Anfrage der Unterhaltung erneut senden wird. Die
  Texte, die darauf warten, so gelesen zu werden, belegen jetzt höchstens 64 MiB Speicher: Darüber
  hinaus werden die ältesten erst gelesen, wenn ihre Anfragen kommen. Ein Text von mehr als 1 MiB
  wird immer erst gelesen, wenn seine Anfrage kommt, denn vorausgelesen würde er das Maskieren
  anderer Anfragen aufhalten. In beiden Fällen geht die Anfrage mit denselben Bytes hinaus.
- **Ein Text, der gezielt auf viele markierte Werte geschrieben ist, hält das Maskieren nicht mehr
  sekundenlang auf.** Wo ein Tresor viele Werte markiert hat, die zum
  [Rest](../concepts/production-data/#wenn-ein-wert-zurückgegeben-wurde) zählen (Wörter,
  Datumsangaben, kurze Codes) und mit demselben Wort beginnen, konnte ein Text von 2 MB, gezielt auf
  sie geschrieben, das Maskieren von Latet unter 0.19.0 für 2,6 bis 23 s beschäftigen, und andere
  Anfragen warteten dahinter. Ein solcher Text braucht jetzt weniger als eine Sekunde.

## 0.19.0 (2026-12-19)

Latet 0.19.0 gibt einem Tool die echte Zahl, wo das Modell einen Ersatzwert als Zahl in einen
Tool-Aufruf geschrieben hat, und hält einen zurückgegebenen Wert davon ab, im Klartext hinauszugehen,
wenn er in einem anderen Text zurückkommt. Auf einem Server ändern sich die Tabellen: Lesen Sie
**Aktualisieren** am Ende dieser Liste, bevor Sie einen aktualisieren.

- **Ein zurückgegebener Wert bleibt maskiert, wo er zurückkommt.** Der strikte Datenmodus maskiert
  einen Wert in seiner Tabelle, seinem JSON-Dokument oder seinen `key=value`-Paaren, und Latet setzt
  den echten Wert wieder ein, wenn das Modell seinen Ersatzwert in eine Antwort oder einen
  Tool-Aufruf schreibt. Bis 0.18.2 erkannte Latet einen solchen Wert nur im exakten Text wieder, den
  es wiederhergestellt hatte: Er ging mit einer späteren Anfrage im Klartext hinaus, sobald er
  anders zurückkam, etwa in der Antwort des Modells mit einer Zeile, die der Agent hinzugefügt hat,
  in einem Argument mit einem zusätzlichen Leerzeichen, im selben Verlauf nach einem Neustart des
  Daemons, in einer angehaltenen und dann fortgesetzten Antwort, in der Zusammenfassung einer
  Kompaktierung, im Prompt eines Subagenten, in einem System-Prompt oder einer Memory-Datei, in
  einer Datei, die der Agent geschrieben und wieder gelesen hat, oder in einem Tool, das ihn in
  Prosa wiederholt; auf einem Server auch in einer Antwort, die nicht innerhalb der Stunde
  zurückgesendet wurde. Jetzt markiert Latet jeden Wert, den es zurückgibt, bevor die Antwort, die
  ihn enthält, den Agenten erreicht, und sucht die markierten Werte als letzten Schritt der
  Maskierung jeder Anfrage, in einem Projekt, das den strikten Datenmodus, Feldregeln oder Dateien
  und Webadressen nutzt, die als Daten gelten, und in einer Unterhaltung, der einer ihrer Werte
  gezeigt wurde: einen Code oder eine Wortfolge (`AFT-8659-3438`,
  `HIV positive, refused the treatment`), wo auch immer sie zurückkommen, auch in Dateien und
  Web-Ergebnissen; einen Betrag dort, wo das Modell ihn schreibt, und dort, wo ein Tool ihn in einer
  Unterhaltung wiederholt, der er gezeigt wurde; eine ganze Zahl mit 4 Ziffern, ein Wort oder ein
  Datum dort, wo das Modell sie in einer solchen Unterhaltung schreibt. Dasselbe gilt für die Werte
  einer Feldregel, die maskiert, und von Dateien und Webadressen, die als Daten gelten.
  Telefonnummern und Kartennummern, die als bloße Ziffern wieder eingesetzt wurden, werden in jedem
  Projekt gesucht. Was weiterhin im Klartext hinausgeht: jeder andere zurückgegebene Wert in einem
  Projekt ohne strikten Datenmodus, Feldregeln oder Dateien und Webadressen, die als Daten gelten,
  in einer Unterhaltung, der keiner ihrer Werte gezeigt wurde; ein Betrag, den Sie tippen, und
  derselbe Betrag danach; ein Betrag oder eine ganze Zahl in einer Datei, die in einer anderen
  Unterhaltung gelesen wird; ein Wort oder ein Datum, das ein Tool wiederholt; ein Wert, den ein
  Tool verändert hat, etwa eine Summe; und die anderen Fälle unter [was im Klartext
  bleibt](../concepts/production-data/#was-im-klartext-bleibt). Siehe [Wenn ein Wert zurückgegeben
  wurde](../concepts/production-data/#wenn-ein-wert-zurückgegeben-wurde).
- **Die echte Zahl in einem Tool-Aufruf.** Ein Ersatzwert, den das Modell als JSON-Zahl in einen
  Tool-Aufruf schreibt, kommt als der Wert zurück, sodass das Tool `4500.0` erhält, wo das Modell
  `2145.1` geschrieben hat. Seit 0.18.0 blieb eine solche Zahl der Ersatzwert und wurde gemeldet.
  Sie kommt zurück, wenn sie schlicht mit dem Vorzeichen des Ersatzwerts geschrieben ist, mindestens
  4 Ziffern hat, ihren Wert in einem Programm behält, das Zahlen als Double liest, und nicht mehr
  Nachkommastellen braucht, als das Modell geschrieben hat; jede andere bleibt der Ersatzwert und
  wird gemeldet, etwa eine gekürzte Zahl (`2145`), eine mit 3 Ziffern oder eine Kartennummer mit 19
  Ziffern. Auf jedem Protokoll, gestreamt oder ganz, über das Gateway und in Claude Code mit dem
  Plugin; nicht, wo von der API von Gemini die Argumente stückweise gestreamt angefordert werden,
  und nicht für die Agenten, die das Token eines API-Schlüssels bedient; dort bleibt eine
  Telefonnummer oder Kartennummer, die ein Tool als bloße Ziffern wiederholt, so, wie das Tool sie
  geschrieben hat. Ein Betrag des strikten Datenmodus, mit anderen Trennzeichen in der Zeichenkette
  eines Tool-Aufrufs geschrieben, kommt jetzt in jeder Runde der Unterhaltung zurück, nicht nur in
  der Runde, die ihn gezeigt hat. Siehe [Zahlen in einem
  Tool-Aufruf](../concepts/restoring-answers/#zahlen-in-einem-tool-aufruf).
- **Claude Code: Auch das Plugin setzt Zahlen wieder ein.** Claude Code 2.1.350 behält einen
  Tool-Aufruf nachweislich so, wie das Modell ihn geschrieben hat, und sendet diesen zurück, nie die
  Zahl, die das Tool erhalten hat: in der laufenden Unterhaltung, mit `--resume` und `--continue`, in
  der Anfrage einer Kompaktierung, in einem Subagenten und im Transkript. Daher schreibt der Hook des
  Plugins die Zahlen, die der Daemon wieder einsetzt, in die Eingabe des Tools und prüft in jeder
  Runde, dass jede Kopie eines solchen Aufrufs noch die Zahl des Modells enthält: Eine, die eine
  andere enthält, stoppt die Anfrage, mit einer Meldung, die sagt, mit `/clear` eine neue
  Unterhaltung zu beginnen, und der Hook setzt für den Rest dieser Sitzung keine Zahl mehr wieder ein.
  Latet prüft die neueste Version von Claude Code so jeden Tag. Das Plugin setzt Zahlen nur mit einem
  Daemon ab 0.19.0 wieder ein, und eine Sitzung von Claude Code, die während des Updates offen blieb,
  behält das Plugin, mit dem sie gestartet wurde: Starten Sie sie neu. Ein Tool-Aufruf, dessen
  Eingabe als JSON-Zahl 16 Ziffern enthält, die sich als Kartennummer lesen, stoppt jetzt die
  Anfrage, auch im Code-Tab von Claude Desktop; in einer Zeichenkette gehen solche Ziffern wie bisher
  durch. Was der Hook nicht sieht und was die tägliche Prüfung nicht ausführt, steht unter [In Claude
  Code](../concepts/restoring-answers/#zahlen-in-einem-tool-aufruf).
- **Eine Anfrage, die das Plugin stoppt, sagt in der Unterhaltung, warum.** Wenn das Plugin für
  Claude Code eine Anfrage stoppt (ein Weg an Latet vorbei, eine Kopie eines Tool-Aufrufs mit einer
  anderen Zahl, ein Wert im Klartext, eine Unterhaltung aus der Zeit vor Latet, ein Latet-Server,
  der fehlgeschlagen ist oder abgelehnt hat, ein Daemon, der nicht geantwortet hat), ist seine
  Meldung jetzt auch der Text der Runde: `claude -p` gibt sie aus, und `--output-format json` legt
  sie in `result`, wo ein solcher Lauf vorher nichts ausgab. Der Lauf endet weiterhin mit `0`, ein
  Skript erkennt eine gestoppte Anfrage also an ihrer Meldung. Die Unterhaltung behält die Meldung
  als Antwort der Runde, und eine spätere Anfrage sendet sie mit dem Verlauf: Die Meldung nennt
  keinen Wert.
- **Ein bereits gesendeter Text gilt nur für seinen Anbieter als gesendet.** Ein Text von Ihnen oder
  von einem Tool, den eine Unterhaltung bereits gesendet hat, geht so hinaus, wie er hinausging, damit
  der Cache des Anbieters hält. Was Latet davon aufbewahrte, nannte keinen Anbieter: Eine Sitzung, die
  von einem lokalen Modell zu einem in der Cloud wechselte, sendete dem Cloud-Anbieter im Klartext
  einen Wert, den Latet inzwischen gelernt hatte, jeder Art, die kein Geheimnis ist. Die Aufzeichnung
  nennt jetzt den Anbieter: Über das Gateway wird ein solcher Text für einen anderen neu maskiert, und
  in Claude Code stoppt eine Unterhaltung, die mit einer anderen Base-URL fortgesetzt wird, bis
  `/clear`, wie ihre Meldungen sagen. Amazon Bedrock und Google Vertex gelten jeweils als ein
  Anbieter, gleich welche Region, welches Konto oder welches Projekt.
- **Der neue Ersatzwert einer Zahl sieht nie wie eine aus, die man von selbst schreibt.** Eine Zahl
  des strikten Datenmodus oder einer Feldregel erhält einen Ersatzwert, der, als Zahl gelesen, nie
  ein Vielfaches von 100, eine Zweierpotenz, eine Jahreszahl von 1900 bis 2100 oder ein bekannter
  Port ist (`2000`, `8080.0`): Ein eigenes `"limit": 2000` oder `"port": 8080` des Modells wird
  dann nie für einen Ersatzwert gehalten und durch einen Wert ersetzt. Von den 9.000 ganzen Zahlen
  mit 4 Ziffern bleiben 8.591 als Ersatzwerte. Bereits gezogene Ersatzwerte bleiben, wie sie sind.
- **Was Latet von den Antworten des Modells aufbewahrt.** Latet merkt sich die Texte des Modells, die
  es wiederhergestellt hat, damit das Modell zurückbekommt, was es geschrieben hat, und jetzt mit
  ihnen die in jedem wiederhergestellten Werte, die einer neuen Unterhaltung gezeigt werden, die einen
  solchen Text sendet, damit dessen Ersatzwerte weiterhin zurückkommen; und über einen
  schlüsselabhängigen Hash jede Zeile mit mindestens 16 Zeichen, die einen zurückgegebenen Wert
  enthielt. Auf einem Server halten sie eine Woche nach ihrer letzten Verwendung (in 0.18 hielten die
  Texte des Modells eine Stunde), innerhalb von je 32 MiB pro Identität
  ([Valkey dimensionieren](../concepts/server-operations/#valkey-dimensionieren)).
- **Vergessen entfernt auch die Markierung des Werts**, mit den Aufzeichnungen der Texte des Modells
  und der Zeilen, die ihn nannten: Nichts vom Wert wird aufbewahrt. Eine Unterhaltung, die
  weitergeht, kann ihn erneut senden, beginnen Sie daher eine neue ([Tresor](../dashboard/#tresor)).
  Für die Agenten, die das Token eines API-Schlüssels bedient, wird eine Antwort des Modells, die den
  Wert nannte, dann als neuer Text gelesen ([was entfernt wird](../applications/forget/#was-entfernt-wird)).
- **Die API für Anwendungen markiert nichts.** Eine Anwendung hat beide Texte: Senden Sie dem Modell
  die maskierten Texte und seine eigenen Antworten zurück, nie die wiederhergestellten ([zweimal
  maskiert, zweimal
  wiederhergestellt](../applications/#zweimal-maskiert-zweimal-wiederhergestellt)). Die Agenten, die
  das Token eines API-Schlüssels über das Gateway bedient, arbeiten wie in 0.18: Nichts, was ihnen
  zurückgegeben wird, wird markiert, und in ihren Tool-Aufrufen wird keine Zahl wieder eingesetzt.
- **Was es kostet.** Latet liest jeden Text, den es sendet, ein weiteres Mal, nach den Werten, die
  es zurückgegeben hat. Gemessen gegen 0.18.1, neben 100.000 zurückgegebenen Werten: Mit
  eingeschaltetem striktem Datenmodus dauert dieses Lesen etwa 48 ms bei einem Tool-Ergebnis von
  1,1 MB mit 24.000 Zahlen, und ein Verlauf von 1.400 Tool-Aufrufen braucht beim ersten Mal das
  1,27-Fache zum Maskieren (13,4 s gegenüber 10,6); mit ausgeschaltetem striktem Datenmodus braucht
  der Verlauf beim ersten Mal das 1,08- bis 1,17-Fache und das Ergebnis das 1,04- bis 1,17-Fache.
  Auf einem Rechner braucht die nächste Anfrage einer Unterhaltung, die Latet liest, während das
  Modell die letzte beantwortet, das 1,03- bis 1,04-Fache, und etwa 30 ms mehr für ein Ergebnis von
  1,1 MB, sobald der Unterhaltung ein Wert gezeigt wurde, den der strikte Datenmodus maskiert. Eine
  fortgesetzte Unterhaltung mit 200 Tool-Aufrufen, neben 3.000 zurückgegebenen Werten, braucht bei
  ihrer ersten Anfrage das 1,12- bis 1,16-Fache (das 1,20- bis 1,33-Fache, sobald der Unterhaltung
  ein Wert gezeigt wurde, den der strikte Datenmodus maskiert), und eine gestreamte Antwort etwa das
  1,15-Fache, für die Zahlen ihrer Tool-Aufrufe. Die 200 Werte einer Antwort zu markieren dauert auf
  einem Rechner etwa 4 ms (7 ms in einem Tresor, der bereits 100.000 markiert hat) und auf einem
  Server mit PostgreSQL 34 ms; die Lesestrukturen von 100.000 markierten Werten belegen etwa 18 MB
  Speicher. Die JSON-Ausgabe eines Tools, die der strikte Datenmodus oder eine Feldregel maskiert,
  geht jetzt so hinaus, wie das Tool sie geschrieben hat, mit ihren Leerzeichen und Zeilenumbrüchen,
  statt kompakt, damit sie vor und nach der Rückgabe eines Werts durch Latet gleich hinausgeht und
  der Cache des Anbieters hält: Eine eingerückte Ausgabe von 1,64 MB geht mit 1,65 MB hinaus, wo sie
  kompakt geschrieben mit 1,03 MB hinausging, etwa 60 % mehr Tokens.
- **Aktualisieren.** Beginnen Sie eine neue Unterhaltung, wo Latet vor dem Update Werte des strikten
  Datenmodus zurückgegeben hat: Sie haben keine Markierung, und eine Unterhaltung, die weitergeht,
  kann sie im Klartext senden. Starten Sie auch Claude Code neu: Eine Sitzung, die offen blieb,
  behält das Plugin, mit dem sie gestartet wurde, und dieses markiert nichts, was Ihnen der Text
  einer Antwort auf dem Bildschirm zeigt. Auf einem Rechner erhält der Tresor nur eine Tabelle dazu,
  und `latet upgrade --to` kehrt wie bisher zu 0.18 zurück: Ein Wert, der dort vergessen wird,
  verliert auch seine Markierung. Auf einem Server ändern sich die
  Tabellen (Migration 022): Legen Sie mit `pg_dump` eine Kopie der Datenbank an, stoppen Sie alle
  Instanzen, führen Sie `latet server migrate` einmal mit 0.19.0 aus und starten Sie sie alle damit;
  ein Server kehrt nur über diese Kopie zu 0.18 zurück. Was 0.18 von den Texten aufbewahrte, die
  eine Unterhaltung gesendet hat, nennt keinen Anbieter und wird als nichts Gesendetes gelesen: Über
  das Gateway wird ein solcher Text neu maskiert, und in Claude Code über das Gateway des Servers
  stoppt eine Unterhaltung, deren Verlauf einen Wert enthält, den Latet nach dem Senden des Texts
  gelernt hat, einmal, bis `/clear`. Siehe
  [Serverbetrieb](../concepts/server-operations/#aktualisieren-und-instanzen-hinzufügen).
- **Eine Unterhaltung, die wegen ihres Verlaufs gestoppt wurde.** Die Meldung, die Claude Code zeigt,
  und die des Dashboards nennen jetzt unter den Ursachen eine Unterhaltung, die mit einer anderen
  Base-URL fortgesetzt wurde.
- **Eine Änderung, die Feldregeln neu anordnet, wartet auf Freigabe, wenn sie ein Feld weniger
  maskiert.** Latet maskiert ein Feld nach der ersten Ihrer Feldregeln, deren Name zum Feld passt,
  zu seinem ganzen Namen oder zu seinem letzten Teil: Steht `customer.*` über `notes`, folgt das
  Feld `customer.notes` der Regel `customer.*`. Bis 0.18.2 wurde eine Änderung nur mit der ersten
  Regel jedes Namens verglichen; eine Regel, die über eine andere Regel für dasselbe Feld
  verschoben wurde, galt daher sofort, auch wenn die Werte dieses Felds danach im Klartext
  hinausgingen (ein Typ, dessen Richtlinie `allow` ist, oder `mask: false`) oder nicht mehr als
  Geheimnis oder nur noch unter einer weniger strengen Richtlinie maskiert wurden. Eine dort
  eingefügte Regel galt ebenfalls sofort, wenn sie die Werte nicht mehr als Geheimnis oder nur noch
  unter einer weniger strengen Richtlinie maskierte (eine, die sie im Klartext ließ, wartete schon
  damals auf Freigabe). Eine solche Änderung wartet jetzt auf Ihre Freigabe, mit dem Grund
  `field rules: changed or removed`, wie jede andere Änderung, die den Schutz verringert.
- **Eine Feldregel, die nur geheim wird, wartet nicht mehr auf Freigabe.** Bis 0.18.2 galt eine
  Änderung, die eine Feldregel mit einem Typ, dessen Richtlinie `allow` ist, geheim macht und sonst
  nichts an ihr ändert, als eine, die mehr im Klartext lässt, und wartete auf Freigabe. Mit Latet
  Enterprise macht die Untergrenze des Unternehmens eine solche Regel geheim, wo sie eines der
  geheimen Felder des Unternehmens nennen kann. Von dem, was Ihre Richtlinien maskieren, lässt die
  Regel nichts zusätzlich im Klartext, und die Änderung gilt jetzt sofort.

## 0.18.2 (2026-12-17)

Latet 0.18.2 korrigiert zwei Wege, auf denen ein Wert im Klartext an den Anbieter gelangen konnte. Die
Tabellen eines Servers bleiben gleich
([Serverbetrieb](../concepts/server-operations/#aktualisieren-und-instanzen-hinzufügen)).

- **Ein Wert nach einem Schlüssel, den eine Feldregel nennt, wird gelesen, wie auch immer er
  geschrieben ist.** Ein `key=value`-Paar wurde nur in einer Folge von zwei oder mehr in einer Zeile
  gelesen, und die abschließende Prüfung las Paare ebenso: Die Ausgabe eines Werkzeugs, die nur
  `pin=580274` enthielt, ging unter einer Regel, die `pin` geheim macht, im Klartext hinaus. Einen
  Schlüssel, den eine Ihrer Feldregeln nennt, geheim oder maskiert, liest Latet jetzt auch allein und
  in den anderen Schreibweisen eines Werts nach einem Schlüssel, etwa `pin = 580274`, `--pin 580274`,
  `pin: 580274` am Zeilenanfang, `os.environ["PIN"] = "580274"`, `<pin>580274</pin>` oder JSON, das in
  einer Zeichenkette steht; die abschließende Prüfung liest dieselben Formen. Ein Text von mehr als
  2.000.000 Zeichen wird ebenfalls nach diesen Schlüsseln durchsucht. Unter einer geheimen Regel kann
  Code, der den Namen des Felds verwendet, als dessen Wert gelesen werden, etwa `string;` in der Zeile
  `password: string;`: Die Seite erklärt, wie man das vermeidet. Siehe
  [Feldregeln](../concepts/production-data/#feldregeln). Gemeldet von
  [@FusionOfFleshAndBone](https://github.com/FusionOfFleshAndBone).
- **Claude Code: Die Zusammenfassung einer Kompaktierung wird maskiert.** Seit Claude Code 2.1.350
  endet die Zusammenfassung, die eine Kompaktierung hinterlässt, mit dem Pfad des Protokolls der
  Sitzung, und dieser enthält Ihren Benutzernamen auf dem Computer. Das Plugin ließ diese
  Zusammenfassung unverändert durch, als eigenen Text des Modells: Die abschließende Prüfung des
  Daemons hielt dann die Runde nach `/compact` an (in einer interaktiven Sitzung jede weitere Runde
  bis `/clear`), und eine zweite Kompaktierung, die den Verlauf in einer eigenen Anfrage sendet,
  schickte den Benutzernamen im Klartext an den Anbieter. Das Plugin maskiert die Zusammenfassung
  jetzt wie den Rest einer Anfrage und hält sie zurück, wenn der Daemon sie nicht maskieren kann.

## 0.18.1 (2026-12-14)

Mit Latet 0.18.1 funktioniert Codex ab 0.174 wieder, und die Version korrigiert, was 0.18.0 hinzugefügt
hat: die Prüfung einer Antwort auf übrig gebliebene Ersatzwerte und das, was eine Freigabe des
Unternehmens festhält. Die Tabellen eines Servers bleiben gleich
([Serverbetrieb](../concepts/server-operations/#aktualisieren-und-instanzen-hinzufügen)).

- **Codex ab 0.174 funktioniert wieder über Latet.** Latet lehnte seit 0.174.0, der Version vom
  04.12.2026, jede Frage ab, die Codex an ein Modell sendete, wegen zweier Header, die es nicht kannte:
  `x-codex-exclude` und `x-codex-exclude-stream-fields`, mit denen Codex den Anbieter bittet, einige
  Felder aus seiner Antwort wegzulassen. Latet entfernt jetzt beide und zählt sie im Dashboard wie die
  anderen Header, die es entfernt. So sendet der Anbieter die ganze Antwort, die Latet liest und prüft.
- **Ein Element einer Antwort ohne ID wird geprüft wie die anderen.** In der Responses API, die Codex
  spricht, gibt ein Anbieter jedem Element seiner Antwort, einer Nachricht oder einem Tool-Aufruf, eine
  ID. Manche OpenAI-kompatiblen Anbieter geben keine oder eine leere, und Latet konnte zwei solche
  Elemente nicht auseinanderhalten: Nach einem, das in Stücken kam, ging eines, das ganz kam, ungeprüft
  hinaus, ebenso eine Nachricht, die erst am Ende der Antwort kam. Eine Stelle darin, an der ein
  Ersatzwert übrig sein kann, wurde nicht gemeldet, und unter `leftovers: hold` erreichte ein
  Tool-Aufruf mit einer solchen Stelle den Agenten, und erst danach schlug die Antwort fehl. Übrig
  bleiben konnte ein Ersatzwert, also ein falscher Wert, nie ein echter. Latet unterscheidet diese
  Elemente jetzt nach ihrem Platz in der Antwort und nach ihrem Inhalt. Unter `hold` stoppt in einer
  Unterhaltung mit einem Ersatzwert ein Element einer gestreamten Antwort ohne ID und ohne Platz
  (`output_index`) die Antwort, weil Latet es nicht prüfen kann: Bei einem Anbieter, der beides nicht
  angibt, stoppt jede solche Antwort, und die passende Regel ist `report`. Auch die Argumente, die ein
  Tool-Aufruf am Ende als Ganzes angibt, werden jetzt geprüft, wenn sie von den in Stücken gesendeten
  abweichen, mit oder ohne ID: Bisher gingen sie ungeprüft hinaus. Siehe [Einen Tool-Aufruf
  anhalten](../concepts/restoring-answers/#einen-tool-aufruf-anhalten).
- **Codex über einen WebSocket: Runden, die fehlschlagen oder angehalten werden.** Eine Runde, die
  mitten in den Argumenten eines Tool-Aufrufs fehlschlug, galt als sauber, obwohl Latet die
  abgebrochenen Argumente nicht prüfen konnte: Mit `leftovers: report`, der Voreinstellung, wird sie
  jetzt als `not-checked` gemeldet. Den Agenten hatte keines dieser Argumente erreicht, denn Latet hält
  sie zurück, bis sie vollständig sind. Die nächste Runde derselben Verbindung konnte danach an ihrem
  Ende gestoppt werden, wegen des Aufrufs, den die fehlgeschlagene Runde offen gelassen hatte: Jetzt
  geht nichts von einer fehlgeschlagenen Runde in die nächste über. Eine Runde, die `leftovers: hold`
  bei ihrem letzten Ereignis stoppte, zählte in den Metriken eines Servers
  (`latet_agent_exchanges_total`) als zwei Austausche; jetzt zählt sie als einer.
- **Das Dashboard nennt beide Gründe, aus denen eine Antwort noch nicht geprüft werden konnte.** Die
  Karte einer deshalb gestoppten Antwort nannte nur ein Upgrade, solange ein Server die Schlüssel seines
  Tresors noch erstellt. Sie nennt jetzt auch die Datenbank des Tresors, die nicht antwortet, und sagt,
  wann ein neuer Versuch hilft.
- **Was eine Freigabe festhält, verrät nicht mehr, wie viele Personen den Teil gesendet haben, mit Latet
  Enterprise.** Seit 0.18.0 hält eine Freigabe des Unternehmens versiegelt fest, was ihre Entscheidung
  geprüft hat, und die Länge des versiegelten Textes verriet jedem, der die Datenbank lesen kann,
  ungefähr, wie viele Personen den neuen Teil gesendet hatten. Alle belegen jetzt dieselbe Größe,
  256 KiB: etwa 134 MiB für 512 Freigaben, die Höchstzahl gleichzeitig geltender Freigaben eines
  Unternehmens (eine abgelaufene oder widerrufene belegt ihren Platz noch 30 Tage). Eine Freigabe, die
  0.18.0 erteilt hat, funktioniert wie bisher und bekommt diese Größe, wenn das Sicherheitsteam sie das
  nächste Mal verlängert. Eine Instanz mit 0.18.0 kann eine Freigabe, die 0.18.1 erteilt oder verlängert
  hat, nicht verlängern (`not-renewable`): Starten Sie jede Instanz mit 0.18.1. Wird eine Freigabe
  verlängert, die seit dem Lesen der Liste entfernt wurde, lautet die Antwort jetzt, dass es sie nicht
  mehr gibt (404), nicht, dass sie sich nicht verlängern lässt (409). Siehe [Zentrale
  Freigaben](../enterprise/approvals/#neu-in-anfragen).
- **Auf einem Server wartet eine kleine Unterhaltung mit Zahlen des strikten Datenmodus auf niemanden.**
  Nach einer Änderung ihrer Werte warteten ihre Antworten hinter den langen Antworten anderer Personen.
  Sie werden jetzt sofort geprüft, wie die jeder anderen kleinen Unterhaltung.

## 0.18.0 (2026-12-12)

Latet 0.18.0 setzt die Ersatzwerte zurück, die ein Modell umgeschrieben hat, auf jedem Weg, und meldet,
wo einer übrig sein kann. Eine für 0.17 geschriebene Anwendung (ein n8n-Node der Version 1,
`latet-client` 0.1.0) bekommt das Wiederherstellen von 0.17, die Ersatzwerte so, wie sie ausgegeben
wurden, und nicht mehr, bis ihr Schlüssel jede Wiederherstellung prüft
(`latet server keys check-every-unmask`) oder sie zu einem Client wechselt, der die Prüfung verlangt.

- **Ersatzwerte, die ein Modell umgeschrieben hat, kommen zurück oder werden gemeldet.** Ein Modell,
  das Ersatzwerte bekommen hat, schreibt sie nicht immer so, wie es sie bekommen hat: Es gruppiert eine
  IBAN anders, lässt bei einer Telefonnummer die Landesvorwahl weg, nennt eine Person nur beim
  Vornamen. Latet setzte einen Ersatzwert nur dort zurück, wo die Antwort ihn so enthielt, wie er
  ausgegeben wurde, also blieben die anderen in der Antwort, wo ein Kunde oder eine Datei sie bekommen
  konnte: ein falscher Wert, nie ein Datenleck, denn der echte Wert hat das Modell nie erreicht. Latet
  setzt einen solchen Ersatzwert jetzt zurück, wo das sicher ist, in der Schreibweise, die das Modell
  gewählt hat, in der Unterhaltung eines Agenten (über das Gateway und das Plugin für Claude Code) und
  in einer geprüften Wiederherstellung der API für Anwendungen, und meldet jede Stelle, an der noch ein
  Ersatzwert übrig sein kann, mit einem einzigen Grund (`ambiguous`, `name-part`, `digits`, `number`,
  `accents`, `translated` oder `not-checked`), nie mit dem Text dort. Auch ein Vor- oder Nachname
  allein, eine Initiale mit dem Nachnamen und die Codes und Beträge des strikten Datenmodus kommen
  zurück, wo die Unterhaltung oder das `shown` der Wiederherstellung diesen Ersatzwert enthält. Was
  nicht erkannt wird: eine Umschreibung, ein Spitzname, eine Zahl in Worten, ein Name in einem anderen
  Alphabet, eine Stadt, die außerhalb einer Tabelle von drei Städten in einer anderen Sprache genannt
  wird, und eine Zahl, die das Modell aus Ersatzwerten berechnet hat. Siehe
  [Antworten wiederherstellen](../concepts/restoring-answers/) mit der Tabelle jedes Falls auf jedem
  Weg.
- **Die API für Anwendungen: eine geprüfte Wiederherstellung, verlangt oder für einen Schlüssel
  eingestellt.** Eine Wiederherstellung wird geprüft, wenn sie `"check": true` oder `shown` sendet (den
  maskierten Text, den das Modell für jeden Text bekommen hat), oder wenn ihr Schlüssel jede
  Wiederherstellung prüft; jede andere wird genau so wiederhergestellt wie unter 0.17, im selben Tempo,
  und liefert nur ihren Text und `restored`. Eine geprüfte Wiederherstellung liefert `unrestored` (die
  Stellen, an denen ein Ersatzwert übrig sein kann), `restored_parts` (jede Stelle, an der ein Teil des
  Namens einer Person allein zurückkam) und, mit `shown`, `shown_mismatch` (ein Text, der einen ganzen
  Ersatzwert enthält, den sein Eintrag nicht enthält, die einzige Art, wie ein falscher Eintrag sichtbar
  wird: Jeder Eintrag muss der maskierte Text seines eigenen Texts sein, sonst kann eine Antwort, die
  einen Kunden nur beim Vornamen nennt, den Vornamen eines anderen Kunden zurückbekommen). Ohne `shown`
  kommen die meisten IBANs und Kartennummern aus einer anderen Schreibweise zurück, eine Telefonnummer,
  eine Umsatzsteuer-Identifikationsnummer oder eine Ausweisnummer nie, und ein Name nur als Ganzes.
  Eine geprüfte Wiederherstellung dauert länger: Mit einem Schlüssel von 200.000 Werten 1.278 Logzeilen
  pro Sekunde gegenüber 2.775 bei einer nicht geprüften, und ein Aufruf mit 100 Antworten mit ihren
  Prompts als `shown` in 362 ms. Ein Aufruf mit 1.000 gewöhnlichen Antworten wird ganz geprüft, allein
  gesendet oder mit ihren Prompts; jenseits dessen, was ein Aufruf nachschlägt, sind die übrigen Texte
  `not-checked`, nie die vorher gelesenen. `latet server keys check-every-unmask KEY on` prüft jede
  Wiederherstellung eines Schlüssels ohne Änderung an der Anwendung, die weiterhin nur den Text und
  `restored` liest; `keys list` kennzeichnet einen solchen Schlüssel, und `key.updated` hält die Änderung
  fest. `apps.unmasked` im Administrationsprotokoll zählt bei einer geprüften Wiederherstellung
  zusätzlich die mit `shown` gesendeten Texte, die aus einer anderen Schreibweise wiederhergestellten
  Werte (`loose`), die allein wiederhergestellten Namensteile, die aufgelisteten Stellen, die Texte
  `not-checked` und die mit `shown_mismatch`. Siehe
  [Die Antwort eines Modells](../applications/#die-antwort-eines-modells).
- **Agenten: gemeldet, und angehalten, wenn Sie es wollen.** In der Unterhaltung eines Agenten gibt
  eine Stelle, an der ein Ersatzwert übrig sein kann, dem Austausch die Markierung *Ersatzwert
  möglicherweise übrig*, nach der **Live** filtert, und der Austausch markiert jede Stelle in der
  Antwort mit ihrem Grund; das SIEM von Latet Enterprise erhält die Stellen nach Grund gezählt
  (`leftovers`) und ein Ereignis `leftover` für eine Tool-Eingabe des Plugins für Claude Code. Die
  Regeln sind auf das zugeschnitten, was Agenten schreiben: Die letzten Ziffern eines Ersatzwerts werden
  ab sechs gemeldet, oder ab vier für eine Kartennummer, eine IBAN oder eine Telefonnummer derselben
  Anfrage nach einer Maske (`**** 4821`) oder nach Wörtern wie `endet auf`, in den fünf Sprachen. Eine
  Antwort, die Latet nicht lesen konnte, in einer Unterhaltung mit einem Ersatzwert, wird als
  `not-checked` gemeldet, nie als sauber durchgelassen. Die neue Regel `leftovers: hold` (Voreinstellung
  `report`) hält außerdem, bevor er ausgeführt wird, einen Tool-Aufruf mit einer Stelle oder mit
  einer Prüfung an, die nicht laufen konnte, und eine Antwort oder ihren Rest, die Latet nicht lesen
  konnte: Claude Code mit dem Plugin verweigert den Aufruf mit den Worten von Latet, und das Modell
  liest sie; Codex zeigt die Runde als fehlgeschlagen und versucht es nicht erneut; die anderen
  Protokolle beenden die Antwort mit einem Fehler, der die Worte trägt. Aufrufe derselben Antwort, die
  vor dem angehaltenen endeten, haben den Agenten bereits erreicht. Fließtext wird nie angehalten. Sie
  wird auf der Seite **Regeln** des Dashboards oder in `config.yaml` eingestellt, für ein Projekt (die
  `latet.yaml` eines Repositorys kann nur anhalten), in einer Regeldatei und mit Latet Enterprise in
  einer Unternehmensvorgabe, die sie sperrt. Siehe
  [Einen Tool-Aufruf anhalten](../concepts/restoring-answers/#einen-tool-aufruf-anhalten).
- **Eine Zahl im JSON eines Tool-Aufrufs bleibt der Ersatzwert und wird gemeldet.** Ein Ersatzwert,
  den das Modell als JSON-Zahl in die Argumente eines Tool-Aufrufs geschrieben hat, kam über das
  Gateway als sein Wert zurück, und das Gateway schickte diesen Wert mit der nächsten Anfrage im
  Klartext an den Anbieter zurück, denn Latet erkennt einen zurückkommenden Tool-Aufruf nur an seinen
  Zeichenketten. Eine solche Zahl bleibt jetzt der Ersatzwert und wird gemeldet (mit `hold`
  angehalten), am Gateway und in einer Tool-Eingabe von Claude Code, wo das Plugin sie ungeprüft an
  das Tool weitergab. Ein Tool, das Beträge oder Telefonnummern als JSON-Zahlen nimmt, bekommt
  den Ersatzwert; ein Betrag des strikten Datenmodus kommt innerhalb einer Zeichenkette weiterhin über
  seinen Wert zurück.
- **Ein gewöhnliches Wort wird nicht mehr als Name wiederhergestellt.** Ein Teil des Ersatzwerts einer
  Person kam überall zurück, wo er als Wort stand: Mit `Marco Rossi`, maskiert als `Luca Gentile`, kam
  eine Antwort, die mit `Gentile cliente` begann, als `Rossi cliente` zurück, und in einer Unterhaltung
  konnte `the Green button` einen echten Nachnamen bekommen. Ein Teil, der ein gewöhnliches Wort der
  fünf Sprachen ist, kommt jetzt nur innerhalb des ganzen Ersatzwerts zurück; allein bleibt er, wie er
  geschrieben ist, als `name-part` gemeldet, wo diese Person im Umfang ist.
- **Ein Vorname, den zwei Personen gemeinsam haben, bleibt der Ersatzwert.** Wo zwei Personen, die der
  Unterhaltung eines Agenten gezeigt wurden, Ersatzwerte mit einem gemeinsamen Namensteil haben (zwei
  Ersatzwerte namens Marco), kam dieser Teil, allein in der Antwort des Modells verwendet, als einer der
  beiden zurück, der zuerst kam. Jetzt bleibt er, wie das Modell ihn geschrieben hat, und wird als
  `ambiguous` gemeldet; jeder vollständige Name kommt weiterhin zurück.
- **Die Domain einer erfundenen Adresse, allein geschrieben, kommt in einer Unterhaltung zurück.** Die
  Unterhaltung eines Agenten, der `marco.rossi@acme.it` gezeigt wurde, ließ die Domain ihres
  Ersatzwerts, allein geschrieben (`siehe margie-6e5a.example`), als Ersatzwert stehen, ohne etwas zu
  sagen, wo die API für Anwendungen `acme.it` zurücksetzte. Jetzt kommt sie zurück, über das Gateway und
  im Plugin; wo der Speicher eines Servers noch nicht sagen kann, welche Domain eine Adresse dem Tresor
  beigebracht hat, werden die Antworten dieser Unterhaltung als `not-checked` gemeldet, bis er es kann.
- **Größere Listen erfundener Namen.** Der Ersatzwert einer Person wird aus 753 italienischen Vornamen
  und 8.135 italienischen Nachnamen (aus Wikidata) und aus 10.000 englischen Vornamen und 10.000
  Nachnamen (von der US Social Security Administration und aus dem US-Zensus 2010) gezogen, wo ein
  Tresor mit vielen Personen immer wieder dieselben wenigen Namen zog. Ein Name, der ein häufiges Wort,
  ein Monat oder ein Wochentag der fünf Sprachen, ein gängiges technisches Wort oder ein Substantiv oder
  Adjektiv der fünf Sprachen ist, bleibt draußen, sodass kein Teil eines neuen Ersatzwerts ein
  gewöhnliches Wort ist. Die Ersatzwerte, die ein Tresor enthält, bleiben. Die Quellen sind in
  `THIRD_PARTY_NOTICES.md` genannt.
- **Die Personen des Tutorials haben einfache Namen**, bei jedem Durchlauf und bei jedem Neu beginnen
  dieselben (Laura Bennett, `laura.bennett@...`).
- **`latet-client` 0.2.0 und die n8n-Nodes 1.1.0.** `latet.unmask(texts, shown=...)` verlangt vom
  Server die Prüfung jedes Texts, sendet die maskierten Texte (`shown` immer benannt), und
  `UnmaskResult` bekommt `unrestored`, eine Liste von `Unrestored(type, entity_class, start, end,
  reason)` (`None` von einem Server vor 0.18.0, der nichts prüft), `restored_parts` und
  `shown_mismatch`. `unmask_runnable` nimmt `{"text": Antwort, "shown": Prompt}`, der Prompt eine
  Zeichenkette, der Wert einer Prompt-Vorlage oder eine Nachricht, und gibt mit `result=True` das ganze
  `UnmaskResult` zurück ([RAG](../applications/rag/)). Eine Zuordnung oder eine Menge als Texte wird
  abgelehnt (`TypeError`), denn ihre Reihenfolge ist nicht die der Ergebnisse; `forget` nimmt weiterhin
  eine Menge oder die Schlüssel einer Zuordnung, wie 0.1.0. Die
  n8n-Nodes bekommen die Node-Version 2, die jeder neue Node erhält: Unmask verlangt die Prüfung, nimmt
  einen Masked Text und schickt ein Item, das einen Ersatzwert enthalten kann, an einen zweiten Ausgang,
  Needs Review, oder markiert es, oder hält den Workflow an (If a Fake May Be Left); es lehnt einen
  Masked Text ab, der ein anderes Item liest (`.first()`, `.last()`, jedes `.all(` eines anderen Nodes), außer One Masked Text for All
  Items ist eingeschaltet, schickt Items mit verschiedenen Texten, die einen Masked Text teilen, an
  Needs Review (`sharedMaskedText`), zählt die allein wiederhergestellten Namensteile (`restoredParts`,
  und A Name Used Alone, um sie prüfen zu lassen) und sendet 100 Items pro Aufruf, wenn Batch Size
  nicht gesetzt ist. Unmask in der Node-Version 2 braucht Latet 0.18.0 oder später; Nodes der Version 1
  arbeiten wie bisher, bis auf die Korrektur von Continue On Fail, die ein fehlgeschlagenes Item in
  jeder Operation nur mit `error` weitergibt ([n8n](../applications/n8n/), wo auch steht, wo die
  Ersatzwerte aufbewahrt werden).
- **Ein Server: Die Tabellen ändern sich.** Migration 020 fügt eine Tabelle für die kompakten Schlüssel
  der Tresore hinzu, die schlüsselabhängigen Hashes der Buchstaben und Ziffern eines Ersatzwerts und
  seines Werts, der nationalen Nummer einer Telefonnummer und der Wörter der Ersatzwerte von Personen,
  jeder mit seinem Fingerabdruck ([was der Server speichert](../concepts/server/#was-der-server-speichert)),
  und baut beim Laufen einen Index der Einträge jedes Tresors nach Typ auf: etwa 5 s für 2 Millionen
  Einträge, 10 bis 25 s für 10 Millionen, 1 bis 2 Minuten auf langsamen Festplatten. Migration 021 gibt
  jedem API-Schlüssel die Einstellung `check_every_unmask`, ausgeschaltet. Migration 704 fügt eine
  Spalte hinzu, in der jede Freigabe des Unternehmens versiegelt und getrennt von der Freigabe
  festhält, was ihre Entscheidung geprüft hat: Eine Verlängerung liest es, ein Lesen der Freigaben
  nie. Jeder Server wendet sie an, mit oder ohne Lizenz. Erstellen Sie mit `pg_dump`
  eine Kopie der Datenbank, halten Sie jede Instanz an, führen Sie `latet server migrate` einmal mit
  0.18.0 aus und starten Sie alle damit
  ([Serverbetrieb](../concepts/server-operations/#aktualisieren-und-instanzen-hinzufügen)): Eine
  Instanz einer früheren Version schreibt keine kompakten Schlüssel für die Werte, die sie speichert,
  und legt keine für die Ersatzwerte still, die sie vergisst oder neu vergibt. Nach dem Start werden die
  kompakten Schlüssel jedes Tresors einmal im Hintergrund erstellt; bis die eines Schlüssels erstellt
  sind, wird jeder Text, den seine Wiederherstellung prüft, mit `not-checked` beantwortet; und bis die
  eines Tresors erstellt sind, wird jede Antwort in einer Unterhaltung eines Agenten dieses Bereichs,
  die einen Ersatzwert einer Telefonnummer, einer IBAN, einer Karte, einer USt-IdNr. oder einer
  Ausweisnummer enthält, als `not-checked` gemeldet und mit `leftovers: hold` angehalten. Eine Instanz
  erstellt sie Tresor für Tresor, den einer wartenden Person vor dem eines wartenden API-Schlüssels (ein
  schon laufender Auftrag endet zuerst): Setzen Sie ein
  gesperrtes `hold` erst, wenn die ersten erstellt sind, oder rechnen Sie bis dahin mit solchen Stopps.
  Die
  Fingerabdrücke der kompakten Schlüssel zählen in den 16.777.216 Fingerabdrücken eines Index mit (eine
  Telefonnummer bis zu vier, eine IBAN oder eine Kartennummer zwei, eine Person zwei oder drei); ein
  Tresor, dessen Wörter passen und dessen kompakte Schlüssel nicht, behält einen Index seiner Wörter und
  schlägt seine kompakten Schlüssel in PostgreSQL nach. Eine Datenbank, die die Migration 020 aus einem
  vor dieser Version erstellten Build des Repositorys ausgeführt hat, muss neu angelegt werden: Diese
  Migration hat sich geändert. Ein vor 0.18.0 stillgelegter Ersatzwert (sein Wert vergessen oder der
  Ersatzwert neu vergeben) hat keine kompakten Schlüssel, ein später gezogener Ersatzwert kann also
  dieselben Buchstaben und Ziffern haben. So geschrieben, wie er war, wird der alte Ersatzwert nie
  wiederhergestellt; anders gegliedert, in einem alten Text, könnte er als der Wert des neueren
  Ersatzwerts zurückkommen. Dazu braucht es eine IBAN oder eine Kartennummer mit mindestens 12 gezogenen
  Zeichen, deren neuerer Ersatzwert sie gemeinsam hat, mit einer Wahrscheinlichkeit von etwa eins zu
  10<sup>12</sup>, oder einen neueren Ersatzwert, den das `shown` des Aufrufs enthält: Das ist das
  Risiko, das bleibt.
- **Was es einen Agenten kostet.** Eine gestreamte Antwort wiederherzustellen dauert so lange wie unter
  0.17 (1,01-mal, eine Unterhaltung mit 1.000 Werten, davon 300 Telefonnummern, IBANs, Kartennummern
  und Ausweisnummern). Langsamer: das erste Beurteilen der Ersatzwerte dieser Arten einer Unterhaltung,
  etwa 15 ms für 300 neue, davon etwa 6 ms, um jede Telefonnummer einmal pro Prozess zu lesen; wenn
  sich der Tresor zwischen einer Anfrage und ihrer Antwort geändert hat, werden die Wiederherstellungen
  neu erstellt, sodass der Stream dieser Antwort 1,1-mal so lange dauert, das Wiederherstellen des
  Plugins 1,45-mal, und der Schritt der Anfrage, der sie erstellt, etwa 30 ms länger bei 1.000 Werten.
  Eine Unterhaltung mit 1.000 Werten hält etwa 3,9 MB an Wiederherstellungen im Speicher, außerhalb
  eines Servers für höchstens 16 Unterhaltungen. Jede Antwort auf Stellen zu prüfen, an denen ein
  Ersatzwert übrig sein kann, was standardmäßig geschieht, kostet etwa 2,4 ms für je 10 KB der Antwort:
  Mit der Prüfung dauert eine gestreamte Antwort 1,26-mal so lange wie unter 0.17, das Wiederherstellen
  des Plugins 2,25-mal.
- **Das Sicherheitsteam verlängert die Freigaben des Unternehmens, mit Latet Enterprise.** Eine
  Freigabe für etwas Neues gilt 90 Tage, und niemand konnte sie verlängern: An ihrem letzten Tag
  hielt jeder viel genutzte Teil alle auf einmal an, bis über eine neue Karte entschieden war.
  *Verlängern* unter *Vom Sicherheitsteam freigegeben* erteilt eine geltende Freigabe jetzt ab
  diesem Zeitpunkt erneut für 90 Tage, so wie eine Freigabe erteilt wird: durch eine Person der
  Rolle Sicherheit, solange zentrale Freigaben eingeschaltet sind, und nach der Regel für
  Anfragende. Eine Verlängerung wird zweimal nach dieser Regel geprüft und muss beide Prüfungen
  bestehen: anhand dessen, was die Freigabe von ihrer Entscheidung festhält (wer den Teil gesendet
  hatte und wer jeden API-Schlüssel darunter damals steuerte), und so, wie die Dinge jetzt stehen.
  Eine Freigabe, die 0.17.0 oder früher erteilt hat, hält davon nichts fest, ebenso wenig eine,
  deren Teil etwa tausend Personen oder mehr gesendet haben: Niemand verlängert sie
  (`not-renewable`), und sobald sie endet, öffnet die nächste Anfrage, die enthält, was sie
  durchließ, eine neue Karte. Die Liste markiert jede Freigabe, die innerhalb von 7 Tagen endet, und
  sagt, wie viele es sind. Eine Verlängerung steht im Administrationsprotokoll als
  `approval.new_part` mit der Entscheidung `renew`. Verlängert eine Person ihre eigene Freigabe für
  etwas Neues, wird das jetzt abgelehnt, wenn die Freigabe inzwischen widerrufen wurde, wie beim
  Sicherheitsteam: Vorher verlängerte es die widerrufene Freigabe. Siehe [Zentrale
  Freigaben](../enterprise/approvals/#neu-in-anfragen).
- **Schlüssel, die niemand steuert, zählen zusammen als eine Person, mit Latet Enterprise.** Unter
  zentralen Freigaben gibt jemand aus dem Sicherheitsteam, der einen neuen Teil gesendet hat, ihn
  nur dann für alle frei, wenn ihn auch zwei andere Personen gesendet haben. Die Administration
  konnte API-Schlüssel anlegen, die niemand steuert, und ihre Tokens weitergeben: Jemand aus dem
  Sicherheitsteam mit den Tokens zweier solcher Schlüssel zählte als drei Personen und gab allein
  frei, was er selbst gesendet hatte. API-Schlüssel, die jetzt niemand steuert und auch niemand
  steuerte, als sie den Teil sendeten, und inzwischen gelöschte Personen zählen jetzt alle zusammen
  als eine einzige weitere Person, wie viele von ihnen ihn auch gesendet haben. Siehe [Wer
  entscheiden darf](../enterprise/approvals/#wer-entscheiden-darf).
- **Eine Karte, über die niemand entscheidet, endet nach 30 Tagen.** Eine Karte für etwas Neues
  wartete, bis jemand über sie entschied oder eine neuere sie verdrängte: Eine unentschiedene Karte
  des Unternehmens behielt den Text der anfragenden Person und einen der 512 Plätze des Unternehmens
  noch lange nach der letzten Anfrage, die sie enthielt, und auf einem Rechner warnte `latet doctor`
  weiter. Jetzt endet eine Karte von selbst 30 Tage nach ihrer Öffnung, ob sie einer Person, einem
  API-Schlüssel oder dem Unternehmen gehört, und gibt nichts frei: Die nächste Anfrage, die enthält,
  was sie festhielt, öffnet eine neue Karte, eine der 12 der Stunde. Eine ältere Karte endet mit dem
  Upgrade. Die 30 Tage einer Karte, die eines abgelehnten Teils und die der Aufzeichnung, wer
  welchen neuen Teil gesendet hat, werden als verstrichene Zeit gezählt, sodass keine bei der
  Zeitumstellung eine Stunde zu früh oder zu spät endet. Siehe [Freigeben, was neu
  ist](../getting-started/upgrading-to-0-11/#freigeben-was-neu-ist).
- **12 neue Karten pro Stunde auf allen Instanzen eines Servers zusammen.** Eine Person oder ein
  API-Schlüssel öffnet höchstens 12 neue Karten pro Stunde, doch jede Instanz eines Servers zählte
  für sich: Auf einer Instanz abgelehnte Karten, ein Neustart oder ein Bereich, der im Leerlauf
  geschlossen wurde, ließen in derselben Stunde 12 weitere zu. Jetzt gibt es eine einzige Zählung
  für den ganzen Server, in Valkey unter einem schlüsselabhängigen Hash, der niemanden nennt.
  Antwortet Valkey nicht innerhalb einer halben Sekunde, zählt jede Instanz für die nächsten 30
  Sekunden für sich, wie es die Grenzen für Anmeldeversuche tun.
- **Die Freigabe eines deaktivierten API-Schlüssels wird widerrufen, ohne den Schlüssel zu
  aktivieren.** `latet server new-parts revoke` lehnte die Freigabe eines deaktivierten Schlüssels
  ab, bis der Schlüssel wieder aktiviert war, und ab diesem Moment ließ die Freigabe seine Anfragen
  durch, bis sie widerrufen wurde. Jetzt widerruft es sie, während der Schlüssel deaktiviert bleibt.
  Einen Schlüssel zu deaktivieren lässt seine Freigaben weiterhin, wie sie sind. Siehe
  [Serveradministration](../reference/server-administration/#neues-in-den-anfragen-eines-api-schlüssels).
- **Eine Gruppe, die SCIM überträgt, wird mit ihrer ID angegeben, mit Latet Enterprise.** Ein
  SCIM-Token benennt seine Gruppen, wie es will, auch nach der E-Mail-Adresse oder dem Namen einer
  Person. Eines, das Alices E-Mail-Adresse woandershin verschoben hatte, konnte eine eigene Gruppe
  danach benennen, und `latet server roles grant alice.rossi@acme.com admin` gab die Rolle dann
  dieser Gruppe. `latet server roles` und `latet server controllers` nehmen eine von SCIM
  übertragene Gruppe jetzt nur mit ihrer ID an (`latet server groups list` zeigt sie) und lehnen
  ihren Namen ab; eine von Hand oder für die Anmeldeeinstellungen angelegte Gruppe wird weiter mit
  ihrem Namen angegeben. Ein Name in der Form der ID einer Person (`u_…`) bezeichnet nur diese
  Person, und keine Gruppe darf ihn tragen: Die Änderung von SCIM wird abgelehnt, ebenso das nächste
  Speichern von Anmeldeeinstellungen, die eine Gruppe des Anbieters einer solchen Gruppe zuordnen.
  Jedes `latet` vor 0.18.0 findet eine solche Gruppe schon auf dem Rechner der Administration über
  ihren Namen, wo der Server das nicht ablehnen kann: Aktualisieren Sie `latet` auf den Rechnern,
  von denen aus die Administration es verwendet. Siehe [Anmeldung, Gruppen und
  Rollen](../enterprise/sign-in/#der-erste-administrator).
- **Die tägliche Prüfung neuer Agentenversionen eröffnet Issues.** Die Prüfung, die jeden Tag die
  neuesten Versionen von Claude Code und Codex durch Latet laufen lässt, schlug bei allem Neuen
  gleich fehl, und nur die E-Mail über einen fehlgeschlagenen Lauf sagte es jemandem. Jetzt teilt
  sie, was sie findet, in drei Klassen: was eine Person aufhält (eine Ablehnung, ein Agent, der
  abgestürzt ist oder hängt, und auf einer veröffentlichten Version etwas Neues, das auf eine
  Freigabe wartet), was die Prüfung nicht sehen konnte, und Neues einer noch nicht veröffentlichten
  Version; die ersten beiden lassen den Lauf fehlschlagen, Neues nicht. Neben dem Body jeder Anfrage
  liest sie auch Methode, Pfad, URL-Parameter und Header, wie das Gateway. Ein zweiter Job, der
  keinen Code der Agenten ausführt, eröffnet für jede Agentenfamilie, die bricht, ein GitHub-Issue
  mit dem Label `agent-drift`, kommentiert es, wenn sich das ändert, und schließt es, sobald die
  Familie wieder funktioniert, und eines für Neues, jeden neuen Namen einmal; neue Issues werden dem
  Konto zugewiesen, das die Repository-Variable `AGENT_DRIFT_ASSIGNEE` nennt.
- **Releases werden ohne Cache gebaut.** Das Release und die Dokumentationsseite stellen keinen
  Cache wieder her, und jede Action des Releases und der täglichen Prüfung läuft über ihren Commit,
  damit nichts, was die tägliche Prüfung ausführt, das erreichen kann, was ein Release baut.

## 0.17.0 (2026-12-06)

- **Wer einen neuen Teil gesendet hat, wird 30 Tage lang festgehalten, mit Latet Enterprise.** Mit
  zentralen Freigaben gibt eine Person des Sicherheitsteams, die einen neuen Teil gesendet hat, ihn
  erst für alle frei, wenn zwei weitere Personen ihn ebenfalls gesendet haben. Latet zählte die
  Anfragenden eines Teils anhand dessen, was es von dem Teil aufbewahrte: Wer eine Karte hatte, die
  abgelehnt oder als älteste verworfen wurde, oder eine Anfrage, die abgelehnt wurde, bevor sich
  eine Karte öffnete, wurde nicht gezählt, und so konnte eine Person des Sicherheitsteams allein
  freigeben, was sie gesendet hatte. Jetzt führt Latet Enterprise eine Aufzeichnung darüber, wer
  welchen neuen Teil gesendet hat, bis 30 Tage nach der letzten seiner Anfragen, die Latet wegen
  dieses Teils zurückgehalten oder mit einer Freigabe nur für diese Person oder diesen Schlüssel
  durchgelassen hat, was auch immer aus seiner Karte wurde, und die Regel liest sie. Die
  Aufzeichnung enthält keinen Wert und keinen Feldnamen, nur schlüsselabhängige Hashes davon, und
  niemand sieht sie. Für einen API-Schlüssel hält sie auch fest, wer ihn damals steuerte: Für diese
  Personen bleibt der Schlüssel ihr eigener, wenn sie entscheiden, auch wenn sie ihn nicht mehr
  steuern oder er gelöscht wird, und ein Schlüssel, den niemand mehr steuert, zählt unter den
  anderen Personen als die, die ihn damals steuerten. Wer mit seinen Anfragen in 30 Tagen mehr als
  1.024 verschiedene neue Teile sendet, zählt für jeden weiteren so, als hätte er jeden Wert seines
  Felds gesendet, und jenseits von 1.024 Feldern auch so, als hätte er jeden Teil gesendet, bis 30
  Tage nach der letzten dieser Anfragen: Seine Aufzeichnung schließt sich, und das
  Administrationsprotokoll hält das fest (`approval.new_part.met_full`). Ein Feld oder eine
  geschlossene Aufzeichnung dient nur dazu, die entscheidende Person unter den Anfragenden eines
  Teils zu finden, und macht niemanden zu einer der zwei anderen Personen für einen Teil, den er
  nicht gesendet hat. Die Administration öffnet eine Aufzeichnung, die geschlossen ist oder eine
  Grenze erreicht hat, mit `latet server approvals reopen PERSON_OR_KEY` wieder, und jedes
  Wiederöffnen steht im Administrationsprotokoll (`approval.new_part.met_reopened`): Eine
  geschlossene Aufzeichnung endet innerhalb von 25 Stunden, und beide Grenzen zählen neu die Teile
  und Felder, die seit dem Wiederöffnen gesendet werden, auch alte, die erneut gesendet werden,
  während das vorher Gesendete weiter zählt, bis es verfällt. Die Tabellen eines Servers ändern
  sich, mit oder ohne Lizenz: Erstellen Sie mit `pg_dump` eine Kopie der Datenbank, halten Sie jede
  Instanz an, führen Sie `latet server migrate` einmal mit 0.17.0 aus und starten Sie alle damit
  ([Serverbetrieb](../concepts/server-operations/#aktualisieren-und-instanzen-hinzufügen)). Siehe
  [Zentrale Freigaben](../enterprise/approvals/#wer-entscheiden-darf).

## 0.16.1 (2026-12-03)

- **Claude Code und Codex hinter einem Gateway, das das Modell eines anderen Anbieters bereitstellt.**
  Ein Gateway wie free-claude-code, das einem Agenten das Modell eines OpenAI-kompatiblen Anbieters
  bereitstellt (NVIDIA NIM, Mistral, ein Server mit vLLM oder llama.cpp), reicht die ID, die dieser
  Anbieter jedem Werkzeugaufruf gegeben hat, unverändert weiter. Latet kannte diese IDs
  (`chatcmpl-tool-…`, `functions.Bash:0`, die neun Buchstaben und Ziffern von Mistral, die 32 von
  llama.cpp) nur bei Chat Completions: Sobald das Modell ein Werkzeug aufgerufen hatte, wurde jede
  weitere Anfrage der Sitzung abgelehnt (`request body refused (correlation identifier)`), und keine
  Anfrageausnahme konnte sie durchlassen. Jetzt gehen sie auch bei den Protokollen von Claude Code und
  Codex durch, die von Kimi K2 auch beim Protokoll von Gemini CLI, und werden wie bisher gelesen und
  geprüft. Ebenso geht die eigene ID des Gateways durch (`tool_` und eine UUID), die es einem Aufruf
  gibt, wenn der Anbieter keine oder eine schon benutzte gibt: Sie wartete unter `ask` auf eine
  Freigabe und wurde unter `refuse` abgelehnt.

## 0.16.0 (2026-12-02)

Latet 0.16.0 hält eine Anfrage, die etwas enthält, das Latet noch nicht kennt, an, bis Sie sie im Dashboard freigeben,
und das Update stellt jede Installation auf diese neue Voreinstellung um: Lesen Sie **Auf 0.16.0 aktualisieren**, den
ersten Punkt dieser Liste, bevor Sie aktualisieren.

- **Auf 0.16.0 aktualisieren.**
  - **Neue Elemente und Werte warten auf Ihre Freigabe: Jede Installation mit `check` wird auf `ask` umgestellt.** Die
    neue Voreinstellung, `unknown_members: ask`, hält eine Anfrage, die etwas enthält, das Latet noch nicht kennt, an,
    bis Sie sie freigeben. Das Update stellt alle Einstellungen mit `check` auf `ask` um, auf einem Rechner wie auf
    einem Server, ohne Freigabe, da ein von Ihnen gewähltes `check` und die Voreinstellung von 0.15 gleich aussehen;
    Einstellungen mit `refuse` behalten diesen Wert. Wenn ein Agent zum ersten Mal etwas Neues sendet (einen neuen Wert
    wie einen Effort, eine ID in einer neuen Form, ein neues Modell, ein Feld, das kein Anfrageprofil nennt, auch die
    neuen Textfelder von Claude Code), wartet seine Anfrage, der Agent sagt, dass nichts gesendet wurde und wo Sie
    nachsehen, und seine Karte wartet unter **Freigaben**. Damit neue Elemente und Werte nach der Prüfung durchgehen,
    wie in 0.15, setzen Sie `unknown_members: check`, in `config.yaml` oder unter *Neue Elemente in Anfragen* auf der
    Seite **Regeln**: eine Änderung, die den Schutz verringert und auf Ihre Freigabe wartet. Eine `config.yaml`, die
    außerhalb von Latet geschrieben wird (eine Vorlage, eine Datei, die ein Container einbindet), und `check` setzt,
    setzt auch `settings_revision: 1`, sonst stellt Latet sie beim Start auf `ask` um. `latet doctor` sagt es einmal
    nach dem Update.
  - **Ein Server: Die Tabellen ändern sich.** 0.16.0 fügt die Tabellen der Karten und Freigaben hinzu: Erstellen Sie
    mit `pg_dump` eine Kopie der Datenbank, halten Sie jede Instanz an, führen Sie `latet server migrate` einmal mit
    0.16.0 aus und starten Sie alle damit
    ([Serverbetrieb](../concepts/server-operations/#aktualisieren-und-instanzen-hinzufügen)). `latet server status`
    nennt jede Instanz einer früheren Version, die `ask` nicht lesen kann: Halten Sie sie an und starten Sie sie mit
    0.16.0. Der erste Start schreibt einen Eintrag `setting.defaulted` ins Administrationsprotokoll, mit dem Wert
    `ask`. Jede Person entscheidet über die Karten ihrer eigenen Anfragen in ihrem Dashboard; die eines
    API-Schlüssels gehen an die Personen, die ihn steuern, oder an die Administration (`latet server new-parts`).
  - **Mit Latet Enterprise und zentralen Freigaben gehen die Karten an das Sicherheitsteam,** einschließlich der Werte:
    Das Sicherheitsteam sieht, was Anfragen enthielten, etwa den Namen eines neuen Modells, mit den Schutzvorkehrungen
    der Texte des Live-Prüfers. Informieren Sie die Personen vorher: Jede erfährt es in ihrem Dashboard
    ([Zentrale Freigaben](../enterprise/approvals/#neu-in-anfragen)).
  - **`refuse` lehnt jetzt die neuen Textfelder von Claude Code ab.** Unter `unknown_members: refuse` wird ein Textfeld,
    das kein Anfrageprofil nennt, bei einer Anfrage, die Latet nur prüft (Claude Code, Bedrock, Vertex), das in 0.15
    nach der Prüfung durchging, abgelehnt, damit `refuse` nichts durchlässt, was `ask` anhält. Ein Unternehmen mit
    `refuse` verliert Claude Code bei dessen nächstem neuen Textfeld, bis eine Version von Latet es nennt: Setzen Sie
    `ask`, um solche Felder stattdessen freizugeben.
  - **Die Rückkehr** von 0.16.0 zu einer früheren Version: Setzen Sie vorher `unknown_members` auf `check` oder `refuse`
    und bei einem Projekt mit `ask` auf `refuse`. Eine frühere Version kann `ask` nicht lesen: Steht dieser Wert in
    `config.yaml`, startet sie nicht, und aus der `latet.yaml` eines Repositorys lässt sie ihn weg. Ein Server kehrt
    zurück, indem er die vor dem Update erstellte Kopie seiner Datenbank wiederherstellt, die seine Einstellungen so
    enthält, wie sie damals waren.
- **Was eine neue Version eines Agenten sendet, im Dashboard freigegeben.** Eine neue Version eines Agenten hörte hinter
  Latet jedes Mal auf zu funktionieren, wenn sie einen Wert, eine Form von ID oder ein Modell sendete, das die Listen
  von Latet nicht enthielten, bis eine Version von Latet es nannte: viermal in drei Wochen. Jetzt liest Latet es, wie es
  ein Element liest, das kein Anfrageprofil nennt, mit jedem Detektor, und unter `ask` wartet die Anfrage: Eine Karte
  unter **Freigaben**, bei *Neu in Anfragen*, zeigt jedes neue Ding, seine Stelle in der Anfrage und was gesendet wurde
  (einen Wert aus kleingeschriebenen Wörtern so, wie er ist, eine ID mit ihrer Form, alles andere mit Art und Länge),
  und wie viele Personen und Anfragen es gesendet haben. *Freigeben* lässt genau das durch, für dieses Ziel und dieses
  Anfrageprofil, über HTTP und in einer Runde von Codex über WebSocket, höchstens 90 Tage lang, bei jeder Anfrage
  gelesen und geprüft; *Ablehnen* lehnt es für 30 Tage ab. **Geschützte Agenten** führt die Freigaben auf, mit
  *Widerrufen* und *Verlängern*, und ein Austausch, der mit einer davon durchging, sagt *ein neuer Wert, den Sie
  freigegeben haben*. Ein Wert, den ein Detektor findet, ist nie freigebbar. Über eine Karte wird nur im Dashboard
  entschieden, über die eines API-Schlüssels, solange sie auf die Administration wartet, auch mit `latet server
  new-parts`, das in einem Agenten die Ausführung verweigert; nie mit dem Startschlüssel eines Agenten, und die Worte an
  den Agenten nennen keinen Befehl. Was in jedem Modus geschlossen bleibt, braucht weiterhin eine Version: der Typ eines
  Elements und die Rolle einer Nachricht, die Werte, die ändern, wie Daten behandelt werden, gespeicherte Ressourcen,
  neue Modellfamilien und die Modelle eines Kontos, und ebenso eine ID oder ein Cache-Schlüssel, deren Form Latet nicht
  benennen kann, etwa ein Cache-Schlüssel, den Codex aus einem neuen Wort, einem Doppelpunkt und einer UUID bildet, oder
  eine neue datierte Form wie die Sitzungs-IDs von Hermes Agent. Unter `check` geht ein neuer Wert nach der Prüfung
  durch, außer einem neuen Modell, das wartet. Das Dashboard zeichnet diese Anfragen als `body-new-parts-waiting`,
  `body-new-part-refused` und `body-new-parts-limit` auf, und die unter `refuse` abgelehnten als `body-new-value`,
  `body-new-id`, `body-new-cache-key`, `body-new-model` und `envelope-new-model`. Wo sich keine Karte öffnen lässt,
  sagen die Worte an den Agenten, warum und was hilft: eine Stunde Warten nach 12 neuen Karten, Entscheidungen, solange
  zu viele warten, oder kleinere Anfragen statt einer mit mehr als 64 neuen Dingen. `latet doctor` und `latet server
  status` nennen, wie viele Karten warten. Siehe [Neue Elemente und
  Werte](../getting-started/upgrading-to-0-11/#neue-elemente-und-werte).
- **Jeder Text in einem neuen Feld, einmal freigegeben.** Neben einem neuen Feld, dessen Wert ein Text ist, bietet eine
  Karte *Jeden Text hier freigeben* an, sodass ein Feld, dessen kurzer Wert sich mit jeder Anfrage ändert (`"ab12cd34"`,
  `"turn-12"`), ein einziges Mal freigegeben wird, nicht Wert für Wert bis zu den 12 neuen Karten einer Stunde: Von da
  an geht an dieser Stelle jeder Text durch, für dieses Ziel und dieses Anfrageprofil, wie unter einer von Hand
  geschriebenen Ausnahme vom Typ `string`, und jeder Detektor liest trotzdem jeden Wert bei jeder Anfrage. Es wird auf
  der Karte einer Person, der eines API-Schlüssels (`latet server new-parts approve --any-text`) und auf einer Karte des
  Unternehmens angeboten, nie für einen neuen Wert eines Felds, das Latet kennt, eine ID, einen Cache-Schlüssel oder ein
  Modell. Die Freigabe bewahrt keinen Wert auf, wird als *Jeder Text* aufgeführt, und ihr Eintrag im
  Administrationsprotokoll nennt `any_text`. Ein Wort, das kein Detektor erkennt, verlässt dieses Feld dann, ohne dass
  jemand es gesehen hat, wie [Sicherheit](../security/) sagt.
- **Eine einzige Freigabe für alle, mit Latet Enterprise.** Auf einem Server mit zentralen Freigaben entscheidet das
  Sicherheitsteam über die Karten jeder Person und jedes API-Schlüssels, und eine einzige Freigabe lässt sie alle durch,
  für dieses Ziel und dieses Anfrageprofil. Eine Person des Teams gibt etwas, das sie selbst gesendet hat, erst frei,
  wenn zwei weitere Personen es ebenfalls gesendet haben. Die Liste zeigt Arten, Stellen und Zahlen; die Werte einer
  Karte öffnen sich nur für die Rolle Sicherheit, in einer Sitzung der Unternehmensanmeldung, und das Öffnen wird zuerst
  im Administrationsprotokoll festgehalten, höchstens einmal pro Stunde für jede entscheidende Person und jede Karte.
  Eine Person kann eine Freigabe des Unternehmens für sich ablehnen; nur das Sicherheitsteam widerruft sie für alle.
  Siehe [Zentrale Freigaben](../enterprise/approvals/#neu-in-anfragen).
- **Neues in den Anfragen eines API-Schlüssels, von der Administration entschieden.** `latet server new-parts` listet
  die Karten der API-Schlüssel auf, die auf die Administration warten, nach Arten, Stellen und Zahlen, entscheidet über
  sie ganz oder Teil für Teil, listet die Freigaben der Schlüssel auf und widerruft sie. Freigeben und Widerrufen
  stehen im Administrationsprotokoll, `approval.new_part` und `approval.new_part.revoked`, nie ein Wert. Siehe
  [Serveradministration](../reference/server-administration/#neues-in-den-anfragen-eines-api-schlüssels).
- **Eine Version, die lernt, was Sie freigegeben haben.** Wenn eine Version von Latet etwas deklariert, das vorher
  freigegeben werden musste, führt ihr erster Start jede Freigabe genau dieses Dings als *Latet jetzt bekannt*: Sie
  lässt nichts mehr durch, da Latet es nun kennt, und verschwindet 30 Tage später aus der Liste. Auf einem Server wird
  jede im Administrationsprotokoll als `approval.new_part.declared` festgehalten.
- **Die tägliche Prüfung neuer Agentenversionen listet neue Werte auf.** Neben den Elementen, die kein Anfrageprofil
  nennt, listet sie die neuen Werte, Formen von ID und Cache-Schlüssel und Modelle auf, auf die sie trifft, mit dem,
  was eine Karte davon zeigen würde, und schlägt bei jedem davon fehl.
- **Codex 0.172 funktioniert wieder über Latet.** Latet lehnte jede Anfrage von Codex 0.172.0, der
  Version vom 24.11.2026, und der 0.171.0 davor ab. Codex gibt jetzt jedem Element, das es sendet,
  eine eigene ID (`at_…`, `ctco_…`); es fragt standardmäßig nach `gpt-6.2-sol`, einem Modell seiner
  eigenen Liste, das Latet nicht kannte, so wenig wie `gpt-6.1-terra`, `gpt-5.6-luna` und die
  übrigen dieser Liste; und es sendet die ID zurück, die OpenAI dem Aufruf eines Tools mit freier
  Eingabe gibt (`ctc_…`). Diese gehen jetzt durch, gelesen und geprüft wie bisher. Die
  Anfrageprofile nennen jetzt auch `reasoning.context` von Codex und `thinking.display` in Claude
  Code, das Claude Code bei jeder Anfrage sendet, sodass keines von beiden auf eine Freigabe wartet,
  und `thinking.type: between_tools` in Claude Code, das Latet ablehnte, geht jetzt durch; ein Wert,
  den eine spätere Version `reasoning.context` oder `thinking.display` hinzufügt, ist ein neuer
  Wert, der wie oben im Dashboard freigegeben wird.

## 0.15.2 (2026-11-24)

- **`unknown_members: check` in einem Projekt hält Latet nicht mehr an.** Ein Projekt kann nur
  `unknown_members: refuse` setzen, und ein von Hand geschriebenes `check` im Eintrag eines Projekts
  unter `projects` in `config.yaml` machte die ganze Datei ungültig: Latet startete nicht, und
  `latet reload` schlug fehl. Jetzt wird es ausgelassen, und `latet reload` und das Log des Daemons
  nennen den Eintrag; der Rest der Datei gilt, und das Projekt folgt Ihrem eigenen
  `unknown_members`, wie ohne diese Zeile.

- **Eine von SCIM verwaltete Person wird mit ihrer ID benannt.** Auf einem Server mit Latet Enterprise setzt ein
  SCIM-Token jeden Wert, der eine von SCIM verwaltete Person benennt: Benutzername, E-Mail-Adresse und Name. Ein Token
  in falschen Händen konnte diese Werte auf ein damit angelegtes Konto verschieben, das ein Befehl, der die Person mit
  E-Mail-Adresse oder Benutzernamen nennt, etwa `latet server roles grant`, dann erreichte. Eine solche Person wird
  jetzt allein mit ihrer ID (`u_…`) benannt, die kein Token ändert; die Werte, die ein Token setzt, finden sie weder
  in `latet server` noch in der Administrations-API des Servers mehr. Aktualisieren Sie `latet` auf den Rechnern, von
  denen Administratoren es nutzen: Eine ältere Version findet eine solche Person noch über Namen oder E-Mail-Adresse.
  Auch zwei Gruppen, deren Namen sich nur in einem Buchstaben wie ß und ss unterscheiden, werden nicht mehr
  verwechselt: `latet server` lehnt einen solchen Namen ab, und die Gruppe wird mit ihrer ID benannt. Von Hand
  hinzugefügte Personen werden weiter mit E-Mail-Adresse oder Benutzernamen benannt, und das Dashboard, das alle mit
  ihrer ID benennt, ändert sich nicht.

- **Eine Person, deren Konto eine Anmeldung angelegt hat, wird mit ihrer ID benannt.** Auf einem Server mit Latet
  Enterprise und `accounts: group` oder `open` legt eine erste Anmeldung ein Konto mit dem Namen an, den das ID-Token
  angibt und den viele Anbieter die Person selbst wählen lassen: Jemand konnte den Namen einer anderen Person
  annehmen, bevor diese sich zum ersten Mal anmeldete, und `latet server people code "Emily Carter"` gab den Code dann
  dem Konto, das den Namen angenommen hatte. `latet server people code`, `disable`, `enable`, `remove` und `tokens`
  lehnen nun den Namen und die E-Mail-Adresse einer Person ab, deren Konto eine Anmeldung angelegt hat, wie es die
  Enterprise-Befehle schon taten, und benennen sie mit ihrer ID (`u_…`): `latet server people list` zeigt sie und
  kennzeichnet nun solche Konten. Die Prüfung macht `latet` auf dem Rechner, von dem Sie es nutzen: Aktualisieren Sie
  es dort.

## 0.15.1 (2026-11-22)

- **Eine angeforderte Synchronisierung bleibt nicht mehr offen.** Auf einem Server mit Latet
  Enterprise konnte eine Synchronisierung, die (mit **Jetzt synchronisieren** oder
  `latet server terms run`) in dem Moment angefordert wurde, in dem eine Synchronisierung derselben
  Quelle begann, etwa die nach einer Änderung der Quellen, als angefordert stehen bleiben: Diese
  Synchronisierung las die Quelle, endete aber, bevor die Anforderung gespeichert war, sodass keine
  die Anforderung übernahm bis zur nächsten Synchronisierung der Quelle in ihrem Intervall, und
  `latet server terms run` wartete seine ganze Minute und gab *still running* aus. Jetzt beantwortet
  eine Synchronisierung, die bei der Anforderung oder danach begann, die Anforderung, gleich welche
  von beiden zuerst gespeichert wird. Die synchronisierten und maskierten Begriffe waren die ganze
  Zeit richtig.

## 0.15.0 (2026-11-21)

Latet 0.15.0 bringt Latet Enterprise: auf einem Latet-Server die Funktionen, die das
Sicherheitsteam eines Unternehmens braucht, im selben Paket und im selben Image wie die Community
Edition und ohne Lizenzdatei ausgeschaltet. Auf einem Server ändern sich die Tabellen, deshalb
werden seine Instanzen für die Migration einmal angehalten: Lesen Sie den Punkt **Aktualisieren** am
Ende dieser Liste, bevor Sie einen Server aktualisieren.

- **Latet Enterprise.** Die Enterprise-Funktionen laufen auf einem
  [Latet-Server](../getting-started/server/), eingeschaltet durch eine Lizenzdatei. Ihr Code liegt
  in den `ee`-Ordnern des Repositorys und steht unter der Latet Enterprise License, die das Paket
  und das Image neben der Latet Sustainable Use License enthalten. Die Lizenzdatei ist vom
  Lizenzgeber signiert: `latet server license install` installiert sie, und der Server prüft sie
  offline, mit dem öffentlichen Schlüssel des Lizenzgebers, den Latet mitbringt. Sie deckt eine
  Anzahl von Benutzern ab: Jede aktivierte Person und jeder aktivierte API-Schlüssel ist ein
  Benutzer. Ein Unternehmen kann unter [info@latet.ai](mailto:info@latet.ai) eine Testphase von
  32 Tagen anfragen. Endet eine Lizenz, weist der Server 30 Tage vorher darauf hin, alles
  funktioniert nach dem Ende noch 30 Tage weiter, und dann pausieren Berichte, Ereignisse und die
  Synchronisierung der Begriffe. Eine Testphase hat keine 30 weiteren Tage: Ist sie beendet, können
  ihre Enterprise-Einstellungen eingesehen, aber nicht geändert werden. Keines von beiden verringert
  den Schutz: Die gesperrten Regeln bleiben in Kraft, und nichts geht unmaskiert hinaus. Siehe
  [Editionen und Lizenz](../enterprise/).
- **Gesperrte Regeln.** Ein Unternehmen legt auf seinem Server eine Untergrenze fest, die keine
  Person und kein API-Schlüssel unterschreiten kann: Vorgaben im Format einer Regeldatei, mit
  `latet server policy set` für jede Instanz festgelegt. `latet policy check` liest eine Datei,
  bevor sie in Kraft gesetzt wird, und sagt, was sie sperrt. Eine Änderung, die unter die
  Untergrenze ginge, wird abgelehnt, und die Ablehnung nennt die Einstellung, die sie senkt; das
  Dashboard zeigt jede Einstellung, die das Unternehmen festlegt, mit einem Schloss und
  *Von Ihrem Unternehmen festgelegt*. Mit `exceptions: company` zählen nur die Ausnahmen des
  Unternehmens. Siehe [Gesperrte Regeln](../enterprise/locked-rules/).
- **Single Sign-on, Gruppen und Rollen.** Personen melden sich mit ihrem Unternehmenskonto über
  OpenID Connect (Microsoft Entra ID, Okta, Google, Keycloak und weitere) am Dashboard an; der
  Identitätsanbieter legt ihre Konten an, ändert und deaktiviert sie und überträgt seine Gruppen per
  SCIM 2.0; fünf Rollen (Benutzer, Gruppenleitung, Sicherheit, Auditor, Administrator), auf der
  Seite **Personen und Gruppen** an Personen oder Gruppen vergeben, entscheiden, wer was sieht und
  ändert; und die Personen oder Gruppen, die ein Administrator auswählt, steuern jeden
  API-Schlüssel. Siehe [Anmeldung, Gruppen und Rollen](../enterprise/sign-in/).
- **Berichte, das Administrationsprotokoll und Ereignisse an Ihr SIEM.** Der Server zählt
  Anfragen, maskierte Werte und gestoppte Anfragen nach Gruppe, Projekt, Agent, API-Schlüssel und
  Werttyp, nie einen Wert selbst: Die Seite **Berichte** zeigt sie, mit Exporten als CSV und JSON,
  und die Seite **Administrationsprotokoll** zeigt, was die Administration des Servers getan hat.
  Die Ereignisse und die Einträge des Protokolls gehen an den HTTP Event Collector von Splunk, an
  JSON-Webhooks oder an Syslog über TLS. Ein `stopped`-Ereignis nennt seinen Grund aus der Liste
  *Warum eine Anfrage gestoppt wurde* auf der Seite zu den Berichten, `settings-changed`
  eingeschlossen: Eine SIEM-Regel, die anhand dieser Liste geschrieben wurde, erfasst ihn. Siehe
  [Berichte und Administrationsprotokoll](../enterprise/reports/) und
  [Ereignisse an Ihr SIEM](../enterprise/siem/).
- **Zentrale Freigaben.** Das Sicherheitsteam des Unternehmens entscheidet über die Änderungen, die
  den Schutz verringern, anstelle der Person, die sie angefordert hat; diese sieht, wer entscheidet,
  und kann die Änderung zurückziehen, aber nicht freigeben. Die Änderungen eines API-Schlüssels
  gehen an die anderen Personen, die ihn steuern. Wenn das Unternehmen es so wählt, entscheidet das
  Sicherheitsteam auch über die Texte des Live-Prüfers. Ein Administrator schaltet die zentralen
  Freigaben mit `latet server approvals set` ein. Siehe [Zentrale Freigaben](../enterprise/approvals/).
- **Synchronisierte Begriffe.** Der Server liest die Listen eines Unternehmens mit Kunden, Kollegen
  und Codenamen von Projekten in festen Abständen aus einer Datei oder von einer Webadresse (CSV,
  JSON oder YAML), aus Microsoft Entra ID oder aus einem LDAP-Verzeichnis wie Active Directory und
  maskiert sie für jede Person und jeden API-Schlüssel, die er bedient, ohne dass jemand sie
  eintippen muss. LDAP braucht das neue Extra `ldap`, das im Image enthalten ist. Siehe
  [Begriffssynchronisierung](../enterprise/term-sync/).
- **Die eigenen Verbindungen von Latet Enterprise, unter jeder Adresse.** Der Identitätsanbieter,
  eine SIEM-Ausgabe (Splunk, ein Webhook oder Syslog), eine Begriffsquelle unter einer Webadresse,
  Microsoft Entra ID und ein LDAP-Verzeichnis werden unter der nächsten Adresse erreicht, die die
  Auflösung ihres Namens geprüft hat, wenn die Verbindung zur vorherigen fehlschlägt, wie seit
  0.12.1 schon ein eigenes Ziel einer Person. Steht eine Verbindung, wird keine andere Adresse mehr
  versucht.
- **Was ein Community-Server von der Edition zeigt.** `latet server status` schließt die Zeile
  jeder Instanz mit ihrer Edition ab, *Community Edition* oder *Enterprise Edition*, und auch die
  gemeinsamen Einstellungen der Administrations-API enthalten `edition`. Lehnt ein
  Community-Server eine Regel für alle ab, nennt die Ablehnung, wie sich Regeln von Hand teilen
  lassen, und erklärt, dass solche Regeln mit der Enterprise Edition die Vorgaben des Unternehmens
  sind, die mit `latet server policy set` festgelegt werden.
- **Die Antworten eines Servers an Agenten und Programme, für einen Browser in einer Sandbox.** Auf
  einem Server enthält jede Antwort unter einer Adresse für Modelle (`/u/…`) und jede Antwort der
  API für Anwendungen den Header `Content-Security-Policy: default-src 'none'; sandbox`: Ein
  Browser, der eine davon öffnet, führt darin kein Skript aus und behandelt sie nie als Seite des
  Servers. Ein Cookie, das ein Ziel setzt, erreicht den Client nur für diese Adresse und nur, wenn
  es nicht den Namen eines Cookies von Latet trägt, und der Header `Clear-Site-Data` eines Ziels
  wird nicht mehr weitergegeben. HTTP-Clients ignorieren den neuen Header.
- **Das Bild des Live-Prüfers, so wie es jetzt gesendet wird.** Ein Bild, das im Live-Prüfer
  wartet, wird neu gezeichnet, wenn seine Texte während des Wartens erneut maskiert werden, nach
  einer Änderung der Regeln oder des Tresors, sodass *So, wie es jetzt gesendet wird* zeigt, was
  gesendet wird; bisher blieb es bei dem Bild, das gezeichnet wurde, als sein Text zu warten begann.
  Ein wartendes Bild wird dem Dashboard außerdem mit dem Typ geliefert, den seine Bytes tatsächlich
  haben, PNG, JPEG, WebP oder GIF, nie mit dem, den seine Anfrage angab, und unter einer Richtlinie,
  die es in eine Sandbox setzt.
- **Stabilere Zeitmessungstests.** Die beiden Tests, die messen, wie lange Latet für eine Zeile aus
  `key=value`-Paaren braucht, die so lang ist, wie ein Text sein kann, prüfen jetzt, dass die ganze
  Zeile weniger als das 30-Fache der Zeit für ein Zehntel davon braucht: Wächst die Dauer des Lesens
  mit der Länge, ist das erfüllt; wächst sie mit dem Quadrat der Länge, ist es das nicht, wie
  schnell der Rechner auch ist. Auf einer langsamen CI-Maschine scheitern sie nicht mehr.
- **Hermes Agent mit Anmeldung über ChatGPT.** Drei seiner Anfragen wurden seit 0.11.0 abgelehnt
  und gehen jetzt durch, jede in ihrer genauen Form: eine Unterhaltung, die über seine Kommandozeile
  oder sein Gateway begonnen wurde (eine Sitzungs-ID aus `local-` und 64 Hexadezimalziffern), die
  Datenresidenz eines ChatGPT-Workspace (`x-openai-internal-codex-residency`, zwei Kleinbuchstaben
  oder `no_constraint`, nur an den Adressen von ChatGPT) und eine fortgesetzte Unterhaltung, deren
  Antworten ihre Phase mitführen (`commentary`, `partial_answer` oder `final_answer`, nur an den
  eigenen Nachrichten des Modells). Jeder andere Wert wird weiterhin abgelehnt. Siehe
  [Hermes Agent](../agents/autonomous-agents/#mit-chatgpt-angemeldet).
- **Ein Geheimnis vor einem maskierten Anführungszeichen.** In der Ausgabe eines Werkzeugs, die ein
  JSON-Dokument enthält, wurde ein Geheimnis, das ohne Anführungszeichen direkt vor einem
  Anführungszeichen steht, das das Dokument mit einem Escape schreibt (`token=…\"`), mitsamt dem
  Backslash gelernt, und sein Ersatzwert nahm den Platz des Backslashs ein: Das Dokument ließ sich
  nicht mehr lesen. Die Backslashes werden jetzt als Teil des Anführungszeichens gelesen: Nur das
  Geheimnis wird maskiert, und das Dokument bleibt ganz.
- **Ein Bearer-Token, gefolgt von Punkten.** Die Punkte nach einem Token, wo ein Text es abkürzt
  (`Bearer <token>...`) oder einen Satz damit beendet, werden nicht mehr als Teil davon gelesen,
  wenn davor ein ganzes Token steht und kein Platzhalter wie `YOUR_API_KEY`: Das Token behält seinen
  einen Ersatzwert, und ein Ersatzwert, gefolgt von `...`, hält keine Anfrage mehr auf.
- **Ein Name in der Bedingung eines Aufrufs.** Im Code bezeichnet `f(access_token=fallback or "")`
  eine Variable, wie schon `f(token=fallback)`: Er wird nicht mehr als Geheimnis maskiert. Ein Wert
  mit einer Ziffer wird wie bisher maskiert.
- **Ein später erkanntes Geheimnis im Verlauf der Unterhaltung.** Wenn eine spätere Ausgabe zeigt,
  dass ein Wert, den eine frühere Ausgabe nebenbei nannte, ein Geheimnis ist (ein Token nach
  `Bearer`), wird die frühere Ausgabe ab der nächsten Anfrage neu maskiert, ein einziges Mal, statt
  erneut im Klartext gesendet zu werden. Ihr Text ändert sich für den Anbieter, sodass sein Cache der
  Unterhaltung von dort an neu beginnt, einmal. Andere Werte gehen weiterhin so hinaus, wie sie
  hinausgingen. Die Anfragen von Claude Code sind nicht betroffen: Latet prüft sie und schreibt sie
  nie um.
- **Claude Code 2.1.323.** Jede seiner Anfragen wurde abgelehnt, mit *unknown member in message*,
  und nichts wurde gesendet. Seine drei neuen Elemente gehen jetzt durch, jedes nur so, wie Claude
  Code es sendet: eine Systemnachricht in der Unterhaltung, die den Aufwand ab ihrer Runde festlegt
  (`output_config` nur mit `effort`), die Bearbeitung des Kontexts, die das Denken der früheren
  Runden behält (`context_management`, `clear_thinking_20251015` mit `keep: "all"`), und der Aufwand
  `xhigh`, seine Voreinstellung und einer der fünf Werte, die `--effort` annimmt. Der Aufwand `xhigh`
  geht bei jeder Anfrage an die API von Anthropic durch. Eine Anfrageausnahme, die zuvor für ein
  Element unter `context_management`, für das `output_config` einer Nachricht oder für die `phase`
  einer Nachricht in der Responses-API von OpenAI genehmigt wurde, wartet erneut auf Genehmigung:
  Latet liest diese Elemente jetzt nach eigenen Regeln.
- **Ein Feld, das noch kein Anfrageprofil vorsieht, gelesen und geprüft.** Ein Agent hörte hinter
  Latet auf zu funktionieren, jedes Mal wenn eine neue Version von ihm seinen Anfragen ein Element
  hinzufügte, bis eine Version von Latet dieses Element nannte. Latet liest ein solches Element
  jetzt ganz, bei jeder Anfrage, bei denen, die es nur prüft, und bei denen, die es umschreibt,
  prüft es so streng wie einen Text, den es maskiert, und sendet es unverändert, wenn darin nichts
  maskiert werden müsste und es keine Datei, keine Adresse, keine gespeicherte Unterhaltung und kein
  Modell nennt: Ein Modus, ein Flag, eine Zahl oder ein kurzes Token geht durch, und ebenso ein
  Objekt oder eine Liste davon. Eine Webadresse, eine Datei, ein Anhang, freier Text in einem eigenen
  Element des Anbieters, kodierte Daten oder ein sensibler Wert stoppen die Anfrage weiterhin, mit den
  Worten von vorher. Ein solches Element wird nie maskiert, und sein Name wird nie aufgezeichnet: Das
  Dashboard führt *ein Feld, das noch kein Anfrageprofil vorsieht, gelesen und geprüft* unter dem auf,
  was eine Anfrage durchgelassen hat, und einen darin gefundenen Wert unter der Art *Neues Element der
  Anfrage*. `unknown_members: refuse` lehnt sie ab wie bisher, in Ihren Einstellungen oder auf der
  Seite **Regeln**; die Einstellungen eines Projekts und die `latet.yaml` seines Repositorys können sie
  nur ablehnen, und mit Latet Enterprise können die Vorgaben eines Unternehmens `refuse` sperren.
  `latet doctor` und `latet server status` sagen, welcher Wert gilt. Siehe
  [Neue Elemente in Anfragen](../getting-started/upgrading-to-0-11/#neue-elemente-und-werte).
- **Das Schema eines MCP-Tools, mit Namen.** Wenn ein Wert im Klartext im Parameterschema eines
  MCP-Tools die Anfragen von Claude Code stoppt, wo Latets Plugin ihn nicht maskieren kann, nennt die
  Fehlermeldung das Tool und sagt, was zu tun ist: den Wert durchlassen, wenn er nicht sensibel ist,
  oder den Server abschalten. Das Dashboard zeigt den Block als *Parameterschema des Tools*, mit
  einer eigenen Erklärung. Siehe [Fehlerbehebung](../troubleshooting/).
- **CLAUDE.md und Ihre E-Mail-Adresse, mit Claude Code 2.1.322 und neuer.** In einer interaktiven
  Sitzung liest Claude Code den Kontext der ersten Nachricht (Ihre CLAUDE.md-Dateien, Ihre
  Memory-Dateien, Ihre E-Mail-Adresse), bevor es das Plugin von Latet startet, und behält diese
  Antwort für die ganze Unterhaltung. Das Plugin hielt ihn dann zurück, weil es noch nicht wusste,
  wohin die Anfragen gehen, und Claude arbeitete die ganze Sitzung ohne ihn; nichts wurde im
  Klartext gesendet. Jetzt lässt das Plugin Claude Code ihn erneut lesen, sobald es das weiß, und
  die erste Nachricht trägt ihn maskiert. Mit `claude -p` wartet der Kontext der SessionStart-Hooks,
  der eintraf, während das Plugin noch startete, einige Sekunden darauf, statt zurückgehalten zu
  werden.
- **Die Verbindung von Claude Code beim Start.** Beim Start öffnet Claude Code seine Verbindung mit
  einem Aufruf `HEAD` an `/api/hello`, ohne Inhalt und ohne Zugangsdaten, und liest die Antwort
  nicht. Latet lehnte ihn ab, weil kein Profil ihn nannte: Gesendet wurde nichts, aber jeder Start
  hinterließ unter *Sitzungen* eine blockierte Anfrage, angezeigt als `/other`, und `latet doctor`
  führte ihn unter den Aufrufen auf, die kein Profil abdeckt. Jetzt geht er unverändert durch, unter
  einem eigenen Profil, `anthropic.hello.1`: nur als `HEAD`, nur an das Ziel von Anthropic, ohne
  Abfrageparameter und ohne Inhalt, und nur mit den Headern, die ein Profil nennt.
- **Ein Geheimnis aus einem Wort und bloßen Zeichen.** Ein Geheimnis aus einem Wort, auf das nur
  Zeichen folgen, etwa ein Bearer-Token (`Bearer abcdefghijk.........`, `Bearer abc---------`) oder
  ein Wert nach `token =`, bekam keinen Ersatzwert: Latet hielt das Wort für ein öffentliches
  Präfix, wie `sk-ant-` eines ist, und behielt es zusammen mit den Zeichen, sodass der einzige
  Ersatzwert des Geheimnisses das Geheimnis selbst war. Die Anfrage wurde abgelehnt, ebenso jede
  spätere Anfrage derselben Unterhaltung; gesendet wurde nichts. Jetzt werden seine Buchstaben
  ersetzt, wie bei jedem Geheimnis.
- **Eine Adresse und die Wörter um sie herum.** Wenn das Namensmodell nicht sicher war, dass die
  Stadt zu einer Adresse wie `via Garibaldi 12 a Bologna` gehört, endete die Straße auf dem Wort vor
  der Stadt, und der Ersatzwert der Straße nahm dieses Wort mit (`via Mariani 90 p Bologna`). Am
  Anfang eines Satzes wurden die Wörter vor der Straße (`Abito in via Garibaldi 12`) mit ihr
  maskiert. Jetzt wird die Straße allein maskiert, und die Wörter um sie herum bleiben, wie sie sind.
- **Der Ersatzwert eines Geheimnisses behält nur das Präfix des Anbieters.** Der Ersatzwert eines
  Geheimnisses behielt bis zu 24 Buchstaben, Ziffern und Trennzeichen vom Anfang des Werts. Bei
  einem Token, dessen zufälliger Teil `-`, `_` oder `.` enthält, reichte das in den zufälligen Teil
  hinein, und bei einem Wert, der einem Namen zugewiesen ist (`my-company-prod-…`), behielt es die
  Wörter des Werts: Diese Zeichen gingen im Ersatzwert an den Anbieter des Modells. Jetzt behält ein
  Ersatzwert nur das Präfix, das der Anbieter jedem Schlüssel seiner Art voranstellt (`ghp_`,
  `sk-ant-api03-`, `AKIA` und Latets eigenes `latet_pat_`), und zieht jeden anderen Buchstaben und
  jede andere Ziffer neu; ein Geheimnis jeder anderen Art behält keinen seiner Buchstaben und keine
  seiner Ziffern, nur seine Sonderzeichen (`-`, `_`, `.`) an ihrer Stelle. Ein Ersatzwert zog
  außerdem eine Ziffer, wo der Wert eine Ziffer hat, einen Großbuchstaben, wo er einen Großbuchstaben
  hat, und einen Kleinbuchstaben, wo er einen Kleinbuchstaben hat, und zeigte so, an welchen Stellen
  ein Passwort wie `Summertime2024` oder ein Schlüssel eine Ziffer, einen Groß- oder einen
  Kleinbuchstaben hat. Jetzt wird jeder Abschnitt aus Buchstaben und Ziffern zwischen Sonderzeichen
  an jeder Stelle aus allen Zeichenarten gezogen, die er enthält: ein Abschnitt hexadezimaler Ziffern
  aus allen sechzehn (`9f2c4e…`), `Summertime2024` aus allen 62 Buchstaben und Ziffern; ein eigener
  Erkenner mit `class: secret` behält die Form, die er beschreibt (`surrogate: shape`: an jeder
  Stelle dieselbe Zeichenart). Ein Ersatzwert,
  der schon in Ihrem Tresor liegt, bleibt, wie er ist, damit eine
  laufende Unterhaltung denselben Ersatzwert sieht; nur ein Wert, den Sie mit *Vergessen* entfernen,
  erhält einen Ersatzwert der neuen Art, wenn er wieder auftaucht.
- **Der Port von Latet, unter Windows reserviert.** Hyper-V, WSL und Docker reservieren bei jedem
  Start von Windows Blöcke von Ports, innerhalb des dynamischen Portbereichs von Windows; wo ein
  Programm diesen Bereich von 49152 nach unten verschoben hat, kann ein Block Port 5283 belegen. Der
  Daemon konnte dann bis zum nächsten Neustart nicht starten, und der Rat, den Latet gab,
  `latet global-install`, half nicht, wenn derselbe Block auch seine Ausweichports belegte. Der neue
  Befehl `latet reserve-port` reserviert den Port von Latet mit einer einzigen Bestätigung eines
  Administrators, sodass Windows ihn nicht mehr belegen kann; wo Windows ihn bereits belegt, stellt
  er Latet auf einen freien Port um, mit den Agenten, die `latet global-install` eingerichtet hat,
  und reserviert diesen. Er fragt, bevor er etwas ändert, ein Agent kann ihn nicht ausführen, und
  `latet reserve-port --remove` gibt die Ports frei, die er reserviert hat. Das Installationsskript
  für Windows bietet ihn am Ende an, wo Windows den Port belegen kann; `latet start`, `latet claude`
  und die anderen Wrapper nennen ihn, wo Windows den Port belegt; `latet doctor` nennt ihn ebenfalls,
  mit einem Fehler, wo Windows den Port belegt, und einer Warnung, wo Windows ihn belegen kann; und
  `latet global-uninstall` bietet an, die Reservierungen aufzuheben. `latet global-install` sucht
  einen freien Port jetzt jenseits der Ports, die Windows belegt, nicht mehr nur zwischen 5284 und
  5335, und ein Port, der nur in einem Portausschluss eines Administrators oder in einem IPv6-Bereich
  liegt, gilt nicht mehr als von Windows belegt. Siehe
  [Port 5283 ist bereits belegt](../troubleshooting/#port-5283-ist-bereits-belegt).
- **Geheimnisse in den gespeicherten Sitzungen Ihrer Agenten.** Der neue Befehl `latet leak` liest
  die Sitzungen, die Claude Code, Codex, OpenCode, Copilot CLI, Gemini CLI, Qwen Code und Hermes
  Agent auf diesem Rechner gespeichert haben, mit den eigenen Detektoren von Latet, und führt die
  Geheimnisse darin in drei Listen auf: im Klartext, ohne ein Zeichen, dass Latet sie ersetzt hat,
  also möglicherweise beim Modellanbieter angekommen; von Latet ersetzt, dessen Ersatzwert an ihrer
  Stelle hinausging; und geschwärzt. Ein Geheimnis zeigt seinen Typ, einen Hinweis, der nur das
  öffentliche Präfix seines Anbieters behält (`ghp_…`), die Agenten, die Sitzungen, die Ordner und
  die Daten, nie seinen Wert; die Schlüssel eines Anbieters, die zuerst auszutauschen sind, stehen
  vorn. Der Befehl ändert nichts und braucht kein Netzwerk, und der Tresor von Latet erfährt dabei
  nichts. Siehe [Geheimnisse in gespeicherten Sitzungen](../concepts/leaks/).
- **Die deutsche, französische, italienische und spanische Fassung, noch einmal gelesen.** Die
  Dokumentation und das Dashboard auf Deutsch, Französisch, Italienisch und Spanisch wurden Satz
  für Satz noch einmal mit dem Englischen verglichen. Wo sie etwas anderes, weniger oder mehr sagten
  als das Englische, wurden sie korrigiert, ebenso ihre Begriffe und Formulierungen.
- **Die Suche der Dokumentation auf Italienisch, Deutsch und Französisch.** In der italienischen,
  deutschen und französischen Dokumentation antwortete die Suche auf Englisch
  (*17 results for eccezione*): Starlight gibt der Suche ihre Wörter nur auf Spanisch, und die
  Übersetzungen von Pagefind erreichen eine so gebaute Seite nie. Jetzt antwortet sie in der Sprache
  der Seite (*17 risultati per eccezione*).
- **Abhängigkeiten.** Das Extra `server` bringt PyJWT mit, das das ID-Token einer Anmeldung mit dem
  Unternehmenskonto prüft; das neue Extra `ldap` installiert ldap3 und pyasn1 für die
  Synchronisierung der Begriffe aus LDAP; und httpcore, das schon mit httpx kam, ist jetzt selbst
  eine Abhängigkeit. Die Hinweise zu Drittanbietern führen sie auf.
- **Aktualisieren.**
  - **Ein Server: Die Tabellen ändern sich.** 0.15.0 fügt der Datenbank jedes Servers die Tabellen
    der Enterprise Edition hinzu, leer und ohne Lizenz ungenutzt, deshalb lassen sich die Instanzen
    nicht eine nach der anderen ersetzen. Erstellen Sie mit `pg_dump` eine Kopie der Datenbank und
    führen Sie `latet server migrate --check` mit 0.15.0 aus, das meldet, dass sich die Tabellen
    ändern; halten Sie dann alle Instanzen an, führen Sie `latet server migrate` einmal mit 0.15.0
    aus und starten Sie die Instanzen damit, wie
    [Serverbetrieb](../concepts/server-operations/#aktualisieren-und-instanzen-hinzufügen) zeigt. Im
    Compose-Beispiel ist `ghcr.io/latet-ai/latet:latest` jetzt 0.15.0: Wer es neu zieht, folgt
    denselben Schritten. Zu seinen Migrationen gehört 018 (`server_notes`), in der der Server
    vermerkt, dass er die neue Voreinstellung für neue Elemente in Anfragen weiter unten aufgezeichnet
    hat: `latet server migrate` wendet sie mit den anderen an. Um zurückzukehren, spielen Sie die
    Kopie wieder ein und starten Sie 0.12.1.
  - **Ein Rechner:** `latet upgrade` (in Docker `docker compose pull`, dann `docker compose up -d`),
    sonst nichts: Die Enterprise Edition gehört zu einem Server.
  - **Ohne Lizenz ändert die Enterprise Edition nichts:** keine Enterprise-Seite und keine
    Enterprise-Einstellung. Ein Skript, das `latet server status` liest, findet die Edition am Ende
    der Zeile jeder Instanz.
  - **Neue Elemente in Anfragen: Jede Installation, Server eingeschlossen, wechselt zu `check`;
    setzen Sie `refuse`, um die heutige Ablehnung zu behalten.** Ab 0.15.0 wird ein Element einer
    Anfrage, das noch kein Anfrageprofil nennt, gelesen und geprüft, nicht mehr abgelehnt, ohne
    Freigabe. Um die Ablehnung zu behalten, setzen Sie `unknown_members: refuse`: in `config.yaml`
    auf einem Rechner, in den Einstellungen einer Person oder eines API-Schlüssels auf einem Server
    oder für alle in den Vorgaben des Unternehmens mit Latet Enterprise. Auf einem Rechner sagt es
    `latet doctor`, solange `config.yaml` diesen Schlüssel nicht hat; `latet server status` nennt
    den Wert des Servers in einer eigenen Zeile, der erste Start von 0.15.0 eines Servers schreibt
    einen Eintrag `setting.defaulted` in das Administrationsprotokoll, und eine Freigabe, die
    Einstellungen von `refuse` zurück auf `check` stellt, schreibt `setting.loosened`.
  - **Um Latet Enterprise auszuprobieren:** Fragen Sie unter [info@latet.ai](mailto:info@latet.ai)
    eine Testphase an, und installieren Sie für die Synchronisierung der Begriffe aus LDAP das Extra
    `ldap`.
  - **Keine Wörter eines Schlüssels neu gebildet:** 0.15.0 bildet die Wörter keines API-Schlüssels
    neu.

## 0.12.1 (2026-11-09)

- **Ein Ziel, erreicht unter seinen anderen Adressen.** Auf einem Server wird ein eigenes Ziel einer
  Person, dessen Name mehrere Adressen hat, unter der nächsten erreicht, in der Reihenfolge, die das
  System angibt, wenn die Verbindung zur ersten abgelehnt wird oder nicht rechtzeitig zustande
  kommt, bevor etwas von der Anfrage gesendet ist. Ein System kann die IPv6-Adresse eines Namens
  zuerst nennen (Windows tut es für `localhost`), und ein Anbieter, der nur unter seiner
  IPv4-Adresse antwortet, wird dann dort erreicht; eine Verbindung, die zu einer von ihnen noch
  offen ist, wird zuerst genutzt, sodass eine Adresse, die ablehnt, ihre Zeit nur einmal kostet,
  solange diese Verbindung offen bleibt. Versucht werden nur die Adressen, die dieselbe Auflösung
  geprüft hat, höchstens acht, in der Zeit, die eine Verbindung hat; eine Anfrage, die eine erreicht
  hat, wird nie an eine andere gesendet, und ein Name mit irgendeiner Adresse im Netz des Servers
  wird weiterhin abgelehnt.
- **Ein während einer Einstellungsänderung abgelehntes Wiederherstellen wird nicht mehr
  protokolliert.** Ein Wiederherstellen über die Anwendungs-API wurde abgelehnt (`503`, *send it
  again*), wenn während seiner Beantwortung begonnen wurde, die Einstellungen des Schlüssels
  anzuwenden. Es gab nichts zurück, hinterließ aber trotzdem einen Eintrag `apps.unmasked` im
  Administrationsprotokoll, und sein erneuter Versuch einen zweiten. Ein Wiederherstellen, das schon
  beim Eintreffen abgelehnt wurde, weil die Einstellungen gerade angewendet wurden, hinterließ
  keinen. Der Eintrag wird jetzt nur für ein Wiederherstellen geschrieben, das beantwortet wird,
  sodass jeder Eintrag ein Wiederherstellen ist, das seine Texte zurückgegeben hat. Ein Analysieren,
  Maskieren oder Wiederherstellen, das während seiner Beantwortung abgelehnt wird, wird auch in
  `latet_apps_texts_total` und `latet_apps_values_total` nicht mehr gezählt.

## 0.12.0 (2026-11-09)

- **Eine Anfrage, deren Einstellungen sich vor dem Senden ändern.** Eine Anfrage, deren
  Einstellungen sich zwischen ihrer Entscheidung und ihrem Senden ändern, wird abgelehnt wie eine,
  deren Einstellungen sich während ihrer Vorbereitung geändert haben: Ihr Agent erfährt, dass sie
  erneut zu senden ist, und der Verlauf zeichnet eine Ablehnung auf, wo sie vorher mit `500` *Latet
  could not send this request as it was decided* beantwortet und als Austausch aufgezeichnet wurde.
  Eine Anfrage, die vorbereitet und gesendet wird, während ein Speichern noch angewendet wird, geht
  nicht mehr mit halb angewendeten Einstellungen hinaus: Sie wird erneut vorbereitet, sobald alle an
  ihrem Platz sind, oder ebenso abgelehnt. Ein Speichern, das mittendrin scheitert, stellt die
  Einstellungen von vorher wieder her; lassen sich auch diese nicht wiederherstellen, wird jede
  Anfrage ebenso abgelehnt, bis ein späteres Speichern gelingt oder Latet neu startet.
- **Neue Header von Claude Code.** Bei einer Anfrage, die Latet nur prüft (Claude Code, Bedrock,
  Vertex), geht ein `anthropic-*`-Header, den noch kein Profil nennt, oder ein `anthropic-beta`-Wert
  einer neuen Form durch, sobald die abschließende Prüfung ihn gelesen hat, angezeigt als *nur
  geprüft*, wie es ein neues Element des Inhalts mit Text schon tut; ein neuer `x-claude-code-*`-Header
  wird entfernt und gezählt. Claude Code arbeitet weiter, wenn eine Version einen solchen Header
  hinzufügt, bevor Latet ihn nennt. Ein Geheimnis oder einer Ihrer Werte in einem solchen Header wird
  weiterhin abgelehnt.
- **Einen Server von 0.10 aktualisieren.** Das Bilden der Fingerabdrücke eines von 0.10 gehaltenen
  Tresors belegt nicht mehr einen der zwei Indexaufbauten einer Instanz: Die Indizes der anderen
  Identitäten werden währenddessen aufgebaut, und nur die Identitäten, deren Fingerabdrücke noch
  nicht alle gebildet sind, werden über die Suche in PostgreSQL bedient, wie die Schritte der
  Aktualisierung sagen.
- **Python 3.14.** Latet läuft auch unter Python 3.14 und wird neben 3.12 und 3.13 auch damit
  getestet. Eine neue Installation auf einem Computer ohne Python erhält 3.14; `latet upgrade`
  stellt ein installiertes Latet nur dort auf 3.14 um, wo 3.14 schon vorhanden ist.

## 0.11.1 (2026-11-06)

- **Die Hinweis-Header von Claude Code.** Ist Claude Code so eingestellt, dass es seine Hinweis-Header
  für Gateways sendet (`CLAUDE_CODE_GATEWAY_HINT_HEADERS=1`), wird es nach einer Kompaktierung oder
  einem Werkzeugaufruf nicht mehr abgelehnt: `x-claude-code-compaction` und
  `x-claude-code-context-compacted` gehen durch, auf ihre drei Werte beschränkt, und
  `x-claude-code-prev-tool-durations`, der die ausgeführten Werkzeuge nennt, wird entfernt und
  gezählt, wie die IDs seiner Subagenten.
- **Eine Anfrage, während sich die Einstellungen ändern.** Eine Anfrage, die vorbereitet wurde,
  während ihre Einstellungen erneut angewendet wurden (ein Speichern, oder auf einem Server eine
  gemeinsame Änderung), wird unter den neuen erneut vorbereitet, wie Latet es schon tat, wenn sich
  nur die Regeln änderten, statt mit *could not account for every part of this request* abgelehnt zu
  werden. Eine Anfrage, deren Route sich inzwischen geändert hat oder deren Einstellungen sich
  geändert haben, nachdem sie vorbereitet wurde, wird weiterhin nicht gesendet, und ihr Agent
  erfährt, dass sich die Einstellungen geändert haben und sie erneut zu senden ist; der Verlauf, das
  Log und das Dashboard sagen dasselbe, mit einem eigenen Grund.
- **Eine vollständig gestreamte Antwort wird vollständig aufgezeichnet.** Eine gestreamte Antwort, die
  ihren Client vollständig erreicht hat, wird vollständig aufgezeichnet, auch wenn der Client die
  Verbindung gleich danach schließt, wie es bei einem WebSocket-Turn schon war; vorher zeigte der
  Verlauf sie als Fehler, ohne ihren Text.
- **Ein WebSocket, den der Anbieter ablehnt, steht im Verlauf.** Ein WebSocket, dessen Handshake der
  Anbieter ablehnt (`401`, `403`) oder umleitet, oder dessen Anbieter nicht erreichbar ist, wird im
  Verlauf aufgezeichnet wie dieselbe Antwort über HTTP; vorher hinterließ er keinen Eintrag.
- **Der Index der Anfrage-Ausnahmen auf dem Server.** Ein Bereich, der auf mehreren Workern oder
  Instanzen zugleich aufgebaut wird, schreibt den Index der Anfrage-Ausnahmen der Identität nicht mehr
  jedes Mal neu: Er wird nur geschrieben, wenn er sich geändert hat, von einem nach dem anderen, sodass
  das Log nicht mehr warnt, er sei nicht geschrieben worden, und `latet server status` nie eine
  inzwischen widerrufene Ausnahme auflistet.
- **Eine Route, die zwischen zwei AWS-Versuchen wegfällt.** Wird eine Bedrock-Route zwischen den
  zwei AWS-Versuchen einer Anfrage entfernt (der erste wurde mit einem abgelaufenen Token
  beantwortet), erfährt der Agent, dass kein weiterer Versuch gesendet wurde und der erste
  angekommen sein kann, statt nur *no upstream for this path*.
- **Wer eine Anfrage-Ausnahme genehmigt hat.** Eine genehmigte Ausnahme, deren `issuer` (wer sie
  genehmigt hat) von Hand geändert wurde, wartet erneut auf Genehmigung, auch wenn ihre
  Genehmigungszeit zudem vorverlegt wurde; vorher hielt diese frühere Zeit sie mit dem neuen
  `issuer` in Kraft.

## 0.11.0 (2026-11-05)

Latet 0.11.0 blockiert Anfragen standardmäßig, wenn ein Teil des Pfads, der Abfrageparameter, der
Header oder des Inhalts weder geprüft noch ausdrücklich genehmigt ist. Ein leerer Inhalt reicht nicht
aus, um eine Anfrage zuzulassen. Erforderliche Zugangsdaten des Anbieters und signierte Bestandteile
bleiben nach den festgelegten Regeln erhalten. Prüfen Sie vor dem Upgrade Ihre Routen und eng
begrenzten Ausnahmen; bisher ungeprüft gesendete Aufrufe können nun blockiert werden. Das Dashboard
kennzeichnet ausdrücklich zugelassene ungeprüfte Teile. Eine Ablehnung sagt dem Agenten nur dann,
dass nichts gesendet wurde, wenn nichts hinausging: Wird ein zweiter Versuch abgelehnt, nachdem ein
erster den Anbieter erreicht hat, erfährt der Agent, dass kein weiterer Versuch gesendet wurde und
der erste angekommen sein kann. [Umstieg auf 0.11](../getting-started/upgrading-to-0-11/) sagt, was
zuerst zu prüfen ist, und `latet doctor` listet auf, was stehen bleiben wird.

- **Auf einem Rechner wie auf einem Server.** Ein Rechner lehnt jetzt ab, was ein Latet-Server
  ablehnte: eine Anfrage, deren Inhalt Latet nicht liest, Inhalte in einer Form, die es nicht liest,
  einen WebSocket-Frame, der keine Runde ist. Die Tool-Definitionen von Claude Code werden auch auf
  einem Rechner geprüft. Auf einem Rechner ist der Inhalt einer Anfrage auf 32 MiB begrenzt.
- **Aufrufe ohne Inhalt.** Die Liste der Modelle und das Lesen eines Modells gehen bei jedem Anbieter
  durch, den Latet kennt, die Inferenzprofile von Bedrock eingeschlossen, und ihre Abfrageparameter
  werden gelesen. Jeder andere Aufruf wird abgelehnt, ohne eine Route von Ihnen zu nennen: Dateien,
  Uploads, Batches, Audio, Bilderzeugung, Moderation, eine gespeicherte Antwort, das Lesen eines
  Gemini-Caches.
- **Header und Abfrageparameter.** Jeder wird nach einer eigenen Regel gelesen. Ein Header, den kein
  Profil nennt, wird abgelehnt, und sein Name wird nur dem Agenten genannt. Die Telemetrie- und
  Tracing-Header der SDKs (`x-stainless-*`, `traceparent`, `amz-sdk-*` des AWS SDK,
  `x-goog-api-client`), die IDs der Subagenten von Claude Code und die Werte, die es aus seiner
  Umgebung übernimmt (`x-claude-code-agent-id`, `x-claude-remote-session-id`...), sowie
  `x-codex-turn-metadata` und `x-openai-subagent` von Codex werden entfernt und im Dashboard gezählt,
  und ein darauf folgendes `401` oder `403` sagt es ([die Liste](../getting-started/upgrading-to-0-11/#header-die-latet-entfernt)). Bei einer Anfrage, die
  Latet nur prüft, geht der Inhalt trotzdem Byte für Byte hinaus. Ein komprimierter Anfrageinhalt
  wird aus dem, was Latet gelesen hat, neu komprimiert und geht nie so hinaus, wie er kam, sodass ein
  Dateiname in seinem gzip-Header oder Bytes nach seinen komprimierten Daten den Anbieter nie
  erreichen; bei einer Anfrage, die Latet nur prüft, wird ein komprimierter Inhalt abgelehnt, mit
  einem Hinweis, ihn unkomprimiert zu senden. Ein Abfrageparameter, den kein Profil nennt, wird
  abgelehnt, und sein Name wird nur dem Agenten genannt. Eine Anfrage, die wegen eines Headers, eines
  Abfrageparameters oder ihres Pfads abgelehnt wird, steht mit dieser Kategorie im Verlauf, ohne
  Header; ein so abgelehnter WebSocket wird mit dem Code 1008 und einem Grund geschlossen, der
  dasselbe sagt. Header, die Sie für einen Agenten setzen (`ANTHROPIC_CUSTOM_HEADERS`, `http_headers` von
  Codex, `COPILOT_PROVIDER_HEADERS`), werden abgelehnt, bis eine Ausnahme sie nennt.
- **Jedes Element des Inhalts.** Ein Element, das kein Profil nennt, wird abgelehnt, mit der Angabe,
  wo es steht, nie mit seinem Namen; bei einer Anfrage, die Latet nur prüft (Claude Code, Bedrock,
  Vertex), geht ein neues Element mit Text durch, sobald es geprüft ist, angezeigt als *nur geprüft*.
  `client_metadata` von Codex wird entfernt, bevor die Anfrage maskiert wird. Modell-IDs gehen in den
  von ihren Anbietern dokumentierten Formen durch; ein Bedrock-ARN, ein Vertex-Projekt, der eigene
  Modellname eines Gateways oder eine `api-version` wird zuerst in `request_resources` aufgelistet.
  Bei OpenRouter geht ein Modell als `anthropic/`, `openai/` oder `google/` gefolgt von einem Modell
  dieses Anbieters durch, oder als `openrouter/auto`; das Modell eines anderen Anbieters wird dort
  ebenfalls zuerst aufgelistet.
- **Was der Anbieter zurückgegeben hat.** Thinking-Signaturen, verschlüsseltes Reasoning,
  Kompaktierungen und Ergebnisse von Websuchen gehen durch, wenn Latet sie in dieser Unterhaltung vom
  Anbieter kommen sah, auf jeder Instanz eines Servers; nach einem Neustart des Daemons eines Rechners
  lässt eine eingebaute Regel die verschlüsselten Felder des Anbieters selbst durch, nur in den Zügen
  des Modells und nur an die Adresse des Anbieters. Eine Unterhaltung über ein Unternehmens-Gateway,
  das Thinking-Signaturen weiterreicht, wird nach einem Neustart abgelehnt.
- **Googles eigene Tools und Code bei Gemini.** Der Code, den Google für das Modell ausführt, und
  was dieser Code ausgegeben hat, sowie die Eingaben und Ausgaben von Googles eingebauten Tools
  (Google Search, URL-Kontext, Maps, File Search) werden jetzt maskiert, wie der Aufruf einer
  Funktion und ihr Ergebnis; 0.10 ließ sie, wie sie geschrieben waren. Das Nachdenken des Modells
  bleibt weiterhin, wie das Modell es geschrieben hat.
- **Bilder und Dokumente.** Eine Anfrage mit einem Bild wird erst gesendet, wenn Latet seinen Text
  gelesen hat: Ohne Texterkennung oder mit `ocr: off` wird sie abgelehnt, mit einem Hinweis auf
  `latet ocr install`. `images: allow` sendet kein Bild mehr, das Latet nicht gelesen hat, und
  Dokumente, Audio und über ihre Adresse angegebene Bilder werden abgelehnt. Bei einer Anfrage, die
  Latet nur prüft, muss jedes Byte eines Bildes erfasst sein: Der Standort eines Fotos, die
  Herstellerangaben einer Kamera, eine Vorschau, ein zweites Bild und das Video eines Live-Fotos
  werden abgelehnt, mit dem Weg, sie zu entfernen, und ein ursprüngliches WebP-Bild wird abgelehnt;
  QR-Codes werden nicht entschlüsselt. Anfragen, die Latet umschreibt, senden die Bilder neu
  geschrieben, ohne Metadaten.
  Auf einem Server, dessen Texterkennung nicht verfügbar ist (sie konnte nicht geladen werden),
  zählt `latet_ocr_unread_total{reason="unavailable"}` jede abgelehnte Anfrage und jeden abgelehnten
  WebSocket-Zug einmal, gleich wie viele Bilder sie enthalten.
- **Ein Projekt, in dem Latet aus ist, sendet nichts.** Seine Anfragen werden abgelehnt, über HTTP und
  über einen WebSocket, mit einem Hinweis, wie man Latet dort einschaltet oder den Anbieter direkt
  erreicht. `latet project off` und der Schalter im Dashboard sagen das vorher.
  `latet serve --passthrough` gibt es nicht mehr: Die verborgene Option beendet sich mit einer
  Meldung.
- **Vertrauenswürdige und behauptete Projekte.** Ein Ordner, den eine Anfrage nennt
  (`x-latet-project`, der Arbeitsordner, den Codex, OpenCode und Gemini CLI schreiben), fügt nur
  Schutz hinzu: Die Lockerungen und Anfrageausnahmen seines Projekts gelten nicht, und ein
  behauptetes Projekt, das aus ist, wird abgelehnt. Ein Projekt ist vertrauenswürdig durch die
  Bindung des Plugins von Claude Code, die nach 30 Minuten ohne Aufruf endet, oder durch einen
  Startschlüssel. Die Aufrufe von Claude Code vor dem ersten Aufruf des Plugins werden nur mit Ihren
  eigenen Regeln entschieden.
- **Startschlüssel.** `latet claude`, `latet codex`, `latet opencode`, `latet gemini` und
  `latet copilot` geben dem Agenten einen geheimen Schlüssel dieses Starts, in seiner eigenen
  Header-Einstellung, den Latet prüft und entfernt; Codex bei seinen eingebauten Anbietern, Codex vor
  0.115, OpenCode vor 1.19.5, Gemini CLI im ACP-Modus, Copilot CLI außerhalb von Chat Completions
  und `latet run` geben keinen mit, und der
  startende Befehl sagt das in einem Satz. Ein gültiger Schlüssel in der Ausgabe eines Tools wird wie
  das Token von Latet maskiert. Das Dashboard zeigt für jede Anfrage, ob ihr Projekt vertrauenswürdig
  oder nur behauptet war, und ihren Start: *Von Latet gestartet, Schlüssel geprüft*, *Von Latet
  gestartet, Schlüssel fehlt*, *Vom Claude-Code-Plugin gebunden* oder *Nicht von Latet gestartet*;
  `latet doctor` nennt die Agenten, die ohne ihren Schlüssel gesehen wurden, und ein Codex, OpenCode
  oder Gemini CLI, das zu alt ist, um einen mitzugeben.
- **Anfrageausnahmen.** `request_exceptions` nennt genau, was es durchlässt (einen Header, einen
  Abfrageparameter oder ein Element des Inhalts, bei einem Ziel und einem Anfrageprofil), für jede
  Ihrer Anfragen oder, unter einer vertrauenswürdigen Bindung, für ein Projekt. Jede wartet auf Ihre
  Genehmigung, gilt standardmäßig 30 Tage und höchstens 90, mit einer Warnung sieben Tage vor ihrem
  Ende, oder wird mit Absicht dauerhaft gemacht, als solche markiert und von `latet doctor` und
  `latet server status` aufgelistet. Eine Profilrevision, die ändert, was eine nennt, setzt sie aus,
  bis Sie sie erneut genehmigen. In 0.11.0 gilt keine Ausnahme für einen WebSocket oder
  für ein Element des Inhalts in einem Element des Anbieters oder der Quelle eines Bildes, und keine
  nennt eine ganze Route: Das Dashboard bietet dort keine an. Bei ausgeschaltetem Verlauf werden die Anfragen, die jede durchgelassen hat, im
  Speicher gezählt und über die Instanzen eines Servers addiert. Ein Server führt in PostgreSQL einen
  Index der genehmigten Ausnahmen jeder Person, den `latet server status` liest: nur IDs, Arten des
  Geltungsbereichs, Enden und Zustände, nie das, was eine Ausnahme nennt, oder ihre Beschreibung.
- **Sichtbare Abdeckung.** Jeder Austausch im Dashboard zeigt, wie seine Anfrage abgedeckt wurde:
  blockiert, jeder Teil gelesen oder durch eine genannte Regel oder Ausnahme durchgelassen, mit den
  Headern und Elementen, die sein Profil entfernt hat, und seinem Anfrageprofil. Ein vor 0.11
  aufgezeichneter Austausch wird nie als geprüft gezeigt: Er sagt *Von einer älteren Version von Latet
  aufgezeichnet. Wie viel sie von dieser Anfrage gelesen hat, wurde nicht aufgezeichnet, daher wird
  sie nicht als geprüft angezeigt.* Ebenso wenig einer, der einen Teil ungelesen durchgelassen hat,
  oder eine Prüfung des Claude-Code-Plugins.
- **Was Logs behalten.** Logs, die Metadaten des Verlaufs und die Entscheidungsaufzeichnungen eines
  Servers behalten feste Kategorien und Routenvorlagen, nie den Namen eines Headers oder eines Tools,
  einen Wert oder den Pfad einer Anfrage, wie er gesendet wurde.
- `latet doctor`, und der erste Start des Daemons mit 0.11 in seinem Log, listen nach Art und Anzahl
  auf, was 0.11 anhält, das 0.10 gesendet hat: Projekte, in denen Latet aus ist, nicht installierte
  oder ausgeschaltete Texterkennung, `--passthrough` in einem Eintrag, der Latet startet, und die
  Aufrufe in Ihrem Verlauf, die kein Profil abdeckt.

- Die Projektordner in Ihren Einstellungen werden in kanonischer Form gespeichert: umgekehrte
  Schrägstriche und ein großer Laufwerksbuchstabe unter Windows, und kein abschließendes
  Trennzeichen (`C:/work/shop/` wird als `C:\work\shop` gespeichert). Die ID jedes Projekts bleibt
  unverändert, ebenso die Einstellungen, die dafür gelten.

- Der Tresor einer Person auf einem Server wird ganz im Speicher gehalten, wenn er beim Aufbau ihres
  Bereichs 35.000 Werte oder weniger hat (etwa 1,6 KB pro Wert auf jeder Instanz und jedem Worker,
  der die Person bedient, im Speicher des Bereichs gezählt): Die Texte der Person werden maskiert,
  ohne PostgreSQL nach ihren Werten zu fragen, etwa doppelt so schnell, wie sie nachzuschlagen. Über
  35.000 Werten hält der Bereich einer Person die Werte im Speicher, die die Person zuletzt verwendet
  hat (`key_working_values`), und findet jeden anderen in PostgreSQL, wie es der eines
  API-Schlüssels tut: Der Bereich einer Person mit 200.000 Werten belegt 24 MB, wo der von 0.10.0
  495 MB belegte. So oder so fragt jede Anfrage zuerst PostgreSQL, was die anderen Instanzen
  geändert haben, sodass ein auf einer Instanz behaltener oder vergessener Wert von der nächsten
  Anfrage auf jeder anderen gesehen wird ([Serverbetrieb](../concepts/server-operations/)).
- **Ein Server maskiert schneller.** Die Detektoren wenden auf jeden Text weniger Muster an, die Texte
  eines Aufrufs der API für Anwendungen werden zusammen gelesen, und eine Instanz findet die Werte
  eines API-Schlüssels oder einer Person über Fingerabdrücke der Wörter seines Tresors, die sie im
  Speicher hält (etwa 15 MB für eine Million Werte), und fragt PostgreSQL nur nach den Wörtern, die
  ein Wert oder ein Ersatzwert sein können. Gemessen auf einer Instanz auf dem Rechner der
  Dokumentation, maskiert ein API-Schlüssel mit 200.000 Werten 871 Logzeilen pro Sekunde und stellt
  2.960 wieder her, wo 0.10.0, auf dieselbe Weise gemessen, 350 maskierte und 2.114 wiederherstellte;
  einer mit 1.000.000 Werten 773 und 2.967, gegenüber 304 und 2.014; ein neuer Schlüssel maskiert
  191, gegenüber 153. Das Ziel von 1.000 Zeilen pro Sekunde bei diesen Größen wird nicht erreicht
  ([Wie schnell es ist](../applications/#wie-schnell-es-ist)).
- **Die Aktualisierung hält den Server einmal an.** 0.11 gibt jeder Wortzeile eines Tresors einen
  Platz für ihren Fingerabdruck und für die Zählung der Änderung, die sie zuletzt geschrieben hat:
  Halten Sie jede
  Instanz und jeden Worker an, führen Sie `latet server migrate` einmal aus und starten Sie sie mit
  0.11. Ein Tresor, den 0.10 gespeichert hat, erhält seine Fingerabdrücke nach dem Neustart, im
  Hintergrund, einmal, eine Instanz nach der anderen, während seine Anfragen und Aufrufe über die
  Suche in PostgreSQL beantwortet werden, langsamer, keiner abgewiesen; dann baut jede Instanz ihren
  Index daraus auf, in 1,5 Sekunden für 1.000.000 Werte
  ([Einen Server aktualisieren](../applications/#einen-server-aktualisieren)).
- `latet server migrate`, und `latet server init` auf Tabellen, für die eine Migration ansteht, ändern
  nichts, solange eine Instanz des Servers läuft, von 0.10 oder 0.11, oder Valkey nicht antwortet: Sie
  sagen, wie viele Instanzen laufen und mit welcher Version, und enden mit 2. Eine Instanz von 0.10
  zählt noch 30 Sekunden nach ihrem Stopp als laufend. Sind die Migrationen angewandt, fragen sie
  erneut, und wenn inzwischen eine Instanz zu laufen begonnen hat, sagen sie es und enden mit einem
  Fehler (`migrate` 1, `init` 2): Eine Instanz von 0.10, die auf den Tabellen von 0.11 weiterliefe,
  würde weiter Anfragen bedienen, ohne sie zu lesen, wie 0.11 es tut.
- `latet server status` listet eine noch laufende Instanz von Latet 0.10 neben denen von 0.11 auf,
  mit ihrer ID, als Latet 0.10 oder älter, und sagt, wenn seine Liste an ihrer Grenze abgeschnitten
  wurde (`instances: the list is partial, cut at its bound: an instance may be alive and not
  listed`, und `instances_whole` false in seiner Antwort).
- **Jeden Teil einer Anfrage zu lesen kostet Zeit.** Gemessen auf einer Instanz, im Median, gegenüber
  derselben Version ohne dieses Lesen: Eine kleine Chat-Anfrage braucht etwa 1 ms mehr auf einem
  Rechner (2,02 ms gegenüber 0,94) und auf einem Server (6,99 ms gegenüber 5,95); eine Anfrage mit
  4.000 Slots braucht auf einem Rechner das 3,8-Fache (362 ms gegenüber 96) und auf einem Server das
  1,4-Fache; eine Anfrage mit 500 bereits maskierten Texten und einem neuen auf einem Rechner das
  2,8-Fache (36 ms gegenüber 13) und auf einem Server das 1,16-Fache.
- `latet server run --workers N` (oder die Einstellung `workers`) führt N Instanzen des Servers auf einer
  Maschine aus, am selben Port, jede ein eigener Prozess, damit ein Server mehr seiner Kerne nutzt. Unter Linux
  lauscht jeder Worker mit einem eigenen Socket am Port, und der Kernel verteilt neue Verbindungen nach einem
  Hash der Adressen und Ports jeder Verbindung auf sie: Viele Verbindungen verteilen sich gleichmäßig, wenige
  langlebige, etwa die eines Lastverteilers, können trotzdem ungleich landen. Der Prozess, der die Worker
  startet, hält den Port die ganze Zeit, und nur Programme, die unter dem Benutzer des Servers laufen, können
  dort neben ihnen lauschen, daher führt dieser Benutzer nur Latet aus. Gemessen unter Linux über die API für
  Anwendungen maskieren acht Worker das 6,28-Fache dessen, was einer maskiert, und stellen das 5,21-Fache wieder
  her, und jeder belegt 185 bis 227 MB mit dem Bereich eines API-Schlüssels von 200.000 Werten. Mehrere Worker
  werden unter Windows abgelehnt, und unter macOS teilen sie sich einen Socket
  ([Serverbetrieb](../concepts/server-operations/), Mehrere Instanzen auf einer Maschine).
- Behoben: `latet upgrade` nannte in dem, was es installierte, nur die Namenserkennung und den Text in
  Bildern, und uv, das ein Tool mit genau den Extras installiert, die seine Anforderung nennt, nahm
  die anderen weg: Ein mit `latet[server]` installierter Server, den es aktualisierte, verlor psycopg
  und redis, und `latet server run` verweigerte dann den Start. Das Upgrade nennt jetzt jedes Extra,
  das das installierte Latet hat, wie uvs Aufzeichnung seiner Installation sie auflistet (wo diese
  Aufzeichnung fehlt oder sich nicht lesen lässt, jedes Extra, dessen Pakete alle installiert sind),
  neben der Namenserkennung und dem Text in Bildern; wo sich diese beiden nicht installieren lassen,
  bleiben die anderen Extras. `--to` und das eigene Fenster des Upgrades unter Windows behalten sie
  ebenfalls, und ebenso die Installationsskripte, erneut über ein mit anderen Extras installiertes
  Latet ausgeführt, wie uv sie auflistet (ein uv, das zu alt ist, um sie aufzulisten, liefert keine,
  wie bisher).

  Ein Upgrade führt den Code der installierten Version aus, daher nennt ein Latet bis 0.10.4 auf dem
  Weg zu dieser Version weiterhin nur die Namenserkennung und den Text in Bildern. Ein Server mit
  0.10.4 oder älter bekommt diese Version deshalb einmal auf anderem Weg: mit dem Befehl, mit dem er
  installiert wurde, der `server` und seine `UV_*`-Ordner nennt, oder mit dem erneut von GitHub
  geholten und mit diesen Variablen ausgeführten Installationsskript. Ein Server, dessen Upgrade
  `server` schon weggenommen hat, bekommt es mit diesem Befehl zurück
  ([Serverbetrieb](../concepts/server-operations/), Ein als Betriebssystemdienst installiertes Latet
  aktualisieren). Wo das Extra fehlt, gibt `latet server run` jetzt diesen Befehl mit den anderen
  Extras darin aus, und `latet upgrade` und die Fehlerbehebung sagen, welche Extras `LATET_SOURCE`
  für eine Installation von Hand nennt.
- Behoben: `latet upgrade` installierte in uvs eigenen Tool-Ordner, gleich in welchem Ordner das
  laufende Latet lag: Ein Server, der mit einem eigenen `UV_TOOL_DIR` installiert war, wie
  Serverbetrieb es beschreibt, wurde nie aktualisiert, und ein zweites Latet wurde im Home-Ordner des
  Kontos installiert und gestartet, das den Befehl ausführte. `latet upgrade` hält dort jetzt an,
  bevor sich etwas ändert, und gibt stattdessen den auszuführenden Befehl aus, mit den Ordnern, die es
  gefunden hat. Serverbetrieb hat einen neuen Abschnitt über das Aktualisieren eines als
  Betriebssystemdienst installierten Latet, und die Installation verweist einen Server darauf.

## 0.10.4 (2026-11-04)

- Behoben: Unter Windows konnte die lokale Namenserkennung aufhören, Namen zu finden, wenn Latet in
  einer als Paket installierten App lief, etwa in der Desktop-App von Claude. Windows legt die
  Dateien einer solchen App in einem eigenen Ordner der App ab
  (`...\Packages\Claude_...\LocalCache\Local\latet`) und zeigt sie am gewohnten Ort, sodass der
  Ordner des Namensmodells am gewohnten Ort zu finden sein konnte, während seine Dateien im Ordner
  der App lagen, auch wenn er über einen Link auf den gewohnten Ort erreicht wurde. ONNX Runtime ab
  Version 1.24 (eine Installation erhält jetzt 1.30.0) lehnte es dann ab, das Modell zu laden
  ("External data path escapes model directory"), und die Anfragen gingen mit Namen im Klartext
  weiter: Nur das Log des Daemons sagte, dass das lokale Namensmodell nicht geladen werden konnte.
  Latet öffnet das Modell jetzt an dem Ort, an dem seine Datei wirklich liegt, und Namen werden
  wieder gefunden. In allen anderen Fällen lädt das Modell wie bisher.

## 0.10.3 (2026-10-29)

- Behoben: Auf einem Latet-Server startete eine Speicherung der Einstellungen, die die Namen von
  Zielen prüft (aus dem Dashboard oder der Verwaltung), die Suche nach dem nächsten Namen, nachdem
  eine Suche die ganze Zeit der Speicherung verbraucht hatte, wenn die Systemuhr noch nicht
  weitergelaufen war (unter Windows gesehen). Jetzt startet sie keine: Diese Namen werden geprüft,
  wenn der Server sich verbindet, wie es schon bei Namen geschah, die nicht rechtzeitig antworten.
- Die Seite [Sicherheit](../security/) erklärt, wie Latet Anfragen zu Unterhaltungen gruppiert: die
  Header und Felder, die es liest, den Anfang des Verlaufs, den es verwendet, wenn es keine gibt,
  warum zwei Chats, die gleich beginnen, eine Unterhaltung teilen und gegenseitig ihre Werte
  wiederherstellen können, und dass jede Identität eines Servers ihren eigenen Tresor und ihre
  eigenen Unterhaltungen hat.
- Eine Version wird erst veröffentlicht, wenn die vollständige CI ihres genauen Commits auf `main`
  erfolgreich war: Der Release-Workflow prüft das, bevor er etwas baut, und hält sonst an. Die neue
  Seite [Latet veröffentlichen](../releasing/) beschreibt die Schritte, die Leitfäden für Beiträge
  verweisen darauf, und die Vorlage für Pull Requests fragt, welche Prüfungen gelaufen sind, wer die
  Änderung geprüft hat und wo die Belege sind.

## 0.10.2 (2026-10-28)

- Behoben: Ein geheimer Wert mit weniger als zwölf Zeichen (`password=1234`, `token=ab12f3`) erhielt
  einen Ersatzwert seiner eigenen Form, vier Ziffern oder sechs Hexadezimalziffern, den ein späterer
  Text zufällig in einer ID oder einer Zahl enthalten konnte. Das Unmask der Anwendungs-API, das jeden
  Ersatzwert des Tresors eines Schlüssels liest, setzte dann den geheimen Wert dort ein: Eine
  Logzeile, die ihn nie enthalten hatte, kam verändert zurück (`request_id=347bf309420a2290` als
  `347bf573020a2290`), und ihr Mask hielt den in einem Wort gefundenen Ersatzwert für einen eigenen
  Wert. Ein solcher geheimer Wert erhält jetzt einen längeren Ersatzwert derselben Arten, seine
  Zeichen an ihrem Platz: fünfzehn Ziffern für eine Zahl (mit Vorzeichen und Dezimalpunkt, damit eine
  JSON-Zahl eine Zahl bleibt), zwölf Hexadezimalziffern für einen Hexadezimalwert, sonst zwölf
  Buchstaben und Ziffern. Ein geheimer Wert mit zwölf Zeichen oder mehr und personenbezogene Daten
  behalten Ersatzwerte ihrer Form. Ein früher vergebener kurzer Ersatzwert (acht Zeichen oder weniger)
  bleibt, wie jeder Ersatzwert. Eine Unterhaltung, auf einem Rechner oder einem Server, setzt ihn wie
  bisher wieder ein, auch innerhalb eines Wortes, da sie nur die Ersatzwerte wiederherstellt, die ihr
  gezeigt wurden. Das Unmask der Anwendungs-API setzt ihn nur dort wieder ein, wo er als ganzes Wort
  steht, ohne Buchstaben, Ziffer oder Unterstrich daneben: Wo der Wert eines solchen Geheimnisses
  innerhalb eines längeren Wortes oder einer längeren Zahl maskiert wurde (`postgres` in
  `postgresql://`, `1234` in `order_id=9912343`), lässt Unmask seinen Ersatzwert stehen. Ein
  Ersatzwert mit 9 bis 11 Zeichen wird überall wie bisher wieder eingesetzt. Eine eigene
  Erkennungsregel der Klasse `secret` behält den Ersatzwert, den ihre Regel gibt, in der Form des
  Werts; einer mit acht Zeichen oder weniger wird wieder eingesetzt, wie ein früher vergebener kurzer
  Ersatzwert. Aktualisieren Sie jede Instanz eines Servers: Eine, die noch 0.10.0 ausführt, gibt neuen
  kurzen Geheimnissen kurze Ersatzwerte, und auch diese bleiben.
- Behoben: Eine Anfrage, die Latet ablehnt, bevor es sie maskiert (ihre Maskierung schlägt fehl oder,
  auf einem Server, ihr Inhalt würde über `max_request_mb` hinaus dekodiert), erschien im Verlauf als
  ungelesen gesendet, mit einem Fehler, obwohl nichts gesendet worden war. Sie erscheint jetzt als
  blockiert und nicht gesendet, mit ihrem Grund in den Worten von Latet und der Größe ihres Inhalts,
  und auf einem Server zählt die Metrik der Stopps (`latet_agent_stops_total`) sie.
- Behoben: Ein Text, der maskiert wurde, bevor der Tresor einen Wert um einen bereits darin maskierten
  Wert herum gelernt hatte, ließ den Rest dieses Werts im Klartext, wenn er erneut maskiert wurde. Eine
  IBAN, die auf beiden Seiten an Buchstaben hing (`MarioIT60X0542811101000000123456Ferri`) und einen
  dem Tresor bekannten geheimen Wert enthielt, hatte nur diesen geheimen Wert maskiert; sobald ein
  späterer Text dem Tresor die ganze IBAN beigebracht hatte, zeigte derselbe Text, erneut so maskiert,
  wie er vorher maskiert worden war (durch einen späteren Aufruf der Anwendungen, in einer neuen
  Unterhaltung oder innerhalb desselben Aufrufs oder derselben Anfrage), noch die übrigen Zeichen der
  IBAN. Ein ganz gelernter Name (`Mario Rossi`) um einen früher maskierten Nachnamen (`Rossi`) ließ
  `Mario` auf dieselbe Weise im Klartext. Die abschließende Prüfung stoppte das nicht, da kein ganzer
  Wert im Klartext stand. Ein solcher Text wird jetzt erneut maskiert, ganz. Auch der Text einer
  Unterhaltung, der nie hinausging (seine Anfrage blockiert oder aufgegeben), wird neu maskiert; einer,
  der hinausging, wird wieder so gesendet, wie er hinausging, wie bisher.
