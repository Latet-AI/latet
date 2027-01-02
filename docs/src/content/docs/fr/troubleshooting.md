---
title: Dépannage et FAQ
description: Problèmes courants et questions fréquentes.
---

## Commencez ici

La plupart des problèmes apparaissent avec une seule commande :

```sh
latet doctor
```

Elle vérifie le daemon, la connexion du plugin au daemon, le démarrage à l'ouverture de session, le
port, un autotest du masquage, et chaque agent qu'elle trouve. Chaque ligne `WARN` ou `FAIL` indique
la commande qui corrige le problème.

Quand il tourne en arrière-plan, le daemon écrit son journal dans `logs/daemon.log`, dans le dossier
de données : `%LOCALAPPDATA%\latet` sous Windows, `~/Library/Application Support/latet` sous macOS,
`~/.local/share/latet` sous Linux. Pour le suivre plutôt en direct, arrêtez le daemon et lancez
`latet serve`, qui écrit son journal dans le terminal.

## Dépannage

### Mon agent dit qu'il ne peut pas se connecter

L'agent est configuré pour utiliser Latet, mais le daemon ne tourne pas. Vérifiez son état, puis
démarrez-le :

```sh
latet status
latet start
```

`latet status` affiche `running: Latet 0.10.3 on 127.0.0.1:5283 (masking), pid 12345` quand le daemon
tourne, ou `not running` sinon. S'il dit que Latet `does not answer: it may be busy`, Latet tourne
mais il est occupé : relancez la commande dans un instant. Si vous voulez plutôt cesser d'utiliser
Latet, lancez d'abord `latet global-uninstall` : il remet vos agents comme ils étaient. Voir
[Désinstallation](../getting-started/uninstall/).

### Claude Code dit que Latet a retenu du contenu

Des messages comme ceux-ci signifient que le plugin n'a pas obtenu de réponse du daemon, ou que le
daemon a échoué sur ce contenu, et que le plugin l'a donc retenu au lieu de l'envoyer sans masquage :

- `Latet could not mask this prompt: the local daemon did not answer, or failed on it.`
- `[withheld by Latet: the local daemon did not answer, or failed on it, so this content was not sent]`
- `Latet could not check this request (the local daemon did not answer, or failed on it), so it was not sent.`

Lancez `latet start`, puis `latet doctor`. Si le daemon tourne, son journal (`daemon.log` dans le
dossier `logs` du dossier de données) indique ce qui a échoué : merci d'ouvrir un ticket en y
joignant ce journal. Le plugin démarre le daemon de lui-même avec la commande `latet` ; quand vous
exécutez Latet depuis une copie locale du dépôt, cette commande n'est pas dans votre `PATH` :
démarrez-le alors avec `uv run latet start`.

### Latet refuse son dossier de données

Le message nomme le dossier, qui d'autre peut le modifier, et que faire, comme dans :

```text
Integration records unavailable (unsafe folder namespace): C:\Users\you lets PC\other (S-1-5-21-…)
change what is in it (its access list grants full control, (F), mask 0x001f01ff; `icacls "C:\Users\you"`
lists it): remove that entry (`icacls "C:\Users\you" /remove:g *S-1-5-21-…`), trust that account
(LATET_TRUSTED_ACCOUNTS), or use a data folder whose every parent only you, SYSTEM, the Administrators
and the accounts in LATET_TRUSTED_ACCOUNTS can change (LATET_DATA_DIR); with a new data folder,
`latet agents apply` applies your agents again.
```

Latet garde ce qu'il a appliqué à vos agents, et sur une machine connectée à un serveur Latet sa
connexion, dans un dossier de données qu'aucun autre compte de la machine ne peut modifier : un autre
compte pourrait y déposer ce que Latet applique ou envoie ensuite. Le dossier nommé est le dossier de
données ou l'un des dossiers qui le contiennent.

- **Le dossier de données lui-même** est refusé dès qu'un autre compte peut le modifier, de même qu'un
  dossier parent qui appartient à un autre compte.
- **Un dossier parent qu'un autre compte peut modifier** est refusé sur une machine connectée à un
  serveur Latet, où le jeton du serveur est en jeu. Sur une machine qui n'est pas connectée, Latet
  continue et `latet doctor` avertit, avec les mêmes mots : un compte qui peut modifier votre profil
  peut déjà modifier tout ce qui vous appartient à l'intérieur, les données de Latet comprises.

Sous Windows, `icacls "<dossier>"` liste qui peut modifier le dossier : une entrée pour un autre compte
avec `(F)`, `(M)` ou `(W)` le lui permet. Il y a trois solutions :

1. Retirez cette entrée, si c'est à vous de modifier cette machine. Une entrée marquée `(I)` vient
   du dossier au-dessus, et se retire dans ce dossier ; une entrée affichée par son seul SID est un compte que Windows ne
   trouve plus, souvent un compte supprimé.
2. Faites confiance à ce compte : réglez `LATET_TRUSTED_ACCOUNTS` sur son nom ou son SID pour votre
   compte, comme avec `setx LATET_TRUSTED_ACCOUNTS "PC\other"`, ou dans les paramètres système, ou pour
   toute la machine par stratégie de groupe, puis ouvrez un nouveau terminal. Latet la lit là, dans le
   registre, et jamais dans l'environnement d'un terminal : une valeur réglée dans une seule session de
   terminal (`$env:` ou `set`) ne compte pas, afin que les réglages d'un dépôt ou la session d'un agent
   ne puissent pas la modifier. Plusieurs comptes se séparent par `;`, et un SID peut s'écrire
   `*S-1-5-…`, comme l'écrit icacls. Cela vaut pour les dossiers parents seulement, jamais pour le
   dossier de données lui-même, qui contient la clé du coffre-fort, ni pour un dossier qu'il contient.
3. Réglez `LATET_DATA_DIR` sur un dossier dont seuls vous, SYSTEM, les Administrateurs et les comptes
   auxquels vous faites confiance peuvent modifier les dossiers parents, puis relancez
   `latet agents apply`.

Un membre direct du groupe local Administrateurs, comme un groupe du support ajouté par votre service
informatique, reçoit sur les dossiers parents la même confiance que le groupe, sans aucun réglage. La
confiance dans ces comptes et ces membres vaut pour les dossiers parents de chaque dossier que Latet
vérifie ainsi : ceux du dossier de données, ceux au-dessus du dossier de données que vérifie le
processus auxiliaire de Claude Code, ceux de son installation et ceux du dossier des journaux du
service Windows d'un serveur Latet. `latet doctor` liste les comptes auxquels `LATET_TRUSTED_ACCOUNTS`
fait confiance, avec l'endroit où la variable est réglée, et les membres auxquels il a fait confiance.
Il nomme chaque entrée qui ne donne confiance à personne : un nom que Windows ne trouve pas, ou un
compte qui n'est ni de cette machine, ni d'un domaine, ni d'Entra ID, ni d'un service, comme Tout le
monde, Utilisateurs ou Authentification NTLM. Il dit aussi quand la variable n'est réglée que dans son
terminal.

Sous Linux et macOS, `ls -ld <dossier>` montre son propriétaire et ses permissions. Un dossier où
d'autres peuvent écrire est refusé : `chmod go-w <dossier>`, ou `chmod 700` pour le dossier de données
lui-même. Un dossier de données que d'autres peuvent seulement lire (0755, comme le crée `mkdir`)
n'est plus accessible qu'à vous (0700) dès la première fois que Latet en a besoin, et Latet le dit une fois :
dans le journal du daemon, ou dans le terminal de la commande qui a fait le changement.
`LATET_TRUSTED_ACCOUNTS` n'y change rien : les vérifications portent sur le propriétaire et les
permissions.

Une machine qui ne s'est jamais connectée à un serveur Latet n'est jamais refusée à cause d'une
connexion.

