---
title: Amministrazione del server
description: Amministra un server dal tuo computer e mantieni private le credenziali.
---

Esegui `latet server` nel tuo terminale. I comandi che modificano l'amministrazione rifiutano
un agente; anche `config get` e `rules export`, nel terminale o in un file, lo rifiutano, perché
possono mostrare valori in chiaro (i termini di una chiave API, le indicazioni per il revisore).
Stato, elenchi delle identità e registro amministrativo non contengono credenziali.

Indica il server e inserisci il token nel prompt nascosto:

```sh
latet server --server https://latet.acme.lan status
```

`status` elenca ogni istanza attiva del server, ogni worker di ogni macchina su una riga a sé: il suo
id, il numero del worker, se è pronta, la sua memoria e gli indici delle sue casseforti in MiB, i suoi
spazi e la sua versione; ciò che un'istanza non ha detto viene mostrato come sconosciuto o lasciato
fuori, e a un'istanza di una versione precedente alla 0.16.0, che non sa leggere `unknown_members: ask`, viene detto
`stop it and start it with 0.16.0`. Una riga a sé, `new request members:`, dice come vengono letti per ogni identità
un membro di una richiesta che nessun
profilo di richiesta nomina ancora, o un nuovo valore: `ask` (`unknown_members: ask`, dove le impostazioni proprie di
un'identità possono indicare `refuse`), `read and checked` (`unknown_members: check`, dove le impostazioni proprie di
un'identità possono indicare `ask` o `refuse`), `refused for every identity` dove le direttive dell'azienda bloccano
`refuse`, oppure `cannot be said now` quando il server non riesce a leggere in quel momento le sue impostazioni
condivise o le direttive ([Nuovi membri e nuovi valori](../../getting-started/upgrading-to-0-11/#nuovi-membri-e-nuovi-valori)).
Un'altra, `new parts:`, dice quante schede attendono, e di queste quante attendono l'amministrazione (quelle di una
chiave API, che mostra `latet server new-parts list`) e le persone che controllano una chiave API. Un'istanza di Latet
0.10 o precedente non dice nulla di sé: quando risponde un'istanza della 0.11, elenca con il suo id una
della 0.10 ancora attiva, come Latet 0.10 o precedente; un server ancora alla 0.10 risponde con la sola
istanza che ha risposto. Prima di un aggiornamento la verifica è `latet server migrate`: non cambia
nessuna tabella finché un'istanza di qualsiasi versione è attiva, una della 0.10 per 30 secondi dopo il
suo arresto, e dice quante sono attive e di quale versione. L'elenco viene da una lettura limitata delle
chiavi di Valkey: quando quella lettura è stata tagliata al suo limite, `status` dice `instances: the
list is partial, cut at its bound: an instance may be alive and not listed, and run another release or
edition`, e il campo `instances_whole` della sua risposta è false (null quando Valkey non ha risposto).

Sulla macchina del server, `latet server run --workers N` avvia N istanze, i worker, sulla stessa
porta, ognuna in un proprio processo; `LATET_SERVER_WORKERS` o `workers` in `server.yaml` danno lo stesso
risultato, e `--workers` prevale su entrambi, la variabile sul file. Da 1 a 64, uno per impostazione predefinita.
Più di uno richiede Linux o l'immagine del container: su Windows `latet server run` li rifiuta, e il
servizio Windows ne avvia uno ([più istanze su una macchina](../../concepts/server-operations/#più-istanze-su-una-macchina)).

Oppure usa `--admin-token-file FILE`: un file UTF-8 privato con il solo token, o un record
`{"url": "https://latet.acme.lan", "token": "<administration token>"}`.
Un record è accettato solo per il proprio server. Su POSIX usa `chmod 600 FILE` (o `0400`
per l'account che esegue un container), in una cartella tua o di root che altri utenti non possono
modificare; su macOS una cartella tua deve anche essere chiusa agli altri (`chmod 700`), e nessuna
voce del suo elenco di accesso può far entrare un altro account.
Su Windows il file e la cartella devono consentire l'accesso solo al tuo account, SYSTEM e
Administrators; segui la correzione `icacls` mostrata dal comando.
`--admin-token-file -` legge una riga dallo standard input.

Su un computer dove vengono eseguiti agenti, tieni i token amministrativi fuori dai profili
della shell e dalle variabili d'ambiente dell'account: i processi dello stesso utente possono leggere
l'ambiente di un altro processo. `LATET_SERVER_ADMIN_TOKEN` è per l'archivio dei segreti di una CI
o di un container, insieme a `LATET_SERVER_URL`; non viene mai inviato a un server diverso.

`keys add`, `keys add-token`, `keys rotate` e `admin-token issue` accettano `--out FILE`: il nuovo file privato
riceve il segreto e il comando mostra solo id e file. Non mettere mai codici, chiavi o token
amministrativi in un ticket, canale condiviso o conversazione con un agente. Il codice monouso
di una persona permette a chi lo usa di connettere un computer come quella persona e aprirne la
dashboard; la sua emissione viene registrata.

Usa `admin-token issue --label "Daniel's laptop" --days 30` per un token con scadenza.
Un token `--never` richiede un'etichetta e permette tutto ciò che può fare un amministratore,
fino alla revoca: persone e relativi codici, chiavi API, impostazioni condivise e token
amministrativi. Un token ne emette altri che terminano al più tardi insieme a esso, quindi solo un
token che non scade può emetterne un altro che non scade; sulla macchina del server,
`latet server init --new-admin-token --never` ne crea uno. Tienilo separato, usandolo
solo per emettere gli altri. Una CI che lo possiede dà questi poteri per sempre a chi può modificarne
i job; assegna alla CI un token con `--days` ed emettilo di nuovo prima della scadenza.

Le rimozioni chiedono conferma nel tuo terminale anche con `--yes`; gli script richiedono `--yes`.
`config reset` sostituisce solo una riga di impostazioni condivise che il server non riesce ad aprire,
dopo conferma. `config get` e `rules export` possono mostrare valori in chiaro: mantieni privato
l'output.
`log verify` mostra la testa della catena; conservane una copia altrove e confrontala la volta
successiva: rimuovere voci dalla fine lascia integra la catena rimanente.

## Chi amministra e la perdita di un token

**L'amministratore è chiunque possieda un token amministrativo.** Non esiste un account
amministratore: `latet server init` mostra il primo token a chi inizializza il server, e ogni
token può emetterne altri. Un token non è una persona: il registro amministrativo indica il token
che ha fatto ogni cosa (`admin:a_3fk7…`), e un amministratore non ha bisogno di uno spazio proprio
sul server, anche se può essere aggiunto come persona come chiunque altro. Ogni token
amministrativo può fare tutto, in entrambe le edizioni. Con l'Enterprise Edition le persone dell'azienda possono
ricevere dei ruoli nella dashboard, come un auditor che legge i report e il registro amministrativo senza cambiare
nulla.

Un token emesso senza `--days` né `--never` termina dopo `admin_token_days` (90 giorni, se le
impostazioni del server non dicono altro), o prima, se termina prima il token che lo ha emesso; uno
con `--days` termina dopo quei giorni. Un token così, dimenticato, smette di funzionare da solo. Un
token `--never` funziona finché non viene revocato: elenca ogni tanto i token con `admin-token list`,
e revoca quelli che nessuno usa.

**Un token perso, con un altro ancora valido:** da qualsiasi computer, elencali, revoca quello perso
ed emettine uno nuovo:

```sh
latet server --server https://latet.acme.lan admin-token list
latet server --server https://latet.acme.lan admin-token revoke a_3fk7qz2mwd
latet server --server https://latet.acme.lan admin-token issue --label "Marco" --out marco.token
```

Senza `--days`, il nuovo token dura quanto il valore predefinito del server, tagliato alla fine del
token che lo emette. Un token con `--days` non può terminare dopo il token che lo emette: il server lo
rifiuta, e `admin-token list` mostra quando termina ogni token.

**Nessun token rimasto**, perché tutti persi o scaduti: dove si possono raggiungere le impostazioni
del server, la sua chiave principale e il suo database, `latet server init --new-admin-token` ne
emette uno nuovo (con `--never`, uno di scorta da tenere separato). Nell'installazione Compose,
esegui di nuovo il `docker run` dell'inizializzazione di
[Gestione del server](../../concepts/server-operations/), terminandolo con
`server init --new-admin-token`, con i log di Docker disattivati come prima. Come in quella pagina,
lo esegue una persona, in un terminale suo, mai un agente AI: chi lo esegue ottiene il nuovo token,
e dentro un container la protezione di Latet contro gli agenti non può vedere chi lo esegue. Poi
revoca quelli persi, se non sono già terminati. Persone, chiavi API, impostazioni, casseforti e
cronologia restano com'erano in entrambi i casi.

**Un token trapelato**: revocalo subito da un altro token, poi leggi che cosa ha fatto:

```sh
latet server --server https://latet.acme.lan log --actor admin:a_3fk7qz2mwd --since 30d
```

Perdere la **chiave principale** è peggio che perdere un token: sigilla la chiave di ogni spazio,
e senza di essa nessuna cassaforte potrà più essere letta. Tienine una copia separata dai backup
del database, come dice [Gestione del server](../../concepts/server-operations/).

## Dimenticare dei valori di una chiave API

Quando una persona chiede che i suoi dati spariscano dalla cassaforte di una chiave API, `keys forget`
ne toglie i valori, insieme a ciò che le conversazioni e la cronologia della chiave ne conservano, su
ogni istanza appena finiscono le chiamate già in corso lì:

```sh
latet server --server https://latet.acme.lan keys forget "Shop" --file erasure.txt
```

Il file contiene un valore per riga, in UTF-8; senza `--file`, scrivi i valori nel terminale, e una riga
vuota li chiude. Un valore non viene mai preso dalla riga di comando, che la shell tiene nella sua
cronologia, e il comando rifiuta un agente, come fa `config get`. Chiede conferma prima di inviarli, nel
tuo terminale anche con `--yes`; uno script ha bisogno di `--yes`. Ogni valore viene cercato
esattamente com'è scritto: elenca tutte le forme che devono sparire, e anche il dominio aziendale di un
indirizzo, che la cassaforte conserva come un valore a sé. Ogni chiamata, di 1.000 valori al massimo, è
una voce `key.forgotten` con quanti valori sono stati chiesti, dimenticati e non trovati nella
cassaforte, mai un valore. Funziona anche su una chiave disattivata. Un'applicazione fa lo stesso con un
token a cui hai dato `--forget` (`keys add-token "Shop" erasure --forget`), che nessun altro permesso
comprende: vedi [dimenticare dei valori](../../applications/forget/).

## Le novità di una chiave API

Un programma con una chiave API non può approvare ciò che le sue richieste portano e che Latet non conosce ancora
([Nuovi membri e nuovi valori](../../getting-started/upgrading-to-0-11/#nuovi-membri-e-nuovi-valori)). Senza una licenza
che elenca `approvals` (Latet Enterprise), e per una chiave che nessuno controlla, le sue schede attendono
l'amministrazione, che le decide da qualsiasi computer:

```sh
latet server --server https://latet.acme.lan new-parts list --key "Shop"
latet server --server https://latet.acme.lan new-parts approve c3f1a9e2b70 --part 0
latet server --server https://latet.acme.lan new-parts approve c08d4b6a1e2 --any-text 1
latet server --server https://latet.acme.lan new-parts approved --key "Shop"
latet server --server https://latet.acme.lan new-parts revoke a7c2e91f0b3
```

`list` mostra ogni scheda per tipo, posizione e conteggi, mai un valore né il nome di un campo nuovo: l'amministrazione
decide solo in base a questi. `approve` e `refuse` decidono una scheda intera, o una parte per ogni `--part`;
un'approvazione fa passare solo quella chiave, per 90 giorni al massimo, e un rifiuto rifiuta per 30 giorni le richieste
della chiave che la portano. `--any-text` approva un campo nuovo che contiene un testo (l'elenco dice *a new field, a
text*) per qualsiasi testo: da quel momento passa qualunque testo la chiave invii in quella posizione, ogni valore
sempre letto da ogni rilevatore; l'approvazione non conserva alcun valore, e viene elencata come *any text*. `approved`
elenca le approvazioni delle chiavi, dalla più recente, con il loro stato (`in use`, o `now known to Latet` quando una
versione di Latet conosce la parte), e `revoke` ne toglie una subito, su ogni istanza. Disattivare una chiave lascia le
sue approvazioni come sono, e `revoke` funziona anche su una chiave disattivata, senza riattivarla. Decidere e revocare
rifiutano un agente, e ciascuna azione è nel registro amministrativo (`approval.new_part`, `approval.new_part.revoked`).
Con una licenza che elenca `approvals`, una chiave che alcune persone controllano manda le sue schede a loro, e con le
approvazioni centrali al team di sicurezza.

## Leggere il registro amministrativo

`latet server log --limit 100000 --json` legge pagine successive, prima le voci con data e ora
più recenti, poi quelle con id maggiore a parità di data e ora. `--limit` accetta al massimo
1.000.000 di voci. Ogni richiesta ne chiede al massimo 10.000; una pagina più corta può comunque
avere una continuazione, perché le pagine hanno anche un limite in byte. L'output JSON contiene
solo voci, una per riga; gli avvisi vanno su stderr.

`--since` include il proprio estremo e `--until` lo esclude. `--actor` seleziona un'identità o
un token amministrativo; `--action` seleziona un'azione o un prefisso letterale che termina
con `*`. Le azioni indicano che cosa è cambiato (`person.added`, `code.issued`, `token.added`,
`token.revoked`, `key.rotated`, `key.updated`, `settings.changed`, `shared.changed`, `admin-token.issued`,
`admin-token.revoked`), e le letture sono registrate con il nome della chiamata (`status.read`, `log.read`):
`--action 'admin-token.*'` seleziona ogni modifica dei token amministrativi.

Due azioni registrano come vengono letti un membro di una richiesta che nessun profilo di richiesta nomina ancora, o un
nuovo valore (`unknown_members`), mai una cartella o il nome di un membro. `setting.defaulted` viene scritta una sola
volta per il server, da `server`, al primo avvio di una versione che ha cambiato il valore predefinito: il suo bersaglio
`unknown_members`, il valore a cui è passata ogni identità, e la versione (`check` per la 0.15.0,
`{"value": "ask", "version": "0.16.0"}` per la 0.16.0). `setting.loosened` è un'approvazione che porta le impostazioni
di una persona o di una chiave API verso il basso, da `refuse` ad `ask`, o a `check`: l'impostazione, il valore, il tipo
del suo ambito (`identity` quando cambiano le impostazioni stesse, `project` quando un progetto smette di rifiutare o
di chiedere) e quanti progetti; il suo autore è l'identità di cui è la modifica, o la persona che l'ha decisa per lei.
Il salvataggio delle impostazioni di una chiave API da parte dell'amministrazione resta `settings.changed`, come prima.

Sei azioni riguardano ciò che le richieste portavano e che Latet non conosceva ancora, solo per tipi e posizioni, mai un
valore né il nome o la posizione di un campo nuovo. `approval.new_part` è l'approvazione di una parte di una scheda, o
il suo rinnovo: l'id dell'approvazione, il suo tipo, la sua posizione, il nome della sua destinazione, il suo profilo di
richiesta, il suo ambito, chi l'ha data, la decisione (`approve`, `renew`) e `any_text` per un'approvazione di qualsiasi
testo nella posizione di un campo nuovo; il suo autore è chi ha deciso (una persona, o il token dell'amministrazione per
la scheda di una chiave API). `approval.new_part.revoked` è una revoca, da parte di chi l'ha revocata.
`approval.new_part.declared` è un'approvazione che una versione di Latet ha reso superflua, scritta al suo primo avvio
da `server`, con la versione che l'ha dichiarata (`since`). `approval.new_part.met_full` ha come bersaglio una persona o
una chiave API il cui registro di chi ha inviato ogni novità si è chiuso oltre i suoi limiti (Latet Enterprise), ed è
scritta da `server` senza nient'altro: fino a 30 giorni dopo l'ultima richiesta oltre quei limiti, la [regola di chi
l'ha chiesto](../../enterprise/approvals/#chi-può-decidere) conta quella persona o chiave come se avesse inviato ogni
novità, ma solo per trovare chi decide tra chi ha chiesto una parte: per una parte che non ha inviato, non è mai una
delle altre due persone di cui ha bisogno chi decide, se l'ha inviata anche lui. `approval.new_part.met_reopened` è quel
registro riaperto con `latet server approvals reopen`: il suo autore è il token amministrativo, il suo bersaglio la
persona o la chiave; riporta quando doveva finire il suo registro chiuso (`until`, `null` se non era chiuso) e quante
righe il registro tiene per lei (`rows`), mai una novità. `approval.opened`, di tipo `new-parts`, è una persona del team
di sicurezza che apre i valori di una scheda aziendale (Latet Enterprise): la scheda (`item`) e il percorso, al massimo
una volta all'ora per ogni persona che decide e per ogni scheda.

I token di una chiave API sono indicati dal loro id, mai dal segreto o dal nome: `token.added` riporta
il nuovo token e i suoi permessi, `key.rotated` il token che resta (`token`) e quello che ha
sostituito (`replaced`), e `key.updated` una modifica come il limite della cassaforte della chiave
(`vault_limit`) o il fatto che controlli ogni ripristino (`check_every_unmask`, `true` o `false`), con
i campi che ha cambiato (`fields`). `apps.unmasked` è un ripristino attraverso
l'[API per le applicazioni](../apps-api/): il token, quanti testi e quanti valori ha ripristinato, e per
un ripristino controllato anche quanti testi sono arrivati con `shown`, valori sono stati ripristinati da
un altro formato (`loose`), parti di nomi sono tornate da sole (`restored_parts`), punti sono stati
elencati in `unrestored`, testi erano `not-checked` e testi avevano `shown_mismatch`; mai un testo o un
valore.
`--action apps.unmasked` elenca chi ha ripristinato, e quando. `key.forgotten` e `apps.forgotten` sono
valori tolti dalla cassaforte di una chiave API, con `keys forget` e attraverso l'API per le
applicazioni: quanti valori sono stati chiesti, dimenticati e non trovati, e per l'API il token, mai un
valore.

Per riprendere, passa il cursore del log mostrato a `--cursor`, con esattamente gli stessi filtri
originali. Usa date assolute o secondi epoch esatti se devi riprendere più tardi: un tempo relativo
come `7d` cambia tra un'esecuzione e l'altra. Non sostituire mai `--until` con una data arrotondata
dell'output testuale. Un cursore indica una posizione, non è una credenziale né prova che il log sia invariato.

Ogni esecuzione è limitata a 1.000 richieste di pagine, 128 MiB di corpi ricevuti, comprese le
risposte dei tentativi ripetuti, 128 MiB di output UTF-8 prodotto e 300 secondi di lettura ed
elaborazione. Il JSON con caratteri di escape può essere più grande del corpo ricevuto. Le pagine
vengono validate e preparate prima della stampa; una pagina che non rientra nel limite non viene
stampata in parte. Questi controlli sul tempo non possono interrompere una pipe di output bloccata dal sistema operativo.

Un limite raggiunto, una pagina non valida o un errore del server termina con codice diverso da
zero, indica quante voci sono state stampate e segnala che la lettura è incompleta. Un cursore
di ripresa validato, quando disponibile, indica la posizione dopo l'ultima pagina stampata.
Se la prima pagina supera il limite di output, richiedi meno righe. Un rifiuto del server come
`log_entry_too_large` non salta la voce che lo ha causato. Raggiungere il numero di righe richiesto
è una conclusione normale; l'avviso indica se resta una continuazione.

La prima pagina fissa un limite alle inserzioni: le voci aggiunte dopo, anche con date precedenti,
non entrano nella lettura in corso. La conservazione o l'eliminazione possono comunque rimuovere
voci non ancora lette. L'esaurimento indica solo che quelle letture non vedevano altre righe
corrispondenti; non è un'esportazione immutabile né una verifica della catena. Usa `log verify`
separatamente, tenendo presente il limite sulla rimozione delle ultime voci descritto sopra.

La sincronizzazione dei termini di Latet Enterprise registra quattro azioni, con nomi di fonti e conteggi, mai un
termine o un segreto:

| Azione | Cosa registra |
| --- | --- |
| `terms.source.changed` | Le fonti della sincronizzazione dei termini sono state impostate (`added`, `removed`, `changed`: i loro nomi; `fields`: i campi cambiati in ognuna, mai i loro valori) |
| `terms.secret.changed` | Il segreto di una fonte è stato impostato o rimosso (`saved`, `removed`: i nomi delle fonti) |
| `terms.removed` | Sono stati rimossi termini non più nella loro fonte (`count`, `by_type`, `source`; `unreadable` quando erano quelli che nessuna chiave del server apre e nessuna fonte dà più) |
| `terms.sync.asked` | È stata chiesta una sincronizzazione (`source`: il suo nome, o nessuno per tutte le fonti) |

## Metriche delle immagini non lette

`latet_ocr_unread_total{reason}` conta le occorrenze di immagini con un esito finale
di OCR non letto su ciascuna istanza del server, sia quando una richiesta verificata
viene rifiutata sia quando un'immagine riscritta viene trattenuta. L'unica etichetta
è `reason`, con cinque valori normali:

| Motivo | Significato |
| --- | --- |
| `busy` | L'identità, il lettore o il pool non ha ammesso l'immagine entro il limite di attesa o di coda. |
| `too_long` | La lettura ha superato il tempo consentito. |
| `too_many_tiles` | L'immagine richiedeva più riquadri di quanti ne consente l'OCR. |
| `too_wide` | Una riga di testo ha superato il limite di larghezza del riconoscitore. |
| `unavailable` | L'OCR era in caricamento, non è riuscito a caricarsi o ha incontrato un altro errore di esecuzione gestito. |

Un'occorrenza successiva della stessa immagine originale viene contata di nuovo se
riceve un errore OCR dalla cache. Il contatore misura le occorrenze non lette, non le
chiamate ai modelli, con un'eccezione: una richiesta o un turno WebSocket rifiutato
prima che una sua immagine venga letta, perché il riconoscimento del testo non è
disponibile, conta `unavailable` una volta, per quante immagini contenga.
Tentativi interni, riquadri, batch e riparazioni dei lettori senza un'immagine inviata
non aggiungono conteggi. Sono esclusi OCR riuscito, trattenimento manuale, errori di
decodifica o dei limiti sui pixel, OCR disattivato o non installato, reinvio identico di
un'immagine ridipinta da Latet o di un suo segnaposto e OCR locale di un computer. I controlli
finali dello stesso lavoro non contano di nuovo. Nessuna etichetta contiene immagini,
percorsi o identità.
