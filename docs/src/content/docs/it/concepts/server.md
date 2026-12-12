---
title: Latet su un server
description: Spazi, archiviazione, impostazioni condivise e confine di fiducia di un server di Latet.
---

Un server di Latet riceve le richieste protette dagli agenti connessi. In modalità gateway
le maschera prima di inoltrarle al provider del modello e ripristina il percorso di ritorno
protetto; le richieste riconosciute come Claude Code usano il plugin e il confine di sola
verifica descritto sotto. I dati originali possono raggiungere il server di Latet. Usare
un server cambia di chi devi fidarti; non rende infallibile il rilevamento e non protegge
il traffico che non raggiunge Latet.

## Client connessi

Il computer deve usare il percorso del server e mantenere private le associazioni di
connessione e credenziali. Il mascheramento sul server copre i client gateway. Claude Code
richiede anche il plugin: nel terminale Windows connesso supportato, l'associazione privata
del processo ausiliario e le impostazioni attendibili scelgono il bridge del server.
Il token personale del processo ausiliario passa tramite stdin; l'associazione di metadati non
conserva token.
Un'associazione assente o non sicura ferma quel percorso.

Per le richieste riconosciute come Claude, il plugin maschera le descrizioni degli strumenti,
e il controllo finale del server legge anche le descrizioni, gli schemi dei parametri e gli
esempi degli strumenti: un valore rimasto in chiaro in questi elementi ferma la richiesta. I marcatori della richiesta
non provano che il plugin sia stato eseguito. Leggi il [perimetro della protezione](../protection-scope/)
per questa eccezione limitata e i controlli separati sugli schemi di output.
[Connettere un computer](../../getting-started/server/) descrive l'applicazione della configurazione
agli agenti, la diagnostica, il reinvio dell'identità e la disconnessione.

Se Latet è disattivato in una cartella, una richiesta che un'istanza riceve per quella cartella prima che il plugin
l'abbia comunicato al server viene mascherata come se Latet fosse attivo: nel dubbio protegge.

### Il token e la chiave di un computer

Quando un computer si connette, il server gli dà due segreti, ciascuno mostrato una volta sola. Il
**token** va agli agenti: Claude Code lo tiene nelle impostazioni e nell'ambiente
(`LATET_BRIDGE_TOKEN`), dove ogni comando che esegue può leggerlo. Da ovunque il server sia
raggiungibile, il token apre il bridge del plugin e il proxy dello spazio (chi lo possiede può far
mascherare testi nello spazio e far rimettere i valori reali al posto dei valori fittizi che questi
contengono), dice di chi è e revoca se stesso. La **chiave del computer** resta nell'archivio delle credenziali del computer, o nel file
privato del token, e nessun agente la riceve: il server la chiede anche prima di dare un link di
accesso alla dashboard o di aggiungere qualcosa all'identità della persona, così il token da solo non
apre mai la dashboard, dove ogni originale può essere mostrato, e non riduce mai la protezione della
persona: l'unica modifica che può fare alle sue impostazioni è aggiungere una destinazione per un
indirizzo, che non riduce nulla. La chiave impedisce a un token trapelato (dall'ambiente, dalle
impostazioni, da un log o con un solo `curl`) di aprire la dashboard; non ferma un comando scritto per
leggerli entrambi dall'archivio delle credenziali. Su un computer connesso `latet dashboard` e
`latet identity send` rifiutano di essere eseguiti da un agente, e `latet disconnect` li dimentica
entrambi.

### Cosa resta sul computer

- **Il `latet.yaml` di un repository non si applica.** Il server non legge alcun file del computer:
  ciò che un team condivide nel file del progetto (un profilo più rigoroso, i suoi termini e
  riconoscitori) non raggiunge le richieste di una persona connessa. In un progetto così
  `latet doctor` e `latet claude` lo segnalano. Impostalo nella tua dashboard: importa il `latet.yaml`
  del progetto in **Regole** con **Importa le regole**.
- **Il controllo dei file CLAUDE.md**, che Claude Code dà al revisore della modalità auto, avviene
  sul computer, in `latet doctor`.
