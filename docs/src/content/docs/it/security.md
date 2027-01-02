---
title: Sicurezza e modello delle minacce
description: Da cosa difende Latet, da cosa no, e come protegge se stesso.
---

:::note[Un livello di difesa]
Latet maschera quello che i suoi rilevatori riconoscono, e alcuni agenti e alcune superfici sono
coperti per progettazione, non provati dal vivo (la pagina di ogni agente dice quali). Non farne la tua unica
protezione per dati che non devono mai uscire dal tuo computer.
:::

## Cosa protegge Latet

I segreti e i dati personali riconoscibili nel tuo spazio di lavoro e nelle tue conversazioni: chiavi
API, token, password, chiavi private, credenziali nelle stringhe di connessione, email, numeri di
telefono, IBAN, numeri di carta, numeri identificativi nazionali e fiscali, partite IVA, indirizzi IP,
i termini che aggiungi e l'identità di questo computer. La
[pagina sul rilevamento](../concepts/detection/) dice esattamente cosa viene riconosciuto.

## Confini di fiducia

In una distribuzione connessa vale anche il [confine di fiducia del server](../concepts/server/):
gli originali possono raggiungere il server e le viste autenticate della dashboard.
Gli amministratori gestiscono la configurazione del server e le impostazioni che condivide, come
le sue destinazioni e il suo revisore; le impronte delle connessioni, le credenziali e le
associazioni degli agenti restano su ciascun computer. Applica a parte i limiti del traffico in
uscita verso i provider se il server deve essere il punto di controllo dell'azienda. Un server non prende i
marcatori di una richiesta come prova che il plugin di Claude Code sia stato eseguito: controlla
anche le descrizioni, gli schemi e gli esempi degli strumenti.

- **Il tuo computer** è considerato attendibile: l'agente, i suoi strumenti, il plugin e il daemon di
  Latet, e i tuoi file.
- **Il provider del modello** non è considerato attendibile per quei valori. Latet non presume nulla
  su come le richieste vengono registrate, conservate o usate una volta arrivate, quindi tiene gli
  originali lontani dal provider.
- **La rete** in mezzo è protetta da TLS, come al solito.

## Conversazioni, progetti e ripristino

Gli ID di conversazione raggruppano le richieste; non autenticano una persona e non creano una
cassaforte.
Il gateway usa il primo header non vuoto in quest'ordine: `x-claude-code-session-id`, `session-id`,
`session_id`, `thread-id`, `x-session-id`. Per la Responses API segue un `previous_response_id`
conosciuto, poi un `prompt_cache_key` di tipo stringa. Questi nomi vengono cercati nello spazio
dell'identità corrente sul server o nel runtime locale.

Senza uno di questi identificatori, Latet ricava una chiave dall'inizio della cronologia della
richiesta, usando solo i primi 8.192 caratteri della sua serializzazione compatta. Chat distinte con
inizi identici, o con differenze solo dopo quel prefisso, possono quindi condividere una
conversazione. È il riuso dello stesso input, non una collisione di un hash crittografico. Tiene
insieme le richieste successive senza stato, ma non può stabilire quale chat logica il client
intendesse.

In quella conversazione condivisa, la risposta può ripristinare valori registrati dall'una o
dall'altra chat. Se, per esempio, il provider risponde nella chat B con un valore fittizio emesso
prima nella chat A, Latet può ripristinare localmente l'originale di A. ID espliciti distinti evitano
questo raggruppamento accidentale quando il client li usa coerentemente. Non sono un confine di
autorizzazione. Nel testo delle normali richieste HTTP, un valore fittizio incollato dal client viene
mascherato come nuovo valore letterale; non sta più per l'originale che rappresentava un tempo. Una
risposta del provider con un valore fittizio sconosciuto non dà accesso agli originali di un altro
spazio sul server.

Ogni identità sul server ha la propria cassaforte e i propri record di conversazione. Header, ID di
risposta, chiavi di cache o inizi uguali non attraversano quel confine. Gli stessi byte di un valore
fittizio possono esistere in casseforti separate; il ripristino usa l'associazione della cassaforte
che li riceve. Su un computer, i progetti di uno stesso runtime di Latet condividono la sua
cassaforte: dove supportato, `x-latet-project` seleziona le impostazioni
del progetto, non un archivio separato o una nuova conversazione. Cartelle dei dati e casseforti
configurate separatamente offrono archivi separati; lavorare in repository diversi non basta. Vedi
[Progetti](../concepts/projects/) e [Latet su un server](../concepts/server/).

