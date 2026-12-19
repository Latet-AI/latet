---
title: Dokumente für RAG maskieren
description: Eine LangChain- oder LangGraph-Pipeline indiziert maskierte Dokumente, fragt das Modell mit einer maskierten Frage und stellt seine Antwort wieder her.
sidebar:
  label: RAG
---

Eine RAG-Anwendung sendet ihre Dokumente zweimal: einmal zum Indizieren (an einen Embedding-Dienst und
einen Vektorspeicher) und erneut, in Stücken, mit jeder Frage an das Modell. Mit der
[API für Anwendungen](../) werden die Dokumente maskiert, bevor sie indiziert werden, die Frage, bevor
sie gestellt wird, und die Antwort des Modells wird für die Person wiederhergestellt, die gefragt hat.
Der Embedding-Dienst, der Speicher und das Modell sehen nur Ersatzwerte; die Person liest die echten
Werte.

Das funktioniert, weil die Ersatzwerte aus dem Tresor eines einzigen API-Schlüssels stammen: Ein Wert
hat in jedem Dokument und in jeder Frage denselben Ersatzwert. So findet die Suche die Dokumente des
Kunden, den eine Frage nennt, und das Modell erkennt, dass zwei Dokumente von derselben Person
sprechen.

## Der Ablauf

1. **Indizieren** Sie die Dokumente maskiert, mit einem Token, das maskieren darf.
2. **Maskieren** Sie die Frage mit demselben Schlüssel.
3. **Suchen** Sie mit der maskierten Frage, und **fragen Sie das Modell** mit der maskierten Frage und
   den maskierten Dokumenten. Rufen Sie das Modell direkt auf, mit Ihrem eigenen Anbieterschlüssel:
   nicht über das Gateway von Latet, das die Ersatzwerte erneut maskieren würde.
4. **Stellen Sie** die Antwort des Modells mit einem Token, das wiederherstellen darf, **wieder her**,
   mit dem Prompt, den das Modell bekommen hat, als `shown`, und zeigen Sie sie der Person.

```sh
latet server --server https://latet.acme.lan keys add "Support assistant" --out assistant-admin.key
latet server --server https://latet.acme.lan keys add-token "Support assistant" indexer --mask --out indexer.token
latet server --server https://latet.acme.lan keys add-token "Support assistant" assistant --mask --unmask --out assistant.token
```

Der Indizierungsjob erhält `indexer.token`; die Anwendung, die antwortet, erhält `assistant.token`.

## Mit LangChain

`pip install "latet-client[langchain]"` ergänzt den Python-Client um einen Dokument-Transformer und
zwei Runnables:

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
    Document(page_content="Ticket 4411: mario.rossi@acme.it bittet um eine Erstattung auf IT60X0542811101000000123456."),
]
store = InMemoryVectorStore(OpenAIEmbeddings())
store.add_documents(LatetMasker(latet).transform_documents(documents))

prompt = ChatPromptTemplate.from_template("Antworte nur anhand dieser Tickets.\n\n{context}\n\nFrage: {question}")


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

