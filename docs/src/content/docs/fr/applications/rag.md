---
title: Masquer les documents pour le RAG
description: Un pipeline LangChain ou LangGraph indexe des documents masqués, interroge le modèle avec une question masquée et restaure sa réponse.
sidebar:
  label: RAG
---

Une application RAG envoie ses documents deux fois : une fois pour les indexer (à un service
d'embeddings et à une base vectorielle), et à nouveau, par morceaux, au modèle avec chaque question.
Avec l'[API pour les applications](../), les documents sont masqués avant d'être indexés, la question
avant d'être posée, et la réponse du modèle est restaurée pour la personne qui a posé la question. Le
service d'embeddings, la base et le modèle ne voient que des valeurs factices ; la personne lit les
vraies valeurs.

Cela fonctionne parce que les valeurs factices viennent du coffre-fort d'une seule clé d'API : une
valeur a la même valeur factice dans chaque document et dans chaque question, de sorte que la
recherche trouve les documents du client qu'une question nomme, et que le modèle comprend que deux
documents parlent de la même personne.

## Le flux

1. **Indexez** les documents masqués, avec un jeton qui peut masquer.
2. **Masquez** la question avec la même clé.
3. **Cherchez** avec la question masquée, et **interrogez le modèle** avec la question et les
   documents masqués. Appelez le modèle directement, avec votre propre clé de fournisseur : pas par la
   passerelle de Latet, qui masquerait à nouveau les valeurs factices.
4. **Restaurez** la réponse du modèle avec un jeton qui peut restaurer, avec le prompt que le modèle a
   reçu comme `shown`, et montrez-la à la personne.

```sh
latet server --server https://latet.acme.lan keys add "Support assistant" --out assistant-admin.key
latet server --server https://latet.acme.lan keys add-token "Support assistant" indexer --mask --out indexer.token
latet server --server https://latet.acme.lan keys add-token "Support assistant" assistant --mask --unmask --out assistant.token
```

La tâche d'indexation détient `indexer.token` ; l'application qui répond détient `assistant.token`.

## Avec LangChain

`pip install "latet-client[langchain]"` ajoute au client Python un transformateur de documents et deux
runnables :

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
    Document(page_content="Ticket 4411 : mario.rossi@acme.it demande un remboursement sur IT60X0542811101000000123456."),
]
store = InMemoryVectorStore(OpenAIEmbeddings())
store.add_documents(LatetMasker(latet).transform_documents(documents))

prompt = ChatPromptTemplate.from_template("Réponds uniquement d'après ces tickets.\n\n{context}\n\nQuestion : {question}")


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

print(chain.invoke("Où doit aller le remboursement de mario.rossi@acme.it ?"))
```

Ce que voit chacun, par exemple :

| | Texte |
| --- | --- |
| La base | `Ticket 4411 : tommaso.gallo@margie-6e5a.example demande un remboursement sur IT17F3945471087320356678487.` |
| Le modèle, interrogé | `Où doit aller le remboursement de tommaso.gallo@margie-6e5a.example ?` |
| Le modèle, en réponse | `Le remboursement va sur IT17 F394 5471 0873 2035 6678 487.` |
| La personne | `Le remboursement va sur IT60 X054 2811 1010 0000 0123 456.` |

`unmask_runnable` prend la réponse du modèle seule, ou un dictionnaire
`{"text": réponse, "shown": prompt}`, avec `shown` le prompt que le modèle a reçu, question et
documents trouvés tels qu'ils ont été mis en forme : une chaîne, la valeur d'un modèle de prompt ou un
message. Les valeurs factices qu'il contient sont alors connues comme celles que le modèle a vues, si
bien qu'une valeur factice que le modèle a réécrite revient là où c'est sûr (l'IBAN ci-dessus, regroupé
par quatre ; le prénom seul d'une personne ; un numéro de téléphone sans indicatif international) et
que les autres sont vérifiées ([la réponse d'un modèle](../#la-réponse-dun-modèle)). Passez tout le
prompt, pas seulement la question : les documents contiennent des valeurs factices que la question
masquée n'a pas. Le runnable ne renvoie que le texte restauré ; `unmask_runnable(latet, result=True)`
renvoie le résultat entier, avec `unrestored`, `shown_mismatch` et `restored_parts`, pour une chaîne
qui regarde où une valeur factice a pu rester avant que la réponse continue. Chaque restauration de
`latet-client` 0.2.0 demande au serveur de la vérifier, ce qui prend plus de temps qu'une simple
restauration ([à quelle vitesse](../#à-quelle-vitesse)).

`LatetMasker` renvoie des copies des documents avec le texte masqué et, dans leurs métadonnées,
`latet_counts` : combien de valeurs de chaque type ont été masquées. Seul le texte est masqué, pas les
métadonnées : n'y mettez pas de valeurs sensibles, ou masquez-les vous-même avec `latet.mask`. Quand le
serveur bloque un document (`blocked`), `LatetMasker` lève `Blocked` avec son index et ne renvoie rien :
aucun document de ce lot n'est indexé sans être masqué.

Avec un client `AsyncLatet`, `atransform_documents` et `ainvoke` font de même sans bloquer.

## Avec LangGraph

`mask_runnable` prend une chaîne et renvoie une chaîne ; `unmask_runnable` prend une chaîne, le
message d'un modèle de chat (`AIMessage`) ou le dictionnaire ci-dessus, et renvoie une chaîne. Dans un
graphe dont l'état contient plus qu'une chaîne, appelez le client dans les nœuds, et gardez dans l'état
le prompt que le modèle a reçu :

```python
def take_question(state: State) -> dict:
    return {"question": latet.mask(state["question"]).text}