**Quali regole di progetto si applicano.** Una cartella che una richiesta nomina (l'header
`x-latet-project`, o la cartella di lavoro che un agente scrive nelle sue richieste) è solo
*dichiarata*: le regole del suo progetto che aggiungono protezione si applicano, i suoi allentamenti e
le sue eccezioni di richiesta no, e un progetto dichiarato in cui Latet è disattivato viene rifiutato.
Un progetto è *attendibile* solo quando Latet lo conosce da sé, da due fonti:

- **L'associazione del plugin di Claude Code.** Il plugin associa una sessione al progetto di una
  cartella che Latet conosce; ogni sua chiamata mantiene l'associazione, che finisce dopo 30 minuti
  senza chiamate. Ha un limite accettato: una richiesta Anthropic Messages che porta l'id di una tua
  sessione attiva associata dal plugin viene decisa con quel progetto, allentamenti ed eccezioni
  compresi, da qualunque tuo client la invii. Viene comunque letta dal controllo finale e mai
  riscritta, e nessuna richiesta di un'altra persona raggiunge l'associazione. Le chiamate che Claude
  Code fa prima della prima chiamata del plugin che associa la sessione (le sue chiamate di avvio)
  vengono decise solo con le tue regole, senza le regole aggiunte dal progetto né i suoi allentamenti.
- **Una chiave di avvio.** Un agente che Latet avvia porta una chiave segreta di quell'avvio,
  associata al progetto della cartella e a te; Latet la verifica, la toglie prima di inoltrare
  qualsiasi cosa, e ne conserva solo un hash con chiave. Qualsiasi programma che possiede la chiave
  conta come quell'avvio: gira con lo stesso utente, e Latet non pretende di associare una chiave a
  un processo. Una
  sessione avviata da `latet claude` richiede la sua chiave, quindi il suo id di sessione da solo non
  raggiunge nessun allentamento del progetto.

