---
title: Restaurer les réponses
description: Ce qui revient des valeurs factices qu'un modèle a réécrites, ce que Latet signale là où une valeur factice a pu rester, ce qu'il ne peut pas voir, et la règle qui bloque un appel d'outil.
---

Un modèle qui a reçu des valeurs factices les écrit dans sa réponse, et Latet remet en place les
vraies valeurs avant que votre agent, ou votre application, la lise. Un modèle n'écrit pas toujours une
valeur factice telle qu'il l'a reçue : il peut regrouper un IBAN autrement, retirer l'indicatif
international d'un numéro de téléphone, appeler une personne par son seul prénom ou écrire le nom d'une
ville dans sa propre langue. Une telle valeur factice n'est pas une fuite, puisque la vraie valeur n'a
jamais atteint le modèle, mais laissée dans la réponse, elle donne une valeur fausse à qui la lit : un
fichier écrit avec un IBAN factice, un client salué par un nom factice.

Depuis Latet 0.18.0, Latet remet en place une telle valeur factice là où c'est sûr, dans la présentation
que le modèle a choisie, et signale chaque endroit où une valeur factice a pu rester. Cette page dit ce
que cela couvre dans la conversation d'un agent, par la passerelle ou par le plugin de Claude Code, et
dans une restauration de l'[API pour les applications](../../applications/#la-réponse-dun-modèle), qui a ses
propres règles sur ce qu'elle restaure (`shown`, `check`).

## Ce qui revient

- **Une valeur factice telle qu'elle a été donnée**, en majuscules ou en minuscules aussi, ou encodée
  dans un lien, comme avant.
- **Un numéro dans une autre présentation.** Un numéro de téléphone, un IBAN, un numéro de carte, un
  numéro de TVA ou un numéro d'identité national écrit avec ses lettres et ses chiffres dans l'ordre,
  mais avec d'autres séparateurs ou une autre casse (un IBAN en groupes de quatre, `347-555-1234`, un
  numéro de téléphone sans indicatif international) : la valeur revient dans la présentation et la
  casse du modèle. Là où la suite pourrait être autre chose (une autre valeur du coffre-fort l'a, ou une
  valeur factice abandonnée, ou deux valeurs la partagent), là où une lettre ou un chiffre y est collé,
  ou là où un numéro plus long la prolonge (`347 555 1234 99`), elle reste telle qu'elle est écrite et
  elle est signalée `ambiguous`.
- **Une partie du nom d'une personne.** Un prénom ou un nom seul (`Bonjour Luca,` pour la valeur
  factice `Luca Ferri`), avec le génitif anglais `'s`, sous la forme `Ferri, Luca`, ou avec une
  initiale (`L. Ferri` donne la vraie initiale et le vrai nom). Une partie qui est un mot ordinaire ne
  revient jamais seule : avec la valeur factice `Luca Gentile`, `Gentile cliente` reste tel qu'il est
  écrit, comme `the Green button`. Une valeur factice d'un seul mot qui est un mot ordinaire
  (`Serena`) ne revient que telle qu'elle est écrite : en minuscules ou en majuscules
  (`una giornata serena`, `SERENA`), elle reste telle qu'elle est écrite, signalée `name-part` là
  où cette personne est dans le périmètre. Une partie que les valeurs factices de deux personnes partagent
  reste la valeur factice et elle est signalée `ambiguous`, et chaque nom complet revient quand même.
  Un prénom que le modèle a traduit (`Luke` pour `Luca`) n'est pas deviné : il reste tel qu'il est
  écrit.
