---
title: Mascherare i documenti per il RAG
description: Una pipeline LangChain o LangGraph indicizza documenti mascherati, interroga il modello con una domanda mascherata e ripristina la sua risposta.
sidebar:
  label: RAG
---

Un'applicazione RAG invia i suoi documenti due volte: una volta per indicizzarli (a un servizio di
embedding e a un archivio vettoriale), e di nuovo, a pezzi, al modello con ogni domanda. Con l'[API per
le applicazioni](../), i documenti vengono mascherati prima di essere indicizzati, la domanda prima di
essere posta, e la risposta del modello viene ripristinata per la persona che ha chiesto. Il servizio
di embedding, l'archivio e il modello vedono solo valori fittizi; la persona legge i valori reali.

Funziona perché i valori fittizi vengono dalla cassaforte di una sola chiave API: un valore ha lo
stesso valore fittizio in ogni documento e in ogni domanda, così la ricerca trova i documenti del
cliente che una domanda nomina, e il modello capisce che due documenti parlano della stessa persona.

## Il flusso

1. **Indicizza** i documenti mascherati, con un token che può mascherare.
2. **Maschera** la domanda con la stessa chiave.
3. **Cerca** con la domanda mascherata, e **interroga il modello** con la domanda e i documenti
   mascherati. Chiama il modello direttamente, con la tua chiave del provider: non attraverso il
   gateway di Latet, che maschererebbe di nuovo i valori fittizi.
4. **Ripristina** la risposta del modello con un token che può ripristinare, con il prompt che il
   modello ha ricevuto come `shown`, e mostrala alla persona.

```sh
latet server --server https://latet.acme.lan keys add "Support assistant" --out assistant-admin.key
latet server --server https://latet.acme.lan keys add-token "Support assistant" indexer --mask --out indexer.token
latet server --server https://latet.acme.lan keys add-token "Support assistant" assistant --mask --unmask --out assistant.token
```

Il job di indicizzazione tiene `indexer.token`; l'applicazione che risponde tiene `assistant.token`.

## Con LangChain

`pip install "latet-client[langchain]"` aggiunge al client Python un trasformatore di documenti e due
runnable:

```python
from pathlib import Path

from langchain_core.documents import Document
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnablePassthrough
from langchain_core.vectorstores import InMemoryVectorStore
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from latet_client import Latet
from latet_client.langchain import LatetMasker, mask_runnable, unmask_runnable

latet = Latet("https://latet.acme.lan", Path("assistant.token").read_text().strip())

# Index the documents masked: the embeddings service and the store never see a real value.
documents = [
    Document(page_content="Ticket 4411: mario.rossi@acme.it chiede un rimborso su IT60X0542811101000000123456."),
]
store = InMemoryVectorStore(OpenAIEmbeddings())
store.add_documents(LatetMasker(latet).transform_documents(documents))

prompt = ChatPromptTemplate.from_template("Rispondi solo in base a questi ticket.\n\n{context}\n\nDomanda: {question}")


def joined(found: list[Document]) -> str:
    return "\n\n".join(document.page_content for document in found)


# Mask the question, retrieve with it, ask the model directly, unmask its answer with the prompt it was given.
chain = (
    mask_runnable(latet)
    | {"context": store.as_retriever() | joined, "question": RunnablePassthrough()}
    | prompt
    | {
        "text": ChatOpenAI(model="gpt-4.1-mini") | StrOutputParser(),
        "shown": lambda given: given.to_string(),  # the prompt, as the model was given it
    }
    | unmask_runnable(latet)
)

print(chain.invoke("Su quale conto va il rimborso per mario.rossi@acme.it?"))
```

Che cosa vede ciascuno, per esempio:

| | Testo |
| --- | --- |
| L'archivio | `Ticket 4411: tommaso.gallo@margie-6e5a.example chiede un rimborso su IT17F3945471087320356678487.` |
| Il modello, quando riceve la domanda | `Su quale conto va il rimborso per tommaso.gallo@margie-6e5a.example?` |
| Il modello, quando risponde | `Il rimborso va su IT17 F394 5471 0873 2035 6678 487.` |
| La persona | `Il rimborso va su IT60 X054 2811 1010 0000 0123 456.` |

