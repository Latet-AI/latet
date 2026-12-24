---
title: Ripristinare le risposte
description: Che cosa torna dei valori fittizi che un modello ha riscritto, che cosa Latet segnala dove un valore fittizio può essere rimasto, che cosa non può vedere, e la regola che blocca una chiamata a uno strumento.
---

Un modello che ha ricevuto valori fittizi li scrive nella sua risposta, e Latet rimette al loro posto i
valori reali prima che il tuo agente, o la tua applicazione, la legga. Un modello non sempre scrive un
valore fittizio come l'ha ricevuto: può raggruppare un IBAN in altro modo, togliere il prefisso
internazionale da un numero di telefono, chiamare una persona solo per nome o scrivere il nome di una
città nella propria lingua. Un valore fittizio così non è una fuga di dati, perché il valore reale non
ha mai raggiunto il modello, ma se resta nella risposta dà un valore sbagliato a chi la legge: un file
scritto con un IBAN fittizio, un cliente salutato con un nome fittizio.

Da Latet 0.18.0, Latet rimette a posto un valore fittizio così dove è sicuro farlo, nel formato scelto
dal modello, e segnala ogni punto dove un valore fittizio può essere ancora rimasto. Questa pagina dice
che cosa copre nella conversazione di un agente, attraverso il gateway o il plugin di Claude Code, e
in un ripristino dell'[API per le applicazioni](../../applications/#la-risposta-di-un-modello), che ha
regole proprie su che cosa ripristina (`shown`, `check`).

## Che cosa torna

- **Un valore fittizio come era stato dato**, anche in maiuscole o minuscole, o codificato in un link,
  come prima.
- **Un numero in un altro formato.** Un numero di telefono, un IBAN, un numero di carta, una partita
  IVA o un documento d'identità nazionale scritto con le sue lettere e cifre in ordine, ma con altri
  separatori o con altre maiuscole (un IBAN a gruppi di quattro, `347-555-1234`, un numero di
  telefono senza prefisso internazionale): il valore torna nel formato e nelle maiuscole del modello.
  Dove la sequenza potrebbe essere altro (un altro valore della cassaforte ce l'ha, o un valore
  fittizio dismesso, o due valori la condividono), dove una lettera o una cifra le è attaccata, o dove
  un numero più lungo la prosegue (`347 555 1234 99`), resta com'è scritta e viene segnalata
  `ambiguous`.
