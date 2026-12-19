---
title: Enmascarar documentos para RAG
description: Un pipeline de LangChain o LangGraph indexa documentos enmascarados, pregunta al modelo con una pregunta enmascarada y restaura su respuesta.
sidebar:
  label: RAG
---

Una aplicación RAG envía sus documentos dos veces: una para indexarlos (a un servicio de embeddings y
a un almacén vectorial), y otra, por fragmentos, al modelo con cada pregunta. Con la
[API para aplicaciones](../), los documentos se enmascaran antes de indexarlos, la pregunta antes de
hacerla, y la respuesta del modelo se restaura para la persona que preguntó. El servicio de
embeddings, el almacén y el modelo solo ven valores ficticios; la persona lee los valores reales.

Funciona porque los valores ficticios vienen de la caja fuerte de una sola clave de API: un valor
tiene el mismo valor ficticio en cada documento y en cada pregunta, así que la búsqueda encuentra los
documentos del cliente que nombra una pregunta, y el modelo entiende que dos documentos hablan de la
misma persona.

## El flujo

1. **Indexa** los documentos enmascarados, con un token que puede enmascarar.
2. **Enmascara** la pregunta con la misma clave.
3. **Busca** con la pregunta enmascarada, y **pregunta al modelo** con la pregunta y los documentos
   enmascarados. Llama al modelo directamente, con tu propia clave del proveedor: no a través de la
   puerta de enlace de Latet, que volvería a enmascarar los valores ficticios.
4. **Restaura** la respuesta del modelo con un token que puede restaurar, con el prompt que recibió el
   modelo como `shown`, y muéstrasela a la persona.

```sh
latet server --server https://latet.acme.lan keys add "Support assistant" --out assistant-admin.key
latet server --server https://latet.acme.lan keys add-token "Support assistant" indexer --mask --out indexer.token
latet server --server https://latet.acme.lan keys add-token "Support assistant" assistant --mask --unmask --out assistant.token
```

El trabajo de indexación tiene `indexer.token`; la aplicación que responde tiene `assistant.token`.

## Con LangChain

`pip install "latet-client[langchain]"` añade al cliente de Python un transformador de documentos y dos
runnables:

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
    Document(page_content="Ticket 4411: mario.rossi@acme.it pide un reembolso a IT60X0542811101000000123456."),
]
store = InMemoryVectorStore(OpenAIEmbeddings())
store.add_documents(LatetMasker(latet).transform_documents(documents))

prompt = ChatPromptTemplate.from_template("Responde solo a partir de estos tickets.\n\n{context}\n\nPregunta: {question}")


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

print(chain.invoke("¿Adónde debe ir el reembolso de mario.rossi@acme.it?"))
```

Lo que ve cada uno, por ejemplo:

| | Texto |
| --- | --- |
| El almacén | `Ticket 4411: tommaso.gallo@margie-6e5a.example pide un reembolso a IT17F3945471087320356678487.` |
| El modelo, al recibir la pregunta | `¿Adónde debe ir el reembolso de tommaso.gallo@margie-6e5a.example?` |
| El modelo, al responder | `El reembolso va a IT17 F394 5471 0873 2035 6678 487.` |
| La persona | `El reembolso va a IT60 X054 2811 1010 0000 0123 456.` |

`unmask_runnable` toma la respuesta del modelo sola, o un diccionario
`{"text": respuesta, "shown": prompt}`, con `shown` el prompt que recibió el modelo, la pregunta y los
documentos encontrados tal como se formatearon: una cadena, el valor de una plantilla de prompt o un
mensaje. Los valores ficticios que contiene se conocen entonces como los que vio el modelo, así que un
valor ficticio que el modelo reescribió vuelve donde es seguro (el IBAN de arriba, agrupado de cuatro
en cuatro; el nombre de pila de una persona solo; un número de teléfono sin prefijo internacional) y
los demás se comprueban ([la respuesta de un modelo](../#la-respuesta-de-un-modelo)). Pasa el prompt
entero, no solo la pregunta: los documentos contienen valores ficticios que la pregunta enmascarada no
tiene. El runnable devuelve solo el texto restaurado; `unmask_runnable(latet, result=True)` devuelve el
resultado entero, con `unrestored`, `shown_mismatch` y `restored_parts`, para una cadena que mira dónde
puede quedar aún un valor ficticio antes de que la respuesta siga. Cada restauración de `latet-client`
0.2.0 pide al servidor que la compruebe, lo que tarda más que una restauración simple
([velocidad](../#velocidad)).

`LatetMasker` devuelve copias de los documentos con el texto enmascarado y, en sus metadatos,
`latet_counts`: cuántos valores de cada tipo se enmascararon. Solo se enmascara el texto, no los
metadatos: deja fuera de ellos los valores sensibles, o enmascáralos tú con `latet.mask`. Cuando el
servidor bloquea un documento (`blocked`), `LatetMasker` lanza `Blocked` con su índice y no devuelve
nada, así que ningún documento de ese lote se indexa sin enmascarar.

Con un cliente `AsyncLatet`, `atransform_documents` y `ainvoke` hacen lo mismo sin bloquear.

## Con LangGraph

`mask_runnable` toma una cadena y devuelve una cadena; `unmask_runnable` toma una cadena, el mensaje
de un modelo de chat (`AIMessage`) o el diccionario de arriba, y devuelve una cadena. En un grafo cuyo
estado contiene más que una cadena, llama al cliente en los nodos, y guarda en el estado el prompt que
recibió el modelo:

```python
def take_question(state: State) -> dict:
    return {"question": latet.mask(state["question"]).text}