`unmask_runnable` prende la sola risposta del modello, oppure una mappa
`{"text": risposta, "shown": prompt}`, con `shown` il prompt che il modello ha ricevuto, domanda e
documenti trovati così come sono stati formattati: una stringa, il valore di un template di prompt o un
messaggio. I valori fittizi che contiene sono allora noti come quelli che il modello ha visto, quindi
un valore fittizio che il modello ha riscritto torna dove è sicuro farlo (l'IBAN qui sopra, raggruppato
a quattro a quattro; il solo nome di una persona; un numero di telefono senza prefisso internazionale)
e gli altri vengono controllati ([la risposta di un modello](../#la-risposta-di-un-modello)). Passa
tutto il prompt, non solo la domanda: i documenti contengono valori fittizi che la domanda mascherata
non ha. Il runnable restituisce solo il testo ripristinato; `unmask_runnable(latet, result=True)`
restituisce l'intero risultato, con `unrestored`, `shown_mismatch` e `restored_parts`, per una catena
che guarda dove può essere ancora rimasto un valore fittizio prima che la risposta prosegua. Ogni
ripristino di `latet-client` 0.2.0 chiede al server di controllarlo, il che richiede più tempo di un
semplice ripristino ([quanto è veloce](../#quanto-è-veloce)).

`LatetMasker` restituisce copie dei documenti con il testo mascherato e, nei loro metadati,
`latet_counts`: quanti valori di ciascun tipo sono stati mascherati. Viene mascherato solo il testo,
non i metadati: non metterci valori sensibili, oppure mascherali tu con `latet.mask`. Quando il
server blocca un documento (`blocked`), `LatetMasker` solleva `Blocked` con il suo indice e non
restituisce nulla, così nessun documento di quel gruppo viene indicizzato senza essere mascherato.

Con un client `AsyncLatet`, `atransform_documents` e `ainvoke` fanno lo stesso senza bloccare.

## Con LangGraph

`mask_runnable` prende una stringa e restituisce una stringa; `unmask_runnable` prende una stringa, il
messaggio di un modello di chat (`AIMessage`) o la mappa qui sopra, e restituisce una stringa. In un
grafo il cui stato contiene più di una stringa, chiama il client nei nodi, e tieni nello stato il
prompt che il modello ha ricevuto:

```python
def take_question(state: State) -> dict:
    return {"question": latet.mask(state["question"]).text}


def give_answer(state: State) -> dict:
    found = latet.unmask(state["answer"], shown=state["prompt"])
    # unrestored is None from a server before Latet 0.18.0, which checks nothing
    checked = found.unrestored is not None and not found.unrestored and not found.shown_mismatch
    return {"answer": found.text, "checked": checked}
```

Un testo mascherato è `None` quando il server lo ha bloccato (`blocked` dice perché): decidi nel nodo
che cosa vede la persona in quel caso. Una risposta non `checked` (un punto in `unrestored`, uno
`shown_mismatch`, o un server che non ha controllato nulla) può contenere ancora un valore fittizio:
falla leggere prima a una persona, con i suoi punti, che dicono dove guardare. `shown` va sempre
nominato (`shown=`), così una risposta e il suo prompt non vengono mai scambiati. Per una lista di
risposte, è un solo prompt per tutte quando tutte rispondono a quello, oppure una lista lunga quanto la
loro (`None` dove non c'è), ciascuna voce il prompt della propria risposta: il prompt di un'altra
risposta viene segnalato come `shown_mismatch` solo dove la risposta contiene un valore fittizio
intero, e una risposta che chiama qualcuno solo per nome potrebbe ricevere il nome di un'altra persona
([una voce dello stesso testo](../#la-risposta-di-un-modello)).

## Da sapere

- **Una chiave per raccolta.** I documenti e le domande di un'applicazione condividono una chiave. Due
  chiavi danno due serie di valori fittizi, e una domanda mascherata con l'altra chiave non trova i
  suoi documenti.
- **I nomi** vengono trovati dal modello locale dei nomi installato sul server
  ([modelli di riconoscimento su un server](../../concepts/server-operations/#modelli-di-riconoscimento-su-un-server)),
  nei documenti inviati come `prose`, il valore predefinito. Senza di esso, il revisore locale del
  server, quando le regole della chiave ne indicano uno, li trova, ma non è infallibile; i termini
  della chiave riconoscono i nomi che conosci.
- **Che cosa ripristina `unmask`.** I valori fittizi che il modello scrive così come li ha ricevuti,
  in maiuscolo, o codificati in un link; da Latet 0.18.0, anche un IBAN raggruppato a quattro a
  quattro e, con il prompt come `shown`, un numero di telefono senza prefisso internazionale o il solo
  nome di una persona. Ciò che non può ripristinare in sicurezza lo elenca in `unrestored`, come lo ha
  scritto il modello; ciò che non può vedere affatto (una parafrasi, un soprannome, un numero scritto in
  lettere) è nella tabella di
  [ripristinare le risposte](../../concepts/restoring-answers/#che-cosa-torna-che-cosa-viene-segnalato-che-cosa-non-si-vede).
  Chiedi al modello, nel prompt, di citare nomi, indirizzi e numeri esattamente
  come li scrivono i documenti ([una riga per farlo](../#la-risposta-di-un-modello)).
- **Un prompt lungo.** Il prompt passato come `shown` viene letto nella stessa chiamata della
  risposta, e una chiamata consulta la cassaforte della chiave solo fino a un certo limite: una risposta
  il cui prompt contiene molti documenti lunghi può tornare `not-checked`, senza alcuno dei suoi
  valori fittizi ripristinato da un altro formato. Se succede, cerca meno pezzi, o più brevi.
- **Una conversazione che prosegue.** Per il turno successivo tieni la domanda mascherata e la
  risposta del modello come l'ha scritta, e ripristina solo ciò che legge una persona: l'API per le
  applicazioni non marca nulla di ciò che restituisce, quindi una risposta ripristinata inviata di
  nuovo al modello viene mascherata come testo nuovo
  ([mascherato due volte, ripristinato due volte](../#mascherato-due-volte-ripristinato-due-volte)).
- **Indicizza dagli originali.** Per indicizzare di nuovo un documento, maschera il suo originale: gli
  stessi valori ricevono gli stessi valori fittizi. Mascherare una copia già mascherata dà valori
  fittizi di valori fittizi, che un solo ripristino riporta indietro di un passo soltanto.
- **Liste lunghe.** Una chiamata accetta fino a 1.000 testi e l'`apps_request_mb` del server; il
  client divide una lista più lunga in più chiamate, una dopo l'altra. Un valore che solo una chiamata
  successiva insegna alla cassaforte (per esempio un nome che il revisore trova in un documento) non
  viene mascherato nei documenti delle chiamate precedenti: tieni in una sola chiamata i documenti che
  vanno mascherati insieme. Un documento di circa 20 KB richiede circa 120 ms per essere mascherato
  quando i suoi valori sono nuovi, 32 ms per essere ripristinato e 47 ms per un ripristino controllato,
  su un'istanza ([le misure](../#quanto-è-veloce)).
- **Chi ripristina.** Ogni ripristino è nel registro amministrativo del server. Uno strumento che
  risponde a molte persone scrive una voce per ogni chiamata; registrare chi ha chiesto spetta
  all'applicazione.