def give_answer(state: State) -> dict:
    found = latet.unmask(state["answer"], shown=state["prompt"])
    # unrestored is None from a server before Latet 0.18.0, which checks nothing
    checked = found.unrestored is not None and not found.unrestored and not found.shown_mismatch
    return {"answer": found.text, "checked": checked}
```

Un texte masqué vaut `None` quand le serveur l'a bloqué (`blocked` dit pourquoi) : décidez dans le nœud
ce que la personne voit alors. Une réponse qui n'est pas `checked` (un endroit dans `unrestored`, un
`shown_mismatch`, ou un serveur qui n'a rien vérifié) peut encore contenir une valeur factice : faites-la
d'abord lire par une personne, avec ses endroits, qui disent où regarder. `shown` est toujours nommé
(`shown=`), pour qu'une réponse et son prompt ne soient jamais inversés. Pour une liste de réponses,
c'est un seul prompt pour toutes quand toutes y répondent, ou une liste aussi longue que la leur (`None`
là où il n'y en a pas), chaque entrée étant le prompt de sa propre réponse : le prompt d'une autre
réponse n'est signalé comme `shown_mismatch` que là où la réponse contient une valeur factice entière,
et une réponse qui appelle quelqu'un par son seul prénom pourrait recevoir le prénom d'une autre
personne ([une entrée du même texte](../#la-réponse-dun-modèle)).

## À savoir

- **Une clé par collection.** Les documents et les questions d'une application partagent une clé.
  Deux clés donnent deux jeux de valeurs factices, et une question masquée avec l'autre clé ne trouve
  pas ses documents.
- **Les noms** sont trouvés par le modèle local de noms installé sur le serveur
  ([modèles de reconnaissance sur un serveur](../../concepts/server-operations/#modèles-de-reconnaissance-sur-un-serveur)),
  dans les documents envoyés en `prose`, la valeur par défaut. Sans lui, le relecteur local du
  serveur, quand les règles de la clé en désignent un, les trouve, sans garantie ; les termes de la clé
  repèrent les noms que vous connaissez.
- **Ce que restaure `unmask`.** Les valeurs factices que le modèle écrit telles qu'elles lui ont été
  données, en majuscules, ou encodées dans un lien ; depuis Latet 0.18.0, aussi un IBAN regroupé par
  quatre et, avec le prompt comme `shown`, un numéro de téléphone sans indicatif international ou le
  prénom seul d'une personne. Ce qu'il ne peut pas restaurer sans risque, il le liste dans
  `unrestored`, tel que le modèle l'a écrit ; ce qu'il ne peut pas voir du tout (une paraphrase, un
  surnom, un nombre écrit en lettres) est dans le tableau de
  [restaurer les réponses](../../concepts/restoring-answers/#ce-qui-revient-ce-qui-est-signalé-ce-qui-nest-pas-détecté).
  Demandez au modèle, dans le prompt, de citer les noms,
  adresses et numéros exactement comme les documents les écrivent
  ([une ligne pour cela](../#la-réponse-dun-modèle)).
- **Un prompt long.** Le prompt passé comme `shown` est lu dans le même appel que la réponse, et un
  appel ne consulte le coffre-fort de la clé que jusqu'à une certaine limite : une réponse dont le
  prompt contient beaucoup de longs documents peut revenir `not-checked`, sans qu'aucune de ses
  valeurs factices soit restaurée depuis une autre présentation. Si c'est le cas, cherchez moins de
  morceaux, ou des morceaux plus courts.
- **Une conversation qui continue.** Gardez pour le tour suivant la question masquée et la réponse
  du modèle telle qu'il l'a écrite, et ne restaurez que ce qu'une personne lit : l'API pour les
  applications ne marque rien de ce qu'elle rend, si bien qu'une réponse restaurée envoyée de nouveau
  au modèle est masquée comme un texte nouveau
  ([masqué deux fois, restauré deux fois](../#masqué-deux-fois-restauré-deux-fois)).
- **Indexez à partir des originaux.** Pour indexer à nouveau un document, masquez son original : les
  mêmes valeurs reçoivent les mêmes valeurs factices. Masquer une copie déjà masquée donne des valeurs
  factices de valeurs factices, qu'une seule restauration ne ramène que d'un pas.
- **Listes longues.** Un appel prend jusqu'à 1 000 textes et l'`apps_request_mb` du serveur ; le
  client découpe une liste plus longue en plusieurs appels, l'un après l'autre. Une valeur que seul un
  appel ultérieur apprend au coffre-fort (un nom que le relecteur trouve dans un document, par
  exemple) n'est pas masquée dans les documents des appels précédents : gardez dans un même appel les
  documents qui doivent être masqués ensemble. Un document d'environ 20 Ko prend environ 120 ms à
  masquer quand ses valeurs sont nouvelles, 32 ms à restaurer et 47 ms pour une restauration vérifiée,
  sur une instance ([les mesures](../#à-quelle-vitesse)).
- **Qui restaure.** Chaque restauration figure dans le journal d'administration du serveur. Un outil
  qui répond à beaucoup de personnes écrit une entrée par appel ; qui a posé la question, c'est à
  l'application de le consigner.