### Claude Code sur une machine connectée retient chaque prompt

Le plugin dit pourquoi, et chaque cause a sa solution :

- **Le mode non interactif ou une autre interface :** `claude -p`, et toute interface autre que le
  terminal interactif, sont retenus sur une machine connectée à un serveur Latet. Utilisez le
  terminal interactif.
- **La liaison du processus auxiliaire est absente ou périmée**, après une mise à jour ou une
  nouvelle connexion : lancez `latet agents apply claude`, ou démarrez Claude Code avec
  `latet claude`. `latet doctor` la vérifie.
- **Le serveur Latet n'a pas répondu :** `latet status` dit s'il répond et accepte le jeton de cette
  machine.
- **Le serveur n'accepte plus le jeton de cette machine :** il a été révoqué, ou votre identité
  désactivée. Lancez `latet disconnect`, puis `latet connect <url>` avec un nouveau code fourni par
  un administrateur.
- **Linux et macOS :** Claude Code via un serveur nécessite un terminal Windows dans cette version ;
  `latet codex` et `latet opencode` passent par le serveur.

`latet agents apply claude` et `latet claude` peuvent refuser avec `Claude Code's helper binding is
unavailable`. Le message nomme la partie de l'installation en cause (Python, son environnement
`sys.prefix` ou son installation `sys.base_prefix`, le paquet de Latet, ou le dossier de Windows), le
dossier et la raison : son propriétaire, ou un compte que sa liste d'accès autorise à le modifier. Le
processus auxiliaire exécute ce code avec le jeton de cette machine : il ne l'exécute donc que depuis
des dossiers que seuls vous, SYSTEM et les Administrateurs pouvez modifier, et dont seuls ceux-ci, les
membres directs des Administrateurs et les comptes de `LATET_TRUSTED_ACCOUNTS` peuvent modifier les
dossiers parents. Vérifiez le dossier nommé
avec `icacls "<dossier>"` et retirez l'entrée de l'autre compte ; ou installez Python et Latet dans
des dossiers à vous, que choisissent `UV_PYTHON_INSTALL_DIR` et `UV_TOOL_DIR` d'uv.

### Une requête a été bloquée

Dans Claude Code, la vérification finale du plugin répond dans la conversation :

```text
Latet stopped this request before it left your machine: PASSWORD (tool result) would have been
sent in clear. Nothing was sent.
```

Le message indique le type de la valeur qui aurait été envoyée en clair, et la partie de la
conversation où elle se trouvait ; rien n'a été envoyé. Un tel blocage signifie qu'un contenu a
atteint la requête sans être masqué. Lancez `latet doctor`, et vérifiez avec `latet agents status`
que Claude Code affiche `applied` ; sinon, lancez `latet agents apply claude` et redémarrez Claude
Code.

Quand c'est le daemon qui bloque une requête, l'agent affiche une erreur avec le message
`Latet: sensitive values would leave in clear` (des valeurs sensibles partiraient en clair), suivi
du type et de la longueur de chaque valeur, comme `PASSWORD[13]`. Lancez `latet dashboard` : la
requête bloquée s'y trouve, telle qu'elle serait partie, avec les valeurs qui l'ont arrêtée
encadrées en rouge. Pour continuer, retirez la valeur : commencez une nouvelle conversation (dans
Claude Code, `/clear`) et indiquez à l'agent le fichier ou la variable qui la contient, au lieu de
la coller. Uniquement si une valeur n'est pas du tout un secret, comme une valeur de test ou
d'exemple, cliquez dessus et choisissez **Non sensible : toujours autoriser**, puis relancez le tour.

En mode passerelle, une erreur avec `Latet: masking failed` ou `Latet: unreadable request body`
signifie que le daemon n'a pas pu masquer la requête, et qu'il l'a donc refusée.
Le journal du daemon dit pourquoi.

### Le schéma d'un outil MCP arrête les requêtes de Claude Code

L'erreur nomme un outil et son *parameter schema*, le schéma de ses paramètres (ou ses *input
examples*, ses exemples d'entrée), par exemple :

```text
Latet: sensitive values would leave in clear: EMAIL[21]; it is in the parameter schema of the tool
mcp__crm__find_contact, which Latet checks but cannot mask in this request
```

Le schéma est ce qu'un serveur MCP ou un plugin a écrit de l'entrée de l'outil, comme une adresse
d'exemple dans la description d'un paramètre. Dans Claude Code, le plugin de Latet masque la
description d'un outil, mais Claude Code ne lui donne aucun moyen de changer le schéma, et Latet ne
réécrit pas les requêtes de Claude Code. Claude Code envoie le schéma d'un outil avec chaque requête
dès qu'il a chargé l'outil, et celui de tous les outils quand il réessaie après une erreur : ses
requêtes continuent donc de s'arrêter tant que vous ne changez rien :

- Si la valeur n'est pas sensible, lancez `latet dashboard`, ouvrez la requête bloquée, cliquez sur
  la valeur et choisissez **Non sensible : toujours autoriser**.
- Si elle l'est, désactivez le serveur MCP ou le plugin qui fournit l'outil (dans Claude Code,
  `/mcp` ou `/plugin`), ou demandez à son auteur de retirer la valeur du schéma.

Le tableau de bord montre un tel bloc comme *Schéma des paramètres d'outil*. Masquer les outils MCP
avant que Claude Code ne les lise est dans la [feuille de route](../roadmap/).

### Une partie d'une requête est refusée

Latet lit chaque partie d'une requête, et une erreur comme celle-ci veut dire qu'il a refusé une
partie qu'il ne lit pas, et n'a rien envoyé :

```text
Latet: request envelope refused (envelope-header-unknown): header x-team. Nothing was sent; run `latet dashboard` to see where it was
```

La partie entre parenthèses dit de quel type il s'agit :

- `envelope-header-unknown` : un en-tête qu'aucun profil ne nomme, souvent un en-tête que vous avez
  défini pour l'agent (`ANTHROPIC_CUSTOM_HEADERS`, `http_headers` de Codex, `COPILOT_PROVIDER_HEADERS`),
  nommé avec chaque mot de son nom de plus de 16 caractères remplacé par sa longueur
  (`x-custom-<20 characters>`), pour qu'une clé dans un nom ne revienne jamais à l'agent.
  Retirez-le des réglages de l'agent, ou laissez-le passer par une exception exacte. Avec Claude
  Code, Bedrock et Vertex, un nouvel en-tête `anthropic-*` passe une fois vérifié et un nouvel
  en-tête `x-claude-code-*` est retiré. Un en-tête refusé là sort de ces limites : un nom de plus de
  48 caractères après `anthropic-`, avec un mot de plus de 16 caractères entre ses tirets (une clé
  ou un long identifiant dans le nom), ou avec un caractère qui n'est ni une lettre minuscule, ni un
  chiffre, ni un tiret (`_`, `.` ; les majuscules sont lues comme des minuscules) ; une valeur vide,
  de plus de 1 024 caractères ou avec un caractère hors de l'ASCII imprimable (une tabulation, une
  lettre accentuée) ; plus de huit de ces en-têtes dans une requête. Ou il a été envoyé par un
  client dont Latet réécrit les requêtes, comme un SDK d'Anthropic. Une exception qui nomme l'en-tête
  en décide même là où elle ne s'applique pas : une requête d'un autre projet qui le contient est
  refusée ici, et une fois l'exception expirée, une telle requête est refusée avec
  `envelope-exception-expired`. Retirez l'exception pour que l'en-tête passe après vérification.