print(chain.invoke("Wohin geht die Erstattung für mario.rossi@acme.it?"))
```

Was jeder sieht, zum Beispiel:

| | Text |
| --- | --- |
| Der Speicher | `Ticket 4411: tommaso.gallo@margie-6e5a.example bittet um eine Erstattung auf IT17F3945471087320356678487.` |
| Das Modell, gefragt | `Wohin geht die Erstattung für tommaso.gallo@margie-6e5a.example?` |
| Das Modell, antwortend | `Die Erstattung geht auf IT17 F394 5471 0873 2035 6678 487.` |
| Die Person | `Die Erstattung geht auf IT60 X054 2811 1010 0000 0123 456.` |

`unmask_runnable` nimmt die Antwort des Modells allein oder eine Zuordnung
`{"text": Antwort, "shown": Prompt}`, mit `shown` als dem Prompt, den das Modell bekommen hat, Frage
und gefundene Dokumente so, wie sie formatiert wurden: eine Zeichenkette, der Wert einer Prompt-Vorlage
oder eine Nachricht. Die Ersatzwerte darin gelten dann als die, die das Modell gesehen hat, sodass ein
Ersatzwert, den das Modell umgeschrieben hat, zurückkommt, wo das sicher ist (die IBAN oben, in
Vierergruppen gegliedert; der Vorname einer Person allein; eine Telefonnummer ohne Landesvorwahl), und
die anderen geprüft werden ([die Antwort eines Modells](../#die-antwort-eines-modells)). Übergeben Sie
den ganzen Prompt, nicht nur die Frage: Die Dokumente enthalten Ersatzwerte, die die maskierte Frage
nicht hat. Das Runnable gibt nur den wiederhergestellten Text zurück;
`unmask_runnable(latet, result=True)` gibt das ganze Ergebnis zurück, mit `unrestored`,
`shown_mismatch` und `restored_parts`, für eine Kette, die nachsieht, wo noch ein Ersatzwert übrig sein
kann, bevor die Antwort weitergeht. Jede Wiederherstellung von `latet-client` 0.2.0 verlangt vom Server
die Prüfung, was länger dauert als eine einfache Wiederherstellung ([wie schnell es
ist](../#wie-schnell-es-ist)).

`LatetMasker` gibt Kopien der Dokumente zurück, mit dem maskierten Text und in ihren Metadaten
`latet_counts`: wie viele Werte jedes Typs maskiert wurden. Nur der Text wird maskiert, nicht die
Metadaten: Halten Sie sensible Werte daraus fern, oder maskieren Sie sie selbst mit `latet.mask`.
Wenn der Server ein Dokument stoppt (`blocked`), löst `LatetMasker` `Blocked` mit seinem Index aus und
gibt nichts zurück, sodass kein Dokument dieses Stapels unmaskiert indiziert wird.

Mit einem `AsyncLatet`-Client tun `atransform_documents` und `ainvoke` dasselbe, ohne zu blockieren.

## Mit LangGraph

`mask_runnable` nimmt eine Zeichenkette und gibt eine Zeichenkette zurück; `unmask_runnable` nimmt eine
Zeichenkette, die Nachricht eines Chat-Modells (`AIMessage`) oder die Zuordnung oben und gibt eine
Zeichenkette zurück. In einem Graphen, dessen Zustand mehr als eine Zeichenkette enthält, rufen Sie den
Client in den Knoten auf und halten im Zustand den Prompt fest, den das Modell bekommen hat:

```python
def take_question(state: State) -> dict:
    return {"question": latet.mask(state["question"]).text}


def give_answer(state: State) -> dict:
    found = latet.unmask(state["answer"], shown=state["prompt"])
    # unrestored is None from a server before Latet 0.18.0, which checks nothing
    checked = found.unrestored is not None and not found.unrestored and not found.shown_mismatch
    return {"answer": found.text, "checked": checked}
