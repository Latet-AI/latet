---
title: Mascherare i testi di un workflow n8n
description: I nodi Latet per n8n analizzano, mascherano, ripristinano e dimenticano i testi degli item di un workflow, attraverso l'API per le applicazioni.
sidebar:
  label: n8n
---

I nodi Latet per n8n ([`@latet-ai/n8n-nodes-latet`](https://www.npmjs.com/package/@latet-ai/n8n-nodes-latet),
con licenza MIT) chiamano l'[API per le applicazioni](../) di un server di Latet da un workflow.
Analizzano, mascherano, ripristinano e dimenticano i testi degli item del workflow: un workflow
maschera ciò che manda a un modello o a un servizio, e ripristina ciò che torna. Servono un server
di Latet, dalla 0.10.0 in poi (dalla 0.18.0 per Unmask nella versione 2 del nodo,
[più sotto](#i-valori-fittizi-riscritti-dal-modello)), e il token di una chiave API; il token del
computer di una persona viene rifiutato.

**Un nodo della versione 1 con Latet 0.18.0.** Un nodo Latet aggiunto a un workflow prima della
versione 1.1.0 del pacchetto è della versione 1 del nodo, e funziona come prima: il suo Unmask rimette
a posto i valori fittizi che il modello ha scritto così come li aveva ricevuti, e un valore fittizio
che il modello ha riscritto (un IBAN raggruppato in altro modo, un nome da solo) resta nel testo senza
che nulla lo dica. Aggiungi di nuovo il nodo per avere la versione 2, oppure chiedi all'amministratore
del server Latet di controllare ogni ripristino della chiave del workflow
(`latet server keys check-every-unmask`,
[ogni ripristino di una chiave, controllato](../#ogni-ripristino-di-una-chiave-controllato)): la
versione 1 riceve allora rimessi a posto da un altro formato anche la maggior parte degli IBAN e dei
numeri di carta, come un ripristino senza testo mascherato, mentre un numero di telefono in un altro
formato o un nome da solo resta il valore fittizio; e continua a non leggere nulla di dove un valore
fittizio può essere rimasto.

## Installare i nodi

In n8n: **Settings > Community Nodes > Install**, poi scrivi `@latet-ai/n8n-nodes-latet`. La
[guida all'installazione](https://docs.n8n.io/integrations/community-nodes/installation/) di n8n ha i
dettagli.

## Un token per il workflow

L'amministratore del server di Latet crea un token con i permessi che il workflow usa, e nessuno di più
([chiavi API e token](../#chiavi-api-e-token)):

```sh
latet server --server https://latet.acme.lan keys add-token "Support desk" n8n --mask --unmask --out n8n.token
```

| Operazione | Permesso |
| --- | --- |
| Scan | `scan`, o `mask` |
| Mask | `mask` |
| Unmask | `unmask` |
| Forget | `forget`, che nessun altro permesso comprende |

In n8n, le credenziali **Latet API** contengono l'indirizzo del server (`https://latet.acme.lan`) e il
token, cioè il contenuto di `n8n.token`. Usa un indirizzo `https://`: con `http://` il token e i testi
viaggiano in chiaro. n8n prova le credenziali con l'analisi di una parola, che non conserva nulla e
richiede `scan` o `mask`: un token che può solo ripristinare o dimenticare non supera la prova, ma nel
nodo funziona comunque.

## Che cosa fa ogni operazione

Ogni operazione legge il testo di ogni item da un campo (**Text Field**, `text` se non indicato) e
manda gli item in chiamate da 1.000 testi al massimo.

- **Scan** dice dove sono i valori in ogni testo, per tipo, e non conserva nulla.
- **Mask** restituisce ogni testo con valori fittizi al posto dei suoi valori, lo stesso valore
  fittizio per lo stesso valore in ogni chiamata della chiave. **Kind** dice che cosa sono i testi:
  **Prose** per il testo scritto da persone, **Data** per log, record e l'output di un programma
  ([prosa e dati](../#prosa-e-dati)).
- **Unmask** rimette i valori reali al posto dei valori fittizi della chiave, e nella versione 2 del
  nodo dice dove può essere rimasto un valore fittizio ([più sotto](#i-valori-fittizi-riscritti-dal-modello)).
  Il server scrive ogni ripristino nel suo registro amministrativo.
- **Forget** toglie dei valori dalla cassaforte della chiave, uno per item (**Value Field**, `value`
  se non indicato), scritti come erano quando sono stati mascherati
  ([dimenticare dei valori](../forget/)).

Un testo a cui il server non risponde, perché il suo revisore locale l'ha fermato o la sua protezione
dai dump l'ha trattenuto, esce con `blocked` e senza testo, così il testo in chiaro non va oltre.

## Un modello che non vede mai i valori

Un workflow che risponde ai messaggi dell'assistenza con un modello:

1. Un trigger riceve il messaggio.
2. **Latet: Mask**, kind **Prose**, maschera il messaggio.
3. Il nodo del modello (OpenAI, Anthropic, Gemini, un AI Agent) riceve nel prompt il messaggio
   mascherato.
4. **Latet: Unmask**, con **Text Field** impostato sul campo che contiene la risposta del modello e
   **Masked Text** sul testo mascherato che il modello ha ricevuto, rimette i valori reali.
5. Il workflow invia le risposte dell'uscita **Restored**; quelle di **Needs Review** passano prima da
   una persona.

Il modello vede solo valori fittizi, sempre gli stessi nei messaggi di uno stesso cliente, e il
cliente legge i valori reali. Dove il modello tiene una conversazione (un AI Agent con memoria), la
sua memoria dovrebbe contenere il messaggio mascherato e la risposta come l'ha scritta il modello, mai
l'output di Unmask: l'API per le applicazioni non marca i valori che restituisce, quindi una risposta
ripristinata e mascherata di nuovo può lasciare uscire in chiaro un valore della modalità dati
rigorosa ([mascherato due volte, ripristinato due volte](../#mascherato-due-volte-ripristinato-due-volte)).
Non dare a un agente AI l'operazione Unmask come strumento:
consegnerebbe al modello proprio i valori che il mascheramento gli tiene nascosti, e un agente legge
solo la prima uscita di un nodo, quindi gli item di Needs Review non gli arriverebbero mai.

## I valori fittizi riscritti dal modello

Un modello non sempre riscrive un valore fittizio come l'ha ricevuto: può raggruppare un IBAN in un
altro modo, togliere il prefisso internazionale da un numero di telefono, o chiamare una persona solo
per nome. Latet dalla 0.18.0 in poi rimette a posto un valore fittizio così dove è sicuro farlo, e dice
dove un valore fittizio può essere rimasto, quando il ripristino chiede quel controllo
([la risposta di un modello](../#la-risposta-di-un-modello)). Unmask nella versione 2 del nodo lo
chiede sempre, e legge la risposta.

Un nodo Latet aggiunto a un workflow con la versione 1.1.0 del pacchetto o successiva è della versione
2 del nodo. Un nodo aggiunto prima resta della versione 1, che funziona come prima salvo la
correzione di Continue On Fail, in ogni operazione (un item non riuscito prosegue con il solo
`error`, più sotto, dove n8n passava avanti l'item che il nodo aveva ricevuto): un'uscita, nessun
Masked Text, nulla letto di ciò che può essere rimasto. Scan, Mask e Forget sono uguali nelle due
versioni, con un'uscita.

- **Masked Text**, sotto Text Field: il testo mascherato che il modello ha ricevuto per l'item, come
  espressione che lo legge dal nodo che l'ha mascherato, per esempio
  `{{ $('Latet Mask').item.json.text }}`. Con questo campo, Latet rimette a posto anche i valori
  fittizi di quel testo che il modello ha riscritto (un nome di battesimo da solo, un numero di
  telefono senza prefisso internazionale), controlla gli altri (le ultime cifre di una carta, un nome
  con altri accenti, una città con il suo nome in un'altra lingua), e non elenca le parole che quel
  testo contiene in chiaro, come il nome dell'agente nelle sue istruzioni. Lasciato vuoto, per questo
  campo non viene inviato nulla, e più item vanno a Needs Review. Compilato, ma senza dare un testo per
  un item, viene inviato come testo vuoto, così un'espressione sbagliata si vede come `shownMismatch`
  dovunque la risposta contenga un valore fittizio intero, invece di far saltare quei controlli.
- **Prendilo dallo stesso item**, con l'espressione dell'item abbinato qui sopra (`.item`): il testo
  mascherato di un altro item viene segnalato solo dove la risposta contiene un valore fittizio intero,
  e una risposta che chiama il cliente solo per nome potrebbe ricevere il nome reale di un altro
  cliente. Per questo il nodo si ferma su un Masked Text che legge gli item di un altro nodo per posizione,
  con `.first()`, `.last()`, qualsiasi `.all(` (`$('Latet Mask').all()[$itemIndex]` è l'item del nodo
  Mask che sta all'indice di questo nodo, e un Filter o un item fallito fra i due lo sposta),
  `.itemMatching(` di un altro indice o `$node["Latet Mask"].json`; l'input di questo nodo per posizione
  (`$input.first()`, `.last()`, `.all()` diverso da `$input.all()[$itemIndex]`, `.itemMatching(` di un
  altro indice); oppure `$items(`, con un errore che dice di leggerlo con `.item` o
  `.itemMatching($itemIndex)`, o di attivare One Masked Text for All Items, senza citare né l'espressione né
  un testo. E quando item di una stessa esecuzione con testi diversi hanno lo stesso identico Masked
  Text, vanno tutti a Needs Review con `sharedMaskedText` impostato, ogni testo inviato senza testo
  mascherato, così nessuna parte di un nome vi torna da sola e un nome da solo resta un valore
  fittizio, elencato `name-part`.
- **One Masked Text for All Items**, nelle opzioni, spenta in modo predefinito: attivala quando ogni
  item ha ricevuto lo stesso testo mascherato, un prompt condiviso o una risposta divisa in item. Il
  nodo accetta allora un Masked Text che legge un altro item, e fa proseguire gli item che ne
  condividono uno come tutti gli altri.
- **A Name Used Alone**, nelle opzioni: Latet rimette a posto una parte del nome di una persona da sola
  (`Ciao Luca,` per il valore fittizio `Luca Ferri`) solo per le persone che il Masked Text dell'item
  nomina, e `restoredParts` conta ognuno di questi punti. **Restore**, il predefinito, fa proseguire
  l'item; **Send to Needs Review** ne fa un item in cui può essere rimasto un valore fittizio.
- **Due uscite, Restored e Needs Review.** Un item va a Needs Review quando nel suo testo ripristinato
  può essere rimasto un valore fittizio (`unrestored` non è vuoto, `not-checked` compreso), quando il
  suo testo contiene un valore fittizio intero che il suo Masked Text non contiene (`shownMismatch`),
  quando il suo Masked Text è anche quello di un altro testo (`sharedMaskedText`), oppure, con A Name
  Used Alone impostato sulla revisione, quando una parte di un nome è tornata da sola. Nessun item va a
  Restored se il server non ha controllato il suo testo.
- **If a Fake May Be Left**, nelle opzioni: **Send to Needs Review**, il predefinito; **Mark the
  Item**, un'uscita, con ogni item che prosegue con i campi qui sotto; oppure **Stop the Workflow**, un
  errore che nomina l'indice dell'item e conta per motivo ciò che può essere rimasto, senza mai citare
  un testo.
- **Campi**, accanto a `restored`: `restoredParts`, quante volte una parte del nome di una persona è
  tornata da sola, contando ogni punto (`null` da un server che non le conta); `unrestored`, i punti
  del testo ripristinato dove può essere rimasto un valore fittizio, ciascuno
  `{type, class, start, end, reason}` con uno dei sette motivi della
  [risposta di un modello](../#la-risposta-di-un-modello), vuoto quando tutto il testo è stato
  controllato e non si è trovato nulla; `shownMismatch`, `true` quando il testo contiene un valore
  fittizio intero che il suo Masked Text non contiene (il testo mascherato di un altro item, il testo in
  chiaro, un testo vuoto), altrimenti `false`; e `sharedMaskedText`, `true` quando un altro item
  dell'esecuzione con un altro testo ha lo stesso Masked Text, altrimenti `false`.

**Un item non riuscito.** Con Continue On Fail, un item non riuscito prosegue con il solo `error`,
senza testo e senza `unrestored`: uno di cui n8n non ha potuto leggere il Masked Text, il campo del
testo o le opzioni (un'espressione il cui nodo non è stato eseguito, o il cui item n8n non sa
abbinare a questo), uno la cui chiamata il server ha rifiutato, uno che Stop the Workflow ha fermato
(gli altri item proseguono), oppure ogni item quando non si sono potute leggere le credenziali o le
opzioni, o quando il Masked Text legge un altro item. Va a Needs Review, oppure, con Mark the Item o
Stop the Workflow, sull'unica uscita, dove un filtro che legge `unrestored`, `shownMismatch` e
`sharedMaskedText` deve controllare anche `error`. Con **On Error** impostato su
*Continue (using error output)*, è n8n stesso a mettere sull'uscita Error l'item che il nodo ha
ricevuto, cioè la risposta del modello non controllata: nemmeno quel ramo deve raggiungere un cliente.

**Un server più vecchio.** Unmask nella versione 2 del nodo, con un server precedente a Latet 0.18.0,
che non dice che cosa può essere rimasto, fallisce con un errore che lo dice invece di far proseguire
i suoi item come controllati: aggiorna il server, oppure usa un nodo della versione 1. Subito dopo
l'aggiornamento del server alla 0.18.0, finché non ha creato le nuove chiavi della cassaforte, ogni
item torna `not-checked` e va a Needs Review.

**Molti item `not-checked`.** Una chiamata consulta la cassaforte della chiave solo fino a un certo
limite, per i suoi item uno dopo l'altro, ogni testo con il suo Masked Text, i due contati insieme:
un item oltre quel limite torna `not-checked`, con tutti gli item che lo seguono nella chiamata, e va
a Needs Review; gli item che lo precedono sono controllati. Un Unmask della versione 2 del nodo invia
100 item per chiamata quando **Batch Size**, nelle opzioni, non è impostato. Una chiamata di 1.000
risposte ordinarie (circa 115 parole, ciascuna con un importo, una data, un riferimento e un IBAN),
ciascuna con il suo Masked Text (istruzioni, poi il messaggio di un cliente lungo quanto la risposta),
viene controllata per intero, quindi il valore predefinito lascia margine. Abbassa Batch Size quando
degli item tornano `not-checked`, e invia un testo molto lungo da solo (Batch Size 1).

**Chiedi al modello di lasciare i valori come sono.** Latet non aggiunge nulla al prompt del modello.
Una riga come questa, nel prompt del nodo del modello, lascia meno valori fittizi per Needs Review:

```text
Copia nomi, numeri, indirizzi e-mail e IBAN esattamente come sono scritti; non riformattarli e non tradurli.
```

## Dove sono conservati i valori fittizi

I valori fittizi, e i valori reali che rappresentano, sono conservati nella cassaforte della chiave
API sul server di Latet che il titolare del workflow gestisce: nel PostgreSQL del server, cifrati con
la chiave dell'identità della chiave API, che a sua volta è cifrata con la chiave principale del server
([cosa conserva il server](../../concepts/server/#cosa-conserva-il-server)). I nodi non ne
conservano nessuno; n8n conserva solo i testi degli item così come passano nel workflow, nelle sue
esecuzioni salvate, come per ogni nodo.

- **Un riavvio non fa perdere nulla**, né di n8n né del server di Latet: un valore mantiene il suo
  valore fittizio, e un testo mascherato l'anno scorso si ripristina ancora.
- **Un valore lascia la cassaforte solo con Forget, o insieme alla sua chiave**
  (`latet server keys remove`). I valori non scadono.
- **Un server che non risponde fa fallire il nodo** (un 503, o una chiamata che non arriva) invece di
  lasciar passare un testo in chiaro: Mask non dà alcun testo, Unmask non ripristina nulla. Con
  Continue On Fail l'item prosegue con `error` e senza testo; con *Continue (using error output)*, n8n
  mette sull'uscita Error l'item che il nodo ha ricevuto, con il testo com'era arrivato: tieni quel
  ramo lontano dal modello e dai clienti.
- **Una chiave principale persa rende la cassaforte illeggibile** per sempre: nessun suo valore
  fittizio si può più ripristinare. Conserva una copia della chiave principale al sicuro, separata dai
  backup del database.

Il [README](https://github.com/Latet-AI/n8n-nodes-latet#readme) del pacchetto elenca ogni campo che i
nodi scrivono e gli errori che danno.