- **Una parte del nome di una persona.** Un nome o un cognome da solo (`Ciao Luca,` per il valore
  fittizio `Luca Ferri`), con il genitivo inglese `'s`, come `Ferri, Luca`, o con un'iniziale
  (`L. Ferri` dà l'iniziale e il cognome reali). Una parte che è una parola comune non torna mai da
  sola: con il valore fittizio `Luca Gentile`, `Gentile cliente` resta com'è scritto, come resta
  `the Green button`. Un valore fittizio di una sola parola che è una parola comune (`Serena`) torna
  solo com'è scritto: in minuscolo o in maiuscolo (`una giornata serena`, `SERENA`) resta com'è
  scritto, segnalato `name-part` dove quella persona è nel perimetro. Una parte che i valori fittizi di due persone condividono resta il valore
  fittizio e viene segnalata `ambiguous`, e ogni nome completo torna comunque. Un nome che il modello
  ha tradotto (`Luke` per `Luca`) non viene indovinato: resta com'è scritto.
- **Codici e importi della modalità dati rigorosa.** Un codice che la
  [modalità dati rigorosa](../production-data/#modalità-dati-rigorosa) ha mascherato, di almeno 8
  lettere e cifre, torna anche raggruppato in altro modo, come un IBAN. Un importo di almeno 4 cifre
  scritto con altri separatori (`9.974,76` per `9974.76`) torna per il suo valore dentro gli argomenti
  di una chiamata a uno strumento, nel formato del modello, a qualsiasi turno di una conversazione a
  cui è stato mostrato (prima di Latet 0.19.0, solo quando la richiesta a cui risponde lo portava per
  la prima volta); nel testo della risposta resta com'è scritto e viene segnalato `number`, come un
  importo arrotondato o troncato (`9,975`, `9974`) ovunque. Un valore fittizio scritto come numero
  JSON ha regole sue ([numeri in una chiamata a uno
  strumento](#numeri-in-una-chiamata-a-uno-strumento)).

Una conversazione ripristina solo i valori fittizi che le sono stati mostrati: un valore fittizio di
un'altra conversazione, o di una chiave API, resta com'è scritto e non viene segnalato. Un ripristino
dell'API per le applicazioni ripristina ogni valore fittizio della cassaforte della chiave, e una
parte di un nome da sola solo per le persone di cui il suo `shown` contiene il valore fittizio.

## Che cosa torna, che cosa viene segnalato, che cosa non si vede

Ogni riga è un modo in cui un modello ha riscritto un valore fittizio; ogni colonna un percorso:

- **Ripristino**: un ripristino dell'API per le applicazioni che non chiede alcun controllo (il
  ripristino di Latet 0.17);
- **Controllato**: un ripristino con `"check": true` e senza `shown`, o di una chiave che controlla ogni
  ripristino;
- **`shown`**: un ripristino con `shown`, come lo invia `latet-client` 0.2.0, e il nodo n8n della
  versione 2 quando il suo Masked Text è compilato;
- **Risposta**: il testo della risposta in una conversazione, attraverso il gateway o il plugin di
  Claude Code;
- **Chiamata**: gli argomenti di una chiamata a uno strumento, attraverso il gateway;
- **Input**: l'input di uno strumento in Claude Code con il plugin, come lo invia il suo hook.

`R`: il valore torna, nel formato del modello. Un motivo: il punto viene segnalato, con quel motivo
(due quando valgono entrambi). `R, di un altro`: torna il valore di un altro cliente, come lo dà uno
`shown` sbagliato. `-`: non rilevato, lasciato com'è scritto senza dire nulla. `n/a`: non è un caso
di quel percorso. `tests/data/coverage-matrix.md`, nel repository, è la tabella che i test scrivono
mentre eseguono ogni riga su ogni percorso; questa viene confrontata con quella.

| Che cosa ha scritto il modello | Ripristino | Controllato | `shown` | Risposta | Chiamata | Input |
| --- | --- | --- | --- | --- | --- | --- |
| Il valore fittizio intero di una persona, come era stato dato | R | R | R | R | R | R |
| Il valore fittizio intero di una persona in maiuscolo | R | R | R | R | R | R |
| Il valore fittizio intero di una persona in minuscolo | R | R | R | R | R | R |
| Un indirizzo e-mail, come era stato dato | R | R | R | R | R | R |
| Un IBAN, come era stato dato | R | R | R | R | R | R |
| Un numero di telefono, come era stato dato | R | R | R | R | R | R |
| Un numero di carta, come era stato dato | R | R | R | R | R | R |
| Una città, come era stata data | R | R | R | R | R | R |
| Un'azienda, come era stata data | R | R | R | R | R | R |
| Un indirizzo e-mail in maiuscolo | R | R | R | R | R | R |
| Un IBAN in minuscolo | - | R | R | R | R | R |
| Una città in maiuscolo | R | R | R | R | R | R |
| Una città in minuscolo | R | R | R | R | R | R |
| Un'azienda in maiuscolo | R | R | R | R | R | R |
| Un'azienda in minuscolo | R | R | R | R | R | R |
| Un IBAN senza spazi | - | R | R | R | R | R |
| Un IBAN a gruppi di tre | - | R | R | R | R | R |
| Un IBAN in minuscolo, con i gruppi uniti da trattini | - | R | R | R | R | R |
| Un IBAN attaccato a `IBAN:` | - | R | R | R | R | R |
| Un numero di carta senza spazi | - | R | R | R | R | R |
| Un numero di carta a gruppi uniti da trattini | - | R | R | R | R | R |
| Un numero di telefono senza spazi | - | `ambiguous` | R | R | R | R |
| Un numero di telefono senza `+39` | - | `ambiguous` | R | R | R | R |
| Un numero di telefono scritto `338-914-0233` | - | `ambiguous` | R | R | R | R |
| Un numero di telefono scritto `(338) 914 0233` | - | `ambiguous` | R | R | R | R |
| Un numero di telefono in un link `tel:` | - | `ambiguous` | R | R | R | R |
| Un numero di telefono in un link `wa.me` | - | `ambiguous` | R | R | R | R |
| Un numero di telefono in JSON, come numero | - | `ambiguous` | R | R | R | R |
| Un numero di telefono in JSON, come stringa | - | `ambiguous` | R | R | R | R |
| Un numero di telefono scritto `0039...` | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un numero di telefono con uno `0` davanti | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un numero di telefono codificato per un URL (`%2B39...`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un IBAN attaccato a una parola (`IBANIT60...`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un numero di telefono spezzato su due righe | - | - | `ambiguous` | `ambiguous` | `digits` | `ambiguous` |
| Un numero di telefono spezzato dalla formattazione (`**338** 9140233`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un numero di telefono spezzato dall'HTML (`<b>338</b>9140233`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un numero di telefono spezzato da una virgola | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un numero di telefono spezzato da tre separatori (` - `) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Le ultime 4 cifre di un IBAN (`che termina con 3456`) | - | - | `digits` | `digits` | `digits` | `digits` |
| Le ultime 4 cifre di un numero di carta | - | - | `digits` | `digits` | `digits` | `digits` |
| Un IBAN mascherato (`IT60 **** 3456`) | - | - | `digits` | `digits` | `digits` | `digits` |
| Un IBAN senza il codice del paese | - | - | `digits` | `digits` | `digits` | `digits` |
| Le ultime 3 cifre di un numero di carta | - | - | - | - | - | - |
| Le prime 6 cifre di un numero di carta | - | - | - | - | - | - |
| Un numero di telefono scritto in lettere | - | - | - | - | - | - |
| Un numero di telefono in cifre a larghezza piena | - | - | - | - | - | - |
| Un nome da solo | - | `name-part` | R | R | R | R |
| Un cognome da solo | - | `name-part` | R | R | R | R |
| Un nome con `'s` | - | `name-part` | R | R | R | R |
| `Cognome, Nome` | - | `name-part` | R | R | R | R |
| Un cognome in minuscolo | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Un nome da solo che i valori fittizi di due persone condividono | - | `name-part` | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un'iniziale e il cognome (`F. Rizzo`) | - | `name-part` | R | R | R | R |
| Il nome tradotto (`Fabian Rizzo`) | - | `name-part` | R | R | R | R |
| Un soprannome o un diminutivo (`Fabietto`) | - | - | - | - | - | - |
| Un nome traslitterato (`Фабио Риццо`) | - | - | - | - | - | - |
| Un nome senza accenti (`Nicolo Zanardi` per `Nicolò Zanardi`) | - | `name-part` | R + `accents` | R + `accents` | R + `accents` | R + `accents` |
| Una parte che è una parola comune (`Gentile cliente`, con il valore fittizio `Luca Gentile`) | R | R | R + `name-part` | R + `name-part` | R + `name-part` | R + `name-part` |
| Un valore fittizio inventato per analogia (`fabio.rizzo@example.com`) | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Un'azienda senza la sua forma giuridica | - | - | - | - | - | - |
| Un'azienda con `S.r.l.` al posto di `Srl` | - | - | - | - | - | - |
| Una città con il suo nome in un'altra lingua, nella tabella (`Lucques`) | - | - | `translated` | `translated` | `translated` | `translated` |
| Una città con il suo nome in un'altra lingua, fuori dalla tabella (`Florence` per `Firenze`) | - | - | - | - | - | - |
| Un indirizzo e-mail con le iniziali maiuscole | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Un indirizzo e-mail scritto per esteso | R | R | R + `name-part` | R + `name-part` | R + `name-part` | R + `name-part` |
| La parte locale di un indirizzo e-mail da sola | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Un nome preso da un indirizzo fittizio (`Ciao Nicola,`) | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Il dominio di un indirizzo e-mail da solo | R | R | R | R | R | R |
| Il valore fittizio di un altro cliente, come era stato dato | R | R | R + `shown_mismatch` | - | - | - |
| L'IBAN di un altro cliente, raggruppato in altro modo | - | R | R + `shown_mismatch` | - | - | - |
| Uno `shown` sbagliato (di un altro cliente) e `Ciao Fabio,` | - | `name-part` | R, di un altro | n/a | n/a | n/a |
| Un importo con altri separatori (`9,974.76`) | - | - | R | `number` | R | R |
| Un importo scritto `9.974,76` | - | - | R | `number` | R | R |
| Un importo arrotondato (`9,975`) | - | - | `number` | `number` | `number` | `number` |
| Un importo troncato (`9974`) | - | - | `number` | `number` | `number` | `number` |
| Un codice raggruppato in altro modo (`AFT86593438`) | - | - | R | R | R | R |
| Un importo di 3 cifre (`99.7`) | - | - | - | - | - | - |
| Un IBAN raggruppato in altro modo in un testo oltre ciò che una chiamata consulta (una lunga tabella di numeri) | - | `ambiguous` + `not-checked` | `ambiguous` + `not-checked` | R | R | R |
| Un IBAN raggruppato in altro modo dove non si è potuto interrogare la cassaforte della conversazione | n/a | n/a | n/a | `ambiguous` + `not-checked` | `ambiguous` + `not-checked` | `ambiguous` + `not-checked` |

Alcune righe richiedono una parola in più:

- **Senza `shown` né conversazione** (la colonna *Controllato*), un valore fittizio torna da un altro
  formato solo dove non può essere quello di un altro valore: la maggior parte degli IBAN e dei numeri
  di carta, mai un numero di telefono, e una parte di un nome non torna mai da sola.
- **Il nome tradotto**: torna il cognome, e il nome tradotto resta come l'ha scritto il modello, senza
  che nulla venga detto. **Un nome senza accenti**: torna il cognome, e il nome viene segnalato
  `accents`.
- **Una parola comune**: il valore fittizio intero `Luca Gentile` torna, e `Gentile` da solo resta
  com'è scritto (segnalato `name-part` dove quella persona è nel perimetro).
- **Un indirizzo e-mail scritto per esteso** (`luca punto ferri chiocciola ...`): torna il dominio, e
  le parole della parte locale vengono segnalate.
- **Un altro cliente** in una conversazione: un valore fittizio che non le è mai stato mostrato resta
  com'è scritto.
- **Un numero di telefono in JSON, come numero**, in una chiamata o nell'input di uno strumento: al suo
  posto tornano le cifre del numero reale, come numero, con il prefisso internazionale dove il modello
  lo ha scritto nel valore fittizio.
- **`translated`** conosce i nomi in altre lingue delle tre città da cui Latet estrae i valori fittizi
  delle città e che altre lingue chiamano in altro modo: Cremona, Lucca e Pavia (`Crémone`, `Lucques`,
  `Pavie`, `Pavía`). Le altre città che estrae si scrivono allo stesso modo nelle cinque lingue, e una
  città scritta in un'altra lingua fuori da quella tabella non viene rilevata.

Ciò che nessuna riga può mostrare: una parafrasi (`il tuo solito conto` per un IBAN) e un numero che il
modello ha calcolato da valori fittizi (un totale di importi fittizi, una data spostata di qualche
giorno) non vengono rilevati.

## Che cosa viene segnalato

Ogni punto ha un solo motivo:

| Motivo | Che cos'è |
| --- | --- |
| `ambiguous` | Un valore fittizio in un altro formato non ripristinato, perché può essere quello di un altro valore o non essere un valore fittizio, oppure una parte di nome che due persone condividono. |
| `name-part` | Una parola di almeno 3 lettere che è parte del valore fittizio di una persona, non ripristinata (scritta in minuscolo, o presa da un indirizzo fittizio). |
| `digits` | Le ultime cifre di un valore fittizio, senza il resto (`carta che termina con 4821`). |
| `number` | Un importo della modalità dati rigorosa, scritto arrotondato o troncato, o nel testo della risposta con altri separatori. |
| `accents` | Una parola di un valore fittizio scritta con altri accenti o senza (`Nicolo` per `Nicolò`). |
| `translated` | Una città di un valore fittizio scritta con il suo nome in un'altra lingua (`Lucques` per `Lucca`). |
| `not-checked` | Una parte della risposta che Latet non ha potuto controllare: può esserci rimasto un valore fittizio. |

Una conversazione viene controllata con regole pensate per gli agenti, che scrivono log, porte,
dimensioni e identificativi:

- **`digits`** richiede almeno le ultime 6 cifre di un valore fittizio. Quattro o cinque vengono
  segnalate solo per un numero di carta, un IBAN o un numero di telefono che la richiesta a cui
  risponde la risposta portava per la prima volta, e solo dopo una maschera (`**** 4821`, `xx4821`) o
  parole che annunciano le ultime cifre appena prima (`che termina con`, `ultime 4 cifre` e simili, in
  italiano, inglese, tedesco, francese e spagnolo). Una sequenza nuda di quattro o cinque cifre di un
  altro tipo non viene segnalata.
- **`name-part`** legge le persone che sono state mostrate alla conversazione, mai nessun altro, e
  segnala una parte che è una parola comune solo dove quella persona era nella richiesta a cui
  risponde la risposta.
- **`not-checked`** copre una risposta, o il resto di una, che Latet non ha potuto leggere mentre la
  richiesta portava un valore fittizio: un tipo di contenuto che non è né un flusso di eventi né
  JSON, un JSON che non si analizza, un evento o un frame WebSocket che non si analizza, un flusso
  che finisce a metà di un evento. Copre anche una conversazione di cui non si è potuta interrogare
  la cassaforte: un archivio del server che non ha risposto quando si giudicavano i valori fittizi
  della conversazione, o un indirizzo di cui non si è potuto cercare il dominio. Con `hold` copre un
  elemento di una risposta Responses in streaming che non dà né un ID né il suo posto nella risposta
  (`output_index`), perché Latet non può distinguerlo da un altro. Il testo che Latet lascia passare
  senza averlo letto non viene mai dato per pulito.

## Numeri in una chiamata a uno strumento

Da Latet 0.19.0, un valore fittizio che il modello ha scritto come numero JSON negli argomenti di
una chiamata a uno strumento (attraverso il gateway) o nell'input di uno strumento (Claude Code con
il plugin) torna come il valore reale, scritto come numero al suo posto, e il resto della chiamata
resta come l'ha scritto il modello. L'output di uno strumento ha dato l'importo `4500.00`, il
modello ha letto `2145.1`, e chiama `{"amount": 2145.1}`: lo strumento riceve `4500.0`. Latet 0.18
lasciava lì il valore fittizio, segnalato, perché il valore reale sarebbe tornato al provider in
chiaro con la richiesta successiva. Ora Latet marca il valore come restituito prima che la chiamata
arrivi all'agente, e lo cerca nelle richieste successive ([quando un valore viene
restituito](../production-data/#quando-un-valore-viene-restituito)).

Un numero torna quando valgono tutte queste condizioni; altrimenti resta il valore fittizio e viene
segnalato, e con `leftovers: hold` la sua chiamata viene
[bloccata](#bloccare-una-chiamata-a-uno-strumento):

- è un numero JSON della chiamata, intero, non una parte di una stringa;
- è scritto in modo semplice, senza esponente, e con il segno del valore fittizio; il valore viene
  poi scritto con il proprio (il `-7713.20` di un rimborso dà `-4500.05`);
- ha almeno 4 cifre, e così il valore, senza contare gli zeri che chiudono i decimali;
- entrambi mantengono il loro valore in un programma che legge i numeri JSON come double
  (JavaScript, Go, Rust): un numero intero non oltre 2<sup>53</sup>, o al massimo 15 cifre contate
  dalla prima che non è 0;
- il valore non richiede più decimali di quelli scritti dal modello: `2145.10` dà `4500.00`, e un
  valore fittizio il cui valore richiede due decimali, scritto con uno, resta;
- il numero non è il numero di un altro valore fittizio della conversazione;
- è il valore fittizio di un valore mostrato alla conversazione: un valore fittizio esatto, le cifre
  di un numero di telefono o di un numero di carta, o un importo della modalità dati rigorosa per il
  suo valore.

| Il modello ha scritto | Il suo valore fittizio | Lo strumento riceve | Perché |
| --- | --- | --- | --- |
| `2145.1`, `2145.10` | `2145.1`, per `4500.00` | `4500.0`, `4500.00` | i decimali del modello |
| `2145` | `2145.1` | `2145`, segnalato `number` | troncato |
| `2.1451e3`, `-2145.1` | `2145.1` | lo stesso, segnalato `ambiguous` | un esponente, in uno stream; un segno |
| `214.5` per `850.0`; `944` per `120` | lo stesso | lo stesso, segnalato `ambiguous` | sotto le 4 cifre |
| `393136976854`, `3136976854` | `+39 313 697 6854` | `393389140233`, `3389140233` | le cifre di un numero di telefono |
| `698765432` | `06 9876 5432` | lo stesso, segnalato `ambiguous` | ha perso lo 0 iniziale |
| `4916338506012748` | `4916 3385 0601 2748` | le cifre del numero di carta | le cifre di un numero di carta |
| `6011555544443333114` | `6011 5555 4444 3333 114` | lo stesso, segnalato `ambiguous` | oltre 2<sup>53</sup> |

Una chiamata che arriva come oggetto, come in una risposta intera della Messages API di Anthropic o in
qualsiasi risposta dell'API di Gemini, e l'input di uno strumento in Claude Code, vengono letti da un
lettore JSON prima che Latet ne veda i numeri: lì `2.1451e3` arriva a Latet come `2145.1` e torna, e
il `2145.10` del modello torna come `4500.0`, lo stesso importo con i decimali che il lettore ha
tenuto. L'output JSON di uno strumento che dà una chiave due volte viene riscritto
([che cosa è protetto e che cosa no](../protection-scope/#non-protetto)), con i numeri come li scrive
Python: dove il valore richiede più decimali di quelli scritti lì (`2145.1` per il valore fittizio
`2145.10` di `4500.05`), una chiamata che copia il numero lascia allo strumento il valore fittizio,
segnalato.

Dove i numeri non vengono rimessi a posto, un valore fittizio scritto come numero JSON resta il
valore fittizio, segnalato, come in Latet 0.18: con l'API di Gemini quando una richiesta chiede gli
argomenti in streaming a pezzi (`streamFunctionCallArguments`), i cui pezzi passano come sono
arrivati; con una chiave dell'API per le applicazioni il cui token serve agenti attraverso il gateway,
perché la cassaforte di una chiave API non marca nulla; e in Claude Code con un plugin precedente alla
0.19.0 (una sessione rimasta aperta durante un aggiornamento mantiene il plugin con cui è partita:
riavviala), o con un daemon precedente alla 0.19.0. Ogni numero viene anche letto come il resto della
risposta, quindi un conteggio le cui cifre sono la fine di un valore fittizio può essere segnalato
`digits`.

Un numero di telefono o un numero di carta che l'output di uno strumento scrive come numero intero con
il punto decimale (`3389140233.0`) o con un meno viene mascherato con le cifre del suo valore fittizio
scritte allo stesso modo; una chiamata che lo copia lascia allo strumento il valore fittizio,
segnalato `ambiguous`.

Un importo il cui valore è un numero intero di 4 cifre torna allo strumento con i decimali scritti
dal modello: `4500.0` per `4500.00` dove il modello ha scritto `2145.1`. Da Latet 0.19.4 un nuovo
valore fittizio di un numero con decimali non ha mai solo zeri dopo il punto, quindi il modello non
può scriverlo come numero intero; un valore fittizio dato prima li mantiene (`7613.00`), e dove il
modello lo scrive `7613` lo strumento riceve `4500`. Un agente che rimanda la chiamata al modello
con `4500`, così come l'ha ricevuta o perché `JSON.stringify` di JavaScript scrive `4500.0` come
`4500`, invia un numero intero di 4 cifre, che viene mascherato solo nella conversazione a cui è
stato mostrato: in una nuova conversazione, o quando l'agente non invia più l'output dello
strumento, come dopo una compattazione, esce in chiaro ([cosa resta in
chiaro](../production-data/#cosa-resta-in-chiaro)). Il caso non riguarda Claude Code, che rimanda la
chiamata come l'ha scritta il modello, né un importo di almeno 5 cifre.

**In Claude Code.** L'hook del plugin scrive nell'input dello strumento ogni numero che il daemon
rimette a posto, e nega la chiamata dove non si rilegge come lo stesso numero. Claude Code conserva
nella conversazione la chiamata come l'ha scritta il modello, e rimanda al modello quella, mai il
numero che ha ricevuto lo strumento: è stato verificato con Claude Code 2.1.350 nella conversazione
dal vivo, con `--resume` e `--continue`, nella richiesta di una compattazione, in un subagente e nella
trascrizione della sessione, e il controllo quotidiano di Latet esegue allo stesso modo l'ultima
versione di Claude Code. L'hook lo verifica anche a ogni turno: quando una copia di una chiamata in cui
ha scritto un numero contiene un numero diverso da quello del modello, ferma la richiesta. La chiamata
resta nella conversazione, quindi il messaggio dice di iniziarne una nuova con `/clear`, e l'hook non
rimette a posto più nessun numero per il resto di quella sessione di Claude Code. Non ne rimette a
posto nemmeno in una chiamata senza ID, né dopo 2.000 chiamate con numeri rimessi a posto in uno
stesso processo di Claude Code. Ciò che l'hook non vede: la richiesta che invia una compattazione e,
in una sessione ripresa in un nuovo processo, le chiamate di quello vecchio. Il controllo quotidiano
esegue la riga di comando di Claude Code, non le sue estensioni per IDE, Claude Desktop o una sessione
con accesso a Claude, e il controllo finale del daemon legge un importo della modalità dati rigorosa
come un non segreto: non fermerebbe un importo che Claude Code abbia rimandato in chiaro.

## Nella dashboard

Uno scambio con un punto riceve in **Live** la segnalazione *Valore fittizio forse rimasto*, per cui
**Live** può filtrare. La sua pagina dice, sopra la risposta, in quanti punti un valore fittizio può
essere rimasto e per quali motivi, e segna ogni punto nella risposta come l'ha scritta il modello e
come l'ha ricevuta il tuo agente ([dettaglio della richiesta](../../dashboard/#dettaglio-della-richiesta)).
Un punto di cui non si è conservata la posizione (gli argomenti di una chiamata trasmessi a pezzi, alcuni
tipi di chiamata) viene contato senza segno. L'input di uno strumento che il plugin di Claude Code ha
ripristinato con un punto è una voce a sé, un *input di strumento*. Con Latet Enterprise, il SIEM
riceve i punti di ogni scambio contati per motivo (`leftovers`) e un evento `leftover` per un input
così, un evento `stopped` quando è stato bloccato
([SIEM](../../enterprise/siem/#campi-degli-eventi)).

## Bloccare una chiamata a uno strumento

La regola `leftovers` decide che cosa succede a una risposta con un punto:

- **`report`**, il predefinito: la risposta prosegue, e lo scambio mostra ogni punto.
- **`hold`**: una chiamata a uno strumento con un punto, o il cui controllo non è potuto avvenire,
  viene fermata prima di essere eseguita, e così una risposta, o il resto di una, che Latet non ha
  potuto leggere mentre la richiesta portava un valore fittizio. Il testo che Latet ha potuto leggere
  e che non è una chiamata a uno strumento prosegue sempre: un punto nella prosa viene segnalato, mai
  bloccato.

Si imposta nella pagina **Regole** della dashboard (*Protezione*, *Chiamate a strumenti in cui potrebbe
essere rimasto un valore fittizio*) o in `config.yaml` (`leftovers: hold`). Anche un
[progetto](../projects/) può impostarla: il `latet.yaml` di un repository può solo bloccare, e le tue
impostazioni per un progetto possono segnalare dove la regola globale blocca, un allentamento che
attende la tua approvazione. Con Latet Enterprise, una policy aziendale con `leftovers: hold` blocca
per tutti, in ogni progetto ([regole bloccate](../../enterprise/locked-rules/)). Un file di regole la
porta con sé ([esportare e importare](../export-import/)): importarne uno aggiunge `hold`, e tiene da
parte un `report` che allenterebbe la tua. Su un server Latet è una delle regole di ogni persona, e di
ogni chiave API.

Che cosa mostra ciascun agente quando una chiamata viene bloccata:

- **Claude Code con il plugin**: l'hook nega la chiamata, e Claude Code la mostra come errore dello
  strumento, con le parole di Latet: *Latet held this call to the tool Bash: a fake may be left in its
  input (digits). It was not run (the rule leftovers: hold); the call is in Latet's dashboard.* Il
  modello le legge come risultato dello strumento e prosegue; se riscrive la chiamata con lo stesso
  punto, anche quella viene negata. Le altre chiamate della stessa risposta vengono giudicate una per
  una, e una pulita viene eseguita.
- **Codex**, su HTTP e sul suo WebSocket: la risposta finisce con `response.failed` e il codice
  `invalid_prompt`, con le parole di Latet. Codex mostra il turno come fallito con quelle parole e non
  riprova. Sul WebSocket, Latet chiude poi la connessione, e Codex ne apre una nuova per il turno
  successivo.
- **Un agente che parla l'API Messages di Anthropic** attraverso il gateway: il flusso finisce con un
  errore `invalid_request_error` con le parole di Latet, e una risposta intera viene rifiutata con 400
  e le stesse parole. Quando la chiamata bloccata apre la risposta, un client può richiedere senza
  streaming (Claude Code lo fa) e riceve quel 400.
- **L'API di Gemini**: un 400 `INVALID_ARGUMENT` con le parole. I pezzi di un argomento trasmesso in
  streaming (`partialArgs`) escono vuoti finché l'intero argomento non è controllato.
- **Chat Completions**: il flusso finisce con lo stop consueto di Latet, un errore con le parole.
- **Una risposta non in streaming**, su ogni protocollo: 400 con le parole.

Una chiamata bloccata viene giudicata quando finisce, quindi le chiamate della stessa risposta finite
prima di lei hanno già raggiunto l'agente, e un agente può averle eseguite (Codex esegue una chiamata
appena finisce). Le parole sono in inglese, come tutti i rifiuti di Latet. Lo scambio viene segnato
come bloccato, con la segnalazione *Valore fittizio forse rimasto*; con Latet Enterprise, i Report lo
contano tra gli stop, come `leftover`.