- **Claude Code tramite un server richiede un terminale Windows** in questa versione. Su Linux e
  macOS il suo plugin trattiene ogni prompt, e Latet lo segnala subito là dove lo applicherebbe. La
  modalità print (`claude -p`) è trattenuta su ogni computer connesso.

### Certificati e connessioni proprie degli agenti

Ogni agente considera attendibile il certificato del server tramite una propria variabile, che Latet imposta:
`NODE_EXTRA_CA_CERTS` per Claude Code e OpenCode, `CODEX_CA_CERTIFICATE` per Codex. Si aggiunge a ciò che
l'agente considera già attendibile, e la copia che Latet scrive mantiene i certificati che la persona vi aveva indicato, per
esempio l'autorità della sua azienda. Un certificato autofirmato arriva agli agenti solo nella forma che gli dà
`latet server certificate --make`, limitato al nome o all'indirizzo del server; un certificato dell'autorità
dell'azienda funziona così com'è.

All'avvio gli agenti chiamano anche i propri produttori, fuori da Latet: Claude Code `api.anthropic.com`, con la
sua chiave API, a meno che il traffico non essenziale sia disattivato nelle sue impostazioni; Codex `chatgpt.com` e
`api.github.com` per i suoi plugin; OpenCode il registro npm e GitHub. Nessuna di queste chiamate porta l'indirizzo
dello spazio, la sua chiave di percorso o il token. Dove il server deve essere l'unica via verso i modelli, blocca
gli host dei provider dei modelli, tra cui `api.anthropic.com` e `chatgpt.com`, e disattiva il traffico non
essenziale di Claude Code; l'elenco dei plugin di Codex allora non funziona. Per esempio:

```text
allow  latet.acme.lan:443                        # the Latet server
allow  api.github.com:443, github.com:443        # Codex's plugins and OpenCode's start-up, if wanted
allow  registry.npmjs.org:443                    # OpenCode's start-up, if wanted
deny   api.anthropic.com:443, chatgpt.com:443    # the models only through the server
deny   every other host of the AI providers
```

## Spazi e istanze

Ogni persona e ogni chiave API ha uno spazio separato, con cassaforte, cronologia e impostazioni
propri. I computer di una persona condividono quello spazio. Una chiave API rappresenta
un programma, non ha una dashboard personale e riceve le impostazioni dall'amministratore.

Un'istanza è un processo server di Latet in esecuzione. Più istanze possono servire lo
stesso indirizzo HTTPS pubblico dietro un bilanciatore di carico, usando lo stesso database
PostgreSQL, Valkey e la stessa chiave principale, e una macchina può eseguirne diverse, dette
worker. PostgreSQL conserva lo stato durevole; Valkey coordina quello temporaneo. Le richieste non
richiedono affinità di sessione. Aggiungere istanze non crea copie separate dello spazio di una
persona. I requisiti dei servizi sono in [Gestione del server](../server-operations/).

La cassaforte di una persona è conservata in PostgreSQL, come quella di una chiave API. Un'istanza
che serve la persona la tiene intera in memoria quando ha 35.000 valori o meno al momento in cui lo
spazio viene costruito; oltre, tiene i valori usati più di recente dalla persona, le impronte delle
parole della cassaforte e ogni valore che nessuna parola di un testo trova, e cerca gli altri in
PostgreSQL quando un testo ne ha bisogno. Prima di ogni richiesta legge in PostgreSQL che cosa hanno
cambiato le altre istanze, così un valore conservato o dimenticato su un'istanza prima che una
richiesta cominci è visto da quella richiesta su qualsiasi altra. Una persona la cui cassaforte
contiene valori conservati prima di Latet 0.10.0 viene servita come la serviva la 0.10.0 finché il suo
spazio non viene ricostruito dopo che le loro parole sono state create: il suo spazio tiene in memoria
tutta la sua cassaforte, qualunque sia la sua dimensione, e non legge nessun contatore delle modifiche,
così un valore che un'altra istanza conserva vi arriva con il suo messaggio o, quando il messaggio va
perso, con il controllo successivo del battito.

