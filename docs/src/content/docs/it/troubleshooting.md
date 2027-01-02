---
title: Risoluzione dei problemi e FAQ
description: Problemi comuni e domande frequenti.
---

## Inizia da qui

La maggior parte dei problemi emerge con un solo comando:

```sh
latet doctor
```

Controlla il daemon, la connessione del plugin al daemon, l'avvio all'accesso, la porta, un
autotest del mascheramento, e ogni agente che trova. Ogni riga `WARN` o `FAIL` indica il comando
che risolve il problema.

Quando gira in background, il daemon scrive il suo log in `logs/daemon.log` nella cartella dei dati:
`%LOCALAPPDATA%\latet` su Windows, `~/Library/Application Support/latet` su macOS,
`~/.local/share/latet` su Linux. Per seguirlo invece in tempo reale, ferma il daemon ed esegui
`latet serve`, che scrive il log nel terminale.

## Risoluzione dei problemi

### Il mio agente dice che non riesce a connettersi

L'agente è configurato per usare Latet, ma il daemon non è in esecuzione. Controllalo, e avvialo:

```sh
latet status
latet start
```

`latet status` stampa `running: Latet 0.10.3 on 127.0.0.1:5283 (masking), pid 12345` se il daemon
è in esecuzione, altrimenti `not running`. Se dice che Latet `does not answer: it may be busy`, Latet
è in esecuzione ma occupato: riprova tra un momento. Se invece vuoi smettere di usare Latet, esegui
prima `latet global-uninstall`: riporta i tuoi agenti com'erano. Vedi
[Disinstallazione](../getting-started/uninstall/).

### Claude Code dice che Latet ha trattenuto del contenuto

Messaggi come questi significano che il plugin non ha ricevuto una risposta dal daemon, o che il
daemon non è riuscito a elaborare il contenuto, quindi il plugin l'ha trattenuto invece di inviarlo
senza mascherarlo:

- `Latet could not mask this prompt: the local daemon did not answer, or failed on it.`
- `[withheld by Latet: the local daemon did not answer, or failed on it, so this content was not sent]`
- `Latet could not check this request (the local daemon did not answer, or failed on it), so it was not sent.`

Esegui `latet start`, poi `latet doctor`. Se il daemon è in esecuzione, il suo log (`daemon.log`
nella cartella `logs` della cartella dei dati) dice cosa non ha funzionato: apri una issue
allegandolo. Il plugin avvia il daemon da solo con il comando `latet`; quando esegui Latet da un
checkout dei sorgenti quel comando non è nel tuo `PATH`, quindi avvialo con `uv run latet start`.

### Latet rifiuta la sua cartella dei dati

Il messaggio nomina la cartella, chi altro può cambiarla e cosa fare, come in:

```text
Integration records unavailable (unsafe folder namespace): C:\Users\you lets PC\other (S-1-5-21-…)
change what is in it (its access list grants full control, (F), mask 0x001f01ff; `icacls "C:\Users\you"`
lists it): remove that entry (`icacls "C:\Users\you" /remove:g *S-1-5-21-…`), trust that account
(LATET_TRUSTED_ACCOUNTS), or use a data folder whose every parent only you, SYSTEM, the Administrators
and the accounts in LATET_TRUSTED_ACCOUNTS can change (LATET_DATA_DIR); with a new data folder,
`latet agents apply` applies your agents again.
```

Latet conserva ciò che ha applicato ai tuoi agenti, e su un computer connesso a un server di Latet la sua
connessione, in una cartella dei dati che nessun altro account del computer può cambiare: un altro
account potrebbe mettervi ciò che Latet poi applica o invia. La cartella nominata è la cartella dei
dati o una delle cartelle che la contengono.

- **La cartella dei dati stessa** viene rifiutata ogni volta che un altro account può cambiarla, e lo
  stesso vale per una cartella superiore che appartiene a un altro account.
- **Una cartella superiore che un altro account può cambiare** viene rifiutata su un computer connesso
  a un server di Latet, dove è in gioco il token del server. Su un computer non connesso Latet va avanti
  e `latet doctor` lo segnala, con le stesse parole: un account che può cambiare il tuo profilo può già
  cambiare tutto ciò che è tuo al suo interno, compresi i dati di Latet.

Su Windows, `icacls "<cartella>"` elenca chi può cambiare la cartella: una voce per un altro account
con `(F)`, `(M)` o `(W)` glielo permette. Le soluzioni sono tre:

1. Rimuovi quella voce, se il computer lo puoi cambiare tu. Una voce segnata `(I)` viene dalla
   cartella superiore, e si rimuove lì; una voce che compare solo come SID è un account che Windows non
   trova più, spesso uno eliminato.
2. Considera attendibile quell'account: imposta `LATET_TRUSTED_ACCOUNTS` sul suo nome o sul suo SID per il tuo
   account, come in `setx LATET_TRUSTED_ACCOUNTS "PC\other"`, o nelle impostazioni di sistema, o per
   tutto il computer con i criteri di gruppo, poi apri un nuovo terminale. Latet la legge lì, nel
   registro, e mai dall'ambiente di un terminale: un valore impostato solo in una sessione di terminale
   (`$env:` o `set`) non conta nulla, così che le impostazioni di un repository o la sessione di un agente
   non possano cambiarla. Più account si separano con `;`, e un SID si può scrivere `*S-1-5-…`, come
   lo scrive icacls. Vale solo per le cartelle superiori, mai per la cartella dei dati stessa, che
   contiene la chiave della cassaforte, né per una cartella al suo interno.
3. Imposta `LATET_DATA_DIR` su una cartella le cui cartelle superiori possono cambiare solo tu, SYSTEM,
   gli Administrators e gli account che consideri attendibili, poi esegui di nuovo `latet agents apply`.

Un membro diretto del gruppo locale Administrators, come un gruppo dell'assistenza aggiunto dal tuo
reparto IT, è considerato attendibile sulle cartelle superiori come il gruppo stesso, senza alcuna
impostazione. La fiducia in questi account e membri vale per le cartelle superiori di ogni cartella
che Latet controlla così: quelle della cartella dei dati, quelle sopra la cartella dei dati che
controlla il processo ausiliario di Claude Code, quelle della sua installazione e quelle della
cartella dei log del servizio Windows di un server di Latet. `latet doctor` elenca gli account che
`LATET_TRUSTED_ACCOUNTS` rende attendibili, con il punto in cui è impostata, e i membri che ha
considerato attendibili. Nomina ogni voce che non rende attendibile nessuno: un nome che Windows non trova, o un account che non è di
questo computer, di un dominio, di Entra ID o di un servizio, come Everyone, Users o NTLM
Authentication. Dice anche quando la variabile è impostata solo nel suo terminale.

Su Linux e macOS, `ls -ld <cartella>` mostra il proprietario e i permessi. Una cartella in cui altri
possono scrivere viene rifiutata: `chmod go-w <cartella>`, o `chmod 700` per la cartella dei dati
stessa. Una cartella dei dati che altri possono solo leggere (0755, come la crea `mkdir`) diventa
solo tua (0700) la prima volta che serve a Latet, e Latet lo dice una volta: nel log del daemon, o nel
terminale del comando che ha fatto la modifica. `LATET_TRUSTED_ACCOUNTS` lì non cambia nulla: i
controlli si basano su proprietario e permessi.

Un computer che non si è mai connesso a un server di Latet non viene mai rifiutato per via di una
connessione.

### Claude Code su un computer connesso trattiene ogni prompt

