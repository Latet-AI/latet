---
title: Registro delle modifiche
description: Le modifiche importanti di Latet, dalle più recenti.
---

Latet segue il [versionamento semantico](https://semver.org). Le modifiche non ancora in una versione
sono elencate in **Non rilasciato**; ogni versione elenca le sue modifiche dalla più recente.

Questa pagina riporta le modifiche non ancora rilasciate e le versioni dalla 0.10.2 in poi. Le
versioni precedenti, dalla 0.10.0 indietro, sono nel
[registro delle modifiche in inglese](../../changelog/#0100-2026-10-27).

## Non rilasciato

Cosa arriva dopo è nella [roadmap](../roadmap/): un rifiuto esplicito dalla modalità auto, gli
strumenti MCP mascherati prima che Claude Code li legga, un installer firmato per Windows, i tuoi
modelli dei nomi, altri agenti, e la documentazione in altre lingue.

## 0.20.0 (2027-01-02)

Latet 0.20.0 porta ciò che ha trovato una revisione completa del suo codice. Il testo non esce più
in chiaro quando il rilevatore di dati personali fallisce o una riga ha un commento
`gitleaks:allow`; Latet non crea mai una nuova chiave radice sopra una cassaforte che non riesce ad
aprire, e dice che cosa fare; i file di impostazioni vengono scritti per intero o per niente, e un
annullamento o un ripristino interrotto rimette i tuoi file com'erano; i comandi lanciati con `sudo`
non lasciano più file di root nella tua cartella home; e un server Latet libera il posto di ogni
agente che è terminato. Quando Latet non parte, ora dice perché.

- **Se il rilevatore dei dati personali fallisce, la richiesta si ferma.** Un errore in una delle
  sue ricerche lasciava passare il testo come se non contenesse dati personali: ogni indirizzo
  e-mail, numero di telefono, IBAN e numero di carta che conteneva usciva in chiaro, e il controllo
  finale li lasciava passare. Ora Latet ferma la richiesta, come già faceva quando falliva un
  qualsiasi altro rilevatore.
- **Un commento `gitleaks:allow` non lascia più uscire in chiaro le chiavi della sua riga.** Il
  commento dice alla scansione di un repository di saltare una chiave messa nel commit di proposito,
  e Latet lo rispettava a sua volta: bastava un commento così in un file letto da un agente, o
  nell'output di un comando, per mandare in chiaro al provider una chiave GitHub, AWS o Stripe sulla
  stessa riga. Ora Latet maschera quelle chiavi come tutte le altre.
- **La modalità dati rigorosa maschera riga per riga un testo di più di 2.000.000 di caratteri.**
  L'output di uno strumento o un valore JSON così lungo non viene letto per le sue strutture, e la
  modalità dati rigorosa non vi mascherava nulla: una grande esportazione usciva con ogni nome,
  indirizzo e stipendio in chiaro. Ora ognuna delle sue righe viene mascherata per intero, come già
  avveniva per un file nominato da una regola ([dati di
  produzione](../concepts/production-data/#le-strutture-che-latet-legge)).
- **Un testo controllato o mascherato mentre cambiano le tue impostazioni viene controllato e
  mascherato di nuovo con quelle nuove.** Quando una modifica delle tue impostazioni (un termine o
  una regola di campo che aggiungi, per esempio) entrava in vigore mentre si controllava una
  richiesta, ciò che quel controllo aveva trovato pulito con le vecchie regole veniva ricordato come
  pulito anche con le nuove, e lo stesso testo non veniva controllato di nuovo: in Claude Code, dove
  è il controllo finale a leggere ogni richiesta prima che parta, un valore che le nuove regole
  fermano poteva uscire in chiaro. Un testo mascherato in quel momento con le vecchie regole poteva
  anche essere riusato con le nuove, lasciando in chiaro ciò che queste mascherano. Ora ciò che un
  controllo o un mascheramento trova viene conservato con le regole con cui è stato fatto. Una
  richiesta preparata di nuovo per questo motivo non viene più rifiutata per ciò che rimanda degli
  elementi del provider (le firme del ragionamento o il ragionamento cifrato, per esempio): la sua
  prima preparazione continuava a occupare parte dello spazio che Latet riserva al registro di
  questi elementi mentre la seconda ne occupava altrettanto, e con quello spazio quasi pieno la
  richiesta veniva rifiutata e non partiva mai.
- **OpenCode resta com'è quando uno dei suoi provider ha già un indirizzo proprio.** Un `baseURL`
  per Anthropic, OpenAI o OpenRouter nell'`opencode.json` di OpenCode, come quello del gateway della
  tua azienda, veniva sovrascritto con quello di Latet: le richieste di OpenCode passavano allora da
  Latet direttamente al provider, scavalcando il gateway, con la chiave del gateway. Come per Codex
  con un indirizzo davanti a cui Latet non può mettersi, `latet agents apply opencode`,
  `latet global-install` e `latet upgrade` ora lasciano OpenCode com'è e indicano l'indirizzo, e
  OpenCode continua a mandare lì le sue richieste, non attraverso Latet. Per farlo passare da Latet,
  togli quel `baseURL`. Anche quando il file di OpenCode contiene un errore che impedisce a Latet di
  leggerlo, per esempio lasciato da una modifica a mano, OpenCode resta com'è, e gli stessi comandi
  dicono di correggere il file. Latet legge inoltre il file di OpenCode esattamente come lo legge
  OpenCode: una virgola seguita da `]` o `}` dentro un valore di testo (`"a, ]b"`) veniva tolta, e
  da quella lettura dipende se al file si può affidare la chiave di avvio di `latet opencode`.
  Annullare Latet in OpenCode non toglie più un `baseURL` che hai impostato dopo averlo applicato.
  Se una versione precedente ha sovrascritto il tuo indirizzo, `latet agents revert opencode` lo
  rimette se da allora non hai modificato il file di OpenCode; altrimenti rimettilo a mano
  ([OpenCode](../agents/opencode/)).
- **Un'immagine della cronologia si apre senza che nulla al suo interno venga eseguito.** Con
  `history: full`, un'immagine inviata da un agente e registrata come SVG si apriva come una pagina
  della dashboard stessa: uno script al suo interno poteva chiamare l'API della dashboard con la tua
  sessione. Ora queste immagini vengono servite con il tipo reale dei loro byte (PNG, JPEG, WebP o
  GIF), mai con quello dichiarato dalla loro richiesta, e con una policy che non lascia eseguire
  nulla al loro interno, come già avveniva per un'immagine in attesa nel Revisore Live; tutto il
  resto viene offerto come file da salvare.
- **Una richiesta alla dashboard che Latet non riesce a leggere viene rifiutata, mai letta come
  vuota.** Una richiesta il cui corpo non era un oggetto JSON, era troncato o superava 8 MB veniva
  letta come vuota: approvare tutti i testi in attesa di un progetto, con un corpo troncato,
  approvava ogni testo in attesa nel Revisore Live, di tutti i progetti, come fa di proposito una
  richiesta vuota. Ora una richiesta così viene rifiutata, e non cambia nulla.
- **Un valore trovato da Latet non viene mai scritto in una riga di log o in un traceback.** Una
  riga di log, il messaggio di un errore o un traceback che citava uno dei valori trovati o
  mascherati da Latet poteva mostrare il valore stesso. Ora ne mostra il tipo e il valore fittizio,
  mai il valore.
- **Una richiesta più grande di quanto Latet legge viene rifiutata per la sua dimensione, anche
  quando è il mascheramento a ingrandirla.** Su un WebSocket, come quello su cui parla Codex con
  l'accesso ChatGPT, un turno più grande di quanto Latet legge (32 MiB per impostazione predefinita,
  il `max_request_mb` di un server) veniva rifiutato come un frame di testo che non è JSON, e uno
  ingrandito dai suoi valori fittizi chiudeva la connessione. Su HTTP come su un WebSocket, una
  richiesta ingrandita dalle maschere del revisore locale o dalle tue nel Revisore Live finiva in un
  errore del server, o chiudeva il WebSocket. Ora ognuna viene rifiutata indicando la dimensione che
  non può superare, senza inviare nulla, come già avveniva per una richiesta arrivata troppo grande
  su HTTP.
- **Un doppio clic in Approvazioni aziendali non decide più l'elemento successivo senza che sia
  letto, con Latet Enterprise.** Quando una modifica alle impostazioni o un testo del Revisore Live
  usciva dall'elenco una volta deciso, il successivo saliva sotto il puntatore, e il secondo clic di
  un doppio clic lo approvava senza che fosse letto; lo stesso accadeva quando una modifica che
  usciva dall'elenco sopra un testo aperto portava il suo *Approva* sotto il puntatore. Una
  decisione in **Approvazioni aziendali**, su una modifica, un testo o una scheda di *Novità nelle
  richieste*, ora conta solo dopo che l'intero elenco, e il testo aperto, sono rimasti visibili così
  come sono per 400 ms, come già in **Approvazioni**.
- **Le impostazioni di Latet e quelle dei tuoi agenti vengono scritte per intero o per niente.** Un
  calo di corrente o una schermata blu subito dopo che Latet aveva scritto `config.yaml` o
  `config.reviewed.json` poteva lasciare il file vuoto o pieno di zeri: ora ognuno è sul disco prima
  di prendere il suo nome. Il `config.toml` di Codex, l'`opencode.json` di OpenCode e il
  `settings.json` di Claude Code venivano riscritti sul posto quando Latet veniva applicato,
  annullato o scollegato (`latet disconnect`), e un disco pieno o un crash poteva lasciarne uno
  scritto a metà, che né l'agente né l'annullamento successivo riuscivano a leggere. Ora anche loro
  vengono scritti per intero, ognuno con i suoi permessi, e un link a uno di essi, come quelli che
  creano i gestori di dotfile, resta un link. Ora vengono scritti per intero anche la chiave radice
  in `root.key`, la chiave del revisore locale e il token del bridge del plugin di Claude Code,
  leggibili solo da te prima che la chiave ci sia dentro: un crash tra la creazione del file e la
  sua scrittura lasciava un token del bridge vuoto, che spegneva per sempre il bridge del plugin, e
  la chiave restava in un file con i permessi di ogni file nuovo finché Latet non lo rendeva privato
  un attimo dopo, o per sempre dove il file system non lo permette. Un token del bridge vuoto ora
  viene creato di nuovo.
- **I Latet che partono per la prima volta nello stesso momento usano le stesse chiavi.** Il daemon
  all'accesso, il wrapper di un agente e un plugin possono partire insieme, e ognuno creava un token
  del bridge e una chiave radice propri (in `root.key` o nel portachiavi del sistema). Il daemon
  poteva allora rifiutare `latet stop` e il plugin di Claude Code finché non lo riavviavi, o
  sigillare la cassaforte con una chiave che all'avvio successivo non trovava più. Ora usano tutti
  quelli del primo, anche su un disco di rete che non accetta lock. `latet server init` fa lo stesso
  con il file della chiave principale.
- **Un'applicazione interrotta si può annullare.** `latet agents apply` registrava come annullare un
  file solo dopo averlo scritto: fermato da un file che non poteva scrivere o da un disco pieno, non
  lasciava alcuna registrazione, e l'indirizzo di Latet poteva restare per sempre nelle impostazioni
  di un agente (il `config.toml` di Codex, per esempio), letto dall'applicazione successiva come
  tuo. Ora l'annullamento di ogni file viene registrato prima di scrivere il file, e quello di
  Claude Code prima di installare il suo plugin; `latet agents apply` indica allora il file che non
  ha potuto scrivere, con una frase invece che con un traceback, e dice che `latet agents revert`
  annulla ciò che ha cambiato.
- **Il ripristino di un agente dice che cosa non ha potuto ripristinare, e prosegue con il resto.**
  `latet agents revert` e `latet global-uninstall` si fermavano al primo file di impostazioni che non
  potevano leggere, e dicevano `not applied` di un agente le cui impostazioni portavano ancora a Latet
  senza che Latet ne avesse traccia. Ora ripristinano tutti gli altri agenti, nominano il file, dicono
  come finire ed escono con 1, e anche `latet disconnect` dà il motivo. E un agente che un
  aggiornamento non riesce ad applicare di nuovo continua a passare da Latet: alcuni finivano per
  andare direttamente al loro provider.
- **`latet upgrade` aspetta che il daemon termini prima di installare.** Proseguiva appena la porta
  del daemon si chiudeva, mentre il daemon stava ancora chiudendo la cassaforte e la cronologia: su
  Windows, sostituire i file di un Latet ancora in esecuzione poteva lasciare l'installazione
  rimossa a metà. Ora aspetta che il processo del daemon termini, come già faceva `latet restore`, e
  solo allora copia la cassaforte, la cronologia e le impostazioni; se non termina non copia nulla,
  non installa nulla e dice di riprovare. Un aggiornamento che si interrompe dopo aver fermato il
  daemon, con Ctrl+C o per un errore durante la copia, avvia di nuovo il daemon, e lo dice quando
  non riparte: il daemon poteva restare fermo senza che nulla lo dicesse, e le richieste degli
  agenti fallivano fino a `latet start`.
- **Un Latet occupato non viene più preso per un altro programma, né per uno non in esecuzione.**
  Quando Latet non rispondeva per qualche secondo, `latet global-install` spostava i tuoi agenti su
  una seconda porta, dove partiva un secondo Latet sugli stessi dati, e `latet upgrade` e `latet
  restore` sostituivano file che aveva aperti. Ora ciascuno dice che cosa lo impedisce e non cambia
  nulla; e due Latet avviati insieme non perdono più di vista quello in esecuzione.
- **Latet non crea più una nuova chiave radice sopra una cassaforte che non riesce ad aprire.**
  Quando all'avvio il portachiavi del sistema non rispondeva (un portachiavi bloccato, o una
  sessione che non ne ha uno), o aveva perso la chiave (perché era stato azzerato, per esempio),
  Latet creava una nuova chiave radice sopra la cassaforte esistente, lasciando la cassaforte e la
  cronologia divise tra due chiavi; e una chiave radice conservata danneggiata (in `LATET_ROOT_KEY`,
  nel file indicato da `LATET_ROOT_KEY_FILE`, nel portachiavi o in `root.key`) veniva usata così
  com'era, o fermava l'avvio senza dire dove fosse conservata, e un `root.key` vuoto dava una chiave
  vuota. Ora il daemon non parte, e dice dove è conservata la chiave e che non contiene 32 byte in
  base64, o che il portachiavi non ha risposto o non mostra alcuna chiave, e che cosa fare in quel
  caso.
- **Ciò che `latet restore` ripristina con `LATET_KEYRING=off` si apre quando il portachiavi torna
  attivo.** È ciò che il comando dice di impostare dove non riesce a raggiungere il portachiavi del
  sistema (via SSH, per esempio). Se nel portachiavi c'era ancora una chiave radice più vecchia, il
  Latet successivo che lo raggiungeva leggeva quella, e i valori ripristinati non si aprivano. Ora
  viene letta la chiave ripristinata in `root.key`.
- **Una cartella dati ha una sola chiave radice, comunque venga avviato Latet.** Se un avvio
  raggiungeva il portachiavi del sistema e un altro no (il tuo desktop e una sessione SSH,
  `LATET_KEYRING=off` in una sola shell, o un portachiavi che non conserva nulla, impostato per un
  altro programma in `PYTHON_KEYRING_BACKEND`), ognuno poteva creare una chiave radice propria, e ciò
  che era cifrato con una non si apriva con l'altra. Ora il primo avvio annota nella cartella dati
  dove è conservata la chiave, in `root.key.first`. Un Latet che non riesce a leggerla lì non ne crea
  più un'altra: non parte, e dice cosa fare. In quel caso `latet backup --vault` non salva nulla,
  mentre prima salvava la cassaforte con una chiave che non la apriva.
- **`latet restore --abort` rimette i file di questo computer com'erano.** Su un computer senza
  `config.yaml`, come dopo una nuova installazione, le impostazioni del backup restavano in vigore
  dopo l'annullamento, e niente lo diceva: se contenevano il profilo `secrets`, i dati personali
  arrivavano al provider. Inoltre, se un ripristino si interrompeva mentre metteva da parte la
  cassaforte di questo computer, o si interrompeva il suo annullamento, annullarlo poteva eliminare
  `latet.db-wal`, il file in cui SQLite tiene ciò che ha appena scritto, e con esso gli ultimi
  valori trovati. Ora le impostazioni, la cassaforte, la cronologia e `root.key` tornano com'erano.
- **Un valore che dimentichi non torna più da una copia in uso.** Quando *Dimentica* trovava una
  copia fatta da `latet upgrade` e tenuta da un altro programma, e non riusciva ad annotare accanto
  alle copie cosa farle in seguito (con il disco pieno, per esempio), la copia conservava il valore,
  e ripristinarla con `latet upgrade --to` riportava indietro il valore; il log poteva persino dire
  che sarebbe stato fatto la volta successiva. Ora una copia così viene cancellata, o messa da parte
  e non più proposta dove non si può cancellare, e il log dice perché ([Sicurezza e modello delle
  minacce](../security/#come-latet-protegge-se-stesso)).
- **Un errore imprevisto del revisore locale conta come un server che non risponde.** Un errore che
  nessuna revisione prevede (un server il cui elenco dei modelli non è un oggetto JSON, o un difetto
  di Latet) chiudeva la richiesta con un errore del server; in background (`background`) lasciava il
  testo senza risposta e il revisore si fermava fino al testo successivo, e un server locale il cui
  numero di slot non è un numero fermava il revisore in background al primo testo, lasciando senza
  revisione tutti i successivi. Ora una revisione così fallisce come una il cui server non risponde:
  la richiesta segue `on_failure`, il revisore in background passa al testo successivo, e un numero
  di slot che non riesce a leggere conta come uno.
- **`latet stop` non termina mai un programma diverso dal daemon di Latet.** Quando ciò che
  rispondeva sulla porta di Latet rifiutava il token di questa cartella dei dati (il Latet di
  un'altra cartella, o un altro programma) mentre `daemon.pid` conteneva ancora il numero di un
  vecchio processo, `latet stop` terminava a forza qualunque programma avesse ora quel numero; e uno
  stop non riuscito cancellava `daemon.pid`, che serviva a quello successivo. Ora termina il
  processo del daemon solo dopo che quel daemon ha accettato di fermarsi e non è uscito in tempo,
  conserva `daemon.pid` finché qualcosa risponde sulla porta, e, come `latet connect`, dice che ciò
  che risponde lì ha rifiutato il token di questa cartella e che non è stato fermato nulla, invece
  di dire che Latet è ancora in esecuzione e proporre `latet stop`. Un altro programma sulla porta
  di Latet non viene più scambiato per Latet.
- **Il Latet di un altro account non viene più preso per il tuo.** Su un computer con più account,
  `latet start` e `latet status` davano Latet in esecuzione anche quando il Latet sulla porta era di
  un'altra persona, e `latet reload`, `latet stop` e altri comandi gli davano il tuo token. Ora dicono
  che la porta è `in use by another account's Latet` e non danno il tuo token al programma di nessun
  altro account, `latet global-install` sposta il tuo su una porta libera, e `latet stop` dice `Latet
  stopped.` solo quando un Latet si è fermato
  ([Risoluzione dei problemi](../troubleshooting/#la-porta-5283-è-già-in-uso)).
- **Con il revisore locale attivo, *Dimentica* non blocca più le risposte di tutti gli agenti.** Il
  revisore locale leggeva e scriveva le risposte che ricorda, conservate nella cassaforte, nel ciclo
  principale del daemon: mentre *Dimentica* teneva la cassaforte, a volte per secondi, ogni risposta
  che il daemon stava trasmettendo restava in attesa. Ora lo fa in un thread separato; su un server,
  le sue scritture in PostgreSQL non bloccano più le richieste di tutti sull'istanza.
- **Un agente il cui file di impostazioni contiene un errore viene mostrato come tale.** Quando il
  file di impostazioni di Claude Code o di OpenCode conteneva un errore (una virgola finale, o un
  `env` o un provider che non è un oggetto), `latet agents status` si fermava con un traceback,
  **Agenti protetti** non riusciva a mostrare gli agenti, e `latet doctor` dava errore su ogni
  agente. Ora un agente così è *Impostazioni illeggibili* nella dashboard, che dice di correggere il
  file e non propone più `latet agents apply`, che non riuscirebbe a leggerlo neanche lui;
  `latet agents status` lo mostra come illeggibile, e `latet doctor` dice di correggere il suo file
  di impostazioni.
- **Un errore in un file di impostazioni viene detto in una frase, senza citare il file.** Quando
  `config.yaml`, un file di regole o un valore dato a `latet config set`, `latet config add` o
  `latet server config` non era YAML valido, alcuni comandi finivano con un traceback, con il solo
  nome di un errore o con le parole del lettore YAML, che citano la riga e possono mostrare un segreto
  che contiene. Ora ogni comando dice che cosa non va e a quale riga, e nulla di ciò che vi è scritto.
- **Un WebSocket che fallisce prima che il suo provider risponda compare nel log del daemon.**
  Veniva chiuso come se il provider non fosse raggiungibile, senza una riga che dicesse perché, così
  un difetto di Latet sembrava un provider fuori servizio. Ora il log indica l'errore per tipo, come
  fa per una richiesta HTTP.
- **Su un server, una persona non può più occupare tutte le voci di avvio.** Ogni agente che una
  persona aveva avviato tramite Latet (`latet claude`, per esempio) conservava la sua voce dopo la
  fine quando la sua uscita non era confermata, e una sola persona poteva riempire le 4.096 voci del
  server: gli avvii di tutti gli altri venivano allora rifiutati. Ora ogni persona ne conserva al
  massimo 256.
- **Su un server, una dashboard aperta non blocca più le richieste di tutti.** Il numero di
  dashboard aperte, che il Revisore Live legge, e le modifiche alle impostazioni in attesa venivano
  letti da Valkey o da PostgreSQL nel ciclo che serve le richieste di ogni persona, che aspettavano
  ogni andata e ritorno; ora vengono letti in un thread separato.
- **Il log di un server dice quando il database o Valkey falliscono in un avvio.** Un errore del
  database o di Valkey nel lavoro di un avvio, o con ciò che una richiesta conserva in Valkey, che
  Latet non prevedeva veniva trattato come un dato non disponibile o assente, senza nulla nel log
  che un operatore potesse seguire. Ora il log lo indica per tipo di errore, al massimo una volta al
  minuto per ciascuno. Una riga sulle scritture dei testi del modello che Valkey non ha accettato in
  tempo ora conta una per una le scritture scartate insieme, che contava come una sola, dicendo le
  altre un minuto dopo o mai.
- **Il log di un server dice che cosa è successo quando un passaggio del suo lavoro non è finito.**
  Quando PostgreSQL o Valkey non rispondevano, la riga finiva sempre con "the request was refused"
  (la richiesta è stata rifiutata), anche dove nessuna richiesta lo era: un computer che restituiva
  il suo token, per esempio, riceveva la sua risposta, e la chiusura delle sessioni della persona
  veniva ritentata, subito e poi ogni dieci secondi. Ora la riga dice che una richiesta è stata
  rifiutata solo dove lo è stata davvero.
- **Un valore fittizio generato di nuovo all'avvio di Latet segue le regole di uno nuovo.** Per un
  valore conservato così come è scritto con degli escape (`Mario%20Rossi`, `Niccol&#242;`) e il cui
  valore fittizio lo conteneva, quello generato al suo posto nasceva dagli escape così come sono
  scritti, non da ciò che rappresentano: non era scritto negli escape del valore, poteva ancora
  contenere il valore così come si legge, e il dominio di un indirizzo poteva ricevere un valore
  fittizio diverso da quello che ha altrove. Ora viene generato e controllato come quello di un
  valore nuovo.
- **Una richiesta non annulla più un *Dimentica* fatto nel frattempo, né il contrario.** Quando
  *Dimentica* e una richiesta della stessa conversazione cambiavano nello stesso momento i valori
  che Latet ricorda come scritti in chiaro da te in quella conversazione, e che da lì in poi lascia
  in chiaro, su un computer o su un server, una delle due modifiche poteva cancellare l'altra: un
  valore dimenticato poteva restare nell'elenco, o i valori aggiunti dalla richiesta potevano andare
  persi. Ora restano entrambe.
- **L'avvio all'accesso funziona da una cartella il cui percorso contiene uno spazio, `&`, `<`, `%`
  o `$`.** Su macOS e Linux, un Latet installato in un percorso così (una cartella home con uno
  spazio nel nome, per esempio) riceveva una voce di avvio automatico che il sistema non riusciva a
  leggere, o che eseguiva un percorso spezzato, mentre `latet service install` diceva di averla
  installata: il daemon non partiva all'accesso. Esegui di nuovo `latet service install`.
- **Su macOS, `latet service install` dice quando launchd non ha caricato la voce di avvio
  automatico di Latet.** `latet service install` e `latet global-install` passavano la voce a
  launchd, che su macOS avvia i programmi all'accesso, e ne ignoravano la risposta:
  `latet service install` diceva di averla installata anche quando launchd l'aveva rifiutata. Ora
  entrambi chiedono a launchd se ha caricato la voce. Se non l'ha caricata e hai una sessione
  desktop aperta, `latet service install` esce con 1 e con il motivo dato da launchd, mentre
  `latet global-install` riporta il motivo e va avanti con il resto. Se non hai nessuna sessione
  desktop aperta, per esempio via SSH, entrambi dicono che Latet partirà al tuo prossimo accesso.
  Come root (con `sudo`) entrambi si fermano prima di scrivere qualsiasi cosa, come spiega il punto
  seguente.
- **I comandi di Latet non girano più con `sudo` nella tua cartella home.** Su macOS, e su Linux con
  `sudo -E`, `sudo` mantiene la tua cartella home: quello che `latet config set`,
  `latet service install` o un altro comando vi scriveva apparteneva a root, e il tuo Latet non
  riusciva più a modificarlo, o non partiva affatto. Ora ogni comando si ferma prima di fare
  qualsiasi cosa, esce con 2 e ti chiede di eseguirlo con il tuo utente, senza `sudo`;
  `latet claude` e gli altri wrapper non avviano nessun agente. Funzionano ancora solo
  `latet server`, `latet stop`, `latet env`, `latet version` e, per un Latet che root ha installato
  per tutto il computer, `latet upgrade`. `latet server` ti chiede di usare `sudo -H` quando gli
  servirebbero la connessione o un certificato conservati nella tua cartella home; `latet upgrade`
  dice subito che non fa una copia della tua cassaforte, e ferma il tuo daemon. Dove un `sudo`
  precedente ha lasciato un file o una cartella di root, il comando senza `sudo` che li incontra li
  nomina, insieme al comando `sudo chown` che te li restituisce.
- **Un daemon avviato da un `sudo` precedente lascia il posto al tuo.** Quando la sua cartella è di
  nuovo tua, `latet start`, `latet claude` e gli altri wrapper, e `latet dashboard` fermano il
  daemon di root, avviano il tuo al suo posto e te lo dicono. Nel frattempo le richieste dei tuoi
  agenti falliscono all'indirizzo di Latet e non vanno da nessun'altra parte. Se il tuo non potesse
  partire, quello di root continua a proteggere i tuoi agenti, e il comando dice che cosa fare. Se
  quello di root resta in esecuzione accanto al tuo, per esempio perché nel frattempo hai cambiato
  la porta, oppure occupa la porta e non risponde, il comando indica il `sudo kill` che lo termina;
  se Latet non può sapere se a occupare la porta è quello di root, indica il comando che te lo
  mostra. `latet status` segnala quando il daemon è di root.
- **Un `latet env` che fallisce non lascia più senza Latet gli agenti di una shell.** Quando non
  riusciva a leggere `config.yaml`, o la connessione di questo computer a un server, non stampava
  alcuna variabile, e gli agenti avviati da una shell il cui profilo lo esegue andavano direttamente
  dal loro provider. Fallisce ancora e dice perché, ma ora stampa gli indirizzi di questo computer,
  così quegli agenti raggiungono Latet o nessuno.
- **`latet global-uninstall` nomina un agente che passa ancora da Latet.** Quando Latet non aveva
  traccia di aver modificato le impostazioni di un agente, perché le avevi unite a mano o erano
  state scritte con un'altra cartella dei dati, diceva "not applied" e terminava come se tutto fosse
  a posto. Ora nomina il file che porta ancora a Latet, lo lascia com'è ed esce con 1.
- **Una registrazione nella cronologia per cui il disco non ha spazio dice che il disco è pieno.**
  Con il disco pieno, scrivere uno scambio nella cronologia falliva con l'errore "no transaction is
  active", che nascondeva la causa.
- **Una richiesta compare nella cronologia anche quando Latet non riesce a prepararsi a leggerne la
  risposta.** Quando un errore imprevisto fermava Latet mentre si preparava a leggere una risposta
  (per rimettere i tuoi valori al posto dei loro valori fittizi, per esempio), la richiesta era
  arrivata al provider ma mancava dalla cronologia, e la risposta del provider restava aperta finché
  Latet non liberava di nuovo la sua memoria. Ora la risposta viene chiusa subito, e la richiesta
  compare nella cronologia con lo stato del provider, la segnalazione *Errore* e nessuna risposta,
  perché al tuo agente non ne è arrivata nessuna.
- **`NaN`, `Infinity` e `-Infinity` in una richiesta alle API di Latet vengono rifiutati.** Non sono
  JSON, ma l'API della dashboard, le chiamate dei plugin degli agenti, l'API per le applicazioni, il
  tutorial e l'amministrazione di un server li leggevano come numeri, e un limite confrontato con
  uno di essi non limita nulla. Ora ognuna di queste chiamate risponde 400, anche a un numero troppo
  grande da rappresentare, come `1e999`: le chiamate di Latet Enterprise lo facevano già. Ciò che un
  agente manda al suo modello viene letto come prima.
- **Un avviso su un termine che non si può mascherare non ripete mai il termine.** Quando il
  `latet.yaml` di un progetto o le sue impostazioni contenevano un termine senza lettere né cifre,
  l'avviso nella pagina del progetto lo citava, e un termine è un tuo valore. Ora dice di quale voce
  si tratta ("entry 2 left out"), come già facevano gli avvisi sui termini troppo lunghi e sui
  pattern. Un'importazione lo dice con le stesse parole. Un errore nello YAML di un `latet.yaml` o
  di un file importato ora viene indicato con la riga e la colonna, mai con il suo testo: un termine
  scritto senza virgolette che inizia con `!` veniva citato per intero.
- **Quando un errore interno impedisce di aprire una chiave di avvio, il terminale lo dice.**
  L'agente partiva senza la chiave, e il terminale diceva che Latet non aveva risposto in tempo, che
  non era la causa. Ora una riga riporta il tipo dell'errore, mai il suo testo, che potrebbe
  contenere una cartella o un token, e la frase che segue non indica più una causa che non conosce.
  Anche un passo del tutorial che non si è potuto eseguire ora mostra il tipo dell'errore, al posto
  del suo testo.
- **Ciò che cerchi nella Cassaforte resta fuori dall'indirizzo della pagina.** La dashboard scriveva
  la ricerca, spesso un valore reale, nell'indirizzo, e il browser la conservava nella cronologia.
  Ora l'indirizzo contiene solo il tipo, la classe e la pagina. Un link salvato in precedenza che
  contiene una ricerca apre la Cassaforte senza di essa e la toglie dall'indirizzo, ma aprirlo lo
  registra ancora una volta nella cronologia del browser; le voci già presenti restano lì finché non
  le elimini. Se ricarichi la pagina, o la apri in una nuova scheda, riparti senza la ricerca.
- **Ciò che cerchi nella Cassaforte non è più nemmeno negli indirizzi che la dashboard richiede.**
  La pagina mandava la ricerca a Latet nell'indirizzo della richiesta. L'indirizzo di una richiesta
  è ciò che un proxy scrive nel suo log di accesso, quindi il proxy di un'azienda davanti a un
  server Latet poteva conservare i valori reali cercati dalle persone. Ora la dashboard manda la
  ricerca nel corpo della richiesta. Le voci già presenti in un log del genere restano lì finché non
  le elimini; ricarica una dashboard rimasta aperta durante l'aggiornamento.
- **Su un server, un avvio rimasto a metà restituisce il suo posto.** Quando la risposta di Valkey
  andava persa mentre Latet apriva o rinnovava l'avvio di un agente, o l'istanza si fermava a metà,
  l'avvio occupava il suo posto per sempre: uno dei 64 della persona e uno dei 1.024 del server.
  Solo l'istanza che aveva iniziato il passaggio poteva liberarlo, e una che si era fermata non lo
  faceva mai. Ora qualsiasi istanza chiude un avvio così circa sei minuti dopo e ne libera il posto.
  Una risposta che arriva più tardi non cambia nulla: un avvio finito non torna mai attivo.
- **Su un server, un avvio finito viene dimenticato dopo un giorno, come su un computer.** Quando
  l'uscita di un agente non veniva mai confermata (il suo terminale era stato chiuso, per esempio),
  il suo avvio lasciava per sempre una voce sul server, una delle 4.096 che può contenere (256 per
  ogni persona, da questa versione). Ora qualsiasi istanza toglie la voce un giorno dopo la fine
  dell'avvio, o appena l'uscita è confermata. Il prossimo avvio dell'agente è un avvio nuovo, con una
  chiave nuova ([chiavi di avvio](../concepts/projects/#le-chiavi-di-avvio)).
- **Su un server, un agente che finisce da solo non lascia più una voce.** Il comando che ha avviato
  l'agente dice che è finito mentre il server sta ancora chiudendo il suo avvio, e il server
  rifiutava di prenderne atto, quindi ogni uscita normale lasciava lì una voce per sempre. Ora il
  server aspetta al massimo due secondi che l'avvio si chiuda, poi ne toglie la voce.
- **Su un server, una chiave di avvio che Latet non conosce viene rifiutata.** Una richiesta con una
  chiave di avvio che il server non conosceva (di un altro server, o di un avvio che aveva
  dimenticato) veniva decisa come dichiarata: se non indicava una cartella, partiva senza i termini
  del suo progetto, anche da un progetto in cui Latet è disattivato. Un server conserva gli avvii
  aperti nel suo database, quindi una chiave che non conosce non è di nessuno di loro. Ora la
  richiesta viene rifiutata, come quando l'avvio è appena finito, e all'agente viene detto che va
  chiuso e riavviato da un nuovo terminale. Una richiesta senza chiave di avvio, e Latet sul proprio
  computer, funzionano come prima ([chiavi di avvio](../concepts/projects/#le-chiavi-di-avvio)).
- **Un agente che non si può configurare non ferma più `latet global-install`.** Il comando finiva
  con un traceback, con le impostazioni già salvate, gli altri agenti non configurati e il daemon
  non avviato. Ora va avanti, completa gli altri passi, elenca alla fine ogni agente che non si è
  potuto configurare, con il motivo e il comando per riprovare, e termina con il codice di uscita 1.
  Dice anche che, finché non è applicato, un agente così può andare al suo provider senza Latet. Un
  `settings.json` di Claude Code che non è JSON valido viene indicato, e per quell'agente non cambia
  niente. `latet agents apply` va avanti allo stesso modo.
- **`latet global-install` non sposta più la porta per colpa di un daemon di root.** Quando un Latet
  avviato da un `sudo` precedente teneva la porta e per un momento non rispondeva, veniva preso per
  un altro programma, e i tuoi agenti passavano a un'altra porta. Ora il comando si ferma senza
  cambiare niente, e indica il comando che termina quel daemon.
- **Ciò che risponde sulla porta di Latet al suo posto non manda più in errore un comando.** Quando
  lì ascoltava un altro programma e inviava qualcosa che Latet non invia, alcuni comandi finivano
  con un traceback, o leggevano la sua risposta finché durava. Ora ogni risposta si legge fino a un
  limite, e una che non è di Latet vale come nessuna risposta.
- **Quando Latet si rifiuta di partire, dice perché.** `latet start`, `latet claude` e gli altri
  comandi che lo avviano dicevano solo che si era fermato durante l'avvio, e `latet doctor` diceva di
  eseguire `latet start`. Ora danno il motivo indicato da Latet stesso, per esempio una chiave radice
  che non si può leggere, e dicono che cosa fare, e `latet doctor` dice quando è successo.
- **`latet doctor` descrive ciò che Latet fa adesso.** Ciò che elencava sotto "Stops in 0.11" ha
  titoli propri: i progetti con Latet disattivato, le chiamate che Latet non supporta, gli agenti che
  non portano una chiave di avvio. Ora conta, per destinazione, le richieste della tua cronologia
  rifiutate per una chiamata che Latet non supporta: cercava percorsi che la cronologia non conserva,
  e quindi non ne trovava. Un'immagine che nessuno legge è segnalata una volta sola, sotto *Text in
  images*. Il daemon non cerca più queste cose al primo avvio.
- **Un servizio che esegue ancora `latet serve --passthrough` si avvia di nuovo.** Dalla 0.11
  terminava subito con un messaggio. Ora si avvia come senza l'opzione, con ogni richiesta
  mascherata, e dice che l'opzione non fa niente: toglila.
- **Su macOS, la cartella del token di amministrazione di un server, e di una chiave scritta con
  `--out`, è controllata come ogni altra cartella privata.** Una cartella tua deve essere chiusa
  agli altri utenti (`chmod 700`), e nessuna voce del suo elenco di accesso può far entrare un altro
  account. Una cartella di root che solo root può modificare resta accettata.
- **Un *Dimentica* prevale su ciò che il revisore locale sta leggendo.** Latet conserva ciò che il
  revisore locale ha risposto, per non leggere due volte lo stesso testo, e impara ciò che trova in
  background. Una risposta arrivata proprio mentre dimenticavi un valore che conteneva poteva
  riportare il valore nella cassaforte. Ora il valore ne resta fuori. Su un server, una risposta
  così può ancora essere conservata se in quel momento il suo testo viene letto altrove, e le
  risposte cifrate già conservate per una persona non vengono esaminate: ognuna viene eliminata
  quando il suo testo non viene inviato da 90 giorni. Il momento dell'ultimo uso di una risposta si
  scrive al massimo una volta al giorno, non più a ogni lettura.
- **Ogni richiesta che Latet rifiuta dopo averla letta è nella cronologia**, via HTTP e su un
  WebSocket. Alcuni rifiuti non vi lasciavano traccia: una richiesta verso un indirizzo a cui Latet
  non invia, una arrivata mentre le impostazioni non si potevano leggere, una di una conversazione
  che non si poteva leggere, e vari rifiuti su un WebSocket. Ora ognuna ha la sua riga, che dice
  perché è stata rifiutata e non contiene nulla del suo testo. L'indirizzo per cui una richiesta è
  stata rifiutata non vi compare mai. Una richiesta via HTTP la cui conversazione non si può leggere
  ora viene rifiutata con il motivo di Latet e l'errore 503, non più con un semplice errore 500.
- **Un *Dimentica* dice quando una copia della cassaforte può contenere ancora il valore.**
  `latet upgrade` conserva copie della cassaforte, e un *Dimentica* ripulisce anche quelle. Quando
  una copia era in uso, o non si poteva né ripulire né cancellare, lo diceva solo il log. Ora la
  pagina Cassaforte mostra un avviso, e la
  [pagina sulla sicurezza](../security/#come-latet-protegge-se-stesso) dice che cosa puoi fare.
- **Approva tutte quelle in attesa approva solo le richieste contate nella domanda.** Nel Revisore
  Live, una richiesta arrivata prima della tua conferma veniva approvata con le altre, anche con la
  domanda già aperta. Ora vengono approvate quelle in attesa quando premi il pulsante, tante quante
  ne dice la domanda. Una che arriva dopo resta in attesa della tua decisione. Un programma che
  chiama l'API della dashboard senza indicare le richieste approva tutte quelle in attesa, come
  prima.

## 0.19.7 (2026-12-29)

Latet 0.19.7 corregge una nuova applicazione che annullava Claude Code per un indirizzo rifiutato da
Latet, una modifica applicata anche se Latet non poteva registrarla come approvata, gli endpoint VPC
di altri servizi rifiutati come Bedrock, un Codex di cui non si legge la versione preso per uno
recente, e il daemon e un'istanza del server lenti a fermarsi con agenti collegati. Le note sugli
agenti, dove vanno le loro richieste e i controlli in Agenti protetti ora sono nella lingua della
dashboard.

- **Applicare di nuovo Latet a Claude Code non lo annulla più per un indirizzo rifiutato.** Se
  avevi cambiato a mano l'indirizzo nel `settings.json` di Claude Code dopo che Latet aveva scritto
  il suo, `latet agents apply claude` e `latet upgrade` controllavano l'indirizzo che Latet aveva
  sostituito, non il tuo. Con un indirizzo che Latet rifiuta (`http` semplice verso un server su
  internet), disinstallavano il plugin e poi dicevano che Claude Code era rimasto com'era, mentre
  le sue richieste andavano dritte a quell'indirizzo. Ora rifiutano prima di annullare qualsiasi
  cosa, e un tuo indirizzo che Latet accetta non viene più rifiutato a causa di quello che Latet
  aveva sostituito.
- **Una modifica che Latet non riesce a registrare come approvata non si applica più.** Quando
  `config.reviewed.json` non poteva essere scritto (bloccato da un altro programma, come un
  antivirus o OneDrive), Latet lo diceva solo nel suo log e valutava la modifica successiva
  rispetto alla registrazione precedente: annullare ciò che avevi appena approvato si applicava
  senza chiedere, e così anche un `config.yaml` riportato alla versione precedente mentre Latet era
  fermo. Ora Latet scrive prima la registrazione e riprova per circa due secondi; se il file resta
  bloccato, non si applica nulla, la dashboard e il comando dicono perché, e una modifica che
  approvi continua ad attenderti.
- **Solo un endpoint VPC di un servizio di Amazon Bedrock viene rifiutato come Bedrock.** Con il
  tuo login AWS, un `ANTHROPIC_BEDROCK_BASE_URL` su qualsiasi endpoint VPC (`….vpce.amazonaws.com`)
  veniva rifiutato come Amazon Bedrock attraverso un endpoint VPC, e Latet non avviava Claude Code,
  anche con un PrivateLink verso il gateway della tua azienda o con l'endpoint di un'API privata di
  API Gateway. Ora vengono rifiutati solo gli endpoint dei servizi di Bedrock (il runtime,
  `vpce-….bedrock-runtime.<region>.vpce.amazonaws.com`, e gli altri come `bedrock-agent-runtime`,
  compresi quelli di zona e FIPS); un endpoint di un altro servizio è una destinazione come
  qualsiasi indirizzo aziendale ([endpoint
  aziendali](../agents/company-endpoints/#dove-latet-non-può-mettersi-davanti)).
- **Un Codex di cui non si riesce a leggere la versione non viene più preso per uno recente.**
  Quando `codex --version` non funzionava o non rispondeva in tempo, Latet considerava Codex alla
  versione 0.115 o successiva. Con un Codex precedente, `latet codex` passava allora l'indirizzo
  solo in un'opzione che un Codex del genere ignora, così le sue richieste aggiravano Latet, e
  `latet agents apply codex` scriveva in `config.toml` un indirizzo che non legge mai. Ora
  `latet codex` gli passa anche l'indirizzo in `OPENAI_BASE_URL`, l'unico che legge un Codex
  precedente, e non lo avvia se ha un provider proprio; `latet agents apply codex` e
  `latet global-install` lo lasciano com'è e, come `latet doctor`, dicono di controllare che
  `codex --version` funzioni ([Codex](../agents/codex/)).
- **Il daemon si ferma subito anche con un agente o una dashboard collegati.** Con un agente
  avviato tramite Latet (come `latet claude`) in esecuzione, una dashboard aperta o Claude Code in
  attesa della tua decisione nel Revisore Live, fermare il daemon (con `latet stop`, per esempio)
  aspettava tre secondi queste connessioni, che restano aperte finché durano, poi le interrompeva e
  scriveva nel suo log due errori, uno con un traceback ("Exception in ASGI application"). Ora si
  chiudono appena il daemon non accetta più nuove connessioni, e l'attesa della tua decisione
  riceve come risposta che è ancora in sospeso: il daemon si ferma subito e non registra errori, e
  agenti e dashboard si ricollegano al daemon che parte dopo, come prima. Una risposta di un
  modello ancora in corso ha tre secondi per finire, come prima, e una che dura di più viene ancora
  interrotta con quei due errori.
- **Un'istanza di un server Latet si ferma subito anche con agenti o dashboard collegati.** Fermare
  un'istanza (per sostituirla in un aggiornamento, per esempio) aspettava i suoi 30 secondi gli
  stream delle dashboard e le connessioni che gli agenti avviati tramite Latet tengono aperte, poi
  le interrompeva, con errori e traceback nel suo log. Per un agente interrotto così la chiave di
  avvio finiva su ogni istanza, quindi ogni sua richiesta veniva rifiutata finché non veniva
  riavviato, e `latet claude` perdeva la sessione AWS che aveva consegnato. Queste connessioni, e
  l'attesa della tua decisione da parte di Claude Code nel Revisore Live, ora si chiudono appena
  l'istanza non accetta più nuove connessioni, e i loro client si ricollegano attraverso il
  bilanciatore a un'altra istanza, che riprende la chiave di avvio dell'agente e la sua sessione
  AWS, tenuta di nuovo lì da `latet claude` perché finisca comunque con lui. Un testo che approvi
  proprio mentre l'istanza si ferma ora arriva a Claude Code attraverso l'istanza successiva; prima
  poteva andare perso, e Claude Code lo tratteneva. Una risposta di un modello ancora in corso ha 30
  secondi per finire, come prima ([Gestione del
  server](../concepts/server-operations/#aggiornare-e-aggiungere-istanze)).
- **Le note sugli agenti, dove vanno le loro richieste e i controlli in Agenti protetti sono nella
  lingua della dashboard.** Le note accanto a ogni agente (un Codex precedente, Codex Desktop o
  OpenCode Desktop trovati, un indirizzo su questo computer su cui Latet non interviene, e le
  altre), dove vanno le richieste di ogni agente o perché Latet non può mettersi davanti, e i
  controlli sopra la tabella erano in inglese, qualunque lingua fosse impostata nella dashboard. Ora
  sono nella sua lingua, con i comandi che citano invariati e che si possono ancora copiare,
  ciascuno una volta sola; ora si possono copiare anche il comando che aggiorna un Codex precedente
  e quello che aggiunge un indirizzo su questo computer come destinazione. `latet doctor` e
  `latet agents status` li dicono in inglese, come prima.

## 0.19.6 (2026-12-27)

Latet 0.19.6 corregge un'importazione rifiutata per intero: una regola di campo che ridurrebbe la
protezione ora viene esclusa insieme a ciò che la ridurrebbe, e il resto dell'importazione viene
aggiunto.

- **Un'importazione non viene più rifiutata per intero a causa di una sola regola di campo.**
  Un'importazione esclude ciò che ridurrebbe la protezione e aggiunge il resto. Una regola di campo
  che poteva prendere un campo a una regola segreta o `EMAIL`, e quindi ridurre la protezione,
  veniva valutata solo insieme al resto dell'importazione: l'intera importazione veniva rifiutata, e
  con essa le regole che aggiungono soltanto protezione. Nella dashboard, che valuta un'importazione
  nei repository con un `latet.yaml` proprio che Latet ha visto, era una regola di campo che lì
  poteva prendere un campo alla regola segreta o `EMAIL` del file (un `contact` di un altro tipo
  accanto al `contact` di tipo `EMAIL` del file); con `latet rules import --project`, una che poteva
  prendere un campo a una delle tue regole globali (`x.contact` accanto al tuo `contact` di tipo
  `EMAIL`). Ora una regola così viene esclusa insieme a ciò che ridurrebbe la protezione, `--all` o
  *Applica anche queste* applica anche quella, e il resto viene aggiunto. Un'importazione le cui
  aggiunte riducono la protezione solo insieme, o con troppe aggiunte per trovare quelle che la
  riducono da sole, viene ancora rifiutata ([esportazione e
  importazione](../concepts/export-import/)).

## 0.19.5 (2026-12-25)

Latet 0.19.5 porta due correzioni sui domini degli indirizzi. Dove una regola più severa prende un
campo di tipo `EMAIL`, il dominio dell'indirizzo non esce più in chiaro altrove nel testo, e ogni
indirizzo di un elenco in un campo così porta ora con sé il suo dominio. Lo portano con sé anche più
forme di un indirizzo: nella query di un link, con la parte locale tra virgolette, in una scrittura
con segni diacritici combinanti e in un JSON scritto dentro un testo più lungo.

- **Il dominio di un indirizzo non esce più in chiaro dove una regola più severa prende un campo di
  tipo `EMAIL`, né da un elenco di indirizzi.** Un campo di tipo `EMAIL` porta con sé il dominio del
  suo indirizzo: il dominio viene mascherato ovunque compaia altrove. In un progetto, tra la tua
  prima regola per un campo e la prima del `latet.yaml` del repository si applica la più severa;
  dove una delle due dava al campo il tipo `EMAIL` e l'altra, più severa (oscurata, o un segreto),
  si applicava al suo posto, l'indirizzo veniva mascherato come dice quella regola, e il suo dominio
  usciva in chiaro altrove nel testo, per esempio in una nota accanto. Con Latet Enterprise
  succedeva lo stesso con una regola più severa di un `latet.yaml` su un campo dell'azienda di tipo
  `EMAIL`. E di un elenco di indirizzi in un campo di tipo `EMAIL`, separati da virgole, da `/` o da
  righe, veniva mascherato solo il dominio dell'ultimo; con `EMAIL` tolto da `pii`, nemmeno quello
  di un indirizzo dopo un nome (`Ops desk <ops@acme.example>`). Ora viene mascherato anche il
  dominio di ogni indirizzo di un campo di tipo `EMAIL`, nello stesso testo e in quelli successivi,
  qualunque altra cosa contenga il valore. Dove una regola più severa prende un campo così, la tua o
  quella del `latet.yaml`, gli indirizzi che vi trova portano comunque con sé i loro domini,
  qualunque nome abbiano le due regole (`contact`, `user.contact`, `cont*`, `*email*`), e quella
  regola mantiene il suo tipo; lo stesso vale per quelli di un campo dell'azienda di tipo `EMAIL`
  (Latet Enterprise), qualunque regola lo prenda. Una regola con un asterisco o con un nome più
  generico (`contact` al posto di `user.contact`) può riguardare anche altri campi, a cui nessuna
  regola dà il tipo `EMAIL`: lì un indirizzo che trova porta con sé il suo dominio dove l'ultima
  etichetta è una che un registro assegna o che un'azienda dà ai propri host (`.corp`, oppure
  `.mycorp` dove l'indirizzo è l'intero valore) ([Regole di
  campo](../concepts/production-data/#regole-di-campo)).
- **Più forme di un indirizzo portano con sé il suo dominio.** Ogni indirizzo di un campo di tipo
  `EMAIL` porta con sé il suo dominio, che a dargli il tipo sia una tua regola, quella del
  `latet.yaml` o quella della tua azienda (Latet Enterprise, [regole
  bloccate](../enterprise/locked-rules/)), e qualunque regola prenda il campo. Ora lo fanno anche
  nella query di un link (`?to=ops@acme.example`), con una parte locale tra virgolette, in un
  dominio in una scrittura con segni diacritici combinanti (devanagari, thai) e in un JSON scritto
  dentro un testo più lungo con i suoi escape così come sono (`\n`). Negli altri campi che una
  regola con un asterisco o con un nome più generico può riguardare, un indirizzo porta con sé il
  suo dominio anche dove l'indirizzo è l'intero valore e l'ultima etichetta del dominio è una che
  un'azienda ha dato ai propri host (`acme.mycorp`). Se nessuna regola dà al campo il tipo `EMAIL`,
  una versione (`node@20.11.1`), un ramo (`origin@main`) o un file come `logo@retina.svg` o
  `getty@tty1.service` continuano a non portare nulla.

## 0.19.4 (2026-12-24)

Latet 0.19.4 porta due correzioni. Un nuovo valore fittizio di un importo con decimali non finisce
mai con soli zeri dopo il punto, così un modello non può più scriverlo come un numero intero che dà
allo strumento il valore. Con Latet Enterprise, un indirizzo che una tua regola di campo trova in un
campo dell'azienda di tipo `EMAIL` porta con sé il suo dominio, mascherato ovunque compaia altrove.

- **Un nuovo valore fittizio di un importo non finisce più con soli zeri dopo il punto.** Latet dà a
  un numero con decimali un valore fittizio con altrettanti decimali, estratti a caso, così circa 1
  importo su 100 riceveva un valore fittizio come `7613.00` per `4500.00`, o `8,866.00` per
  `1,382.00`, e 1 su 10 di quelli con un solo decimale (`7695.0` per `4500.0`). Un modello che
  scriveva un valore fittizio così in una chiamata a uno strumento senza i suoi zeri (`7613`) dava
  allo strumento `4500`, un numero intero di 4 cifre che viene mascherato solo nella conversazione a
  cui è stato mostrato, e un importo con decimali propri, come `4500.05`, lasciava allo strumento il
  valore fittizio. Ora un nuovo valore fittizio ha sempre un decimale diverso da 0; un valore
  fittizio che Latet ha già dato a un valore resta com'è ([numeri in una chiamata a uno
  strumento](../concepts/restoring-answers/#numeri-in-una-chiamata-a-uno-strumento)).
- **Una tua regola di campo non lascia più in chiaro il dominio di un indirizzo dell'azienda, con
  Latet Enterprise.** Con le [regole bloccate](../enterprise/locked-rules/) dell'azienda, un campo
  che l'azienda imposta di tipo `EMAIL` porta con sé il dominio del suo indirizzo: il dominio viene
  mascherato ovunque compaia altrove. Se una tua regola di campo aveva il nome di quel campo, come
  `contact` di tipo `MYTYPE`, o poteva nominarlo per prima, come `cont*`, l'indirizzo veniva
  mascherato con il tuo tipo e il suo dominio usciva in chiaro altrove nel testo, per esempio in una
  nota accanto. Ora un indirizzo che la tua regola trova lì porta con sé anche il suo dominio, in
  questo testo e nei successivi, in entrambe le modalità di eccezione; la tua regola mantiene il suo
  tipo, e i suoi valori vengono mascherati come dicono le tue impostazioni.

## 0.19.3 (2026-12-24)

Latet 0.19.3 porta due correzioni. Con Latet Enterprise, una tua regola di campo con il nome di un
campo dell'azienda non lascia più in chiaro i valori del campo con un tipo suo che i tuoi criteri
lasciano passare. Una richiesta che nomina soltanto la sua cartella non prende più le tue
impostazioni per quella cartella che annullano ciò che aggiunge il `latet.yaml` del repository.

- **Una tua regola di campo con il nome di un campo dell'azienda non lo lascia più in chiaro per il
  suo tipo, con Latet Enterprise.** Con le [regole bloccate](../enterprise/locked-rules/)
  dell'azienda ed `exceptions: personal`, il valore predefinito, una tua regola di campo con il nome
  di una dell'azienda viene unita a quella, e il campo viene mascherato. Se la tua regola dava al
  campo un tipo suo, come `ledger_code` di tipo `MYTYPE`, e i tuoi criteri, quelli di un progetto o
  un tuo riconoscitore lasciavano passare `MYTYPE`, i valori del campo uscivano in chiaro, anche
  quelli di un campo che l'azienda tiene segreto. Ora il tuo tipo viene mascherato in modo rigoroso
  almeno quanto il campo dell'azienda, come già succedeva per una tua regola che può nominare il
  campo per prima, come `customer.*`: nemmeno un tuo termine o riconoscitore di quel tipo lascia più
  in chiaro ciò che trova. Con `exceptions: company` non cambia niente: il campo era già mascherato.
- **Una cartella che solo la richiesta nomina non prende più le tue impostazioni che annullano il
  `latet.yaml` del suo repository.** Una richiesta che nomina soltanto la sua cartella, con l'header
  `x-latet-project` o con la cartella di lavoro che Codex, OpenCode e Gemini CLI scrivono nelle loro
  richieste, riceve le regole del [progetto](../concepts/projects/) che aggiungono protezione, mai i
  suoi allentamenti. Le tue impostazioni per una cartella che annullavano ciò che il suo
  `latet.yaml` aggiunge, come `profile: balanced` dove il file imposta `profile: max`, non
  abbassavano niente rispetto alle tue regole globali, e non venivano considerate un allentamento:
  una richiesta così le riceveva, e un indirizzo IP privato che il profilo del file maschera usciva
  in chiaro. Ora vengono valutate rispetto alle tue regole globali insieme a quelle del file, e una
  richiesta così riceve le regole del file. Non è uscito in chiaro niente che le tue sole regole
  globali mascherino, e un agente legato alla cartella, dal plugin o avviato da Latet in quella
  cartella, riceve ancora le tue impostazioni per intero.

## 0.19.2 (2026-12-22)

Latet 0.19.2 porta le correzioni messe da parte mentre si preparavano la 0.19.0 e la 0.19.1. Con la
modalità dati rigorosa, un numero con migliaia di decimali in ciò che un agente legge non blocca più
Latet per secondi. Una modifica delle tue regole di campo o dei tuoi criteri che riduceva la
protezione data dal `latet.yaml` di un repository, spostando le tue regole in un repository che
imposta `redact` per il loro tipo o mettendo fuori uso una regola del file per segreti o indirizzi,
si applicava senza chiedere: ora attende la tua approvazione. Una modifica delle tue regole di campo
fatta con un comando, come la fa un agente, ora viene valutata in ogni repository che Latet ricorda,
non solo in quelli che una conversazione ha raggiunto dall'avvio del daemon. Aggiungere regole di
campo sopra una lista lunga, o ordinarla, non attende più l'approvazione quando non maschera meno
nessun campo, mentre una modifica che sposta molte regole oltre molte altre la attende ancora senza
essere confrontata. Su un server ogni marcatura di un valore restituito ora viene scritta una volta
sola, non più due; le tabelle restano uguali, e le istanze si sostituiscono una alla volta
([Gestione del server](../concepts/server-operations/#aggiornare-e-aggiungere-istanze)).

- **Un numero con migliaia di decimali non blocca più Latet.** Con la modalità dati rigorosa, un
  numero con migliaia di decimali in ciò che un agente legge, come una pagina, un file o la risposta
  di uno strumento, bloccava Latet per secondi e occupava centinaia di MB mentre si preparava a
  controllare i valori fittizi rimasti nelle risposte della conversazione. Un numero di 16.000
  decimali richiedeva 7,1 s e 500 MB, e ora richiede circa 20 ms e meno di 1 MB. Con un numero di
  3.000 decimali nella conversazione, una parte di una risposta piena di numeri richiedeva fino a 25
  volte il tempo per essere controllata, e ora richiede circa quanto senza quel numero; un ripristino
  controllato dell'API per le applicazioni con quel numero nello `shown` del ripristino richiedeva
  230 ms, e ora circa 8 ms. Le risposte vengono controllate come prima, e vengono segnalati gli
  stessi punti. Nessun valore è uscito in chiaro per questo: cambiano solo il tempo e la memoria.
- **Una modifica che sposta le tue regole di campo in un repository che imposta `redact` per il loro
  tipo attende l'approvazione.** In un repository il cui `latet.yaml` imposta un tipo su `redact` e
  ha una regola di campo propria, un campo segue la più severa tra la tua regola e quella del file,
  la tua quando sono ugualmente severe. Una modifica che spostava una tua regola di quel tipo sotto
  un'altra tua regola con un criterio meno severo, come `*` sopra la tua regola `iban` di tipo
  `IBAN` dove il file imposta `IBAN` su `redact` e ha una propria regola `iban`, trasformava
  `[REDACTED:IBAN]` in un valore fittizio in quel repository, e si applicava senza chiedere: le tue
  regole venivano confrontate come un'unica lista con quelle del file, la cui regola con lo stesso
  nome nascondeva la tua. Ora le tue regole vengono confrontate separatamente da quelle del file, e
  una modifica così attende la tua approvazione, con il motivo `field rules: changed or removed`
  per quel progetto. Nessun valore è uscito in chiaro: il valore restava mascherato, come valore
  fittizio invece di `[REDACTED:IBAN]`. Dove una regola del file mantiene il campo ugualmente
  severo, la modifica attende comunque l'approvazione, anche se lì non riduce nulla. Anche le
  regole proprie del file vengono confrontate separatamente dalle tue: dove le tue impostazioni per
  quel progetto impostano `IBAN` su `allow`, il che mette da parte la regola `iban` di tipo `IBAN`
  del file così che si applichi la sua regola `*` che rende segreti i valori, una modifica che non
  impostava più `IBAN` su `allow` rendeva il valore un semplice valore fittizio invece di un
  segreto, e si applicava senza chiedere dove avevi una tua regola `*`. Ora attende anch'essa
  l'approvazione.
- **Aggiungere regole di campo sopra una lista lunga, o ordinarla, non attende più l'approvazione
  quando non maschera meno nessun campo.** Dalla 0.19.0 una modifica che mette le regole di campo in
  un altro ordine viene confrontata coppia per coppia: ogni regola messa sopra un'altra che può
  nominare lo stesso campo. Fino alla 0.19.1 contava come coppia ogni regola messa sopra un'altra,
  che le due potessero nominare lo stesso campo o no, e oltre 20.000 coppie la modifica attendeva la
  tua approvazione senza essere confrontata: aggiungere 41 regole sopra una lista di 500, o 11 sopra
  una lista di 2.000, ordinare 500 regole per nome, o capovolgere una lista di più di 200 regole che
  mascherano, attendeva l'approvazione con il motivo `field rules: changed or removed` anche se non
  mascherava meno nessun campo. Ora contano solo le regole che possono nominare lo stesso campo, e
  una modifica così si applica subito, anche una lista capovolta fino a circa 450 regole. Una regola
  aggiunta sopra di esse che maschera meno un campo, come `*` con `mask: false`, attende ancora
  l'approvazione. Una modifica che sposta molte regole oltre molte altre, come una lista di 2.000
  regole che mascherano, ordinata per nome, o di circa 450 o più capovolta, attende ancora
  l'approvazione senza essere confrontata. Una lista capovolta di regole che lasciano i valori in
  chiaro (`mask: false`) si applica come prima fino a circa 6.300 regole; una più lunga ora attende
  subito l'approvazione, mentre prima si applicava dopo fino a più di un secondo di confronto (1,2 s
  per 60.000 regole, ora circa 25 ms).
- **Un server scrive una volta sola la marcatura di ogni valore restituito.** Su un server, scrivere
  in PostgreSQL le marcature dei 200 nuovi valori restituiti in una risposta richiede circa 25 ms,
  circa 6 ms in meno di prima sullo stesso computer (31 ms): ogni marcatura veniva scritta e poi
  riscritta con il numero con cui le altre istanze la leggono, e ora viene scritta una volta sola,
  con quel numero. Le altre istanze leggono le marcature come prima.
- **Una modifica delle tue regole di campo o dei tuoi criteri che mette fuori uso una regola di un
  repository per segreti o indirizzi attende l'approvazione.** In un repository il cui `latet.yaml`
  ha regole di campo proprie, un campo segue la più severa tra la tua regola e quella del file, la
  tua quando sono ugualmente severe. Una tua regola ugualmente severa o più severa prendeva il campo
  alla regola del file, e la modifica si applicava senza chiedere, anche dove la regola del file
  rende segreti i valori e la tua no, o è di tipo `EMAIL` e la tua di un altro tipo. Dove il file dà
  a `customer.*` il tipo `EMAIL` e tu aggiungi `*notes` di tipo `CUSTOMER`, entrambi mascherati, il
  campo `customer.notes` seguiva la tua regola: il suo valore restava mascherato, come valore
  fittizio di un altro tipo, ma il dominio di un indirizzo al suo interno, che una regola di tipo
  `EMAIL` maschera anche ovunque compaia altrove, restava in chiaro nel resto del testo con il
  profilo `secrets`, che non trova indirizzi da sé. Lo stesso valeva per una tua regola che lasciava
  `*.email` in chiaro resa segreta, che poi superava la regola `email` di tipo `EMAIL` del file, e
  per un tuo criterio reso più severo così che una regola del file superava una tua regola che rende
  segreti i valori. Una modifica così ora attende la tua approvazione, con il motivo
  `field rules: changed or removed` per quel progetto. Dove Latet non può sapere se le due regole si
  applicano a uno stesso campo, come con due nomi con un asterisco, la modifica attende comunque
  l'approvazione, come una che sposta moltissime tue regole oltre tali regole del file.
- **Una modifica delle tue regole di campo fatta con un comando viene valutata in ogni repository
  che Latet ricorda.** Una modifica delle sole tue regole di campo, fatta con `latet config` o
  `latet reload`, i comandi che usa un agente, veniva valutata solo nei repository che una
  conversazione aveva raggiunto dall'avvio del daemon, non negli altri repository con un
  `latet.yaml` proprio che Latet ricorda. Dove riduceva la protezione solo in uno di questi, si
  applicava senza chiedere, e quel repository la seguiva appena una conversazione lo raggiungeva.
  Così andava per una modifica che sposta le tue regole di campo in un repository che imposta
  `redact` per il loro tipo, o che mette fuori uso una regola di un repository per segreti o
  indirizzi (entrambe sopra), e, dalla 0.19.0, per una tua regola lasciata senza tipo, come `acct`
  di tipo `IBAN` in un repository il cui `latet.yaml` imposta `IBAN` su `redact`, dove il valore
  diventava un valore fittizio invece di `[REDACTED:IBAN]`. Ora una modifica così viene valutata in
  ogni repository che Latet ricorda, e attende la tua approvazione come quando la salvi nella
  dashboard; un avvio che la trova in `config.yaml` la valuta anche lì. Finché uno di quei
  repository non può essere letto, `latet reload` non cambia nulla e lo segnala, come per una
  modifica dei tuoi criteri.
- **Aggiornamento.** Su un server le tabelle restano uguali: sostituisci le istanze una alla volta.
  Finché un'istanza della 0.19.0 o della 0.19.1 è ancora attiva accanto a una di questa versione, le
  due possono marcare lo stesso valore restituito nello stesso momento, e PostgreSQL interrompe
  allora una delle due scritture dopo circa un secondo (il suo `deadlock_timeout`). Dove interrompe
  quella di questa versione, la marcatura viene ritentata una volta e la risposta torna con circa un
  secondo di ritardo; dove interrompe quella dell'istanza più vecchia, quell'istanza rifiuta la sua
  risposta (503). Quando tutte le istanze usano questa versione, questo non accade più.

## 0.19.1 (2026-12-21)

Latet 0.19.1 rende più veloce la lettura aggiunta dalla 0.19.0, con cui Latet cerca in ogni
richiesta i valori che ha restituito. Escono gli stessi byte della 0.19.0: ogni richiesta viene
mascherata, e ogni risposta ripristinata, esattamente come prima. Le tabelle di un server restano
uguali ([Gestione del server](../concepts/server-operations/#aggiornare-e-aggiungere-istanze)).

- **Cosa è più veloce.** Misurato su un solo computer rispetto alla 0.19.0, accanto a 100.000 valori
  restituiti, come mediana di tre esecuzioni. Con la modalità dati rigorosa attiva, l'ultimo passo
  del mascheramento legge il risultato di uno strumento di 1,1 MB con 24.000 numeri in 37,5 ms, dove
  la 0.19.0 impiegava 45,8; una cronologia di 1.400 chiamate richiede dal 6 al 9% di tempo in meno
  per essere mascherata la prima volta (10,0 s contro 11,0), e dal 9 al 13% in meno quando viene
  inviata di nuovo con due turni in più (1,37 s contro 1,57). Marcare i 200 valori di una risposta
  su un computer, in una cassaforte che ne ha già marcati 100.000, richiede 5,4 ms, dove ne
  richiedeva 6,6. Con la modalità dati rigorosa spenta, il risultato di 1,1 MB (inviato una volta o
  di nuovo, in una conversazione a cui non è stato mostrato alcun valore che la modalità dati
  rigorosa maschera) e una risposta in streaming richiedono circa il 2% di tempo in meno che con la
  0.19.0, e la cronologia inviata di nuovo più o meno lo stesso tempo.
- **Cosa è più lento rispetto alla 0.19.0.** Su un server, scrivere in PostgreSQL le marcature dei
  200 valori di una risposta richiede circa 33 ms, dove la 0.19.0 ne richiedeva 30 sullo stesso
  computer: il codice di Latet per quella scrittura è lo stesso della 0.19.0, non se ne è trovata la
  causa, e resta sotto i 50 ms che Latet le concede. Su un server, una volta che a una conversazione
  è stato mostrato un valore che la modalità dati rigorosa maschera, Latet ora riscrive in Valkey
  questa informazione a ogni testo che mostra alla conversazione voci nuove per lei, così che ogni
  istanza lo sappia ancora se nel frattempo Valkey ha perso la conversazione. Per una conversazione
  che tiene 8.000 voci in Valkey, il massimo che Valkey conserva di una conversazione, questo costa
  circa 0,7 ms in più per ciascuno di quei testi rispetto alla 0.19.0. Infine due misure risultano
  dall'1 al 4% più lente che con la 0.19.0, entro il rumore di questo computer: con la modalità dati
  rigorosa spenta, una cronologia di 1.400 chiamate mascherata la prima volta, e un risultato di
  1,1 MB inviato di nuovo dopo che alla conversazione è stato mostrato un valore che la modalità
  dati rigorosa maschera.
- **Cosa resta più lento rispetto alla 0.18.2,** che non cerca i valori restituiti. Con la modalità
  dati rigorosa spenta, in una conversazione a cui non è stato mostrato alcun valore che la modalità
  dati rigorosa maschera, una richiesta impiega da 1,05 a 1,20 volte il tempo della 0.18.2, dove
  Latet punta a 1,05 al massimo: la cronologia di 1.400 chiamate 1,06 volte la prima volta e 1,14
  volte quando viene inviata di nuovo, il risultato di 1,1 MB poco più di 1,05 volte, e 1,20 volte
  quando viene inviato di nuovo. Una risposta in streaming attraverso il gateway impiega 1,10 volte
  il tempo, dove Latet punta a 1,05. Con la modalità dati rigorosa attiva, la cronologia impiega
  1,125 volte il tempo la prima volta, dove Latet punta a 1,1. In Claude Code, il plugin ripristina
  una risposta nel tempo che impiegava con la 0.18.2.
- **Più memoria su un computer.** Il database SQLite della cassaforte ora tiene in memoria fino a
  32 MiB delle sue pagine, dove teneva i circa 2 MB predefiniti di SQLite, così che marcare i valori
  di una risposta trovi in memoria le pagine che scrive. Un daemon tiene una sola connessione alla
  sua cassaforte, quindi può occupare fino a 32 MiB di memoria in più. Un daemon tiene inoltre un
  registro di 60.000 testi al massimo in cui l'ultimo passo del mascheramento non ha scritto alcun
  valore fittizio, con i valori marcati che vi ha trovato, così che un testo del genere non debba
  essere riletto per intero una volta che alla sua conversazione sono stati mostrati altri valori:
  secondo la stima di Latet stesso, questo registro occupa fino a circa 46 MB, più 120 byte per ogni
  valore marcato trovato. Le casseforti di un server sono in PostgreSQL e non cambiano. Le letture
  di 100.000 valori marcati occupano sempre circa 18 MB.
- **Ciò che Latet legge in anticipo occupa al massimo 64 MiB.** Su un computer, mentre il modello
  risponde, Latet legge i testi che la richiesta successiva della conversazione invierà di nuovo.
  Quelli in attesa di essere letti così ora occupano al massimo 64 MiB di memoria: oltre, i più
  vecchi vengono letti quando arrivano le loro richieste. Un testo di più di 1 MiB viene sempre
  letto quando arriva la sua richiesta, perché, letto in anticipo, farebbe aspettare il
  mascheramento delle altre richieste. In entrambi i casi la richiesta esce con gli stessi byte.
- **Un testo scritto apposta per molti valori marcati non blocca più il mascheramento per secondi.**
  Dove una cassaforte ha marcato molti valori del tipo [il
  resto](../concepts/production-data/#quando-un-valore-viene-restituito) (parole, date, codici
  brevi) che iniziano con la stessa parola, un testo di 2 MB scritto apposta per quei valori teneva
  occupato il mascheramento di Latet da 2,6 a 23 s con la 0.19.0, e le altre richieste aspettavano
  in coda. Ora un testo così richiede meno di un secondo.

## 0.19.0 (2026-12-19)

Latet 0.19.0 dà a uno strumento il numero reale dove il modello ha scritto un valore fittizio come
numero in una chiamata, e impedisce che un valore restituito esca in chiaro quando torna in un altro
testo. Su un server le tabelle cambiano: leggi **Aggiornamento** in fondo a questo elenco prima di
aggiornarne uno.

- **Un valore restituito resta mascherato dove torna.** La modalità dati rigorosa maschera un valore
  nella sua tabella, nel suo documento JSON o nelle sue coppie `key=value`, e Latet rimette a posto
  il valore reale quando il modello ne scrive il valore fittizio in una risposta o in una chiamata a
  uno strumento. Fino alla 0.18.2 Latet riconosceva un valore così solo nel testo esatto che aveva
  ripristinato: usciva in chiaro con una richiesta successiva ogni volta che tornava in un altro
  modo, come nella risposta del modello con una riga aggiunta dall'agente, in un argomento con uno
  spazio in più, nella stessa cronologia dopo un riavvio del daemon, in una risposta interrotta e
  poi ripresa, nel riassunto di una compattazione, nel prompt di un subagente, in un prompt di
  sistema o in un file di memoria, in un file che l'agente ha scritto e riletto, o in uno strumento
  che lo ripete nella prosa; su un server, anche in una risposta non rimandata entro l'ora. Ora
  Latet marca ogni valore che restituisce, prima che la risposta che lo contiene arrivi all'agente,
  e cerca i valori marcati come ultimo passo del mascheramento di ogni richiesta, in un progetto che
  usa la modalità dati rigorosa, regole di campo, o file e indirizzi web che contano come dati, e in
  una conversazione a cui è stato mostrato uno dei loro valori: un codice o una frase
  (`AFT-8659-3438`, `HIV positive, refused the treatment`) ovunque torni, anche in file e risultati
  web; un importo dove lo scrive il modello, e dove lo ripete uno strumento in una conversazione a
  cui è stato mostrato; un numero intero di 4 cifre, una parola o una data dove li scrive il modello
  in una conversazione così. Lo stesso vale per i valori di una regola di campo che maschera, e di
  file e indirizzi web che contano come dati. I numeri di telefono e di carta rimessi a posto come
  sole cifre vengono cercati in ogni progetto. Ciò che esce ancora in chiaro: ogni altro valore
  restituito, in un progetto senza modalità dati rigorosa, regole di campo, o file e indirizzi web
  che contano come dati, in una conversazione a cui non è stato mostrato nessuno dei loro valori; un
  importo che scrivi tu, e lo stesso importo dopo di esso; un importo o un numero intero in un file
  letto in un'altra conversazione; una parola o una data che uno strumento ripete; un valore che uno
  strumento ha cambiato, come un totale; e gli altri casi elencati in [cosa resta in
  chiaro](../concepts/production-data/#cosa-resta-in-chiaro). Vedi [Quando un valore viene
  restituito](../concepts/production-data/#quando-un-valore-viene-restituito).
- **Il numero reale in una chiamata a uno strumento.** Un valore fittizio che il modello scrive come
  numero JSON in una chiamata torna come il valore, così lo strumento riceve `4500.0` dove il
  modello ha scritto `2145.1`. Dalla 0.18.0 un numero così restava il valore fittizio e veniva
  segnalato. Torna quando è scritto in modo semplice con il segno del valore fittizio, ha almeno 4
  cifre, mantiene il suo valore in un programma che legge i numeri come double, e non richiede più
  decimali di quelli scritti dal modello; ogni altro resta il valore fittizio e viene segnalato,
  come un numero troncato (`2145`), uno di 3 cifre, o un numero di carta di 19 cifre. Su ogni
  protocollo, in streaming o intero, attraverso il gateway, e in Claude Code con il plugin; non dove
  all'API di Gemini si chiedono gli argomenti in streaming a pezzi, né per gli agenti serviti dal
  token di una chiave API; lì un numero di telefono o di carta che uno strumento ripete come sole
  cifre resta come l'ha scritto lo strumento. Un importo della modalità dati rigorosa scritto con
  altri separatori nella stringa di una chiamata ora torna a qualsiasi turno della conversazione,
  non solo al turno che l'ha mostrato. Vedi [Numeri in una chiamata a uno
  strumento](../concepts/restoring-answers/#numeri-in-una-chiamata-a-uno-strumento).
- **Claude Code: anche il plugin rimette a posto i numeri.** Si è visto che Claude Code 2.1.350
  conserva una chiamata come l'ha scritta il modello e rimanda quella, mai il numero che ha ricevuto lo
  strumento: dal vivo, con `--resume` e `--continue`, nella richiesta di una compattazione, in un
  subagente e nella trascrizione. Quindi l'hook del plugin scrive nell'input dello strumento i numeri
  che il daemon rimette a posto, e controlla a ogni turno che ogni copia di una chiamata così contenga
  ancora il numero del modello: una che ne contiene un altro ferma la richiesta, con un messaggio che
  dice di iniziare una nuova conversazione con `/clear`, e l'hook non rimette a posto più nessun
  numero per il resto di quella sessione. Latet controlla così ogni giorno l'ultima versione di Claude
  Code. Il plugin rimette a posto i numeri solo con un daemon 0.19.0 o successivo, e una sessione di
  Claude Code rimasta aperta durante l'aggiornamento mantiene il plugin con cui è partita: riavviala.
  Una chiamata il cui input contiene, come numero JSON, 16 cifre che si leggono come un numero di
  carta ora ferma la richiesta, anche nella scheda Code di Claude Desktop; in una stringa, cifre così
  passano come prima. Ciò che l'hook non vede, e ciò che il controllo quotidiano non esegue, è
  elencato sotto [In Claude
  Code](../concepts/restoring-answers/#numeri-in-una-chiamata-a-uno-strumento).
- **Una richiesta fermata dal plugin dice perché nella conversazione.** Quando il plugin di Claude
  Code ferma una richiesta (un percorso che aggira Latet, una copia di una chiamata a uno strumento
  che contiene un altro numero, un valore in chiaro, una conversazione di prima di Latet, un server
  Latet che ha fallito o rifiutato, un daemon che non ha risposto), il suo messaggio ora è anche il
  testo del turno: `claude -p` lo stampa, e `--output-format json` lo mette in `result`, dove prima
  un'esecuzione così non stampava nulla. L'esecuzione termina comunque con `0`, quindi uno script
  riconosce una richiesta fermata dal suo messaggio. La conversazione conserva il messaggio come
  risposta del turno, e una richiesta successiva lo invia con la cronologia: non nomina nessun
  valore.
- **Un testo già inviato conta come inviato solo al suo provider.** Un tuo testo o quello di uno
  strumento che una conversazione ha già inviato esce come era uscito, così che la cache del provider
  regga. Ciò che Latet ne teneva non nominava nessun provider: una sessione spostata da un modello
  locale a uno nel cloud mandava al provider cloud, in chiaro, un valore che Latet aveva imparato nel
  frattempo, di qualsiasi tipo non segreto. Ora il registro nomina il provider: attraverso il gateway
  un testo così viene mascherato da capo per un altro provider, e in Claude Code una conversazione
  ripresa con un altro URL di base si ferma fino a `/clear`, come dicono i suoi messaggi. Amazon
  Bedrock e Google Vertex contano ciascuno come un solo provider, qualunque siano la regione,
  l'account o il progetto.
- **Il nuovo valore fittizio di un numero non sembra mai uno che si scrive da sé.** Un numero della
  modalità dati rigorosa o di una regola di campo riceve un valore fittizio che, letto come numero,
  non è mai un multiplo di 100, una potenza di 2, un anno dal 1900 al 2100 o una porta nota (`2000`,
  `8080.0`): un `"limit": 2000` o un `"port": 8080` scritti dal modello non vengono quindi mai presi
  per un valore fittizio e sostituiti con un valore. Dei 9.000 numeri interi di 4 cifre, 8.591 restano
  come valori fittizi. I valori fittizi già estratti restano come sono.
- **Ciò che Latet tiene delle risposte del modello.** Latet ricorda i testi del modello che ha
  ripristinato, così che il modello riceva di nuovo ciò che ha scritto, e ora insieme a questi i
  valori ripristinati in ciascuno, che vengono mostrati a una nuova conversazione che invia un testo
  così, perché i suoi valori fittizi tornino comunque; e, con un hash con chiave, ogni riga di almeno
  16 caratteri che conteneva un valore restituito. Su un server durano una settimana dal loro ultimo
  uso (nella 0.18 i testi del modello duravano un'ora), entro 32 MiB ciascuno per identità
  ([dimensionare Valkey](../concepts/server-operations/#dimensionare-valkey)).
- **Dimentica toglie anche la marcatura del valore**, con i registri dei testi del modello e delle
  righe che lo nominavano: del valore non si conserva nulla. Una conversazione che prosegue può
  inviarlo di nuovo, quindi iniziane una nuova ([Cassaforte](../dashboard/#cassaforte)). Per gli
  agenti serviti dal token di una chiave API, una risposta del modello che nominava il valore viene
  poi letta come un testo nuovo ([che cosa toglie](../applications/forget/#che-cosa-toglie)).
- **L'API per le applicazioni non marca nulla.** Un'applicazione ha entrambi i testi: rimanda al
  modello i testi mascherati e le sue stesse risposte, mai quelli ripristinati ([mascherato due volte,
  ripristinato due volte](../applications/#mascherato-due-volte-ripristinato-due-volte)). Gli agenti
  serviti dal token di una chiave API attraverso il gateway funzionano come nella 0.18: niente di ciò
  che viene loro restituito viene marcato, e nessun numero viene rimesso a posto nelle loro chiamate.
- **Quanto costa.** Latet legge ogni testo che invia una volta in più, per i valori che ha
  restituito. Misurato rispetto alla 0.18.1, accanto a 100.000 valori restituiti: con la modalità
  dati rigorosa attiva, quella lettura richiede circa 48 ms sul risultato di uno strumento di 1,1 MB
  con 24.000 numeri, e una cronologia di 1.400 chiamate impiega 1,27 volte il tempo a essere
  mascherata la prima volta (13,4 s contro 10,6); con la modalità dati rigorosa spenta, la
  cronologia impiega da 1,08 a 1,17 volte il tempo la prima volta, e il risultato da 1,04 a 1,17. Su
  un computer, la richiesta successiva di una conversazione, che Latet legge mentre il modello
  risponde all'ultima, impiega da 1,03 a 1,04 volte il tempo, e circa 30 ms in più per un risultato
  di 1,1 MB una volta che alla conversazione è stato mostrato un valore che la modalità dati
  rigorosa maschera. Una conversazione ripresa di 200 chiamate, accanto a 3.000 valori restituiti,
  impiega da 1,12 a 1,16 volte il tempo alla sua prima richiesta (da 1,20 a 1,33 una volta che alla
  conversazione è stato mostrato un valore che la modalità dati rigorosa maschera), e una risposta
  in streaming circa 1,15 volte, per i numeri delle sue chiamate. Marcare i 200 valori di una
  risposta richiede circa 4 ms su un computer (7 ms in una cassaforte che ne ha già marcati 100.000)
  e 34 ms su un server con PostgreSQL; le letture di 100.000 valori marcati occupano circa 18 MB di
  memoria. L'output JSON di uno strumento che la modalità dati rigorosa o una regola di campo
  maschera ora esce come l'ha scritto lo strumento, con i suoi spazi e a capo, invece che compatto,
  così che esca uguale prima e dopo che Latet restituisce un valore, e la cache del provider regga:
  un output indentato di 1,64 MB esce a 1,65 MB, dove scritto compatto usciva a 1,03 MB, circa il
  60% di token in più.
- **Aggiornamento.** Inizia una nuova conversazione dove Latet ha restituito valori della modalità
  dati rigorosa prima dell'aggiornamento: non hanno marcatura, e una conversazione che prosegue può
  inviarli in chiaro. Riavvia anche Claude Code: una sessione rimasta aperta tiene il plugin con
  cui è partita, che non marca nulla di ciò che il testo di una risposta ti mostra sullo schermo. Su
  un computer la cassaforte guadagna solo una tabella, e `latet upgrade --to`
  torna alla 0.18 come prima: un valore dimenticato lì perde anche la sua marcatura. Su un server
  le tabelle cambiano (migrazione 022): fai una copia del
  database con `pg_dump`, ferma tutte le istanze, esegui `latet server migrate` una volta con la
  0.19.0 e riavviale tutte con quella; un server torna alla 0.18 solo da quella copia. Ciò che la 0.18
  teneva dei testi inviati da una conversazione non nomina nessun provider e viene letto come niente di
  inviato: attraverso il gateway un testo così viene mascherato da capo, e in Claude Code attraverso il
  gateway del server una conversazione la cui cronologia contiene un valore che Latet ha imparato dopo
  l'invio del testo si ferma una volta, fino a `/clear`. Vedi [Gestione del
  server](../concepts/server-operations/#aggiornare-e-aggiungere-istanze).
- **Una conversazione fermata per la sua cronologia.** Il messaggio che mostra Claude Code, e quello
  della dashboard, ora nominano tra le cause una conversazione ripresa con un altro URL di base.
- **Una modifica che mette le regole di campo in un altro ordine attende l'approvazione quando
  maschera meno un campo.** Latet maschera un campo secondo la prima delle tue regole di campo il cui
  nome corrisponde al campo, al suo nome intero o alla sua ultima parte: con `customer.*` sopra
  `notes`, il campo `customer.notes` segue `customer.*`. Fino alla 0.18.2 una modifica veniva
  confrontata solo con la prima regola di ciascun nome, quindi una regola spostata sopra un'altra che
  nomina lo stesso campo si applicava subito, anche quando i valori di quel campo uscivano poi in
  chiaro (un tipo il cui criterio è `allow`, oppure `mask: false`), non erano più mascherati come
  segreti o erano mascherati con un criterio meno severo. Anche una regola aggiunta sopra l'altra si
  applicava subito quando non li mascherava più come segreti, o li mascherava con un criterio meno
  severo (una che li lasciava in chiaro attendeva già l'approvazione). Ora una modifica così attende
  la tua approvazione, con il motivo `field rules: changed or removed`, come ogni altra modifica che
  riduce la protezione.
- **Una regola di campo che diventa soltanto segreta non attende più l'approvazione.** Fino alla
  0.18.2 una modifica che rende segreta una regola di campo di un tipo il cui criterio è `allow`,
  senza cambiarne altro, veniva presa per una che lascia più in chiaro, e attendeva l'approvazione.
  Con Latet Enterprise il livello minimo dell'azienda rende segreta una regola così dove può
  nominare uno dei campi segreti dell'azienda. Di ciò che i tuoi criteri mascherano, la regola non
  lascia in chiaro niente di più, e ora la modifica si applica subito.

## 0.18.2 (2026-12-17)

Latet 0.18.2 corregge due modi in cui un valore poteva arrivare al provider in chiaro. Le tabelle di
un server restano uguali ([Gestione del
server](../concepts/server-operations/#aggiornare-e-aggiungere-istanze)).

- **Il valore dopo una chiave nominata da una regola di campo viene letto comunque sia scritto.** Una
  coppia `key=value` veniva letta solo in una serie di due o più su una riga, e il controllo finale
  leggeva le coppie allo stesso modo: l'output di uno strumento con solo `pin=580274`, con una regola
  che rende `pin` segreto, usciva in chiaro. Una chiave nominata da una delle tue regole di campo,
  segreta o mascherata, ora viene letta anche da sola, e negli altri modi in cui si scrive un valore
  dopo una chiave, come `pin = 580274`, `--pin 580274`, `pin: 580274` a inizio riga,
  `os.environ["PIN"] = "580274"`, `<pin>580274</pin>` o del JSON scritto dentro una stringa; il
  controllo finale legge le stesse forme. In un testo di più di 2.000.000 di caratteri queste chiavi
  vengono cercate comunque. Con una regola segreta, il codice che usa il nome del campo può essere
  letto come il suo valore, come `string;` nella riga `password: string;`: la pagina spiega come
  evitarlo. Vedi [Regole di campo](../concepts/production-data/#regole-di-campo). Segnalato da
  [@FusionOfFleshAndBone](https://github.com/FusionOfFleshAndBone).
- **Claude Code: il riassunto di una compattazione viene mascherato.** Da Claude Code 2.1.350 il
  riassunto lasciato da una compattazione finisce con il percorso della trascrizione della sessione,
  che contiene il tuo nome utente sul computer. Il plugin lasciava passare quel riassunto così
  com'era, come testo del modello: il controllo finale del daemon fermava allora il turno dopo
  `/compact` (in una sessione interattiva, ogni turno successivo fino a `/clear`), e una seconda
  compattazione, che manda la cronologia in una richiesta a sé, mandava il nome utente al provider in
  chiaro. Ora il plugin maschera il riassunto come maschera il resto di una richiesta, e lo trattiene
  quando il daemon non può mascherarlo.

## 0.18.1 (2026-12-14)

Latet 0.18.1 fa funzionare di nuovo Codex dalla 0.174 in poi, e corregge ciò che la 0.18.0 ha aggiunto:
il controllo dei valori fittizi rimasti in una risposta, e ciò che conserva un'approvazione
dell'azienda. Le tabelle di un server restano uguali
([Gestione del server](../concepts/server-operations/#aggiornare-e-aggiungere-istanze)).

- **Codex dalla 0.174 in poi funziona di nuovo attraverso Latet.** Latet rifiutava ogni domanda che Codex
  inviava a un modello dalla 0.174.0, la versione del 04-12-2026, per due header che non conosceva:
  `x-codex-exclude` e `x-codex-exclude-stream-fields`, con cui Codex chiede al provider di lasciare
  alcuni campi fuori dalla risposta. Ora Latet li toglie entrambi, e li conta nella dashboard come gli
  altri header che toglie: così il provider invia la risposta intera, quella che Latet legge e controlla.
- **Un elemento di una risposta senza ID viene controllato come gli altri.** Sulla Responses API, quella
  di Codex, un provider dà un ID a ogni elemento della sua risposta, un messaggio o una chiamata a uno
  strumento. Alcuni provider compatibili con OpenAI non ne danno, o ne danno uno vuoto, e Latet non
  distingueva due elementi del genere: dopo uno inviato a pezzi, uno inviato per intero usciva senza
  controllo, e così un messaggio dato solo alla fine della risposta. Un punto di quell'elemento dove può
  essere rimasto un valore fittizio non veniva segnalato, e con `leftovers: hold` una chiamata a uno
  strumento con un punto del genere raggiungeva l'agente, e solo dopo la risposta falliva. Ciò che
  poteva restare era un valore fittizio, cioè un valore sbagliato, mai uno vero. Ora Latet distingue
  questi elementi in base al loro posto nella risposta e a ciò che dicono. Con `hold`, in una
  conversazione che contiene un valore fittizio, un elemento di una risposta in streaming senza ID e
  senza posto (`output_index`) ferma la risposta, perché Latet non può controllarlo: con un provider che
  non dà né l'uno né l'altro si ferma ogni risposta di questo tipo, e la regola da scegliere è `report`.
  Ora vengono controllati anche gli argomenti che una chiamata a uno strumento dà per intero alla fine,
  quando sono diversi da quelli inviati a pezzi, con o senza ID: prima uscivano senza controllo. Vedi
  [Bloccare una chiamata a uno
  strumento](../concepts/restoring-answers/#bloccare-una-chiamata-a-uno-strumento).
- **Codex su WebSocket: i turni che falliscono o vengono bloccati.** Un turno fallito a metà degli
  argomenti di una chiamata a uno strumento passava per pulito, anche se Latet non poteva controllarli,
  interrotti com'erano: con `leftovers: report`, il predefinito, ora viene segnalato `not-checked`.
  Nessuno di quegli argomenti aveva raggiunto l'agente, perché Latet li trattiene finché non sono
  completi. Il turno successivo sulla stessa connessione poteva poi essere fermato alla fine, per la
  chiamata che il turno fallito aveva lasciato aperta: ora nulla di un turno fallito passa al
  successivo. Un turno fermato da `leftovers: hold` al suo ultimo evento contava come due scambi nelle
  metriche di un server (`latet_agent_exchanges_total`); ora conta come uno.
- **La dashboard dice entrambi i motivi per cui una risposta non poteva ancora essere controllata.** La
  scheda di una risposta fermata per questo nominava solo un aggiornamento, mentre un server crea
  ancora le chiavi della sua cassaforte. Ora nomina anche il database della cassaforte che non
  risponde, e dice quando riprovare serve.
- **Ciò che un'approvazione conserva non dice più quante persone hanno inviato la parte, con Latet
  Enterprise.** Dalla 0.18.0 un'approvazione dell'azienda conserva, sigillato, ciò che la sua decisione
  ha valutato, e la lunghezza del testo sigillato diceva a chi può leggere il database all'incirca
  quante persone avevano inviato la parte nuova. Ora tutte occupano la stessa dimensione, 256 KiB:
  circa 134 MiB per 512 approvazioni, il massimo di un'azienda in vigore insieme (una scaduta o
  revocata occupa il suo spazio per altri 30 giorni). Un'approvazione data dalla 0.18.0 funziona come
  prima, e prende quella dimensione al prossimo rinnovo del team di sicurezza. Un'istanza della 0.18.0
  non può rinnovare un'approvazione data o rinnovata dalla 0.18.1 (`not-renewable`): avvia ogni istanza
  con la 0.18.1. Rinnovare un'approvazione rimossa dopo la lettura dell'elenco ora risponde che non c'è
  più (404), non che non si può rinnovare (409). Vedi [Approvazioni
  centrali](../enterprise/approvals/#novità-nelle-richieste).
- **Su un server, una piccola conversazione con numeri della modalità dati rigorosa non aspetta
  nessuno.** Dopo un cambiamento dei suoi valori, le sue risposte aspettavano dietro alle risposte
  lunghe di altre persone. Ora vengono controllate subito, come quelle di ogni altra piccola
  conversazione.

## 0.18.0 (2026-12-12)

Latet 0.18.0 rimette a posto i valori fittizi che un modello ha riscritto, su ogni percorso, e segnala
dove uno può essere rimasto. Un'applicazione scritta per la 0.17 (un nodo n8n della versione 1,
`latet-client` 0.1.0) riceve il ripristino della 0.17, i valori fittizi così come erano stati dati e
nulla di più, finché la sua chiave non controlla ogni ripristino
(`latet server keys check-every-unmask`) o finché non passa a un client che chiede il controllo.

- **I valori fittizi riscritti da un modello tornano, o vengono segnalati.** Un modello che ha ricevuto
  valori fittizi non sempre li scrive come li ha ricevuti: raggruppa un IBAN in altro modo, toglie il
  prefisso internazionale da un numero di telefono, chiama una persona solo per nome. Latet rimetteva
  a posto un valore fittizio solo dove la risposta lo conteneva così come era stato dato, quindi gli
  altri restavano nella risposta, dove un cliente o un file poteva riceverli: un valore sbagliato, mai
  una fuga di dati, perché il valore reale non ha mai raggiunto il modello. Ora Latet rimette a posto
  un valore fittizio così dove è sicuro farlo, nel formato scelto dal modello, nella conversazione di
  un agente (attraverso il gateway e il plugin di Claude Code) e in un ripristino controllato dell'API
  per le applicazioni, e segnala ogni punto dove un valore fittizio può essere ancora rimasto, con un
  solo motivo (`ambiguous`, `name-part`, `digits`, `number`, `accents`, `translated` o
  `not-checked`), mai con il testo che c'è. Tornano anche un nome o un cognome da solo, un'iniziale
  con il cognome, e i codici e gli importi della modalità dati rigorosa, dove la conversazione, o lo
  `shown` del ripristino, contiene quel valore fittizio. Che cosa non si vede: una parafrasi, un
  soprannome, un numero scritto in lettere, un nome in un altro alfabeto, una città chiamata in
  un'altra lingua fuori da una tabella di tre città, e un numero che il modello ha calcolato da valori
  fittizi. Vedi [Ripristinare le risposte](../concepts/restoring-answers/), che ha la tabella di ogni
  caso su ogni percorso.
- **L'API per le applicazioni: un ripristino controllato, chiesto o impostato per una chiave.** Un
  ripristino è controllato quando invia `"check": true` o `shown` (il testo mascherato che il modello
  ha ricevuto per ogni testo), oppure quando la sua chiave controlla ogni ripristino; ogni altro viene
  ripristinato esattamente come lo ripristinava la 0.17, alla stessa velocità, e restituisce solo il
  suo testo e `restored`. Un ripristino controllato restituisce `unrestored` (i punti dove può essere
  rimasto un valore fittizio), `restored_parts` (ogni punto dove una parte del nome di una persona è
  tornata da sola) e, con `shown`, `shown_mismatch` (un testo che contiene un valore fittizio intero
  che la sua voce non contiene, l'unico modo in cui si vede una voce sbagliata: ogni voce deve essere
  il testo mascherato del proprio testo, altrimenti una risposta che chiama un cliente solo per nome
  può ricevere il nome di un altro cliente). Senza `shown`, la maggior parte degli IBAN e dei numeri
  di carta torna da un altro formato, un numero di telefono, una partita IVA o un documento mai, e un
  nome solo intero. Un ripristino controllato richiede più tempo: con una chiave da 200.000 valori,
  1.278 righe di log al secondo contro 2.775 per uno non controllato, e una chiamata di 100 risposte
  con i loro prompt come `shown` in 362 ms. Una chiamata di 1.000 risposte ordinarie viene controllata
  per intero, inviate da sole o con i loro prompt; oltre ciò che una chiamata consulta, i testi che
  restano sono `not-checked`, mai quelli letti prima. `latet server keys check-every-unmask KEY on`
  controlla ogni ripristino di una chiave senza cambiare l'applicazione, che continua a leggere solo il
  testo e `restored`; `keys list` segna una chiave così, e `key.updated` registra la modifica.
  `apps.unmasked` nel registro amministrativo aggiunge, per un ripristino controllato, i testi inviati
  con `shown`, i valori ripristinati da un altro formato (`loose`), le parti di nomi ripristinate da
  sole, i punti elencati, i testi `not-checked` e quelli con `shown_mismatch`. Vedi
  [La risposta di un modello](../applications/#la-risposta-di-un-modello).
- **Agenti: segnalato, e bloccato se lo scegli.** Nella conversazione di un agente, un punto dove può
  essere rimasto un valore fittizio dà allo scambio la segnalazione *Valore fittizio forse rimasto*,
  per cui **Live** filtra, e lo scambio segna ogni punto nella risposta con il suo motivo; il SIEM di
  Latet Enterprise riceve i punti contati per motivo (`leftovers`) e un evento `leftover` per l'input di
  uno strumento del plugin di Claude Code. Le regole sono pensate per ciò che scrivono gli agenti: le
  ultime cifre di un valore fittizio vengono segnalate da sei, o da quattro per un numero di carta, un
  IBAN o un numero di telefono della stessa richiesta dopo una maschera (`**** 4821`) o parole come
  `che termina con`, nelle cinque lingue. Una risposta che Latet non ha potuto leggere, in una
  conversazione che contiene un valore fittizio, viene segnalata `not-checked`, mai fatta passare per
  pulita. La nuova regola `leftovers: hold` (il predefinito è `report`) ferma anche, prima che venga
  eseguita, una chiamata a uno strumento con un punto o il cui controllo non è potuto avvenire, e una
  risposta, o il resto di una, che Latet non ha potuto leggere: Claude Code con il plugin nega la
  chiamata con le parole di Latet, e il modello le legge; Codex mostra il turno come fallito e non
  riprova; gli altri protocolli chiudono la risposta con un errore che porta le parole. Le chiamate
  della stessa risposta finite prima di quella bloccata hanno già raggiunto l'agente. La prosa non
  viene mai bloccata. Si imposta nella pagina **Regole** della dashboard o in `config.yaml`, per un
  progetto (il `latet.yaml` di un repository può solo bloccare), in un file di regole, e con Latet
  Enterprise in una policy aziendale che la blocca. Vedi
  [Bloccare una chiamata a uno strumento](../concepts/restoring-answers/#bloccare-una-chiamata-a-uno-strumento).
- **Un numero nel JSON di una chiamata resta il valore fittizio, e viene segnalato.** Un valore
  fittizio che il modello ha scritto come numero JSON negli argomenti di una chiamata a uno strumento
  tornava come il suo valore attraverso il gateway, che poi rimandava quel valore in chiaro al
  fornitore con la richiesta successiva, perché Latet riconosce una chiamata che torna solo dalle sue
  stringhe. Un numero così ora resta il valore fittizio e viene segnalato (bloccato con `hold`), sul
  gateway e nell'input di uno strumento di Claude Code, dove il plugin lo passava allo strumento senza
  controllarlo. Uno strumento che riceve importi o numeri di telefono come numeri JSON riceve il valore
  fittizio; un importo della modalità dati rigorosa torna ancora per il suo valore dentro una stringa.
- **Una parola comune non viene più ripristinata come nome.** Una parte del valore fittizio di una
  persona tornava ovunque comparisse come parola: con `Marco Rossi` mascherato come `Luca Gentile`, una
  risposta che cominciava con `Gentile cliente` tornava `Rossi cliente`, e in una conversazione
  `the Green button` poteva prendere un cognome reale. Una parte che è una parola comune delle cinque
  lingue ora torna solo dentro il valore fittizio intero; da sola resta com'è scritta, segnalata
  `name-part` dove quella persona è nel perimetro.
- **Un nome che due persone hanno in comune resta il valore fittizio.** Dove due persone mostrate alla
  conversazione di un agente hanno valori fittizi con una parte del nome in comune (due valori
  fittizi di nome Marco), quella parte, usata da sola nella risposta del modello, tornava come il
  nome di una delle due, quella che veniva prima. Ora resta come l'ha scritta il modello, e viene
  segnalata `ambiguous`; ogni nome completo torna ancora.
- **Il dominio di un indirizzo fittizio, scritto da solo, torna in una conversazione.** La
  conversazione di un agente a cui era stato mostrato `marco.rossi@acme.it` lasciava il dominio del suo
  valore fittizio, scritto da solo (`vedi margie-6e5a.example`), come valore fittizio, senza dire
  nulla, dove l'API per le applicazioni rimetteva `acme.it`. Ora torna, attraverso il gateway e nel
  plugin; dove l'archivio di un server non sa ancora dire quale dominio un indirizzo ha insegnato alla
  cassaforte, le risposte di quella conversazione vengono segnalate `not-checked` finché non lo sa.
- **Liste più ampie di nomi fittizi.** Il valore fittizio di una persona viene estratto da 753 nomi e
  8.135 cognomi italiani (da Wikidata), e da 10.000 nomi e 10.000 cognomi inglesi (dalla Social
  Security Administration statunitense e dal censimento statunitense del 2010), dove una cassaforte di
  molte persone estraeva più volte gli stessi pochi nomi. Un nome che è una parola frequente, un mese o
  un giorno della settimana delle cinque lingue, una parola tecnica comune, o un sostantivo o un
  aggettivo delle cinque lingue viene escluso, così nessuna parte di un nuovo valore fittizio è una
  parola comune. I valori fittizi che una cassaforte contiene restano. Le fonti sono citate in
  `THIRD_PARTY_NOTICES.md`.
- **Le persone del tutorial hanno nomi semplici**, gli stessi a ogni esecuzione e a ogni Ricomincia
  (Laura Bennett, `laura.bennett@...`).
- **`latet-client` 0.2.0 e i nodi n8n 1.1.0.** `latet.unmask(texts, shown=...)` chiede al server di
  controllare ogni testo, invia i testi mascherati (`shown` sempre nominato), e `UnmaskResult` aggiunge
  `unrestored`, una lista di `Unrestored(type, entity_class, start, end, reason)` (`None` da un server
  precedente alla 0.18.0, che non controlla nulla), `restored_parts` e `shown_mismatch`.
  `unmask_runnable` accetta `{"text": risposta, "shown": prompt}`, il prompt una stringa, il valore di
  un template di prompt o un messaggio, e con `result=True` restituisce l'intero `UnmaskResult`
  ([RAG](../applications/rag/)). Una mappa o un insieme dati come testi vengono rifiutati (`TypeError`),
  perché il loro ordine non è quello dei risultati; `forget` accetta ancora un insieme, o le chiavi di
  una mappa, come la 0.1.0. I nodi n8n aggiungono la versione 2
  del nodo, che ogni nuovo nodo riceve: Unmask chiede il controllo, accetta un Masked Text e manda un
  item che può contenere un valore fittizio a una seconda uscita, Needs Review, oppure lo segna, oppure
  ferma il workflow (If a Fake May Be Left); rifiuta un Masked Text che legge un altro item
  (`.first()`, `.last()`, qualsiasi `.all(` di un altro nodo) se One Masked Text for All Items non è attiva, manda a Needs Review gli item
  con testi diversi che condividono uno stesso Masked Text (`sharedMaskedText`), conta le parti di nomi
  ripristinate da sole (`restoredParts`, e A Name Used Alone per farle rivedere), e invia 100 item per
  chiamata se Batch Size non è impostato. Unmask nella versione 2 del nodo richiede Latet 0.18.0 o
  successivo; i nodi della versione 1 funzionano come prima, salvo la correzione di Continue On Fail,
  che dà un item non riuscito con il solo `error` in ogni operazione ([n8n](../applications/n8n/), che
  dice anche dove sono conservati i valori fittizi).
- **Un server: le tabelle cambiano.** La migrazione 020 aggiunge una tabella per le chiavi compatte
  delle casseforti, gli hash con chiave delle lettere e cifre di un valore fittizio e del suo valore,
  del numero nazionale di un telefono e delle parole dei valori fittizi delle persone, ciascuno con la
  sua impronta ([cosa conserva il server](../concepts/server/#cosa-conserva-il-server)), e costruisce
  mentre gira un indice delle voci di ogni cassaforte per tipo: circa 5 s per 2 milioni di voci, da 10 a
  25 s per 10 milioni, da 1 a 2 minuti su dischi lenti. La migrazione 021 aggiunge a ogni chiave API
  l'impostazione `check_every_unmask`, spenta. La migrazione 704 aggiunge una colonna in cui ogni
  approvazione dell'azienda conserva, sigillato e a parte dall'approvazione, ciò che la sua decisione
  ha valutato: lo legge un rinnovo, mai una lettura delle approvazioni. Ogni server la applica, con o
  senza licenza. Fai una copia del database con `pg_dump`, ferma ogni
  istanza, esegui `latet server migrate` una volta con la 0.18.0 e avviale tutte con essa
  ([Gestione del server](../concepts/server-operations/#aggiornare-e-aggiungere-istanze)): un'istanza
  di una versione precedente non scrive le chiavi compatte dei valori che conserva, e non ritira
  quelle dei valori fittizi che dimentica o rinnova. Dopo l'avvio, le chiavi compatte di ogni
  cassaforte vengono create una volta, in background; finché quelle di una chiave non sono create,
  ogni testo che il suo ripristino controlla riceve `not-checked`; e finché quelle di una cassaforte non
  sono create, ogni risposta in una conversazione di un agente di quello spazio che contiene un valore
  fittizio di un numero di telefono, di un IBAN, di una carta, di una partita IVA o di un documento
  d'identità è segnalata `not-checked`, e fermata con `leftovers: hold`. Un'istanza le crea una
  cassaforte alla volta, quella di una persona in attesa prima di quella di una chiave API in
  attesa (una già avviata finisce prima): imposta un `hold`
  bloccato quando le prime sono create, oppure aspettati questi stop nel frattempo. Le impronte delle
  chiavi compatte
  contano nelle 16.777.216 impronte di un indice (un numero di telefono fino a quattro, un IBAN o un
  numero di carta due, una persona due o tre); una cassaforte le cui parole ci stanno e le cui chiavi
  compatte no mantiene un indice delle sue parole, e cerca le sue chiavi compatte in PostgreSQL. Un
  database che ha eseguito la migrazione 020 di una build del repository fatta prima di questa versione
  va ricreato: quella migrazione è cambiata. Un valore fittizio ritirato prima della 0.18.0 (il suo
  valore dimenticato, o il valore fittizio rinnovato) non ha chiavi compatte, quindi un valore fittizio
  estratto dopo può avere le sue stesse lettere e cifre. Scritto com'era, il vecchio valore fittizio
  non viene mai ripristinato; raggruppato in un altro modo, in un vecchio testo, potrebbe tornare come
  il valore del valore fittizio più recente. Serve un IBAN o un numero di carta con almeno 12 caratteri
  estratti il cui valore fittizio più recente li abbia uguali, con una probabilità vicina a una su
  10<sup>12</sup>, oppure un valore fittizio più recente contenuto nello `shown` della chiamata: questo
  è il rischio che resta.
- **Quanto costa a un agente.** Ripristinare una risposta in streaming richiede quanto nella 0.17 (1,01
  volte, una conversazione di 1.000 valori, 300 dei quali numeri di telefono, IBAN, numeri di carta e
  documenti). Più lento: la prima volta che i valori fittizi di quei tipi di una conversazione vengono
  giudicati, circa 15 ms per 300 nuovi, di cui circa 6 ms per leggere ogni numero di telefono una volta
  in ogni processo; quando la cassaforte è cambiata tra una richiesta e la sua risposta, i ripristini
  vengono ricostruiti, quindi lo streaming di quella risposta richiede 1,1 volte tanto, il ripristino
  del plugin 1,45 volte, e il passo della richiesta che li prepara circa 30 ms in più a 1.000 valori.
  Una conversazione di 1.000 valori tiene in memoria circa 3,9 MB di ripristini, al massimo per 16
  conversazioni fuori da un server. Controllare ogni risposta per i punti dove può essere rimasto un
  valore fittizio, cosa che avviene in modo predefinito, aggiunge circa 2,4 ms per ogni 10 KB di
  risposta: con il controllo, una risposta in streaming richiede 1,26 volte il tempo della 0.17, e il
  ripristino del plugin 2,25 volte.
- **Il team di sicurezza rinnova le approvazioni dell'azienda, con Latet Enterprise.**
  Un'approvazione di una novità dura 90 giorni, e nessuno poteva rinnovarla: all'ultimo giorno ogni
  parte molto usata fermava tutti insieme finché non veniva decisa una nuova scheda. *Rinnova*, in
  *Approvati dal team di sicurezza*, ora concede di nuovo un'approvazione in uso per 90 giorni da
  quel momento, come si concede un'approvazione: da una persona del ruolo Sicurezza, con le
  approvazioni centrali attive, e con la regola di chi l'ha chiesto. Il rinnovo passa due volte per
  quella regola, e deve superarle entrambe: su ciò che l'approvazione ha conservato della sua
  decisione (chi aveva inviato la parte e chi controllava allora ogni chiave API tra loro), e come
  stanno le cose ora. Un'approvazione data dalla 0.17.0 o da una versione precedente non ne ha
  conservato nulla, e nemmeno una la cui parte è stata inviata da circa mille persone o più: nessuno
  la rinnova (`not-renewable`), e quando scade, la richiesta successiva che porta ciò che lasciava
  passare apre una nuova scheda. L'elenco segna ogni approvazione che scade entro 7 giorni e dice
  quante sono. Un rinnovo è nel registro amministrativo come `approval.new_part`, con la decisione
  `renew`. Il rinnovo che una persona fa di una propria approvazione di una novità ora viene
  rifiutato se nel frattempo l'approvazione è stata revocata, come quello del team di sicurezza:
  prima prolungava l'approvazione revocata. Vedi [Approvazioni
  centrali](../enterprise/approvals/#novità-nelle-richieste).
- **Le chiavi che nessuno controlla contano insieme come una sola persona, con Latet Enterprise.**
  Con le approvazioni centrali, una persona del team di sicurezza che ha inviato una novità la
  approva per tutti solo se l'hanno inviata anche altre due persone. L'amministrazione poteva creare
  chiavi API che nessuno controlla e distribuirne i token: una persona del team di sicurezza con i
  token di due chiavi del genere contava come tre persone, e approvava da sola ciò che aveva
  inviato. Le chiavi API che nessuno controlla ora né controllava quando hanno inviato la parte, e
  le persone eliminate nel frattempo, ora contano tutte insieme come una sola altra persona, per
  quante siano quelle che l'hanno inviata. Vedi [Chi può
  decidere](../enterprise/approvals/#chi-può-decidere).
- **Una scheda che nessuno decide finisce dopo 30 giorni.** Una scheda di una novità attendeva
  finché qualcuno non la decideva o una più recente non la faceva uscire: una scheda dell'azienda
  non decisa conservava il testo di chi l'aveva inviata, e uno dei 512 posti dell'azienda, molto
  tempo dopo l'ultima richiesta che la portava, e su un computer `latet doctor` continuava ad
  avvisare. Ora una scheda finisce da sola 30 giorni dopo la sua apertura, che sia di una persona,
  di una chiave API o dell'azienda, e non approva nulla: la richiesta successiva che porta ciò che
  conteneva apre una nuova scheda, una delle 12 dell'ora. Una scheda più vecchia di così finisce con
  l'aggiornamento. I 30 giorni di una scheda, quelli di una parte rifiutata e quelli del registro di
  chi ha inviato ogni novità si contano in tempo trascorso, così che nessuno finisca un'ora prima o
  dopo quando cambia l'ora. Vedi [Approvare ciò che è
  nuovo](../getting-started/upgrading-to-0-11/#approvare-ciò-che-è-nuovo).
- **12 nuove schede all'ora su tutte le istanze di un server insieme.** Una persona o una chiave API
  apre al massimo 12 nuove schede all'ora, ma ogni istanza di un server contava le proprie: schede
  rifiutate su un'istanza, un riavvio o uno spazio chiuso perché inattivo permettevano di aprirne
  altre 12 nella stessa ora. Ora il conteggio è uno solo per tutto il server, tenuto in Valkey sotto
  un hash con chiave che non nomina nessuno. Quando Valkey non risponde entro mezzo secondo, ogni
  istanza conta da sola per i 30 secondi successivi, come fanno i limiti sui tentativi di accesso.
- **L'approvazione di una chiave API disattivata si revoca senza riattivare la chiave.** `latet
  server new-parts revoke` rifiutava l'approvazione di una chiave disattivata finché la chiave non
  veniva riattivata, e da quel momento l'approvazione lasciava passare le sue richieste finché non
  veniva revocata. Ora la revoca mentre la chiave resta disattivata. Disattivare una chiave lascia
  ancora le sue approvazioni come sono. Vedi [Amministrazione del
  server](../reference/server-administration/#le-novità-di-una-chiave-api).
- **Un gruppo che arriva da SCIM si indica con il suo ID, con Latet Enterprise.** Un token SCIM dà
  ai suoi gruppi il nome che vuole, anche l'email o il nome di una persona. Un token che avesse
  spostato altrove l'email di Alice poteva dare quel nome a un proprio gruppo, e `latet server roles
  grant alice.rossi@acme.com admin` dava allora il ruolo a quel gruppo. `latet server roles` e
  `latet server controllers` ora accettano un gruppo arrivato da SCIM solo con il suo ID (`latet
  server groups list` lo mostra), e ne rifiutano il nome; un gruppo creato a mano o per le
  impostazioni di accesso si indica ancora con il suo nome. Un nome che ha la forma dell'ID di una
  persona (`u_…`) indica solo quella persona, e nessun gruppo può prenderlo: la modifica di SCIM
  viene rifiutata, e così il salvataggio successivo di impostazioni di accesso che associano un
  gruppo del provider a un gruppo del genere. Ogni `latet` precedente alla 0.18.0 trova un gruppo
  del genere per nome sul computer dell'amministratore, dove il server non può rifiutarlo: aggiorna
  `latet` sui computer da cui lo usano gli amministratori. Vedi [Accesso, gruppi e
  ruoli](../enterprise/sign-in/#il-primo-amministratore).
- **Il controllo quotidiano delle nuove versioni degli agenti apre issue.** Il controllo che ogni
  giorno fa passare per Latet le ultime versioni di Claude Code e di Codex falliva allo stesso modo
  per qualsiasi novità, e solo l'email di un'esecuzione fallita avvisava qualcuno. Ora divide ciò
  che trova in tre: ciò che ferma una persona (un rifiuto, un agente andato in crash o bloccato e,
  su una versione rilasciata, una novità che attende un'approvazione), ciò che il controllo non ha
  potuto vedere, e le novità di una versione non ancora rilasciata; le prime due fanno fallire
  l'esecuzione, le novità no. Oltre al corpo di ogni richiesta, ne legge il metodo, il percorso, i
  parametri dell'URL e gli header, come fa il gateway. Un secondo job, che non esegue codice degli
  agenti, apre una issue su GitHub con l'etichetta `agent-drift` per ogni famiglia di agenti che si
  rompe, la commenta quando questo cambia e la chiude quando la famiglia torna a funzionare, e una
  per le novità, ogni nuovo nome detto una volta; le nuove issue vanno all'account indicato dalla
  variabile del repository `AGENT_DRIFT_ASSIGNEE`.
- **I rilasci si costruiscono senza cache.** Il rilascio e il sito della documentazione non
  ripristinano nessuna cache, e ogni azione del rilascio e del controllo quotidiano gira per il suo
  commit, così che nulla di ciò che esegue il controllo quotidiano possa raggiungere ciò che
  costruisce un rilascio.

## 0.17.0 (2026-12-06)

- **Chi ha inviato una novità viene ricordato per 30 giorni, con Latet Enterprise.** Con le
  approvazioni centrali, una persona del team di sicurezza che ha inviato una novità la approva per
  tutti solo quando l'hanno inviata anche altre due persone. Latet contava chi aveva chiesto una
  parte in base a ciò che conservava della parte: chi aveva avuto la scheda rifiutata o scartata
  perché la sua più vecchia, o una richiesta rifiutata prima che si aprisse una scheda, non veniva
  contato, e così una persona del team di sicurezza poteva approvare da sola ciò che aveva inviato.
  Ora Latet Enterprise tiene un registro di chi ha inviato ogni novità, che la regola legge, per 30
  giorni dopo l'ultima delle sue richieste che Latet ha trattenuto per quella parte o lasciato
  passare con un'approvazione valida solo per quella persona o chiave, qualunque cosa sia poi
  successa alla sua scheda. Il registro non contiene valori né nomi di campi, solo i loro hash con
  chiave, e nessuno lo vede. Per una chiave API conserva anche chi la controllava allora: per queste
  persone la chiave resta loro quando decidono, anche dopo che hanno smesso di controllarla o se la
  chiave viene eliminata, e una chiave che nessuno controlla più conta tra le altre persone come chi
  la controllava allora. Chi, con le sue richieste, invia più di 1.024 novità diverse in 30 giorni
  viene contato, per ognuna oltre quelle, come se avesse inviato ogni valore del suo campo, e, oltre
  i 1.024 campi, anche come se avesse inviato ogni novità, fino a 30 giorni dopo l'ultima di quelle
  richieste: il suo registro si chiude, e il registro amministrativo lo riporta
  (`approval.new_part.met_full`). Un campo o un registro chiuso serve solo a trovare chi decide tra
  chi ha chiesto una parte: non fa mai di nessuno una delle altre due persone per una parte che non
  ha inviato. L'amministrazione riapre un registro che si è chiuso o che ha raggiunto un limite con
  `latet server approvals reopen PERSON_OR_KEY`, e ogni riapertura è nel registro amministrativo
  (`approval.new_part.met_reopened`): un registro chiuso finisce entro 25 ore, e i due limiti
  contano da capo le novità e i campi inviati dopo la riapertura, compresi quelli vecchi inviati di
  nuovo, mentre ciò che è stato inviato prima conta ancora finché non scade. Le tabelle di un server
  cambiano, con o senza licenza: fai una copia del database con `pg_dump`, ferma ogni istanza,
  esegui una volta `latet server migrate` con la 0.17.0 e avviale tutte con essa
  ([Gestione del server](../concepts/server-operations/#aggiornare-e-aggiungere-istanze)). Vedi
  [Approvazioni centrali](../enterprise/approvals/#chi-può-decidere).

## 0.16.1 (2026-12-03)

- **Claude Code e Codex dietro un gateway che offre il modello di un altro provider.** Un gateway come
  free-claude-code, che offre a un agente il modello di un provider compatibile con OpenAI (NVIDIA
  NIM, Mistral, un server con vLLM o llama.cpp), passa così com'è l'ID che quel provider ha dato a
  ogni chiamata a uno strumento. Latet conosceva questi ID (`chatcmpl-tool-…`, `functions.Bash:0`, le
  nove lettere e cifre di Mistral, i 32 caratteri di llama.cpp) solo su Chat Completions: dopo che il
  modello aveva chiamato uno strumento, ogni richiesta successiva della sessione veniva rifiutata
  (`request body refused (correlation identifier)`), e nessuna eccezione di richiesta poteva farla
  passare. Ora passano anche sui protocolli di Claude Code e di Codex, e quello di Kimi K2 anche sul
  protocollo di Gemini CLI, letti e controllati come prima. Passa anche l'ID che il gateway dà a una
  chiamata quando il provider non ne dà uno, o ne dà uno già usato (`tool_` e un UUID): prima
  attendeva un'approvazione con `ask` e veniva rifiutato con `refuse`.

## 0.16.0 (2026-12-02)

Latet 0.16.0 tiene ferma una richiesta che porta qualcosa che Latet non conosce ancora finché non la approvi nella
dashboard, e l'aggiornamento porta ogni installazione a questo nuovo valore predefinito: prima di aggiornare, leggi
**Aggiornare alla 0.16.0**, la prima voce di questo elenco.

- **Aggiornare alla 0.16.0.**
  - **I nuovi membri e i nuovi valori attendono la tua approvazione: ogni installazione su `check` passa ad `ask`.** Il
    nuovo valore predefinito, `unknown_members: ask`, tiene ferma una richiesta che porta qualcosa che Latet non conosce
    ancora finché non la approvi. L'aggiornamento porta ad `ask` ogni insieme di impostazioni su `check`, su un computer
    e su un server, senza un'approvazione, perché un `check` scelto da te e il valore predefinito della 0.15 sono
    identici; uno su `refuse` lo mantiene. La prima volta che un agente invia qualcosa di nuovo (un nuovo valore come un
    effort, un ID di una forma nuova, un nuovo modello, un campo che nessun profilo di richiesta nomina, compresi i
    nuovi campi di testo di Claude Code), la sua richiesta resta in attesa, l'agente dice che non è stato inviato nulla
    e dove guardare, e la sua scheda attende in **Approvazioni**. Per far passare i nuovi membri e i nuovi valori una
    volta controllati, come nella 0.15, imposta `unknown_members: check`, in `config.yaml` o sotto *Nuovi membri delle
    richieste* nella pagina **Regole**: una modifica che riduce la protezione, e che attende la tua approvazione. Un
    `config.yaml` scritto fuori da Latet (un modello, un file che un container monta) che imposta `check` imposta anche
    `settings_revision: 1`, altrimenti Latet lo porta ad `ask` all'avvio. `latet doctor` lo dice una volta dopo
    l'aggiornamento.
  - **Un server: le tabelle cambiano.** La 0.16.0 aggiunge le tabelle delle schede e delle approvazioni: fai una copia
    del database con `pg_dump`, ferma ogni istanza, esegui una volta `latet server migrate` con la 0.16.0 e avviale
    tutte con essa ([Gestione del server](../concepts/server-operations/#aggiornare-e-aggiungere-istanze)).
    `latet server status` segnala ogni istanza di una versione precedente, che non sa leggere `ask`: va fermata e
    avviata con la 0.16.0. Il primo avvio scrive una voce `setting.defaulted` nel registro amministrativo, con il
    valore `ask`. Ogni persona decide le schede delle proprie richieste nella sua dashboard; quelle di una chiave API
    vanno alle persone che la controllano, o all'amministrazione (`latet server new-parts`).
  - **Con Latet Enterprise e le approvazioni centrali, le schede vanno al team di sicurezza,** valori compresi: il team
    di sicurezza vede ciò che le richieste portavano, per esempio il nome di un nuovo modello, con le garanzie dei testi
    del Revisore Live. Avvisa prima le persone: ognuna viene informata nella sua dashboard
    ([Approvazioni centrali](../enterprise/approvals/#novità-nelle-richieste)).
  - **`refuse` ora rifiuta i nuovi campi di testo di Claude Code.** Con `unknown_members: refuse`, un campo di testo che
    nessun profilo di richiesta nomina in una richiesta che Latet si limita a verificare (Claude Code, Bedrock,
    Vertex), che nella 0.15 passava una volta controllato, viene rifiutato, così che `refuse` non lasci passare nulla
    che `ask` ferma. Un'azienda su `refuse` perde Claude Code al suo prossimo campo di testo nuovo finché una versione
    di Latet non lo nomina: imposta `ask` per approvare invece questi campi.
  - **Tornare indietro** dalla 0.16.0 a una versione precedente: imposta prima `unknown_members` a `check` o `refuse`, e
    porta a `refuse` ogni progetto che indica `ask`. Una versione precedente non sa leggere `ask`: non si avvia se lo
    trova in `config.yaml`, e lo lascia fuori dal `latet.yaml` di un repository. Un server torna indietro ripristinando
    la copia del suo database fatta prima dell'aggiornamento, che conserva le impostazioni com'erano allora.
- **Ciò che una nuova versione di un agente invia, approvato nella dashboard.** Una nuova versione di un agente smetteva
  di funzionare dietro Latet ogni volta che inviava un valore, una forma di ID o un modello che gli elenchi di Latet non
  contenevano, finché una versione di Latet non lo nominava: quattro volte in tre settimane. Ora Latet lo legge come
  legge un membro che nessun profilo di richiesta nomina, con ogni rilevatore, e con `ask` la richiesta resta in attesa:
  una scheda in **Approvazioni**, sotto *Novità nelle richieste*, mostra ogni cosa nuova, la sua posizione nella
  richiesta e ciò che è stato inviato (un valore di parole minuscole così com'è, un ID con la sua forma, tutto il resto
  con il tipo e la lunghezza), con quante persone e richieste l'hanno inviata. *Approva* fa passare esattamente quello,
  su quella destinazione e quel profilo di richiesta, via HTTP e in un turno di Codex su WebSocket, per 90 giorni al
  massimo, letto e controllato in ogni richiesta; *Rifiuta* lo rifiuta per 30 giorni. **Agenti protetti** elenca le
  approvazioni, con *Revoca* e *Rinnova*, e uno scambio passato grazie a una di esse dice *un nuovo valore che hai
  approvato*. Un valore che un rilevatore trova non si può mai approvare. Una scheda si decide solo nella dashboard, e
  quella di una chiave API, finché attende l'amministrazione, anche con `latet server new-parts`, che si rifiuta di
  girare dentro un agente; mai con la chiave di avvio di un agente, e le parole dette all'agente non nominano nessun
  comando. Ciò che resta chiuso in ogni modalità richiede ancora una versione: il tipo di un elemento e il ruolo di un
  messaggio, i valori che cambiano come i dati vengono trattati, le risorse salvate, le nuove famiglie di modelli e i
  modelli di un account, e così un ID o una chiave di cache la cui forma Latet non sa nominare, come una chiave di cache
  che Codex compone con una parola nuova, due punti e un UUID, o una nuova forma datata come gli ID di sessione di
  Hermes Agent. Con `check` un nuovo valore passa una volta controllato, tranne un nuovo modello, che attende. La
  dashboard registra queste richieste come `body-new-parts-waiting`, `body-new-part-refused` e `body-new-parts-limit`, e
  quelle rifiutate con `refuse` come `body-new-value`, `body-new-id`, `body-new-cache-key`, `body-new-model` e
  `envelope-new-model`. Quando non si può aprire nessuna scheda, le parole dette all'agente dicono perché e cosa aiuta:
  un'ora di attesa oltre le 12 schede nuove, decisioni finché troppe novità attendono, o una richiesta con più di 64
  novità divisa in richieste più piccole. `latet doctor` e `latet server status` dicono quante schede attendono. Vedi
  [Nuovi membri e nuovi valori](../getting-started/upgrading-to-0-11/#nuovi-membri-e-nuovi-valori).
- **Qualsiasi testo in un campo nuovo, approvato una volta sola.** Accanto a un campo nuovo il cui valore è un testo,
  una scheda offre *Approva qualsiasi testo qui*, così un campo il cui valore breve cambia a ogni richiesta
  (`"ab12cd34"`, `"turn-12"`) si approva una volta sola, non valore per valore fino alle 12 schede nuove dell'ora: da
  quel momento passa qualsiasi testo in quella posizione, per quella destinazione e quel profilo di richiesta, come con
  un'eccezione di tipo `string` scritta a mano, e ogni rilevatore legge comunque ogni valore in ogni richiesta. È
  offerto sulla scheda di una persona, su quella di una chiave API (`latet server new-parts approve --any-text`) e su
  una scheda aziendale, mai per un valore nuovo di un campo che Latet conosce, un ID, una chiave di cache o un modello.
  L'approvazione non conserva alcun valore, viene elencata come *Qualsiasi testo*, e la sua voce nel registro
  amministrativo dice `any_text`. Una parola che nessun rilevatore riconosce esce allora da quel campo senza che nessuno
  l'abbia vista, come dice [Sicurezza](../security/).
- **Una sola approvazione per tutti, con Latet Enterprise.** Su un server con le approvazioni centrali, il team di
  sicurezza decide le schede di ogni persona e chiave API, e una sola approvazione le fa passare tutte, per quella
  destinazione e quel profilo di richiesta. Una persona del team approva qualcosa che ha inviato anche lei solo quando
  l'hanno inviato anche altre due persone. L'elenco mostra tipi, posizioni e conteggi; i valori di una scheda si aprono
  solo per il ruolo Sicurezza, in una sessione dell'accesso aziendale, e l'apertura viene scritta prima nel registro
  amministrativo, al massimo una volta all'ora per ogni persona che decide e per ogni scheda. Una persona può rifiutare
  per sé un'approvazione aziendale; solo il team di sicurezza la revoca per tutti. Vedi [Approvazioni
  centrali](../enterprise/approvals/#novità-nelle-richieste).
- **Le novità di una chiave API, decise dall'amministrazione.** `latet server new-parts` elenca le schede delle chiavi
  API che attendono l'amministrazione, per tipi, posizioni e conteggi, le decide intere o parte per parte, elenca le
  approvazioni delle chiavi e le revoca. Approvare e revocare sono nel registro amministrativo, `approval.new_part` e
  `approval.new_part.revoked`, mai un valore. Vedi
  [Amministrazione del server](../reference/server-administration/#le-novità-di-una-chiave-api).
- **Una versione che impara ciò che hai approvato.** Quando una versione di Latet dichiara qualcosa che prima si doveva
  approvare, il suo primo avvio elenca ogni approvazione esattamente di quella cosa come *Ora noto a Latet*: non fa
  più passare nulla, perché Latet ora lo conosce, ed esce dall'elenco 30 giorni dopo. Su un server, ognuna viene
  scritta nel registro amministrativo come `approval.new_part.declared`.
- **Il controllo quotidiano delle nuove versioni degli agenti elenca i nuovi valori.** Accanto ai membri che nessun
  profilo di richiesta nomina, elenca i nuovi valori, le nuove forme di ID e di chiave di cache e i nuovi modelli che
  incontra, con ciò che una scheda ne mostrerebbe, e fallisce per uno qualsiasi di essi.
- **Codex 0.172 funziona di nuovo attraverso Latet.** Latet rifiutava ogni richiesta di Codex
  0.172.0, la versione del 24-11-2026, e della 0.171.0 prima di lei. Codex ora dà a ogni elemento
  che invia un ID suo (`at_…`, `ctco_…`); chiede di norma `gpt-6.2-sol`, un modello del suo elenco
  che Latet non conosceva, come non conosceva `gpt-6.1-terra`, `gpt-5.6-luna` e gli altri di
  quell'elenco; e rimanda l'ID che OpenAI dà alla chiamata di uno strumento a testo libero
  (`ctc_…`). Ora passano, letti e controllati come prima. Anche `reasoning.context` di Codex e
  `thinking.display` di Claude Code, che Claude Code invia in ogni richiesta, ora sono nominati,
  quindi nessuno dei due attende un'approvazione, e `thinking.type: between_tools` di Claude Code,
  che Latet rifiutava, ora passa; un valore che una versione successiva aggiunge a
  `reasoning.context` o a `thinking.display` è un valore nuovo, da approvare nella dashboard come
  sopra.

## 0.15.2 (2026-11-24)

- **`unknown_members: check` in un progetto non ferma più Latet.** Un progetto può impostare solo
  `unknown_members: refuse`, e un `check` scritto a mano nella voce di un progetto sotto `projects`
  in `config.yaml` rendeva non valido l'intero file: Latet non partiva, e `latet reload` falliva.
  Ora viene lasciato fuori, e `latet reload` e il log del daemon dicono quale voce; il resto del
  file si applica, e il progetto segue il tuo `unknown_members`, come senza quella riga.

- **Una persona gestita da SCIM si indica con il suo ID.** Su un server con Latet Enterprise, un token SCIM imposta
  ogni valore che identifica una persona gestita da SCIM: nome utente, email e nome. Un token finito nelle mani
  sbagliate poteva spostare quei valori su un account creato con quel token, che un comando che indica la persona per
  email o nome utente, come `latet server roles grant`, raggiungeva poi. Ora una persona così si indica solo con il
  suo ID (`u_…`), che nessun token cambia: i valori che un token imposta non la trovano più, né in `latet server` né
  nell'API di amministrazione del server. Aggiorna `latet` sui computer da cui lo usano gli amministratori: una
  versione precedente trova ancora una persona così per nome o email. Nemmeno due gruppi i cui nomi differiscono solo
  per una lettera come ß e ss vengono più scambiati: `latet server` rifiuta un nome così, e il gruppo si indica con il
  suo ID. Le persone aggiunte a mano si indicano ancora per email o nome utente, e la dashboard, che indica tutti con
  il loro ID, non cambia.

- **Una persona il cui account è nato da un accesso si indica con il suo ID.** Su un server con Latet Enterprise e
  `accounts: group` o `open`, il primo accesso crea un account con il nome che dà il token ID, e molti provider
  lasciano scegliere quel nome alla persona: qualcuno poteva prendere il nome di un collega prima che il collega
  accedesse per la prima volta, e `latet server people code "Emily Carter"` dava poi il codice all'account che aveva
  preso quel nome. `latet server people code`, `disable`, `enable`, `remove` e `tokens` ora rifiutano il nome e
  l'email di una persona il cui account è nato da un accesso, come già facevano i comandi Enterprise, e la indicano
  con il suo ID (`u_…`): `latet server people list` lo mostra, e ora segna questi account. Il controllo lo fa `latet`
  sul computer da cui lo usi: aggiornalo lì.

## 0.15.1 (2026-11-22)

- **Una sincronizzazione richiesta non resta più in attesa.** Su un server con Latet Enterprise, una
  sincronizzazione richiesta (**Sincronizza ora**, o `latet server terms run`) nel momento in cui
  iniziava una sincronizzazione della stessa fonte, come quella che parte dopo una modifica alle
  fonti, poteva restare indicata come richiesta: quella sincronizzazione leggeva la fonte ma finiva
  prima che la richiesta fosse salvata, quindi nessuna la prendeva fino alla sincronizzazione
  successiva della fonte al suo intervallo, e `latet server terms run` aspettava il suo minuto
  intero e scriveva *still running*. Ora una sincronizzazione iniziata al momento della richiesta, o
  dopo, risponde alla richiesta, qualunque delle due venga salvata prima. I termini sincronizzati e
  mascherati sono sempre stati quelli giusti.

## 0.15.0 (2026-11-21)

Latet 0.15.0 introduce Latet Enterprise: su un server di Latet, le funzionalità di cui ha bisogno il
team di sicurezza di un'azienda, nello stesso pacchetto e nella stessa immagine della Community
Edition, e disattivate senza un file di licenza. Su un server le tabelle cambiano, quindi le sue
istanze si fermano una volta per la migrazione: prima di aggiornarne uno, leggi **Aggiornare**, in
fondo a questo elenco.

- **Latet Enterprise.** Le funzionalità Enterprise sono disponibili su un
  [server di Latet](../getting-started/server/) e si attivano con un file di licenza. Il loro codice
  è nelle cartelle `ee` del repository, soggetto alla Latet Enterprise License, che il pacchetto e
  l'immagine contengono accanto alla Latet Sustainable Use License. Il file di licenza è firmato dal
  licenziante: lo installa `latet server license install`, e il server lo verifica offline, con la
  chiave pubblica del licenziante che Latet porta con sé. La licenza copre un certo numero di
  utenti, contando ogni persona attiva e ogni chiave API attiva. Un'azienda può chiedere una prova di
  32 giorni a [info@latet.ai](mailto:info@latet.ai). Il server avvisa 30 giorni prima della fine di
  una licenza; dopo la fine tutto continua a funzionare per altri 30 giorni, poi report, eventi e
  sincronizzazione dei termini vanno in pausa. Una prova non ha altri 30 giorni: quando termina, le
  sue impostazioni Enterprise si possono consultare, ma non modificare. In nessuno dei due casi la
  protezione si riduce: le regole bloccate restano in vigore, e nulla esce in chiaro. Vedi
  [Edizioni e licenza](../enterprise/).
- **Regole bloccate.** Un'azienda fissa sul suo server un livello minimo sotto il quale nessuna
  persona e nessuna chiave API può scendere: delle direttive nel formato di un file di regole,
  impostate per ogni istanza con `latet server policy set`. `latet policy check` legge un file prima
  che venga messo in vigore e dice cosa blocca. Una modifica sotto il livello minimo viene rifiutata,
  con il nome dell'impostazione che abbasserebbe, e la dashboard mostra ogni impostazione definita
  dall'azienda con il lucchetto e *Definito dalla tua azienda*. Con `exceptions: company` contano
  solo le eccezioni dell'azienda. Vedi [Regole bloccate](../enterprise/locked-rules/).
- **Accesso unico (SSO), gruppi e ruoli.** Le persone accedono alla dashboard con il loro account
  aziendale tramite OpenID Connect (Microsoft Entra ID, Okta, Google, Keycloak e altri); il provider
  di identità crea, modifica e disattiva i loro account e invia i propri gruppi tramite SCIM 2.0;
  cinque ruoli (Utente, Responsabile di gruppo, Sicurezza, Auditor, Amministratore), assegnati a
  persone o a gruppi, decidono chi vede e chi cambia cosa, nella pagina **Persone e gruppi**; e le
  persone o i gruppi scelti da un amministratore controllano ogni chiave API. Vedi
  [Accesso, gruppi e ruoli](../enterprise/sign-in/).
- **Report, registro amministrativo ed eventi al tuo SIEM.** Il server conta le richieste, i valori
  mascherati e le richieste fermate per gruppo, progetto, agente, chiave API e tipo di valore, mai un
  valore in sé: la pagina **Report** li mostra, con esportazioni CSV e JSON, e la pagina
  **Registro amministrativo** mostra cosa ha fatto l'amministrazione del server. Gli eventi e le
  voci del registro vanno all'HTTP Event Collector di Splunk, a webhook JSON o a syslog su TLS. Un
  evento `stopped` indica il motivo con una delle voci dell'elenco *Perché una richiesta è stata
  fermata* della pagina dei report, `settings-changed` compreso: una regola del SIEM scritta in base
  a quell'elenco lo copre. Vedi [Report e registro amministrativo](../enterprise/reports/) e
  [Eventi al tuo SIEM](../enterprise/siem/).
- **Approvazioni centrali.** Il team di sicurezza dell'azienda decide sulle modifiche che riducono
  la protezione al posto di chi le ha chieste: questa persona vede chi decide e può ritirare la
  modifica, ma non approvarla; le modifiche di una chiave API vanno alle altre persone che la
  controllano. Se l'azienda lo sceglie, il team di sicurezza decide anche sui testi del Revisore
  Live. Un amministratore le attiva con `latet server approvals set`. Vedi
  [Approvazioni centrali](../enterprise/approvals/).
- **Termini sincronizzati.** Il server legge a intervalli regolari gli elenchi di clienti, colleghi
  e nomi in codice dei progetti di un'azienda, da un file o da un indirizzo web (CSV, JSON o YAML),
  da Microsoft Entra ID o da una directory LDAP come Active Directory, e li maschera per ogni persona
  e chiave API che serve, senza che nessuno debba digitarli. LDAP richiede il nuovo extra `ldap`,
  già incluso nell'immagine. Vedi [Sincronizzazione dei termini](../enterprise/term-sync/).
- **Le connessioni di Latet Enterprise, a ogni indirizzo.** Il provider di identità, un output SIEM
  (Splunk, un webhook o syslog), una fonte di termini a un indirizzo web, Microsoft Entra ID e una
  directory LDAP vengono raggiunti all'indirizzo successivo tra quelli controllati dalla risoluzione
  del loro nome quando la connessione al precedente non riesce, come avviene dalla 0.12.1 per la
  destinazione propria di una persona. Una volta stabilita una connessione, non si prova nessun altro
  indirizzo.
- **Cosa mostra dell'edizione un server Community.** `latet server status` chiude la riga di ogni
  istanza con la sua edizione, *Community Edition* o *Enterprise Edition*, e anche le impostazioni
  condivise dell'API di amministrazione riportano `edition`. Quando un server Community rifiuta una
  regola per tutti, spiega che con la Enterprise Edition queste regole sono le direttive
  dell'azienda, impostate con `latet server policy set`, e dice anche come condividere le regole a
  mano.
- **Le risposte di un server ad agenti e programmi, in sandbox per i browser.** Su un server, ogni
  risposta sotto un indirizzo per i modelli (`/u/…`) e ogni risposta dell'API per le applicazioni
  contiene l'header `Content-Security-Policy: default-src 'none'; sandbox`: un browser che ne apre
  una non vi esegue nessuno script e non la tratta mai come una pagina del server. Un cookie
  impostato da una destinazione arriva al client solo per quell'indirizzo e solo se non ha il nome
  di uno dei cookie di Latet, e il `Clear-Site-Data` di una destinazione non viene più inoltrato. I
  client HTTP ignorano il nuovo header.
- **L'immagine del Revisore Live, come esce ora.** Un'immagine in attesa nel Revisore Live viene
  ridisegnata quando i suoi testi vengono mascherati di nuovo mentre attende, dopo una modifica alle
  regole o alla cassaforte, così *Come esce ora* mostra ciò che esce; prima restava l'immagine
  disegnata quando il suo testo era entrato in attesa la prima volta. Un'immagine in attesa ora
  viene anche servita alla dashboard con il tipo reale dei suoi byte, PNG, JPEG, WebP o GIF, mai con
  quello dichiarato dalla sua richiesta, e con una policy di sicurezza che la isola in una sandbox.
- **Test di temporizzazione più stabili.** I due test che misurano quanto ci mette Latet a leggere
  una riga di coppie `key=value` della lunghezza massima di un testo ora verificano che la riga
  intera richieda meno di 30 volte il tempo di un suo decimo: una lettura il cui tempo cresce con la
  lunghezza rientra nel limite, una il cui tempo cresce con il quadrato della lunghezza no,
  qualunque sia la velocità del computer. Su una macchina di CI lenta non falliscono più.
- **Hermes Agent con l'accesso ChatGPT.** Tre sue richieste venivano rifiutate dalla 0.11.0 e ora
  passano, ognuna con la sua forma esatta: una conversazione avviata dalla sua riga di comando o dal
  suo gateway (un id di sessione formato da `local-` e 64 cifre esadecimali), la residenza dei dati di
  un workspace ChatGPT (`x-openai-internal-codex-residency`, due lettere minuscole o `no_constraint`,
  solo sugli indirizzi di ChatGPT) e una conversazione ripresa le cui risposte portano la loro fase
  (`commentary`, `partial_answer` o `final_answer`, solo sui messaggi del modello). Ogni altro valore
  resta rifiutato. Vedi [Hermes Agent](../agents/autonomous-agents/#accesso-con-chatgpt).
- **Un segreto prima di virgolette con escape.** Nell'output di uno strumento che contiene un
  documento JSON, un segreto scritto senza virgolette subito prima di virgolette che il documento
  scrive con un escape (`token=…\"`) veniva imparato insieme alla barra rovesciata, e il suo valore
  fittizio prendeva il posto della barra: il documento non si leggeva più. Ora le barre vengono lette
  come parte delle virgolette: viene mascherato solo il segreto e il documento resta integro.
- **Un token bearer seguito da punti.** I punti dopo un token, dove un testo lo tronca
  (`Bearer <token>...`) o chiude una frase con esso, non vengono più letti come parte del token
  quando ciò che li precede è un token intero e non un segnaposto come `YOUR_API_KEY`: il token
  mantiene il suo unico valore fittizio, e un valore fittizio seguito da `...` non ferma più una
  richiesta.
- **Un nome nella condizione di una chiamata.** Nel codice, `f(access_token=fallback or "")` indica
  una variabile, come già `f(token=fallback)`: non viene più mascherato come segreto. Un valore che
  contiene una cifra viene mascherato come prima.
- **Un segreto scoperto dopo, nella cronologia della conversazione.** Quando un output successivo
  mostra che un valore citato di passaggio in un output precedente è un segreto (un token dopo
  `Bearer`), l'output precedente viene mascherato di nuovo dalla richiesta seguente, una volta sola,
  invece di essere rispedito in chiaro. Il suo testo cambia per il provider, quindi la cache della
  conversazione presso il provider riparte da lì, una volta. Gli altri valori escono ancora come
  erano usciti. Le richieste di Claude Code non sono interessate: Latet le controlla e non le
  riscrive mai.
- **Claude Code 2.1.323.** Ogni sua richiesta veniva rifiutata, con *unknown member in message*, e
  non partiva niente. Ora passano i suoi tre membri nuovi, ciascuno solo come lo invia Claude Code:
  un messaggio di sistema nella conversazione che imposta lo sforzo dal suo turno in poi
  (`output_config` con il solo `effort`), la modifica del contesto che conserva il ragionamento dei
  turni precedenti (`context_management`, `clear_thinking_20251015` con `keep: "all"`) e lo sforzo
  `xhigh`, il suo predefinito e uno dei cinque valori che accetta `--effort`. Lo sforzo `xhigh` passa
  in ogni richiesta all'API di Anthropic. Un'eccezione di richiesta approvata prima per un membro
  sotto `context_management` o per l'`output_config` di un messaggio, o per la `phase` di un messaggio
  nell'API Responses di OpenAI, attende di nuovo l'approvazione: ora Latet legge questi membri con
  regole proprie.
- **Un campo che nessun profilo di richiesta prevede ancora, letto e controllato.** Un agente
  smetteva di funzionare dietro Latet ogni volta che una sua nuova versione aggiungeva un membro alle
  richieste, finché una versione di Latet non nominava quel membro. Ora Latet legge un membro del
  genere per intero, in ogni richiesta, in quelle che si limita a verificare e in quelle che
  riscrive, lo controlla con lo stesso rigore di un testo che maschera, e lo invia così com'è quando
  nulla al suo interno andrebbe mascherato e non indica file, indirizzi, conversazioni salvate né
  modelli: una modalità, un flag, un numero o un breve token passano, e così un oggetto o un elenco
  di questi. Un indirizzo web, un file, un allegato, testo libero dentro un elemento proprio del
  provider, dati codificati o un valore sensibile fermano ancora la richiesta, con le parole di
  prima. Un membro del genere non viene mai mascherato, e il suo nome non viene mai registrato: la
  dashboard elenca *un campo che nessun profilo di richiesta prevede ancora, letto e controllato* tra
  ciò che ha lasciato passare una richiesta, e un valore trovato in uno di essi sotto il tipo *Nuovo
  membro della richiesta*. `unknown_members: refuse` li rifiuta come prima, nelle tue impostazioni o
  nella pagina **Regole**; le impostazioni di un progetto e il `latet.yaml` del suo repository possono
  solo rifiutarli, e con Latet Enterprise le direttive di un'azienda possono bloccare `refuse`.
  `latet doctor` e `latet server status` dicono quale valore è in vigore. Vedi
  [Nuovi membri delle richieste](../getting-started/upgrading-to-0-11/#nuovi-membri-e-nuovi-valori).
- **Lo schema di uno strumento MCP, con il suo nome.** Quando un valore in chiaro nello schema dei
  parametri di uno strumento MCP ferma le richieste di Claude Code, dove il plugin di Latet non può
  mascherarlo, l'errore indica lo strumento e dice cosa fare: lasciar passare il valore se non è
  sensibile, oppure disattivare il server. La dashboard mostra il blocco come *Schema dei parametri
  dello strumento*, con una spiegazione sua. Vedi [Risoluzione dei problemi](../troubleshooting/).
- **CLAUDE.md e il tuo indirizzo e-mail, con Claude Code 2.1.322 e successivi.** In una sessione
  interattiva Claude Code legge il contesto del primo messaggio (i tuoi file CLAUDE.md, la tua
  memoria, il tuo indirizzo e-mail) prima di avviare il plugin di Latet, e tiene quella risposta per
  tutta la conversazione. Il plugin allora lo tratteneva, perché non sapeva ancora dove vanno le
  richieste, e Claude lavorava tutta la sessione senza; non partiva niente in chiaro. Ora il plugin
  lo fa rileggere a Claude Code appena lo sa, e il primo messaggio lo porta mascherato. Con
  `claude -p`, il contesto degli hook SessionStart, che arrivava mentre il plugin si stava ancora
  avviando, lo attende qualche secondo invece di essere trattenuto.
- **La connessione di Claude Code all'avvio.** All'avvio Claude Code apre la sua connessione con una
  chiamata `HEAD` a `/api/hello`, senza corpo e senza credenziali, e non ne legge la risposta. Latet
  la rifiutava, perché nessun profilo la nominava: non veniva inviato niente, ma ogni avvio lasciava
  in *Sessioni* una richiesta bloccata, mostrata come `/other`, e `latet doctor` la elencava tra le
  chiamate che nessun profilo copre. Ora passa così come è arrivata, con un profilo suo,
  `anthropic.hello.1`: solo come `HEAD`, solo verso la destinazione di Anthropic, senza parametri di
  query né corpo, e solo con gli header che un profilo nomina.
- **Un segreto fatto di una parola e di soli segni.** Un segreto fatto di una parola seguita da soli
  segni, come un token bearer (`Bearer abcdefghijk.........`, `Bearer abc---------`) o un valore
  dopo `token =`, non poteva avere nessun valore fittizio: Latet prendeva la parola per un prefisso
  pubblico, come lo è `sk-ant-`, e la teneva insieme ai segni, così che l'unico valore fittizio del
  segreto era il segreto stesso. La richiesta veniva rifiutata, come ogni richiesta successiva della
  stessa conversazione; non veniva inviato niente. Ora le sue lettere vengono sostituite, come
  quelle di ogni segreto.
- **Un indirizzo e le parole intorno.** Quando il modello dei nomi non era sicuro che la città
  facesse parte di un indirizzo come `via Garibaldi 12 a Bologna`, la via finiva sulla parola prima
  della città, e il valore fittizio della via si portava dietro quella parola
  (`via Mariani 90 p Bologna`). All'inizio di una frase, le parole prima della via
  (`Abito in via Garibaldi 12`) venivano mascherate con lei. Ora la via viene mascherata da sola, e
  le parole intorno restano come sono.
- **Il valore fittizio di un segreto tiene solo il prefisso del fornitore.** Il valore fittizio di un
  segreto teneva fino a 24 lettere, cifre e separatori dall'inizio del valore. In un token la cui
  parte casuale contiene `-`, `_` o `.`, arrivava dentro la parte casuale, e in un valore assegnato a
  un nome (`my-company-prod-…`) teneva le parole del valore: quei caratteri arrivavano al provider
  dentro il valore fittizio. Ora un valore fittizio tiene solo il prefisso che il fornitore mette
  davanti a ogni chiave del suo tipo (`ghp_`, `sk-ant-api03-`, `AKIA`, e il `latet_pat_` di Latet), e
  ogni altra lettera e cifra viene estratta di nuovo; un segreto di qualsiasi altro tipo non tiene
  nessuna delle sue lettere e cifre, solo i suoi segni (`-`, `_`, `.`) al loro posto. Un valore
  fittizio estraeva anche una cifra dove il valore ha una cifra, una maiuscola dove ha una maiuscola e
  una minuscola dove ha una minuscola, così mostrava in quali posizioni una password come
  `Summertime2024`, o una chiave, ha una cifra, una maiuscola o una minuscola. Ora ogni tratto di
  lettere e cifre tra segni viene estratto, in ogni posizione, fra tutti i tipi di carattere che
  contiene: un tratto di cifre esadecimali fra tutte e sedici (`9f2c4e…`), `Summertime2024` fra tutte
  le 62 lettere e cifre; un tuo riconoscitore con `class: secret` mantiene la forma che documenta
  (`surrogate: shape`: lo stesso tipo di carattere in ogni posizione). Un valore fittizio già nella
  tua cassaforte resta com'è, così che una
  conversazione in corso vede lo stesso valore fittizio; solo un valore tolto con *Dimentica* riceve
  un valore fittizio del nuovo tipo quando ricompare.
- **La porta di Latet, riservata su Windows.** Hyper-V, WSL e Docker riservano blocchi di porte a
  ogni avvio di Windows, dentro l'intervallo di porte dinamiche di Windows; dove un programma ha
  abbassato quell'intervallo sotto 49152, un blocco può prendere la porta 5283. Il daemon allora non
  poteva avviarsi fino al riavvio successivo, e il consiglio che dava Latet, `latet global-install`,
  non serviva quando lo stesso blocco occupava anche le sue porte di ripiego. Il nuovo comando
  `latet reserve-port` riserva la porta di Latet con una sola conferma di un amministratore, così che
  Windows non possa più prenderla; dove Windows la occupa già, sposta Latet su una porta libera,
  insieme agli agenti che `latet global-install` ha configurato, e riserva quella. Chiede prima di
  cambiare qualsiasi cosa, un agente non può eseguirlo, e `latet reserve-port --remove` libera le
  porte che ha riservato. L'installer per Windows lo propone alla fine dove Windows può prendere la
  porta; `latet start`, `latet claude` e gli altri wrapper lo nominano dove Windows occupa la porta;
  `latet doctor` lo nomina anche lui, con un errore dove Windows occupa la porta e un avviso dove
  Windows può prenderla; e `latet global-uninstall` propone di liberare le porte riservate.
  `latet global-install` ora cerca una porta libera oltre quelle che Windows occupa, non più solo da
  5284 a 5335, e una porta che sta solo in un'esclusione di porte di un amministratore o in un
  intervallo IPv6 non viene più presa per una che Windows occupa. Vedi
  [La porta 5283 è già in uso](../troubleshooting/#la-porta-5283-è-già-in-uso).
- **I segreti nelle sessioni salvate dei tuoi agenti.** Il nuovo `latet leak` legge le sessioni che
  Claude Code, Codex, OpenCode, Copilot CLI, Gemini CLI, Qwen Code e Hermes Agent hanno salvato su
  questo computer, con i rilevatori di Latet, ed elenca i segreti che contengono in tre elenchi: in
  chiaro, senza segno che Latet li abbia sostituiti, quindi forse arrivati al provider del modello;
  sostituiti da Latet, il cui valore fittizio è uscito al loro posto; e oscurati. Un segreto mostra
  il suo tipo, un indizio che tiene solo il prefisso pubblico del suo fornitore (`ghp_…`), gli
  agenti, le sessioni, le cartelle e le date, mai il suo valore; le chiavi di un fornitore, da
  cambiare per prime, stanno in testa. Non modifica niente e non ha bisogno della rete, e la
  cassaforte di Latet non ne impara nulla. Vedi [Segreti nelle sessioni salvate](../concepts/leaks/).
- **Le versioni tedesca, francese, italiana e spagnola, rilette.** La documentazione e la dashboard
  in tedesco, francese, italiano e spagnolo sono state rilette frase per frase, confrontandole con
  l'inglese. Dove dicevano qualcosa di diverso, di meno o di più, sono state corrette, insieme ai
  termini e alle formulazioni.
- **La ricerca della documentazione in italiano, tedesco e francese.** Nella documentazione in
  italiano, tedesco e francese la ricerca rispondeva in inglese (*17 results for eccezione*):
  Starlight dà alla ricerca le sue parole solo in spagnolo, e le traduzioni di Pagefind non arrivano
  mai a una pagina costruita in questo modo. Ora risponde nella lingua della pagina
  (*17 risultati per eccezione*).
- **Dipendenze.** L'extra `server` include PyJWT, che verifica il token ID di un accesso aziendale;
  il nuovo extra `ldap` installa ldap3 e pyasn1, per la sincronizzazione dei termini da LDAP; e
  httpcore, che arrivava già con httpx, diventa una dipendenza diretta. Gli avvisi di terze parti li
  elencano.
- **Aggiornare.**
  - **Un server: le tabelle cambiano.** La 0.15.0 aggiunge le tabelle della Enterprise Edition al
    database di ogni server, vuote e inutilizzate senza una licenza, quindi le istanze non si possono
    sostituire una alla volta. Fai una copia del database con `pg_dump` ed esegui
    `latet server migrate --check` con la 0.15.0, che segnala che le tabelle cambiano; poi ferma ogni
    istanza, esegui `latet server migrate` una sola volta con la 0.15.0 e avvia le istanze con la
    nuova versione, come mostra
    [Gestione del server](../concepts/server-operations/#aggiornare-e-aggiungere-istanze).
    Nell'esempio Compose, `ghcr.io/latet-ai/latet:latest` ora è la 0.15.0: scaricarla richiede gli
    stessi passaggi. Tra le sue migrazioni c'è la 018 (`server_notes`), dove il server annota di
    aver registrato il nuovo valore predefinito per i nuovi membri delle richieste, qui sotto:
    `latet server migrate` la applica con le altre. Per tornare indietro, ripristina la copia e avvia
    la 0.12.1.
  - **Un computer:** `latet upgrade` (in Docker, `docker compose pull` e poi `docker compose up -d`),
    e nient'altro: la Enterprise Edition riguarda solo i server.
  - **Senza una licenza la Enterprise Edition non cambia nulla:** nessuna pagina Enterprise e
    nessuna impostazione Enterprise. Uno script che legge `latet server status` trova l'edizione
    alla fine della riga di ogni istanza.
  - **Nuovi membri delle richieste: ogni installazione, server compresi, passa a `check`; imposta
    `refuse` per mantenere il rifiuto di oggi.** Dalla 0.15.0 un membro di una richiesta che nessun
    profilo di richiesta nomina ancora viene letto e controllato, non più rifiutato, senza
    un'approvazione. Per mantenere il rifiuto, imposta `unknown_members: refuse`: in `config.yaml`
    su un computer, nelle impostazioni di una persona o di una chiave API su un server, o per tutti
    nelle direttive dell'azienda con Latet Enterprise. Su un computer `latet doctor` lo dice finché
    `config.yaml` non ha questa chiave; `latet server status` dice il valore del server su una riga
    a sé, il primo avvio della 0.15.0 di un server scrive una voce `setting.defaulted` nel registro
    amministrativo, e un'approvazione che riporta le impostazioni da `refuse` a `check` scrive
    `setting.loosened`.
  - **Per provare Latet Enterprise:** chiedi una prova a [info@latet.ai](mailto:info@latet.ai) e,
    per la sincronizzazione dei termini da LDAP, installa l'extra `ldap`.
  - **Le parole delle chiavi non vengono rifatte:** la 0.15.0 non rifà le parole di nessuna chiave
    API.

## 0.12.1 (2026-11-09)

- **Una destinazione raggiunta ai suoi altri indirizzi.** Su un server, una destinazione propria di
  una persona il cui nome ha più indirizzi viene raggiunta al successivo, nell'ordine dato dal
  sistema, quando la connessione al primo viene rifiutata o non riesce in tempo, prima che parta
  qualcosa della richiesta. Un sistema può dare per primo l'indirizzo IPv6 di un nome (Windows lo fa
  per `localhost`), e un provider che risponde solo al suo indirizzo IPv4 viene allora raggiunto lì;
  una connessione ancora aperta a uno di essi viene usata per prima, così, finché quella connessione
  resta aperta, un indirizzo che rifiuta costa il suo tempo una volta sola. Si provano solo gli
  indirizzi controllati in quella stessa risoluzione, otto al massimo, nel tempo che ha una
  connessione; una richiesta che ne ha raggiunto uno non viene mai inviata a un altro, e un nome con
  un qualsiasi indirizzo dentro la rete del server viene ancora rifiutato.
- **Un ripristino rifiutato mentre cambiano le impostazioni non viene più registrato.** Un
  ripristino tramite l'API delle applicazioni veniva rifiutato (`503`, *send it again*) quando le
  impostazioni della chiave cominciavano a essere applicate mentre se ne preparava la risposta. Non
  restituiva nulla, ma lasciava comunque una voce `apps.unmasked` nel registro amministrativo, e il
  suo nuovo tentativo ne lasciava una seconda. Un ripristino rifiutato al suo arrivo, con le
  impostazioni già in corso di applicazione, non ne lasciava. Ora la voce viene scritta solo per un
  ripristino che riceve risposta, così ogni voce è un ripristino che ha restituito i suoi testi.
  Un'analisi, un mascheramento o un ripristino rifiutati mentre se ne preparava la risposta non
  vengono più contati nemmeno in `latet_apps_texts_total` e `latet_apps_values_total`.

## 0.12.0 (2026-11-09)

- **Una richiesta le cui impostazioni cambiano prima che parta.** Una richiesta le cui impostazioni
  cambiano tra la sua decisione e il suo invio viene rifiutata come una le cui impostazioni sono
  cambiate mentre veniva preparata: al suo agente viene detto di inviarla di nuovo e la cronologia
  registra un rifiuto, dove prima riceveva un `500` *Latet could not send this request as it was
  decided* ed era registrata come uno scambio. Una richiesta preparata e inviata mentre un salvataggio
  è ancora in corso di applicazione non parte più con le impostazioni applicate a metà: viene
  preparata di nuovo quando sono tutte al loro posto, o rifiutata allo stesso modo. Un salvataggio
  che non riesce a metà rimette le impostazioni che c'erano prima; se nemmeno quelle tornano, ogni
  richiesta viene rifiutata allo stesso modo finché un salvataggio successivo non riesce o Latet non
  riparte.
- **Nuove intestazioni di Claude Code.** In una richiesta che Latet si limita a verificare (Claude
  Code, Bedrock, Vertex), un'intestazione `anthropic-*` che nessun profilo nomina ancora, o un valore
  di `anthropic-beta` di forma nuova, passa una volta letta dal controllo finale, indicata come *solo
  controllato*, come già accade per un membro nuovo del corpo che contiene testo; una nuova
  intestazione `x-claude-code-*` viene tolta e contata. Claude Code continua a funzionare con una
  versione che ne aggiunge una prima che Latet la nomini. Un segreto o un tuo valore in una di queste
  intestazioni viene ancora rifiutato.
- **Aggiornare un server dalla 0.10.** Calcolare le impronte di una cassaforte conservata dalla 0.10
  non occupa più una delle due costruzioni di indice di un'istanza: gli indici delle altre identità
  vengono costruiti nel frattempo, e solo le identità le cui impronte non sono ancora tutte
  calcolate ricevono risposta dalla ricerca in PostgreSQL, come dicono i passaggi
  dell'aggiornamento.
- **Python 3.14.** Latet funziona anche con Python 3.14, su cui è testato come sulla 3.12 e sulla
  3.13. Una nuova installazione su un computer senza Python riceve la 3.14; `latet upgrade` porta alla
  3.14 un Latet già installato solo dove una 3.14 c'è già.

## 0.11.1 (2026-11-06)

- **Le intestazioni di suggerimento di Claude Code.** Quando Claude Code è impostato per inviare le
  sue intestazioni di suggerimento per i gateway (`CLAUDE_CODE_GATEWAY_HINT_HEADERS=1`), non viene
  più rifiutato dopo una compattazione o una chiamata a uno strumento: `x-claude-code-compaction` e
  `x-claude-code-context-compacted` passano, limitate ai loro tre valori, e
  `x-claude-code-prev-tool-durations`, che nomina gli strumenti eseguiti, viene tolta e contata, come
  gli id dei suoi subagenti.
- **Una richiesta inviata mentre le impostazioni cambiano.** Una richiesta preparata mentre le sue
  impostazioni venivano applicate di nuovo (un salvataggio, o su un server una modifica condivisa)
  viene preparata di nuovo con quelle nuove, come Latet faceva già quando cambiavano solo le regole,
  invece di essere rifiutata con *could not account for every part of this request*. Una richiesta
  la cui rotta è cambiata nel frattempo, o le cui impostazioni sono cambiate dopo che è stata
  preparata, continua a non essere inviata, e al suo agente viene detto che le impostazioni sono
  cambiate e di inviarla di nuovo; la cronologia, il log e la dashboard dicono lo stesso, con un
  motivo tutto suo.
- **Una risposta inviata per intero viene registrata per intero.** Una risposta in streaming arrivata
  per intero al suo client viene registrata per intero anche quando il client chiude la connessione
  subito dopo, come già accadeva per un turno WebSocket; prima la cronologia la mostrava come un
  errore, senza il suo testo.
- **Un WebSocket rifiutato dal provider è nella cronologia.** Un WebSocket il cui handshake il provider
  rifiuta (`401`, `403`) o reindirizza, o il cui provider non si raggiunge, viene registrato nella
  cronologia come la stessa risposta via HTTP; prima non lasciava traccia.
- **L'indice delle eccezioni delle richieste sul server.** Uno spazio costruito su più worker o istanze
  insieme non riscrive più ogni volta l'indice delle eccezioni delle richieste dell'identità: viene
  scritto solo quando è cambiato, da uno alla volta, così il log non avverte più che non è stato
  scritto e `latet server status` non elenca mai un'eccezione revocata nel frattempo.
- **Una rotta scomparsa tra due tentativi AWS.** Quando una rotta di Bedrock viene tolta tra i due
  tentativi AWS di una richiesta (al primo è stato risposto con un token scaduto), all'agente viene
  detto che non è stato inviato nessun altro tentativo e che il primo potrebbe essere arrivato,
  invece del solo *no upstream for this path*.
- **Chi ha approvato un'eccezione di richiesta.** Un'eccezione approvata il cui `issuer` (chi l'ha
  approvata) è stato cambiato a mano attende di nuovo l'approvazione, anche se è stata anticipata
  pure la sua ora di approvazione; prima, quell'ora anticipata la lasciava in vigore con il nuovo
  `issuer`.

## 0.11.0 (2026-11-05)

Latet 0.11.0 blocca per impostazione predefinita le richieste quando una parte del percorso, dei
parametri di query, delle intestazioni o del corpo non è né ispezionata né autorizzata esplicitamente.
Un corpo vuoto non basta per consentire una richiesta. Le credenziali necessarie del provider e i
componenti firmati vengono preservati secondo le regole definite. Prima dell'aggiornamento, verifica
le rotte e le eccezioni circoscritte: le chiamate prima inviate senza ispezione potrebbero essere
bloccate. La dashboard indica le parti non ispezionate consentite esplicitamente. Un rifiuto dice
all'agente che non è stato inviato niente solo quando niente è partito: quando un secondo tentativo
viene rifiutato dopo che un primo ha raggiunto il provider, all'agente viene detto che non è stato
inviato nessun altro tentativo e che il primo potrebbe essere arrivato.
[Passare alla 0.11](../getting-started/upgrading-to-0-11/) dice cosa controllare prima, e
`latet doctor` elenca ciò che si fermerà.

- **Lo stesso su un computer e su un server.** Un computer ora rifiuta ciò che un server Latet
  rifiutava: una richiesta di cui Latet non legge il corpo, contenuti in una forma che non legge, un
  frame WebSocket che non è un turno. Anche su un computer vengono controllate le definizioni degli
  strumenti di Claude Code. Su un computer il corpo di una richiesta ha un limite di 32 MiB.
- **Chiamate senza corpo.** L'elenco dei modelli e la lettura di un modello passano su ogni provider
  che Latet conosce, compresi i profili di inferenza di Bedrock, e i loro parametri di query vengono
  letti. Ogni altra chiamata viene rifiutata, senza nominare nessuna tua rotta: file, upload, batch,
  audio, generazione di immagini, moderazione, una risposta salvata, le letture di una cache di
  Gemini.
- **Intestazioni e parametri di query.** Ognuno è letto con una regola propria. Un'intestazione che
  nessun profilo nomina viene rifiutata, e il suo nome viene detto solo all'agente. Le intestazioni
  di telemetria e di tracing degli SDK (`x-stainless-*`, `traceparent`, `amz-sdk-*` dell'SDK di AWS,
  `x-goog-api-client`), gli id dei subagenti di Claude Code e i valori che copia dal suo ambiente
  (`x-claude-code-agent-id`, `x-claude-remote-session-id`...), e `x-codex-turn-metadata` e
  `x-openai-subagent` di Codex vengono tolti e contati nella dashboard, e un `401` o un `403` che
  segue lo dice ([l'elenco](../getting-started/upgrading-to-0-11/#gli-header-che-latet-toglie)). In una richiesta che Latet si limita a verificare, il corpo
  esce comunque byte per byte. Un corpo di richiesta compresso esce compresso di nuovo da ciò che
  Latet ha letto, mai così come è arrivato, così il nome di file della sua intestazione gzip o i byte
  dopo i suoi dati compressi non arrivano mai al provider; in una richiesta che Latet si limita a
  verificare, un corpo compresso viene rifiutato, con parole che dicono di inviarlo non compresso.
  Un parametro di query che nessun profilo nomina viene rifiutato, e il
  suo nome viene detto solo all'agente. Una richiesta rifiutata per un'intestazione, un parametro di
  query o il suo percorso finisce nella cronologia con quella categoria, senza intestazioni; un
  WebSocket rifiutato così viene chiuso con il codice 1008 e un motivo che dice lo stesso. Le
  intestazioni che imposti per un agente (`ANTHROPIC_CUSTOM_HEADERS`, `http_headers` di Codex,
  `COPILOT_PROVIDER_HEADERS`) vengono rifiutate finché un'eccezione non le nomina.
- **Ogni membro del corpo.** Un membro che nessun profilo nomina viene rifiutato, dicendo dove si
  trova, mai il suo nome; in una richiesta che Latet si limita a verificare (Claude Code, Bedrock, Vertex), un
  membro nuovo che contiene testo passa una volta verificato, mostrato come *solo controllato*.
  `client_metadata` di Codex viene tolto prima che la richiesta sia mascherata. Gli id dei modelli
  passano nelle forme documentate dai loro provider; un ARN di Bedrock, un progetto di Vertex, il nome
  di un modello proprio di un gateway o una `api-version` vanno prima elencati in `request_resources`.
  Su OpenRouter un modello passa come `anthropic/`, `openai/` o `google/` seguito da un modello di
  quel provider, oppure come `openrouter/auto`; anche il modello di un altro provider va prima
  elencato lì.
- **Ciò che il provider ha restituito.** Le firme del ragionamento, il ragionamento cifrato, le
  compattazioni e i risultati delle ricerche web passano quando Latet li ha visti arrivare dal
  provider in quella conversazione, su qualsiasi istanza di un server; dopo un riavvio del daemon di
  un computer, una regola integrata lascia passare i campi cifrati del provider stesso, solo nei turni
  del modello e solo verso l'indirizzo del provider. Una conversazione attraverso un gateway aziendale
  che inoltra le firme del ragionamento viene rifiutata dopo un riavvio.
- **Strumenti e codice di Gemini.** Il codice che Google esegue per il modello e ciò che quel codice
  ha stampato, e gli input e gli output degli strumenti integrati di Google (Google Search, contesto
  URL, Maps, File Search), vengono ora mascherati, come la chiamata di una funzione e il suo
  risultato; la 0.10 li lasciava come erano stati scritti. Il ragionamento del modello resta ancora
  come l'ha scritto.
- **Immagini e documenti.** Una richiesta con un'immagine viene inviata solo dopo che Latet ne ha
  letto il testo: senza il riconoscimento del testo, o con `ocr: off`, viene rifiutata con parole che
  nominano `latet ocr install`. `images: allow` non invia più un'immagine che Latet non ha letto, e
  documenti, audio e immagini indicate dal loro indirizzo vengono rifiutati. In una richiesta che
  Latet si limita a verificare, ogni byte di un'immagine deve trovare la sua spiegazione: la posizione di una
  foto, le note del produttore di una fotocamera, una miniatura, una seconda immagine e il video di una
  foto animata vengono rifiutati, con il modo di toglierli, e un'immagine WebP originale viene
  rifiutata; i codici QR non vengono decodificati. Le richieste che Latet riscrive inviano le immagini
  riscritte, senza metadati.
  Su un server il cui riconoscimento del testo non è disponibile (non è riuscito a caricarsi),
  `latet_ocr_unread_total{reason="unavailable"}` conta una volta ogni richiesta o turno WebSocket
  rifiutato, quante che siano le immagini che porta.
- **Un progetto in cui Latet è disattivato non invia niente.** Le sue richieste vengono rifiutate, via
  HTTP e via WebSocket, con parole che dicono come riattivare Latet lì o raggiungere direttamente il
  provider. `latet project off` e l'interruttore della dashboard lo dicono prima.
  `latet serve --passthrough` non esiste più: l'opzione nascosta esce con un messaggio.
- **Progetti attendibili e dichiarati.** Una cartella che una richiesta nomina (`x-latet-project`, la
  cartella di lavoro che scrivono Codex, OpenCode e Gemini CLI) aggiunge solo protezione: gli
  allentamenti e le eccezioni di richiesta del suo progetto non si applicano, e un progetto dichiarato
  che è disattivato viene rifiutato. Un progetto è attendibile grazie al legame del plugin di Claude
  Code, che finisce dopo 30 minuti senza chiamate, o grazie a una chiave di avvio. Le chiamate di
  Claude Code prima della prima chiamata del plugin vengono decise con le tue regole soltanto.
- **Chiavi di avvio.** `latet claude`, `latet codex`, `latet opencode`, `latet gemini` e
  `latet copilot` danno all'agente una chiave segreta di quell'avvio, nella sua impostazione delle
  intestazioni, che Latet verifica e toglie; Codex sui suoi provider integrati, Codex prima della
  0.115, OpenCode prima della 1.19.5, Gemini CLI in modalità ACP, Copilot CLI fuori da Chat
  Completions e `latet run` non ne passano nessuna, e il comando che li
  avvia lo dice in una frase. Una chiave attiva nell'output di uno strumento viene mascherata come il token di
  Latet. La dashboard mostra per ogni richiesta se il progetto era attendibile o dichiarato, e il suo
  avvio: *Avviato da Latet, chiave verificata*, *Avviato da Latet, chiave mancante*, *Collegato dal
  plugin di Claude Code* o *Non avviato da Latet*; `latet doctor` nomina gli agenti visti senza la
  loro chiave, e un Codex, un OpenCode o un Gemini CLI troppo vecchio per portarne una.
- **Eccezioni di richiesta.** `request_exceptions` nomina esattamente ciò che lascia passare
  (un'intestazione, un parametro di query o un membro del corpo, su una destinazione e un profilo di
  richiesta), per ogni tua richiesta o, con un legame attendibile, per un progetto. Ognuna attende la
  tua approvazione, dura 30 giorni per impostazione predefinita e 90 al massimo, con un avviso sette
  giorni prima della fine, oppure è resa permanente di proposito, segnata come tale ed elencata da
  `latet doctor` e da `latet server status`. Una revisione di un profilo che cambia ciò che una nomina
  la sospende finché non la approvi di nuovo. Nella 0.11.0 nessuna eccezione si applica a un
  WebSocket, o a un membro del corpo dentro un elemento del provider o nella sorgente di un'immagine,
  e nessuna nomina un'intera rotta: lì la dashboard non ne propone nessuna. Con la cronologia disattivata, le richieste che ognuna
  ha lasciato passare vengono contate in memoria, e sommate tra le istanze di un server. Un server
  tiene in PostgreSQL un indice delle eccezioni approvate di ogni persona, che `latet server status`
  legge: solo id, tipi di ambito, fini e stati, mai ciò che un'eccezione indica né la sua descrizione.
- **Copertura visibile.** Ogni scambio nella dashboard dice come è stata coperta la sua richiesta:
  bloccata, ogni parte letta, o lasciata passare da una regola o da un'eccezione indicata, con le
  intestazioni e i membri che il suo profilo ha tolto e il suo profilo di richiesta. Uno scambio
  registrato prima della 0.11 non viene mai mostrato come verificato: dice *Registrata da una
  versione precedente di Latet. Non è registrato quanto di questa richiesta abbia letto, quindi non
  risulta verificata.* Né lo è uno che ha lasciato passare una parte senza leggerla, o un controllo
  del plugin di Claude Code.
- **Cosa conservano i log.** I log, i metadati della cronologia e le registrazioni delle decisioni di
  un server conservano categorie fisse e schemi di rotta, mai il nome di un'intestazione o di uno
  strumento, un valore o il percorso di una richiesta così come è stato inviato.
- `latet doctor`, e il primo avvio del daemon con la 0.11 nel suo log, elencano per tipo e per numero
  ciò che la 0.11 ferma e la 0.10 inviava: i progetti in cui Latet è disattivato, il riconoscimento
  del testo non installato o disattivato, `--passthrough` in una voce che avvia Latet, e le chiamate
  della tua cronologia che nessun profilo copre.

- Le cartelle dei progetti nelle tue impostazioni vengono salvate in forma canonica: barre rovesciate
  e lettera di unità maiuscola su Windows, e nessun separatore finale (`C:/work/shop/` viene salvata
  come `C:\work\shop`). L'id di ogni progetto non cambia, e nemmeno le impostazioni che vi si
  applicano.

- La cassaforte di una persona su un server viene tenuta tutta in memoria quando, al momento in cui
  il suo spazio viene costruito, contiene 35.000 valori o meno (circa 1,6 KB per valore su ogni
  istanza e ogni worker che serve la persona, contati nella memoria dello spazio): i testi della
  persona vengono mascherati senza chiedere i loro valori a PostgreSQL, circa due volte più in fretta
  che cercandoli. Oltre i 35.000 valori lo spazio di una persona tiene in memoria i valori che la
  persona ha usato per ultimi (`key_working_values`) e trova ogni altro in PostgreSQL, come fa quello
  di una chiave API: lo spazio di una persona da 200.000 valori occupa 24 MB, dove quello della 0.10.0
  ne occupava 495. In entrambi i casi ogni richiesta chiede prima a PostgreSQL cosa hanno cambiato
  le altre istanze, così un valore tenuto o dimenticato su un'istanza viene visto dalla richiesta
  successiva su qualsiasi altra ([Gestione del server](../concepts/server-operations/)).
- **Un server maschera più in fretta.** I rilevatori passano meno pattern su ogni testo, i testi di
  una chiamata dell'API per le applicazioni vengono letti insieme, e un'istanza trova i valori di una
  chiave API o di una persona attraverso impronte delle parole della sua cassaforte tenute in memoria
  (circa 15 MB per un milione di valori), chiedendo a PostgreSQL solo le parole che possono essere un
  valore o un valore fittizio. Misurato su un'istanza sul computer della documentazione, una chiave API
  da 200.000 valori maschera 871 righe di log al secondo e ne ripristina 2.960, dove la 0.10.0,
  misurata allo stesso modo, ne mascherava 350 e ne ripristinava 2.114; una da 1.000.000 di valori 773
  e 2.967, contro 304 e 2.014; una chiave nuova ne maschera 191, contro 153. L'obiettivo di 1.000
  righe al secondo a quelle dimensioni non è raggiunto ([Quanto è veloce](../applications/#quanto-è-veloce)).
- **L'aggiornamento ferma il server una volta.** La 0.11 aggiunge a ogni riga di parola di una cassaforte un
  posto per la sua impronta e per il conteggio della modifica che l'ha scritta per ultima: ferma ogni istanza e
  worker, esegui `latet server migrate` una volta e avviali con la 0.11. Una cassaforte conservata dalla 0.10
  riceve le sue impronte dopo il riavvio, in background, una volta, un'istanza alla volta, mentre le sue
  richieste e chiamate ricevono risposta attraverso la ricerca in PostgreSQL, più lentamente, nessuna rifiutata;
  poi ogni istanza costruisce il suo indice delle impronte, in 1,5 secondi per 1.000.000 di valori ([Aggiornare
  un server](../applications/#aggiornare-un-server)).
- `latet server migrate`, e `latet server init` su tabelle per cui è dovuta una migrazione, non
  cambiano nulla finché un'istanza del server è attiva, della 0.10 o della 0.11, o finché Valkey non
  risponde: dicono quante istanze sono attive e di quale versione, ed escono con 2. Un'istanza della
  0.10 conta come attiva per 30 secondi dopo il suo arresto. Una volta applicate le migrazioni
  chiedono di nuovo, e quando un'istanza è diventata attiva nel frattempo lo dicono ed escono con un
  errore (`migrate` 1, `init` 2): un'istanza della 0.10 lasciata in funzione sulle tabelle della 0.11
  continuerebbe a servire richieste senza leggerle come fa la 0.11.
- `latet server status` elenca un'istanza di Latet 0.10 ancora attiva accanto a quelle della 0.11,
  con il suo id, come Latet 0.10 o precedente, e dice quando il suo elenco è stato tagliato al suo
  limite (`instances: the list is partial, cut at its bound: an instance may be alive and not
  listed`, e `instances_whole` false nella sua risposta).
- **Leggere ogni parte di una richiesta costa tempo.** Misurato su un'istanza, come mediana, rispetto
  alla stessa versione senza quella lettura: una piccola richiesta di chat richiede circa 1 ms in più
  su un computer (2,02 ms contro 0,94) e su un server (6,99 ms contro 5,95); una richiesta da 4.000
  slot richiede 3,8 volte tanto su un computer (362 ms contro 96) e 1,4 volte su un server; una
  richiesta di 500 testi già mascherati e uno nuovo 2,8 volte su un computer (36 ms contro 13) e 1,16
  volte su un server.
- `latet server run --workers N` (o l'impostazione `workers`) esegue N istanze del server su una macchina, sulla
  stessa porta, ciascuna un processo a sé, perché un server usi più dei suoi core. Su Linux ogni worker ascolta
  sulla porta con un socket suo, e il kernel distribuisce le nuove connessioni tra di loro secondo un hash degli
  indirizzi e delle porte di ciascuna connessione: molte connessioni si distribuiscono in modo uniforme, poche
  connessioni di lunga durata, come quelle di un bilanciatore di carico, possono comunque finire in modo
  disuguale. Il processo che avvia i worker tiene la porta per tutto il tempo, e solo i programmi che girano con
  l'utente del server possono ascoltare lì accanto a loro, quindi quell'utente esegue soltanto Latet. Misurato
  su Linux attraverso l'API per le applicazioni, otto worker mascherano 6,28 volte quanto ne maschera uno e
  ripristinano 5,21 volte, e ognuno occupa da 185 a 227 MB con lo spazio di una chiave API da 200.000 valori.
  Più worker vengono rifiutati su Windows, e su macOS condividono un socket ([Gestione del
  server](../concepts/server-operations/), Più istanze su una macchina).
- Corretto: `latet upgrade` nominava, in ciò che installava, solo il rilevamento dei nomi e il testo
  nelle immagini, e uv, che installa uno strumento con esattamente gli extra che il suo requisito
  nomina, toglieva gli altri: un server installato con `latet[server]` che veniva aggiornato perdeva
  psycopg e redis, e `latet server run` allora rifiutava di avviarsi. L'aggiornamento ora nomina ogni
  extra che ha il Latet installato, come li elenca il registro di uv della sua installazione (dove
  quel registro manca o non si può leggere, ogni extra i cui pacchetti sono tutti installati), accanto
  al rilevamento dei nomi e al testo nelle immagini; dove quei due non si possono installare, gli
  altri extra restano. Li conservano anche `--to` e la finestra dell'aggiornamento su Windows, e così
  gli installer, eseguiti di nuovo su un Latet installato con altri extra, come li elenca uv (un uv
  troppo vecchio per elencarli non ne dà nessuno, come prima).

  Un aggiornamento esegue il codice della versione installata, quindi un Latet fino alla 0.10.4 nomina
  ancora solo il rilevamento dei nomi e il testo nelle immagini quando passa a questa versione. Un
  server alla 0.10.4 o precedente prende quindi questa versione una volta per un'altra via: il comando
  con cui è stato installato, che nomina `server` e le sue cartelle `UV_*`, oppure l'installer
  scaricato di nuovo da GitHub ed eseguito con quelle variabili. Un server il cui aggiornamento ha già
  tolto `server` lo riottiene con quel comando ([Gestione del server](../concepts/server-operations/),
  Aggiornare un Latet installato come servizio di sistema). Dove l'extra manca, `latet server run` ora
  dà quel comando con dentro gli altri extra, e `latet upgrade` e la Risoluzione dei problemi dicono
  quali extra nomina `LATET_SOURCE` per un'installazione a mano.
- Corretto: `latet upgrade` installava nella cartella degli strumenti di uv, qualunque fosse la
  cartella del Latet in esecuzione: un server installato con un suo `UV_TOOL_DIR`, come dice Gestione
  del server, non veniva mai aggiornato, e un secondo Latet veniva installato e avviato nella cartella
  home dell'account che eseguiva il comando. `latet upgrade` ora si ferma lì prima di cambiare
  qualsiasi cosa, e stampa il comando da eseguire invece, con le cartelle che ha trovato. Gestione del
  server ha una nuova sezione sull'aggiornamento di un Latet installato come servizio di sistema, e
  Installazione vi rimanda un server.

## 0.10.4 (2026-11-04)

- Corretto: su Windows, il rilevamento locale dei nomi poteva smettere di trovare nomi quando Latet
  girava dentro un'app installata come pacchetto, come l'app desktop di Claude. Windows tiene i file
  di un'app così in una cartella dell'app stessa
  (`...\Packages\Claude_...\LocalCache\Local\latet`) e li mostra al posto solito, quindi la cartella
  del modello dei nomi poteva trovarsi al posto solito mentre i suoi file erano nella cartella
  dell'app, anche quando ci si arrivava attraverso un collegamento al posto solito. ONNX Runtime,
  dalla versione 1.24 in poi (un'installazione riceve ora la 1.30.0), rifiutava allora di caricare
  il modello ("External data path escapes model directory"), e le richieste proseguivano con i nomi
  lasciati in chiaro: solo il log del daemon diceva che il modello locale dei nomi non si poteva
  caricare. Latet ora apre il modello dal posto in cui si trova davvero il suo file, e i nomi
  vengono di nuovo trovati. In tutti gli altri casi il modello si carica come prima.

## 0.10.3 (2026-10-29)

- Corretto: su un server Latet, un salvataggio delle impostazioni che controlla i nomi delle
  destinazioni (dalla dashboard o dall'amministrazione) avviava la ricerca del nome successivo dopo
  che una ricerca aveva esaurito tutto il tempo del salvataggio, quando l'orologio di sistema non era
  ancora avanzato (visto su Windows). Ora non ne avvia nessuna: quei nomi vengono controllati quando
  il server si connette, come già succedeva per i nomi che non rispondono in tempo.
- La pagina [sicurezza](../security/) spiega come Latet raggruppa le richieste in conversazioni: le
  intestazioni e i campi che legge, l'inizio della cronologia che usa quando non ce ne sono, perché
  due chat che iniziano allo stesso modo possono condividere una conversazione e ripristinare l'una i
  valori dell'altra, e che ogni identità di un server ha la propria cassaforte e le proprie
  conversazioni.
- Una versione viene pubblicata solo dopo che la CI completa del suo commit esatto su `main` è
  riuscita: il workflow di rilascio lo controlla prima di costruire qualsiasi cosa, e altrimenti si
  ferma. La nuova pagina [Pubblicare Latet](../releasing/) descrive i passaggi, le guide per chi
  contribuisce vi rimandano, e il modello delle pull request chiede quali controlli sono stati
  eseguiti, chi ha revisionato la modifica e dove sono le prove.

## 0.10.2 (2026-10-28)

- Corretto: un segreto più corto di dodici caratteri (`password=1234`, `token=ab12f3`) riceveva un
  valore fittizio della sua stessa forma, quattro cifre o sei cifre esadecimali, che un testo
  successivo poteva contenere per caso dentro un id o un numero. L'unmask dell'API delle applicazioni,
  che legge ogni valore fittizio della cassaforte di una chiave, metteva allora lì il segreto: una riga
  di log che non lo aveva mai contenuto tornava cambiata (`request_id=347bf309420a2290` come
  `347bf573020a2290`), e il suo mask prendeva il valore fittizio trovato dentro una parola per un
  valore a sé. Un segreto così riceve ora un valore fittizio più lungo degli stessi tipi, con i suoi
  segni al loro posto: quindici cifre per un numero (con il segno e la virgola decimale, così che un
  numero JSON resti un numero), dodici cifre esadecimali per un valore esadecimale, altrimenti dodici
  lettere e cifre. Un segreto di dodici caratteri o più, e i dati personali, conservano valori
  fittizi della loro forma. Un valore fittizio corto dato prima (otto caratteri o meno) resta, come
  ogni valore fittizio. Una conversazione, su un computer o su un server, lo rimette come prima, anche
  dentro una parola, perché ripristina solo i valori fittizi che le sono stati mostrati. L'unmask
  dell'API delle applicazioni lo rimette solo dove sta come parola intera, senza lettere, cifre o
  trattini bassi accanto: dove il valore di un segreto così era mascherato dentro una parola o un
  numero più lunghi (`postgres` in `postgresql://`, `1234` in `order_id=9912343`), unmask lascia lì il
  suo valore fittizio. Un valore fittizio da 9 a 11 caratteri viene rimesso come prima ovunque. Un tuo
  riconoscitore della classe `secret` conserva il valore fittizio che dà la sua regola, della forma
  del valore; uno di otto caratteri o meno viene rimesso come un valore fittizio corto dato prima.
  Aggiorna ogni istanza di un server: una che esegue ancora la 0.10.0 dà valori fittizi corti ai nuovi
  segreti corti, e anche quelli restano.
- Corretto: una richiesta che Latet rifiuta prima di mascherarla (il mascheramento fallisce o, su un
  server, il suo corpo verrebbe decodificato oltre `max_request_mb`) appariva nella Cronologia come
  inviata senza lettura, con un errore, anche se non era stato inviato niente. Ora appare come bloccata
  e non inviata, con il motivo nelle parole di Latet e la dimensione del suo corpo, e su un server la
  metrica degli arresti (`latet_agent_stops_total`) la conta.
- Corretto: un testo mascherato prima che la cassaforte imparasse un valore attorno a un valore già
  mascherato al suo interno lasciava in chiaro il resto di quel valore quando veniva mascherato di
  nuovo. Un IBAN attaccato a lettere su entrambi i lati (`MarioIT60X0542811101000000123456Ferri`) che
  conteneva un segreto noto alla cassaforte aveva mascherato solo quel segreto; una volta che un testo
  successivo aveva insegnato alla cassaforte l'intero IBAN, lo stesso testo mascherato di nuovo come
  era stato mascherato prima (da una chiamata successiva alle applicazioni, in una nuova conversazione,
  o nella stessa chiamata o richiesta) mostrava ancora gli altri caratteri dell'IBAN. Un nome imparato
  per intero (`Mario Rossi`) attorno a un cognome mascherato prima (`Rossi`) lasciava `Mario` in chiaro
  allo stesso modo. Il controllo finale non lo fermava, perché nessun valore intero era in chiaro. Un
  testo così ora viene mascherato di nuovo, per intero. Anche il testo di una conversazione che non è
  mai uscito (la sua richiesta bloccata o abbandonata) viene mascherato da capo; uno che è uscito viene
  inviato di nuovo come è uscito, come prima.
