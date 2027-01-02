---
title: Administration du serveur
description: Administrez un serveur depuis votre machine et gardez ses identifiants confidentiels.
---

Exécutez `latet server` dans votre propre terminal. Les commandes qui modifient l'administration
refusent un agent ; `config get` et `rules export`, dans le terminal ou dans un fichier, le refusent
aussi, car elles peuvent afficher des valeurs en clair (les termes d'une clé d'API, les consignes du
relecteur). L'état, les listes d'identités et le journal
d'administration ne contiennent pas d'identifiants secrets.

Indiquez le serveur et saisissez le jeton à l'invite, qui ne l'affiche pas :

```sh
latet server --server https://latet.acme.lan status
```

`status` liste chaque instance du serveur en vie, chaque worker de chaque machine sur sa propre ligne :
son identifiant, son numéro de worker, s'il est prêt, sa mémoire et les index de ses coffres-forts en
Mio, ses espaces et sa version ; ce qu'une instance n'a pas dit est montré comme inconnu ou laissé de
côté, et une instance d'une version antérieure à la 0.16.0, qui ne sait pas lire `unknown_members: ask`, reçoit
`stop it and start it with 0.16.0`. Une ligne à part, `new request members:`, dit comment un membre d'une requête
qu'aucun profil de requête ne nomme encore, ou une
nouvelle valeur, est lu pour chaque identité : `ask` (`unknown_members: ask`, où les réglages propres d'une identité
peuvent indiquer `refuse`), `read and checked` (`unknown_members: check`, où les réglages propres d'une identité
peuvent indiquer `ask` ou `refuse`), `refused for every identity` là où les directives de l'entreprise verrouillent
`refuse`, ou `cannot be said now` quand le serveur ne peut pas lire à ce moment ses réglages partagés ou les directives
([Nouveaux membres et nouvelles valeurs](../../getting-started/upgrading-to-0-11/#nouveaux-membres-et-nouvelles-valeurs)).
Une autre, `new parts:`, dit combien de cartes attendent, et parmi elles combien attendent l'administration (celles
d'une clé d'API, que montre `latet server new-parts list`) et les personnes qui contrôlent une clé d'API. Une instance de
Latet 0.10 ou antérieure ne dit rien d'elle-même : quand une instance de la 0.11 répond, `status` liste
une instance de la 0.10 encore en vie par son identifiant, comme Latet 0.10 ou antérieure ; un serveur
encore en 0.10 répond avec la seule instance qui a répondu. Avant une mise à jour, c'est `latet server
migrate` qui vérifie : la commande ne change aucune table tant qu'une instance de quelque version que ce
soit est en vie, une de la 0.10 pendant 30 secondes après son arrêt, et dit combien sont en vie et de
quelle version. La liste vient d'une lecture bornée des clés de Valkey : quand cette lecture a été
coupée à sa borne, `status` dit `instances: the list is partial, cut at its bound: an instance may be
alive and not listed, and run another release or edition`, et le champ `instances_whole` de sa réponse
est false (null quand Valkey n'a pas répondu).

Sur la machine du serveur, `latet server run --workers N` démarre N instances, les workers, sur le même
port, chacune dans son propre processus ; `LATET_SERVER_WORKERS` ou `workers` dans `server.yaml` donnent
la même chose, et `--workers` l'emporte sur les deux, la variable sur le fichier. De 1 à 64, un seul par
défaut. Plus d'un worker nécessite Linux ou l'image du conteneur : sous Windows, `latet server run` les refuse,
et le service Windows en démarre un
([plusieurs instances sur une machine](../../concepts/server-operations/#plusieurs-instances-sur-une-machine)).

Ou utilisez `--admin-token-file FILE` : un fichier UTF-8 privé contenant le jeton seul, ou
un enregistrement `{"url": "https://latet.acme.lan", "token": "<administration token>"}`.
Un enregistrement n'est accepté que pour son serveur. Sous POSIX, utilisez `chmod 600 FILE`
(ou `0400` pour le compte qui exécute un conteneur), dans un dossier à vous ou à root que les
autres utilisateurs ne peuvent pas modifier ; sous macOS, un dossier à vous doit aussi leur être
fermé (`chmod 700`), et aucune entrée de sa liste d'accès ne doit laisser entrer un autre compte.
Sous Windows, le fichier et son dossier doivent autoriser uniquement
votre compte, SYSTEM et Administrators ; suivez la correction `icacls` affichée par la commande.
`--admin-token-file -` lit une ligne sur l'entrée standard.

Sur une machine où des agents s'exécutent, gardez les jetons d'administration hors des profils
du shell et des variables d'environnement du compte : les processus du même utilisateur peuvent
lire l'environnement d'un autre processus. `LATET_SERVER_ADMIN_TOKEN` est destiné au magasin
de secrets d'une CI ou d'un conteneur, avec `LATET_SERVER_URL` ; il n'est jamais envoyé à un autre serveur.

`keys add`, `keys add-token`, `keys rotate` et `admin-token issue` acceptent `--out FILE` : le nouveau fichier
privé reçoit le secret et la commande n'affiche que son identifiant et le fichier. Ne mettez
jamais de code, de clé ni de jeton d'administration dans un ticket, un canal partagé ou une conversation
avec un agent. Le code à usage unique d'une personne permet à quiconque l'utilise de connecter
une machine sous cette identité et d'ouvrir son tableau de bord ; son émission est consignée.

Utilisez `admin-token issue --label "Daniel's laptop" --days 30` pour un jeton avec échéance.
Un jeton `--never` exige un libellé et permet tout ce qu'un administrateur peut faire jusqu'à
révocation : personnes et leurs codes, clés d'API, réglages partagés et jetons d'administration.
Un jeton en émet d'autres qui se terminent au plus tard avec lui ; seul un jeton sans expiration
peut donc en émettre un autre sans expiration ; sur la machine du serveur,
`latet server init --new-admin-token --never` en crée un. Gardez ce jeton à part,
uniquement pour en émettre d'autres. Une CI qui le détient donne ces pouvoirs pour de bon à
quiconque peut modifier ses tâches ; donnez-lui un jeton avec `--days` et renouvelez-le avant son échéance.

Les suppressions demandent confirmation dans votre terminal même avec `--yes` ; les scripts
ont besoin de `--yes`. `config reset` remplace uniquement, après confirmation, une ligne de réglages
partagés que le serveur ne peut pas ouvrir. `config get` et `rules export` peuvent afficher des
valeurs en clair : gardez leur sortie privée. `log verify` affiche la tête de la chaîne ; conservez-en
une copie ailleurs et comparez-la la fois suivante : supprimer les dernières entrées laisse
la chaîne restante intacte.

## Qui administre, et la perte d'un jeton

**L'administrateur est quiconque détient un jeton d'administration.** Il n'existe pas de compte
administrateur : `latet server init` affiche le premier jeton à celui qui initialise le serveur,
et chaque jeton peut en émettre d'autres. Un jeton n'est pas une personne : le journal
d'administration nomme le jeton qui a fait chaque chose (`admin:a_3fk7…`), et un administrateur n'a
pas besoin d'un espace à lui sur le serveur, même s'il peut être ajouté comme personne, comme
n'importe qui. Chaque jeton d'administration peut tout faire, dans les deux éditions. Avec l'édition
Enterprise, les personnes de l'entreprise peuvent recevoir des rôles dans le tableau de bord, comme
celui d'un auditeur qui lit les rapports et le journal d'administration sans rien changer.

Un jeton émis sans `--days` ni `--never` prend fin après `admin_token_days` (90 jours, sauf
indication contraire dans les réglages du serveur), ou plus tôt quand le jeton qui l'a émis prend fin
avant lui ; un jeton émis avec `--days` prend fin après ce nombre de jours. Un tel jeton, oublié,
cesse de fonctionner de lui-même. Un jeton `--never` fonctionne jusqu'à sa révocation : listez les
jetons de temps en temps avec `admin-token list`, et révoquez ceux que personne n'utilise.

**Un jeton perdu, alors qu'il en reste un autre :** depuis n'importe quelle machine, listez-les,
révoquez celui qui est perdu et émettez-en un nouveau :

```sh
latet server --server https://latet.acme.lan admin-token list
latet server --server https://latet.acme.lan admin-token revoke a_3fk7qz2mwd
latet server --server https://latet.acme.lan admin-token issue --label "Marco" --out marco.token
```

Sans `--days`, le nouveau jeton a la durée par défaut du serveur, écourtée à la fin du jeton qui
l'émet. Un jeton avec `--days` ne peut pas se terminer après le jeton qui l'émet : le serveur le
refuse, et `admin-token list` montre quand chaque jeton prend fin.

**Plus aucun jeton**, parce que tous sont perdus ou arrivés à échéance : là où l'on peut atteindre les
réglages du serveur, sa clé principale et sa base de données, `latet server init --new-admin-token`
en émet un nouveau (avec `--never`, un jeton de secours à garder à part). Dans le déploiement Compose,
relancez le `docker run` de l'initialisation donné dans
[Exploitation du serveur](../../concepts/server-operations/), terminé par
`server init --new-admin-token`, avec la journalisation de Docker désactivée comme avant. Comme
pour l'initialisation, c'est une personne qui le lance, dans son propre terminal, jamais un agent
IA : qui le lance détient le nouveau jeton, et, dans un conteneur, le garde-fou de Latet contre les
agents ne peut pas savoir qui le lance. Révoquez ensuite les jetons perdus, s'ils ne sont pas déjà
arrivés à échéance. Les personnes, les clés d'API, les réglages, les coffres-forts et l'historique
restent inchangés dans les deux cas.

**Un jeton qui a fuité** : révoquez-le tout de suite depuis un autre jeton, puis lisez ce qu'il a fait :

```sh
latet server --server https://latet.acme.lan log --actor admin:a_3fk7qz2mwd --since 30d
```

Perdre la **clé principale** est pire que perdre un jeton : elle scelle la clé de chaque espace,
et sans elle aucun coffre-fort ne pourra plus être lu. Gardez-en une copie à part des sauvegardes
de la base de données, comme l'explique [Exploitation du serveur](../../concepts/server-operations/).

## Oublier des valeurs d'une clé d'API

Quand une personne demande que ses données quittent le coffre-fort d'une clé d'API, `keys forget` en
retire ses valeurs, avec ce que les conversations et l'historique de la clé en gardent, sur chaque
instance dès que les appels déjà en cours y sont terminés :

```sh
latet server --server https://latet.acme.lan keys forget "Shop" --file erasure.txt
```

Le fichier contient une valeur par ligne, en UTF-8 ; sans `--file`, saisissez les valeurs dans votre
terminal, une ligne vide les terminant. Une valeur n'est jamais prise sur la ligne de commande, que le
shell garde dans son historique, et la commande refuse un agent, comme `config get`. Elle demande confirmation avant
de les envoyer, dans votre terminal même avec `--yes` ; un script a besoin de `--yes`. Chaque valeur est
cherchée exactement telle qu'elle est écrite : citez chaque forme qui doit disparaître, et aussi le
domaine d'entreprise d'une adresse, que le coffre-fort garde comme une valeur à part. Chaque appel, de
1 000 valeurs au plus, est une entrée `key.forgotten` avec le nombre de valeurs demandées, oubliées et
absentes du coffre-fort, jamais une valeur. Cela fonctionne aussi sur une clé désactivée. Une
application fait de même avec un jeton créé avec `--forget` (`keys add-token "Shop" erasure
--forget`), qu'aucune autre permission n'inclut : voir [oublier des valeurs](../../applications/forget/).

## Les nouveautés d'une clé d'API

Un programme avec une clé d'API ne peut pas approuver ce que ses requêtes portent et que Latet ne connaît pas encore
([Nouveaux membres et nouvelles
valeurs](../../getting-started/upgrading-to-0-11/#nouveaux-membres-et-nouvelles-valeurs)). Sans une licence qui inclut
`approvals` (Latet Enterprise), et pour une clé que personne ne contrôle, ses cartes attendent l'administration, qui en
décide depuis n'importe quel ordinateur :

```sh
latet server --server https://latet.acme.lan new-parts list --key "Shop"
latet server --server https://latet.acme.lan new-parts approve c3f1a9e2b70 --part 0
latet server --server https://latet.acme.lan new-parts approve c08d4b6a1e2 --any-text 1
latet server --server https://latet.acme.lan new-parts approved --key "Shop"
latet server --server https://latet.acme.lan new-parts revoke a7c2e91f0b3
```

`list` montre chaque carte par type, emplacement et nombres, jamais une valeur ni le nom d'un nouveau champ :
l'administration décide d'après eux seuls. `approve` et `refuse` décident d'une carte entière, ou d'une partie pour
chaque `--part` ; une approbation ne laisse passer que cette clé, pendant 90 jours au plus, et un refus refuse pendant
30 jours les requêtes de la clé qui la portent. `--any-text` approuve un nouveau champ contenant un texte (la liste
indique *a new field, a text*) pour tout texte : dès lors, tout texte que la clé envoie à cet emplacement passe, chaque
valeur toujours lue par chaque détecteur ; l'approbation ne garde aucune valeur, et elle est listée comme *any text*.
`approved` liste les approbations des clés, la plus récente d'abord, avec leur état (`in use`, ou `now known to Latet`
quand une version de Latet connaît la partie), et `revoke` en retire une aussitôt, sur chaque instance. Désactiver une
clé laisse ses approbations telles quelles, et `revoke` fonctionne aussi sur une clé désactivée, sans la réactiver.
Décider et révoquer refusent un agent, et chacune de ces actions figure dans le journal d'administration
(`approval.new_part`, `approval.new_part.revoked`). Avec une licence qui inclut `approvals`, une clé que des personnes
contrôlent envoie ses cartes à ces personnes, et sous les approbations centralisées à l'équipe de sécurité.

## Lire le journal d'administration

`latet server log --limit 100000 --json` lit les pages successives, du plus récent au plus ancien,
puis par identifiant décroissant lorsque les horodatages sont identiques. `--limit` accepte au maximum
1 000 000 d'entrées. Chaque requête en demande au plus 10 000 ; une page plus courte peut encore
avoir une suite, car les pages ont aussi une limite en octets. La sortie JSON ne contient que des
entrées, une par ligne ; les avis sont écrits sur stderr.

`--since` inclut sa borne et `--until` l'exclut. `--actor` sélectionne une identité ou un jeton
d'administration ; `--action` sélectionne une action ou un préfixe littéral terminé par `*`.
Les actions nomment ce qui a changé (`person.added`, `code.issued`, `token.added`, `token.revoked`,
`key.rotated`, `key.updated`, `settings.changed`, `shared.changed`, `admin-token.issued`,
`admin-token.revoked`), et les lectures sont enregistrées sous le nom de l'appel (`status.read`,
`log.read`) : `--action 'admin-token.*'` sélectionne tous les changements des jetons d'administration.

Deux actions enregistrent comment un membre d'une requête qu'aucun profil de requête ne nomme encore, ou une nouvelle
valeur, est lu (`unknown_members`), jamais un dossier ni le nom d'un membre. `setting.defaulted` est écrite une seule
fois pour le serveur, par `server`, au premier démarrage d'une version qui a changé la valeur par défaut : sa cible
`unknown_members`, la valeur à laquelle chaque identité est passée, et la version (`check` pour la 0.15.0,
`{"value": "ask", "version": "0.16.0"}` pour la 0.16.0). `setting.loosened` est une approbation qui fait descendre les
réglages d'une personne ou d'une clé d'API de `refuse` à `ask`, ou à `check` : le réglage, la valeur, le type de sa
portée (`identity` quand les réglages eux-mêmes changent, `project` quand un projet cesse de refuser ou de demander) et
le nombre de projets ; son auteur est l'identité dont c'est la modification, ou la personne qui en a décidé pour elle.
L'enregistrement par l'administration des réglages d'une clé d'API reste `settings.changed`, comme avant.

Six actions concernent ce que des requêtes portaient et que Latet ne connaissait pas encore, par types et emplacements
seulement, jamais une valeur ni le nom ou l'emplacement d'un nouveau champ. `approval.new_part` est l'approbation d'une
partie d'une carte, ou son renouvellement : l'identifiant de l'approbation, son type, son emplacement, le nom de sa
destination, son profil de requête, sa portée, qui l'a délivrée, la décision (`approve`, `renew`) et `any_text` pour une
approbation de tout texte à l'emplacement d'un nouveau champ ; son auteur est la personne qui a décidé (une personne, ou
le jeton de l'administration pour la carte d'une clé d'API). `approval.new_part.revoked` est une révocation, par qui l'a
révoquée. `approval.new_part.declared` est une approbation qu'une version de Latet a rendue inutile, écrite à son
premier démarrage par `server`, avec la version qui l'a déclarée (`since`). `approval.new_part.met_full` a pour cible
une personne ou une clé d'API dont le registre de qui a envoyé chaque nouveauté s'est fermé au-delà de ses plafonds
(Latet Enterprise), et est écrite par `server` sans rien d'autre : jusqu'à 30 jours après la dernière requête au-delà de
ces plafonds, la [règle des demandeurs](../../enterprise/approvals/#qui-peut-décider) compte cette personne ou cette clé
comme ayant envoyé toutes les nouveautés, mais seulement pour trouver la personne qui décide parmi les demandeurs d'une
partie : pour une partie qu'elle n'a pas envoyée, elle n'est jamais l'une des deux autres personnes qu'il faut à la
personne qui décide quand celle-ci l'a aussi envoyée. `approval.new_part.met_reopened` est ce registre rouvert avec
`latet server approvals reopen` : son auteur est le jeton d'administration, sa cible la personne ou la clé, avec la date
à laquelle le registre fermé devait prendre fin (`until`, `null` s'il n'était pas fermé) et le nombre de lignes que le
registre garde pour elle (`rows`), jamais une nouveauté. `approval.opened`, de type `new-parts`, est une personne de
l'équipe de sécurité qui ouvre les valeurs d'une carte de l'entreprise (Latet Enterprise) : la carte (`item`) et la
route, une fois par heure au plus pour chaque personne qui décide et chaque carte.

Les jetons d'une clé d'API sont nommés par leur identifiant, jamais par leur secret ni par leur nom :
`token.added` donne le nouveau jeton et ses permissions, `key.rotated` le jeton qui reste (`token`) et
celui qu'il a remplacé (`replaced`), et `key.updated` un changement comme la limite du coffre-fort de
la clé (`vault_limit`) ou le fait qu'elle vérifie chaque restauration (`check_every_unmask`, `true` ou
`false`), avec les champs qu'il a changés (`fields`). `apps.unmasked` est une restauration par
l'[API pour les applications](../apps-api/) : le jeton, le nombre de textes et le nombre de valeurs
restaurés, et pour une restauration vérifiée aussi le nombre de textes venus avec `shown`, de valeurs
restaurées depuis une autre présentation (`loose`), de parties de noms revenues seules
(`restored_parts`), d'endroits listés dans `unrestored`, de textes `not-checked` et de textes avec
`shown_mismatch` ; jamais un texte ni une valeur. `--action apps.unmasked` liste qui a restauré, et
quand.
`key.forgotten` et `apps.forgotten` sont des valeurs retirées du coffre-fort d'une clé d'API, par
`keys forget` et par l'API pour les applications : le nombre de valeurs demandées, oubliées et absentes,
et pour l'API le jeton, jamais une valeur.

Pour reprendre, passez le curseur du journal affiché à `--cursor`, avec exactement les filtres
d'origine. Utilisez des dates absolues ou des secondes epoch exactes pour reprendre plus tard :
une durée relative comme `7d` change entre les exécutions. Ne remplacez jamais `--until` par un
horodatage arrondi de la sortie texte. Un curseur indique une position ; ce n'est ni un identifiant
d'accès ni une preuve que le journal est inchangé.

Chaque exécution est limitée à 1 000 requêtes de pages, 128 Mio de corps reçus, y compris les
réponses des nouvelles tentatives, 128 Mio de sortie UTF-8 produite et 300 secondes de lecture
et de traitement. Le JSON échappé peut être plus volumineux que le corps reçu. Les pages sont
validées et préparées avant leur affichage ; une page qui dépasse le budget restant n'est pas
affichée en partie. Ces contrôles de temps ne peuvent pas interrompre un tube de sortie bloqué du système d'exploitation.

Une limite atteinte, une page invalide ou un échec du serveur termine l'exécution avec un code
non nul, indique le nombre d'entrées affichées et signale que la lecture est incomplète. Un curseur
de reprise validé, lorsqu'il est disponible, pointe après la dernière page affichée. Si la première
page dépasse le budget de sortie, demandez moins de lignes. Un refus tel que `log_entry_too_large`
ne saute pas l'entrée concernée. Atteindre le nombre de lignes demandé est une fin normale ; l'avis
précise s'il reste une suite.

La première page fixe une limite d'insertion : les entrées ajoutées ensuite, même antidatées,
ne rejoignent pas cette lecture. La conservation ou la suppression peuvent cependant retirer des
entrées non encore lues. L'épuisement signifie seulement qu'aucune autre ligne correspondante
n'était visible lors de ces lectures ; ce n'est ni un export immuable ni une vérification de la
chaîne. Utilisez `log verify` séparément, avec la limite sur la suppression des dernières entrées décrite plus haut.

La synchronisation des termes de Latet Enterprise enregistre quatre actions, avec des noms de sources et des
comptages, jamais un terme ni un secret :

| Action | Ce qu'elle enregistre |
| --- | --- |
| `terms.source.changed` | Les sources de la synchronisation des termes ont été définies (`added`, `removed`, `changed` : leurs noms ; `fields` : les champs modifiés dans chacune, jamais leurs valeurs) |
| `terms.secret.changed` | Le secret d'une source a été défini ou supprimé (`saved`, `removed` : les noms des sources) |
| `terms.removed` | Des termes retirés de leur source ont été supprimés (`count`, `by_type`, `source` ; `unreadable` quand c'étaient ceux qu'aucune clé du serveur n'ouvre et qu'aucune source ne donne plus) |
| `terms.sync.asked` | Une synchronisation a été demandée (`source` : son nom, ou aucun pour toutes les sources) |

## Métriques des images non lues

`latet_ocr_unread_total{reason}` compte les occurrences d'images dont le résultat
OCR final est non lu sur chaque instance du serveur, qu'une requête vérifiée soit
refusée ou qu'une image réécrite soit retenue. Sa seule étiquette est `reason`,
avec cinq valeurs normales :

| Motif | Signification |
| --- | --- |
| `busy` | L'identité, le lecteur ou le pool n'a pas admis l'image dans la limite d'attente ou de file. |
| `too_long` | La lecture a dépassé son budget de temps. |
| `too_many_tiles` | L'image nécessitait plus de tuiles que l'OCR n'en autorise. |
| `too_wide` | Une ligne de texte a dépassé la largeur limite du reconnaisseur. |
| `unavailable` | L'OCR était en chargement, n'a pas pu se charger ou a rencontré une autre erreur d'exécution prise en charge. |

Une occurrence ultérieure de la même image originale compte à nouveau si elle reçoit un
échec OCR en cache. Le compteur mesure les occurrences d'images non lues, pas les appels
aux modèles, à une exception près : une requête ou un tour WebSocket refusé avant
qu'aucune de ses images ne soit lue, parce que la reconnaissance de texte n'est pas
disponible, compte `unavailable` une fois, quel que soit le nombre d'images qu'il porte.
Les nouvelles tentatives internes, tuiles, lots et réparations de lecteurs sans image
soumise n'ajoutent rien. Sont exclus l'OCR réussi, la rétention manuelle, les erreurs de
décodage ou de politique de pixels, l'OCR désactivé ou absent, la répétition exacte
d'une image peinte ou d'un espace réservé de Latet et l'OCR local d'une machine. Les
vérifications finales du même travail ne comptent pas à nouveau. Aucune étiquette ne
contient d'image, de chemin ou d'identité.
