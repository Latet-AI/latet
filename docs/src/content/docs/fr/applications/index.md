---
title: L'API pour les applications
description: Analyser, masquer et restaurer du texte depuis vos propres programmes, avec une clé d'API d'un serveur Latet.
sidebar:
  label: Vue d'ensemble
---

Latet protège ce qu'un agent envoie à un modèle. Mais les programmes envoient aussi du texte sensible
ailleurs : leurs journaux à Datadog, Splunk ou Elastic, leurs documents à l'index d'une application
RAG. L'API pour les applications permet à un programme de demander à un serveur Latet, avec le jeton
d'une clé d'API :

- d'**analyser** un texte (`scan`) : ce qu'il contient de sensible, et où ;
- de le **masquer** (`mask`) : le même texte, avec des valeurs factices réalistes à la place de ses
  valeurs ;
- de le **restaurer** (`unmask`) : les vraies valeurs à nouveau à la place des valeurs factices ;
- d'**oublier** des valeurs (`forget`) : les retirer du coffre-fort de la clé, quand une personne
  demande que ses données en soient retirées ([oublier des valeurs](forget/)).

C'est une fonction du serveur Latet : les clés d'API et leurs jetons n'existent que là, et une machine
sans serveur n'en a rien. Pour l'essayer sur votre propre machine, lancez-y un serveur Community avec
le profil serveur de `compose.yaml` ([exploitation du serveur](../concepts/server-operations/)).

Ce qu'elle apporte de plus qu'une règle de caviardage :

- **La même valeur factice à chaque fois.** Une valeur reçoit la même valeur factice à chaque appel,
  sur chaque instance du serveur, tant que le coffre-fort de la clé la conserve. Dans un service de
  journaux, les graphiques et les recherches fonctionnent toujours, et l'on peut suivre un client sur
  des jours de journaux sans que personne voie qui il est. Dans un index RAG, une personne reste la
  même personne d'un document à l'autre.
- **Un seul coffre-fort pour tout le flux.** Les documents et les questions masqués avec la même clé
  partagent leurs valeurs factices : un modèle raisonne sur des valeurs factices cohérentes, et
  `unmask` remet les vraies valeurs dans sa réponse.
- **Réversible, sous contrôle.** La restauration est une permission à part, elle n'atteint que les
  valeurs factices de la clé, et chaque restauration par l'API pour les applications est inscrite
  dans le journal d'administration du serveur.