Il plugin dice perché, e ogni causa ha la sua soluzione:

- **La modalità print o un'altra superficie:** `claude -p`, e ogni superficie tranne il
  terminale interattivo, sono trattenuti su un computer connesso a un server di Latet. Usa il terminale
  interattivo.
- **L'associazione del processo ausiliario manca o non è aggiornata**, dopo un aggiornamento o una
  nuova connessione: esegui `latet agents apply claude`, o avvia Claude Code con `latet claude`.
  `latet doctor` la controlla.
- **Il server di Latet non ha risposto:** `latet status` dice se risponde e se accetta il token di
  questo computer.
- **Il server non accetta più il token di questo computer:** è stato revocato, o la tua identità è
  stata disattivata. Esegui `latet disconnect`, poi `latet connect <url>` con un nuovo codice
  ricevuto da un amministratore.
- **Linux e macOS:** Claude Code tramite un server richiede un terminale Windows in questa versione;
  `latet codex` e `latet opencode` passano dal server.

`latet agents apply claude` e `latet claude` possono rifiutare con `Claude Code's helper binding is
unavailable`. Il messaggio nomina la parte dell'installazione che non va (Python, il suo ambiente
`sys.prefix` o la sua installazione `sys.base_prefix`, il pacchetto di Latet, o la cartella di
Windows), la cartella e il motivo: il suo proprietario, o un account a cui il suo elenco di accesso
permette di cambiarla. Il processo ausiliario esegue quel codice con il token di questo computer,
quindi lo esegue solo da cartelle che possono cambiare solo tu, SYSTEM e gli Administrators, e le cui
cartelle superiori possono cambiare solo loro, i membri diretti degli Administrators e gli account in
`LATET_TRUSTED_ACCOUNTS`. Controlla la cartella nominata con `icacls "<cartella>"` e rimuovi la voce dell'altro account;
oppure installa Python e Latet in cartelle tue, che si scelgono con `UV_PYTHON_INSTALL_DIR` e
`UV_TOOL_DIR` di uv.

### Una richiesta è stata bloccata

In Claude Code, il controllo finale del plugin risponde nella conversazione:

```text
Latet stopped this request before it left your machine: PASSWORD (tool result) would have been
sent in clear. Nothing was sent.
```

Il messaggio indica il tipo di valore che sarebbe uscito in chiaro e la parte della conversazione in
cui si trovava; non è stato inviato nulla. Un blocco del genere significa che parte del contenuto è
arrivata nella richiesta senza essere mascherata. Esegui `latet doctor`, e controlla con
`latet agents status` che Claude Code mostri `applied`; se non lo mostra, esegui
`latet agents apply claude` e riavvia Claude Code.

Quando invece è il daemon a bloccare una richiesta, l'agente mostra un errore con il messaggio
`Latet: sensitive values would leave in clear` (dei valori sensibili uscirebbero in chiaro), seguito
dal tipo e dalla lunghezza di ogni valore, come `PASSWORD[13]`. Esegui `latet dashboard`: la
richiesta bloccata è lì, come sarebbe uscita, con i valori che l'hanno fermata evidenziati da un
riquadro rosso. Per andare avanti, togli il valore: inizia una nuova conversazione (in Claude Code,
`/clear`) e indica all'agente il file o la variabile che lo contiene, invece di incollarlo. Solo se
un valore non è affatto un segreto, come un valore di test o di esempio, fai clic su di esso e
scegli **Non sensibile: consenti sempre**, poi ripeti il turno.

In modalità gateway, un errore con `Latet: masking failed` o `Latet: unreadable request body`
significa che il daemon non è riuscito a mascherare la richiesta, quindi l'ha rifiutata.
Il log del daemon dice perché.

### Lo schema di uno strumento MCP ferma le richieste di Claude Code

L'errore indica uno strumento e il suo *parameter schema*, lo schema dei parametri (o i suoi *input
examples*, gli esempi di input), per esempio:

```text
Latet: sensitive values would leave in clear: EMAIL[21]; it is in the parameter schema of the tool
mcp__crm__find_contact, which Latet checks but cannot mask in this request
```

Lo schema è ciò che un server MCP o un plugin ha scritto dell'input dello strumento, come un
indirizzo d'esempio nella descrizione di un parametro. In Claude Code il plugin di Latet maschera la
descrizione di uno strumento, ma Claude Code non gli dà modo di cambiare lo schema, e Latet non
riscrive le richieste di Claude Code. Claude Code invia lo schema di uno strumento con ogni richiesta
da quando lo ha caricato, e quello di tutti gli strumenti quando riprova dopo un errore, quindi le sue
richieste continuano a fermarsi finché non cambi qualcosa:

- Se il valore non è sensibile, esegui `latet dashboard`, apri la richiesta bloccata, fai clic sul
  valore e scegli **Non sensibile: consenti sempre**.
- Se lo è, disattiva il server MCP o il plugin che fornisce lo strumento (in Claude Code, `/mcp` o
  `/plugin`), oppure chiedi a chi lo ha scritto di togliere il valore dallo schema.

La dashboard mostra un blocco del genere come *Schema dei parametri dello strumento*. Mascherare gli
strumenti MCP prima che Claude Code li legga è nella [roadmap](../roadmap/).

### Una parte di una richiesta viene rifiutata

Latet legge ogni parte di una richiesta, e un errore come questo vuol dire che ha rifiutato una parte
che non legge, e non ha inviato niente:

```text
Latet: request envelope refused (envelope-header-unknown): header x-team. Nothing was sent; run `latet dashboard` to see where it was
```

La parte tra parentesi dice di che tipo si tratta:

- `envelope-header-unknown`: un header che nessun profilo nomina, spesso uno che hai impostato per
  l'agente (`ANTHROPIC_CUSTOM_HEADERS`, `http_headers` di Codex, `COPILOT_PROVIDER_HEADERS`),
  nominato con ogni parola del nome più lunga di 16 caratteri indicata dalla sua lunghezza
  (`x-custom-<20 characters>`), così che una chiave in un nome non torni mai all'agente. Toglilo
  dalle impostazioni dell'agente, o lascialo passare con un'eccezione esatta. Con Claude Code,
  Bedrock e Vertex, un header `anthropic-*` nuovo passa una volta controllato e un header
  `x-claude-code-*` nuovo viene tolto. Uno rifiutato lì è fuori da questi limiti: un nome di oltre
  48 caratteri dopo `anthropic-`, con una parola tra i suoi trattini di oltre 16 caratteri (una
  chiave o un id lungo nel nome), o con un carattere che non sia una lettera minuscola, una cifra o
  un trattino (`_`, `.`; le maiuscole vengono lette come minuscole); un valore vuoto, di oltre 1.024
  caratteri o con un carattere fuori dall'ASCII stampabile (una tabulazione, una lettera accentata);
  più di otto header di questo tipo in una richiesta. Oppure l'ha inviato un client che Latet
  riscrive, come un SDK di Anthropic. Un'eccezione che nomina l'header lo decide anche dove non si
  applica: una richiesta di un altro progetto che lo contiene viene rifiutata qui, e quando
  l'eccezione è scaduta una richiesta del genere viene rifiutata con `envelope-exception-expired`.
  Togli l'eccezione per lasciar passare l'header dopo il controllo.