## Cosa conserva il server

I valori e i valori fittizi nella cassaforte, testi e immagini registrati e le impostazioni di uno
spazio sono cifrati con la chiave dell'identità. Questa è cifrata con la chiave principale
del server; le impostazioni condivise sono cifrate con la chiave principale. Conserva
la chiave principale separatamente dai backup del database. Senza la chiave corrispondente
non è possibile recuperare i dati cifrati.

Alcuni metadati restano leggibili in PostgreSQL: nomi e indirizzi email delle identità, identificatori esterni,
etichette, permessi e date dei token, nomi delle regole della cassaforte, contatori e date, oltre ad attori,
azioni, oggetti delle azioni, identificatori, conteggi e indirizzi client del registro amministrativo. Gli identificatori
di progetto e conversazione nella cronologia usano hash con chiave. Ogni cassaforte, di una persona come di una
chiave API, conserva anche le parole dei suoi valori e dei suoi valori fittizi come hash con chiave, che servono
a trovarli in un testo, e accanto a ogni parola la sua impronta, un'impronta di 64 bit calcolata con una chiave
derivata da quella dell'identità, che le istanze tengono in memoria, con il conteggio della modifica che ha scritto la
riga per ultima. Un hash o un'impronta non mostra alcuna parola: chi legge il database vede quali righe di
un'identità condividono una parola, quante sono, e dai conteggi quali righe sono cambiate e in che ordine. Le
impronte della stessa parola di un'altra identità sono diverse. Le righe della cronologia di una chiave API e le
risposte ricordate dal suo revisore locale conservano hash con chiave delle voci e dei valori della cassaforte
che nominano, così che un oblio li trovi: chi legge il database può capire quali righe nominano la stessa voce o
lo stesso valore, mai quale valore sia. Le righe di una persona non ne conservano. Ogni cassaforte conserva
l'hash con chiave di ogni valore fittizio che ha ritirato (quello di un valore dimenticato, o uno sostituito),
così che nessun altro valore lo riceva: mostra quanti valori fittizi sono stati ritirati, mai quali. Valkey usa
nomi derivati con chiave, payload sensibili cifrati e messaggi di coordinamento firmati.

Da Latet 0.18.0 ogni cassaforte conserva anche le chiavi compatte, con cui un ripristino controllato e la
conversazione di un agente trovano un valore fittizio che un modello ha scritto in un altro formato
([ripristinare le risposte](../restoring-answers/)). Per ogni voce di un numero di telefono, un IBAN, un
numero di carta, una partita IVA o un documento d'identità nazionale: gli hash con chiave delle lettere e
cifre del suo valore fittizio e del suo valore, in ordine, e del numero nazionale di un telefono, senza
prefisso internazionale, ciascuno dove contiene una cifra; la riga di un valore fittizio conserva anche
l'hash con chiave delle lettere e cifre del suo valore, così che due voci di uno stesso valore in due
formati si leggano come una. Per ogni persona: l'hash con chiave di ogni parola di almeno 3 lettere del
valore fittizio, mai del valore. Ogni tipo di chiave (di un valore fittizio o di un valore, di un numero
intero o nazionale, di una parte di nome) è calcolato sotto un'etichetta propria, così due tipi non danno
mai lo stesso hash. Un valore fittizio che lascia la sua voce (il suo valore dimenticato, o il valore
fittizio rinnovato) conserva le sue chiavi come righe ritirate, di nessuna voce, così che nessun nuovo
valore fittizio le prenda. Una voce di cui non si possono calcolare le chiavi (una che non si apre, una
persona il cui valore fittizio non ha parole di almeno 3 lettere, un valore fittizio e un valore di sole
lettere) ha una riga che nessuna chiave dà, così che il conteggio delle voci con le chiavi calcolate
possa essere completo. Queste righe non contengono alcun valore né valore fittizio. Ognuna ha la sua
impronta, come la riga di una parola, quella del suo tipo, con il numero della modifica che l'ha scritta
per ultima: le istanze tengono le impronte in memoria e chiedono a PostgreSQL solo una chiave che ne ha
una. Dalle righe chi legge il database impara, dentro un'identità, quali voci contengono uno stesso
numero scritto in formati diversi, cosa che gli hash delle loro parole non mostrano; quali valori
fittizi di persone hanno in comune un nome o un cognome; quante chiavi ha ogni voce, e di
quali tipi, perché il tipo di ogni riga è in chiaro (una chiave di un valore del tipo
`value-national` dice che il suo numero di telefono reale era scritto con `+` o `00`); quanti valori
fittizi sono stati ritirati con le loro; e dai numeri delle modifiche, quali righe sono cambiate e in
che ordine. Le impronte non mostrano più di quanto mostrino gli hash. Come per le parole, gli hash e le
impronte sono calcolati con una chiave propria dell'identità: quelli dello stesso numero di un'altra
identità sono diversi.