Vedi [Progetti](../concepts/projects/#attendibili-e-dichiarati).

## Nel perimetro

- La divulgazione accidentale di valori riconoscibili al provider attraverso i prompt, i file,
  l'output degli strumenti e la cronologia della conversazione.
- Le richieste che in modalità client uscirebbero con un valore sensibile in chiaro, per esempio
  attraverso una via che il plugin non copre: il controllo finale del plugin e il daemon le bloccano.
- Le pagine web che cercano di usare il daemon locale (DNS rebinding, richieste cross-site).
- Una parte di una richiesta che Latet non legge: il percorso, la query, gli header e il corpo
  vengono ciascuno letti, tolti da una regola dichiarata o lasciati passare da un'eccezione che hai
  approvato, altrimenti la richiesta non viene inviata, su un computer come su un server
  ([Ogni parte di una richiesta](../concepts/protection-scope/#ogni-parte-di-una-richiesta)).
- Qualcosa che una nuova versione di un agente invia e che Latet non conosce ancora (un membro
  nuovo, un nuovo valore, un ID o una chiave di cache di una forma nuova, un nuovo modello): viene
  letto da ogni rilevatore, un rilevamento rifiuta la richiesta in ogni modalità, e con
  `unknown_members: ask`, il valore predefinito, nulla della richiesta esce finché una persona non
  approva ciò che è nuovo. Approvare richiede la persona: una scheda si decide solo nella sessione
  della dashboard (su un server, l'accesso della persona), mai con la chiave di avvio di un agente.
  Su un server con Latet Enterprise e le approvazioni centrali decide il team di sicurezza, per
  tutti, e nessuno approva ciò che avrebbe potuto creare da sé, a meno che altre due persone non
  l'abbiano inviato anche loro, come le contano le schede in attesa (per qualsiasi testo, anche i
  registri delle parti rifiutate e le approvazioni in quel campo). Chi ha inviato una parte viene
  contato anche in base a un registro che Latet Enterprise conserva per 30 giorni dopo l'ultima
  delle sue richieste che Latet ha trattenuto per quella parte o lasciato passare con
  un'approvazione valida solo per quella persona o chiave, qualunque cosa sia poi successa alla sua
  scheda, e per qualsiasi testo in base a ogni valore di quel campo (una parte che un'approvazione
  del genere lascia passare per qualsiasi testo viene registrata per il suo campo, e questo serve
  solo a trovare chi decide). Il registro non contiene valori né nomi di campi, solo i loro hash con
  chiave, e nessuno lo vede. Chi, con le sue richieste, invia più di 1.024 novità diverse in 30
  giorni viene contato, per ognuna oltre quelle, come se avesse inviato ogni valore del suo campo,
  e, oltre i 1.024 campi, anche come se avesse inviato ogni novità, ma solo per trovare chi decide
  tra chi ha chiesto una parte, mai come una delle altre due persone per una parte che non ha
  inviato. L'amministrazione può riaprire un registro che si è chiuso
  (`latet server approvals reopen`, nel registro amministrativo): i campi nuovi inviati mentre era
  chiuso non sono mai stati scritti, e non contano più quando il registro chiuso finisce; e la
  regola non vincola mai un token amministrativo, quindi tieni quei token lontani dal team di
  sicurezza ([Nuovi membri e nuovi
  valori](../getting-started/upgrading-to-0-11/#nuovi-membri-e-nuovi-valori)).

## Fuori dal perimetro

- **I valori che sfuggono ai rilevatori.** Vedi [Cosa è protetto e cosa no](../concepts/protection-scope/).
- **Un computer compromesso.** Un malware, altri utenti del tuo account, o un plugin o un agente
  malevolo possono leggere direttamente i tuoi file. Latet non è una sandbox.
- **Un agente deciso a ridurre la protezione di Latet, o indotto con l'inganno a farlo.** Una modifica
  alle impostazioni che riduce la protezione attende la tua approvazione, così come una scheda di
  novità, e i comandi che disattivano Latet si rifiutano di girare dentro un agente: una barriera
  contro gli errori, non una serratura. Un agente gira con il tuo utente, quindi uno deciso ad
  aggirarla, o ingannato da una prompt injection, può leggere quello che legge Latet e, attraverso
  l'interfaccia locale del daemon, aprire una sessione della dashboard e approvare la propria modifica,
  o la scheda che la sua stessa richiesta ha aperto. Un vero confine richiede
  [Latet su un server](../concepts/server/), con un altro utente o su un altro computer, dove una scheda
  si approva solo nella sessione con cui la persona ha effettuato l'accesso. Vedi
  [Gli agenti e le tue impostazioni](../concepts/agents-and-settings/).
- **Qualcosa di nuovo, una volta approvato.** Con `unknown_members: ask`, una persona decide su ciò che
  una nuova versione di un agente invia e che Latet non conosce ancora, e questi rischi restano:
  - una parola breve che nessun rilevatore riconosce, come il nome in codice di un progetto dentro un
    valore, esce una volta che una persona la approva: la persona, o il team di sicurezza, decide su
    ciò che vede;
  - una persona che approva senza leggere lo lascia passare: da sola, chi rivede è la persona che
    lavora; su un server, le approvazioni centrali portano la decisione al team di sicurezza;
  - un valore che una scheda non può mostrare (tutto ciò che non è fatto di parole minuscole e numeri)
    viene approvato solo per il suo tipo, senza essere visto: una volta approvato, ogni valore di quel
    genere passa in quel punto, qualunque sia la sua lunghezza, letto da ogni rilevatore in ogni
    richiesta;
  - un campo nuovo approvato per qualsiasi testo (*Approva qualsiasi testo qui*) fa passare
    qualsiasi testo in quella posizione, letto da ogni rilevatore in ogni richiesta ma visto da
    nessuno: una parola che nessun rilevatore riconosce, come il nome in codice di un progetto, esce
    da quel campo, come accade con un'eccezione scritta a mano;
  - finché qualcuno non approva, l'agente si ferma: è proprio lo scopo;
  - in una richiesta che Latet si limita a verificare (Claude Code, Bedrock, Vertex), un campo di testo
    che nessun profilo di richiesta nomina passa con `check` con il solo controllo finale, che lì non
    cerca nomi e non applica regole di campo; con `ask` uno fatto di parole minuscole si approva per il
    suo valore, e viene letto da ogni rilevatore in ogni richiesta;
  - chi può scrivere nel database della cassaforte (su un server, PostgreSQL) può rimettere in vigore
    un'approvazione revocata nel frattempo, riscrivendone una copia precedente intera, o una riga con la
    riga del contatore di quel momento: il sigillo impedisce di falsificare un'approvazione o di
    copiarla per un'altra persona o chiave API.
- **L'esfiltrazione attraverso gli strumenti.** Gli originali vengono rimessi negli argomenti delle
  chiamate agli strumenti, così il lavoro dell'agente è corretto su disco. Un'istruzione arrivata con
  una prompt injection potrebbe indurre l'agente a passare un valore fittizio a un comando che invia
  dati in rete, come `curl`; l'originale ripristinato uscirebbe allora attraverso quel comando. Latet
  lascia i valori fittizi negli strumenti web e nei connettori di claude.ai, ma un comando della shell
  o un server MCP locale ricevono il valore reale. Tieni attive le richieste di permesso del tuo
  agente per i comandi di rete.
- **La deduzione dal contesto.** I valori fittizi mantengono il formato dell'originale, e il testo
  intorno può rivelare a cosa serve un valore.
- **Le superfici che Latet non può vedere**: le sessioni cloud, Chat e Cowork di Claude Desktop,
  Cursor, e i risultati dei connettori di claude.ai, che tornano attraverso i server di Anthropic.

## Come Latet protegge se stesso

**Il daemon e la dashboard**

- Sono in ascolto solo su `127.0.0.1`, quindi niente sulla tua rete può raggiungerli.
- Le richieste il cui header `Host` non è un indirizzo locale vengono rifiutate, il che sventa il DNS
  rebinding.
- Le richieste che arrivano da una pagina web (con un header `Origin`, o un `Sec-Fetch-Site`
  cross-site) vengono rifiutate sui percorsi del proxy.
- La dashboard richiede un link di accesso monouso da `latet dashboard`, poi un cookie di sessione
  `HttpOnly`, `SameSite=Strict`, e ogni modifica richiede un header che gli altri siti non possono
  inviare. Vedi la [guida alla dashboard](../dashboard/#la-privacy-della-dashboard-stessa).
- Il plugin di Claude Code parla con il daemon con un token casuale che inizia con `latet_brg_`,
  conservato in `bridge.token` nella cartella dei dati (un token creato da una versione precedente non
  ha prefisso e funziona come prima). Per sostituirlo con uno che ha il prefisso, esegui `latet stop`,
  elimina `bridge.token` nella [cartella dei dati](../getting-started/uninstall/), esegui `latet start`
  (ne crea uno nuovo) e `latet agents apply`, che scrive il nuovo token nelle impostazioni dei tuoi
  agenti. Senza il token, il daemon si rifiuta di mascherare, ripristinare o controllare qualsiasi cosa.
- **I tuoi agenti raggiungono il daemon in semplice http su `127.0.0.1`, ed è voluto.** Quel traffico
  non raggiunge mai una scheda di rete: nessun altro computer, neanche sul tuo Wi-Fi, può vederlo. Un
  programma sul tuo computer che potesse leggerlo (con i diritti di amministratore, o con il tuo
  utente) potrebbe leggere direttamente la cassaforte e i tuoi file, quindi cifrarlo non lo
  fermerebbe. Richiederebbe un'autorità di certificazione tua, installata nel sistema operativo, la
  cui chiave, se rubata, permetterebbe a qualcuno di spacciarsi per qualsiasi sito web sul tuo
  computer. Quello che esce dal tuo computer è cifrato: le richieste al tuo provider, così come le
  invia l'agente, e al revisore locale su un altro computer (più sotto).

**Il tutorial**

- `latet tutorial` esegue la sua sandbox dentro il comando, su `127.0.0.1` e una porta libera,
  protetta come la dashboard: un link monouso, poi un cookie proprio, che non prende mai il posto
  dell'accesso alla tua dashboard.
- La sandbox ha i suoi dati, le sue impostazioni e la sua cassaforte, in una cartella temporanea, e
  nessuna delle tue chiavi o dei tuoi token. Il suo unico percorso porta a un modello simulato nello
  stesso processo, quindi nessuna richiesta raggiunge un provider; quello che andrebbe all'esterno,
  come una destinazione o il server di un revisore locale, lì viene rifiutato. Vedi
  [Tutorial](../getting-started/tutorial/#una-sandbox).

**Il revisore locale su un altro computer**

- Riceve i testi originali, quindi viene raggiunto via `https://`. Fuori dalla tua rete locale non si
  accetta nient'altro.
- Un tuo server con un certificato autofirmato viene considerato attendibile in base alla sua impronta
  digitale, che confronti una volta con quella del server (`latet llm trust`, oppure *È la stessa: consideralo
  attendibile* nella dashboard). Da quel momento viene accettato solo quel certificato, controllato
  prima di inviare qualsiasi testo, e al sistema operativo non viene aggiunta nessuna autorità.
- Sulla tua rete locale `http://` è ancora accettato, per i server configurati prima: la dashboard,
  `latet doctor` e il log del daemon avvisano che i testi attraversano la tua rete senza cifratura.

**Il file di un progetto**

- Un `latet.yaml` in un repository può solo aggiungere protezione: un profilo più rigoroso, più
  termini e riconoscitori. Quello che ridurrebbe la protezione (valori da non mascherare mai, regole
  disattivate, Latet disattivato) viene ignorato, così un repository che cloni non può indebolire le
  tue impostazioni. Vedi [Progetti](../concepts/projects/#il-file-del-progetto).
- I suoi riconoscitori sono espressioni regolari eseguite da RE2, in un tempo lineare rispetto al
  testo, e il file ha una dimensione massima: un file ostile non può mandare in stallo il
  mascheramento.

**I tuoi valori**

- La cassaforte cifra ogni originale su disco con AES-GCM. La chiave è derivata da una chiave radice
  propria di ogni installazione, conservata nell'archivio delle credenziali del tuo sistema operativo
  (Gestione credenziali di Windows, il Portachiavi di macOS, il keyring del desktop su Linux), o in un
  file privato, `root.key`, quando non c'è.
- I valori fittizi sono derivati con HMAC da quella chiave propria dell'installazione: senza la
  chiave, nessuno può risalire da un valore fittizio all'originale.
- Un valore fittizio viene ripristinato solo nella conversazione a cui è stato mostrato, così un'altra
  sessione non può usare la cassaforte come oracolo.
- La cronologia della dashboard conserva le richieste come sono uscite dal tuo computer, già
  mascherate (quelle bloccate come sarebbero uscite), cifrate con la stessa chiave, per 14 giorni per
  impostazione predefinita. Imposta `history: metadata` (solo conteggi e tempi) o `history: off`
  nella [configurazione](../reference/configuration/) per conservare meno.
- Una scheda di *Novità nelle richieste*, il registro di una parte rifiutata e un'approvazione data a
  partire da una scheda conservano i valori e i nomi di campo che la scheda mostra di ciò che una
  richiesta portava (solo parole minuscole e numeri, la forma di un ID): sono i posti, oltre alle parole
  dette all'agente, in cui Latet conserva un nome o un valore scelto dal client. Tutti e tre sono
  sigillati con la chiave della cassaforte (su un server, con la chiave dell'identità, o con la chiave
  principale del server per quelli aziendali) e limitati. Una scheda viene cancellata una volta decisa o
  scartata, come succede a quella che nessuno decide 30 giorni dopo la sua apertura (da allora nessun
  elenco la mostra, e i suoi dati sigillati vengono cancellati alla successiva modifica delle schede
  conservate insieme a essa), e il registro di una parte rifiutata dopo i suoi 30 giorni;
  un'approvazione resta finché dura (90 giorni al massimo), poi altri 30 giorni elencata come scaduta,
  revocata o *Ora noto a Latet*. **Agenti protetti** mostra il valore di un'approvazione solo dove lo
  hanno portato le tue richieste, tra le prime 64 persone le cui richieste lo hanno portato, e solo
  finché la tua cronologia non è `off`. Mai nei log, nella cronologia o nel registro amministrativo.

**Backup**

`latet backup` scrive [la tua installazione](../concepts/export-import/#la-tua-installazione-per-un-altro-computer)
in un unico file:
- **La chiave viene dalla tua passphrase.** È derivata con Argon2id (128 MiB di memoria, 3
  passaggi) e un salt casuale.
- **Il corpo è sigillato a segmenti.** È uno stream tar tagliato in segmenti da 1 MiB, ciascuno
  sigillato con AES-256-GCM. Il nonce di un segmento è il suo numero e se è l'ultimo, e l'intestazione
  del file (il suo formato, e i parametri e il salt della chiave) è autenticata con ogni segmento.
- **Cosa viene rifiutato, prima che qualsiasi cosa del file venga usata:**
  - un'altra passphrase;
  - un segmento modificato, spostato, rimosso o aggiunto;
  - un file troncato, o un'intestazione modificata;
  - parametri della chiave oltre quelli che Latet accetta (un file non può fargli usare tutta la
    memoria);
  - qualsiasi cosa al suo interno diversa dai file previsti.
- **Niente è in chiaro su disco.** I database vengono copiati così come sono (con i loro valori
  sigillati), la chiave radice esiste solo dentro lo stream cifrato, e il file viene scritto per
  intero, leggibile solo da te.
- **Con `--vault` il file contiene i tuoi valori reali e la chiave per leggerli:** conservalo come
  conserveresti i valori.

`latet upgrade` copia, prima di installare una versione, la cassaforte, la cronologia e le
impostazioni in `backups/before-<versione>-<ora>` nella cartella dei dati di Latet
([Aggiornamento](../getting-started/installation/#aggiornamento)):
- **Sigillate come la cassaforte.** I database vengono copiati così come sono, con i loro valori
  sigillati con la chiave di questo computer, che non viene copiata; la cartella è leggibile solo
  da te.
- **Seguono ciò che rimuovi**, mentre gira Latet 0.9.10 o una versione successiva. *Dimentica*
  toglie un valore da ogni copia, cancellare la cronologia cancella anche la loro, e la loro
  cronologia non viene conservata più a lungo della tua. Da una copia che un altro programma sta
  usando, ciò che hai rimosso sparisce entro qualche ora da quando si libera, mentre gira Latet, e
  in ogni caso prima che venga ripristinata. Una copia che non si può ripulire viene cancellata, o
  messa da parte e non più proposta. Una copia può conservare ciò che è stato rimosso solo quando
  Latet non riesce né a ripulirla né a cancellarla, quando non si può leggere o raggiungere, quando
  un arresto improvviso l'ha interrotta mentre veniva fatta (la cancella l'aggiornamento
  successivo), o quando accanto alle copie non si può scrivere nulla (per esempio con il disco
  pieno) mentre un'altra attività di Latet ci sta lavorando. daemon.log dice quali copie Latet non
  ha potuto ripulire.
- **La dashboard dice quando una copia può contenere ancora un valore dimenticato.** Dopo un
  *Dimentica*, nella pagina Cassaforte compare allora un avviso. Se la copia è in uso, chiudi il
  programma che la sta usando, o aspetta: Latet la ripulisce la prossima volta che lavora alle
  copie. Se una copia può conservare il valore, cancella da `backups`, nella cartella dei dati di
  Latet, le cartelle `before-<versione>-<ora>` che non ti servono, e quelle il cui nome comincia con
  `.before-`: ognuna è una copia, che `latet upgrade` non potrà più ripristinare. Le altre cartelle
  lì dentro sono le impostazioni dei tuoi agenti di prima di Latet: lasciale, perché servono a
  `latet global-uninstall` e a `latet disconnect`.
- **Tre al massimo, e tornare indietro spetta a te.** Ripristinare una copia viene proposto solo in un
  tuo terminale, e un agente non può eseguire `latet upgrade --to` verso una versione più vecchia.

**Il revisore locale** (opzionale, [disattivato finché non lo attivi](../concepts/llm-review/))

- Gira su un tuo server: su questo computer, o su un altro tuo computer una volta che lo confermi
  (`remote: true`), via https fuori dalla tua rete locale. Legge il testo originale, quindi dagli solo
  un server che controlli tu.
- Può aggiungere a quello che viene mascherato, mai togliere niente; quello che trova viene verificato
  sul testo (un valore che inventa, o uno dentro un segnaposto, viene scartato).
- Un output di uno strumento con istruzioni rivolte al revisore può al massimo fargli trovare meno; i
  rilevatori si applicano comunque, e una risposta vuota a un testo che si rivolge al revisore non è
  considerata attendibile (la richiesta viene fermata).
- La chiave API del suo server è conservata nell'archivio delle credenziali del sistema operativo (o
  arriva da una variabile o da un file), viene inviata solo a quel server, e non viene mai scritta nei
  log, nella dashboard o in config.yaml. La dashboard può salvarla o rimuoverla, mai mostrarla.
- Quello che ha trovato viene memorizzato sigillato nel database della cassaforte, come gli originali
  della cassaforte.
- Gli vengono mostrate le immagini solo quando lo attivi (`llm_review.images`): mostrarle a un server
  su un altro computer attende la tua approvazione quando è un agente a chiederlo.

**Immagini** (con il [riconoscimento del testo](../concepts/images/) opzionale)

- Le immagini vengono lette sul tuo computer; i modelli vengono scaricati una sola volta, a una
  revisione fissata, ogni file verificato rispetto a uno SHA-256 fissato, e poi girano offline.
- Le immagini così come sono state inviate vengono conservate nella cronologia della dashboard,
  sigillate, solo con `history: full` (al massimo 10 MB ciascuna), e se ne vanno insieme al loro
  scambio.
- Quello che decidi su un'immagine nel Revisore Live, e un'immagine che il revisore locale ha
  trattenuto, vengono memorizzati sigillati nel database della cassaforte, tramite un hash con chiave
  dell'immagine.
- Un'immagine che non può essere letta viene trattenuta, mai inviata com'era; in una richiesta che
  Latet si limita a verificare, la richiesta viene invece rifiutata.

**Il traffico**

- Gli header con le credenziali (`Authorization`, chiavi API, cookie e simili) vengono inoltrati senza
  modifiche ma non vengono mai scritti nei log o nella dashboard: viene registrata solo la loro
  lunghezza. Gli header di Latet stesso (`x-latet-*`, uno dei quali contiene il nome di una tua
  cartella) non vengono mai inoltrati a un provider.
- La chiave di avvio che Latet dà a un agente che avvia, in `x-latet-launch-key`, è un segreto come
  il token di Latet: verificata, tolta, mai scritta nei log né registrata. Trovata nell'output di uno
  strumento o in un messaggio, viene mascherata; dove non può essere mascherata, la richiesta viene
  rifiutata.
- Un header che nessun profilo nomina viene rifiutato: il suo nome viene detto solo all'agente, e i
  log e la cronologia ne conservano solo il tipo. In una richiesta che Latet si limita a verificare
  (Claude Code, Bedrock, Vertex), un header `anthropic-*` nuovo o un valore nuovo di
  `anthropic-beta` passa una volta letto dal controllo finale, che legge il nome di un header nuovo
  come il suo valore (un segreto, un valore che la cassaforte conosce o uno che il controllo rileva
  nell'uno o nell'altro fa rifiutare la richiesta), e un header `x-claude-code-*` nuovo viene tolto.
  Nessuna parola del nome di un header nuovo, tra i suoi trattini, può superare i 16 caratteri. Il
  nome di un header arriva in minuscolo: il controllo finale lo legge in minuscolo, in maiuscolo e
  con l'iniziale di ogni parola maiuscola. Un valore scritto nel nome di un header con un'altra
  combinazione di maiuscole e minuscole, che sia un tuo valore come `ACME-Payroll-7731` o un segreto
  la cui forma le mescola, come una chiave API di Google (`AIza…`), lì non viene trovato: il nome
  viene rifiutato solo quando esce da uno dei limiti di un header nuovo, cioè con una parola di oltre
  16 caratteri (come di solito accade per una chiave o un token), con oltre 48 caratteri dopo
  `anthropic-` o con un carattere che non sia una lettera minuscola, una cifra o un trattino. In una
  richiesta che Latet riscrive, questi header vengono rifiutati prima che se ne mascheri qualcosa.
  Gli header che un profilo dichiara rimovibili vengono tolti e contati nella dashboard: la
  telemetria e il tracing degli SDK (`x-stainless-*`, `traceparent`...), e quelli degli agenti stessi
  che possono contenere testo libero, come gli id di un subagente di Claude Code o i metadati del turno di Codex, che contengono
  il percorso e i remote del tuo repository ([Gli header che Latet toglie](../getting-started/upgrading-to-0-11/#gli-header-che-latet-toglie)). In una
  richiesta che Latet si limita a verificare sono l'unica modifica: il suo corpo esce byte per byte.
- Un'eccezione, quando usi Amazon Bedrock con il tuo login AWS: Claude Code non invia credenziali, e
  Latet firma ogni richiesta per Amazon (SigV4) con il tuo profilo AWS. Legge il profilo come fa la AWS
  CLI, tiene le credenziali solo in memoria, non le scrive mai da nessuna parte, e firma solo le
  richieste ad Amazon Bedrock. Le credenziali che si trovano solo nella tua shell (aws-vault, chiavi
  esportate) vengono passate da `latet claude` solo per la sua sessione: Latet le dimentica quando
  quella sessione termina, anche se `latet claude` viene chiuso a forza, e alla loro scadenza. Un
  percorso che firma contiene una chiave generata dal token di Latet, quindi un altro utente del tuo
  computer, o un programma che non può leggere i tuoi file, non può far firmare richieste a tuo nome;
  un programma che gira con il tuo utente può leggere quel token, come può leggere i tuoi file AWS. La
  chiave non finisce mai in un log. Vedi
  [Endpoint aziendali](../agents/company-endpoints/#amazon-bedrock).
- Un repository non può decidere dove vanno le tue richieste: Latet legge il percorso di un agente
  dalle tue impostazioni, mai da quelle di un progetto, e il plugin di Claude Code ferma i prompt
  quando le impostazioni di un progetto stabiliscono dove vanno, o un proxy per loro, anche attraverso
  Latet. Un indirizzo scritto in modo che due programmi possano leggerlo diversamente (con dentro un
  backslash, uno spazio, un nome utente) viene rifiutato, mai indovinato. Quando il plugin non può
  controllare il percorso di una sessione, i prompt di quella sessione vengono fermati.
- Le richieste di Claude Code, o che contengono il token di un abbonamento Claude, non vengono mai
  riscritte, solo controllate.
- Quando il mascheramento non riesce, la richiesta viene rifiutata invece che inviata: un corpo che
  Latet non riesce a decodificare, un rilevatore richiesto che va in errore, o un valore che non riesce
  a sostituire finiscono tutti in un errore che dice che non è stato inviato niente. In Claude Code,
  quando il daemon non è raggiungibile, il plugin trattiene i contenuti.
- Il TLS verso la destinazione viene verificato con l'archivio dei certificati del tuo sistema
  operativo, così un proxy aziendale il cui certificato radice è installato lì continua a funzionare.
- La cattura grezza degli scambi per il debug è disattivata per impostazione predefinita. Quando la
  attivi (`latet serve --capture <folder>`), gli header con le credenziali vengono oscurati, ma le
  catture contengono comunque il contenuto delle conversazioni: tienile sul tuo computer. I log di
  Latet, i metadati della cronologia e le registrazioni delle decisioni di un server conservano
  categorie fisse e modelli di percorso, mai un valore, il nome di un header o di uno strumento, o
  il percorso a cui è stata inviata una richiesta: la cattura e la cronologia completa sono le
  registrazioni che contengono il contenuto.

Il daemon non apre connessioni di rete se non per inoltrare le richieste del tuo agente al provider
(o all'endpoint aziendale) che il tuo agente usa già e, quando lo attivi, per interrogare il revisore
locale, su questo computer o su un altro dei tuoi. Quando firma per Amazon Bedrock con un profilo SSO, la AWS CLI che esegue
può contattare il servizio di accesso di AWS per rinnovare il tuo login, come fa quando la usi tu. I
comandi usano la rete solo per quello che chiedi: `latet ner install` e `latet ocr install` scaricano
i loro modelli da huggingface.co, e `latet upgrade` cerca l'ultima release su GitHub e la scarica. Non
c'è telemetria e non ci sono analytics: né nel daemon, né nella dashboard, né in questo sito di
documentazione.

**Su un server di Latet** ([Latet su un server](../concepts/server/))

- L'amministrazione risponde solo su HTTPS, a un programma: una richiesta da una pagina web viene
  rifiutata, e un token amministrativo viene controllato solo dopo che il suo indirizzo ha superato il
  controllo di un limite di tentativi rifiutati.
- Il server non conserva nessun segreto che emette: solo un hash con chiave di ogni token, chiave e
  codice. La chiave di ogni spazio è sigillata con la chiave principale del server, tenuta separata
  dai backup del database.
- Ogni chiamata amministrativa viene registrata in un registro a catena, anche le letture e i rifiuti;
  `latet server log verify` controlla la catena.
- Il token in mano agli agenti di un computer apre il bridge del plugin e il proxy dello spazio, mai
  la dashboard: per quella serve anche la chiave del computer, che nessun agente riceve.
- Un'eccezione di richiesta fa parte delle impostazioni di una persona e si applica quando quella
  persona la approva. Approvarne una permanente scrive una voce nel registro amministrativo con
  il suo id e il tipo del suo ambito soltanto, mai la sua descrizione; `latet server status` elenca
  quelle permanenti allo stesso modo. Le legge da un indice che PostgreSQL tiene accanto alle
  impostazioni sigillate: per ogni eccezione approvata il suo id, il tipo del suo ambito, se è
  permanente, la sua scadenza, e se è in vigore, attende una nuova approvazione dopo una revisione del
  profilo o non è consentita dall'edizione; mai la sua descrizione, la sua destinazione, la cartella di
  un progetto o ciò che indica.
- Con la cronologia disattivata, le eccezioni usate vengono contate in memoria, e condivise tramite
  Valkey per istanza e identità, solo id e numeri, per la dashboard. Valkey come lo fornisce Latet non
  conserva niente su disco; un operatore che ne attiva la persistenza scrive questi conteggi su disco.
- Con più worker su Linux, la porta resta riservata al server per tutto il tempo, anche mentre
  nessun worker è in ascolto, e solo un programma che gira con l'utente stesso del server può
  ascoltare su di essa accanto ai worker; un programma così potrebbe prendersi le sue connessioni:
  fai girare il server con un utente che non esegue nient'altro ([Gestione del
  server](../concepts/server-operations/)).
- PostgreSQL conserva i valori e i valori fittizi di ogni cassaforte sigillati con la chiave
  dell'identità, e accanto a ogni loro parola un hash con chiave e un'impronta: un'impronta di 64 bit
  con una chiave derivata da quella dell'identità, che le istanze tengono in memoria per trovare i
  valori di un testo. Chi legge il database non ne ricava alcuna parola, ma vede quali righe di
  un'identità condividono una parola, quante sono e, dai conteggi delle modifiche sulle righe, quali
  righe sono cambiate e in che ordine: un'impronta non è una cifratura. Due parole possono avere la
  stessa impronta, quindi ogni valore o valore fittizio a cui un'impronta porta viene decifrato e
  confrontato con il testo prima di mascherare o ripristinare qualcosa.
- Ciò che Valkey tiene e trasporta per una cassaforte sono id, tipi, conteggi e dati sigillati:
  nessun valore, valore fittizio, parola o impronta in chiaro, e nessun hash con chiave della
  cassaforte. I test lo verificano su tutto ciò che le istanze inviano a Valkey mentre mascherano,
  ripristinano e dimenticano valori per una chiave API e per una persona, rifanno le impronte di una
  cassaforte e mandano i loro battiti, e sui log. I suoi messaggi sono firmati, il che dice chi li ha
  inviati e non tiene segreto nulla; ciò che deve restare segreto viene sigillato. I battiti delle
  istanze portano numeri, valori booleani e la versione, mai un'identità.

## Segnalare una vulnerabilità

Per favore non aprire una issue pubblica. Usa la segnalazione privata delle vulnerabilità di GitHub
sul [repository di Latet](https://github.com/Latet-AI/latet/security).