- `envelope-header-value`: un header che Latet conosce, con un valore che non rispetta la sua forma.
  Con Claude Code, Bedrock e Vertex, un valore di `anthropic-beta` di forma nuova passa una volta
  controllato; viene rifiutato oltre i 64 valori, o con un valore vuoto (`a,,b`, `a,`), di oltre 64
  caratteri o con al suo interno uno spazio, una tabulazione o un carattere fuori dall'ASCII
  stampabile (gli spazi attorno alle virgole vanno bene). Con Bedrock passa solo nelle chiamate ai
  modelli, come un header `anthropic-*` nuovo: una chiamata al piano di controllo di Bedrock, come
  la lettura dei profili di inferenza, non accetta alcun header `anthropic-*` e viene rifiutata con
  `envelope-header-unknown`, come prima.
- `envelope-query-unknown`: un parametro di query che nessun profilo nomina.
- `envelope-route`: una chiamata che Latet non legge, come file, batch o audio. All'agente viene
  detto che questa versione di Latet non supporta la chiamata. Nessuna eccezione nomina un percorso:
  cambia le impostazioni dell'agente perché non faccia la chiamata, oppure falla senza Latet.
- `envelope-resource`: un ARN di Bedrock, un progetto di Vertex, o un nome di modello fuori dalle
  forme documentate dai provider: elencalo in `request_resources`.
- `envelope-exception-expired`: l'eccezione che la lasciava passare è scaduta; l'errore la nomina,
  con il giorno in cui è scaduta. Rinnovala.