La cifratura dei dati archiviati non nasconde gli originali al server in esecuzione né
al suo operatore. Le viste autorizzate della dashboard ricevono gli originali nel browser.
Un amministratore può emettere il codice di registrazione di una persona e usarlo per
accedere alla sua dashboard; l'operazione viene registrata. Può anche configurare un
servizio di revisione che riceve testo originale. Devi quindi fidarti degli amministratori,
di chi gestisce l'infrastruttura e del revisore. Cifratura e firme non impediscono a chi
può scrivere nel database di ripristinare uno stato valido precedente.

Cancellare la cronologia registrata rimuove gli scambi di questo spazio, non la cassaforte.
Non elimina backup, trascrizioni degli agenti, registrazioni del provider o copie già ricevute da un browser.

## Impostazioni condivise e regole proprie

Le impostazioni condivise sono ciò che serve al server per funzionare, uguale per ogni spazio: le
destinazioni verso cui possono andare le richieste, il revisore locale condiviso, il
riconoscimento del testo, la cronologia e la sua conservazione. Le impostano gli amministratori.
Le regole di protezione (termini, riconoscitori, il profilo, i criteri e il resto) sono proprie di
ogni identità: le persone impostano le loro nella dashboard, e un amministratore imposta quelle di
una chiave API con `latet server config --key` e `latet server rules --key`.

Un team condivide le sue regole a mano: una persona le esporta (**Esporta le regole** nella pagina
**Regole** della dashboard, o `latet rules export` su un computer non connesso a un server) e
ciascuno importa il file nella propria dashboard. [Esportazione e importazione](../export-import/)
descrive il file. Le regole impostate per tutti, che nessuno può allentare, sono le
[regole bloccate](../../enterprise/locked-rules/) dell'Enterprise Edition di un server.

Una modifica condivisa che riduce la protezione, come una destinazione spostata o il revisore
disattivato, attende l'approvazione della persona. Fino ad allora restano in vigore le impostazioni più
rigorose già approvate. Salvare modifiche personali non approva la modifica condivisa in attesa,
nemmeno se il salvataggio contiene lo stesso elemento. Un salvataggio personale non può rimuovere
silenziosamente una destinazione impostata per tutti.

Per una chiave API non c'è nessuno che approvi una modifica del genere: arriva subito allo spazio
della chiave, anche quando riduce la protezione, quindi controlla che cosa fa ai tuoi programmi una
modifica alle impostazioni condivise prima di farla.

Distingui questi esiti del salvataggio:

| Risultato | Significato |
| --- | --- |
| `409 settings_stale` | Le impostazioni sono cambiate dopo la lettura della pagina; nulla di questo salvataggio è stato conservato. Ricarica prima di modificarle ancora. |
| `409 settings_change_waits` | Al momento non è possibile combinare la modifica in attesa con le impostazioni approvate; nulla di questo salvataggio è stato conservato. |
| `409 settings_saved_change_pending`, `saved: true` | Le tue modifiche sono state conservate, ma l'aggiornamento della proposta in attesa non è riuscito. Ricarica e controlla la modifica in attesa; non ripetere il salvataggio alla cieca. |
| `409 settings_terms_too_long` | Un termine supera la lunghezza accettata; nulla di questo salvataggio è stato conservato. |