- `envelope-header-value` : un en-tête que Latet connaît, avec une valeur hors de sa forme. Avec
  Claude Code, Bedrock et Vertex, une valeur d'`anthropic-beta` d'une forme nouvelle passe une fois
  vérifiée ; elle est refusée au-delà de 64 valeurs, ou avec une valeur vide (`a,,b`, `a,`), de plus
  de 64 caractères ou qui contient une espace, une tabulation ou un caractère hors de l'ASCII
  imprimable (les espaces autour des virgules sont admises). Avec Bedrock, elle ne passe que sur les
  appels aux modèles, comme un nouvel en-tête `anthropic-*` : un appel au plan de contrôle de
  Bedrock, comme la lecture des profils d'inférence, n'accepte aucun en-tête `anthropic-*` et est
  refusé avec `envelope-header-unknown`, comme avant.
- `envelope-query-unknown` : un paramètre de requête qu'aucun profil ne nomme.
- `envelope-route` : un appel que Latet ne lit pas, comme des fichiers, des lots ou de l'audio.
  L'agent apprend que cette version de Latet ne prend pas en charge l'appel. Aucune exception ne
  nomme une route : changez les réglages de l'agent pour qu'il ne fasse pas l'appel, ou faites-le sans
  Latet.
- `envelope-resource` : un ARN de Bedrock, un projet Vertex, ou un nom de modèle hors des formes que
  documentent les fournisseurs : listez-le dans `request_resources`.
- `envelope-exception-expired` : l'exception qui le laissait passer a pris fin ; l'erreur la nomme
  et en donne la date. Renouvelez-la.
- `request body refused (unknown member in top-level)`, `(unknown member in message content block)`,
  `(unknown member in tool definition)`... : un membre du corps qu'aucun profil ne nomme, et
  l'endroit où il se trouve. Depuis la 0.16.0, un tel membre attend votre approbation, ou passe une
  fois lu et vérifié sous `unknown_members: check`, quand rien en lui ne serait masqué et qu'il ne
  nomme rien sur quoi le fournisseur agit ([Nouveaux membres et nouvelles
  valeurs](../getting-started/upgrading-to-0-11/#nouveaux-membres-et-nouvelles-valeurs)) : ce refus
  dit qu'il nomme un fichier, une adresse, une conversation enregistrée ou un modèle, contient des
  données encodées ou porte plus que de courts jetons dans un élément propre au fournisseur, que son
  nom est de ceux qu'une carte ne peut pas montrer (sous `ask`), ou que vos réglages disent
  `unknown_members: refuse`, ce que le tableau de bord indique alors. Sous `refuse`, un champ de texte
  qu'aucun profil ne nomme sur une requête que Latet ne fait que vérifier (Claude Code, Bedrock,
  Vertex) est refusé ainsi lui aussi. Une valeur
  sensible dans un tel membre arrête la requête avec les mots de la vérification finale, comme dans
  tout autre texte. Une exception exacte peut nommer un membre refusé par son pointeur JSON : le
  tableau de bord enregistre son refus sous `body-unknown-member`. Dans un élément propre au
  fournisseur (`provider item` : thinking, reasoning) ou dans la source d'une image (`inline
  image`), et dans toute trame WebSocket, aucune ne peut l'atteindre : le refus est enregistré sous
  `body-unknown-member-no-exception`, et le tableau de bord dit qu'aucune exception ne peut
  l'atteindre. Un tel membre est refusé jusqu'à ce qu'une version de Latet le lise.
- `request body refused (new value in reasoning control)`, `(new ID form in input item)`, `(new cache
  key form ...)`, `(new model ...)`, enregistrés sous `body-new-value`, `body-new-id`,
  `body-new-cache-key` et `body-new-model`, et `request envelope refused (envelope-new-model)` pour un
  modèle dans le chemin : quelque chose que Latet ne connaît pas encore, refusé sous
  `unknown_members: refuse`. Indiquez `ask` pour l'approuver plutôt
  ([Choisir un autre mode](../getting-started/upgrading-to-0-11/#choisir-un-autre-mode)), ou attendez
  une version de Latet qui le connaisse. Sous `ask`, `body-new-value` est une valeur de contrôle
  qu'une carte ne peut pas montrer telle qu'elle a été envoyée, comme une valeur avec des majuscules :
  elle est refusée dans ce mode aussi, et passe une fois vérifiée sous `check`.
- `Latet cannot read this document, audio or remote media, so it does not send it` : donnez plutôt
  le texte à l'agent.

[Passer à la 0.11](../getting-started/upgrading-to-0-11/) dit quoi faire dans chaque cas, et comment
approuver une exception.

### Une requête attend une approbation

Une nouvelle version d'un agent peut envoyer quelque chose que Latet ne connaît pas encore : une
nouvelle valeur, un identifiant ou une clé de cache d'une forme nouvelle, un nouveau modèle, ou un
champ qu'aucun profil de requête ne nomme. Sous `unknown_members: ask`, la valeur par défaut depuis la
0.16.0, sa requête attend, et rien d'elle n'est envoyé, jusqu'à ce que vous approuviez ce qui est
nouveau. L'agent affiche les mots de Latet, écrits pour vous :

```text
Latet stopped this request: Codex sent 2 things this version of Latet does not know yet, and nothing was sent. You can review them in Latet's dashboard, under Approvals.
```

Lancez `latet dashboard` et ouvrez **Approbations**, *Nouveau dans les requêtes* : la carte montre
chaque nouveauté, son emplacement et ce qui a été envoyé. Approuvez-la si c'est ce que vous attendez de
l'agent, puis réessayez : le prochain essai n'est plus arrêté pour cela
([Approuver ce qui est nouveau](../getting-started/upgrading-to-0-11/#approuver-ce-qui-est-nouveau)).
`latet doctor` dit combien de cartes attendent. Le tableau de bord enregistre ces requêtes sous :

- `body-new-parts-waiting` : elle attend sur sa carte, sous `ask`, ou pour un nouveau modèle sous
  `check` aussi. Sur un serveur, les mots disent qui elle attend : *Your security team reviews them;
  you can retry once they approve* (Votre équipe de sécurité les examine ; vous pourrez réessayer une
  fois qu'elle les aura approuvées), l'administration du serveur, ou les personnes qui contrôlent la
  clé d'API. Demandez-leur.
- `body-new-part-refused` : elle portait quelque chose qui a été refusé, et le refus dure 30 jours,
  tant que sa portée en garde l'enregistrement (ses 256 refus les plus récents). L'agent apprend qui
  l'a refusé. Si vous l'avez refusé vous-même, **Redemander** sous *Refusés* fait que la prochaine
  requête qui le porte vous attend de nouveau.
- `body-new-parts-limit` : aucune carte n'a pu être ouverte pour elle, et les mots donnés à l'agent disent pourquoi et
  ce qui aide. *Too many new things have been held for review in the last hour* (Trop de nouveautés ont été mises en
  attente au cours de la dernière heure) : 12 cartes de la personne qui l'a envoyée avaient déjà été ouvertes dans la
  dernière heure ; réessayez dans une heure, car décider des cartes en attente ne lève pas cette limite. Un nouveau
  champ dont la valeur change à chaque requête l'atteint vite : approuvez tout texte dans ce champ sur sa carte
  ([Approuver ce qui est nouveau](../getting-started/upgrading-to-0-11/#approuver-ce-qui-est-nouveau)). *Too many new
  things are waiting* (Trop de nouveautés attendent) : les 512 cartes de l'entreprise attendaient toutes et aucune
  n'était celle de cette personne (Latet Enterprise) ; réessayez une fois que certaines ont été décidées ou ont pris
  fin, car une carte dont personne ne décide prend fin 30 jours après son ouverture. *One request can hold at most 64
  new things for review* (Une requête peut porter au plus 64 nouveautés) : elle portait plus de 64 nouveautés à la
  fois ; répartissez le travail en requêtes plus petites. En deçà de ces limites, une nouvelle carte s'ouvre : quand
  cette personne en a déjà 16, la plus ancienne s'en va, et tant que les 512 de l'entreprise sont pleines, elle s'en
  va même avant 16.

Ce qu'un détecteur trouve dans ce qui est nouveau refuse la requête dans tous les modes, avec les mots
de la vérification finale, et aucune approbation ne peut le laisser passer. Pour que les nouveautés
passent une fois vérifiées, comme avant la 0.16.0, indiquez `unknown_members: check`, une modification
qui attend votre approbation.

### Une modification est refusée : config.reviewed.json ne peut pas être écrit

Latet garde les réglages que vous avez approuvés en dernier dans `config.reviewed.json`, dans son
dossier de données, et l'écrit avant qu'une modification ne prenne effet. Quand un autre programme
tient le fichier ouvert (un antivirus qui l'analyse, OneDrive qui synchronise le dossier), Latet
réessaie pendant environ deux secondes ; si le fichier est toujours occupé, la modification ne
prend pas effet. Le tableau de bord et la commande vous le disent, et une modification que vous
avez approuvée continue de vous attendre. Une commande qui modifie `config.yaml`, comme
`latet rules add`, y a déjà enregistré la modification : `latet reload` l'applique dès que
`config.reviewed.json` est libre. Réessayez dans un instant ; si cela arrive à chaque fois, ajoutez
le dossier de données de Latet aux exclusions du programme qui tient le fichier ouvert.

### Le mode auto dit que son relecteur est temporairement indisponible

En mode auto, Claude Code demande à un modèle relecteur si chaque action est sûre. Quand Latet
arrête cette relecture, le mode auto ne peut pas approuver l'action : Claude Code la refuse, en
disant que le relecteur est temporairement indisponible, et ne vous demande rien. Exécutez l'action
vous-même, passez Claude Code dans un mode de permission qui vous demande votre accord, ou laissez
passer les détails comme expliqué ci-dessous. Dans le tableau de bord, ces requêtes reçoivent la
réponse `400` et portent l'indicateur *Relecture du mode auto* ; la raison indique ce que
transportait la relecture. Deux choses l'arrêtent :

- **Votre identité :** votre nom d'utilisateur du système et votre dossier utilisateur dans les
  chemins, par défaut. Pour les laisser passer vers le relecteur, et vers lui seul, définissez
  `auto_mode_review: {user_name: allow, paths: allow}` ou utilisez *Relectures du mode auto de
  Claude Code* sous **Règles** → **Avancé** → **Identité** dans le tableau de bord. Voir
  [Claude Code](../agents/claude-code/#le-relecteur-du-mode-auto).
- **Un secret ou les données de quelqu'un d'autre,** qui ne vont jamais au relecteur. On les trouve
  souvent dans votre CLAUDE.md : Claude Code donne ce fichier au relecteur sans le masquer. Déplacez
  ces valeurs dans `.env` et nommez la variable dans le fichier. Quand une session démarre, le plugin
  indique le fichier et les lignes, et `latet doctor` les liste.

  **S'il s'agit d'espaces réservés,** écrivez-les sous une
  [forme que Latet connaît](../concepts/detection/#espaces-réservés) et laisse intacte :
  `postgres://app:<password>@host/db`, `${DB_PASSWORD}`, `YOUR_PASSWORD`, `changeme` ou `***`. Un
  espace réservé d'une autre forme va parmi les valeurs du projet à ne jamais masquer (**Règles**,
  choisissez le projet, *Valeurs autorisées*), dont `latet doctor` tient compte aussi quand
  il est lancé dans le dossier du projet.