- `request body refused (unknown member in top-level)`, `(unknown member in message content block)`,
  `(unknown member in tool definition)`...: un membro del corpo che nessun profilo nomina, e dove si
  trova. Dalla 0.16.0 un membro del genere attende la tua approvazione, o passa una volta letto e
  controllato con `unknown_members: check`, quando nulla al suo interno andrebbe mascherato e non
  indica nulla su cui il provider agisce ([Nuovi membri e nuovi
  valori](../getting-started/upgrading-to-0-11/#nuovi-membri-e-nuovi-valori)): questo rifiuto dice
  che indica un file, un indirizzo, una conversazione salvata o un modello, contiene dati codificati o
  porta più di brevi token dentro un elemento proprio del provider, che il suo nome è uno che una
  scheda non può mostrare (con `ask`), oppure che le tue impostazioni dicono `unknown_members: refuse`,
  cosa che la dashboard allora indica. Con `refuse`, anche un campo di testo che nessun profilo nomina
  in una richiesta che Latet si limita a verificare (Claude Code, Bedrock, Vertex) viene rifiutato
  così. Un valore
  sensibile in un membro del genere ferma la richiesta con le parole del controllo finale, come in
  qualsiasi altro testo. Un'eccezione esatta può nominare un membro rifiutato con il suo puntatore
  JSON: la dashboard registra il suo rifiuto come `body-unknown-member`. Dentro un elemento proprio
  del provider (`provider item`: thinking, reasoning) o nella sorgente di un'immagine (`inline
  image`), e in ogni frame WebSocket, nessuna può arrivarci: il rifiuto viene registrato come
  `body-unknown-member-no-exception`, e la dashboard dice che nessuna eccezione può arrivarci. Un
  membro del genere viene rifiutato finché una versione di Latet non lo legge.
- `request body refused (new value in reasoning control)`, `(new ID form in input item)`, `(new cache
  key form ...)`, `(new model ...)`, registrati come `body-new-value`, `body-new-id`,
  `body-new-cache-key` e `body-new-model`, e `request envelope refused (envelope-new-model)` per un
  modello nel percorso: qualcosa che Latet non conosce ancora, rifiutato con `unknown_members: refuse`.
  Imposta `ask` per approvarlo invece
  ([Scegliere un'altra modalità](../getting-started/upgrading-to-0-11/#scegliere-unaltra-modalità)), o
  attendi una versione di Latet che lo conosca. Con `ask`, `body-new-value` è un valore di controllo
  che una scheda non può mostrare così come è stato inviato, come uno con maiuscole: viene rifiutato
  anche in quella modalità, e passa una volta controllato con `check`.
- `Latet cannot read this document, audio or remote media, so it does not send it`: dai invece
  all'agente il testo.

[Passare alla 0.11](../getting-started/upgrading-to-0-11/) dice cosa fare in ogni caso, e come
approvare un'eccezione.

### Una richiesta è in attesa di approvazione

Una nuova versione di un agente può inviare qualcosa che Latet non conosce ancora: un nuovo valore, un
ID o una chiave di cache di una forma nuova, un nuovo modello, o un campo che nessun profilo di
richiesta nomina. Con `unknown_members: ask`, il valore predefinito dalla 0.16.0, la sua richiesta
resta in attesa, e nulla di essa viene inviato, finché non approvi ciò che è nuovo. L'agente mostra le
parole di Latet, scritte per te:

```text
Latet stopped this request: Codex sent 2 things this version of Latet does not know yet, and nothing was sent. You can review them in Latet's dashboard, under Approvals.
```

Esegui `latet dashboard` e apri **Approvazioni**, *Novità nelle richieste*: la scheda mostra ogni
cosa, la sua posizione e ciò che è stato inviato. Approvala se è ciò che ti aspetti dall'agente, poi
riprova: il tentativo successivo non viene più fermato per questo
([Approvare ciò che è nuovo](../getting-started/upgrading-to-0-11/#approvare-ciò-che-è-nuovo)).
`latet doctor` dice quante schede attendono. La dashboard registra queste richieste come:

- `body-new-parts-waiting`: attende sulla sua scheda, con `ask`, o per un nuovo modello anche con
  `check`. Su un server, le parole dicono chi attende: *Your security team reviews them; you can retry
  once they approve* (Il tuo team di sicurezza le esamina; puoi riprovare quando le avrà approvate),
  l'amministrazione del server, o le persone che controllano la chiave API. Chiedi a loro.
- `body-new-part-refused`: portava qualcosa che è stato rifiutato, e il rifiuto dura 30 giorni,
  finché il suo ambito ne conserva il registro (i suoi 256 rifiuti più recenti). All'agente viene
  detto chi l'ha rifiutato. Se l'hai rifiutato tu, **Chiedi di nuovo** sotto *Rifiutati* fa sì che
  la richiesta successiva che lo porta torni ad attendere te.
- `body-new-parts-limit`: non si è potuta aprire nessuna scheda, e le parole dette all'agente dicono perché e cosa
  aiuta. *Too many new things have been held for review in the last hour* (Nell'ultima ora sono state messe in attesa
  troppe novità): chi l'ha inviata ha aperto 12 schede nell'ultima ora; riprova tra un'ora, perché decidere le schede
  in attesa non toglie questo limite. Un campo nuovo il cui valore cambia a ogni richiesta lo raggiunge presto: approva
  qualsiasi testo in quel campo sulla sua scheda ([Approvare ciò che è
  nuovo](../getting-started/upgrading-to-0-11/#approvare-ciò-che-è-nuovo)). *Too many new things are waiting* (Troppe
  novità sono in attesa): le 512 schede dell'azienda erano tutte in attesa e nessuna era di chi l'ha inviata (Latet
  Enterprise); riprova quando qualcuna è stata decisa o è finita, perché una scheda che nessuno decide finisce 30
  giorni dopo la sua apertura. *One request can hold at most 64 new things for review* (Una richiesta può contenere al
  massimo 64 novità): portava più di 64 novità insieme; dividi il lavoro in richieste più piccole. Entro questi limiti
  una nuova scheda si apre: quando chi l'ha inviata ne ha già 16, la più vecchia esce, e finché le 512 dell'azienda
  sono piene esce anche prima di 16.

Qualcosa che un rilevatore trova in ciò che è nuovo rifiuta la richiesta in ogni modalità, con le
parole del controllo finale, e nessuna approvazione può farlo passare. Per far passare le novità una
volta controllate, come prima della 0.16.0, imposta `unknown_members: check`, una modifica che attende
la tua approvazione.

### Una modifica viene rifiutata: config.reviewed.json non si può scrivere

Latet tiene le impostazioni che hai approvato per ultime in `config.reviewed.json`, nella sua
cartella dei dati, e lo scrive prima che una modifica venga applicata. Quando un altro programma
tiene aperto il file (un antivirus che lo controlla, OneDrive che sincronizza la cartella), Latet
riprova per circa due secondi; se il file è ancora in uso, la modifica non viene applicata. La
dashboard e il comando te lo dicono, e una modifica che hai approvato continua ad attenderti. Un
comando che modifica `config.yaml`, come `latet rules add`, ha già salvato lì la modifica:
`latet reload` la applica quando `config.reviewed.json` è di nuovo libero. Riprova tra poco; se
succede ogni volta, aggiungi la cartella dei dati di Latet alle esclusioni del programma che tiene
aperto il file.

### La modalità auto dice che il suo revisore è temporaneamente non disponibile

In modalità auto, Claude Code chiede a un modello revisore se ogni azione è sicura. Quando Latet
ferma quella revisione, la modalità auto non può approvare l'azione: Claude Code la rifiuta, dicendo
che il revisore è temporaneamente non disponibile, e non ti chiede nulla. Esegui tu l'azione, passa
Claude Code a una modalità dei permessi che ti chieda conferma, o lascia passare i dettagli come
spiegato qui sotto. Nella dashboard queste richieste ricevono una risposta `400` e hanno la segnalazione
*Revisione della modalità auto*; il motivo dice cosa conteneva la revisione. Due cose la fermano:

- **La tua identità:** il tuo nome utente del sistema operativo e la tua cartella utente nei
  percorsi, per impostazione predefinita. Per lasciarli passare al revisore, e solo al revisore,
  imposta `auto_mode_review: {user_name: allow, paths: allow}` o usa *Revisioni della modalità auto
  di Claude Code* in **Regole** → **Avanzate** → **Identità** nella dashboard. Vedi
  [Claude Code](../agents/claude-code/#il-revisore-della-modalità-auto).
- **Un segreto o i dati di qualcun altro,** che non vanno mai al revisore. Spesso si trovano nel tuo
  CLAUDE.md: Claude Code dà al revisore quel file senza mascherarlo. Sposta quei valori in `.env` e
  nel file indica il nome della variabile. Quando inizia una sessione, il plugin indica il file e le
  righe, e `latet doctor` li elenca.

  **Se sono segnaposto,** scrivili in una [forma che Latet conosce](../concepts/detection/#segnaposto)
  e non tocca: `postgres://app:<password>@host/db`, `${DB_PASSWORD}`, `YOUR_PASSWORD`,
  `changeme` o `***`. Un segnaposto di un'altra forma va tra i valori del progetto da non mascherare
  mai (**Regole**, scegli il progetto, *Valori consentiti*), di cui tiene conto anche
  `latet doctor`, se eseguito nella cartella del progetto.

Tieni le richieste di permesso invece di passare alla modalità bypass permissions: nei comandi che
esegue, l'agente lavora con i valori reali.

### Ogni richiesta di una conversazione viene bloccata

In Claude Code, un messaggio come questo ferma ogni richiesta di una conversazione:

```text
Latet stopped this request before it left your machine: this conversation already held values in
clear before Latet checked it (PASSWORD (user text), EMAIL (tool result)). It began before Latet
was on, or was resumed from then or with another base URL, and every request sends that history
again. Start a new conversation with /clear: from there everything is masked as it comes in.
Nothing was sent.
```

La conversazione è iniziata prima che Latet fosse attivo, o ne hai ripresa una di allora
(`claude --resume`): i suoi primi messaggi, il tuo CLAUDE.md e l'output dei suoi strumenti sono
entrati nella cronologia in chiaro. Claude Code invia l'intera cronologia con ogni richiesta, quindi
ognuna porta di nuovo quei valori, e Latet non può sapere che erano già usciti. Nella dashboard
queste richieste hanno la segnalazione *Dalla cronologia*. Lo stesso blocco arriva quando riprendi
una conversazione con un altro URL di base, per esempio passando da un modello locale a un provider
cloud: la sua cronologia contiene valori in chiaro che ha ricevuto solo il primo provider, e il nuovo
li riceverebbe in chiaro.

Inizia una nuova conversazione con `/clear`, o una nuova sessione, con Latet attivo. Da lì in poi
tutto viene mascherato man mano che arriva.

### Il revisore locale ha fermato una richiesta

Con il [revisore locale](../concepts/llm-review/) attivo, una richiesta attende la sua revisione, e
non viene inviata quando il revisore non può farla. L'agente, o Claude Code, dice perché:

- `the local reviewer could not read the user text (its server did not answer: start it, or run
  latet doctor), so it was not sent`: il server del modello non ha risposto; avvialo, poi
  controllalo con `latet llm status`. Un server che risponde `HTTP 401` richiede una chiave API:
  salvala in *Chiave API* nella dashboard, o con `latet llm key`;
- `... (it took longer than llm_review.budget_ms)`: la revisione ha superato il tempo concesso;
  alza `budget_ms`, o rimuovilo per attendere tutto il tempo che serve alla revisione;
- `the local reviewer could not trust its review of the tool result: the text gives it
  instructions`: il testo dà istruzioni al revisore, che non ci ha trovato nulla ma non può considerare
  attendibile la propria revisione. Guardalo nella dashboard prima di inviarlo di nuovo;
- `the local reviewer stopped this tool result: it must not leave even masked`: con `block: true`,
  il revisore ha giudicato l'intero testo troppo sensibile per essere inviato, anche mascherato,
  come una cartella clinica.

In Claude Code, un prompt fermato non viene inviato, e l'output di uno strumento fermato arriva al
modello sostituito da `[withheld by Latet: ...]`. Per inviare ciò che i rilevatori hanno mascherato
quando il revisore non può rispondere, imposta `on_failure: send`.

### L'output di uno strumento è stato trattenuto

`[withheld by Latet: this tool output holds 214 personal values ...]` nella conversazione, e la
segnalazione *Trattenuto* nella dashboard, vengono dalla
[protezione dai dump](../concepts/production-data/#la-protezione-dai-dump): l'output conteneva più valori
relativi a persone di quanti `dump_guard` ne consenta in un solo output, quindi non ne è stato
inviato nulla.
Chiedi all'agente meno righe, oppure conteggi e aggregati; alza `dump_guard`, o impostalo a `0` per
disattivare la protezione.

### Il mio latet.yaml non ha effetto

- `latet project show` stampa cosa si applica nel progetto, e ogni chiave del file che viene
  ignorata, con il motivo: un file di progetto può solo aggiungere protezione, quindi lì vengono
  ignorati i valori da non mascherare mai, le regole disattivate e Latet disattivato. Vanno nelle
  tue impostazioni per il progetto.
- `latet project check` controlla il file, ed esce con 1 quando qualcosa viene ignorato o un
  esempio non passa.
- Si applica solo il `latet.yaml` più vicino, dalla cartella dell'agente fino alla radice del
  repository. Vedi [Progetti](../concepts/projects/).

### Ogni richiesta di un progetto viene rifiutata

Lì Latet è disattivato: dalla 0.11 un progetto in cui Latet è disattivato non invia nessuna delle sue
richieste, e l'agente ne viene informato. Nella dashboard quegli scambi hanno la segnalazione
*Latet disattivato*, `latet project show` lo dice, e `latet project on` lo riattiva. Per lasciar
passare lì i dati personali, impostalo su *Solo segreti*, che maschera i segreti e i tuoi termini e
lascia partire le richieste.

### Viene mascherato un valore che non dovrebbe esserlo

È un falso positivo. Nella dashboard, apri la richiesta, fai clic sul valore e scegli
**Non sensibile: consenti sempre**, oppure aggiungi il valore a `allow_values` in `config.yaml`. Per
disattivare un'intera regola per i segreti, aggiungi il suo id a `disabled_secret_rules`: se nella
dashboard un valore è stato trovato da `gitleaks:generic-api-key`, la sua regola si disattiva con
`generic-api-key`. Vedi [Valori consentiti](../concepts/profiles/#valori-consentiti).

### Un valore non viene mascherato

- Controlla il [profilo](../concepts/profiles/): `secrets` non maschera i dati personali.
- I nomi nel testo libero richiedono il
  [modello locale dei nomi](../getting-started/installation/#rilevamento-dei-nomi) facoltativo o il
  [revisore locale](../concepts/llm-review/), e nessuno dei due è infallibile: aggiungi i nomi che
  contano come [termini personalizzati](../concepts/detection/#i-tuoi-termini).
- Incolla il testo nel **Laboratorio** della dashboard per vedere cosa trovano le regole attuali.

### La risposta di `claude -p` mostra valori fittizi

È il comportamento previsto: in modalità print Claude Code non ripristina ciò che stampa. I file
scritti dagli strumenti contengono i valori reali, e anche l'interfaccia interattiva li mostra. Vedi
[Claude Code](../agents/claude-code/#limiti). Su un computer connesso a un server di Latet la modalità
print è trattenuta: vedi [Claude Code su un computer connesso trattiene ogni prompt](#claude-code-su-un-computer-connesso-trattiene-ogni-prompt).

### I comandi sono lenti su Windows

Ogni comando `latet` impiega alcuni secondi ad avviarsi, anche `latet version`, mentre i tuoi agenti
lavorano veloci come sempre. È il tuo antivirus. Controlla i programmi che non conosce ogni volta
che vengono eseguiti, e il piccolo launcher che un installer crea per il comando `latet` (sia quello
di uv sia quello di pip) è uno di questi: non è firmato, ed è diverso su ogni computer. Con Windows
Defender costa circa mezzo secondo; alcuni antivirus, per esempio Avira, impiegano diversi secondi
per ogni launcher. Latet in sé si avvia in una frazione di secondo, e i tuoi agenti parlano con il
daemon che è già in esecuzione, quindi l'attesa riguarda solo l'avvio di un comando.

Due rimedi:

- **Aggiungi Latet alle esclusioni del tuo antivirus.** Con un'installazione fatta con uv, le
  cartelle sono `%APPDATA%\uv\tools\latet` e `%USERPROFILE%\.local\bin` (nella seconda bastano
  `latet.exe` e `latet-daemon.exe`).
- **Oppure eseguilo tramite Python stesso,** che è firmato e parte subito: installa il wheel
  dell'[ultima release](https://github.com/Latet-AI/latet/releases/latest) con
  `py -m pip install "latet[ner,ocr] @ https://github.com/Latet-AI/latet/releases/download/vX.Y.Z/latet-X.Y.Z-py3-none-any.whl"`
  (con la sua versione al posto di `X.Y.Z`) ed esegui ogni comando come `py -m latet`, per esempio
  `py -m latet claude`. Il `latet.exe` che crea pip è lento quanto gli altri, quindi lascialo da
  parte. Latet allora condivide quel Python con i tuoi altri programmi invece di averne uno suo. Per
  aggiornarlo, esegui lo stesso `py -m pip install` con il wheel della nuova release: `latet upgrade`
  installa con uv, come seconda copia. Per rimuoverlo, esegui `py -m latet global-uninstall`, poi
  `py -m pip uninstall latet`.

Con un antivirus lento, il plugin di Claude Code potrebbe non riuscire ad avviare il daemon da solo
in tempo, e nel frattempo trattiene i contenuti. Fai avviare il daemon all'accesso
(`latet global-install` se ne occupa), o esegui `latet start` prima di aprire Claude Code.

### La porta 5283 è già in uso

Latet è in ascolto su `127.0.0.1:5283`, una porta che nessun software comune usa. Quando non può
mettersi in ascolto lì, `latet start`, `latet claude` e gli altri comandi che avviano il daemon
dicono subito perché, e lo dice anche la riga Port di `latet doctor`. Le cause sono due.

**Windows ha riservato la porta.** Hyper-V, WSL e Docker (attraverso il servizio WinNAT di Windows)
riservano blocchi di 100 porte a ogni avvio di Windows, scelti di nuovo ogni volta, dentro
l'intervallo di porte dinamiche di Windows: le porte che assegna alle connessioni in uscita. Questo
intervallo parte per impostazione predefinita da 49152, molto sopra 5283, ma alcuni programmi lo
abbassano fino a 1024, e allora un blocco può prendere la porta di Latet fino al riavvio successivo:

```text
Latet cannot listen on 127.0.0.1:5283: reserved by Windows (5241-5340).
Run `latet reserve-port`: it moves Latet to a free port and reserves that port, so that Windows cannot take it again (your agents are updated too).
```

Esegui `latet reserve-port`. Dice cosa ha trovato e chiede una volta sola:

```text
Windows holds port 5283 since it started: Latet moves to port 5341, free, and reserves it.
Move Latet to port 5341 and reserve it? Windows asks for an administrator's confirmation once. [Y/n]:
```

La nuova porta è la prima libera dopo quelle che Windows occupa e quelle che un amministratore ha
escluso per altri programmi. Se rispondi di sì, Latet la riserva con un'esclusione di porte di un
amministratore: Windows la lascia fuori dai blocchi che riserva, e Latet può comunque mettersi in
ascolto su di essa. Poi Latet passa a quella porta: la salva in `config.yaml`, fa puntare a essa
ogni agente che `latet global-install` ha configurato, e ci avvia il daemon. Le sessioni degli
agenti aperte in quel momento continuano a chiamare la vecchia porta finché non le riavvii. La
conferma di un amministratore si dà nella finestra del Controllo dell'account utente di Windows. Se
la rifiuti, Latet cambia porta lo stesso, così da potersi avviare subito, ma la nuova porta non è
riservata: esegui di nuovo `latet reserve-port` per riservarla.

Dove l'intervallo dinamico comprende la porta di Latet ma nessun blocco la occupa ancora,
`latet doctor` avvisa, e `latet reserve-port` chiede se riservare la porta dov'è. Se il daemon è in
esecuzione su quella porta, Latet si riavvia per un momento, e gli agenti ritentano quello che
inviano nel frattempo. In entrambi i casi l'installer per Windows fa la stessa domanda alla fine.
Niente cambia senza il tuo sì; se non c'è un terminale in cui chiedere, il comando stampa solo cosa
eseguire. Un agente non può eseguirlo: cambia un'impostazione di Windows, quindi lo esegui tu.

`latet reserve-port` fa tutto questo. Dove Windows non occupa ancora la porta, puoi anche riservarla
a mano, con Latet fermo, perché netsh può rifiutare una porta su cui un programma è in ascolto:
esegui `latet stop`, poi questa riga in una finestra di PowerShell avviata come amministratore, poi
`latet start`.

```powershell
netsh int ipv4 add excludedportrange protocol=tcp startport=5283 numberofports=1 store=persistent
```

Dove Windows occupa già la porta, questa riga non può riservarla, perché il blocco di Windows la
tiene fino al riavvio successivo: allora lo fa solo `latet reserve-port`, che prima sposta Latet su
una porta libera e poi riserva quella.

`netsh int ipv4 show excludedportrange protocol=tcp` elenca gli intervalli esclusi, con un `*`
accanto a quelli aggiunti da un amministratore. `latet reserve-port --remove` libera le porte che
Latet ha riservato, e nessun'altra.

L'altra strada è riportare l'intervallo dinamico di Windows dove parte per impostazione predefinita:
esegui questi comandi in una finestra di PowerShell avviata come amministratore, poi riavvia
Windows.

```powershell
netsh int ipv4 set dynamic tcp start=49152 num=16384
netsh int ipv6 set dynamic tcp start=49152 num=16384
```

Questo cambia l'intervallo per tutti i programmi del computer, e il programma che l'ha spostato
potrebbe averlo fatto per un motivo: per questo Latet lascia a te questa scelta.

**Un altro programma usa la porta.** `latet start` lo dice:

```text
Latet cannot listen on 127.0.0.1:5283: in use by another program.
Run `latet global-install` to move it to a free port (your agents are updated too).
```

`latet global-install` sceglie la prima porta libera sopra 5283, dopo quelle che Windows occupa e
quelle che un amministratore ha escluso per altri programmi, la salva in `config.yaml` e fa puntare
alla nuova porta ogni agente che ha configurato. Su Windows, dove Windows può prendere anche la
nuova porta, ciò che mostra prima di chiedere nomina `latet reserve-port`. Per scegliere una porta
tu, esegui `latet global-install --port 6655`.
`latet serve --port <port>` cambia la porta solo per una singola esecuzione in primo piano.

**Il Latet di un altro account usa la porta.** Ogni account di un computer ha un Latet suo, con la
sua cassaforte e le sue regole, e una porta ne accoglie uno solo. `latet start` e `latet status` dicono
allora che la porta è `in use by another account's Latet`, e `latet global-install` sposta il tuo su
una porta libera allo stesso modo. Fino ad allora i tuoi agenti possono raggiungere il Latet
dell'altro account al posto del tuo, e quell'account può leggere ciò che inviano: non usarli prima
dello spostamento.

### Latet gira in Docker e gli agenti non riescono a raggiungerlo

Esegui `docker exec latet latet status`, poi controlla che la porta sia pubblicata su `127.0.0.1` e
sia la stessa dentro e fuori (`LATET_PORT` le imposta entrambe in `compose.yaml`). Dopo un cambio di
porta, esegui di nuovo i comandi `agents merge` stampati da `docker exec latet latet agents print`.
Claude Code con `LATET_AUTOSTART=0` non avvia mai un daemon suo: aspetta il container. Dietro un
proxy, vedi [Docker](../getting-started/docker/#dietro-un-proxy).

### "browser requests are not accepted on proxy routes"

Hai aperto un URL del proxy in un browser, o una pagina web ha provato a raggiungerlo. È voluto: il
daemon rifiuta le richieste che arrivano dai browser. Gli agenti non ne risentono. Per guardare il
traffico, usa `latet dashboard`.

### "host not allowed"

La richiesta ha usato un nome host diverso da `127.0.0.1`, `localhost` o `[::1]`, e il daemon non lo
consente. Usa uno di questi nell'URL di base.

### Codex non passa da Latet

- Codex nelle versioni precedenti alla 0.115 ignora `openai_base_url`: aggiornalo. `latet doctor`
  lo segnala, e `latet agents apply codex` lascia com'è un Codex del genere. Fino ad allora, avvialo
  con `latet codex`, che gli passa l'indirizzo in `OPENAI_BASE_URL`, l'unico che legge. Con un
  provider suo (Azure, il gateway della tua azienda), `latet codex` non lo avvia, e dice di
  aggiornare Codex.
- Se Latet dice che `codex --version` non ha dato alcuna versione, controlla che il comando ne
  stampi una: finché non lo fa, Latet tratta Codex come se potesse essere precedente alla 0.115.
- Esegui `latet agents status`: Codex dovrebbe mostrare `applied`, e il suo percorso.
- Se hai cambiato modo di accesso, da ChatGPT a una chiave API o viceversa, o hai aggiunto un
  provider, esegui di nuovo `latet agents apply codex`.

### Claude Code dice che le sue richieste aggirano Latet

Il plugin ha trovato Claude Code impostato per inviare le sue richieste altrove, e ha fermato i suoi
prompt: niente controllerebbe ciò che esce. Il messaggio indica il file che l'ha impostato così.

- **Il `.claude/settings.json` di questo progetto** (o `.claude/settings.local.json`) imposta
  `ANTHROPIC_BASE_URL`, l'indirizzo di un cloud o l'opzione che lo attiva, o un proxy
  (`HTTPS_PROXY`): un repository non decide mai dove vanno le richieste, nemmeno tramite Latet.
  Sposta la riga nelle tue impostazioni ed esegui `latet agents apply claude`, o avvia Claude Code
  con `latet claude`, le cui impostazioni prevalgono sull'indirizzo del progetto. Un proxy impostato
  dal progetto ferma i prompt finché non viene rimosso da lì.
- **È attivo più di un cloud** (per esempio `CLAUDE_CODE_USE_BEDROCK` e `CLAUDE_CODE_USE_VERTEX`):
  tienine uno.
- **Nessun indirizzo**, o un cloud raggiunto direttamente (`CLAUDE_CODE_USE_BEDROCK` senza il suo
  indirizzo): avvialo con `latet claude`, o esegui una volta `latet agents apply claude` per tutte
  le sessioni.
- **Le impostazioni gestite della tua organizzazione** impongono un indirizzo: vedi
  [Endpoint aziendali](../agents/company-endpoints/#dove-latet-non-può-mettersi-davanti).

### Bedrock dice che il login AWS è scaduto

Latet firma le richieste a Bedrock con il tuo profilo AWS, e il login su cui si basa è scaduto.
Esegui il comando indicato nel messaggio (`aws sso login --profile work`), poi invia di nuovo: non
serve riavviare nulla. Senza la AWS CLI, Latet legge solo le chiavi scritte in `~/.aws`; un login
SSO richiede la AWS CLI, e `latet doctor` lo dice. Latet cerca `aws` nel proprio PATH, poi in
`/usr/local/bin`, `/opt/homebrew/bin`, `/usr/bin`, `~/.local/bin` e `/snap/bin` (in
`C:\Program Files\Amazon\AWSCLIV2` su Windows). Se la tua AWS CLI si trova altrove, avvia Latet da
una shell in cui `aws` funziona.

### Un endpoint aziendale non è raggiungibile

La richiesta è arrivata a Latet, ma la destinazione a cui la inoltra non ha risposto. Controlla
l'indirizzo in Agenti protetti → Dove vanno le richieste nella dashboard, o con
`latet config get upstreams`; Claude Code mostra l'host della destinazione nel suo errore.

### Claude Desktop non passa dal daemon

È il comportamento previsto: l'app desktop ignora `ANTHROPIC_BASE_URL`. Le sessioni locali nella
sua scheda Code hanno il plugin e il suo controllo finale, ma non il controllo del daemon, e non
vengono registrate nella dashboard. Vedi [Claude Code](../agents/claude-code/).

### Remote Control non c'è più in Claude Code

È il comportamento previsto finché le richieste passano da Latet: Claude Code disattiva Remote
Control quando il suo URL di base è personalizzato. `latet agents revert claude` lo riporta, e
Claude Code non passa più da Latet.

### La dashboard dice che i suoi file non fanno parte di questa installazione

Stai eseguendo Latet da un checkout dei sorgenti. Compila la dashboard: `npm ci`, poi
`npm run build`, in `dashboard/`. Le release la includono. Anche la pagina del tutorial ne ha
bisogno: fino ad allora, `latet tutorial` avvisa che la sua pagina non verrà mostrata.

### Il tutorial non si apre, o chiede di essere avviato di nuovo

- **Non si è aperto nessun browser:** esegui `latet tutorial --print-url`, e apri nel browser che
  preferisci il link che stampa. Il link funziona una volta sola, per due minuti.
- **La pagina chiede di avviare di nuovo il tutorial:** il suo link è già stato usato, o sono passati
  più di due minuti. Premi Ctrl+C dove gira il tutorial, e avvialo di nuovo: i capitoli che hai
  finito restano completati.
- **Si è fermato per un errore:** ha stampato le ultime righe del suo log, e conserva il log completo
  nella cartella della sandbox finché non lo esegui di nuovo. Apri una issue allegandolo.

### Un aggiornamento non riesce su Windows perché dei file sono in uso

Usa `latet upgrade`: ferma il daemon, installa la nuova versione in una finestra a parte quando il
comando è finito (Windows non sostituisce i file di un programma in esecuzione), e riavvia Latet.

Un Latet 0.9.0 o 0.9.1 aggiornato con il suo `latet upgrade` su Windows può non avviarsi più, e
`latet` risponde `No module named 'latet'`: rilancia l'installer, che installa l'ultima versione per
intero.

### Tornare alla versione che avevi

`latet upgrade --to 0.9.9` installa quella versione invece dell'ultima. Ogni `latet upgrade` copia
prima la cassaforte, la cronologia e le impostazioni come sono, in `backups/before-<versione>-<ora>`
nella cartella dei dati di Latet; tiene le tre copie più recenti. Tornando alla versione con cui è
stata fatta una copia, l'aggiornamento propone di ripristinarla: dice quanti valori la cassaforte ha
imparato dopo, che andrebbero persi, e lascia i tuoi dati come sono a meno che tu non risponda sì nel
tuo terminale. Se la ripristini, i tuoi file come sono ora vengono copiati prima, in una copia a parte.

Per ripristinare una copia a mano: ferma Latet (`latet stop`), copia `latet.db` ed `exchanges.db` della
copia nella cartella dei dati al posto di quelli che ci sono, togliendo i loro file `-wal` e `-shm`,
il suo `config.yaml` dove c'è il tuo e il suo `config.reviewed.json` nella cartella dei dati, poi avvia
Latet. Una copia si apre solo con la chiave di questo computer, che resta dov'è.

### Un aggiornamento si ferma prima di cominciare: la copia non si può fare

`latet upgrade` copia la cassaforte, la cronologia e le impostazioni prima di cambiare qualsiasi cosa.
Quando quella copia non si può fare, o sul disco non c'è spazio per la copia e per l'installazione
accanto (dice quanto spazio serve), dice perché e si ferma: non è stato installato nulla, e il
daemon, se era in esecuzione, viene riavviato. Fai spazio, o cancella le copie più vecchie in
`backups` nella cartella dei dati di Latet, e rilancialo.

### Non si riesce a trovare l'ultima release

Gli installer e `latet upgrade` chiedono all'API di GitHub qual è l'ultima release, e ne installano
il wheel. Quando non ci riescono, dicono perché e non cambiano nulla:

- **L'API di GitHub ha risposto 403** (o 429): accetta 60 richieste all'ora da uno stesso
  indirizzo, e un ufficio dietro un unico indirizzo può esaurirle. In quel caso entrambi leggono la
  pagina dell'ultima release, che non viene conteggiata; se non riesce nemmeno questo, aspetta
  un'ora, o installa a mano (vedi sotto).
- **GitHub non è raggiungibile:** non c'è connessione, o c'è di mezzo un proxy.
- **L'ultima release non ha un wheel,** o non ce n'è nessuna: installa
  [dai sorgenti](../getting-started/installation/#esegui-dai-sorgenti).

Per installare una release a mano, prendi l'indirizzo del suo wheel dalla pagina delle
[release](https://github.com/Latet-AI/latet/releases), e passalo all'installer in `LATET_SOURCE`
(aggiorna anche un Latet già installato; poi esegui `latet start`, e `latet agents apply claude` se
Claude Code passa da Latet in modo permanente):

```sh
curl -LsSf https://raw.githubusercontent.com/Latet-AI/latet/main/scripts/install.sh | LATET_SOURCE="latet[ner,ocr] @ https://github.com/Latet-AI/latet/releases/download/vX.Y.Z/latet-X.Y.Z-py3-none-any.whl" sh
```

Su Windows (PowerShell):

```powershell
$env:LATET_SOURCE = "latet[ner,ocr] @ https://github.com/Latet-AI/latet/releases/download/vX.Y.Z/latet-X.Y.Z-py3-none-any.whl"
irm https://raw.githubusercontent.com/Latet-AI/latet/main/scripts/install.ps1 | iex
```

Funziona anche un wheel che hai scaricato: il suo percorso al posto dell'indirizzo.

`LATET_SOURCE` viene installato così com'è: un Latet installato con altri extra li conserva solo se
anche `LATET_SOURCE` li indica. Su un server serve anche `server`, come in `latet[ner,ocr,server] @ …`;
`latet upgrade` dice quali extra indicare. Un server installato come servizio di sistema si aggiorna
come dice
[Gestione del server](../concepts/server-operations/#aggiornare-un-latet-installato-come-servizio-di-sistema).

## FAQ

### Funziona con un abbonamento Claude Pro o Max?

Sì, senza chiave API: la modalità client serve proprio a questo. Claude Code gira senza modifiche,
accedi con il suo login, il plugin maschera al suo interno, e il daemon inoltra il corpo di ogni
richiesta byte per byte. Vedi [Claude Code](../agents/claude-code/#abbonamenti-pro-e-max).

### Hermes Agent o OpenClaw possono usare il mio abbonamento Claude tramite Latet?

No. Anthropic consente di usare un abbonamento in Claude Code e nelle sue app, e Latet non lo presta
a nient'altro. Gli agenti autonomi passano dal gateway con una chiave API: una chiave OpenAI o
OpenRouter (OpenRouter offre anche i modelli Claude), o una chiave API di Anthropic. Vedi
[Hermes Agent, OpenClaw e altri agenti](../agents/autonomous-agents/). Hermes Agent con l'accesso
tramite ChatGPT è un altro discorso: passa da Latet con quell'accesso, vedi
[Accesso con ChatGPT](../agents/autonomous-agents/#accesso-con-chatgpt).

### Perché Latet non riscrive semplicemente il traffico di Claude Code?

Claude Code aggiunge a ogni richiesta un blocco di attribuzione con un'impronta della conversazione,
e la guida di Anthropic sui gateway chiede a un gateway di ispezionare le richieste senza
modificarle. Per questo il mascheramento avviene dentro Claude Code, prima che la richiesta venga
costruita, e il daemon si limita a verificarla. Vedi
[Come funziona](../concepts/how-it-works/#modalità-client-claude-code).

### Il modello riesce ancora a fare il suo lavoro con valori fittizi?

Di solito sì. I valori fittizi mantengono il formato dell'originale, quindi il codice che gestisce
una chiave, un indirizzo email o un IBAN ha ancora senso per il modello. Solo che non conosce mai il
valore reale. Latet però lo rimette solo al posto del valore fittizio in sé: se il modello scrive
*Dear Laura* perché l'indirizzo fittizio inizia con `laura.`, quel saluto resta.

### Il mascheramento rompe la cache dei prompt del provider?

No. Lo stesso valore riceve sempre lo stesso valore fittizio, e i turni precedenti vengono inviati di
nuovo esattamente come prima, quindi il provider può ancora leggerli dalla sua cache. La pagina
**Statistiche** della dashboard mostra quanta parte di ogni prompt veniva dalla cache.

### Dove posso vedere cosa è stato davvero inviato?

Esegui `latet dashboard`. Vedi la [guida alla dashboard](../dashboard/).

### Come lo disattivo?

`latet global-uninstall` riporta ogni agente com'era, rimuove l'avvio all'accesso e ferma il daemon.
Gli strumenti che hai fatto puntare a Latet nelle loro impostazioni ne conservano l'indirizzo:
rimetti il loro. Eseguire di nuovo `latet global-install` lo riattiva.

### Latet invia qualcosa da qualche parte?

Solo il traffico del tuo agente, verso il provider (o l'endpoint aziendale) che il tuo agente usa
già. Le eccezioni avvengono tutte quando lo chiedi tu: `latet ner install` e `latet ocr install`
scaricano i loro modelli da huggingface.co una volta; gli installer e `latet upgrade` chiedono a
GitHub qual è l'ultima release, e ne scaricano il wheel da lì; e il revisore locale viene
interrogato sul tuo server. Non c'è nessun servizio cloud di Latet, nessuna telemetria e nessuna
statistica di utilizzo.

### I miei dati sono al sicuro una volta installato Latet?

Più al sicuro, non del tutto al sicuro. Latet maschera solo ciò che i suoi rilevatori riconoscono, e
alcune superfici e alcuni tipi di file sono fuori dalla sua portata. Leggi
[Cosa è protetto e cosa no](../concepts/protection-scope/).

### E le immagini e i PDF?

Scarica i modelli di riconoscimento del testo con `latet ocr install` (un Latet installato senza
l'extra `ocr` su cui girano lo ottiene con `latet upgrade`): il testo negli screenshot e nelle
immagini viene allora letto sul tuo computer e mascherato, e ogni valore viene coperto sull'immagine
con il suo valore fittizio. Vedi [Screenshot e immagini](../concepts/images/).

Senza i modelli, una richiesta che contiene un'immagine non viene inviata. I PDF e gli altri
documenti non vengono letti, quindi nemmeno una richiesta che ne contiene uno viene inviata: dai
all'agente il testo, invece.

### Un'immagine è stata rifiutata

L'agente ha ricevuto un errore invece di una risposta, e non è stato inviato niente:

- *Latet cannot read this image's text: text recognition is not installed...*: il riconoscimento del testo non è
  installato, o è impostato `ocr: off`. Installalo (`latet ocr install` su un computer; su un server di Latet lo installa il suo amministratore), poi riporta la conversazione a prima
  dell'immagine o iniziane una nuova, perché l'immagine resta nella sua cronologia.
- *Latet cannot read all of this image's metadata or embedded images...*: in una richiesta che Latet
  si limita a verificare, come quelle di Claude Code, una foto conteneva una posizione, le note del produttore
  della fotocamera, una miniatura o una seconda immagine. Toglile e allegala di nuovo, come dice
  [Le foto e i loro metadati](../concepts/images/#le-foto-e-i-loro-metadati).
- *Latet cannot fully inspect original WebP images in verify-only mode...*: esporta l'immagine come
  PNG, e allegala di nuovo.

### Un'immagine è stata trattenuta

Il modello ha ricevuto *[image withheld by Latet: ...]* al posto di un'immagine, con il motivo:
- *the text recognition models were still loading*: i modelli di riconoscimento del testo si
  stavano ancora caricando, perché il daemon era appena partito. Inviala di nuovo.
- *it could not be read*: non è stato possibile leggerla. Può essere un'immagine animata, una più
  grande di 20 MB o di 40 megapixel, o un file che non è un'immagine valida.
- *its text could not be read (OcrTooManyTiles)*: l'immagine è così lunga rispetto alla sua
  larghezza, o così larga rispetto alla sua altezza, che leggerla richiederebbe più di 16 parti, come
  lo screenshot di una pagina lunga più di circa 29.000 pixel. Cattura la pagina in più screenshot, o
  ritagliala su ciò che serve all'agente.
- *its text could not be read (OcrTooWide)*: una riga di testo è troppo lunga rispetto alla sua
  altezza per essere letta, come una riga che attraversa più schermate. Ritaglia l'immagine su ciò
  che serve all'agente.
- *its text could not be read (OcrTooLong)*: leggerla ha richiesto più tempo di quanto una lettura
  possa durare. Inviala di nuovo, o invia un'immagine più piccola.
- *you withheld it in the Live Reviewer*: l'hai trattenuta tu nel Revisore Live, spuntando
  *Non inviare questa immagine*.
- *the local reviewer saw a value in it ...*: il [revisore locale](../concepts/llm-review/#immagini),
  a cui è stata mostrata l'immagine, ci ha visto un valore che Latet non ha trovato nel testo letto,
  quindi non ha potuto coprirlo. Mascheralo a mano nel Revisore Live, o ritaglia l'immagine per
  escluderlo.

### Posso eseguire Latet in una sandbox con il mio agente?

Sì. Latet non è a sua volta una sandbox, e funziona dentro una sandbox: installalo dove gira
l'agente, così l'agente lo raggiunge su `127.0.0.1`.

### La mia azienda può usare Latet gratuitamente?

Sì, qualunque sia la sua dimensione, per il proprio lavoro, su qualsiasi numero di computer e
server. Anche l'uso personale e quello non commerciale sono gratuiti. Per la Community Edition serve
una licenza commerciale solo per vendere Latet, offrirlo ad altri come servizio, integrarlo in un
prodotto che vendi o per un fork commerciale: scrivi a [info@latet.ai](mailto:info@latet.ai).
L'Enterprise Edition, i file nelle cartelle `ee`, aggiunge ciò che serve a un'azienda per gestire Latet
in modo centralizzato: le sue funzionalità richiedono in produzione una licenza Latet Enterprise, un file di
licenza che Latet controlla sul tuo server di Latet senza contattare nessuno, e usarle per sviluppare e
fare test è gratuito. Per provarle prima, chiedi una licenza di prova di 32 giorni allo stesso indirizzo. La Community
Edition non controlla mai una licenza: non ci sono chiavi. Vedi [Edizioni e licenza](../enterprise/) e
[LICENSING.md](https://github.com/Latet-AI/latet/blob/main/LICENSING.md) per i dettagli e gli esempi.

### Da dove viene il nome?

*Latet* in latino significa "si nasconde", come in *latet anguis in herba*: "un serpente si
nasconde nell'erba". Latet nasconde i tuoi segreti in bella vista: il modello vede un valore del
tutto simile a quello reale.