Anche altri limiti o errori di archiviazione possono impedire un salvataggio. Un errore
HTTP da solo non dimostra che nulla sia stato scritto; conserva il motivo restituito
e l'eventuale indicazione di un salvataggio parziale.

### Le destinazioni proprie di una persona

Una destinazione che una persona imposta nelle proprie impostazioni non porta mai nella rete del server. Un
indirizzo privato, unique-local, di NAT carrier-grade, di loopback, link-local, multicast o riservato viene
rifiutato, scritto come indirizzo o come nome che vi si risolve; e così le forme IPv6 che portano un indirizzo IPv4 o
conducono a un gateway (6to4, Teredo, prefissi NAT64). Su una rete con NAT64 il server ne scopre i prefissi come
descrive l'RFC 7050, e finché non li conosce non raggiunge alcun indirizzo IPv6 che un NAT64 potrebbe tradurre: un
nome che ha anche un indirizzo IPv4 va lì. Un nome viene risolto di nuovo quando il server si connette, e la
richiesta va a un indirizzo che è stato controllato: il primo che risponde, nell'ordine dato dal sistema (prima
quello con una connessione ancora aperta), il successivo provato solo quando la connessione al precedente non è
riuscita, prima che fosse inviato qualcosa della richiesta. Per queste destinazioni non si usa alcun proxy. Solo un
amministratore, nelle impostazioni condivise, imposta una destinazione dentro la rete.

Un server solo IPv6 dietro un DNS64 sul prefisso noto non raggiunge quindi alcuna destinazione propria di una
persona raggiungibile solo in IPv4.

## I limiti di uno spazio

- **Regole:** le impostazioni proprie di una persona contengono al massimo 500 riconoscitori, 500 regole di
  campo e 500 pattern di valori da non mascherare mai, contati sulle impostazioni e su tutti i loro progetti. Un
  salvataggio oltre questi limiti viene rifiutato.
- **Progetti:** al massimo 200 per ogni persona.
- **Valori:** un valore più lungo di 16.384 caratteri viene oscurato invece che sostituito con un valore
  fittizio, e non viene mai conservato né ripristinato; un termine contiene al massimo 8.192 caratteri.
- **Memoria:** un'istanza, e ogni worker, dà ai suoi spazi 2 GiB fissi, e uno spazio ne usa al massimo la
  metà, con fino a un ottavo di quella metà in più per i suoi rilevatori (128 MiB). Uno spazio arrivato alla sua
  quota non impara nuovi valori: una richiesta che ne porta uno viene fermata con un messaggio che lo spiega,
  finché non si dimenticano valori nella dashboard, non si riducono regole o progetti, o non si dà più memoria
  al server.
  Nessuno spazio di un'altra persona viene chiuso per fare posto. Ciò che i rilevatori occupano in più non ferma
  mai un valore.
- **Le statistiche** contano gli ultimi 100.000 scambi, e una persona tiene le sue dieci sessioni della
  dashboard più recenti.

## Il confine della protezione

Latet può esaminare soltanto le richieste supportate che passano attraverso di esso.
Se le regole aziendali richiedono che tutto il traffico verso i modelli passi dal server,
la rete deve impedire ai computer di raggiungere direttamente i provider dei modelli. Configura e
mantieni questa restrizione al confine della rete; Latet non la installa né la applica.
Il traffico di rete arbitrario degli strumenti è fuori da questa garanzia.

[Cosa è protetto e cosa no](../protection-scope/) descrive i limiti di rilevamento,
immagini e protocolli. Contenuti non supportati possono essere rifiutati o trattenuti
su un percorso server protetto; un indicatore storico o un endpoint disponibile del
provider non ne dimostra il supporto. Il server non può leggere il repository di un
computer connesso solo perché un progetto appare nella dashboard. Le informazioni sul
progetto che possiede sono quelle che gli sono state fornite.

Per i comandi amministrativi, parti da [Amministrare un server di Latet](../../getting-started/server/).