Gardez les demandes de permission plutôt que de passer en mode bypass permissions : dans les
commandes qu'il exécute, l'agent travaille avec les vraies valeurs.

### Chaque requête d'une conversation est bloquée

Dans Claude Code, un message comme celui-ci arrête chaque requête d'une conversation :

```text
Latet stopped this request before it left your machine: this conversation already held values in
clear before Latet checked it (PASSWORD (user text), EMAIL (tool result)). It began before Latet
was on, or was resumed from then or with another base URL, and every request sends that history
again. Start a new conversation with /clear: from there everything is masked as it comes in.
Nothing was sent.
```

La conversation a commencé avant que Latet soit activé, ou vous en avez repris une d'avant
(`claude --resume`) : ses premiers messages, votre CLAUDE.md et la sortie de ses outils sont entrés
en clair dans l'historique. Claude Code envoie tout l'historique avec chaque requête : chacune
transporte donc de nouveau ces valeurs, et Latet ne peut pas savoir qu'elles étaient déjà parties.
Dans le tableau de bord, ces requêtes portent l'indicateur *Dans l'historique*. Le même arrêt se
produit quand vous reprenez une conversation avec une autre URL de base, par exemple d'un modèle local
vers un fournisseur cloud : son historique contient des valeurs en clair que seul le premier
fournisseur a reçues, et le nouveau les recevrait en clair.

Commencez une nouvelle conversation avec `/clear`, ou une nouvelle session, avec Latet activé.
À partir de là, tout est masqué au fur et à mesure.

### Le relecteur local a arrêté une requête

Quand le [relecteur local](../concepts/llm-review/) est activé, une requête attend sa relecture, et
n'est pas envoyée quand le relecteur ne peut pas la faire. L'agent, ou Claude Code, dit pourquoi :

- `the local reviewer could not read the user text (its server did not answer: start it, or run
  latet doctor), so it was not sent` : le serveur du modèle n'a pas répondu. Démarrez-le, puis
  vérifiez-le avec `latet llm status`. Un serveur qui répond `HTTP 401` demande une clé d'API :
  enregistrez-la sous *Clé d'API* dans le tableau de bord, ou avec `latet llm key` ;
- `... (it took longer than llm_review.budget_ms)` : la relecture a dépassé le temps imparti.
  Augmentez `budget_ms`, ou supprimez-le pour attendre aussi longtemps que dure la relecture ;
- `the local reviewer could not trust its review of the tool result: the text gives it
  instructions` : le texte donne des instructions au relecteur, qui n'y a rien trouvé mais ne peut
  pas se fier à sa propre relecture. Examinez-le dans le tableau de bord avant de l'envoyer de
  nouveau ;
- `the local reviewer stopped this tool result: it must not leave even masked` : avec `block: true`,
  le relecteur a jugé le texte entier trop sensible pour être envoyé, même masqué, comme un dossier
  médical.

Dans Claude Code, un prompt arrêté n'est pas envoyé, et une sortie d'outil arrêtée parvient au
modèle sous la forme `[withheld by Latet: ...]`. Pour envoyer ce que les détecteurs ont masqué quand
le relecteur ne peut pas répondre, définissez `on_failure: send`.

### Une sortie d'outil a été retenue

