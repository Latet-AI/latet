---
title: Masquer les textes d'un workflow n8n
description: Les nœuds Latet pour n8n analysent, masquent, restaurent et oublient les textes des éléments d'un workflow, par l'API pour les applications.
sidebar:
  label: n8n
---

Les nœuds Latet pour n8n ([`@latet-ai/n8n-nodes-latet`](https://www.npmjs.com/package/@latet-ai/n8n-nodes-latet),
sous licence MIT) appellent l'[API pour les applications](../) d'un serveur Latet depuis un workflow.
Ils analysent, masquent, restaurent et oublient les textes des éléments du workflow : un workflow
masque ce qu'il envoie à un modèle ou à un service, et restaure ce qui revient. Il leur faut un
serveur Latet, 0.10.0 ou plus récent (0.18.0 ou plus récent pour Unmask dans la version 2 du nœud,
[plus bas](#les-valeurs-factices-réécrites-par-le-modèle)), et le jeton d'une clé d'API ; le jeton de la
machine d'une personne est refusé.

**Un nœud de la version 1 avec Latet 0.18.0.** Un nœud Latet ajouté à un workflow avant la version
1.1.0 du paquet est de la version 1 du nœud, et fonctionne comme avant : son Unmask remet en place les
valeurs factices que le modèle a écrites telles qu'il les avait reçues, et une valeur factice que le
modèle a réécrite (un IBAN regroupé autrement, un prénom seul) reste dans le texte sans que rien ne le
dise. Ajoutez de nouveau le nœud pour avoir la version 2, ou demandez à l'administrateur du serveur
Latet de faire vérifier chaque restauration de la clé du workflow
(`latet server keys check-every-unmask`,
[chaque restauration d'une clé, vérifiée](../#chaque-restauration-dune-clé-vérifiée)) : la version 1
reçoit alors aussi la plupart des IBAN et des numéros de carte remis en place depuis une autre
présentation, comme une restauration sans texte masqué, alors qu'un numéro de téléphone dans une autre
présentation ou un prénom seul reste la valeur factice ; et elle ne lit toujours rien de l'endroit où
une valeur factice a pu rester.

## Installer les nœuds

Dans n8n : **Settings > Community Nodes > Install**, puis saisissez `@latet-ai/n8n-nodes-latet`. Le
[guide d'installation](https://docs.n8n.io/integrations/community-nodes/installation/) de n8n donne
les détails.

## Un jeton pour le workflow

L'administrateur du serveur Latet crée un jeton avec les permissions que le workflow utilise, et
aucune de plus ([clés d'API et jetons](../#clés-dapi-et-jetons)) :

```sh
latet server --server https://latet.acme.lan keys add-token "Support desk" n8n --mask --unmask --out n8n.token
```

| Opération | Permission |
| --- | --- |
| Scan | `scan`, ou `mask` |
| Mask | `mask` |
| Unmask | `unmask` |
| Forget | `forget`, qu'aucune autre permission n'apporte |

Dans n8n, les identifiants **Latet API** contiennent l'adresse du serveur (`https://latet.acme.lan`)
et le jeton, c'est-à-dire le contenu de `n8n.token`. Utilisez une adresse `https://` : par `http://`,
le jeton et les textes circulent en clair. n8n teste les identifiants par l'analyse d'un mot, qui ne
garde rien et demande `scan` ou `mask` : un jeton qui peut seulement restaurer ou oublier échoue au
test, et fonctionne quand même dans le nœud.

## Ce que fait chaque opération

Chaque opération lit le texte de chaque élément dans un champ (**Text Field**, `text` par défaut) et
envoie les éléments par appels de 1 000 textes au plus.

- **Scan** dit où sont les valeurs dans chaque texte, par type, et ne garde rien.
- **Mask** renvoie chaque texte avec des valeurs factices à la place de ses valeurs, la même valeur
  factice pour la même valeur à chaque appel de la clé. **Kind** dit ce que sont les textes :
  **Prose** pour le texte écrit par des personnes, **Data** pour les journaux, les enregistrements et
  la sortie d'un programme ([prose et données](../#prose-et-données)).
- **Unmask** remet les vraies valeurs à la place des valeurs factices de la clé, et dans la version 2
  du nœud dit où une valeur factice peut être restée
  ([plus bas](#les-valeurs-factices-réécrites-par-le-modèle)). Le serveur écrit chaque restauration
  dans son journal d'administration.
- **Forget** retire des valeurs du coffre-fort de la clé, une par élément (**Value Field**, `value`
  par défaut), écrites comme elles ont été masquées ([oublier des valeurs](../forget/)).

Un texte auquel le serveur ne répond pas, parce que son relecteur local l'a arrêté ou que son
garde-fou anti-extraction l'a retenu, sort avec `blocked` et sans texte, pour que le texte en clair
n'aille pas plus loin.

## Un modèle qui ne voit jamais les valeurs

Un workflow qui répond aux messages du support avec un modèle :

1. Un déclencheur reçoit le message.
2. **Latet: Mask**, kind **Prose**, masque le message.
3. Le nœud du modèle (OpenAI, Anthropic, Gemini, un AI Agent) reçoit le message masqué dans son
   prompt.
4. **Latet: Unmask**, avec **Text Field** réglé sur le champ qui contient la réponse du modèle et
   **Masked Text** sur le texte masqué que le modèle a reçu, remet les vraies valeurs.
5. Le workflow envoie les réponses de la sortie **Restored** ; celles de **Needs Review** passent
   d'abord par une personne.

Le modèle ne voit que des valeurs factices, les mêmes d'un message à l'autre d'un même client, et le
client lit les vraies valeurs. Là où le modèle tient une conversation (un AI Agent avec mémoire), sa
mémoire devrait contenir le message masqué et la réponse telle que le modèle l'a écrite, jamais la
sortie d'Unmask : l'API pour les applications ne marque pas les valeurs qu'elle rend, si bien qu'une
réponse restaurée puis masquée de nouveau peut laisser sortir en clair une valeur du mode données
strict ([masqué deux fois, restauré deux fois](../#masqué-deux-fois-restauré-deux-fois)). Ne donnez
pas l'opération Unmask comme outil à un agent IA : elle
remettrait au modèle les valeurs mêmes que le masquage lui cache, et un agent ne lit que la première
sortie d'un nœud, si bien que les éléments de Needs Review ne lui parviendraient jamais.

## Les valeurs factices réécrites par le modèle

Un modèle ne réécrit pas toujours une valeur factice telle qu'il l'a reçue : il peut regrouper un IBAN
autrement, retirer l'indicatif international d'un numéro de téléphone, ou appeler une personne par son
seul prénom. Latet 0.18.0 et les versions suivantes remettent en place une telle valeur factice là où
c'est sûr, et disent où une valeur factice peut encore être restée, quand la restauration demande
cette vérification ([la réponse d'un modèle](../#la-réponse-dun-modèle)). Unmask dans la version 2 du
nœud la demande toujours, et lit la réponse.

Un nœud Latet ajouté à un workflow avec la version 1.1.0 du paquet ou une plus récente est de la
version 2 du nœud. Un nœud ajouté avant garde la version 1, qui fonctionne comme avant, sauf la
correction de Continue On Fail dans chaque opération (un élément en échec continue avec `error` seul,
plus bas, là où n8n transmettait l'élément que le nœud avait reçu) : une sortie, pas de Masked Text,
rien de lu sur ce qui peut être resté. Scan, Mask et Forget sont identiques dans les deux versions,
avec une sortie.

- **Masked Text**, sous Text Field : le texte masqué que le modèle a reçu pour l'élément, sous forme
  d'expression qui le lit dans le nœud qui l'a masqué, par exemple
  `{{ $('Latet Mask').item.json.text }}`. Avec lui, Latet remet aussi en place les valeurs factices de
  ce texte que le modèle a réécrites (un prénom seul, un numéro de téléphone sans indicatif
  international), vérifie les autres (les derniers chiffres d'une carte, un nom avec d'autres accents,
  une ville sous son nom dans une autre langue), et ne liste pas les mots que ce texte contient en
  clair, comme le nom de l'agent dans ses instructions. Laissé vide, rien n'est envoyé pour lui, et
  plus d'éléments vont vers Needs Review. Rempli, mais sans donner de texte pour un élément, il est
  envoyé comme texte vide, pour qu'une expression erronée se voie comme `shownMismatch` partout où la
  réponse contient une valeur factice entière, au lieu de faire sauter ces vérifications.
- **Prenez-le dans le même élément**, avec l'expression de l'élément apparié ci-dessus (`.item`) : le
  texte masqué d'un autre élément n'est signalé que là où la réponse contient une valeur factice
  entière, et une réponse qui appelle le client par son seul prénom pourrait recevoir le vrai prénom
  d'un autre client. C'est pourquoi le nœud s'arrête sur un Masked Text qui lit les éléments d'un autre nœud
  par leur place, avec `.first()`, `.last()`, tout `.all(` (`$('Latet Mask').all()[$itemIndex]` est
  l'élément du nœud Mask à l'indice de ce nœud, qu'un Filter ou un élément en échec entre les deux
  déplace), `.itemMatching(` d'un autre indice ou `$node["Latet Mask"].json` ; l'entrée de ce nœud par
  sa place (`$input.first()`, `.last()`, `.all()` autre que `$input.all()[$itemIndex]`, `.itemMatching(`
  d'un autre indice) ; ou `$items(`, avec une erreur qui dit de le lire avec `.item`
  ou `.itemMatching($itemIndex)`, ou d'activer One Masked Text for All Items, sans citer ni
  l'expression ni un texte. Et quand des éléments d'une même exécution aux textes différents ont
  exactement le même Masked Text, ils vont tous vers Needs Review avec `sharedMaskedText` défini, chaque
  texte envoyé sans texte masqué, si bien qu'aucune partie d'un nom n'y revient seule et qu'un prénom
  seul reste une valeur factice, listé `name-part`.
- **One Masked Text for All Items**, dans les options, désactivée par défaut : activez-la quand chaque
  élément a reçu le même texte masqué, un prompt partagé ou une réponse découpée en éléments. Le nœud
  accepte alors un Masked Text qui lit un autre élément, et laisse continuer comme les autres les
  éléments qui en partagent un.
- **A Name Used Alone**, dans les options : Latet remet en place une partie du nom d'une personne seule
  (`Bonjour Luca,` pour la valeur factice `Luca Ferri`) uniquement pour les personnes que le Masked Text
  de l'élément nomme, et `restoredParts` compte chacun de ces endroits. **Restore**, par défaut, laisse
  l'élément continuer ; **Send to Needs Review** en fait un élément où une valeur factice a pu rester.
- **Deux sorties, Restored et Needs Review.** Un élément va vers Needs Review quand une valeur factice
  peut être restée dans son texte restauré (`unrestored` n'est pas vide, `not-checked` compris), quand
  son texte contient une valeur factice entière que son Masked Text ne contient pas (`shownMismatch`),
  quand son Masked Text est aussi celui d'un autre texte (`sharedMaskedText`), ou, avec A Name Used
  Alone réglé sur la revue, quand une partie d'un nom est revenue seule. Aucun élément ne va vers
  Restored sans que le serveur ait vérifié son texte.
- **If a Fake May Be Left**, dans les options : **Send to Needs Review**, par défaut ; **Mark the
  Item**, une sortie, chaque élément continuant avec les champs ci-dessous ; ou **Stop the Workflow**,
  une erreur qui nomme l'index de l'élément et compte par motif ce qui peut être resté, sans jamais
  citer un texte.
- **Champs**, à côté de `restored` : `restoredParts`, combien de fois une partie du nom d'une personne
  est revenue seule, chaque endroit compté (`null` d'un serveur qui ne les compte pas) ; `unrestored`,
  les endroits du texte restauré où une valeur factice peut être restée, chacun
  `{type, class, start, end, reason}` avec un des sept motifs de
  [la réponse d'un modèle](../#la-réponse-dun-modèle), vide quand tout le texte a été vérifié et que
  rien n'a été trouvé ; `shownMismatch`, `true` quand le texte contient une valeur factice entière que
  son Masked Text ne contient pas (le texte masqué d'un autre élément, le texte en clair, un texte
  vide), sinon `false` ; et `sharedMaskedText`, `true` quand un autre élément de l'exécution avec un
  autre texte a le même Masked Text, sinon `false`.

**Un élément en échec.** Avec Continue On Fail, un élément en échec continue avec `error` seul, sans
texte et sans `unrestored` : un élément dont n8n n'a pas pu lire le Masked Text, le champ du texte ou
les options (une expression dont le nœud n'a pas été exécuté, ou dont n8n ne sait pas apparier
l'élément avec celui-ci), un élément dont le serveur a refusé l'appel, un élément que Stop the
Workflow a arrêté (les autres continuent), ou chaque élément quand les identifiants ou les options
n'ont pas pu être lus, ou quand le Masked Text lit un autre élément. Il va vers Needs Review, ou, avec
Mark the Item ou Stop the Workflow, sur l'unique sortie, où un filtre qui lit `unrestored`,
`shownMismatch` et `sharedMaskedText` doit aussi vérifier `error`. Avec **On Error** réglé sur
*Continue (using error output)*, c'est n8n lui-même qui met sur la sortie Error l'élément que le nœud
a reçu, c'est-à-dire la réponse du modèle non vérifiée : cette branche ne doit pas non plus atteindre
un client.

**Un serveur plus ancien.** Unmask dans la version 2 du nœud, face à un serveur antérieur à Latet
0.18.0, qui ne dit pas ce qui peut être resté, échoue avec une erreur qui le dit au lieu de faire
passer ses éléments pour vérifiés : mettez le serveur à jour, ou utilisez un nœud de la version 1.
Juste après la mise à jour du serveur vers la 0.18.0, tant qu'il n'a pas créé les nouvelles clés du
coffre-fort, chaque élément revient `not-checked` et va vers Needs Review.

**Beaucoup d'éléments `not-checked`.** Un appel ne consulte le coffre-fort de la clé que jusqu'à une
certaine limite, pour ses éléments l'un après l'autre, chaque texte avec son Masked Text, les deux
comptés ensemble : un élément au-delà revient `not-checked`, avec tous les éléments qui le suivent dans
l'appel, et va vers Needs Review ; les éléments qui le précèdent sont vérifiés. Un Unmask de la version
2 du nœud envoie 100 éléments par appel quand **Batch Size**, dans les options, n'est pas défini. Un
appel de 1 000 réponses ordinaires (environ 115 mots, chacune avec un montant, une date, une référence
et un IBAN), chacune avec son Masked Text (des instructions, puis le message d'un client aussi long que
la réponse), est vérifié en entier : la valeur par défaut laisse de la marge. Baissez Batch Size quand
des éléments reviennent `not-checked`, et envoyez un texte très long seul (Batch Size 1).

**Demandez au modèle de garder les valeurs telles quelles.** Latet n'ajoute rien au prompt du modèle.
Une ligne comme celle-ci, dans le prompt du nœud du modèle, laisse moins de valeurs factices pour Needs
Review :

```text
Recopie les noms, numéros, adresses e-mail et IBAN exactement comme ils sont écrits ; ne les reformate pas et ne les traduis pas.
```

## Où sont conservées les valeurs factices

Les valeurs factices, et les vraies valeurs qu'elles représentent, sont conservées dans le coffre-fort
de la clé d'API, sur le serveur Latet que gère le propriétaire du workflow : dans le PostgreSQL du
serveur, chiffrées avec la clé d'identité de la clé d'API, elle-même chiffrée par la clé principale du
serveur ([ce que le serveur conserve](../../concepts/server/#ce-que-le-serveur-conserve)). Les nœuds
n'en gardent aucune ; n8n ne garde que les textes des éléments tels qu'ils passent dans le workflow,
dans ses exécutions enregistrées, comme pour tout nœud.

- **Un redémarrage ne fait rien perdre**, ni de n8n ni du serveur Latet : une valeur garde sa valeur
  factice, et un texte masqué l'an dernier se restaure encore.
- **Une valeur ne quitte le coffre-fort que par Forget, ou avec sa clé**
  (`latet server keys remove`). Les valeurs n'expirent pas.
- **Un serveur qui ne répond pas fait échouer le nœud** (un 503, ou un appel qui n'aboutit pas) au
  lieu de laisser passer un texte en clair : Mask ne donne aucun texte, Unmask ne restaure rien. Avec
  Continue On Fail, l'élément continue avec `error` et sans texte ; avec *Continue (using error
  output)*, n8n met sur la sortie Error l'élément que le nœud a reçu, avec son texte tel qu'il est
  arrivé : tenez cette branche à l'écart du modèle et des clients.
- **Une clé principale perdue rend le coffre-fort illisible** pour de bon : aucune de ses valeurs
  factices ne peut plus être restaurée. Gardez une copie de la clé principale en lieu sûr, à part des
  sauvegardes de la base de données.

Le [README](https://github.com/Latet-AI/n8n-nodes-latet#readme) du paquet liste chaque champ que les
nœuds écrivent et les erreurs qu'ils renvoient.