Deux pages décrivent pas à pas les deux usages pour lesquels elle a été conçue : les [journaux](logs/) et le
[RAG](rag/). La [référence HTTP](../reference/apps-api/) donne le contrat pour les programmes dans
n'importe quel langage, et la [description OpenAPI](../../apps-api.openapi.json) de l'API permet d'en
générer un client. Les programmes Python peuvent utiliser le paquet
[`latet-client`](https://pypi.org/project/latet-client/), qui fonctionne avec LangChain, et les
workflows n8n les [nœuds Latet pour n8n](n8n/).

## Un premier appel

Un programme envoie une liste de textes et reçoit une liste en retour, dans le même ordre :

```sh
printf 'Authorization: Bearer %s' "$(cat shop.key)" | curl -sS -H @- \
  -H "Content-Type: application/json" \
  -d '{"texts": ["Remboursez la commande de mario.rossi@acme.it sur IT60X0542811101000000123456, merci."]}' \
  https://latet.acme.lan/_latet/apps/v1/mask
```

```json
{"results": [{"text": "Remboursez la commande de tommaso.gallo@margie-6e5a.example sur IT17F3945471087320356678487, merci.",
  "replacements": [{"type": "EMAIL", "class": "pii", "start": 26, "end": 59},
                   {"type": "IBAN", "class": "pii", "start": 64, "end": 91}],
  "counts": {"EMAIL": 1, "IBAN": 1}}]}
```

`shop.key` contient le premier jeton de la clé, que `keys add` écrit ([plus bas](#clés-dapi-et-jetons)).
`printf`, que le shell exécute lui-même, passe l'en-tête à curl sur son entrée standard (`-H @-`) :
ainsi le jeton n'apparaît pas dans la ligne de commande de curl, où d'autres utilisateurs de la
machine pourraient le lire. Les valeurs factices sont celles de la clé : une autre clé, ou un autre
serveur, en donne d'autres. Avec un jeton qui peut restaurer, le même texte envoyé à
`/_latet/apps/v1/unmask` revient tel qu'il était, avec `"restored": 2` ; envoyé avec
`"check": true`, la réponse dit en plus, par un `unrestored` vide, qu'il n'y reste aucune valeur
factice ([la réponse d'un modèle](#la-réponse-dun-modèle)).

## Clés d'API et jetons

Une clé d'API est un espace sur le serveur : ses règles, son coffre-fort de valeurs factices, son
historique. Elle peut avoir plusieurs **jetons**, les secrets qui agissent dans cet espace, et chaque
jeton a ses propres **permissions** :

| Permission | Ce que le jeton peut faire |
| --- | --- |
| `scan` | Dire ce que contient un texte et où ; il ne change rien. |
| `mask` | Remplacer les valeurs d'un texte par les valeurs factices de la clé. Un jeton qui peut masquer peut aussi analyser. |
| `unmask` | Remettre les vraies valeurs à la place des valeurs factices de la clé. |
| `forget` | Retirer des valeurs du coffre-fort de la clé ([oublier des valeurs](forget/)). Aucune autre permission ne l'inclut. |

Donnez à chaque programme seulement ce dont il a besoin. Une application qui expédie ses journaux a
besoin de `mask` ; l'outil de support qui lit une ligne copiée depuis le service de journaux a besoin
de `unmask` ; une application RAG qui masque ses documents et restaure la réponse du modèle a besoin
des deux.

```sh
latet server --server https://latet.acme.lan keys add "Shop" --out shop.key
latet server --server https://latet.acme.lan keys add-token "Shop" shipper --mask --out shipper.token
latet server --server https://latet.acme.lan keys add-token "Shop" support --unmask --out support.token
latet server --server https://latet.acme.lan keys tokens "Shop"
```

Le premier jeton d'une clé, celui que crée `keys add`, a `scan`, `mask` et `unmask`, tout comme le
jeton de chaque clé créée avant que les jetons aient des permissions : ces clés fonctionnent comme
avant. Aucun d'eux ne peut oublier : `forget` se donne à un jeton à part
(`keys add-token "Shop" erasure --forget`).
Le premier jeton de la clé a aussi une adresse pour les modèles, la
[passerelle](../getting-started/server/#donner-une-clé-dapi-à-un-programme), et sert par elle les
agents de la clé : `keys tokens` le signale par `serves agents (has an address)`, pour qu'il ne soit
pas révoqué à la place d'un jeton ajouté avec les mêmes permissions. Un jeton créé avec
`keys add-token` n'a pas d'adresse, quelles que soient ses
permissions, `--mask --unmask` compris : la passerelle et le bridge du plugin le refusent (403), et il
appelle uniquement l'API pour les applications.

Chaque jeton se révoque séparément : `keys tokens "Shop" --revoke t_4kxq2m7zap` en révoque un par
l'identifiant que `keys tokens` affiche, en quelques secondes sur chaque instance. `keys rotate "Shop"
--token t_4kxq2m7zap --out shipper.token` remplace ce jeton par un nouveau, avec un nouveau secret et
un nouvel identifiant, le même nom et les mêmes permissions ; une clé qui n'a qu'un jeton n'a pas
besoin de `--token`. Chaque changement figure dans le journal d'administration (`token.added`,
`token.revoked`, `key.rotated`), avec les identifiants des jetons, jamais un secret.

L'API pour les applications n'accepte que les jetons des clés d'API : le jeton de la machine d'une
personne est refusé (403), tout comme une requête faite par une page web. Les personnes utilisent
leur tableau de bord.

## Prose et données

`scan` et `mask` prennent un `kind` pour les textes d'un appel :

- `prose` (par défaut) : du texte écrit par des personnes, comme des messages, des tickets et des
  documents. Il est masqué comme la passerelle masque vos propres messages.
- `data` : des journaux, des enregistrements, la sortie d'un programme. Ces données sont masquées comme la
  passerelle masque la sortie d'un outil.

La différence tient à ce qui est probable : dans le profil `balanced`, les noms ne sont cherchés que
dans la prose (avec le [modèle local de noms](../concepts/server-operations/#modèles-de-reconnaissance-sur-un-serveur)
installé sur le serveur), et une suite de chiffres ne compte comme numéro de téléphone que dans la
prose, alors que dans un journal c'est bien plus souvent un identifiant. Avec `phone_regions: [IT]`
dans les règles de la clé, le numéro dans `Appelez-moi demain au 3471234567.` reçoit une valeur factice
en prose et reste tel quel en données. Un document JSON envoyé comme texte est masqué comme du texte,
sa mise en forme conservée, de sorte que les positions de la réponse sont des positions dans ce
document.

## Ce que lit un masquage

`scan` et `mask` utilisent les réglages de la clé tels qu'ils sont à l'arrivée de l'appel : les règles
propres de la clé par-dessus les réglages partagés du serveur, comme le fait la passerelle pour les
requêtes de la clé. Il n'existe pas de règles pour la seule API. On les règle avec
`latet server config --key` et `latet server rules --key`
([réglages partagés et règles des clés d'API](../getting-started/server/#définir-les-réglages-partagés-et-les-règles-des-clés-dapi)).

- **Le relecteur local**, quand les règles de la clé en désignent un, lit chaque texte d'un appel
  `mask` avant la réponse, quoi que dise `llm_review.inline` pour la passerelle : une application n'a
  pas de moment ultérieur. Il dispose de `llm_review.budget_ms` s'il est réglé, sinon de 30 secondes.
  Un texte dont la relecture échoue suit `llm_review.on_failure` : avec `stop` (par défaut) la réponse
  est `blocked`, avec `send` c'est le texte tel que les règles l'ont masqué. Avec un relecteur à
  l'arrêt, chaque texte est donc bloqué jusqu'à ce qu'il réponde à nouveau.
- **`scan` n'exécute pas le relecteur local.** Le relecteur apprend au coffre-fort ce qu'il trouve, et
  l'analyse ne change rien. Sur une clé avec un relecteur, `scan` peut signaler moins que ce que `mask`
  remplace.
- **Le Relecteur en direct ne retient jamais le texte d'une application.** Une application ne peut
  pas attendre une personne : un texte est masqué par les règles et le relecteur local seuls, même
  quand les règles de la clé activent le Relecteur en direct.
- **Le garde-fou anti-extraction** s'applique aux textes `data` comme à la sortie d'un outil : un
  texte qui contient plus de valeurs personnelles que `dump_guard` n'en permet reçoit `blocked`.

Un texte bloqué revient sous la forme `{"blocked": "<raison>"}` sans texte, et la raison ne nomme
aucune valeur. Quand quelque chose a fonctionné en mode réduit pendant l'appel (un détecteur qui n'a
pas pu lire un texte, une relecture qui n'a pas abouti), la réponse le dit dans `"degraded"`, avec le
nom de ce qui était concerné, comme `ner` ou `llm-review`.

## Masqué deux fois, restauré deux fois

`mask` tient pour réelle chaque valeur qu'il trouve, y compris les propres valeurs factices de la
clé : personne ne peut dire, à partir d'une chaîne, si c'est une valeur factice ou une vraie valeur
qui lui ressemble. Un texte masqué deux fois contient des valeurs factices de valeurs factices, et une
restauration le ramène d'un pas en arrière :

| Étape | Texte |
| --- | --- |
| Original | `Écrivez à mario.rossi@acme.it` |
| Masqué | `Écrivez à tommaso.gallo@margie-6e5a.example` |
| Masqué à nouveau | `Écrivez à simone.desantis@humongous-0e54.example` |
| Restauré une fois | `Écrivez à tommaso.gallo@margie-6e5a.example` |

Masquez un texte une seule fois, à partir de son original. La passerelle suit la même règle : un texte
masqué par l'API puis envoyé à un modèle par la passerelle de Latet y est masqué à nouveau, et la
réponse du modèle revient avec les valeurs factices de l'API. C'est pourquoi une application RAG
envoie le texte masqué directement au modèle et restaure la réponse par l'API ([RAG](rag/)).

Quand une conversation avec le modèle continue, renvoyez-lui les textes masqués : vos prompts masqués
et les réponses du modèle telles qu'il les a écrites, avec leurs valeurs factices, jamais les
versions restaurées. Une application détient les deux textes, aussi le coffre-fort d'une clé d'API ne
marque-t-il pas les valeurs qu'il rend, comme le fait la conversation d'un agent par la passerelle
([une fois une valeur rendue](../concepts/production-data/#une-fois-une-valeur-rendue)) : masquée de
nouveau, une réponse restaurée serait masquée comme un texte nouveau, et une valeur que le mode
données strict a masquée dans un tableau sortirait en clair dans la prose. Les agents que le jeton
d'une clé d'API sert par la passerelle partagent ce coffre-fort : rien de ce qui leur est rendu n'est
marqué non plus, et une valeur factice que le modèle écrit comme nombre JSON dans un appel d'outil
reste la valeur factice, signalée, comme dans Latet 0.18.

## La réponse d'un modèle

La restauration remet en place une valeur factice là où le texte la contient telle qu'elle a été
donnée, en majuscules ou en minuscules aussi, ou encodée dans un lien. Un modèle ne la réécrit pas
toujours ainsi : il peut regrouper un IBAN par quatre, retirer l'indicatif international d'un numéro de
téléphone, appeler une personne par son seul prénom, ou écrire le nom d'une ville dans sa propre
langue. Une telle valeur factice n'est pas une fuite, puisque la vraie valeur n'a jamais atteint le
modèle, mais laissée dans la réponse, elle donne à une personne ou à un fichier une valeur fausse : un
client salué par le prénom de la valeur factice, un IBAN factice dans des instructions de paiement.

Depuis Latet 0.18.0, une restauration peut être **vérifiée** : elle remet alors en place une telle
valeur factice là où c'est sûr, dans la présentation que le modèle a choisie, et liste les endroits où
une valeur factice peut encore se trouver. Une restauration est vérifiée quand elle envoie
`"check": true` ou `shown` (ci-dessous), ou quand un administrateur fait vérifier chaque restauration
de sa clé ([plus bas](#chaque-restauration-dune-clé-vérifiée)) ; toute autre est restaurée comme le
faisait Latet 0.17, chaque résultat avec son texte et `restored` seulement, à la même vitesse. Une
restauration vérifiée prend plus de temps : environ le double pour des lignes de journal
([à quelle vitesse](#à-quelle-vitesse)).
[Restaurer les réponses](../concepts/restoring-answers/#ce-qui-revient-ce-qui-est-signalé-ce-qui-nest-pas-détecté)
donne le tableau de ce qui revient, de ce qui est listé et de ce qui n'est pas détecté, ici et dans
les conversations des agents.

Envoyez à côté des textes, dans `shown`, le texte masqué que le modèle a reçu pour chacun :

```sh
printf 'Authorization: Bearer %s' "$(cat support.token)" | curl -sS -H @- \
  -H "Content-Type: application/json" \
  -d '{"texts": ["Fait : le remboursement de tommaso.gallo@margie-6e5a.example part sur IT17 F394 5471 0873 2035 6678 487.",
                 "Nous vous rappellerons au 351 555 0123."],
       "shown": ["Remboursez la commande de tommaso.gallo@margie-6e5a.example sur IT17F3945471087320356678487, merci.",
                 null]}' \
  https://latet.acme.lan/_latet/apps/v1/unmask
```

```json
{"results": [{"text": "Fait : le remboursement de mario.rossi@acme.it part sur IT60 X054 2811 1010 0000 0123 456.",
              "restored": 2, "restored_parts": 0, "unrestored": []},
             {"text": "Nous vous rappellerons au 351 555 0123.", "restored": 0, "restored_parts": 0,
              "unrestored": [{"type": "PHONE", "class": "pii", "start": 26, "end": 38, "reason": "ambiguous"}]}]}
```

L'IBAN revient dans les groupes de quatre du modèle. Le numéro de téléphone du second texte, écrit sans
indicatif international et envoyé sans texte masqué, peut être une valeur factice de la clé comme
n'importe quel autre numéro : il reste tel qu'il est écrit, et son endroit est listé.

**Ce qui revient d'une autre présentation.** Les valeurs factices des numéros de téléphone, des IBAN, des
numéros de carte, des numéros de TVA et des numéros d'identité nationaux, écrites avec leurs lettres et
leurs chiffres dans l'ordre (la clé compacte de la valeur factice) mais avec une autre casse ou d'autres
séparateurs (espaces, tirets, points, barres obliques et parenthèses, un ou deux entre deux caractères,
jamais un saut de ligne), et un numéro de téléphone aussi sans indicatif international. La valeur
revient dans la présentation et la casse du modèle. Une valeur factice ne revient ainsi que si tout ceci
est vrai, et elle est listée comme `ambiguous` sinon :

- `shown` la contient, et au moins 8 de ses lettres et chiffres ont été tirés au hasard (ceux que Latet
  garde de la valeur, comme l'indicatif international et le premier chiffre d'un numéro de téléphone,
  ou qu'il calcule, comme les chiffres de contrôle, ne comptent pas) ; ou, là où `shown` ne la contient
  pas, c'est un IBAN ou un numéro de carte avec au moins 12 caractères tirés, écrit avec toutes ses lettres et tous ses
  chiffres : la plupart des IBAN et des numéros de carte, pas un IBAN de 15 caractères ni un numéro de
  carte de 13 chiffres, et jamais un numéro de téléphone, un numéro de TVA ou un numéro d'identité. Une
  suite de chiffres qui n'est à personne (un numéro de commande, une date) peut égaler par hasard les
  chiffres d'une valeur factice courte, et reviendrait sinon comme le vrai numéro d'un autre client ;
- sa clé compacte est celle des valeurs factices d'une seule valeur du coffre-fort de la clé (un même
  numéro rencontré sous deux présentations compte pour un), et non celle d'une valeur que le coffre-fort
  connaît ou d'une valeur factice qu'il a retirée ;
- la suite ne contient aucune valeur que le coffre-fort connaît, de quelque type que ce soit, et a
  autant de lettres et de chiffres que la valeur ;
- aucune lettre ni aucun chiffre ne lui est collé, et aucun nombre ne la prolonge par-delà un séparateur
  (`347 555 1234 99` est un numéro plus long).

Avec `shown`, une personne dont il contient la valeur factice revient aussi par une partie du nom d'au
moins 3 lettres écrite seule (`Bonjour Luca,` pour la valeur factice `Luca Ferri` donne le vrai
prénom), avec le génitif anglais `'s`, sous la forme `Ferri, Luca`, ou après une initiale (`L. Ferri`
donne la vraie initiale et le vrai nom). Une partie qui est un mot ordinaire ne revient jamais seule :
avec la valeur factice `Luca Gentile`, `Gentile cliente` reste tel qu'il est écrit et, avec `shown`,
est listé `name-part`. Sans `shown`, un nom ne revient qu'entier, car une partie seule peut être un mot
ordinaire ou le nom d'une autre personne. Une partie que deux personnes de `shown` ont en commun, ou un
numéro que deux valeurs revendiquent, n'est pas restaurée. Une formule devant un nom (`M.`, `Mme`,
`Cher`) n'est jamais listée.

**Mode données strict.** Sur une clé dont les règles masquent chaque valeur des documents JSON, des
tableaux et des textes `data` ([mode données strict](../concepts/production-data/#mode-données-strict)),
un code d'au moins 8 lettres et chiffres que `shown` contient revient aussi regroupé autrement, comme
un IBAN, et un montant d'au moins 4 chiffres que `shown` contient revient par sa valeur quand le modèle
l'a écrit avec d'autres séparateurs (`9.974,76` pour `9974.76`), dans la présentation du modèle. Le même
montant arrondi ou tronqué (`9,975` ou `9974`) est listé `number` ; un montant de 3 chiffres ou moins
n'est ni restauré ni listé.

Une valeur factice sans chiffre n'a pas de clé compacte : une valeur sans chiffre dans un champ
auquel vous donnez l'un de ces types (une colonne `iban` qui dit `PAIEMENT DIFFÉRÉ`, avec
`{name: iban, type: IBAN}`) reçoit une valeur factice faite de lettres seules, qui ne revient que
telle qu'elle a été donnée, et dans une autre présentation reste telle qu'elle est écrite, sans être
listée.

**Ce qui peut rester : `unrestored`.** Chaque résultat liste les endroits du texte rendu où une valeur
factice de la clé peut encore se trouver, triés par leur début : `{"type", "class", "start", "end",
"reason"}`, en points de code de ce texte. `type` et `class` sont ceux de la valeur que la valeur
factice peut représenter, vides là où aucune n'est connue. Le texte à cet endroit n'est jamais donné, et
chaque endroit a un seul motif :

| Motif | Ce que c'est | Sans `shown` |
| --- | --- | --- |
| `ambiguous` | Une valeur factice dans une autre présentation qui n'est pas restaurée, car elle peut être celle d'une autre valeur ou ne pas être une valeur factice (un numéro de téléphone sans `shown`, un numéro que deux valeurs partagent), ou une partie d'un nom que deux personnes de `shown` ont en commun. | Listé |
| `name-part` | Un mot d'au moins 3 lettres qui est une partie de la valeur factice d'une personne, non restauré. Avec `shown`, un mot que `shown` contient en clair n'est pas listé. | Listé pour les mots des valeurs factices de personnes, sauf un mot en minuscules et un mot ordinaire |
| `digits` | Les 4 derniers chiffres ou plus d'une valeur factice que `shown` contient, sans le reste (`carte se terminant par 4821`). | Non vérifié |
| `number` | Un montant du mode données strict que `shown` contient, d'au moins 4 chiffres, écrit arrondi ou tronqué (`9,975` ou `9974` pour `9974.76`). | Non vérifié |
| `accents` | Un mot d'une valeur factice que `shown` contient, écrit avec d'autres accents ou sans (`Nicolo` pour `Nicolò`). | Non vérifié |
| `translated` | Une ville de `shown` écrite sous son nom dans une autre langue (`Lucques` pour `Lucca`). | Non vérifié |
| `not-checked` | Le texte, ou son entrée de `shown`, n'a pas pu être lu en entier : l'endroit couvre tout le texte rendu, avec `type` et `class` vides. | Listé |

Un `unrestored` vide signifie que tout le texte a été vérifié et que rien n'a été trouvé. Chaque endroit
reste tel que le modèle l'a écrit : faites lire un texte qui a des endroits par une personne avant qu'il
n'atteigne un client ou un fichier.

**`not-checked`.** Un appel ne consulte le coffre-fort de la clé que jusqu'à une certaine limite, et un
texte lu en partie n'est jamais donné pour vérifié. Ses textes sont lus dans leur ordre, chacun suivi
de son entrée de `shown`, et de leurs lettres et chiffres seules les suites qui contiennent un chiffre
sont recherchées, car toute clé compacte en contient un. Un texte et son entrée de `shown` comptent
ensemble. Un appel de 1 000 réponses ordinaires (environ 115 mots, chacune avec un montant, une date,
une référence et un IBAN) est vérifié en entier, envoyées seules ou chacune avec son prompt comme
`shown` (des instructions, les mêmes pour chaque texte ou propres à chacun, puis le message d'un client
aussi long que la réponse). Des textes et des prompts plus longs ou plus variés en donnent moins.
Au-delà de ce que l'appel consulte, un texte et tous ceux qui le suivent sont `not-checked`, restaurés
sans aucune valeur factice remise en place depuis une autre présentation ; les textes lus avant
restent vérifiés. Envoyez un texte très long dans un appel à lui seul, et envoyez moins de textes par
appel quand des endroits `not-checked` reviennent. Une vérification qui a échoué rend `not-checked`
chaque texte de l'appel, tout comme des textes si nombreux ou si longs que les
recherches de l'appel sur les valeurs factices telles qu'elles ont été données dépassent leurs
limites ; et il en va de même de chaque texte juste après la mise à jour vers la 0.18.0, tant que le
serveur n'a pas créé les nouvelles clés du coffre-fort ([mettre à jour un serveur](#mettre-à-jour-un-serveur)).

**`shown`.** Une liste aussi longue que `texts` : pour chaque texte, le texte masqué que le modèle a
reçu, son prompt, ou `null` là où il n'y en a pas. Omettez la clé quand aucun texte n'en a :
`"shown": null` est refusé (400). Une chaîne vide est une entrée comme une autre. `shown` compte dans la
limite du corps de l'appel. Latet ne lit une entrée que pour les valeurs factices qu'elle contient
telles qu'elles ont été données et pour les mots qu'elle contient en clair : rien d'elle n'est
restauré, rendu, gardé ni journalisé. `shown` ajoute des restaurations et des vérifications pour les
valeurs factices qu'il contient : chaque texte est toujours restauré à partir de tout le coffre-fort et
vérifié, que `shown` soit donné ou non. Sans lui, un numéro de
téléphone dans une autre présentation est listé au lieu d'être restauré, et dans un coffre-fort de
nombreuses personnes la plupart des prénoms courants sont une partie d'une valeur factice, si bien
qu'une réponse qui nomme quelqu'un, par exemple un membre du support qui signe d'un prénom, reçoit un
endroit `name-part`. Avec lui, les mots qu'il contient en clair, comme ce prénom dans les instructions
du modèle, ne sont pas listés.

**Une entrée du même texte.** Chaque entrée doit être le texte masqué que le modèle a reçu pour ce
texte-là. Une entrée erronée n'est repérée, comme `shown_mismatch` (ci-dessous), que là où la réponse
contient une valeur factice entière de la clé que l'entrée ne contient pas. Une réponse qui n'en
contient aucune, par exemple une qui appelle le client par son seul prénom, est lue comme si le modèle
avait reçu l'entrée erronée : un prénom, ou un numéro dans une autre présentation, de la valeur factice
d'un autre client peut y revenir comme la vraie valeur de ce client, et un mot que l'entrée erronée
contient en clair n'est pas listé.

**`shown_mismatch`.** Un résultat dit `"shown_mismatch": true` quand son texte contient une valeur
factice entière de la clé que son entrée de `shown` ne contient pas : l'entrée n'est pas le texte masqué
dont vient cette réponse (celui d'un autre élément, le texte en clair, une entrée vide). Là où il est
signalé, le texte est restauré et vérifié comme sans `shown`, si bien que les parties des noms d'un
autre texte n'y arrivent jamais. Un texte sans valeur factice et une entrée sans valeur factice
correspondent : un ticket sans données personnelles n'est pas signalé. Sinon le champ est absent.

**`restored_parts`.** Un résultat vérifié compte aussi les endroits où une partie de la valeur factice
d'une personne est revenue seule (un prénom, un nom, une initiale avec le nom) : `Bonjour Luca` et
`merci, Luca` dans un même texte en font deux, là où `restored` compte cette personne une fois. Une
partie ne revient seule que pour les personnes de `shown` : une application qui veut faire lire une
telle réponse par une personne d'abord l'envoie en revue quand le nombre dépasse 0, comme le fait
l'option *A Name Used Alone* du nœud n8n.

**Demandez au modèle de garder les valeurs telles quelles.** Latet n'ajoute rien au prompt d'un modèle.
Une ligne comme celle-ci, dans votre propre prompt, laisse moins de valeurs factices à restaurer ou à
lister :

```text
Recopie les noms, numéros, adresses e-mail et IBAN exactement comme ils sont écrits ; ne les reformate pas et ne les traduis pas.
```

`latet-client` 0.2.0 demande la vérification à chaque restauration, envoie `shown` et lit ces champs
([RAG](rag/)), et les nœuds n8n de la version 2 font de même et envoient un élément qui peut contenir
une valeur factice vers une sortie Needs Review ([n8n](n8n/)). Un serveur antérieur à Latet 0.18.0 ne
rend ni `unrestored`, ni `restored_parts`, ni `shown_mismatch`.

### Chaque restauration d'une clé, vérifiée

Une application écrite pour Latet 0.17, comme un nœud n8n de la version 1 ou `latet-client` 0.1.0,
n'envoie ni `check` ni `shown` : sa restauration n'est pas vérifiée, donc une valeur factice que le
modèle a réécrite reste dans le texte, sans que rien ne le dise. Un administrateur peut faire vérifier
chaque restauration de sa clé, sans changer l'application :

```sh
latet server --server https://latet.acme.lan keys check-every-unmask "Shop" on
```

Chaque restauration de la clé restaure alors comme le fait `"check": true`, et rend `unrestored` ; un
client plus ancien lit le texte et `restored`, et laisse les autres champs de côté, si bien qu'un
endroit où une valeur factice peut rester passe sans que personne le voie. Préférez un client qui les
lit : servez-vous de ce réglage le temps de passer à un tel client. `off` le retire. `keys list`
signale une telle clé par `checks every unmask`, chaque instance applique le changement en quelques
secondes, et le journal d'administration l'inscrit (`key.updated`, avec `check_every_unmask`).

## Qui peut apprendre quoi

**La restauration** donne les vraies valeurs des valeurs factices de la clé, quel que soit l'appel ou la
conversation de la clé qui les a créées, même celles de l'an dernier. Elle n'atteint ni les valeurs
factices d'une autre clé ni celles d'une personne : le texte qui n'est pas une valeur factice de la clé
reste tel quel. Le nom d'une personne ne revient qu'entier, ou par une partie là où le `shown` de
l'appel contient la valeur factice de cette personne : une de ses parties seule (un prénom) peut être
un mot ordinaire, ou le nom d'une autre personne. Chaque restauration est inscrite dans le journal
d'administration avant l'envoi de sa réponse (`apps.unmasked`, avec le jeton et des nombres : les
textes et les valeurs restaurées, et pour une restauration vérifiée les textes envoyés avec `shown`,
les valeurs restaurées depuis une autre présentation, les parties de noms restaurées seules, les
endroits listés dans `unrestored`, les textes `not-checked` et ceux avec `shown_mismatch` ; jamais un
texte ni une valeur), et un journal qui ne peut pas l'inscrire refuse
l'appel (503). Le premier jeton de la clé, qui peut analyser, masquer et
restaurer, sert aussi des agents par la passerelle : les originaux sont remis en place dans leurs réponses
comme pour tout agent, sans entrée du journal d'administration à chaque remise en place. Un jeton créé avec
`keys add-token` ne le fait jamais : chacune de ses restaurations est une entrée `apps.unmasked`.
Donnez `unmask` aux outils des
personnes qui peuvent voir les vraies données, et lisez le journal avec
`latet server log --action apps.unmasked`.

**Ce que révèle `unrestored`.** Un jeton qui ne peut que restaurer y apprend quels mots d'un texte sont
une partie de la valeur factice d'une personne de la clé (`name-part`), et qu'un numéro peut être une de
ses valeurs factices dans une autre présentation (`ambiguous`) : jamais laquelle, ni pourquoi elle n'a
pas été restaurée, car chaque endroit a un seul motif et rien de plus. C'est peu à côté de ce que le
même jeton peut déjà faire : restaurer une liste de valeurs factices devinées et voir lesquelles
reviennent. `shown` ne lui donne rien de plus : les parties d'un nom qu'il fait revenir, le jeton les
obtient en restaurant le nom entier.

**Le masquage aussi révèle quelque chose.** Avec un jeton qui peut masquer et un accès aux journaux
masqués, quelqu'un peut confirmer une supposition : masquer `mario.rossi@acme.it` et chercher sa
valeur factice dans les journaux. Si elle y est, Mario Rossi est un client. Donnez donc `mask` aux
seuls programmes qui en ont besoin, gardez le jeton là où ils gardent leurs secrets, et traitez les
journaux masqués comme des données pseudonymes, non anonymes.

**L'analyse aussi révèle quelque chose.** Elle ne crée aucune valeur factice et ne change rien, mais
elle signale les valeurs que le coffre-fort de la clé connaît déjà, où qu'elles apparaissent. Un jeton
qui peut seulement analyser peut donc confirmer qu'une valeur qu'aucun détecteur ne trouverait seul
(un nom dans un texte `data`, une valeur qu'une règle de la clé a trouvée avant d'être retirée) est
l'une de celles de la clé. Donnez `scan` avec le même soin que `mask`.

**L'oubli aussi révèle quelque chose.** Sa réponse dit combien des valeurs le coffre-fort de la clé
contenait : un jeton qui peut oublier peut donc confirmer qu'une valeur est l'une de celles de la clé, comme un jeton
qui peut analyser. Donnez `forget` seulement au processus qui traite les demandes d'effacement ;
chaque oubli figure dans le journal d'administration (`apps.forgotten`, avec le jeton et les nombres,
jamais une valeur).

## Le coffre-fort d'une clé

Le coffre-fort d'une clé conserve chaque valeur que la clé a masquée, avec sa valeur factice, tant que la clé
existe : une restauration fonctionne sur une ligne de journal de l'an dernier, et un client garde la
même valeur factice pendant des années. Les valeurs n'expirent pas : une valeur quitte le coffre-fort
quand elle est oubliée ([oublier des valeurs](forget/)), et toutes partent avec la clé, puisque
`latet server keys remove` efface son espace, et son coffre-fort avec. Une valeur trouvée une fois est masquée
ensuite partout où elle apparaît, même là où aucun détecteur ne la trouverait à nouveau : l'adresse d'un
client qu'une règle de la clé a trouvée une fois, avant que cette règle soit retirée, reste masquée.

Un espace de journaux peut contenir des millions de valeurs : une instance ne garde donc pas le
coffre-fort d'une clé en mémoire. Elle garde les valeurs que la clé a utilisées en dernier
(`key_working_values`, 5 000 par défaut, environ 10 Mio par clé) et les empreintes de tout le
coffre-fort : une empreinte de 64 bits de chaque mot de ses valeurs et de ses valeurs factices,
calculée avec une clé secrète, environ 15 Mo pour un million de valeurs. Les mots d'un appel sont
d'abord cherchés parmi les empreintes : un mot sans empreinte n'est le mot d'aucune valeur ni d'aucune
valeur factice, et PostgreSQL n'est pas interrogé pour lui. Les valeurs et les valeurs factices dont
les mots en ont une sont lues dans PostgreSQL, toutes celles de l'appel en une fois, et chacune est
déchiffrée et comparée au texte avant de masquer ou de restaurer quoi que ce soit, car deux mots
peuvent avoir la même empreinte. Ni les empreintes ni l'index des mots dans PostgreSQL ne
contiennent un mot en clair. Depuis Latet 0.18.0, les empreintes contiennent aussi les clés compactes
du coffre-fort, par lesquelles une restauration vérifiée trouve une valeur factice dans une autre
présentation ([la réponse d'un modèle](#la-réponse-dun-modèle)) : une suite sans empreinte n'est celle
d'aucune entrée, et PostgreSQL n'est interrogé que pour les autres. Avant chaque appel, l'instance lit
dans PostgreSQL le
compteur de modifications de la clé et reprend ce que les autres instances ont gardé ou oublié
depuis : une valeur gardée sur une instance avant le début d'un appel est donc trouvée par cet appel
sur n'importe quelle autre, même quand le message qui l'annonçait s'est perdu. Une clé qui a peu de
valeurs fonctionne de la même façon : seul le coffre-fort d'une personne de 35 000 valeurs ou moins
est gardé entier en mémoire ([exploitation du serveur](../concepts/server-operations/)).

**Secrets collés à d'autres lettres.** Dans PostgreSQL, un secret écrit comme une seule suite de lettres et de
chiffres, sans espace ni ponctuation, est trouvé par son mot, et par ses six premiers et six derniers caractères
quand d'autres lettres ou chiffres y sont collés : d'un côté, au bord de la suite du texte qui le contient, et
des deux côtés (`xhunter2y`), à l'intérieur de cette suite, qu'un appel lit six caractères à la fois. Un appel
lit au plus un million de ces positions : au-delà, ses suites suivantes sont lues par leurs mots et leurs bords
seuls. Un secret de six caractères ou moins, ou dont le mot à un bord collé a six caractères ou moins, n'est
trouvé par aucun mot du texte quand il est collé. Une instance garde donc en mémoire pour de bon les secrets
courts d'une clé, ceux d'une seule suite de 16 caractères ou moins ou avec un mot aussi court à un bord : les
`key_held_secrets` plus récents (1 000 si les réglages du serveur ne disent pas autre chose), trouvés quelle que
soit la façon dont ils sont collés, au-delà du million de positions d'un appel aussi. Un plus ancien, ou un plus
long, est trouvé là où rien ne lui est collé, collé d'un côté quand le mot à ce bord a sept caractères ou plus,
et collé des deux côtés quand il est une seule suite de sept caractères ou plus, dans le million de positions de
l'appel. Augmentez `key_held_secrets` pour une clé qui voit beaucoup de secrets courts, comme un jeton de
session dans chaque ligne de journal : chacun occupe environ 23 Ko sur chaque instance qui sert la clé, surtout
dans le détecteur qui le trouve, et chaque texte que la clé masque ou restaure est parcouru pour le chercher, ce
qui ralentit un peu ses appels. Lors d'une mesure avec Latet 0.10.0 sur la machine de la section [À quelle
vitesse](#à-quelle-vitesse), avec un jeton de session propre à chaque ligne (une valeur de plus à garder dans
chacune), une nouvelle clé qui en gardait 1 000 a masqué 73 lignes par seconde et en a restauré 1 935, contre 75
et 2 103 sans aucun secret gardé. Une valeur factice est trouvée collée comme son secret : elle en garde les
signes à leur place, si bien qu'une valeur factice collée de sorte qu'aucun de ses mots ne soit isolé est celle
d'un secret gardé en mémoire, et est trouvée tant que le secret est gardé. Comme partout dans Latet, une valeur
est reconnue à nouveau à partir de quatre caractères, le nom d'une personne à partir de trois ([valeurs
connues](../concepts/detection/#valeurs-connues)).

**Secrets courts.** Un secret de moins de douze caractères (`password=1234`, un jeton court) reçoit
une valeur factice plus longue, faite des mêmes sortes de caractères, ses signes à leur place : quinze chiffres pour un
nombre (avec son signe et son point décimal, pour qu'un nombre JSON reste un nombre), douze chiffres
hexadécimaux pour une valeur hexadécimale, sinon douze lettres et chiffres. Une valeur factice aussi
courte que sa valeur apparaîtrait par hasard dans les identifiants et les nombres d'autres lignes de
journal, et une restauration changerait des lignes qui n'ont jamais contenu le secret.

Une valeur factice courte que le coffre-fort d'une clé a donnée avant Latet 0.10.2 (huit caractères
ou moins) reste, comme toute valeur factice. `unmask`, qui lit chaque valeur factice du coffre-fort
de la clé, ne la remplace par la valeur que là où elle est un mot entier, sans lettre, chiffre ni
tiret bas à côté. Le prix : là où la valeur d'un tel secret a été masquée dans un mot ou un nombre
plus long (`postgres` dans `postgresql://`, `1234` dans `order_id=9912343`), `unmask` y laisse sa
valeur factice. Une conversation du premier jeton de la clé, par la passerelle ou le plugin, la
restaure comme avant, à l'intérieur d'un mot aussi, puisqu'elle ne restaure que les valeurs factices
qu'on lui a montrées. Tant qu'une instance du serveur exécute encore la 0.10.0, elle donne des
valeurs factices courtes aux nouveaux secrets courts, et celles-ci restent aussi : mettez à jour
chaque instance.

**Ce que conserve un appel qui échoue.** Un appel `mask` qui échoue pendant le masquage (un 507, une
validation qui n'atteint pas PostgreSQL) ne conserve aucune de ses nouvelles valeurs quand il tenait
pour elles l'une des transactions de l'instance, trois à la fois avec le `database_pool` par défaut :
l'espace de la clé les oublie. Quand ces transactions étaient toutes prises, l'appel a conservé chaque nouvelle
valeur au fur et à mesure, et celles-ci restent dans le coffre-fort de la clé. Une erreur après le
masquage, dans la relecture locale ou en préparant la
réponse, survient après la validation : les nouvelles valeurs de l'appel restent aussi. Masquer à
nouveau les textes est sans risque dans tous les cas : une valeur que le coffre-fort a conservée garde
sa valeur factice, et une valeur qu'il a oubliée en reçoit de nouveau une. Un agent de la même clé qui
a utilisé entre-temps, par la passerelle, une valeur oubliée a déjà envoyé sa valeur factice, qu'aucune
restauration ultérieure ne remplacera.

## Limites

- **Le coffre-fort.** Le coffre-fort d'une clé peut contenir les `vault_limit` valeurs du serveur (200 000
  si les réglages du serveur ne disent pas autre chose), ou une limite propre :
  `latet server keys limit "Shop" 5000000` (de 1 000 à 100 000 000 ; `default` lui rend celle du
  serveur). Un coffre-fort plein refuse avec 507 l'appel `mask` qui ajouterait une valeur : rien de
  l'appel n'est renvoyé, rien ne sort en clair. L'état du serveur liste les identités à 90 % de leur
  limite, et la métrique `latet_vault_near_limit` les compte : relevez donc une limite avant qu'elle
  soit atteinte. Chaque instance compte les nouvelles valeurs d'un appel avant de les valider : deux
  instances, ou un appel et un agent de la même clé, peuvent chacun dépasser la limite d'autant de valeurs
  qu'un appel en apporte de nouvelles avant que la valeur suivante soit refusée. Un index des empreintes d'un
  coffre-fort est construit jusqu'à 16 777 216 empreintes, environ huit millions de valeurs du type
  que mesure [à quelle vitesse](#à-quelle-vitesse) : au-delà, aucun index n'est construit tant que
  l'espace de la clé dure, et ses appels cherchent leurs mots dans PostgreSQL seul, plus lentement.
  Depuis Latet 0.18.0, les clés compactes y comptent aussi : un numéro de téléphone ajoute jusqu'à
  quatre empreintes, un IBAN ou un numéro de carte deux, une personne une pour chaque mot d'au moins 3
  lettres de sa valeur factice (deux ou trois). Un coffre-fort dont les mots tiennent, mais pas les mots
  avec les clés compactes, reçoit un index de ses seuls mots, et ses clés compactes sont cherchées dans
  PostgreSQL.
- **Un appel** prend au plus 1 000 textes et l'`apps_request_mb` du serveur (8 Mio si ses réglages ne
  disent pas autre chose, jamais plus que son `max_request_mb` ; le `shown` d'une restauration y
  compte) : un appel attend en mémoire le thread
  de la clé, et `latet-client` découpe une liste plus longue en appels de 8 Mio au plus. Les textes
  dont les mots nomment plus de 100 000 valeurs ou valeurs factices
  du coffre-fort sont refusés en entier avec 422, en mots fixes qui ne nomment aucune valeur : rien
  de l'appel n'est masqué ni restauré, envoyez donc moins de textes par appel. Un 503 est autre
  chose : un stockage du serveur (PostgreSQL, Valkey) n'a pas répondu, ou les réglages de la clé
  étaient en train d'être appliqués à l'arrivée de l'appel ou pendant qu'on y répondait
  (`the settings of this space changed while the call was answered: send it again`), et le même
  appel peut être renvoyé plus tard ([référence HTTP](../reference/apps-api/)).
- **Appels simultanés.** Une clé a au plus `requests_in_flight` requêtes d'applications sur une
  instance (16 si les réglages ne disent pas autre chose) ; au-delà, 429 avec `Retry-After`.

## À quelle vitesse

Les appels d'une clé s'exécutent l'un après l'autre sur une instance, dans le thread de son espace ; les
appels de clés différentes, et ceux qui arrivent sur des instances différentes, s'exécutent en
parallèle. Pour aller plus vite avec une clé, faites tourner plus d'instances derrière le répartiteur de
charge, ou plusieurs workers sur une machine Linux
([plusieurs instances sur une machine](../concepts/server-operations/#plusieurs-instances-sur-une-machine)).

Mesuré avec Latet 0.11 sur une instance (Intel i9-10850K, 64 Go, Windows 10, PostgreSQL 18 dans Docker
Desktop sur la même machine, les réglages par défaut du serveur) : 40 000 lignes de journal d'environ
200 caractères, chacune avec une adresse e-mail et une adresse IPv4 publique, dont la moitié nomme un
client déjà vu, en appels de 500 en `data` ; puis 50 documents d'environ 20 Ko de prose contenant
dix valeurs chacun, un par appel. Les lignes par seconde sont les lignes divisées par le temps qu'ont
pris leurs appels ; le temps d'un document est la médiane de ses 50 appels :

| Le coffre-fort de la clé | Masquage, lignes par seconde | Restauration, lignes par seconde | Un document, masquage / restauration |
| --- | ---: | ---: | ---: |
| Nouveau, apprend ses valeurs au fil de l'eau | 191 | 2 894 | 126 / 31 ms |
| 200 000 valeurs | 871 | 2 960 | 117 / 32 ms |
| 1 000 000 de valeurs | 773 | 2 967 | 124 / 32 ms |

Chaque document apporte des valeurs nouvelles pour la clé, qu'elle écrit dans PostgreSQL en les masquant : les
mêmes 50 documents masqués à nouveau, leurs valeurs connues, ont pris 16,6 ms à 200 000 valeurs et 16,4 ms à
1 000 000 (restauration 23 ms dans les deux cas). Une nouvelle clé écrit aussi la plupart des valeurs de ses
lignes, c'est pourquoi elle en masque moins.

Latet 0.10.0, mesuré de la même façon sur la même machine, masquait 350 et 304 lignes par seconde à
200 000 et 1 000 000 de valeurs et 153 pour une nouvelle clé, en restaurait 2 114 et 2 014, et
masquait un document en 163 à 182 ms. Latet 0.11 visait à masquer au moins 1 000 de ces lignes par
seconde sur une instance à 200 000 et à 1 000 000 de valeurs, et un document en 30 ms ou moins : il en
masque 871 et 773, et un document en 30 ms seulement quand la clé connaît déjà ses valeurs. L'essentiel
du temps d'un appel de masquage va aux détecteurs, et une part à l'attente de PostgreSQL.

Une instance trouve les valeurs d'une clé grâce aux empreintes des mots de son coffre-fort ([le coffre-fort
d'une clé](#le-coffre-fort-dune-clé)), qui occupent environ 15 Mo pour un million de valeurs (14,77 Mo à
1 000 000) et sont construites en arrière-plan pendant que l'espace de la clé s'ouvre : en 1,5 seconde à
1 000 000 de valeurs (la médiane de trois ouvertures, de 1,42 à 1,62 s). Tant qu'elles ne sont pas prêtes, les
appels de la clé cherchent leurs mots dans PostgreSQL seul : lors d'une mesure antérieure avec Latet 0.11,
empreintes désactivées, la clé de 200 000 valeurs a masqué 494 lignes par seconde et en a restauré 1 382. Chaque
appel lit d'abord le compteur de modifications de la clé, 0,51 ms en médiane, et reprend ce qui a changé depuis
: 1,87 ms pour une nouvelle valeur et 2,11 ms pour 100, en médiane aussi. Depuis Latet 0.18.0, l'index contient
aussi les empreintes des clés compactes du coffre-fort ([limites](#limites)), qu'un coffre-fort d'adresses comme
celui-ci n'a pas : un coffre-fort de numéros de téléphone ou d'IBAN occupe davantage.

Dans un appel de textes déjà masqués, seuls les nouveaux sont relus, mais chacun des autres est
encore cherché et comparé à ce que la clé a masqué : 500 textes déjà masqués et un nouveau ont pris
168 ms, le nouveau seul 6,1 ms (médianes de trois exécutions).

Une restauration vérifiée ([la réponse d'un modèle](#la-réponse-dun-modèle)) lit davantage que les
valeurs factices telles qu'elles ont été données. Mesuré avec Latet 0.18.0 sur la même machine, avec
une clé de 200 000 valeurs, les lignes et les documents décrits plus haut, face à la version
précédente, en trois tours (médianes de trois) : une restauration non vérifiée a donné 2 775 lignes
par seconde, un appel de 500 lignes en 178 ms et un document en 32 ms (la version précédente : 2 970,
166 et 32) ; vérifiée, 1 278 lignes par seconde, 376 ms et 47 ms. Un appel de 100 réponses d'environ
115 mots, chacune avec son prompt comme `shown`, a pris 362 ms, là où la version précédente restaurait
les mêmes réponses en 69 ms. Un appel de masquage qui garde 100 nouveaux IBAN a pris 900 ms, contre
672 : chaque nouvelle valeur factice d'un numéro de téléphone, d'un IBAN, d'un numéro de carte, d'un
numéro de TVA ou d'un numéro d'identité est vérifiée dans PostgreSQL au moment où elle est tirée, pour
qu'elle ne prenne jamais la clé compacte d'une autre entrée.

Sur une machine Linux, les workers s'additionnent. Mesuré dans Docker sur la même machine (une
machine virtuelle Linux de 20 processeurs et 16 Go, PostgreSQL 18.6 et Valkey 9.1.2 dans des
conteneurs à côté), avec `latet server run --workers` et une clé d'API de 200 000 valeurs :
200 000 lignes distinctes du type décrit plus haut en appels de 62, quatre connexions par worker,
chaque nombre de workers pendant 20 secondes, la médiane de trois tours ; la mémoire est la mémoire
résidente de chaque worker après les tours :

| Workers | Masquage, lignes par seconde | Restauration, lignes par seconde | Mémoire par worker |
| ---: | ---: | ---: | ---: |
| 1 | 1 190 | 1 947 | 227 Mo |
| 2 | 2 260 | 3 711 | 227 Mo |
| 4 | 4 253 | 6 594 | 216 Mo |
| 8 | 7 477 | 10 147 | 185 Mo |

Huit workers ont masqué 6,28 fois ce qu'en masquait un seul et restauré 5,21 fois, là où Latet 0.11
visait au moins 5 fois pour les deux ; aucun tour à huit workers n'a restauré à moins de 5,07 fois. Le
noyau répartit les connexions entre les workers selon un hachage, non à tour de rôle, si bien que
certains workers en reçoivent plus que d'autres : de 1 à 10 des 32 dans un tour à huit workers. Le
processus qui démarre les workers occupait de 47 à 48 Mo à côté d'eux. Ces appels viennent de
plusieurs connexions à la fois : comparez donc les lignes de ce tableau entre elles, pas avec le
premier tableau.

Écrire de nouvelles valeurs demande des connexions à PostgreSQL : une instance, et chaque worker, en
garde au plus `database_pool` (10 si les réglages du serveur ne disent pas autre chose) pour le
travail de toutes les identités, et laisse trois dixièmes d'entre elles (trois sur dix) être tenues
par des appels qui conservent leurs nouvelles valeurs dans une transaction chacun ; les autres
conservent chaque valeur au fur et à mesure, plus lentement. Augmentez `database_pool` pour une
instance qui masque pour beaucoup de nouvelles clés à la fois, et avec lui le `max_connections` de
PostgreSQL ([exploitation du serveur](../concepts/server-operations/#connexions-limites-et-confiance)).
`scripts/bench_apps.py` dans le dépôt mesure l'un de vos serveurs comme le premier tableau a été
mesuré.

## Mettre à jour un serveur

Latet 0.11 change les tables. Arrêtez chaque instance et chaque worker, sur chaque machine, lancez
`latet server migrate` une fois avec la 0.11, puis démarrez-les tous avec elle
([mettre à jour](../concepts/server-operations/#mettre-à-jour-et-ajouter-des-instances)). Une
instance ne démarre pas sur des tables d'une autre version : aucun appel n'est donc servi entre
l'arrêt et le démarrage, et `latet server migrate` ne change rien tant qu'une instance est en vie,
une de la 0.10 pendant 30 secondes après son arrêt. La migration ajoute à chaque ligne de mot de
chaque coffre-fort une place vide pour son empreinte et pour le numéro de la modification qui l'a
écrite en dernier, avec leurs index : sur une base de données aux gros coffres-forts, elle prend plus
de temps que les migrations précédentes, et les empreintes elles-mêmes sont calculées plus tard, en
arrière-plan.

Un coffre-fort gardé par Latet 0.10 n'a pas encore d'empreintes. Après le redémarrage, la première instance qui
construit l'espace d'une clé répond tout de suite aux appels de la clé, en cherchant leurs mots dans PostgreSQL
comme le faisait la 0.10, et calcule les empreintes du coffre-fort en arrière-plan, une fois, une instance à la
fois ; chaque instance construit ensuite son propre index de ces empreintes et s'en sert. Jusque-là, les appels
de la clé masquent les mêmes valeurs, plus lentement ([à quelle vitesse](#à-quelle-vitesse) : 494 lignes par
seconde à 200 000 valeurs empreintes désactivées, lors d'une mesure antérieure), et aucun n'est refusé pour
autant. Quand les empreintes ne sont pas encore toutes calculées ou qu'un index ne peut pas être construit
(PostgreSQL ou Valkey qui ne répondent pas, une reprise des modifications qui a échoué), les appels restent sur la
recherche dans PostgreSQL jusqu'à ce que l'index soit construit de nouveau : aussitôt quand les empreintes sont
calculées, par cette instance ou une autre, sinon 10, 20 et 30 secondes après chaque essai puis une fois par
minute. Le journal dit une fois quand un index cesse d'être utilisé et une fois quand il l'est de nouveau. Un
coffre-fort au-delà de la taille pour laquelle un index est construit ([limites](#limites)) reste sur la
recherche dans PostgreSQL tant que son espace dure. Les mots eux-mêmes restent tels que la 0.10 les a faits : la
0.11 ne les refait pas.

Une version qui change la façon dont les mots d'un coffre-fort sont faits (le journal des
modifications le dit) refait les mots d'une clé dans la première instance qui construit son espace,
avant que cet espace ne réponde au premier appel de la clé : Latet 0.10.0 y mettait environ 40
secondes pour 200 000 valeurs et quatre minutes et demie pour 1 000 000 sur la machine ci-dessus. Un
appel qui arrive entre-temps attend, et une instance construit quatre espaces à la fois : quelques
grosses clés retardent donc les premiers appels des autres clés sur cette instance. Après une telle
version, envoyez à chaque grosse clé un appel, avec un délai d'attente assez long, avant que ses
programmes ne redémarrent.

Tant que des instances de deux versions tournent côte à côte, ce que permet une version qui garde les
tables, une valeur qu'écrit une instance plus ancienne est trouvée par les plus récentes tant
qu'elles la gardent en mémoire, mais pas dans PostgreSQL avant que l'espace de la clé soit
reconstruit. Quand l'API pour les applications est utilisée, arrêtez chaque instance plus ancienne
avant que les nouvelles démarrent, même quand les tables ne changent pas.

Latet 0.18.0 change aussi les tables : la migration 020 ajoute une table pour les clés compactes des
coffres-forts (celles par lesquelles [la réponse d'un modèle](#la-réponse-dun-modèle) trouve une valeur
factice dans une autre présentation) et un index des entrées de chaque coffre-fort par type, qu'elle
construit en s'exécutant : environ 5 s pour 2 millions d'entrées, 10 à 25 s pour 10 millions, 1 à 2
minutes sur des disques lents ; la migration 021 ajoute à chaque clé d'API le réglage
`check_every_unmask`, désactivé. Arrêtez chaque instance, exécutez `latet server migrate` une fois avec la
0.18.0, puis démarrez-les toutes avec elle
([mettre à jour](../concepts/server-operations/#mettre-à-jour-et-ajouter-des-instances)). La première
instance qui construit l'espace d'une clé crée ensuite les clés compactes de son coffre-fort en arrière-plan,
une fois. Tant qu'elles ne sont pas créées, chaque texte qu'une restauration de cette clé vérifie reçoit
`not-checked`, sans aucune valeur factice remise en place depuis une autre présentation, et une
restauration non vérifiée fonctionne comme avant : pendant ce temps, un workflow n8n avec Unmask dans
la version 2 du nœud envoie ses éléments vers Needs Review.