- **Codes et montants du mode données strict.** Un code que le
  [mode données strict](../production-data/#mode-données-strict) a masqué, d'au moins 8 lettres et
  chiffres, revient aussi regroupé autrement, comme un IBAN. Un montant d'au moins 4 chiffres écrit avec
  d'autres séparateurs (`9.974,76` pour `9974.76`) revient par sa valeur dans les arguments d'un appel
  d'outil, dans la présentation du modèle, à n'importe quel tour d'une conversation à laquelle il a
  été montré (avant Latet 0.19.0, seulement quand la requête à laquelle répond la réponse l'apportait
  pour la première fois) ; dans le texte de la réponse, il reste tel qu'il est écrit et il est signalé
  `number`, comme un montant arrondi ou tronqué (`9,975`, `9974`) partout. Une valeur factice écrite
  comme nombre JSON a ses propres règles ([nombres dans un appel
  d'outil](#nombres-dans-un-appel-doutil)).

Une conversation ne restaure que les valeurs factices qui lui ont été montrées : une valeur factice d'une
autre conversation, ou d'une clé d'API, reste telle qu'elle est écrite et n'est pas signalée. Une
restauration de l'API pour les applications restaure chaque valeur factice du coffre-fort de la clé, et une
partie d'un nom seule uniquement pour les personnes dont le `shown` de la restauration contient la valeur factice.

## Ce qui revient, ce qui est signalé, ce qui n'est pas détecté

Chaque ligne est une manière dont un modèle a réécrit une valeur factice ; chaque colonne un chemin :

- **Restauration** : une restauration de l'API pour les applications qui ne demande aucune vérification (la
  restauration de Latet 0.17) ;
- **Vérifiée** : une restauration avec `"check": true` et sans `shown`, ou d'une clé qui vérifie chaque
  restauration ;
- **`shown`** : une restauration avec `shown`, comme l'envoie `latet-client` 0.2.0, et le nœud n8n de
  la version 2 quand son Masked Text est rempli ;
- **Réponse** : le texte de la réponse dans une conversation, par la passerelle ou par le plugin de
  Claude Code ;
- **Appel d'outil** : les arguments d'un appel d'outil, par la passerelle ;
- **Entrée d'outil** : l'entrée d'un outil dans Claude Code avec le plugin, telle que son hook
  l'envoie.

`R` : la valeur revient, dans la présentation du modèle. Un motif : l'endroit est signalé, avec ce
motif (deux quand les deux s'appliquent). `R, d'un autre` : la valeur d'un autre client revient, comme
la donne un `shown` erroné. `-` : non détecté, laissé tel qu'il est écrit sans que rien soit dit.
`s.o.` : sans objet, ce n'est pas un cas de ce chemin. `tests/data/coverage-matrix.md`, dans le dépôt,
est le tableau que les tests écrivent en exécutant chaque ligne sur chaque chemin ; celui-ci est
comparé avec lui.

| Ce que le modèle a écrit | Restauration | Vérifiée | `shown` | Réponse | Appel d'outil | Entrée d'outil |
| --- | --- | --- | --- | --- | --- | --- |
| La valeur factice entière d'une personne, telle qu'elle a été donnée | R | R | R | R | R | R |
| La valeur factice entière d'une personne en majuscules | R | R | R | R | R | R |
| La valeur factice entière d'une personne en minuscules | R | R | R | R | R | R |
| Une adresse e-mail, telle qu'elle a été donnée | R | R | R | R | R | R |
| Un IBAN, tel qu'il a été donné | R | R | R | R | R | R |
| Un numéro de téléphone, tel qu'il a été donné | R | R | R | R | R | R |
| Un numéro de carte, tel qu'il a été donné | R | R | R | R | R | R |
| Une ville, telle qu'elle a été donnée | R | R | R | R | R | R |
| Une entreprise, telle qu'elle a été donnée | R | R | R | R | R | R |
| Une adresse e-mail en majuscules | R | R | R | R | R | R |
| Un IBAN en minuscules | - | R | R | R | R | R |
| Une ville en majuscules | R | R | R | R | R | R |
| Une ville en minuscules | R | R | R | R | R | R |
| Une entreprise en majuscules | R | R | R | R | R | R |
| Une entreprise en minuscules | R | R | R | R | R | R |
| Un IBAN sans espaces | - | R | R | R | R | R |
| Un IBAN en groupes de trois | - | R | R | R | R | R |
| Un IBAN en minuscules, ses groupes reliés par des tirets | - | R | R | R | R | R |
| Un IBAN collé à `IBAN:` | - | R | R | R | R | R |
| Un numéro de carte sans espaces | - | R | R | R | R | R |
| Un numéro de carte en groupes reliés par des tirets | - | R | R | R | R | R |
| Un numéro de téléphone sans espaces | - | `ambiguous` | R | R | R | R |
| Un numéro de téléphone sans `+39` | - | `ambiguous` | R | R | R | R |
| Un numéro de téléphone écrit `338-914-0233` | - | `ambiguous` | R | R | R | R |
| Un numéro de téléphone écrit `(338) 914 0233` | - | `ambiguous` | R | R | R | R |
| Un numéro de téléphone dans un lien `tel:` | - | `ambiguous` | R | R | R | R |
| Un numéro de téléphone dans un lien `wa.me` | - | `ambiguous` | R | R | R | R |
| Un numéro de téléphone en JSON, comme nombre | - | `ambiguous` | R | R | R | R |
| Un numéro de téléphone en JSON, comme chaîne | - | `ambiguous` | R | R | R | R |
| Un numéro de téléphone écrit `0039...` | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un numéro de téléphone précédé d'un `0` | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un numéro de téléphone encodé pour une URL (`%2B39...`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un IBAN collé à un mot (`IBANIT60...`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un numéro de téléphone coupé sur deux lignes | - | - | `ambiguous` | `ambiguous` | `digits` | `ambiguous` |
| Un numéro de téléphone coupé par la mise en forme (`**338** 9140233`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un numéro de téléphone coupé par du HTML (`<b>338</b>9140233`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un numéro de téléphone coupé par une virgule | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un numéro de téléphone coupé par trois séparateurs (` - `) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Les 4 derniers chiffres d'un IBAN (`se terminant par 3456`) | - | - | `digits` | `digits` | `digits` | `digits` |
| Les 4 derniers chiffres d'un numéro de carte | - | - | `digits` | `digits` | `digits` | `digits` |
| Un IBAN masqué (`IT60 **** 3456`) | - | - | `digits` | `digits` | `digits` | `digits` |
| Un IBAN sans son code pays | - | - | `digits` | `digits` | `digits` | `digits` |
| Les 3 derniers chiffres d'un numéro de carte | - | - | - | - | - | - |
| Les 6 premiers chiffres d'un numéro de carte | - | - | - | - | - | - |
| Un numéro de téléphone écrit en lettres | - | - | - | - | - | - |
| Un numéro de téléphone en chiffres pleine chasse | - | - | - | - | - | - |
| Un prénom seul | - | `name-part` | R | R | R | R |
| Un nom seul | - | `name-part` | R | R | R | R |
| Un prénom avec `'s` | - | `name-part` | R | R | R | R |
| `Nom, Prénom` | - | `name-part` | R | R | R | R |
| Un nom en minuscules | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Un prénom seul que les valeurs factices de deux personnes partagent | - | `name-part` | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Une initiale et le nom (`F. Rizzo`) | - | `name-part` | R | R | R | R |
| Le prénom traduit (`Fabian Rizzo`) | - | `name-part` | R | R | R | R |
| Un surnom ou un diminutif (`Fabietto`) | - | - | - | - | - | - |
| Un nom translittéré (`Фабио Риццо`) | - | - | - | - | - | - |
| Un nom sans ses accents (`Nicolo Zanardi` pour `Nicolò Zanardi`) | - | `name-part` | R + `accents` | R + `accents` | R + `accents` | R + `accents` |
| Une partie qui est un mot ordinaire (`Gentile cliente`, la valeur factice étant `Luca Gentile`) | R | R | R + `name-part` | R + `name-part` | R + `name-part` | R + `name-part` |
| Une valeur factice inventée par analogie (`fabio.rizzo@example.com`) | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Une entreprise sans sa forme juridique | - | - | - | - | - | - |
| Une entreprise avec `S.r.l.` au lieu de `Srl` | - | - | - | - | - | - |
| Une ville par son nom dans une autre langue, dans le tableau (`Lucques`) | - | - | `translated` | `translated` | `translated` | `translated` |
| Une ville par son nom dans une autre langue, hors du tableau (`Florence` pour `Firenze`) | - | - | - | - | - | - |
| Une adresse e-mail avec des initiales en majuscules | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Une adresse e-mail écrite en toutes lettres | R | R | R + `name-part` | R + `name-part` | R + `name-part` | R + `name-part` |
| La partie locale d'une adresse e-mail seule | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Un prénom tiré d'une adresse factice (`Bonjour Nicola,`) | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Le domaine d'une adresse e-mail seul | R | R | R | R | R | R |
| La valeur factice d'un autre client, telle qu'elle a été donnée | R | R | R + `shown_mismatch` | - | - | - |
| L'IBAN d'un autre client, regroupé autrement | - | R | R + `shown_mismatch` | - | - | - |
| Un `shown` erroné (celui d'un autre client) et `Bonjour Fabio,` | - | `name-part` | R, d'un autre | s.o. | s.o. | s.o. |
| Un montant avec d'autres séparateurs (`9,974.76`) | - | - | R | `number` | R | R |
| Un montant écrit `9.974,76` | - | - | R | `number` | R | R |
| Un montant arrondi (`9,975`) | - | - | `number` | `number` | `number` | `number` |
| Un montant tronqué (`9974`) | - | - | `number` | `number` | `number` | `number` |
| Un code regroupé autrement (`AFT86593438`) | - | - | R | R | R | R |
| Un montant de 3 chiffres (`99.7`) | - | - | - | - | - | - |
| Un IBAN regroupé autrement dans un texte au-delà de ce qu'un appel consulte (un long tableau de nombres) | - | `ambiguous` + `not-checked` | `ambiguous` + `not-checked` | R | R | R |
| Un IBAN regroupé autrement là où le coffre-fort de la conversation n'a pas pu être interrogé | s.o. | s.o. | s.o. | `ambiguous` + `not-checked` | `ambiguous` + `not-checked` | `ambiguous` + `not-checked` |

Quelques lignes demandent un mot de plus :

- **Sans `shown` ni conversation** (la colonne *Vérifiée*), une valeur factice ne revient d'une autre
  présentation que là où elle ne peut pas être celle d'une autre valeur : la plupart des IBAN et des
  numéros de carte, jamais un numéro de téléphone, et une partie d'un nom ne revient jamais seule.
- **Le prénom traduit** : le nom revient, et le prénom traduit reste tel que le modèle l'a écrit, sans
  que rien soit dit. **Un nom sans ses accents** : le nom revient, et le prénom est signalé `accents`.
- **Un mot ordinaire** : la valeur factice entière `Luca Gentile` revient, et `Gentile` seul reste tel
  qu'il est écrit (signalé `name-part` là où cette personne est dans le périmètre).
- **Une adresse e-mail écrite en toutes lettres** (`luca point ferri arobase ...`) : son domaine
  revient, et les mots de sa partie locale sont signalés.
- **Un autre client** dans une conversation : une valeur factice qui ne lui a jamais été montrée reste
  telle qu'elle est écrite.
- **Un numéro de téléphone en JSON, comme nombre**, dans un appel ou une entrée d'outil : à sa place
  reviennent les chiffres du vrai numéro, comme nombre, avec l'indicatif du pays là où le modèle l'a
  écrit dans la valeur factice.
- **`translated`** connaît les noms dans d'autres langues des trois villes d'où Latet tire les valeurs
  factices de villes et que d'autres langues nomment autrement : Cremona, Lucca et Pavia (`Crémone`,
  `Lucques`, `Pavie`, `Pavía`). Les autres villes qu'il tire s'écrivent de la même manière dans les
  cinq langues, et une ville écrite dans une autre langue hors de ce tableau n'est pas détectée.

Ce qu'aucune ligne ne peut montrer : une paraphrase (`votre compte habituel` pour un IBAN) et un
nombre que le modèle a calculé à partir de valeurs factices (un total de montants factices, une date
décalée de quelques jours) ne sont pas détectés.

## Ce qui est signalé

Chaque endroit a un seul motif :

| Motif | Ce que c'est |
| --- | --- |
| `ambiguous` | Une valeur factice dans une autre présentation qui n'est pas restaurée, car elle peut être celle d'une autre valeur ou ne pas être une valeur factice du tout, ou une partie de nom que deux personnes partagent. |
| `name-part` | Un mot d'au moins 3 lettres qui est une partie de la valeur factice d'une personne, non restauré (écrit en minuscules, ou tiré d'une adresse factice). |
| `digits` | Les derniers chiffres d'une valeur factice, sans le reste (`carte se terminant par 4821`). |
| `number` | Un montant du mode données strict, écrit arrondi ou tronqué, ou dans le texte de la réponse avec d'autres séparateurs. |
| `accents` | Un mot d'une valeur factice écrit avec d'autres accents ou sans (`Nicolo` pour `Nicolò`). |
| `translated` | Une ville d'une valeur factice écrite par son nom dans une autre langue (`Lucques` pour `Lucca`). |
| `not-checked` | Une partie de la réponse que Latet n'a pas pu vérifier : une valeur factice a pu y rester. |

Une conversation est vérifiée avec des règles pensées pour les agents, qui écrivent des journaux, des
ports, des tailles et des identifiants :

- **`digits`** demande au moins les 6 derniers chiffres d'une valeur factice. Quatre ou cinq ne sont
  signalés que pour un numéro de carte, un IBAN ou un numéro de téléphone que la requête à laquelle
  répond la réponse apportait pour la première fois, et seulement après un masque (`**** 4821`,
  `xx4821`) ou des mots qui annoncent les derniers chiffres juste avant (`se terminant par`,
  `4 derniers chiffres` et autres, en français, anglais, italien, allemand et espagnol). Une simple
  suite de quatre ou cinq chiffres d'un autre type n'est pas signalée.
- **`name-part`** lit les personnes qui ont été montrées à la conversation, jamais personne d'autre, et
  ne signale une partie qui est un mot ordinaire que là où cette personne était dans la requête à
  laquelle répond la réponse.
- **`not-checked`** couvre une réponse, ou le reste d'une réponse, que Latet n'a pas pu lire alors
  que la requête portait une valeur factice : un type de contenu qui n'est ni un flux d'événements
  ni du JSON, un JSON qui ne s'analyse pas, un événement ou une trame WebSocket qui ne s'analyse
  pas, un flux qui s'arrête au milieu d'un événement. Il couvre aussi une conversation dont le
  coffre-fort n'a pas pu être interrogé : un stockage du serveur qui n'a pas répondu quand les
  valeurs factices de la conversation étaient jugées, ou une adresse dont il n'a pas pu chercher le
  domaine. Avec `hold`, il couvre un élément d'une réponse Responses en streaming qui ne donne ni
  identifiant ni place dans la réponse (`output_index`), car Latet ne peut pas le distinguer d'un
  autre. Un texte que Latet laisse passer sans l'avoir lu n'est jamais donné pour propre.

## Nombres dans un appel d'outil

Depuis Latet 0.19.0, une valeur factice que le modèle a écrite comme nombre JSON dans les arguments
d'un appel d'outil (par la passerelle) ou dans l'entrée d'un outil (Claude Code avec le plugin)
revient comme la vraie valeur, écrite comme nombre à sa place, le reste de l'appel tel que le modèle
l'a écrit. La sortie d'un outil a donné le montant `4500.00`, le modèle a lu `2145.1`, et il appelle
`{"amount": 2145.1}` : l'outil reçoit `4500.0`. Latet 0.18 y laissait la valeur factice, signalée,
car la vraie valeur serait repartie en clair vers le fournisseur avec la requête suivante. Latet
marque désormais la valeur comme rendue avant que l'appel n'atteigne l'agent, et la cherche dans les
requêtes suivantes ([une fois une valeur rendue](../production-data/#une-fois-une-valeur-rendue)).

Un nombre revient quand toutes ces conditions sont remplies ; sinon il reste la valeur factice et il
est signalé, et avec `leftovers: hold` son appel est [bloqué](#bloquer-un-appel-doutil) :

- c'est un nombre JSON de l'appel, entier, pas une partie d'une chaîne ;
- il est écrit simplement, sans exposant, et avec le signe de la valeur factice, la valeur étant alors
  écrite avec le sien (le `-7713.20` d'un remboursement donne `-4500.05`) ;
- il a au moins 4 chiffres, et la valeur aussi, sans compter les zéros qui terminent les décimales ;
- tous deux gardent leur valeur dans un programme qui lit les nombres JSON comme des doubles
  (JavaScript, Go, Rust) : un nombre entier d'au plus 2<sup>53</sup>, ou au plus 15 chiffres comptés
  à partir du premier qui n'est pas 0 ;
- la valeur ne demande pas plus de décimales que le modèle n'en a écrit : `2145.10` donne `4500.00`,
  et une valeur factice dont la valeur demande deux décimales, écrite avec une seule, reste ;
- le nombre n'est pas le nombre d'une autre valeur factice de la conversation ;
- c'est la valeur factice d'une valeur montrée à la conversation : une valeur factice exacte, les
  chiffres d'un numéro de téléphone ou d'un numéro de carte, ou un montant du mode données strict par
  sa valeur.

| Le modèle a écrit | Sa valeur factice | L'outil reçoit | Pourquoi |
| --- | --- | --- | --- |
| `2145.1`, `2145.10` | `2145.1`, pour `4500.00` | `4500.0`, `4500.00` | les décimales du modèle |
| `2145` | `2145.1` | `2145`, signalé `number` | tronqué |
| `2.1451e3`, `-2145.1` | `2145.1` | le même, signalé `ambiguous` | un exposant, dans un flux ; un signe |
| `214.5` pour `850.0` ; `944` pour `120` | le même | le même, signalé `ambiguous` | moins de 4 chiffres |
| `393136976854`, `3136976854` | `+39 313 697 6854` | `393389140233`, `3389140233` | les chiffres d'un numéro de téléphone |
| `698765432` | `06 9876 5432` | le même, signalé `ambiguous` | son 0 initial perdu |
| `4916338506012748` | `4916 3385 0601 2748` | les chiffres du numéro de carte | les chiffres d'un numéro de carte |
| `6011555544443333114` | `6011 5555 4444 3333 114` | le même, signalé `ambiguous` | au-delà de 2<sup>53</sup> |

Un appel qui arrive comme objet, comme dans une réponse entière de la Messages API d'Anthropic ou
dans toute réponse de l'API de Gemini, et l'entrée d'un outil dans Claude Code, sont lus par un
lecteur JSON avant que Latet n'en voie les nombres : là, `2.1451e3` parvient à Latet comme `2145.1`
et revient, et le `2145.10` du modèle revient comme `4500.0`, le même montant avec les décimales que
le lecteur a gardées. Une sortie JSON d'un outil qui donne deux fois une clé est réécrite
([ce qui est protégé et ce qui ne l'est pas](../protection-scope/#non-protégé)), ses nombres tels que
Python les écrit : là où la valeur demande plus de décimales qu'il n'en est écrit (`2145.1` pour la
valeur factice `2145.10` de `4500.05`), un appel qui copie le nombre laisse à l'outil la valeur
factice, signalée.

Là où les nombres ne sont pas remis en place, une valeur factice écrite comme nombre JSON reste la
valeur factice, signalée, comme dans Latet 0.18 : avec l'API de Gemini quand une requête demande les
arguments en flux par morceaux (`streamFunctionCallArguments`), dont les morceaux passent tels qu'ils
sont arrivés ; avec une clé de l'API pour les applications dont le jeton sert des agents par la
passerelle, puisque le coffre-fort d'une clé d'API ne marque rien ; et dans Claude Code avec un plugin
antérieur à la 0.19.0 (une session restée ouverte pendant une mise à jour garde le plugin avec lequel
elle a démarré : redémarrez-la), ou avec un daemon antérieur à la 0.19.0. Chaque nombre est aussi lu
comme le reste de la réponse, si bien qu'un décompte dont les chiffres sont la fin d'une valeur
factice peut être signalé `digits`.

Un numéro de téléphone ou un numéro de carte que la sortie d'un outil écrit comme nombre entier avec
un point décimal (`3389140233.0`) ou avec un moins est masqué par les chiffres de sa valeur factice
écrits de la même façon ; un appel qui le copie laisse à l'outil la valeur factice, signalée
`ambiguous`.

Un montant dont la valeur est un nombre entier de 4 chiffres revient à l'outil avec les décimales
que le modèle a écrites : `4500.0` pour `4500.00` là où le modèle a écrit `2145.1`. Depuis Latet
0.19.4, une nouvelle valeur factice d'un nombre à décimales a toujours après le point une décimale
autre que 0, si bien que le modèle ne peut pas l'écrire comme un nombre entier ; une valeur factice
donnée auparavant garde ses zéros (`7613.00`), et là où le modèle l'écrit `7613`, l'outil reçoit
`4500`. Un agent qui renvoie l'appel au modèle avec `4500`, tel qu'il l'a reçu ou parce que
`JSON.stringify` de JavaScript écrit `4500.0` comme `4500`, envoie un nombre entier de 4 chiffres,
masqué seulement dans la conversation à laquelle il a été montré : dans une nouvelle conversation,
ou une fois que l'agent n'envoie plus la sortie de l'outil, comme après une compaction, il part en
clair ([ce qui reste en clair](../production-data/#ce-qui-reste-en-clair)). Claude Code, qui renvoie
l'appel tel que le modèle l'a écrit, n'est pas concerné, pas plus qu'un montant d'au moins 5
chiffres.

**Dans Claude Code.** Le hook du plugin écrit chaque nombre que le daemon remet en place dans
l'entrée de l'outil, et refuse l'appel là où il ne se relit pas comme le même nombre. Claude Code
garde l'appel dans la conversation tel que le modèle l'a écrit, et renvoie celui-ci au modèle, jamais
le nombre que l'outil a reçu : cela a été vérifié avec Claude Code 2.1.350 dans la conversation en
direct, avec `--resume` et `--continue`, dans la requête d'une compaction, dans un sous-agent et dans
la transcription de la session, et la vérification quotidienne de Latet exécute de la même façon la
dernière version de Claude Code. Le hook le vérifie aussi à chaque tour : quand une copie d'un appel
où il a écrit un nombre contient un autre nombre que celui du modèle, il arrête la requête. L'appel
reste dans la conversation, donc le message dit d'en commencer une nouvelle avec `/clear`, et le hook
ne remet plus aucun nombre en place pour le reste de cette session de Claude Code. Il n'en remet pas
non plus dans un appel sans ID, ni après 2 000 appels avec des nombres remis en place dans un même
processus de Claude Code. Ce que le hook ne voit pas : la requête qu'envoie une compaction et, dans
une session reprise dans un nouveau processus, les appels de l'ancien. La vérification quotidienne
exécute la ligne de commande de Claude Code, pas ses extensions pour IDE, Claude Desktop ni une
session connectée à Claude, et la vérification finale du daemon lit un montant du mode données strict
comme n'étant pas un secret : elle n'arrêterait pas un montant que Claude Code aurait renvoyé en
clair.

## Dans le tableau de bord

Un échange avec un endroit reçoit dans **En direct** le marqueur *Valeur factice peut-être restée*,
par lequel **En direct** peut filtrer. Sa page dit, au-dessus de la réponse, à combien d'endroits une
valeur factice a pu rester et pour quels motifs, et marque chaque endroit dans la réponse telle que le
modèle l'a écrite et telle que votre agent l'a reçue
([détail d'une requête](../../dashboard/#détail-dune-requête)). Un endroit dont la position n'a pas été
gardée (les arguments d'un appel d'outil transmis par morceaux, certains types d'appel) est compté sans
marque. L'entrée d'un outil que le plugin de Claude Code a restaurée avec un endroit est une entrée à
part, une *entrée d'outil*. Avec Latet Enterprise, le SIEM reçoit les endroits de chaque échange
comptés par motif (`leftovers`) et un événement `leftover` pour une telle entrée, un événement
`stopped` quand elle a été bloquée ([SIEM](../../enterprise/siem/#champs-des-événements)).

## Bloquer un appel d'outil

La règle `leftovers` décide de ce qui arrive à une réponse avec un endroit :

- **`report`**, la valeur par défaut : la réponse continue, et l'échange montre chaque endroit.
- **`hold`** : un appel d'outil avec un endroit, ou dont la vérification n'a pas pu se faire, est
  arrêté avant de s'exécuter, de même qu'une réponse, ou le reste d'une réponse, que Latet n'a pas pu
  lire alors que la requête portait une valeur factice. Un texte que Latet a pu lire et qui n'est pas un
  appel d'outil continue toujours : un endroit dans la prose est signalé, jamais bloqué.

Elle se règle dans la page **Règles** du tableau de bord (*Protection*, *Appels d'outils où une valeur
factice a pu rester*) ou dans `config.yaml` (`leftovers: hold`). Un [projet](../projects/) peut aussi la
régler : le `latet.yaml` d'un dépôt ne peut que bloquer, et vos réglages pour un projet peuvent signaler
là où la règle globale bloque, un assouplissement qui attend votre approbation. Avec Latet Enterprise,
une directive d'entreprise avec `leftovers: hold` bloque pour tout le monde, dans chaque projet
([règles verrouillées](../../enterprise/locked-rules/)). Un fichier de règles la transporte
([export et import](../export-import/)) : en importer un ajoute `hold`, et met de côté un `report` qui
assouplirait la vôtre. Sur un serveur Latet, c'est l'une des règles de chaque personne, et de chaque
clé d'API.

Ce que montre chaque agent quand un appel est bloqué :

- **Claude Code avec le plugin** : le hook refuse l'appel d'outil, et Claude Code le montre comme une
  erreur de l'outil, avec les mots de Latet : *Latet held this call to the tool Bash: a fake may be
  left in its input (digits). It was not run (the rule leftovers: hold); the call is in Latet's
  dashboard.* Le modèle les lit comme le résultat de l'outil et continue ; s'il écrit de nouveau
  l'appel avec le même endroit, cet appel est refusé lui aussi. Les autres appels de la même réponse
  sont jugés un par un, et un appel propre s'exécute.
- **Codex**, en HTTP et sur son WebSocket : la réponse se termine par `response.failed` et le code
  `invalid_prompt`, avec les mots de Latet. Codex montre le tour comme échoué avec ces mots et ne
  réessaie pas. Sur le WebSocket, Latet ferme ensuite la connexion, et Codex en ouvre une nouvelle pour
  son tour suivant.
- **Un agent qui parle l'API Messages d'Anthropic** par la passerelle : le flux se termine par une
  erreur `invalid_request_error` avec les mots de Latet, et une réponse entière est refusée avec 400 et
  les mêmes mots. Quand l'appel bloqué ouvre la réponse, un client peut redemander sans streaming
  (Claude Code le fait) et reçoit ce 400.
- **L'API de Gemini** : un 400 `INVALID_ARGUMENT` avec les mots. Les morceaux d'un argument transmis en
  streaming (`partialArgs`) sortent vides tant que l'argument entier n'est pas vérifié.
- **Chat Completions** : le flux se termine par l'arrêt habituel de Latet, une erreur avec les mots.
- **Une réponse qui n'est pas en streaming**, sur chaque protocole : 400 avec les mots.

Un appel bloqué est jugé quand il se termine, donc les appels de la même réponse terminés avant lui ont
déjà atteint l'agent, et un agent a pu les exécuter (Codex exécute un appel dès qu'il se termine). Les
mots sont en anglais, comme tous les refus de Latet. L'échange est marqué bloqué, avec le marqueur
*Valeur factice peut-être restée* ; avec Latet Enterprise, les Rapports le comptent parmi les arrêts,
comme `leftover`.