```

Ein maskierter Text ist `None`, wenn der Server ihn gestoppt hat (`blocked` sagt, warum):
Entscheiden Sie im Knoten, was die Person dann sieht. Eine Antwort, die nicht `checked` ist (eine
Stelle in `unrestored`, ein `shown_mismatch` oder ein Server, der nichts geprüft hat), kann noch einen
Ersatzwert enthalten: Geben Sie sie zuerst einer Person zum Lesen, mit ihren Stellen, die sagen, wo man
hinsehen muss. `shown` wird immer benannt (`shown=`), damit eine Antwort und ihr Prompt nie vertauscht
werden. Für eine Liste von Antworten ist es ein einziger Prompt für alle, wenn alle ihn beantworten,
oder eine Liste so lang wie ihre (`None`, wo es keinen gibt), jeder Eintrag der Prompt seiner eigenen
Antwort: Der Prompt einer anderen Antwort wird nur dort als `shown_mismatch` markiert, wo die Antwort
einen ganzen Ersatzwert enthält, und eine Antwort, die jemanden nur beim Vornamen nennt, könnte den
Vornamen einer anderen Person zurückbekommen
([ein Eintrag zum selben Text](../#die-antwort-eines-modells)).

## Gut zu wissen

- **Ein Schlüssel pro Sammlung.** Die Dokumente und die Fragen einer Anwendung teilen sich einen
  Schlüssel. Zwei Schlüssel ergeben zwei Sätze von Ersatzwerten, und eine mit dem anderen Schlüssel
  maskierte Frage findet ihre Dokumente nicht.
- **Namen** findet das auf dem Server installierte lokale Namensmodell
  ([Erkennungsmodelle auf einem Server](../../concepts/server-operations/#erkennungsmodelle-auf-einem-server)),
  in Dokumenten, die als `prose` gesendet werden, dem Standard. Ohne es findet sie der lokale
  Prüfer des Servers, wenn die Regeln des Schlüssels einen festlegen, ohne Gewähr; die
  Begriffe des Schlüssels fangen die Namen ab, die Sie kennen.
- **Was `unmask` wiederherstellt.** Die Ersatzwerte, die das Modell so schreibt, wie sie ihm gegeben
  wurden, in Großbuchstaben oder in einem Link kodiert; seit Latet 0.18.0 auch eine in Vierergruppen
  gegliederte IBAN und, mit dem Prompt als `shown`, eine Telefonnummer ohne Landesvorwahl oder den
  Vornamen einer Person allein. Was es nicht sicher wiederherstellen kann, listet es in `unrestored`
  auf, so wie das Modell es geschrieben hat; was es gar nicht sehen kann (eine Umschreibung, einen
  Spitznamen, eine Zahl in Worten), steht in der Tabelle von
  [Antworten wiederherstellen](../../concepts/restoring-answers/#was-zurückkommt-was-gemeldet-wird-was-nicht-erkannt-wird).
  Bitten Sie das Modell im Prompt, Namen, Adressen und
  Nummern genau so zu zitieren, wie die Dokumente sie schreiben
  ([eine Zeile dafür](../#die-antwort-eines-modells)).
- **Ein langer Prompt.** Der als `shown` übergebene Prompt wird im selben Aufruf wie die Antwort
  gelesen, und ein Aufruf schlägt im Tresor des Schlüssels nur bis zu einer Grenze nach: Eine Antwort,
  deren Prompt viele lange Dokumente enthält, kann `not-checked` zurückkommen, ohne dass einer ihrer
  Ersatzwerte aus einer anderen Schreibweise wiederhergestellt wird. Suchen Sie dann weniger oder
  kürzere Stücke heraus.
- **Eine Unterhaltung, die weitergeht.** Behalten Sie für die nächste Runde die maskierte Frage
  und die Antwort des Modells, so wie es sie geschrieben hat, und stellen Sie nur wieder her, was eine
  Person liest: Die API für Anwendungen markiert nichts, was sie zurückgibt, daher wird eine
  wiederhergestellte Antwort, die erneut an das Modell geht, als neuer Text maskiert
  ([zweimal maskiert, zweimal wiederhergestellt](../#zweimal-maskiert-zweimal-wiederhergestellt)).
- **Aus den Originalen indizieren.** Um ein Dokument erneut zu indizieren, maskieren Sie sein Original:
  Dieselben Werte erhalten dieselben Ersatzwerte. Eine bereits maskierte Kopie zu maskieren ergibt
  Ersatzwerte von Ersatzwerten, die eine einzige Wiederherstellung nur um einen Schritt zurückführt.
- **Lange Listen.** Ein Aufruf nimmt bis zu 1.000 Texte und das `apps_request_mb` des Servers; der
  Client teilt eine längere Liste in mehrere Aufrufe nacheinander auf. Ein Wert, den erst ein
  späterer Aufruf dem Tresor beibringt (etwa ein Name, den der Prüfer in einem Dokument findet), wird
  in den Dokumenten der früheren Aufrufe nicht maskiert: Halten Sie Dokumente, die gemeinsam maskiert
  werden müssen, in einem Aufruf zusammen. Ein Dokument von etwa 20 KB braucht auf einer Instanz etwa
  120 ms zum Maskieren, wenn seine Werte neu sind, 32 ms zum Wiederherstellen und 47 ms für eine
  geprüfte Wiederherstellung ([die Messungen](../#wie-schnell-es-ist)).
- **Wer wiederherstellt.** Jede Wiederherstellung steht im Administrationsprotokoll des Servers. Ein
  Tool, das vielen Personen antwortet, schreibt einen Eintrag pro Aufruf; wer gefragt hat,
  protokolliert die Anwendung.