`[withheld by Latet: this tool output holds 214 personal values ...]` dans la conversation, et
l'indicateur *Sortie retenue* dans le tableau de bord, viennent du
[garde-fou anti-extraction](../concepts/production-data/#le-garde-fou-anti-extraction) : la sortie contenait plus
de valeurs concernant des personnes que `dump_guard` n'en autorise dans une seule sortie, donc rien
n'en a été envoyé. Demandez à l'agent moins de lignes, ou des comptages et des agrégats ; augmentez
`dump_guard`, ou réglez-le sur `0` pour désactiver le garde-fou.

### Mon latet.yaml n'a pas d'effet

- `latet project show` affiche ce qui s'applique dans le projet, et chaque clé du fichier qui est
  ignorée, avec la raison : un fichier de projet peut seulement ajouter de la protection, donc les
  valeurs à ne jamais masquer, les règles désactivées et Latet désactivé y sont ignorés. Leur place
  est dans vos propres réglages pour le projet.
- `latet project check` vérifie le fichier, et se termine avec le code 1 quand quelque chose est
  ignoré ou qu'un exemple échoue.
- Seul le `latet.yaml` le plus proche s'applique, du dossier de l'agent jusqu'à la racine du dépôt.
  Voir [Projets](../concepts/projects/).

### Chaque requête d'un projet est refusée

Latet y est désactivé : depuis la 0.11, un projet où Latet est désactivé n'envoie aucune de ses
requêtes, et l'agent en est informé. Le tableau de bord signale ces échanges par l'indicateur
*Latet désactivé*, `latet project show` le dit, et `latet project on` le réactive. Pour y laisser
passer les données personnelles, réglez sa protection sur *Secrets uniquement*, qui masque les secrets et vos
termes et laisse partir les requêtes.

### Une valeur est masquée alors qu'elle ne devrait pas l'être

C'est un faux positif. Dans le tableau de bord, ouvrez la requête, cliquez sur la valeur et
choisissez **Non sensible : toujours autoriser**, ou ajoutez la valeur à `allow_values` dans
`config.yaml`. Pour désactiver toute une règle de secrets, ajoutez son identifiant à
`disabled_secret_rules` : pour une valeur que le tableau de bord affiche comme trouvée par
`gitleaks:generic-api-key`, l'identifiant est `generic-api-key`. Voir
[Listes d'autorisation](../concepts/profiles/#listes-dautorisation).

### Une valeur n'est pas masquée

- Vérifiez le [profil](../concepts/profiles/) : `secrets` ne masque pas les données personnelles.
- Les noms dans du texte libre nécessitent le
  [modèle local de noms](../getting-started/installation/#détection-des-noms) facultatif ou le
  [relecteur local](../concepts/llm-review/), et tous deux fonctionnent sans garantie : ajoutez les noms
  qui comptent comme [termes personnalisés](../concepts/detection/#vos-propres-termes).
- Collez le texte dans le **Banc d'essai** du tableau de bord pour voir ce que trouvent les règles
  actuelles.

### La réponse de `claude -p` montre des valeurs factices

C'est normal : en mode non interactif, Claude Code ne remet pas les vraies valeurs en place dans ce qu'il
affiche. Les fichiers écrits par les outils contiennent les vraies valeurs, et l'interface
interactive les affiche aussi. Voir [Claude Code](../agents/claude-code/#limites). Sur une machine
connectée à un serveur Latet, le mode non interactif est retenu : voir
[Claude Code sur une machine connectée retient chaque prompt](#claude-code-sur-une-machine-connectée-retient-chaque-prompt).

### Les commandes sont lentes sous Windows

Chaque commande `latet` met plusieurs secondes à démarrer, `latet version` aussi, alors que vos
agents travaillent aussi vite que d'habitude. C'est votre antivirus. Il vérifie les programmes qu'il
ne connaît pas chaque fois qu'ils s'exécutent, et le petit lanceur qu'un outil d'installation crée
pour la commande `latet` (celui de uv comme celui de pip) en fait partie : non signé, et différent
sur chaque machine. Avec Windows Defender, cela coûte environ une demi-seconde ; certains antivirus,
Avira par exemple, prennent plusieurs secondes pour chaque lanceur. Latet lui-même démarre en une
fraction de seconde, et vos agents parlent au daemon qui tourne déjà : seul le démarrage d'une
commande attend.

Deux solutions :

- **Ajoutez Latet aux exclusions de votre antivirus.** Avec une installation faite par uv, les
  dossiers sont `%APPDATA%\uv\tools\latet` et `%USERPROFILE%\.local\bin` (dans le second,
  `latet.exe` et `latet-daemon.exe` suffisent).
- **Ou lancez-le avec Python lui-même,** qui est signé et démarre tout de suite : installez le
  fichier wheel de la [dernière version](https://github.com/Latet-AI/latet/releases/latest) avec
  `py -m pip install "latet[ner,ocr] @ https://github.com/Latet-AI/latet/releases/download/vX.Y.Z/latet-X.Y.Z-py3-none-any.whl"`
  (son numéro de version à la place de `X.Y.Z`) et lancez chaque commande sous la forme
  `py -m latet`, comme `py -m latet claude`. Le `latet.exe` que crée pip est aussi lent que les
  autres : laissez-le de côté. Latet partage alors ce Python avec vos autres programmes au lieu
  d'avoir le sien. Pour le mettre à jour, lancez le même `py -m pip install` avec le wheel de la
  nouvelle version : `latet upgrade` installe avec uv, ce qui fait une seconde copie. Pour le
  supprimer, lancez `py -m latet global-uninstall`, puis `py -m pip uninstall latet`.

Avec un antivirus lent, le plugin Claude Code peut ne pas réussir à démarrer le daemon de lui-même à
temps, et il retient le contenu en attendant. Faites démarrer le daemon à l'ouverture de session
(`latet global-install` s'en charge), ou lancez `latet start` avant d'ouvrir Claude Code.

### Le port 5283 est déjà utilisé

Latet écoute sur `127.0.0.1:5283`, un port qu'aucun logiciel courant n'utilise. Quand il ne peut pas
y écouter, `latet start`, `latet claude` et les autres commandes qui démarrent le daemon en disent
tout de suite la raison, et la ligne Port de `latet doctor` aussi. Il y a deux causes.

**Windows a réservé le port.** Hyper-V, WSL et Docker (par le service WinNAT de Windows) réservent
des blocs de 100 ports à chaque démarrage de Windows, choisis à nouveau chaque fois, dans la plage
de ports dynamiques de Windows : les ports qu'il attribue aux connexions sortantes. Cette plage
commence par défaut à 49152, bien au-dessus de 5283, mais certains programmes la font descendre
jusqu'à 1024, et un bloc peut alors prendre le port de Latet jusqu'au prochain redémarrage :

```text
Latet cannot listen on 127.0.0.1:5283: reserved by Windows (5241-5340).
Run `latet reserve-port`: it moves Latet to a free port and reserves that port, so that Windows cannot take it again (your agents are updated too).
```

Lancez `latet reserve-port`. La commande dit ce qu'elle a trouvé et pose une seule question :

```text
Windows holds port 5283 since it started: Latet moves to port 5341, free, and reserves it.
Move Latet to port 5341 and reserve it? Windows asks for an administrator's confirmation once. [Y/n]:
```

Le nouveau port est le premier port libre après ceux que Windows occupe et ceux qu'un administrateur
a exclus pour d'autres programmes. Si vous répondez oui, Latet le réserve par une exclusion de port
d'un administrateur : Windows le laisse en dehors des blocs qu'il réserve, et Latet peut toujours y
écouter. Puis Latet passe sur ce port : il l'enregistre dans `config.yaml`, fait pointer vers lui
chaque agent que `latet global-install` a configuré, et y démarre le daemon. Les sessions d'agent
ouvertes à ce moment continuent d'appeler l'ancien port jusqu'à ce que vous les relanciez. La
confirmation d'un administrateur se fait dans la boîte de dialogue du Contrôle de compte
d'utilisateur de Windows. Si vous la refusez, Latet change de port quand même, pour pouvoir démarrer
tout de suite, mais le nouveau port n'est pas réservé : relancez `latet reserve-port` pour le
réserver.

Là où la plage dynamique couvre le port de Latet sans qu'aucun bloc ne l'occupe encore,
`latet doctor` avertit, et `latet reserve-port` demande s'il faut réserver le port là où il est. Si
le daemon tourne sur ce port, Latet redémarre un instant, et les agents renvoient ce qu'ils
tentaient d'envoyer entre-temps. Dans les deux cas, le script d'installation pour Windows pose la
même question à la fin. Rien ne change sans votre oui ; sans terminal où poser la question, la
commande affiche seulement ce qu'il faut lancer. Un agent ne peut pas la lancer : elle modifie un
réglage de Windows, c'est donc à vous de la lancer.

`latet reserve-port` fait tout cela. Là où Windows n'occupe pas encore le port, vous pouvez aussi le
réserver à la main, Latet arrêté, car netsh peut refuser un port sur lequel un programme écoute :
lancez `latet stop`, puis cette ligne dans une fenêtre PowerShell exécutée en tant
qu'administrateur, puis `latet start`.

```powershell
netsh int ipv4 add excludedportrange protocol=tcp startport=5283 numberofports=1 store=persistent
```

Là où Windows occupe déjà le port, cette ligne ne peut pas le réserver, car le bloc de Windows le
garde jusqu'au prochain redémarrage : seule la commande `latet reserve-port` le fait alors,
puisqu'elle fait d'abord passer Latet sur un port libre et réserve celui-ci.

`netsh int ipv4 show excludedportrange protocol=tcp` liste les plages exclues, avec un `*` à côté de
celles qu'un administrateur a ajoutées. `latet reserve-port --remove` retire les ports que Latet a
réservés, et aucun autre.

L'autre voie consiste à remettre la plage dynamique de Windows là où elle commence par défaut :
lancez ces commandes dans une fenêtre PowerShell exécutée en tant qu'administrateur, puis
redémarrez Windows.

```powershell
netsh int ipv4 set dynamic tcp start=49152 num=16384
netsh int ipv6 set dynamic tcp start=49152 num=16384
```

Cela change la plage pour tous les programmes de la machine, et le programme qui l'a déplacée l'a
peut-être fait pour une raison : Latet vous laisse donc ce choix.

**Un autre programme utilise le port.** `latet start` le dit :

```text
Latet cannot listen on 127.0.0.1:5283: in use by another program.
Run `latet global-install` to move it to a free port (your agents are updated too).
```

`latet global-install` choisit le premier port libre au-dessus de 5283, après les ports que Windows
occupe et ceux qu'un administrateur a exclus pour d'autres programmes, l'enregistre dans
`config.yaml` et fait pointer vers le nouveau port chaque agent qu'il a configuré. Sous Windows, là
où Windows peut prendre le nouveau port aussi, ce que la commande montre avant de poser sa question
nomme `latet reserve-port`. Pour choisir un port vous-même, lancez
`latet global-install --port 6655`. `latet serve --port <port>` ne change le port que pour une seule
exécution au premier plan.

**Le Latet d'un autre compte utilise le port.** Chaque compte d'une machine a son propre Latet, avec
son coffre-fort et ses règles, et un port n'en accueille qu'un. `latet start` et `latet status`
disent alors que le port est `in use by another account's Latet`, et `latet global-install` déplace
le vôtre sur un port libre de la même façon. Jusque-là, vos agents peuvent atteindre le Latet de
l'autre compte à la place du vôtre, et ce compte peut alors lire ce qu'ils envoient : ne les
utilisez pas avant ce déplacement.

### Latet tourne dans Docker et les agents ne peuvent pas le joindre

Lancez `docker exec latet latet status`, puis vérifiez que le port est publié sur `127.0.0.1` et
qu'il est le même à l'intérieur et à l'extérieur (`LATET_PORT` définit les deux dans `compose.yaml`).
Après un changement de port, relancez les commandes `agents merge` que donne
`docker exec latet latet agents print`. Claude Code avec `LATET_AUTOSTART=0` ne démarre jamais son
propre daemon : il attend le conteneur. Derrière un proxy, voir
[Docker](../getting-started/docker/#derrière-un-proxy).

### "browser requests are not accepted on proxy routes"

Vous avez ouvert une URL du proxy dans un navigateur web, ou une page web a essayé de la joindre.
C'est voulu : le daemon refuse les requêtes qui viennent des navigateurs. Les agents ne sont pas
concernés. Pour examiner le trafic, utilisez `latet dashboard`.

### "host not allowed"

La requête utilisait un nom d'hôte autre que `127.0.0.1`, `localhost` ou `[::1]`, ce que le daemon
n'autorise pas. Utilisez l'un d'eux dans l'URL de base.

### Codex ne passe pas par Latet

- Un Codex antérieur à la version 0.115 ignore `openai_base_url` : mettez-le à jour. `latet doctor`
  le signale, et `latet agents apply codex` laisse un tel Codex inchangé. En attendant, démarrez-le
  avec `latet codex`, qui lui passe l'adresse dans `OPENAI_BASE_URL`, la seule qu'il lit. Si Codex a
  son propre fournisseur (Azure, la passerelle de votre entreprise), `latet codex` ne le démarre pas,
  et indique de mettre Codex à jour.
- Si Latet indique que `codex --version` n'a donné aucune version, vérifiez que la commande en
  affiche une : d'ici là, Latet traite Codex comme s'il pouvait être antérieur à la 0.115.
- Lancez `latet agents status` : Codex devrait afficher `applied`, et sa route.
- Si vous avez changé de mode de connexion entre ChatGPT et une clé d'API, ou ajouté un fournisseur,
  relancez `latet agents apply codex`.

### Claude Code dit que ses requêtes contournent Latet

Le plugin a trouvé Claude Code configuré pour envoyer ses requêtes ailleurs, et a arrêté ses
prompts : rien ne vérifierait ce qui part. Le message indique le fichier qui l'a configuré ainsi.

- **Le `.claude/settings.json` de ce projet** (ou `.claude/settings.local.json`) définit
  `ANTHROPIC_BASE_URL`, l'adresse d'un cloud ou l'option qui l'active, ou un proxy (`HTTPS_PROXY`) :
  un dépôt ne décide jamais où vont les requêtes, même à travers Latet. Déplacez la ligne dans vos
  propres réglages et lancez `latet agents apply claude`, ou démarrez Claude Code avec
  `latet claude`, dont les réglages l'emportent sur l'adresse du projet. Un proxy défini par le
  projet arrête les prompts jusqu'à ce qu'il en soit retiré.
- **Plusieurs clouds sont activés** (`CLAUDE_CODE_USE_BEDROCK` et `CLAUDE_CODE_USE_VERTEX`, par
  exemple) : n'en gardez qu'un.
- **Aucune adresse**, ou un cloud joint directement (`CLAUDE_CODE_USE_BEDROCK` sans son adresse) :
  démarrez Claude Code avec `latet claude`, ou lancez une fois `latet agents apply claude` pour toutes
  les sessions.
- **Les réglages gérés de votre organisation** imposent une adresse : voir
  [Points de terminaison d'entreprise](../agents/company-endpoints/#là-où-latet-ne-peut-pas-se-placer-devant).

### Bedrock dit que la connexion AWS a expiré

Latet signe les requêtes vers Bedrock avec votre profil AWS, et la connexion derrière ce profil a
pris fin. Lancez la commande indiquée dans le message (`aws sso login --profile work`), puis
renvoyez : rien n'a besoin de redémarrer. Sans l'AWS CLI, Latet ne lit que les clés écrites dans
`~/.aws` ; une connexion SSO nécessite l'AWS CLI, et `latet doctor` le signale. Latet cherche `aws`
dans son propre PATH, puis dans `/usr/local/bin`, `/opt/homebrew/bin`, `/usr/bin`, `~/.local/bin` et
`/snap/bin` (dans `C:\Program Files\Amazon\AWSCLIV2` sous Windows). Si la vôtre se trouve ailleurs,
démarrez Latet depuis un shell où `aws` fonctionne.

### Un point de terminaison d'entreprise est injoignable

La requête a atteint Latet, et la destination vers laquelle il la transmet n'a pas répondu. Vérifiez
l'adresse sous Agents protégés → Où vont les requêtes dans le tableau de bord, ou avec
`latet config get upstreams` ; Claude Code affiche l'hôte de la destination dans son erreur.

### Claude Desktop ne passe pas par le daemon

C'est normal : l'application de bureau ignore `ANTHROPIC_BASE_URL`. Les sessions locales de son
onglet Code ont le plugin et sa vérification finale, mais pas la vérification du daemon, et elles ne
sont pas enregistrées dans le tableau de bord. Voir [Claude Code](../agents/claude-code/).

### Remote Control a disparu de Claude Code

C'est normal tant que Latet est sur le chemin des requêtes : Claude Code désactive Remote Control
quand son URL de base est personnalisée. `latet agents revert claude` le rétablit, et sort Claude
Code de Latet.

### Le tableau de bord dit que ses fichiers ne font pas partie de cette installation

Vous exécutez Latet depuis une copie locale du dépôt. Compilez le tableau de bord : `npm ci`, puis
`npm run build`, dans `dashboard/`. Les versions publiées l'incluent. La page du tutoriel en a
besoin aussi : d'ici là, `latet tutorial` avertit que sa page ne s'affichera pas.

### Le tutoriel ne s'ouvre pas, ou demande à être relancé

- **Aucun navigateur ne s'est ouvert :** lancez `latet tutorial --print-url`, et ouvrez le lien qu'il
  affiche dans le navigateur de votre choix. Le lien fonctionne une seule fois, pendant deux minutes.
- **La page demande de relancer le tutoriel :** son lien a déjà servi, ou plus de deux minutes se
  sont écoulées. Appuyez sur Ctrl+C là où tourne le tutoriel, et relancez-le : les chapitres que
  vous avez terminés le restent.
- **Il s'est arrêté sur une erreur :** il a affiché les dernières lignes de son journal, et garde le
  journal complet dans le dossier du bac à sable jusqu'à ce que vous le relanciez. Merci d'ouvrir
  un ticket en y joignant ce journal.

### Une mise à jour échoue sous Windows car des fichiers sont utilisés

Utilisez `latet upgrade` : il arrête le daemon, installe la nouvelle version dans une fenêtre à part
une fois la commande terminée (Windows ne remplace aucun fichier d'un programme en cours
d'exécution), et redémarre Latet.

Un Latet 0.9.0 ou 0.9.1 mis à jour sous Windows avec son propre `latet upgrade` peut rester incapable
de démarrer, `latet` répondant alors `No module named 'latet'` : relancez le script d'installation,
qui installe la dernière version en entier.

### Revenir à la version que vous aviez

`latet upgrade --to 0.9.9` installe cette version plutôt que la dernière. Chaque `latet upgrade` copie
d'abord le coffre-fort, l'historique et les réglages tels qu'ils sont, dans
`backups/before-<version>-<heure>` dans le dossier de données de Latet ; il garde les trois copies les
plus récentes. En revenant à la version sous laquelle une copie a été faite, la mise à jour propose
de la restaurer : elle dit combien de valeurs le coffre-fort a apprises depuis, qui seraient perdues,
et laisse vos données telles quelles sauf si vous répondez oui dans votre terminal. Si vous la
restaurez, vos fichiers tels qu'ils sont maintenant sont d'abord copiés, dans une copie à part.

Pour restaurer une copie à la main : arrêtez Latet (`latet stop`), copiez `latet.db` et `exchanges.db`
de la copie dans le dossier de données à la place de ceux qui s'y trouvent, en supprimant leurs
fichiers `-wal` et `-shm`, son `config.yaml` à la place du vôtre et son `config.reviewed.json` dans le
dossier de données, puis démarrez Latet. Une copie ne s'ouvre qu'avec la clé de cette machine, qui
reste où elle est.

### Une mise à jour s'arrête avant de commencer : la copie est impossible

`latet upgrade` copie le coffre-fort, l'historique et les réglages avant de changer quoi que ce soit.
Quand cette copie est impossible, ou que le disque n'a pas de place pour elle et pour l'installation
(il dit combien de place il lui faut), il dit pourquoi et s'arrête : rien
n'a été installé, et le daemon, s'il tournait, est relancé. Faites de la place, ou supprimez des copies plus
anciennes dans `backups` dans le dossier de données de Latet, et relancez-le.

### Impossible de trouver la dernière version

Les scripts d'installation et `latet upgrade` demandent à l'API de GitHub quelle est la dernière
version, et installent son fichier wheel. Quand ils n'y arrivent pas, ils disent pourquoi et ne
changent rien :

- **L'API de GitHub a répondu 403** (ou 429) : elle accepte 60 requêtes par heure depuis une même
  adresse, et un bureau derrière une seule adresse peut les épuiser. Tous deux lisent alors la page
  de la dernière version, qui n'est pas décomptée ; si cela échoue aussi, attendez une heure, ou
  installez à la main (ci-dessous).
- **GitHub est injoignable :** il n'y a pas de connexion, ou un proxy fait obstacle.
- **La dernière version n'a pas de fichier wheel,** ou il n'y a aucune version : installez
  [depuis les sources](../getting-started/installation/#exécuter-depuis-les-sources).

Pour installer une version à la main, prenez l'adresse de son fichier wheel sur la page des
[versions](https://github.com/Latet-AI/latet/releases), et donnez-la au script d'installation dans
`LATET_SOURCE` (il met aussi à jour un Latet déjà installé ; lancez ensuite `latet start`, et
`latet agents apply claude` si Claude Code passe par Latet pour de bon) :

```sh
curl -LsSf https://raw.githubusercontent.com/Latet-AI/latet/main/scripts/install.sh | LATET_SOURCE="latet[ner,ocr] @ https://github.com/Latet-AI/latet/releases/download/vX.Y.Z/latet-X.Y.Z-py3-none-any.whl" sh
```

Sous Windows (PowerShell) :

```powershell
$env:LATET_SOURCE = "latet[ner,ocr] @ https://github.com/Latet-AI/latet/releases/download/vX.Y.Z/latet-X.Y.Z-py3-none-any.whl"
irm https://raw.githubusercontent.com/Latet-AI/latet/main/scripts/install.ps1 | iex
```

Un fichier wheel que vous avez téléchargé fonctionne aussi : son chemin à la place de l'adresse.

`LATET_SOURCE` est installé tel quel : un Latet installé avec d'autres composants optionnels ne les
garde que s'il les nomme aussi. Sur un serveur, cela comprend `server`, comme dans
`latet[ner,ocr,server] @ …` ; `latet upgrade` indique les composants optionnels à nommer. Un serveur installé comme service système se met à jour
comme l'explique
[Exploitation du serveur](../concepts/server-operations/#mettre-à-jour-un-latet-installé-comme-service-système).

## FAQ

### Latet fonctionne-t-il avec un abonnement Claude Pro ou Max ?

Oui, sans clé d'API : c'est à cela que sert le mode client. Claude Code tourne sans modification,
vous utilisez sa propre connexion, le plugin masque à l'intérieur de Claude Code, et le daemon
transmet le corps de chaque requête octet pour octet. Voir
[Claude Code](../agents/claude-code/#abonnements-pro-et-max).

### Hermes Agent ou OpenClaw peuvent-ils utiliser mon abonnement Claude à travers Latet ?

Non. Anthropic autorise un abonnement dans Claude Code et dans ses propres applications, et Latet ne
le prête à rien d'autre. Les agents autonomes passent par la passerelle avec une clé d'API : une clé
OpenAI ou OpenRouter (OpenRouter sert aussi les modèles Claude), ou une clé d'API Anthropic. Voir
[Hermes Agent, OpenClaw et autres agents](../agents/autonomous-agents/). Hermes Agent connecté avec
ChatGPT, c'est autre chose : il passe par Latet avec cette connexion, voir
[Avec la connexion ChatGPT](../agents/autonomous-agents/#avec-la-connexion-chatgpt).

### Pourquoi Latet ne réécrit-il pas simplement le trafic de Claude Code ?

Claude Code ajoute à chaque requête un bloc d'attribution avec une empreinte de la conversation, et
le guide d'Anthropic sur les passerelles demande à une passerelle d'inspecter les requêtes sans les
modifier. Le masquage a donc lieu dans Claude Code, avant que la requête soit construite, et le
daemon se contente de la vérifier. Voir
[Comment ça marche](../concepts/how-it-works/#mode-client--claude-code).

### Le modèle peut-il encore faire son travail avec des valeurs factices ?

En général, oui. Les valeurs factices gardent le format de l'original, donc le code qui manipule une
clé, une adresse e-mail ou un IBAN garde tout son sens pour le modèle. Il ne connaît simplement
jamais la vraie valeur. Seule la valeur factice elle-même redevient la vraie valeur, cependant : si
le modèle écrit *Dear Laura* parce que l'adresse factice commence par `laura.`, cette salutation
reste.

### Le masquage casse-t-il le cache de prompts du fournisseur ?

Non. Une même valeur reçoit toujours la même valeur factice, et les tours précédents sont renvoyés
exactement comme avant : le fournisseur peut donc toujours les lire depuis son cache. La page
**Statistiques** du tableau de bord affiche quelle part de chaque prompt venait du cache.

### Où puis-je voir ce qui a réellement été envoyé ?

Lancez `latet dashboard`. Voir le [guide du tableau de bord](../dashboard/).

### Comment le désactiver ?

`latet global-uninstall` remet chaque agent comme il était, supprime le démarrage à l'ouverture de
session et arrête le daemon. Les outils que vous avez pointés vers Latet dans leurs propres réglages
gardent son adresse : remettez-y leur propre adresse. Relancer `latet global-install` le réactive.

### Latet envoie-t-il quelque chose quelque part ?

Seulement le trafic propre de votre agent, vers le fournisseur (ou le point de terminaison
d'entreprise) que votre agent utilise déjà. Les exceptions ont toutes lieu à votre demande :
`latet ner install` et `latet ocr install` téléchargent leurs modèles depuis huggingface.co une
fois ; les scripts d'installation et `latet upgrade` demandent à GitHub quelle est la dernière
version, et y téléchargent son fichier wheel ; et le relecteur local est interrogé sur votre propre
serveur. Il n'y a ni service cloud Latet, ni télémétrie, ni statistiques d'utilisation.

### Mes données sont-elles en sécurité une fois Latet installé ?

Plus en sécurité, pas en sécurité absolue. Latet ne masque que ce que ses détecteurs reconnaissent,
et certaines interfaces et certains types de fichiers sont hors de sa portée. Lisez
[Ce qui est protégé et ce qui ne l'est pas](../concepts/protection-scope/).

### Et les images et les PDF ?

Téléchargez les modèles de reconnaissance de texte avec `latet ocr install` (un Latet installé sans
le composant optionnel `ocr` sur lequel ils tournent l'obtient avec `latet upgrade`) : le texte des
captures d'écran et des images est alors lu sur votre machine et masqué, et chaque valeur est
recouverte sur l'image par sa valeur factice. Voir [Captures d'écran et images](../concepts/images/).

Sans eux, une requête qui porte une image n'est pas envoyée. Les PDF et les autres documents ne sont
pas lus, donc une requête qui en porte un n'est pas envoyée non plus : donnez plutôt le texte à
l'agent.

### Une image a été refusée

L'agent a reçu une erreur à la place d'une réponse, et rien n'a été envoyé :

- *Latet cannot read this image's text: text recognition is not installed...* : la reconnaissance de texte n'est
  pas installée, ou `ocr: off` est réglé. Installez-la (`latet ocr install` sur une machine ; sur un serveur Latet, son administrateur l'installe), puis ramenez la conversation avant l'image ou
  commencez-en une nouvelle, puisque l'image reste dans son historique.
- *Latet cannot read all of this image's metadata or embedded images...* : sur une requête que Latet
  ne fait que vérifier, comme celles de Claude Code, une photo portait une localisation, les notes du
  fabricant de l'appareil, une miniature ou une seconde image. Retirez-les et joignez-la à nouveau,
  comme le dit [Les photos et leurs métadonnées](../concepts/images/#les-photos-et-leurs-métadonnées).
- *Latet cannot fully inspect original WebP images in verify-only mode...* : exportez l'image en
  PNG, et joignez-la à nouveau.

### Une image a été retenue

Le modèle a reçu *[image withheld by Latet: ...]* à la place d'une image, avec la raison :
- *the text recognition models were still loading* : les modèles de reconnaissance de texte étaient
  encore en cours de chargement, car le daemon venait de démarrer. Renvoyez-la.
- *it could not be read* : elle n'a pas pu être lue. Il s'agit d'une image animée, d'une image de
  plus de 20 Mo ou de 40 mégapixels, ou d'un fichier qui n'est pas une image valide.
- *its text could not be read (OcrTooManyTiles)* : l'image est si longue pour sa largeur, ou si
  large pour sa hauteur, qu'il faudrait la lire en plus de 16 parties, comme la capture d'une page de
  plus de 29 000 pixels de long environ. Capturez la page en plusieurs fois, ou recadrez-la sur ce
  dont l'agent a besoin.
- *its text could not be read (OcrTooWide)* : une ligne de texte y est trop longue pour sa hauteur
  pour être lue, comme une seule ligne qui s'étend sur plusieurs écrans. Recadrez l'image sur ce dont
  l'agent a besoin.
- *its text could not be read (OcrTooLong)* : sa lecture a pris plus de temps que le temps permis
  pour une lecture. Renvoyez-la, ou envoyez une image plus petite.
- *you withheld it in the Live Reviewer* : vous l'avez retenue dans le Relecteur en direct, en
  cochant *Ne pas envoyer cette image*.
- *the local reviewer saw a value in it ...* : le [relecteur local](../concepts/llm-review/#images),
  à qui l'image a été montrée, y a vu une valeur que Latet n'a pas trouvée dans le texte lu et n'a
  donc pas pu recouvrir. Masquez-la à la main dans le Relecteur en direct, ou recadrez l'image pour
  l'en retirer.

### Puis-je exécuter Latet dans un bac à sable avec mon agent ?

Oui. Latet n'est pas lui-même un bac à sable, et il fonctionne à l'intérieur d'un bac à sable :
installez-le là où tourne l'agent, pour que l'agent le joigne à `127.0.0.1`.

### Mon entreprise peut-elle utiliser Latet gratuitement ?

Oui, quelle que soit sa taille, pour son propre travail, sur autant de machines et de serveurs
qu'elle veut. L'usage personnel et l'usage non commercial sont gratuits aussi. Pour l'édition
Community, une licence commerciale n'est nécessaire que pour vendre Latet, l'offrir à d'autres comme
service, l'intégrer dans un produit que vous vendez, ou pour un fork commercial : écrivez à
[info@latet.ai](mailto:info@latet.ai). L'édition Enterprise, les fichiers des dossiers `ee`, ajoute ce
dont une entreprise a besoin pour gérer Latet de façon centralisée : ses fonctionnalités demandent en
production une licence Latet Enterprise, un fichier de licence que Latet vérifie sur votre serveur
Latet sans contacter le concédant de la licence, et les utiliser pour développer et tester est gratuit.
Pour les essayer d'abord, demandez une licence d'essai de 32 jours à la même adresse. L'édition
Community ne vérifie jamais de licence : il n'y a pas de clé. Voir [Éditions et licence](../enterprise/)
et [LICENSING.md](https://github.com/Latet-AI/latet/blob/main/LICENSING.md) pour les détails et des exemples.

### D'où vient le nom ?

*Latet* signifie "il se cache" en latin, comme dans *latet anguis in herba* : "un serpent se cache
dans l'herbe". Latet cache vos secrets à la vue de tous : le modèle voit une valeur en tout point
semblable à la vraie.