def give_answer(state: State) -> dict:
    found = latet.unmask(state["answer"], shown=state["prompt"])
    # unrestored is None from a server before Latet 0.18.0, which checks nothing
    checked = found.unrestored is not None and not found.unrestored and not found.shown_mismatch
    return {"answer": found.text, "checked": checked}
```

Un texto enmascarado es `None` cuando el servidor lo bloqueó (`blocked` dice por qué): decide en el
nodo qué ve entonces la persona. Una respuesta que no es `checked` (un punto en `unrestored`, un
`shown_mismatch`, o un servidor que no comprobó nada) aún puede contener un valor ficticio: haz que una
persona la lea primero, con sus puntos, que dicen dónde mirar. `shown` siempre se nombra (`shown=`),
para que una respuesta y su prompt nunca se intercambien. Para una lista de respuestas, es un solo
prompt para todas cuando todas responden a él, o una lista tan larga como la suya (`None` donde no lo
hay), cada entrada el prompt de su propia respuesta: el prompt de otra respuesta solo se marca como
`shown_mismatch` donde la respuesta contiene un valor ficticio entero, y una respuesta que llama a
alguien solo por su nombre de pila podría recibir el nombre de pila de otra persona
([una entrada del mismo texto](../#la-respuesta-de-un-modelo)).

## Conviene saber

- **Una clave por colección.** Los documentos y las preguntas de una aplicación comparten una clave.
  Dos claves dan dos juegos de valores ficticios, y una pregunta enmascarada con la otra clave no
  encuentra sus documentos.
- **Los nombres** los encuentra el modelo de nombres local instalado en el servidor
  ([modelos de reconocimiento en un servidor](../../concepts/server-operations/#modelos-de-reconocimiento-en-un-servidor)),
  en los documentos enviados como `prose`, el valor predeterminado. Sin él, el revisor local del
  servidor, cuando las reglas de la clave indican uno, los encuentra sin garantías; los términos de la
  clave detectan los nombres que conoces.
- **Lo que restaura `unmask`.** Los valores ficticios que el modelo escribe tal como se le dieron, en
  mayúsculas, o codificados en un enlace; desde Latet 0.18.0, también un IBAN agrupado de cuatro en
  cuatro y, con el prompt como `shown`, un número de teléfono sin prefijo internacional o el nombre de
  pila de una persona solo. Lo que no puede restaurar con seguridad lo enumera en `unrestored`, tal
  como lo escribió el modelo; lo que no puede ver en absoluto (una paráfrasis, un apodo, un número
  escrito en letras) está en la tabla de
  [restaurar las respuestas](../../concepts/restoring-answers/#qué-vuelve-de-qué-se-informa-qué-no-se-detecta).
  Pide al modelo, en el prompt, que cite nombres, direcciones y números
  exactamente como los escriben los documentos ([una línea para ello](../#la-respuesta-de-un-modelo)).
- **Un prompt largo.** El prompt que se pasa como `shown` se lee en la misma llamada que la respuesta,
  y una llamada consulta la caja fuerte de la clave solo hasta cierto límite: una respuesta cuyo prompt
  contiene muchos documentos largos puede volver `not-checked`, sin ninguno de sus valores ficticios
  restaurado desde otro formato. Si pasa, busca menos fragmentos, o más cortos.
- **Una conversación que sigue.** Guarda para el turno siguiente la pregunta enmascarada y la
  respuesta del modelo tal como la escribió, y restaura solo lo que lee una persona: la API para
  aplicaciones no marca nada de lo que devuelve, así que una respuesta restaurada que se envía de
  nuevo al modelo se enmascara como texto nuevo
  ([enmascarado dos veces, restaurado dos veces](../#enmascarado-dos-veces-restaurado-dos-veces)).
- **Indexa a partir de los originales.** Para volver a indexar un documento, enmascara su original:
  los mismos valores reciben los mismos valores ficticios. Enmascarar una copia ya enmascarada da
  valores ficticios de valores ficticios, que una sola restauración solo devuelve un paso atrás.
- **Listas largas.** Una llamada admite hasta 1000 textos y el `apps_request_mb` del servidor; el
  cliente divide una lista más larga en varias llamadas, una tras otra. Un valor que solo enseña a la
  caja fuerte una llamada posterior (por ejemplo, un nombre que el revisor encuentra en un documento)
  no se enmascara en los documentos de las llamadas anteriores: mantén en una sola llamada los
  documentos que deben enmascararse juntos. Un documento de unos 20 KB tarda unos 120 ms en
  enmascararse cuando sus valores son nuevos, 32 ms en restaurarse y 47 ms en una restauración
  comprobada, en una instancia ([las mediciones](../#velocidad)).
- **Quién restaura.** Cada restauración está en el registro de administración del servidor. Una
  herramienta que responde a muchas personas escribe una entrada por llamada; registrar quién preguntó
  le corresponde a la aplicación.
