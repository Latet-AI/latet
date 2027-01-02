---
title: Journal des modifications
description: Les modifications notables de Latet, les plus récentes d'abord.
---

Latet suit le [versionnage sémantique](https://semver.org). Les modifications qui ne sont pas encore
dans une version sont listées sous **Non publié** ; chaque version liste ses modifications, les plus
récentes d'abord.

Cette page reprend les modifications non publiées et les versions à partir de la 0.10.2. Les versions
précédentes, de la 0.10.0 en arrière, sont dans le
[journal des modifications en anglais](../../changelog/#0100-2026-10-27).

## Non publié

Ce qui vient ensuite est dans la [feuille de route](../roadmap/) : un refus clair de la part du mode
auto, les outils MCP masqués avant que Claude Code ne les lise, un programme d'installation signé
pour Windows, vos propres modèles de noms, d'autres agents, et la documentation dans d'autres
langues.

## 0.20.0 (2027-01-02)

Latet 0.20.0 apporte ce qu'une relecture complète de son code a trouvé. Le texte ne part plus en
clair quand le détecteur de données personnelles échoue ou qu'une ligne porte un commentaire
`gitleaks:allow` ; Latet ne crée jamais de nouvelle clé racine par-dessus un coffre-fort qu'il ne
peut pas ouvrir, et dit quoi faire ; les fichiers de réglages sont écrits en entier ou pas du tout,
et une annulation ou une restauration interrompue remet vos fichiers comme ils étaient ; les
commandes lancées avec `sudo` ne laissent plus de fichiers de root dans votre dossier personnel ; et
un serveur Latet libère la place de chaque agent terminé. Quand Latet ne démarre pas, il dit
maintenant pourquoi.

- **Un échec du détecteur de données personnelles arrête la requête.** Une erreur dans l'une de ses
  recherches laissait passer le texte comme s'il ne contenait aucune donnée personnelle : chaque
  adresse e-mail, numéro de téléphone, IBAN et numéro de carte qu'il contenait partait en clair, et
  la vérification finale les laissait passer. Latet arrête désormais la requête, comme il le faisait
  déjà quand un autre détecteur échouait.
- **Un commentaire `gitleaks:allow` ne laisse plus partir en clair les clés de sa ligne.** Ce
  commentaire demande à l'analyse d'un dépôt d'ignorer une clé versionnée exprès, et Latet en tenait
  compte lui aussi : un tel commentaire dans un fichier lu par un agent, ou dans la sortie d'une
  commande, suffisait pour envoyer en clair au fournisseur une clé GitHub, AWS ou Stripe de la même
  ligne. Latet masque désormais ces clés comme toutes les autres.
- **Le mode données strict masque ligne par ligne un texte de plus de 2 000 000 de caractères.** La
  sortie d'un outil ou une valeur JSON aussi longue n'est pas lue pour ses structures, et le mode
  données strict n'y masquait rien : un gros export partait avec chaque nom, adresse et salaire en
  clair. Chacune de ses lignes est désormais masquée en entier, comme l'était déjà un fichier qu'une
  règle nomme ([données de production](../concepts/production-data/#les-structures-que-latet-lit)).
- **Un texte vérifié ou masqué pendant que vos réglages changent est vérifié et masqué de nouveau
  sous les nouveaux.** Quand une modification de vos réglages (un terme ou une règle de champ que
  vous ajoutez, par exemple) prenait effet pendant la vérification d'une requête, ce que cette
  vérification avait trouvé propre sous les anciennes règles était retenu comme propre sous les
  nouvelles, et le même texte n'était plus vérifié : dans Claude Code, où c'est la vérification
  finale qui lit chaque requête avant son envoi, une valeur que les nouvelles règles arrêtent
  pouvait partir en clair. Un texte masqué à ce moment-là sous les anciennes règles pouvait aussi
  être réutilisé sous les nouvelles, avec ce qu'elles masquent laissé en clair. Ce qu'une
  vérification ou un masquage trouve est désormais conservé sous les règles avec lesquelles il a été
  fait. Une requête préparée de nouveau pour cette raison n'est plus refusée pour ce qu'elle renvoie
  des éléments du fournisseur (les signatures du raisonnement ou le raisonnement chiffré, par
  exemple) : sa première préparation gardait sa place dans l'espace que Latet réserve au registre de
  ces éléments pendant que la seconde en prenait une aussi, et quand cet espace était presque plein,
  la requête était refusée et jamais envoyée.
- **OpenCode est laissé tel quel quand l'un de ses fournisseurs a déjà une adresse à lui.** Un
  `baseURL` pour Anthropic, OpenAI ou OpenRouter dans le `opencode.json` d'OpenCode, comme celui de
  la passerelle de votre entreprise, était écrasé par celui de Latet : les requêtes d'OpenCode
  passaient alors par Latet directement vers le fournisseur, en contournant la passerelle, avec la
  clé de la passerelle. Comme pour Codex avec une adresse devant laquelle Latet ne peut pas se
  placer, `latet agents apply opencode`, `latet global-install` et `latet upgrade` laissent
  désormais OpenCode tel quel et indiquent l'adresse, et OpenCode continue d'y envoyer ses requêtes,
  sans passer par Latet. Pour le faire passer par Latet, supprimez ce `baseURL`. Quand le fichier
  d'OpenCode contient une erreur qui empêche Latet de le lire, laissée par une modification à la
  main par exemple, OpenCode est aussi laissé tel quel, et les mêmes commandes indiquent de corriger
  le fichier. Latet lit aussi le fichier d'OpenCode exactement comme OpenCode le lit : une virgule
  suivie de `]` ou de `}` dans une valeur texte (`"a, ]b"`) était retirée, et c'est cette lecture
  qui décide si l'on peut confier au fichier la clé de lancement de `latet opencode`. Défaire Latet
  dans OpenCode ne retire plus un `baseURL` que vous avez défini après l'application. Si une version
  antérieure a écrasé votre adresse, `latet agents revert opencode` la remet si vous n'avez pas
  modifié le fichier d'OpenCode depuis ; sinon, remettez-la à la main
  ([OpenCode](../agents/opencode/)).
- **Une image de l'historique s'ouvre sans que rien ne s'y exécute.** Avec `history: full`, une
  image envoyée par un agent et enregistrée comme SVG s'ouvrait comme une page du tableau de bord
  lui-même : un script qu'elle contenait pouvait appeler l'API du tableau de bord avec votre
  session. Ces images sont désormais servies avec le type qu'ont réellement leurs octets (PNG, JPEG,
  WebP ou GIF), jamais avec celui que déclarait leur requête, sous une politique qui n'y laisse rien
  s'exécuter, comme l'était déjà une image en attente dans le Relecteur en direct ; tout le reste
  est proposé comme fichier à enregistrer.
- **Une requête au tableau de bord que Latet ne peut pas lire est refusée, jamais lue comme vide.**
  Une requête dont le corps n'était pas un objet JSON, était tronqué ou dépassait 8 Mo était lue
  comme vide : approuver tous les textes en attente d'un projet, avec un corps tronqué, approuvait
  chaque texte en attente dans le Relecteur en direct, de tous les projets, comme le fait exprès une
  requête vide. Une telle requête est désormais refusée, et rien ne change.
- **Une valeur que Latet trouve n'est jamais écrite dans une ligne de journal ni dans une trace
  d'appels.** Une ligne de journal, le message d'une erreur ou une trace d'appels qui citait l'une
  des valeurs trouvées ou masquées par Latet pouvait montrer la valeur elle-même. Ils en montrent
  désormais le type et la valeur factice, jamais la valeur.
- **Une requête plus grande que ce que lit Latet est refusée pour sa taille, même quand c'est le
  masquage qui l'agrandit.** Sur un WebSocket, comme celui de Codex avec la connexion ChatGPT, un
  tour plus grand que ce que lit Latet (32 Mio par défaut, le `max_request_mb` d'un serveur) était
  refusé comme une trame de texte qui n'est pas du JSON, et un tour que ses valeurs factices
  agrandissaient fermait la connexion. Sur HTTP comme sur un WebSocket, une requête agrandie par les
  masques du relecteur local ou par les vôtres dans le Relecteur en direct finissait en erreur du
  serveur, ou fermait le WebSocket. Chacune est désormais refusée avec la taille qu'elle ne peut pas
  dépasser, sans rien envoyer, comme l'était déjà une requête arrivée trop grande sur HTTP.
- **Un double clic dans Approbations de l'entreprise ne décide plus l'élément suivant sans qu'il
  soit lu, avec Latet Enterprise.** Quand une modification des réglages ou un texte du Relecteur en
  direct quittait la liste une fois décidé, le suivant remontait sous le pointeur, et le second clic
  d'un double clic l'approuvait sans qu'il soit lu ; de même quand une modification qui quittait la
  liste au-dessus d'un texte ouvert amenait son bouton *Approuver* sous le pointeur. Une décision
  dans **Approbations de l'entreprise**, sur une modification, un texte ou une carte de *Nouveau
  dans les requêtes*, ne compte désormais qu'une fois que toute la liste, et le texte ouvert, se
  sont affichés tels quels pendant 400 ms, comme déjà dans **Approbations**.
- **Les réglages de Latet et ceux de vos agents sont écrits en entier ou pas du tout.** Une coupure
  de courant ou un écran bleu juste après que Latet avait écrit `config.yaml` ou
  `config.reviewed.json` pouvait laisser le fichier vide ou rempli de zéros : chacun est désormais
  sur le disque avant de prendre son nom. Le `config.toml` de Codex, le `opencode.json` d'OpenCode
  et le `settings.json` de Claude Code étaient réécrits sur place quand Latet était appliqué, défait
  ou déconnecté (`latet disconnect`), et un disque plein ou un plantage pouvait en laisser un à
  moitié écrit, que ni l'agent ni l'annulation suivante ne pouvaient lire. Ils sont désormais écrits
  en entier eux aussi, chacun avec ses permissions, et un lien vers l'un d'eux, comme en créent les
  gestionnaires de dotfiles, reste un lien. La clé racine dans `root.key`, la clé du relecteur local
  et le jeton du bridge du plugin de Claude Code sont désormais écrits en entier eux aussi, et
  lisibles par vous seul avant que la clé y soit : un plantage entre la création du fichier et son
  écriture laissait un jeton du bridge vide, qui coupait pour de bon le bridge du plugin, et la clé
  restait dans un fichier aux permissions de tout nouveau fichier jusqu'à ce que Latet le rende
  privé un instant plus tard, ou pour de bon là où le système de fichiers le refuse. Un jeton du
  bridge vide est désormais recréé.
- **Les Latet qui démarrent pour la première fois au même moment utilisent les mêmes clés.** Le
  daemon à l'ouverture de session, le wrapper d'un agent et un plugin peuvent démarrer ensemble, et
  chacun créait son propre jeton du bridge et sa propre clé racine (dans `root.key` ou dans le
  trousseau du système). Le daemon pouvait alors refuser `latet stop` et le plugin de Claude Code
  jusqu'à ce que vous le redémarriez, ou sceller le coffre-fort avec une clé qu'il ne retrouvait
  plus au démarrage suivant. Désormais, tous utilisent ceux du premier, même sur un disque réseau
  qui n'accepte pas de verrous. `latet server init` fait de même avec le fichier de la clé
  principale.
- **Une application interrompue peut être défaite.** `latet agents apply` n'enregistrait comment
  défaire un fichier qu'après l'avoir écrit : arrêté par un fichier qu'il ne pouvait pas écrire ou
  par un disque plein, il ne laissait aucun enregistrement, et l'adresse de Latet pouvait rester
  pour de bon dans les réglages d'un agent (le `config.toml` de Codex, par exemple), lue par
  l'application suivante comme la vôtre. L'annulation de chaque fichier est désormais enregistrée
  avant que le fichier soit écrit, et celle de Claude Code avant que son plugin soit installé ;
  `latet agents apply` indique alors le fichier qu'il n'a pas pu écrire, dans une phrase plutôt que
  par une trace d'appels, et que `latet agents revert` défait ce qu'il a modifié.
- **La remise en état d'un agent dit ce qu'elle n'a pas pu remettre en état, et continue avec le
  reste.** `latet agents revert` et `latet global-uninstall` s'arrêtaient au premier fichier de
  réglages qu'elles ne pouvaient pas lire, et disaient `not applied` d'un agent dont les réglages
  menaient encore à Latet sans que Latet en ait gardé la trace. Elles remettent désormais en état
  tous les autres agents, nomment le fichier, disent comment finir et se terminent avec 1, et `latet
  disconnect` donne aussi la raison. Et un agent qu'une mise à jour ne parvient pas à appliquer de
  nouveau continue de passer par Latet : certains allaient ensuite directement chez leur
  fournisseur.
- **`latet upgrade` attend que le daemon se termine avant d'installer.** Il continuait dès que le
  port du daemon était fermé, alors que le daemon fermait encore son coffre-fort et son historique :
  sous Windows, remplacer les fichiers d'un Latet encore en marche pouvait laisser l'installation à
  moitié supprimée. Il attend désormais que le processus du daemon se termine, comme le faisait déjà
  `latet restore`, et ne copie qu'ensuite votre coffre-fort, votre historique et vos réglages ; s'il
  ne se termine pas, il ne copie rien, n'installe rien et indique de réessayer. Une mise à jour qui
  s'interrompt après avoir arrêté le daemon, avec Ctrl+C ou à cause d'une erreur pendant la copie,
  relance le daemon, et le dit quand il ne redémarre pas : le daemon pouvait rester arrêté sans que
  rien ne le dise, et les requêtes des agents échouaient jusqu'à `latet start`.
- **Un Latet occupé n'est plus pris pour un autre programme, ni pour un Latet arrêté.** Quand Latet ne
  répondait pas pendant quelques secondes, `latet global-install` déplaçait vos agents sur un second
  port, où un second Latet démarrait sur les mêmes données, et `latet upgrade` et `latet restore`
  remplaçaient des fichiers qu'il avait ouverts. Chacune dit désormais ce qui l'en empêche et ne
  change rien ; et deux Latet démarrés en même temps ne perdent plus la trace de celui qui tourne.
- **Latet ne crée plus de nouvelle clé racine par-dessus un coffre-fort qu'il ne peut pas ouvrir.**
  Quand le trousseau du système ne répondait pas au démarrage (un trousseau verrouillé, ou une
  session qui n'en a pas), ou avait perdu la clé (parce qu'il avait été réinitialisé, par exemple),
  Latet créait une nouvelle clé racine par-dessus le coffre-fort existant, ce qui laissait le
  coffre-fort et l'historique partagés entre deux clés ; et une clé racine gardée endommagée (dans
  `LATET_ROOT_KEY`, dans le fichier que nomme `LATET_ROOT_KEY_FILE`, dans le trousseau ou dans
  `root.key`) était utilisée telle quelle, ou arrêtait le démarrage sans dire où elle était gardée,
  et un `root.key` vide donnait une clé vide. Le daemon ne démarre désormais pas, et dit où la clé
  est gardée et qu'elle ne contient pas 32 octets en base64, ou que le trousseau n'a pas répondu ou
  ne montre aucune clé, et ce qu'il faut faire alors.
- **Ce que `latet restore` restaure avec `LATET_KEYRING=off` s'ouvre une fois le trousseau de nouveau
  utilisé.** C'est ce que la commande dit de définir là où elle ne peut pas atteindre le trousseau du
  système (par SSH, par exemple). S'il restait dans le trousseau une clé racine plus ancienne, le
  Latet suivant qui l'atteignait lisait celle-là, et les valeurs restaurées ne s'ouvraient pas. C'est
  désormais la clé restaurée dans `root.key` qui est lue.
- **Un dossier de données a une seule clé racine, quelle que soit la façon de démarrer Latet.** Quand
  un démarrage atteignait le trousseau du système et un autre non (votre bureau et une session SSH,
  `LATET_KEYRING=off` dans un seul shell, ou un trousseau qui ne garde rien, défini pour un autre
  programme dans `PYTHON_KEYRING_BACKEND`), chacun pouvait créer sa propre clé racine, et ce qui était
  scellé avec l'une ne s'ouvrait pas avec l'autre. Le premier démarrage note désormais dans le dossier
  de données où la clé est gardée, dans `root.key.first`. Un Latet qui ne peut pas l'y lire n'en crée
  plus une autre : il ne démarre pas, et dit quoi faire. `latet backup --vault` n'enregistre alors
  rien, là où il enregistrait le coffre-fort avec une clé qui ne l'ouvrait pas.
- **`latet restore --abort` remet les fichiers de cette machine comme ils étaient.** Sur une machine
  sans `config.yaml`, comme après une nouvelle installation, les réglages de la sauvegarde restaient
  en vigueur après l'annulation, et rien ne le disait : s'ils contenaient le profil `secrets`, des
  données personnelles parvenaient au fournisseur. De plus, quand une restauration était interrompue
  pendant qu'elle mettait de côté le coffre-fort de cette machine, ou que son annulation l'était,
  l'annulation pouvait supprimer `latet.db-wal`, le fichier où SQLite garde ce qu'il vient d'écrire,
  et avec lui les dernières valeurs trouvées. Les réglages, le coffre-fort, l'historique et
  `root.key` reviennent désormais tels qu'ils étaient.
- **Une valeur que vous oubliez ne revient plus d'une copie en cours d'utilisation.** Quand
  *Oublier* rencontrait une copie faite par `latet upgrade` qu'un autre programme tenait, et ne
  pouvait pas noter à côté des copies ce qu'il fallait lui faire plus tard (un disque plein, par
  exemple), la copie gardait la valeur, et la restaurer avec `latet upgrade --to` ramenait la
  valeur ; le journal pouvait même dire que ce serait fait la fois suivante. Une telle copie est
  désormais supprimée, ou mise de côté et plus jamais proposée là où elle ne peut pas être
  supprimée, et le journal dit pourquoi ([Sécurité et modèle de
  menace](../security/#comment-latet-se-protège-lui-même)).
- **Une erreur inattendue du relecteur local compte comme un serveur qui ne répond pas.** Une erreur
  qu'aucune relecture ne prévoit (un serveur dont la liste des modèles n'est pas un objet JSON, ou
  un défaut de Latet) terminait la requête par une erreur du serveur ; en arrière-plan
  (`background`), elle laissait le texte sans réponse et le relecteur s'arrêtait jusqu'au texte
  suivant, et un serveur local dont le nombre de slots n'est pas un nombre arrêtait le relecteur en
  arrière-plan dès son premier texte, tous les suivants restant sans relecture. Une telle relecture
  échoue désormais comme celle dont le serveur ne répond pas : la requête suit `on_failure`, le
  relecteur en arrière-plan passe au texte suivant, et un nombre de slots qu'il ne peut pas lire
  compte pour un.
- **`latet stop` n'arrête jamais un autre programme que le daemon de Latet.** Quand ce qui répondait
  sur le port de Latet refusait le jeton de ce dossier de données (le Latet d'un autre dossier, ou
  un autre programme) alors que `daemon.pid` contenait encore le numéro d'un ancien processus,
  `latet stop` arrêtait de force le programme qui portait désormais ce numéro ; et un arrêt manqué
  supprimait `daemon.pid`, dont le suivant avait besoin. Il n'arrête désormais le processus du
  daemon qu'une fois que ce daemon a accepté de s'arrêter et n'est pas sorti à temps, garde
  `daemon.pid` tant que quelque chose répond sur le port, et, comme `latet connect`, dit que ce qui
  y répond a refusé le jeton de ce dossier et que rien n'a été arrêté, au lieu de dire que Latet
  tourne encore et de proposer `latet stop`. Un autre programme sur le port de Latet n'est plus pris
  pour Latet.
- **Le Latet d'un autre compte n'est plus pris pour le vôtre.** Sur une machine à plusieurs comptes,
  `latet start` et `latet status` disaient que Latet tournait même quand le Latet du port était celui
  d'une autre personne, et `latet reload`, `latet stop` et d'autres commandes lui donnaient votre
  jeton. Elles disent désormais que le port est `in use by another account's Latet` et ne donnent
  votre jeton au programme d'aucun autre compte, `latet global-install` déplace le vôtre sur un port
  libre, et `latet stop` ne dit `Latet stopped.` que si un Latet s'est arrêté
  ([Dépannage](../troubleshooting/#le-port-5283-est-déjà-utilisé)).
- **Avec le relecteur local activé, *Oublier* ne bloque plus les réponses de tous les agents.** Le
  relecteur local lisait et écrivait les réponses qu'il retient, gardées dans le coffre-fort, dans
  la boucle principale du daemon : tant qu'*Oublier* tenait le coffre-fort, parfois pendant des
  secondes, chaque réponse que le daemon transmettait attendait. Il le fait désormais dans un thread
  à part ; sur un serveur, ses écritures dans PostgreSQL ne bloquent plus les requêtes de tout le
  monde sur l'instance.
- **Un agent dont le fichier de réglages contient une erreur est affiché comme tel.** Quand le
  fichier de réglages de Claude Code ou d'OpenCode contenait une erreur (une virgule finale, ou un
  `env` ou un fournisseur qui n'est pas un objet), `latet agents status` s'arrêtait sur une trace
  d'appels, **Agents protégés** ne pouvait pas afficher les agents, et `latet doctor` mettait chaque
  agent en échec. Un tel agent est désormais *Réglages illisibles* dans le tableau de bord, qui
  indique de corriger le fichier et ne propose plus `latet agents apply`, qui ne pourrait pas le
  lire non plus ; `latet agents status` l'affiche comme illisible, et `latet doctor` indique de
  corriger son fichier de réglages.
- **Une erreur dans un fichier de réglages est signalée en une phrase, sans citer le fichier.**
  Quand `config.yaml`, un fichier de règles ou une valeur donnée à `latet config set`, `latet config
  add` ou `latet server config` n'était pas du YAML valide, certaines commandes finissaient par un
  traceback, par le seul nom d'une erreur ou par les mots du lecteur YAML, qui citent la ligne et
  peuvent montrer un secret qu'elle contient. Chaque commande dit désormais ce qui ne va pas et à
  quelle ligne, et rien de ce qui y est écrit.
- **Un WebSocket qui échoue avant que son fournisseur réponde figure dans le journal du daemon.** Il
  était fermé comme si le fournisseur était injoignable, sans ligne qui dise pourquoi, si bien qu'un
  défaut de Latet passait pour une panne du fournisseur. Le journal nomme désormais l'erreur par son
  type, comme pour une requête HTTP.
- **Sur un serveur, une personne ne peut plus occuper toutes les entrées de lancement.** Chaque
  agent qu'une personne avait lancé par Latet (`latet claude`, par exemple) gardait son entrée après
  sa fin quand sa sortie n'était pas confirmée, et une seule personne pouvait remplir les 4 096
  entrées du serveur : les lancements de tous les autres étaient alors refusés. Chaque personne en
  garde désormais 256 au plus.
- **Sur un serveur, un tableau de bord ouvert ne bloque plus les requêtes de tout le monde.** Le
  nombre de tableaux de bord ouverts, que lit le Relecteur en direct, et les modifications de
  réglages en attente étaient lus dans Valkey ou PostgreSQL dans la boucle qui sert les requêtes de
  chaque personne, qui attendaient chaque aller-retour ; ils sont désormais lus dans un thread à
  part.
- **Le journal d'un serveur dit quand sa base de données ou Valkey échouent lors d'un lancement.**
  Une erreur de la base de données ou de Valkey dans le travail d'un lancement, ou avec ce qu'une
  requête garde dans Valkey, que Latet ne prévoyait pas était traitée comme indisponible ou absente,
  sans rien dans le journal qu'un opérateur puisse suivre. Le journal la nomme désormais par le type
  de l'erreur, au plus une fois par minute pour chacune. Une ligne sur les écritures des textes du
  modèle que Valkey n'a pas acceptées à temps compte désormais chacune des écritures abandonnées
  ensemble, là où elle les comptait comme une seule et signalait les autres une minute plus tard ou
  jamais.
- **Le journal d'un serveur dit ce qui a suivi quand une étape de son travail n'a pas abouti.**
  Quand PostgreSQL ou Valkey ne répondait pas, la ligne finissait toujours par « the request was
  refused » (la requête a été refusée), même là où aucune ne l'était : un ordinateur qui rendait son
  jeton, par exemple, recevait sa réponse, et la fin des sessions de la personne était tentée de
  nouveau, tout de suite puis toutes les dix secondes. Désormais, la ligne ne parle d'une requête
  refusée que là où il y en a eu une.
- **Une valeur factice tirée à nouveau au démarrage de Latet suit les règles d'une nouvelle.** Pour
  une valeur gardée telle qu'elle est écrite avec des échappements (`Mario%20Rossi`, `Niccol&#242;`)
  et dont la valeur factice la contenait, celle tirée à sa place venait des échappements tels qu'ils
  sont écrits, et non de ce qu'ils représentent : elle n'était pas écrite avec les échappements de
  la valeur, pouvait encore contenir la valeur telle qu'elle se lit, et le domaine d'une adresse
  pouvait recevoir une valeur factice autre que celle qu'il a ailleurs. Elle est désormais tirée et
  vérifiée comme celle d'une nouvelle valeur.
- **Une requête n'annule plus un *Oublier* fait entre-temps, ni l'inverse.** Quand *Oublier* et une
  requête de la même conversation modifiaient en même temps les valeurs dont Latet retient que vous
  les avez écrites en clair dans cette conversation, et qu'il laisse en clair à partir de là, sur un
  ordinateur ou sur un serveur, une modification pouvait effacer l'autre : une valeur oubliée
  pouvait rester dans la liste, ou les valeurs ajoutées par la requête pouvaient être perdues. Les
  deux modifications tiennent désormais.
- **Le démarrage à l'ouverture de session fonctionne depuis un dossier dont le chemin contient un
  espace, `&`, `<`, `%` ou `$`.** Sous macOS et Linux, un Latet installé sous un tel chemin (un
  dossier personnel avec un espace dans son nom, par exemple) recevait une entrée de démarrage
  automatique que le système ne pouvait pas lire, ou qui lançait un chemin coupé en morceaux, alors
  que `latet service install` disait l'avoir installée : le daemon ne démarrait pas à l'ouverture de
  session. Relancez `latet service install`.
- **Sous macOS, `latet service install` indique quand launchd n'a pas chargé l'entrée de démarrage
  automatique de Latet.** `latet service install` et `latet global-install` transmettaient l'entrée
  à launchd, qui lance les programmes à l'ouverture de session sous macOS, sans tenir compte de sa
  réponse : `latet service install` disait l'avoir installée même quand launchd l'avait refusée. Les
  deux commandes demandent désormais à launchd s'il a chargé l'entrée. Si ce n'est pas le cas et que
  vous avez une session de bureau ouverte, `latet service install` se termine avec le code de sortie
  1 et la raison donnée par launchd, et `latet global-install` donne cette raison et continue avec
  le reste. Si vous n'avez aucune session de bureau ouverte, par exemple via SSH, les deux indiquent
  que Latet démarrera à votre prochaine ouverture de session. En tant que root (avec `sudo`), les
  deux s'arrêtent avant d'écrire quoi que ce soit, comme l'explique le point suivant.
- **Les commandes de Latet ne s'exécutent plus avec `sudo` dans votre dossier personnel.** Sous
  macOS, et sous Linux avec `sudo -E`, `sudo` conserve votre dossier personnel : ce que
  `latet config set`, `latet service install` ou une autre commande y écrivait appartenait à root,
  et votre propre Latet ne pouvait plus le modifier, ou ne démarrait plus du tout. Chaque commande
  s'arrête désormais avant de faire quoi que ce soit, se termine avec le code de sortie 2 et vous
  demande de l'exécuter sous votre propre compte, sans `sudo` ; `latet claude` et les autres
  wrappers ne lancent aucun agent. Seuls `latet server`, `latet stop`, `latet env`, `latet version`
  et, pour un Latet que root a installé pour tout l'ordinateur, `latet upgrade` s'exécutent encore.
  `latet server` demande `sudo -H` lorsqu'il aurait besoin de la connexion ou d'un certificat
  conservés dans votre dossier personnel, et `latet upgrade` prévient d'abord qu'il ne fait aucune
  copie de votre coffre-fort, puis arrête votre daemon. Là où un `sudo` précédent a laissé un fichier ou
  un dossier appartenant à root, la commande sans `sudo` qui le rencontre l'indique, avec la
  commande `sudo chown` qui vous le rend.
- **Un daemon lancé par un `sudo` précédent cède la place au vôtre.** Dès que son dossier vous
  appartient de nouveau, `latet start`, `latet claude` et les autres wrappers, ainsi que
  `latet dashboard` arrêtent le daemon de root, démarrent le vôtre à sa place et vous le disent.
  Entre les deux, les requêtes de vos agents échouent à l'adresse de Latet et ne vont nulle part
  ailleurs. Si le vôtre ne pouvait pas démarrer, celui de root continue de protéger vos agents, et
  la commande indique quoi faire. Si celui de root tourne encore à côté du vôtre, par exemple parce
  que vous avez changé le port entre-temps, ou s'il occupe le port sans répondre, la commande donne
  le `sudo kill` qui l'arrête ; si Latet ne peut pas savoir si c'est celui de root qui occupe le
  port, elle donne la commande qui vous le montre. `latet status` signale quand le daemon appartient
  à root.
- **Un `latet env` qui échoue ne laisse plus les agents d'un shell sans Latet.** Quand il ne pouvait
  pas lire `config.yaml`, ou la connexion de cet ordinateur à un serveur, il n'affichait aucune
  variable, et les agents lancés depuis un shell dont le profil l'exécute allaient directement chez
  leur fournisseur. Il échoue toujours et dit pourquoi, mais affiche désormais les adresses de cet
  ordinateur : ces agents atteignent alors Latet, ou personne.
- **`latet global-uninstall` nomme un agent qui passe encore par Latet.** Quand Latet n'avait aucune
  trace d'avoir modifié les réglages d'un agent, parce que vous les aviez fusionnés à la main ou
  qu'ils avaient été écrits avec un autre dossier de données, il disait "not applied" et se
  terminait comme si tout était fait. Il nomme désormais le fichier qui mène encore à Latet, le
  laisse tel quel et se termine avec le code de sortie 1.
- **Un enregistrement de l'historique pour lequel le disque n'a plus de place indique que le disque
  est plein.** Avec un disque plein, écrire un échange dans l'historique échouait avec l'erreur "no
  transaction is active", qui cachait la cause.
- **Une requête figure dans l'historique même quand Latet ne parvient pas à se préparer à lire sa
  réponse.** Quand une erreur imprévue arrêtait Latet alors qu'il se préparait à lire une réponse
  (pour remettre vos valeurs à la place de leurs valeurs factices, par exemple), la requête avait
  atteint le fournisseur mais manquait dans l'historique, et la réponse du fournisseur restait
  ouverte jusqu'à ce que Latet libère à nouveau sa mémoire. La réponse est désormais fermée
  aussitôt, et la requête figure dans l'historique avec le statut du fournisseur, l'indicateur
  *Erreur* et aucune réponse, puisqu'aucune n'est parvenue à votre agent.
- **`NaN`, `Infinity` et `-Infinity` dans une requête à l'API de Latet sont refusés.** Ce n'est pas
  du JSON, mais l'API du tableau de bord, les appels des plugins des agents, l'API pour les
  applications, le tutoriel et l'administration d'un serveur les lisaient comme des nombres, et une
  limite comparée à l'un d'eux ne limite rien. Chacun de ces appels répond désormais 400, y compris
  pour un nombre trop grand pour être représenté, comme `1e999`, ce que les appels de Latet
  Enterprise faisaient déjà. Ce qu'un agent envoie à son modèle est lu comme avant.
- **Un avis sur un terme impossible à masquer ne répète jamais ce terme.** Quand le `latet.yaml`
  d'un projet ou ses réglages contenaient un terme sans lettre ni chiffre, l'avis sur la page du
  projet le citait, et un terme est une valeur à vous. Il dit désormais de quelle entrée il s'agit
  (« entry 2 left out »), comme le faisaient déjà les avis sur les termes trop longs et sur les
  motifs. Une importation le dit avec les mêmes mots. Une erreur dans le YAML d'un `latet.yaml` ou
  d'un fichier importé est désormais signalée par sa ligne et sa colonne, jamais par son texte : un
  terme écrit sans guillemets qui commence par `!` était cité en entier.
- **Quand une erreur interne empêche d'ouvrir une clé de lancement, le terminal le dit.** L'agent
  démarrait sans la clé, et le terminal disait que Latet n'avait pas répondu à temps, ce qui n'était
  pas la cause. Une ligne donne désormais le type de l'erreur, jamais son texte, qui pourrait
  contenir un dossier ou un jeton, et la phrase qui suit n'avance plus une cause qu'elle ne connaît
  pas. Une étape du tutoriel qui n'a pas pu s'exécuter affiche elle aussi le type de l'erreur, à la
  place de son texte.
- **Ce que vous cherchez dans le Coffre-fort reste hors de l'adresse de la page.** Le tableau de
  bord écrivait la recherche, souvent une vraie valeur, dans l'adresse, et le navigateur la gardait
  dans son historique. L'adresse ne contient plus que le type, la classe et la page. Un lien
  enregistré auparavant qui contient une recherche ouvre le Coffre-fort sans elle et la retire de
  l'adresse, mais l'ouvrir l'inscrit une fois de plus dans l'historique de votre navigateur ; les
  entrées déjà présentes y restent jusqu'à ce que vous les supprimiez. Si vous rechargez la page, ou
  l'ouvrez dans un nouvel onglet, elle s'affiche sans la recherche.
- **Ce que vous cherchez dans le Coffre-fort n'est plus non plus dans les adresses que demande le
  tableau de bord.** La page envoyait la recherche à Latet dans l'adresse de sa requête. L'adresse
  d'une requête est ce qu'un proxy écrit dans son journal d'accès : le proxy d'une entreprise placé
  devant un serveur Latet pouvait donc garder les vraies valeurs recherchées. Le tableau de bord
  envoie maintenant la recherche dans le corps de la requête. Les entrées déjà présentes dans un tel
  journal y restent jusqu'à ce que vous les supprimiez ; rechargez un tableau de bord resté ouvert
  pendant la mise à jour.
- **Sur un serveur, un lancement resté à mi-chemin rend sa place.** Quand la réponse de Valkey se
  perdait pendant que Latet ouvrait ou renouvelait le lancement d'un agent, ou que l'instance
  s'arrêtait en cours de route, le lancement gardait sa place pour toujours : une des 64 de la
  personne et une des 1 024 du serveur. Seule l'instance qui avait commencé l'étape pouvait la
  libérer, et une instance arrêtée ne le faisait jamais. Désormais, n'importe quelle instance met
  fin à un tel lancement environ six minutes plus tard et libère sa place. Une réponse qui arrive
  ensuite ne change rien : un lancement terminé ne revient jamais.
- **Sur un serveur, un lancement terminé est oublié au bout d'un jour, comme sur une machine.** Quand
  la sortie d'un agent n'était jamais confirmée (son terminal avait été fermé, par exemple), son
  lancement laissait pour toujours une entrée sur le serveur, une des 4 096 qu'il peut contenir (256
  par personne, à partir de cette version). Désormais, n'importe quelle instance retire l'entrée un
  jour après la fin du lancement, ou dès que la sortie est confirmée. La prochaine fois, l'agent
  ouvre son propre lancement, avec une nouvelle clé ([clés de
  lancement](../concepts/projects/#les-clés-de-lancement)).
- **Sur un serveur, un agent qui se termine de lui-même ne laisse plus d'entrée.** La commande qui a
  lancé l'agent annonce sa fin alors que le serveur ferme encore son lancement, et le serveur
  refusait d'en prendre acte : chaque fin ordinaire y laissait donc une entrée pour toujours.
  Désormais, le serveur attend deux secondes au plus que le lancement se ferme, puis retire son
  entrée.
- **Sur un serveur, une clé de lancement que Latet ne connaît pas est refusée.** Une requête avec
  une clé de lancement que le serveur ne connaissait pas (d'un autre serveur, ou d'un lancement
  qu'il avait oublié) était jugée déclarée : si elle n'indiquait aucun dossier, elle partait sans
  les termes propres à son projet, même depuis un projet où Latet est désactivé. Un serveur garde
  ses lancements ouverts dans sa base de données : une clé qu'il ne connaît pas n'est donc celle
  d'aucun d'eux. Désormais, la requête est refusée, comme juste après la fin du lancement, et
  l'agent est averti qu'il faut le fermer et le relancer depuis un nouveau terminal. Une requête
  sans clé de lancement, et Latet sur votre propre machine, fonctionnent comme avant ([clés de
  lancement](../concepts/projects/#les-clés-de-lancement)).
- **Un agent qui ne peut pas être configuré n'arrête plus `latet global-install`.** La commande
  finissait par un traceback, les réglages déjà enregistrés, les autres agents non configurés et le
  daemon non démarré. Elle continue maintenant, termine ses autres étapes, liste à la fin chaque
  agent en échec avec la raison et la commande pour réessayer, et finit avec le code de sortie 1.
  Elle dit aussi que, tant qu'il n'est pas configuré, un tel agent peut aller chez son fournisseur
  sans Latet. Un `settings.json` de Claude Code qui n'est pas un JSON valide est nommé, et rien ne
  change pour cet agent. `latet agents apply` continue de la même façon.
- **`latet global-install` ne déplace plus le port à cause d'un daemon de root.** Quand un Latet
  démarré par un `sudo` précédent tenait le port et ne répondait pas pendant un moment, il était pris
  pour un autre programme, et vos agents passaient sur un autre port. La commande s'arrête maintenant
  sans rien changer, et nomme la commande qui met fin à ce daemon.
- **Ce qui répond sur le port de Latet à sa place ne fait plus échouer une commande.** Quand un autre
  programme y écoutait et envoyait quelque chose que Latet n'envoie pas, quelques commandes
  finissaient par un traceback, ou lisaient sa réponse aussi longtemps qu'elle durait. Chaque réponse
  est maintenant lue jusqu'à une limite, et une réponse qui n'est pas de Latet compte comme aucune
  réponse.
- **Quand Latet refuse de démarrer, il dit pourquoi.** `latet start`, `latet claude` et les autres
  commandes qui le démarrent disaient seulement qu'il s'était arrêté pendant le démarrage, et `latet
  doctor` disait de lancer `latet start`. Elles donnent maintenant la raison indiquée par Latet
  lui-même, par exemple une clé racine illisible, avec ce qu'il faut faire, et `latet doctor` dit
  quand c'est arrivé.
- **`latet doctor` décrit ce que Latet fait maintenant.** Ce qu'il listait sous « Stops in 0.11 » a
  ses propres titres : les projets où Latet est désactivé, les appels que Latet ne prend pas en
  charge, les agents qui ne portent pas de clé de lancement. Il compte maintenant, par destination,
  les requêtes de votre historique refusées pour un appel que Latet ne prend pas en charge : il
  cherchait des chemins que l'historique ne garde pas, et n'en trouvait donc aucun. Une image que
  personne ne lit est signalée une seule fois, sous *Text in images*. Le daemon ne cherche plus cela
  à son premier démarrage.
- **Un service qui exécute encore `latet serve --passthrough` démarre à nouveau.** Depuis la 0.11, il
  s'arrêtait aussitôt avec un message. Il démarre maintenant comme sans l'option, chaque requête
  masquée, et dit que l'option ne fait rien : retirez-la.
- **Sous macOS, le dossier du jeton d'administration d'un serveur, et celui d'une clé écrite avec
  `--out`, est vérifié comme tout autre dossier privé.** Un dossier à vous doit être fermé aux autres
  utilisateurs (`chmod 700`), et aucune entrée de sa liste d'accès ne doit laisser entrer un autre
  compte. Un dossier de root que seul root peut modifier reste accepté.
- **Un *Oublier* l'emporte sur ce que le relecteur local est en train de lire.** Latet garde ce que
  le relecteur local a répondu, pour ne pas lire deux fois le même texte, et apprend ce qu'il trouve
  en arrière-plan. Une réponse arrivée au moment même où vous oubliiez une valeur qu'elle contenait
  pouvait ramener cette valeur dans le coffre-fort. La valeur en reste désormais exclue. Sur un
  serveur, une telle réponse peut encore être gardée si son texte est en cours de lecture ailleurs à
  ce moment-là, et les réponses chiffrées déjà gardées pour une personne ne sont pas examinées :
  chacune est supprimée une fois que son texte n'a pas été envoyé depuis 90 jours. Le moment de la
  dernière utilisation d'une réponse est écrit une fois par jour au plus, et non plus à chaque
  lecture.
- **Chaque requête que Latet refuse après l'avoir lue figure dans l'historique**, en HTTP comme sur
  un WebSocket. Certains refus n'y laissaient aucune trace : une requête vers une adresse à laquelle
  Latet n'envoie pas, une requête arrivée alors que les réglages ne pouvaient pas être lus, une
  requête d'une conversation qui ne pouvait pas être lue, et plusieurs refus sur un WebSocket.
  Chacune a désormais sa ligne, qui dit pourquoi elle a été refusée et ne contient rien de son
  texte. L'adresse pour laquelle une requête a été refusée n'y figure jamais. Une requête HTTP dont
  la conversation ne peut pas être lue est désormais refusée avec le motif de Latet et l'erreur 503,
  et non plus avec une simple erreur 500.
- **Un *Oublier* dit quand une copie du coffre-fort peut encore contenir la valeur.**
  `latet upgrade` garde des copies du coffre-fort, et un *Oublier* les nettoie aussi. Quand une copie
  était en cours d'utilisation, ou ne pouvait être ni nettoyée ni supprimée, seul le journal le
  disait. La page Coffre-fort affiche désormais un avis, et la
  [page sur la sécurité](../security/#comment-latet-se-protège-lui-même) dit ce que vous pouvez
  faire.
- **Tout approuver n'approuve que les requêtes que la question a comptées.** Dans le Relecteur en
  direct, une requête arrivée avant votre confirmation était approuvée avec les autres, même si la
  question était déjà ouverte. Les requêtes approuvées sont désormais celles qui attendent quand
  vous cliquez sur le bouton, autant que la question en annonce. Celle qui arrive ensuite reste en
  attente. Un programme qui appelle l'API du tableau de bord sans nommer les requêtes approuve
  toutes celles en attente, comme avant.

## 0.19.7 (2026-12-29)

Latet 0.19.7 corrige une réapplication qui défaisait Claude Code pour une adresse que Latet refuse,
une modification appliquée alors que Latet ne pouvait pas l'enregistrer comme approuvée, des points
de terminaison VPC d'autres services refusés comme Bedrock, un Codex dont la version ne peut pas
être lue pris pour un Codex récent, et le daemon et une instance de serveur lents à s'arrêter avec
des agents connectés. Les remarques sur les agents, la destination de leurs requêtes et les
vérifications dans Agents protégés sont maintenant dans la langue du tableau de bord.

- **Réappliquer Latet à Claude Code ne le défait plus pour une adresse que Latet refuse.** Si vous
  aviez changé à la main l'adresse dans le `settings.json` de Claude Code après que Latet y avait
  écrit la sienne, `latet agents apply claude` et `latet upgrade` vérifiaient l'adresse que Latet
  avait remplacée, et non la vôtre. Avec une adresse que Latet refuse (du `http` simple vers un
  serveur sur internet), ils désinstallaient le plugin, puis disaient que Claude Code était resté
  tel quel, alors que ses requêtes partaient directement vers cette adresse. Ils refusent désormais
  avant de défaire quoi que ce soit, et une adresse à vous que Latet accepte n'est plus refusée à
  cause de celle qu'il avait remplacée.
- **Une modification que Latet ne peut pas enregistrer comme approuvée ne s'applique plus.** Quand
  `config.reviewed.json` ne pouvait pas être écrit (bloqué par un autre programme, comme un
  antivirus ou OneDrive), Latet ne le disait que dans son journal, et évaluait la modification
  suivante par rapport à l'ancien enregistrement : défaire ce que vous veniez d'approuver
  s'appliquait sans demander, tout comme un `config.yaml` remis dans son état précédent pendant que
  Latet était arrêté. Latet écrit désormais d'abord l'enregistrement et réessaie pendant environ
  deux secondes ; si le fichier reste bloqué, rien ne s'applique, le tableau de bord et la commande
  disent pourquoi, et une modification que vous approuvez continue de vous attendre.
- **Seul un point de terminaison VPC d'un service d'Amazon Bedrock est refusé comme Bedrock.**
  Avec votre connexion AWS, un `ANTHROPIC_BEDROCK_BASE_URL` sur n'importe quel point de terminaison
  VPC (`….vpce.amazonaws.com`) était refusé comme Amazon Bedrock via un point de terminaison VPC, et
  Latet ne lançait pas Claude Code, y compris avec PrivateLink vers la passerelle de votre
  entreprise ou le point de terminaison d'une API privée d'API Gateway. Désormais, seuls les points
  de terminaison des services de Bedrock sont refusés (le runtime,
  `vpce-….bedrock-runtime.<region>.vpce.amazonaws.com`, et les autres comme
  `bedrock-agent-runtime`, zonaux et FIPS compris) ; un point de terminaison d'un autre service est
  une destination comme toute adresse d'entreprise ([points de terminaison
  d'entreprise](../agents/company-endpoints/#là-où-latet-ne-peut-pas-se-placer-devant)).
- **Un Codex dont la version ne peut pas être lue n'est plus pris pour un Codex récent.** Quand
  `codex --version` échouait ou ne répondait pas à temps, Latet traitait Codex comme une version
  0.115 ou ultérieure. Avec un Codex antérieur, `latet codex` ne lui donnait alors l'adresse que
  dans une option qu'un tel Codex ignore, si bien que ses requêtes contournaient Latet, et
  `latet agents apply codex` écrivait dans `config.toml` une adresse qu'il ne lit jamais. Désormais,
  `latet codex` lui passe aussi l'adresse dans `OPENAI_BASE_URL`, la seule que lit un Codex
  antérieur, et ne le lance pas s'il a un fournisseur à lui ; `latet agents apply codex` et
  `latet global-install` le laissent inchangé et, comme `latet doctor`, indiquent de vérifier que
  `codex --version` fonctionne ([Codex](../agents/codex/)).
- **Le daemon s'arrête aussitôt, même avec un agent ou un tableau de bord connecté.** Quand un
  agent lancé par Latet (comme `latet claude`) tournait, qu'un tableau de bord était ouvert ou que
  Claude Code attendait votre décision dans le Relecteur en direct, arrêter le daemon (avec
  `latet stop`, par exemple) attendait trois secondes ces connexions, qui restent ouvertes tant
  qu'elles durent, puis les coupait et écrivait deux erreurs dans son journal, dont une avec une
  trace d'appels ("Exception in ASGI application"). Elles se terminent désormais dès que le daemon
  n'accepte plus de nouvelle connexion, et l'attente de votre décision reçoit pour réponse qu'elle
  est toujours en suspens : le daemon s'arrête aussitôt sans écrire d'erreur, et les agents et les
  tableaux de bord se reconnectent au daemon qui démarre ensuite, comme avant. Une réponse d'un
  modèle encore en cours a trois secondes pour se terminer, comme avant, et celle qui dure plus
  longtemps est toujours coupée avec ces deux erreurs.
- **Une instance d'un serveur Latet s'arrête aussitôt, même avec des agents ou des tableaux de bord
  connectés.** Arrêter une instance (pour la remplacer lors d'une mise à jour, par exemple)
  attendait ses 30 secondes les flux des tableaux de bord et les connexions que les agents lancés
  par Latet gardent ouvertes, puis les coupait, avec des erreurs et des traces d'appels dans son
  journal. Pour un agent coupé ainsi, la clé de lancement prenait fin sur toutes les instances : ses
  requêtes étaient refusées jusqu'à ce qu'il soit relancé, et `latet claude` perdait la session AWS
  qu'il avait transmise. Ces connexions, et l'attente de votre décision par Claude Code dans le
  Relecteur en direct, se terminent désormais dès que l'instance n'accepte plus de nouvelle
  connexion, et leurs clients se reconnectent par le répartiteur de charge à une autre instance, qui
  reprend la clé de lancement de l'agent et sa session AWS, que `latet claude` y tient de nouveau
  pour qu'elle se termine toujours avec lui. Un texte que vous approuvez au moment où l'instance
  s'arrête parvient désormais à Claude Code par l'instance suivante ; il pouvait se perdre
  auparavant, et Claude Code le retenait. Une réponse d'un modèle encore en cours a 30 secondes pour
  se terminer, comme avant ([Exploitation du
  serveur](../concepts/server-operations/#mettre-à-jour-et-ajouter-des-instances)).
- **Les remarques sur les agents, la destination de leurs requêtes et les vérifications dans Agents
  protégés sont dans la langue du tableau de bord.** Les remarques à côté de chaque agent (un Codex
  antérieur, Codex Desktop ou OpenCode Desktop trouvé, une adresse sur cette machine à laquelle
  Latet ne touche pas, et les autres), la destination des requêtes de chaque agent ou la raison
  pour laquelle Latet ne peut pas se placer devant, et les vérifications au-dessus du tableau
  étaient en anglais, quelle que soit la langue choisie pour le tableau de bord. Elles sont
  désormais dans sa langue, les commandes qu'elles citent inchangées et toujours proposées à la
  copie, chacune une seule fois ; la commande qui met à jour un Codex antérieur et celle qui ajoute
  une adresse sur cette machine comme destination sont désormais proposées à la copie elles aussi.
  `latet doctor` et `latet agents status` les disent en anglais, comme avant.

## 0.19.6 (2026-12-27)

Latet 0.19.6 corrige une importation refusée en entier : une règle de champ qui réduirait la
protection est maintenant laissée de côté avec ce qui la réduirait, et le reste de l'importation est
ajouté.

- **Une importation n'est plus refusée en entier à cause d'une seule règle de champ.** Une
  importation laisse de côté ce qui réduirait la protection et ajoute le reste. Une règle de champ
  qui pouvait prendre un champ à une règle secrète ou `EMAIL`, et donc réduire la protection,
  n'était évaluée qu'avec le reste de l'importation : toute l'importation était refusée, et avec
  elle les règles qui ne font qu'ajouter de la protection. Dans le tableau de bord, qui évalue une
  importation dans les dépôts dotés de leur propre `latet.yaml` que Latet a vus, c'était une règle
  de champ qui pouvait y prendre un champ à la règle secrète ou `EMAIL` du fichier (un `contact`
  d'un autre type à côté du `contact` de type `EMAIL` du fichier) ; avec `latet rules import
  --project`, une règle qui pouvait prendre un champ à l'une de vos règles globales (`x.contact` à
  côté de votre `contact` de type `EMAIL`). Une telle règle est maintenant laissée de côté avec ce
  qui réduirait la protection, `--all` ou *Les appliquer aussi* l'applique elle aussi, et le reste
  est ajouté. Une importation dont les ajouts ne réduisent la protection qu'ensemble, ou qui compte
  trop d'ajouts pour trouver ceux qui la réduisent à eux seuls, est toujours refusée ([exportation
  et importation](../concepts/export-import/)).

## 0.19.5 (2026-12-25)

Latet 0.19.5 apporte deux corrections sur les domaines des adresses. Là où une règle plus stricte
prend un champ de type `EMAIL`, le domaine de l'adresse ne sort plus en clair ailleurs dans le
texte, et chaque adresse d'une liste dans un tel champ emporte désormais son domaine. Plus de formes
d'une adresse emportent aussi leur domaine : dans la requête d'un lien, avec une partie locale entre
guillemets, dans une écriture à diacritiques combinants et dans du JSON écrit dans un texte plus
long.

- **Le domaine d'une adresse ne sort plus en clair là où une règle plus stricte prend un champ de
  type `EMAIL`, ni d'une liste d'adresses.** Un champ de type `EMAIL` emporte le domaine de son
  adresse : le domaine est masqué partout où il apparaît ailleurs. Dans un projet, de votre première
  règle pour un champ et de la première du `latet.yaml` du dépôt, la plus stricte s'applique ; là où
  l'une des deux donnait au champ le type `EMAIL` et l'autre, plus stricte (caviardée, ou un
  secret), s'appliquait à sa place, l'adresse était masquée comme le dit cette règle, et son domaine
  sortait en clair ailleurs dans le texte, par exemple dans une note à côté. Avec Latet Enterprise,
  il en allait de même d'une règle plus stricte d'un `latet.yaml` sur un champ de l'entreprise de
  type `EMAIL`. Et d'une liste d'adresses dans un champ de type `EMAIL`, séparées par des virgules,
  des `/` ou des lignes, seul le domaine de la dernière était masqué ; sans `EMAIL` dans `pii`, pas
  même celui d'une adresse après un nom (`Ops desk <ops@acme.example>`). Le domaine de chaque
  adresse d'un champ de type `EMAIL` est désormais masqué lui aussi, dans le même texte et dans les
  suivants, quoi que la valeur contienne d'autre. Là où une règle plus stricte prend un tel champ,
  la vôtre ou celle du `latet.yaml`, les adresses qu'elle y trouve emportent quand même leur
  domaine, quels que soient les noms des deux règles (`contact`, `user.contact`, `cont*`,
  `*email*`), et cette règle garde son type ; il en va de même des adresses d'un champ de
  l'entreprise de type `EMAIL` (Latet Enterprise), quelle que soit la règle qui le prend. Une règle
  avec un astérisque ou un nom plus général (`contact` à la place de `user.contact`) peut aussi
  nommer d'autres champs, auxquels aucune règle ne donne le type `EMAIL` : dans ces champs, une
  adresse qu'elle trouve emporte son domaine là où sa dernière étiquette est une de celles qu'un
  registre attribue ou qu'une entreprise donne à ses propres hôtes (`.corp`, ou `.mycorp` là où
  l'adresse est la valeur tout entière) ([Règles de
  champ](../concepts/production-data/#règles-de-champ)).
- **Plus de formes d'une adresse emportent son domaine.** Chaque adresse d'un champ de type `EMAIL`
  emporte son domaine, que la règle qui lui donne ce type soit la vôtre, celle du `latet.yaml` ou
  celle de votre entreprise (Latet Enterprise, [règles verrouillées](../enterprise/locked-rules/)),
  et quelle que soit la règle qui prend le champ. Elles le font désormais aussi dans la chaîne de
  requête d'un lien (`?to=ops@acme.example`), avec une partie locale entre guillemets, dans un
  domaine d'une écriture à diacritiques combinants (devanagari, thaï) et dans du JSON écrit dans un
  texte plus long avec ses échappements tels quels (`\n`). Dans les autres champs qu'une règle avec
  un astérisque ou un nom plus général peut nommer, une adresse emporte aussi son domaine là où
  l'adresse est la valeur tout entière et où la dernière étiquette de son domaine est une de celles
  qu'une entreprise donne à ses propres hôtes (`acme.mycorp`). Si aucune règle ne donne au champ le
  type `EMAIL`, une version (`node@20.11.1`), une branche (`origin@main`) ou un fichier comme
  `logo@retina.svg` ou `getty@tty1.service` n'emporte toujours rien.

## 0.19.4 (2026-12-24)

Latet 0.19.4 apporte deux corrections. Une nouvelle valeur factice d'un montant à décimales ne finit
jamais par des zéros seuls après le point, si bien qu'un modèle ne peut plus l'écrire comme un
nombre entier qui donne la valeur à l'outil. Avec Latet Enterprise, une adresse qu'une règle de
champ à vous trouve dans un champ de l'entreprise de type `EMAIL` emporte son domaine, masqué
partout où il apparaît ailleurs.

- **Une nouvelle valeur factice d'un montant ne finit plus par des zéros seuls après le point.**
  Latet donne à un nombre à décimales une valeur factice avec autant de décimales, tirées au hasard,
  si bien qu'environ 1 montant sur 100 recevait une valeur factice comme `7613.00` pour `4500.00`,
  ou `8,866.00` pour `1,382.00`, et 1 sur 10 de ceux à une seule décimale (`7695.0` pour `4500.0`).
  Un modèle qui écrivait une telle valeur dans un appel d'outil sans ses zéros (`7613`) donnait à
  l'outil `4500`, un nombre entier de 4 chiffres masqué seulement dans la conversation à laquelle il
  a été montré, et un montant avec des décimales à lui, comme `4500.05`, laissait à l'outil la
  valeur factice. Une nouvelle valeur factice a maintenant toujours une décimale autre que 0 ; une
  valeur factice que Latet a déjà donnée à une valeur reste telle quelle ([nombres dans un appel
  d'outil](../concepts/restoring-answers/#nombres-dans-un-appel-doutil)).
- **Une règle de champ à vous ne laisse plus en clair le domaine d'une adresse de l'entreprise, avec
  Latet Enterprise.** Avec les [règles verrouillées](../enterprise/locked-rules/) de l'entreprise,
  un champ que l'entreprise type `EMAIL` emporte le domaine de son adresse : le domaine est masqué
  partout où il apparaît ailleurs. Quand une règle de champ à vous portait le nom de ce champ, comme
  `contact` de type `MYTYPE`, ou pouvait le nommer en premier, comme `cont*`, l'adresse était
  masquée selon votre type et son domaine partait en clair ailleurs dans le texte, par exemple dans
  une note à côté. Une adresse que votre règle y trouve emporte maintenant elle aussi son domaine,
  dans ce texte et dans les suivants, dans les deux modes d'exception ; votre règle garde son type,
  et ses valeurs sont masquées comme le disent vos réglages.

## 0.19.3 (2026-12-24)

Latet 0.19.3 apporte deux corrections. Avec Latet Enterprise, une règle de champ à vous qui porte le
nom d'un champ de l'entreprise ne laisse plus les valeurs du champ en clair par un type à elle que
vos politiques laissent passer. Une requête qui nomme seulement son dossier ne prend plus vos
réglages pour ce dossier qui annulent ce qu'ajoute le `latet.yaml` du dépôt.

- **Une règle de champ à vous qui porte le nom d'un champ de l'entreprise ne le laisse plus en clair
  par son type, avec Latet Enterprise.** Avec les [règles verrouillées](../enterprise/locked-rules/)
  de l'entreprise et `exceptions: personal`, la valeur par défaut, une règle de champ à vous qui
  porte le nom d'une règle de l'entreprise est fusionnée avec elle, et le champ est masqué. Quand
  votre règle donnait au champ un type à elle, comme `ledger_code` de type `MYTYPE`, et que vos
  politiques, celles d'un projet ou un reconnaisseur à vous laissaient passer `MYTYPE`, les valeurs
  du champ partaient en clair, y compris celles d'un champ que l'entreprise garde secret. Votre type
  est maintenant masqué au moins aussi strictement que le champ de l'entreprise, comme il l'était
  déjà pour une règle à vous qui peut nommer le champ en premier, comme `customer.*` : un terme ou
  un reconnaisseur à vous de ce type ne laisse plus en clair, lui non plus, ce qu'il trouve. Avec
  `exceptions: company` rien ne change : le champ était déjà masqué.
- **Un dossier que seule la requête nomme ne prend plus vos réglages qui annulent le `latet.yaml` de
  son dépôt.** Une requête qui nomme seulement son dossier, par l'en-tête `x-latet-project` ou par
  le dossier de travail que Codex, OpenCode et Gemini CLI écrivent dans leurs requêtes, reçoit les
  règles du [projet](../concepts/projects/) qui ajoutent de la protection, jamais ses
  assouplissements. Vos réglages pour un dossier qui annulaient ce que son `latet.yaml` ajoute,
  comme `profile: balanced` là où le fichier met `profile: max`, n'abaissaient rien par rapport à
  vos règles globales, et n'étaient pas pris pour un assouplissement : une telle requête les
  recevait, et une adresse IP privée que le profil du fichier masque partait en clair. Ils sont
  maintenant évalués par rapport à vos règles globales avec celles du fichier, et une telle requête
  reçoit les règles du fichier. Rien n'est parti en clair que vos seules règles globales masquent,
  et un agent lié au dossier, par le plugin ou lancé par Latet dans ce dossier, reçoit toujours vos
  réglages en entier.

## 0.19.2 (2026-12-22)

Latet 0.19.2 apporte des corrections mises de côté pendant la préparation de la 0.19.0 et de la
0.19.1. Avec le mode données strict, un nombre à des milliers de décimales dans ce qu'un agent lit ne
bloque plus Latet pendant des secondes. Une modification de vos règles de champ ou de vos politiques
qui réduisait la protection qu'apporte le `latet.yaml` d'un dépôt, en déplaçant vos règles dans un
dépôt dont le `latet.yaml` met leur type sur `redact` ou en mettant hors d'usage une règle du fichier
pour les secrets ou les adresses, s'appliquait sans rien demander : elle attend maintenant votre
approbation. Une modification de vos règles de champ faite par une commande, comme le fait un agent,
est maintenant évaluée dans chaque dépôt dont Latet se souvient, et plus seulement dans ceux qu'une
conversation a atteints depuis le démarrage du daemon. Ajouter des règles de champ au-dessus d'une
longue liste, ou la trier, n'attend plus votre approbation quand aucun champ n'est moins masqué,
tandis qu'une modification qui fait passer beaucoup de règles devant beaucoup d'autres l'attend
toujours sans être comparée. Sur un serveur, chaque marque d'une valeur rendue est maintenant écrite
une seule fois, et non plus deux ; les tables restent les mêmes, et les instances se remplacent une
par une ([Exploitation du
serveur](../concepts/server-operations/#mettre-à-jour-et-ajouter-des-instances)).

- **Un nombre à des milliers de décimales ne bloque plus Latet.** Avec le mode données strict, un
  nombre à des milliers de décimales dans ce qu'un agent lit, comme une page, un fichier ou la
  réponse d'un outil, bloquait Latet pendant des secondes et occupait des centaines de Mo pendant
  qu'il se préparait à vérifier les valeurs factices restées dans les réponses de la conversation.
  Un nombre à 16 000 décimales prenait 7,1 s et 500 Mo, et prend maintenant environ 20 ms et moins
  de 1 Mo. Avec un nombre à 3 000 décimales dans la conversation, une partie d'une réponse pleine de
  nombres prenait jusqu'à 25 fois plus de temps à vérifier, et prend maintenant à peu près autant
  que sans lui ; une restauration vérifiée de l'API pour les applications avec ce nombre dans le
  `shown` de la restauration prenait 230 ms, et maintenant environ 8 ms. Les réponses sont vérifiées
  comme avant, et les mêmes endroits sont signalés. Aucune valeur n'est sortie en clair à cause de
  cela : seuls le temps et la mémoire changent.
- **Une modification qui déplace vos règles de champ dans un dépôt dont le `latet.yaml` met leur
  type sur `redact` attend votre approbation.** Dans un dépôt dont le `latet.yaml` met un type sur
  `redact` et a sa propre règle de champ, un champ suit la plus stricte de votre règle et de celle
  du fichier, la vôtre quand elles sont aussi strictes. Une modification qui déplaçait une de vos
  règles de ce type sous une autre de vos règles à la politique moins stricte, comme `*` au-dessus
  de votre règle `iban` de type `IBAN` là où le fichier met `IBAN` sur `redact` et a sa propre règle
  `iban`, changeait `[REDACTED:IBAN]` en valeur factice dans ce dépôt, et s'appliquait sans rien
  demander : vos règles étaient comparées comme une seule liste avec celles du fichier, dont la
  règle du même nom cachait la vôtre. Vos règles sont maintenant comparées à part de celles du
  fichier, et une telle modification attend votre approbation, avec la raison
  `field rules: changed or removed` pour ce projet. Aucune valeur n'est sortie en clair : la valeur
  restait masquée, par une valeur factice au lieu de `[REDACTED:IBAN]`. Là où une règle du fichier
  garde le champ aussi strict, la modification attend tout de même votre approbation, bien qu'elle
  n'y réduise rien. Les règles propres du fichier sont aussi comparées à part des vôtres : là où
  vos réglages pour ce projet mettent `IBAN` sur `allow`, ce qui écarte la règle `iban` de type
  `IBAN` du fichier pour que s'applique sa règle `*` qui fait des valeurs des secrets, une
  modification qui ne mettait plus `IBAN` sur `allow` faisait de la valeur une simple valeur factice
  au lieu d'un secret, et s'appliquait sans rien demander là où vous aviez votre propre règle `*`.
  Elle attend maintenant votre approbation elle aussi.
- **Ajouter des règles de champ au-dessus d'une longue liste, ou la trier, n'attend plus votre
  approbation quand aucun champ n'est moins masqué.** Depuis la 0.19.0, une modification qui change
  l'ordre des règles de champ est comparée paire par paire : chaque règle placée au-dessus d'une
  autre qui peut nommer le même champ. Jusqu'à la 0.19.1, chaque règle placée au-dessus d'une autre
  comptait comme une paire, que les deux puissent nommer le même champ ou non, et au-delà de
  20 000 paires la modification attendait votre approbation sans être comparée : ajouter 41 règles
  au-dessus d'une liste de 500, ou 11 au-dessus d'une liste de 2 000, trier 500 règles par nom, ou
  inverser une liste de plus de 200 règles qui masquent, attendait votre approbation avec la raison
  `field rules: changed or removed` alors qu'aucun champ n'était moins masqué. Seules les règles qui
  peuvent nommer le même champ comptent maintenant, et une telle modification s'applique aussitôt,
  y compris une liste inversée d'environ 450 règles au plus. Une règle ajoutée au-dessus d'elles qui
  masque moins un champ, comme `*` avec `mask: false`, attend toujours votre approbation. Une
  modification qui fait passer beaucoup de règles devant beaucoup d'autres, comme une liste de 2 000
  règles qui masquent, triée par nom, ou d'environ 450 ou plus inversée, attend toujours votre
  approbation sans être comparée. Une liste inversée de règles qui laissent les valeurs en clair
  (`mask: false`) s'applique comme avant jusqu'à environ 6 300 règles ; une plus longue attend
  maintenant aussitôt votre approbation, là où elle s'appliquait après jusqu'à plus d'une seconde de
  comparaison (1,2 s pour 60 000 règles, environ 25 ms maintenant).
- **Un serveur écrit une seule fois la marque de chaque valeur rendue.** Sur un serveur, écrire dans
  PostgreSQL les marques des 200 nouvelles valeurs rendues d'une réponse prend environ 25 ms,
  environ 6 ms de moins qu'avant sur la même machine (31 ms) : chaque marque était écrite, puis
  réécrite avec le numéro par lequel les autres instances la lisent, et elle est maintenant écrite
  une seule fois, avec ce numéro. Les autres instances lisent les marques comme avant.
- **Une modification de vos règles de champ ou de vos politiques qui met hors d'usage une règle d'un
  dépôt pour les secrets ou les adresses attend votre approbation.** Dans un dépôt dont le
  `latet.yaml` a ses propres règles de champ, un champ suit la plus stricte de votre règle et de
  celle du fichier, la vôtre quand elles sont aussi strictes. Une de vos règles aussi stricte ou
  plus stricte prenait le champ à la règle du fichier, et la modification s'appliquait sans rien
  demander, aussi là où la règle du fichier fait des valeurs des secrets et la vôtre non, ou est de
  type `EMAIL` et la vôtre d'un autre type. Là où le fichier donne à `customer.*` le type `EMAIL` et
  où vous ajoutez `*notes` de type `CUSTOMER`, tous deux masqués, le champ `customer.notes` suivait
  votre règle : sa valeur restait masquée, par une valeur factice d'un autre type, mais le domaine
  d'une adresse qu'il contenait, qu'une règle de type `EMAIL` masque aussi partout ailleurs où il
  apparaît, restait en clair dans le reste du texte avec le profil `secrets`, qui ne trouve pas
  d'adresses par lui-même. Il en allait de même pour une de vos règles qui gardait `*.email` en
  clair devenue un secret, qui l'emportait alors sur la règle `email` de type `EMAIL` du fichier, et
  pour une de vos politiques rendue plus stricte de sorte qu'une règle du fichier l'emportait sur
  une des vôtres qui fait des valeurs des secrets. Une telle modification attend maintenant votre
  approbation, avec la raison `field rules: changed or removed` pour ce projet. Là où Latet ne peut
  pas savoir si les deux règles s'appliquent à un même champ, comme avec deux noms à étoile, la
  modification attend tout de même votre approbation, comme celle qui déplace un très grand nombre
  de vos règles au-delà de telles règles du fichier.
- **Une modification de vos règles de champ faite par une commande est évaluée dans chaque dépôt
  dont Latet se souvient.** Une modification de vos seules règles de champ, faite avec
  `latet config` ou `latet reload`, les commandes qu'utilise un agent, n'était évaluée que dans les
  dépôts qu'une conversation avait atteints depuis le démarrage du daemon, et non dans les autres
  dépôts dotés de leur propre `latet.yaml` dont Latet se souvient. Là où elle ne réduisait la
  protection que dans l'un d'eux, elle s'appliquait sans rien demander, et ce dépôt la suivait dès
  qu'une conversation l'atteignait. Il en allait ainsi d'une modification qui déplace vos règles de
  champ dans un dépôt dont le `latet.yaml` met leur type sur `redact`, ou qui met hors d'usage une
  règle d'un dépôt pour les secrets ou les adresses (toutes deux plus haut), et, depuis la 0.19.0,
  d'une de vos règles laissée sans type, comme `acct` de type `IBAN` dans un dépôt dont le
  `latet.yaml` met `IBAN` sur `redact`, où la valeur devenait une valeur factice au lieu de
  `[REDACTED:IBAN]`. Une telle modification est maintenant évaluée dans chaque dépôt dont Latet se
  souvient, et attend votre approbation comme quand vous l'enregistrez dans le tableau de bord ; un
  démarrage qui la trouve dans `config.yaml` l'y évalue aussi. Tant que l'un de ces dépôts ne peut
  pas être lu, `latet reload` ne change rien et le dit, comme pour une modification de vos
  politiques.
- **Mise à jour.** Sur un serveur, les tables restent les mêmes : remplacez les instances une par
  une. Tant qu'une instance de la 0.19.0 ou de la 0.19.1 tourne encore à côté d'une instance de
  cette version, les deux peuvent marquer la même valeur rendue au même moment, et PostgreSQL
  interrompt alors l'une des deux écritures après environ une seconde (son `deadlock_timeout`). Là
  où il interrompt celle de cette version, la marque est tentée une fois de plus et la réponse
  revient avec environ une seconde de retard ; là où il interrompt celle de l'instance plus
  ancienne, cette instance refuse sa réponse (503). Une fois que toutes les instances exécutent
  cette version, cela n'arrive plus.

## 0.19.1 (2026-12-21)

Latet 0.19.1 accélère la lecture que la 0.19.0 a ajoutée, par laquelle Latet cherche dans chaque
requête les valeurs qu'il a rendues. Les mêmes octets sortent qu'avec la 0.19.0 : chaque requête est
masquée, et chaque réponse restaurée, exactement comme avant. Les tables d'un serveur restent les
mêmes ([Exploitation du
serveur](../concepts/server-operations/#mettre-à-jour-et-ajouter-des-instances)).

- **Ce qui est plus rapide.** Mesuré sur une seule machine par rapport à la 0.19.0, à côté de
  100 000 valeurs rendues, en médiane de trois exécutions. Avec le mode données strict activé, la
  dernière étape du masquage lit un résultat d'outil de 1,1 Mo avec 24 000 nombres en 37,5 ms, là où
  la 0.19.0 prenait 45,8 ; un historique de 1 400 appels d'outils met de 6 à 9 % de temps en moins à
  être masqué la première fois (10,0 s contre 11,0), et de 9 à 13 % de moins quand il est renvoyé
  avec deux tours de plus (1,37 s contre 1,57). Marquer les 200 valeurs d'une réponse sur une
  machine, dans un coffre-fort qui en a déjà marqué 100 000, prend 5,4 ms, là où cela en prenait
  6,6. Avec le mode données strict désactivé, le résultat de 1,1 Mo (envoyé une fois ou renvoyé,
  dans une conversation à laquelle aucune valeur que le mode données strict masque n'a été montrée)
  et une réponse en flux prennent environ 2 % de temps en moins qu'avec la 0.19.0, et l'historique
  renvoyé à peu près autant.
- **Ce qui est plus lent qu'avec la 0.19.0.** Sur un serveur, écrire dans PostgreSQL les marques des
  200 valeurs d'une réponse prend environ 33 ms, là où la 0.19.0 en prenait 30 sur la même machine :
  le code de Latet pour cette écriture est le même que dans la 0.19.0, aucune cause n'a été trouvée,
  et elle reste sous les 50 ms que Latet lui accorde. Sur un serveur, une fois qu'une valeur que le
  mode données strict masque a été montrée à une conversation, Latet réécrit désormais ce fait dans
  Valkey à chaque texte qui montre à la conversation des entrées nouvelles pour elle, afin que
  chaque instance le sache encore si Valkey a perdu la conversation entre-temps. Pour une
  conversation qui tient 8 000 entrées dans Valkey, le maximum que Valkey garde d'une conversation,
  cela coûte environ 0,7 ms de plus par texte de ce genre qu'avec la 0.19.0. Enfin, deux mesures
  sont de 1 à 4 % plus lentes qu'avec la 0.19.0, dans le bruit de cette machine : avec le mode
  données strict désactivé, un historique de 1 400 appels d'outils masqué la première fois, et un
  résultat d'outil de 1,1 Mo renvoyé une fois qu'une valeur que le mode données strict masque a été
  montrée à la conversation.
- **Ce qui reste plus lent qu'avec la 0.18.2,** qui ne cherche pas les valeurs rendues. Avec le mode
  données strict désactivé, dans une conversation à laquelle aucune valeur que le mode données
  strict masque n'a été montrée, une requête met de 1,05 à 1,20 fois plus de temps qu'avec la
  0.18.2, là où Latet vise 1,05 au plus : l'historique de 1 400 appels d'outils 1,06 fois la
  première fois et 1,14 fois renvoyé, le résultat de 1,1 Mo à peine plus de 1,05 fois, et 1,20 fois
  renvoyé. Une réponse en flux par la passerelle met 1,10 fois plus de temps, là où Latet vise 1,05.
  Avec le mode données strict activé, l'historique met 1,125 fois plus de temps la première fois, là
  où Latet vise 1,1. Dans Claude Code, le plugin restaure une réponse dans le temps qu'il lui
  fallait avec la 0.18.2.
- **Plus de mémoire sur une machine.** La base SQLite du coffre-fort garde désormais jusqu'à 32 Mio
  de ses pages en mémoire, là où elle gardait les 2 Mo environ que SQLite garde par défaut, afin que
  le marquage des valeurs d'une réponse trouve en mémoire les pages qu'il écrit. Un daemon tient une
  seule connexion à son coffre-fort : il peut donc occuper jusqu'à 32 Mio de mémoire en plus. Un
  daemon tient en outre un registre d'au plus 60 000 textes dans lesquels la dernière étape du
  masquage n'a écrit aucune valeur factice, avec les valeurs marquées qu'elle y a trouvées, afin
  qu'un tel texte n'ait pas à être relu en entier une fois que d'autres valeurs ont été montrées à
  sa conversation : selon le calcul de Latet lui-même, ce registre occupe jusqu'à 46 Mo environ,
  plus 120 octets pour chaque valeur marquée trouvée. Les coffres-forts d'un serveur sont dans
  PostgreSQL et ne changent pas. Les lectures de 100 000 valeurs marquées occupent toujours environ
  18 Mo.
- **Ce que Latet lit à l'avance occupe 64 Mio au plus.** Sur une machine, pendant que le modèle
  répond, Latet lit les textes que la requête suivante de la conversation renverra. Ceux qui
  attendent d'être lus ainsi occupent désormais 64 Mio de mémoire au plus : au-delà, les plus
  anciens sont lus quand leurs requêtes arrivent. Un texte de plus de 1 Mio est toujours lu quand sa
  requête arrive, car, lu à l'avance, il retarderait le masquage des autres requêtes. Dans les deux
  cas, la requête sort avec les mêmes octets.
- **Un texte écrit exprès pour de nombreuses valeurs marquées ne retient plus le masquage pendant
  des secondes.** Là où un coffre-fort a marqué de nombreuses valeurs relevant du
  [reste](../concepts/production-data/#une-fois-une-valeur-rendue) (mots, dates, codes courts) qui
  commencent par le même mot, un texte de 2 Mo écrit exprès pour elles occupait le masquage de Latet
  de 2,6 à 23 s avec la 0.19.0, et les autres requêtes attendaient derrière lui. Un tel texte prend
  désormais moins d'une seconde.

## 0.19.0 (2026-12-19)

Latet 0.19.0 donne à un outil le vrai nombre là où le modèle a écrit une valeur factice comme nombre
dans un appel d'outil, et empêche une valeur rendue de sortir en clair quand elle revient dans un
autre texte. Sur un serveur, les tables changent : lisez **Mise à jour** à la fin de cette liste avant
d'en mettre un à jour.

- **Une valeur rendue reste masquée là où elle revient.** Le mode données strict masque une valeur
  dans son tableau, son document JSON ou ses paires `key=value`, et Latet remet la vraie valeur en
  place quand le modèle écrit sa valeur factice dans une réponse ou un appel d'outil. Jusqu'à la
  0.18.2, Latet ne reconnaissait une telle valeur que dans le texte exact qu'il avait restauré :
  elle sortait en clair avec une requête ultérieure chaque fois qu'elle revenait autrement, comme
  dans la réponse du modèle avec une ligne ajoutée par l'agent, un argument avec une espace en plus,
  le même historique après un redémarrage du daemon, une réponse interrompue puis reprise, le résumé
  d'une compaction, le prompt d'un sous-agent, un prompt système ou un fichier de mémoire, un
  fichier que l'agent a écrit puis relu, ou un outil qui la répète dans de la prose ; sur un
  serveur, aussi une réponse non renvoyée dans l'heure. Latet marque désormais chaque valeur qu'il
  rend, avant que la réponse qui la contient n'atteigne l'agent, et cherche les valeurs marquées
  comme dernière étape du masquage de chaque requête, dans un projet qui utilise le mode données
  strict, des règles de champ, ou des fichiers et adresses web qui comptent comme données, et dans
  une conversation à laquelle une de leurs valeurs a été montrée : un code ou une phrase
  (`AFT-8659-3438`, `HIV positive, refused the treatment`) partout où ils reviennent, dans les
  fichiers et les résultats web aussi ; un montant là où le modèle l'écrit, et là où un outil le
  répète dans une conversation à laquelle il a été montré ; un nombre entier de 4 chiffres, un mot
  ou une date là où le modèle les écrit dans une telle conversation. Il en va de même pour les
  valeurs d'une règle de champ qui masque, et des fichiers et adresses web qui comptent comme
  données. Les numéros de téléphone et de carte remis en place sous forme de chiffres seuls sont
  cherchés dans chaque projet. Ce qui sort encore en clair : toute autre valeur rendue, dans un
  projet sans mode données strict, règles de champ, ni fichiers et adresses web qui comptent comme
  données, dans une conversation à laquelle aucune de leurs valeurs n'a été montrée ; un montant que
  vous tapez, et le même montant après lui ; un montant ou un nombre entier dans un fichier lu dans
  une autre conversation ; un mot ou une date qu'un outil répète ; une valeur qu'un outil a changée,
  comme un total ; et les autres cas énumérés dans [ce qui reste en
  clair](../concepts/production-data/#ce-qui-reste-en-clair). Voir [Une fois une valeur
  rendue](../concepts/production-data/#une-fois-une-valeur-rendue).
- **Le vrai nombre dans un appel d'outil.** Une valeur factice que le modèle écrit comme nombre JSON
  dans un appel d'outil revient comme la valeur, si bien que l'outil reçoit `4500.0` là où le modèle
  a écrit `2145.1`. Depuis la 0.18.0, un tel nombre restait la valeur factice et il était signalé.
  Il revient quand il est écrit simplement avec le signe de la valeur factice, a au moins 4
  chiffres, garde sa valeur dans un programme qui lit les nombres comme des doubles, et ne demande
  pas plus de décimales que le modèle n'en a écrit ; tout autre reste la valeur factice et il est
  signalé, comme un nombre tronqué (`2145`), un nombre de 3 chiffres, ou un numéro de carte de 19
  chiffres. Sur chaque protocole, en flux ou entier, par la passerelle, et dans Claude Code avec le
  plugin ; pas là où l'on demande à l'API de Gemini les arguments en flux par morceaux, ni pour les
  agents que sert le jeton d'une clé d'API ; là, un numéro de téléphone ou de carte qu'un outil
  répète sous forme de chiffres seuls reste tel que l'outil l'a écrit. Un montant du mode données
  strict écrit avec d'autres séparateurs dans la chaîne d'un appel d'outil revient désormais à
  n'importe quel tour de la conversation, pas seulement au tour qui l'a montré. Voir [Nombres dans
  un appel d'outil](../concepts/restoring-answers/#nombres-dans-un-appel-doutil).
- **Claude Code : le plugin remet aussi les nombres en place.** On a constaté que Claude Code
  2.1.350 garde un appel d'outil tel que le modèle l'a écrit et renvoie celui-ci, jamais le nombre que
  l'outil a reçu : en direct, avec `--resume` et `--continue`, dans la requête d'une compaction, dans
  un sous-agent et dans la transcription. Le hook du plugin écrit donc dans l'entrée de l'outil les
  nombres que le daemon remet en place, et vérifie à chaque tour que chaque copie d'un tel appel
  contient toujours le nombre du modèle : une copie qui en contient un autre arrête la requête, avec
  un message qui dit de commencer une nouvelle conversation avec `/clear`, et le hook ne remet plus
  aucun nombre en place pour le reste de cette session. Latet vérifie ainsi chaque jour la dernière
  version de Claude Code. Le plugin ne remet les nombres en place qu'avec un daemon 0.19.0 ou plus
  récent, et une session de Claude Code restée ouverte pendant la mise à jour garde le plugin avec
  lequel elle a démarré : redémarrez-la. Un appel d'outil dont l'entrée contient, comme nombre JSON,
  16 chiffres qui se lisent comme un numéro de carte arrête désormais la requête, dans l'onglet Code
  de Claude Desktop aussi ; dans une chaîne, de tels chiffres passent comme avant. Ce que le hook ne
  voit pas, et ce que la vérification quotidienne n'exécute pas, est énuméré sous [Dans Claude
  Code](../concepts/restoring-answers/#nombres-dans-un-appel-doutil).
- **Une requête que le plugin arrête dit pourquoi dans la conversation.** Quand le plugin de Claude
  Code arrête une requête (un chemin qui contourne Latet, une copie d'un appel d'outil qui contient
  un autre nombre, une valeur en clair, une conversation d'avant Latet, un serveur Latet qui a
  échoué ou refusé, un daemon qui n'a pas répondu), son message est désormais aussi le texte du
  tour : `claude -p` l'affiche, et `--output-format json` le met dans `result`, là où une telle
  exécution n'affichait rien auparavant. L'exécution se termine toujours avec `0`, si bien qu'un
  script reconnaît une requête arrêtée à son message. La conversation garde le message comme réponse
  du tour, et une requête ultérieure l'envoie avec l'historique : il ne nomme aucune valeur.
- **Un texte déjà envoyé ne compte comme envoyé qu'à son fournisseur.** Un texte de vous ou d'un outil
  qu'une conversation a déjà envoyé part tel qu'il était parti, afin que le cache du fournisseur
  tienne. Ce que Latet en gardait ne nommait aucun fournisseur : une session passée d'un modèle local
  à un modèle dans le cloud envoyait au fournisseur cloud, en clair, une valeur que Latet avait apprise
  entre-temps, de toute sorte qui n'est pas un secret. L'enregistrement nomme désormais le fournisseur :
  par la passerelle, un tel texte est masqué à nouveau pour un autre fournisseur, et dans Claude Code
  une conversation reprise avec une autre URL de base s'arrête jusqu'à `/clear`, comme le disent ses
  messages. Amazon Bedrock et Google Vertex comptent chacun comme un seul fournisseur, quels que
  soient la région, le compte ou le projet.
- **La nouvelle valeur factice d'un nombre ne ressemble jamais à un nombre qu'on écrit de soi-même.**
  Un nombre du mode données strict ou d'une règle de champ reçoit une valeur factice qui, lue comme un
  nombre, n'est jamais un multiple de 100, une puissance de 2, une année de 1900 à 2100 ou un port
  connu (`2000`, `8080.0`) : un `"limit": 2000` ou un `"port": 8080` propre au modèle n'est alors
  jamais pris pour une valeur factice et remplacé par une valeur. Sur les 9 000 nombres entiers de 4
  chiffres, 8 591 restent comme valeurs factices. Les valeurs factices tirées auparavant restent telles
  qu'elles sont.
- **Ce que Latet garde des réponses du modèle.** Latet retient les textes du modèle qu'il a restaurés,
  afin que le modèle reçoive en retour ce qu'il a écrit, et désormais avec eux les valeurs restaurées
  dans chacun, qui sont montrées à une nouvelle conversation qui envoie un tel texte, afin que ses
  valeurs factices reviennent toujours ; et, par un hachage à clé, chaque ligne d'au moins 16
  caractères qui contenait une valeur rendue. Sur un serveur, ils durent une semaine après leur
  dernière utilisation (dans la 0.18, les textes du modèle duraient une heure), dans 32 Mio chacun par
  identité ([dimensionner Valkey](../concepts/server-operations/#dimensionner-valkey)).
- **Oublier retire aussi la marque de la valeur**, avec les enregistrements des textes du modèle et
  des lignes qui la nommaient : rien de la valeur n'est gardé. Une conversation qui continue peut
  l'envoyer de nouveau, alors commencez-en une nouvelle ([Coffre-fort](../dashboard/#coffre-fort)).
  Pour les agents que sert le jeton d'une clé d'API, une réponse du modèle qui nommait la valeur est
  alors lue comme un texte nouveau ([ce qui est retiré](../applications/forget/#ce-qui-est-retiré)).
- **L'API pour les applications ne marque rien.** Une application détient les deux textes : renvoyez
  au modèle les textes masqués et ses propres réponses, jamais les versions restaurées ([masqué deux
  fois, restauré deux fois](../applications/#masqué-deux-fois-restauré-deux-fois)). Les agents que
  sert le jeton d'une clé d'API par la passerelle fonctionnent comme dans la 0.18 : rien de ce qui
  leur est rendu n'est marqué, et aucun nombre n'est remis en place dans leurs appels d'outils.
- **Ce que cela coûte.** Latet lit chaque texte qu'il envoie une fois de plus, à la recherche des
  valeurs qu'il a rendues. Mesuré par rapport à la 0.18.1, à côté de 100 000 valeurs rendues : avec
  le mode données strict activé, cette lecture prend environ 48 ms sur un résultat d'outil de 1,1 Mo
  avec 24 000 nombres, et un historique de 1 400 appels d'outils met 1,27 fois plus de temps à être
  masqué la première fois (13,4 s contre 10,6) ; avec le mode données strict désactivé, l'historique
  met de 1,08 à 1,17 fois plus de temps la première fois, et le résultat de 1,04 à 1,17. Sur une
  machine, la requête suivante d'une conversation, que Latet lit pendant que le modèle répond à la
  dernière, prend de 1,03 à 1,04 fois plus de temps, et environ 30 ms de plus pour un résultat de
  1,1 Mo une fois qu'une valeur que le mode données strict masque a été montrée à la conversation.
  Une conversation reprise de 200 appels d'outils, à côté de 3 000 valeurs rendues, prend de 1,12 à
  1,16 fois plus de temps à sa première requête (de 1,20 à 1,33 une fois qu'une valeur que le mode
  données strict masque a été montrée à la conversation), et une réponse en flux environ 1,15 fois,
  pour les nombres de ses appels d'outils. Marquer les 200 valeurs d'une réponse prend environ 4 ms
  sur une machine (7 ms dans un coffre-fort qui en a déjà marqué 100 000) et 34 ms sur un serveur
  avec PostgreSQL ; les lectures de 100 000 valeurs marquées occupent environ 18 Mo de mémoire. La
  sortie JSON d'un outil que le mode données strict ou une règle de champ masque sort désormais
  telle que l'outil l'a écrite, avec ses espaces et ses retours à la ligne, plutôt que compacte,
  afin qu'elle sorte de la même façon avant et après que Latet rend une valeur, et que le cache du
  fournisseur tienne : une sortie indentée de 1,64 Mo sort à 1,65 Mo, là où, écrite compacte, elle
  sortait à 1,03 Mo, soit environ 60 % de tokens en plus.
- **Mise à jour.** Commencez une nouvelle conversation là où Latet a rendu des valeurs du mode données
  strict avant la mise à jour : elles n'ont pas de marque, et une conversation qui continue peut les
  envoyer en clair. Relancez aussi Claude Code : une session restée ouverte garde le plugin avec
  lequel elle a démarré, qui ne marque rien de ce que le texte d'une réponse vous montre à l'écran.
  Sur une machine, le coffre-fort gagne seulement une table, et
  `latet upgrade --to` revient à la 0.18 comme avant : une valeur oubliée là-bas perd aussi sa
  marque. Sur un serveur, les tables changent (migration
  022) : faites une copie de la base de données avec `pg_dump`, arrêtez toutes les instances,
  exécutez `latet server migrate` une fois avec la 0.19.0 et redémarrez-les toutes avec elle ; un
  serveur ne revient à la 0.18 qu'à partir de cette copie. Ce que la 0.18 gardait des textes qu'une
  conversation a envoyés ne nomme aucun fournisseur et est lu comme rien d'envoyé : par la passerelle,
  un tel texte est masqué à nouveau, et dans Claude Code par la passerelle du serveur, une
  conversation dont l'historique contient une valeur que Latet a apprise après l'envoi du texte
  s'arrête une fois, jusqu'à `/clear`. Voir [Exploitation du
  serveur](../concepts/server-operations/#mettre-à-jour-et-ajouter-des-instances).
- **Une conversation arrêtée à cause de son historique.** Le message qu'affiche Claude Code, et celui
  du tableau de bord, nomment désormais parmi les causes une conversation reprise avec une autre URL
  de base.
- **Une modification qui change l'ordre des règles de champ attend votre approbation quand elle
  masque moins un champ.** Latet masque un champ selon la première de vos règles de champ dont le
  nom correspond au champ, à son nom entier ou à sa dernière partie : avec `customer.*` au-dessus de
  `notes`, le champ `customer.notes` suit `customer.*`. Jusqu'à la 0.18.2, une modification n'était
  comparée qu'à la première règle de chaque nom : une règle déplacée au-dessus d'une autre qui nomme
  le même champ s'appliquait donc aussitôt, même quand les valeurs de ce champ partaient ensuite en
  clair (un type dont la politique est `allow`, ou `mask: false`), n'étaient plus masquées comme un
  secret ou l'étaient selon une politique moins stricte. Une règle ajoutée au-dessus de l'autre
  s'appliquait elle aussi aussitôt quand elle ne les masquait plus comme un secret, ou les masquait
  selon une politique moins stricte (une règle qui les laissait en clair attendait déjà votre
  approbation). Une telle modification attend désormais votre approbation, avec la raison
  `field rules: changed or removed`, comme toute autre modification qui réduit la protection.
- **Une règle de champ qui devient seulement secrète n'attend plus d'approbation.** Jusqu'à la
  0.18.2, une modification qui rend secrète une règle de champ d'un type dont la politique est
  `allow`, sans rien y changer d'autre, était prise pour une modification qui laisse plus en clair,
  et attendait une approbation. Avec Latet Enterprise, le plancher de l'entreprise rend une telle
  règle secrète là où elle peut nommer l'un des champs secrets de l'entreprise. De ce que vos
  politiques masquent, la règle ne laisse rien de plus en clair, et la modification s'applique
  désormais aussitôt.

## 0.18.2 (2026-12-17)

Latet 0.18.2 corrige deux façons dont une valeur pouvait arriver en clair au fournisseur. Les tables
d'un serveur restent les mêmes ([Exploitation du
serveur](../concepts/server-operations/#mettre-à-jour-et-ajouter-des-instances)).

- **Une valeur après une clé qu'une règle de champ nomme est lue, quelle que soit la façon dont elle
  est écrite.** Une paire `key=value` n'était lue que dans une suite de deux ou plus sur une ligne, et
  la vérification finale lisait les paires de la même façon : la sortie d'un outil qui ne contenait
  que `pin=580274`, sous une règle qui rend `pin` secret, partait en clair. Une clé que nomme l'une de
  vos règles de champ, secrète ou masquée, est désormais lue seule aussi, et dans les autres façons
  d'écrire une valeur après une clé, comme `pin = 580274`, `--pin 580274`, `pin: 580274` en début de
  ligne, `os.environ["PIN"] = "580274"`, `<pin>580274</pin>` ou du JSON écrit dans une chaîne ; la
  vérification finale lit les mêmes formes. Un texte de plus de 2 000 000 de caractères est lui aussi
  parcouru à la recherche de ces clés. Sous une règle secrète, du code qui utilise le nom du champ
  peut être lu comme sa valeur, comme `string;` dans la ligne `password: string;` : la page explique
  comment l'éviter. Voir [Règles de champ](../concepts/production-data/#règles-de-champ). Signalé par
  [@FusionOfFleshAndBone](https://github.com/FusionOfFleshAndBone).
- **Claude Code : le résumé d'une compaction est masqué.** Depuis Claude Code 2.1.350, le résumé que
  laisse une compaction se termine par le chemin de la transcription de la session, qui contient votre
  nom d'utilisateur sur l'ordinateur. Le plugin laissait passer ce résumé tel quel, comme texte du
  modèle : la vérification finale du daemon arrêtait alors le tour qui suit `/compact` (dans une
  session interactive, chaque tour suivant jusqu'à `/clear`), et une deuxième compaction, qui envoie
  l'historique dans une requête à part, envoyait le nom d'utilisateur en clair au fournisseur. Le
  plugin masque désormais le résumé comme il masque le reste d'une requête, et le retient quand le
  daemon ne peut pas le masquer.

## 0.18.1 (2026-12-14)

Latet 0.18.1 fait de nouveau fonctionner Codex à partir de la 0.174, et corrige ce que la 0.18.0 a
ajouté : la vérification des valeurs factices restées dans une réponse, et ce que garde une approbation
de l'entreprise. Les tables d'un serveur restent les mêmes
([Exploitation du serveur](../concepts/server-operations/#mettre-à-jour-et-ajouter-des-instances)).

- **Codex fonctionne de nouveau à travers Latet à partir de la 0.174.** Latet refusait chaque question
  que Codex envoyait à un modèle depuis la 0.174.0, la version du 04/12/2026, à cause de deux en-têtes
  qu'il ne connaissait pas : `x-codex-exclude` et `x-codex-exclude-stream-fields`, par lesquels Codex
  demande au fournisseur de laisser certains champs hors de sa réponse. Latet retire désormais les deux,
  et les compte dans le tableau de bord comme les autres en-têtes qu'il retire : le fournisseur envoie
  ainsi la réponse entière, celle que Latet lit et vérifie.
- **Un élément d'une réponse sans identifiant est vérifié comme les autres.** Sur l'API Responses, celle
  de Codex, un fournisseur donne un identifiant à chaque élément de sa réponse, un message ou un appel
  d'outil. Certains fournisseurs compatibles OpenAI n'en donnent pas, ou en donnent un vide, et Latet ne
  distinguait pas deux éléments de ce genre : après un élément envoyé par morceaux, un élément envoyé en
  entier sortait sans vérification, de même qu'un message donné seulement à la fin de la réponse. Un
  endroit de cet élément où une valeur factice a pu rester n'était pas signalé, et avec
  `leftovers: hold` un appel d'outil avec un tel endroit atteignait l'agent, et la réponse n'échouait
  qu'ensuite. Ce qui pouvait rester était une valeur factice, donc une valeur fausse, jamais une vraie.
  Latet distingue désormais ces éléments par leur place dans la réponse et par ce qu'ils disent. Avec
  `hold`, dans une conversation qui contient une valeur factice, un élément d'une réponse en streaming
  sans identifiant ni place (`output_index`) arrête la réponse, car Latet ne peut pas le vérifier : avec
  un fournisseur qui ne donne ni l'un ni l'autre, chaque réponse de ce genre s'arrête, et la règle à
  choisir est `report`. Les arguments qu'un appel d'outil donne en entier à sa fin sont désormais
  vérifiés aussi quand ils diffèrent de ceux envoyés par morceaux, avec ou sans identifiant :
  auparavant, ils sortaient sans vérification. Voir [Bloquer un appel
  d'outil](../concepts/restoring-answers/#bloquer-un-appel-doutil).
- **Codex sur un WebSocket : les tours qui échouent ou sont bloqués.** Un tour qui échouait au milieu
  des arguments d'un appel d'outil passait pour propre, alors que Latet ne pouvait pas vérifier ces
  arguments interrompus : avec `leftovers: report`, la valeur par défaut, il est désormais signalé
  `not-checked`. Aucun de ces arguments n'avait atteint l'agent, car Latet les retient jusqu'à ce qu'ils
  soient complets. Le tour suivant de la même connexion pouvait ensuite être arrêté à sa fin, à cause de
  l'appel que le tour échoué avait laissé ouvert : rien d'un tour échoué ne passe plus au suivant. Un
  tour que `leftovers: hold` arrêtait à son dernier événement comptait pour deux échanges dans les
  métriques d'un serveur (`latet_agent_exchanges_total`) ; il compte désormais pour un seul.
- **Le tableau de bord donne les deux raisons pour lesquelles une réponse n'a pas encore pu être
  vérifiée.** La carte d'une réponse arrêtée pour cela ne nommait qu'une mise à niveau, tant qu'un
  serveur crée encore les clés de son coffre-fort. Elle nomme aussi la base de données du coffre-fort
  qui ne répond pas, et dit quand réessayer est utile.
- **Ce que garde une approbation ne dit plus combien de personnes ont envoyé la partie, avec Latet
  Enterprise.** Depuis la 0.18.0, une approbation de l'entreprise garde, scellé, ce que sa décision a
  examiné, et la longueur du texte scellé disait à qui peut lire la base de données combien de personnes
  environ avaient envoyé la nouvelle partie. Toutes occupent désormais la même taille, 256 Kio : environ
  134 Mio pour 512 approbations, le maximum en vigueur à la fois dans une entreprise (une approbation
  terminée ou révoquée garde sa place 30 jours de plus). Une approbation accordée par la 0.18.0
  fonctionne comme avant, et prend cette taille au prochain renouvellement par l'équipe de sécurité. Une
  instance de la 0.18.0 ne peut pas renouveler une approbation accordée ou renouvelée par la 0.18.1
  (`not-renewable`) : démarrez chaque instance avec la 0.18.1. Renouveler une approbation supprimée
  depuis la lecture de la liste répond désormais qu'elle n'existe plus (404), et non qu'elle ne peut pas
  être renouvelée (409). Voir [Approbations
  centralisées](../enterprise/approvals/#nouveau-dans-les-requêtes).
- **Sur un serveur, une petite conversation avec des nombres du mode données strict n'attend personne.**
  Après un changement de ses valeurs, ses réponses attendaient derrière les longues réponses d'autres
  personnes. Elles sont désormais vérifiées aussitôt, comme celles de toute autre petite conversation.

## 0.18.0 (2026-12-12)

Latet 0.18.0 remet en place les valeurs factices qu'un modèle a réécrites, sur chaque chemin, et signale
où il a pu en rester une. Une application écrite pour la 0.17 (un nœud n8n de la version 1,
`latet-client` 0.1.0) reçoit la restauration de la 0.17, les valeurs factices telles qu'elles ont été
données et rien de plus, tant que sa clé ne vérifie pas chaque restauration
(`latet server keys check-every-unmask`) ou qu'elle ne passe pas à un client qui demande la
vérification.

- **Les valeurs factices qu'un modèle a réécrites reviennent, ou sont signalées.** Un modèle qui a reçu
  des valeurs factices ne les écrit pas toujours telles qu'il les a reçues : il regroupe un IBAN
  autrement, retire l'indicatif international d'un numéro de téléphone, appelle une personne par son
  seul prénom. Latet ne remettait une valeur factice en place que là où la réponse la contenait telle
  qu'elle avait été donnée, si bien que les autres restaient dans la réponse, où un client ou un
  fichier pouvait les recevoir : une valeur fausse, jamais une fuite, puisque la vraie valeur n'a
  jamais atteint le modèle. Latet remet maintenant une telle valeur factice en place là où c'est sûr,
  dans la présentation que le modèle a choisie, dans la conversation d'un agent (par la passerelle et
  par le plugin de Claude Code) et dans une restauration vérifiée de l'API pour les applications, et
  signale chaque endroit où une valeur factice a pu rester, avec un seul motif (`ambiguous`,
  `name-part`, `digits`, `number`, `accents`, `translated` ou `not-checked`), jamais avec le texte qui
  s'y trouve. Reviennent aussi un prénom ou un nom seul, une initiale avec le nom, et les codes et
  montants du mode données strict, là où la conversation, ou le `shown` de la restauration, contient
  cette valeur factice. Ce qui n'est pas détecté : une paraphrase, un surnom, un nombre écrit en
  lettres, un nom dans un autre alphabet, une ville nommée dans une autre langue hors d'un tableau de
  trois villes, et un nombre que le modèle a calculé à partir de valeurs factices. Voir
  [Restaurer les réponses](../concepts/restoring-answers/), qui donne le tableau de chaque cas sur
  chaque chemin.
- **L'API pour les applications : une restauration vérifiée, demandée ou réglée pour une clé.** Une
  restauration est vérifiée quand elle envoie `"check": true` ou `shown` (le texte masqué que le modèle
  a reçu pour chaque texte), ou quand sa clé vérifie chaque restauration ; toute autre est restaurée
  exactement comme la 0.17 le faisait, à la même vitesse, et ne rend que son texte et `restored`. Une
  restauration vérifiée rend `unrestored` (les endroits où une valeur factice a pu rester),
  `restored_parts` (chaque endroit où une partie du nom d'une personne est revenue seule) et, avec
  `shown`, `shown_mismatch` (un texte qui contient une valeur factice entière que son entrée ne contient
  pas, la seule manière dont une entrée erronée se voit : chaque entrée doit être le texte masqué de son
  propre texte, sinon une réponse qui appelle un client par son seul prénom peut recevoir le prénom
  d'un autre client). Sans `shown`, la plupart des IBAN et des numéros de carte reviennent d'une autre
  présentation, un numéro de téléphone, un numéro de TVA ou un numéro d'identité jamais, et un nom
  seulement entier. Une restauration vérifiée prend plus de temps : avec une clé de 200 000 valeurs,
  1 278 lignes de journal par seconde contre 2 775 pour une restauration non vérifiée, et un appel de
  100 réponses avec leurs prompts comme `shown` en 362 ms. Un appel de 1 000 réponses ordinaires est
  vérifié en entier, envoyées seules ou avec leurs prompts ; au-delà de ce qu'un appel consulte, les
  textes qui restent sont `not-checked`, jamais ceux lus avant.
  `latet server keys check-every-unmask KEY on` vérifie chaque restauration d'une clé sans changer
  l'application, qui ne lit toujours que le texte et `restored` ; `keys list` signale une telle clé, et
  `key.updated` inscrit le changement. `apps.unmasked` dans le journal d'administration ajoute, pour
  une restauration vérifiée, les textes envoyés avec `shown`, les valeurs restaurées depuis une autre
  présentation (`loose`), les parties de noms restaurées seules, les endroits listés, les textes
  `not-checked` et ceux avec `shown_mismatch`. Voir
  [La réponse d'un modèle](../applications/#la-réponse-dun-modèle).
- **Les agents : signalé, et bloqué si vous le choisissez.** Dans la conversation d'un agent, un
  endroit où une valeur factice a pu rester donne à l'échange le marqueur *Valeur factice peut-être
  restée*, par lequel **En direct** filtre, et l'échange marque chaque endroit dans la réponse avec son
  motif ; le SIEM de Latet Enterprise reçoit les endroits comptés par motif (`leftovers`) et un
  événement `leftover` pour une entrée d'outil du plugin de Claude Code. Les règles sont pensées pour
  ce qu'écrivent les agents : les derniers chiffres d'une valeur factice sont signalés à partir de
  six, ou de quatre pour un numéro de carte, un IBAN ou un numéro de téléphone de la même requête après
  un masque (`**** 4821`) ou des mots comme `se terminant par`, dans les cinq langues. Une réponse que
  Latet n'a pas pu lire, dans une conversation qui contient une valeur factice, est signalée
  `not-checked`, jamais transmise comme propre. La nouvelle règle `leftovers: hold` (par défaut
  `report`) arrête aussi, avant qu'il s'exécute, un appel d'outil avec un endroit ou dont la
  vérification n'a pas pu se faire, et une réponse, ou le reste d'une réponse, que Latet n'a pas pu
  lire : Claude Code avec le plugin refuse l'appel avec les mots de Latet, et le modèle les lit ; Codex
  montre le tour comme échoué et ne réessaie pas ; les autres protocoles terminent la réponse par une
  erreur qui porte les mots. Les appels de la même réponse terminés avant celui qui est bloqué ont déjà
  atteint l'agent. La prose n'est jamais bloquée. Elle se règle dans la page **Règles** du tableau de
  bord ou dans `config.yaml`, pour un projet (le `latet.yaml` d'un dépôt ne peut que bloquer), dans un
  fichier de règles, et avec Latet Enterprise dans une directive d'entreprise qui la verrouille. Voir
  [Bloquer un appel d'outil](../concepts/restoring-answers/#bloquer-un-appel-doutil).
- **Un nombre dans le JSON d'un appel d'outil reste la valeur factice, et il est signalé.** Une valeur
  factice que le modèle a écrite comme nombre JSON dans les arguments d'un appel d'outil revenait comme
  sa valeur par la passerelle, qui renvoyait ensuite cette valeur en clair au fournisseur avec la
  requête suivante, car Latet ne reconnaît un appel d'outil qui revient que par ses chaînes. Un tel
  nombre reste maintenant la valeur factice et il est signalé (bloqué avec `hold`), sur la passerelle et
  dans une entrée d'outil de Claude Code, où le plugin le passait à l'outil sans le vérifier. Un outil
  qui prend des montants ou des numéros de téléphone comme nombres JSON reçoit la valeur factice ; un
  montant du mode données strict revient toujours par sa valeur à l'intérieur d'une chaîne.
- **Un mot ordinaire n'est plus restauré comme un nom.** Une partie de la valeur factice d'une personne
  revenait partout où elle figurait comme mot : avec `Marco Rossi` masqué en `Luca Gentile`, une
  réponse qui commençait par `Gentile cliente` revenait `Rossi cliente`, et dans une conversation
  `the Green button` pouvait prendre un vrai nom de famille. Une partie qui est un mot ordinaire des
  cinq langues ne revient plus qu'à l'intérieur de la valeur factice entière ; seule, elle reste telle
  qu'elle est écrite, signalée `name-part` là où cette personne est dans le périmètre.
- **Un prénom que deux personnes partagent reste la valeur factice.** Là où deux personnes montrées à
  la conversation d'un agent ont des valeurs factices qui partagent une partie du nom (deux valeurs
  factices prénommées Marco), cette partie, employée seule dans la réponse du modèle, revenait comme
  l'une des deux, celle qui venait en premier. Elle reste maintenant telle que le modèle l'a écrite, et
  elle est signalée `ambiguous` ; chaque nom complet revient toujours.
- **Le domaine d'une adresse factice, écrit seul, revient dans une conversation.** La conversation
  d'un agent à qui `marco.rossi@acme.it` avait été montré laissait le domaine de sa valeur factice,
  écrit seul (`voir margie-6e5a.example`), comme valeur factice, sans rien dire, là où l'API pour les
  applications remettait `acme.it`. Il revient maintenant, par la passerelle et dans le plugin ; là où
  le stockage d'un serveur ne sait pas encore dire quel domaine une adresse a appris au coffre-fort, les
  réponses de cette conversation sont signalées `not-checked` jusqu'à ce qu'il le sache.
- **Des listes de noms factices plus grandes.** La valeur factice d'une personne est tirée de 753
  prénoms et 8 135 noms de famille italiens (de Wikidata), et de 10 000 prénoms et 10 000 noms de
  famille anglais (de la Social Security Administration américaine et du recensement américain de
  2010), là où un coffre-fort de nombreuses personnes tirait encore et encore les mêmes quelques noms.
  Un nom qui est un mot fréquent, un mois ou un jour de la semaine des cinq langues, un mot technique
  courant, ou un nom commun ou un adjectif des cinq langues est écarté, si bien qu'aucune partie d'une
  nouvelle valeur factice n'est un mot ordinaire. Les valeurs factices qu'un coffre-fort contient
  restent. Les sources sont citées dans `THIRD_PARTY_NOTICES.md`.
- **Les personnes du tutoriel ont des noms simples**, les mêmes à chaque exécution et à chaque
  Recommencer (Laura Bennett, `laura.bennett@...`).
- **`latet-client` 0.2.0 et les nœuds n8n 1.1.0.** `latet.unmask(texts, shown=...)` demande au serveur
  de vérifier chaque texte, envoie les textes masqués (`shown` toujours nommé), et `UnmaskResult` gagne
  `unrestored`, une liste de `Unrestored(type, entity_class, start, end, reason)` (`None` d'un serveur
  antérieur à la 0.18.0, qui ne vérifie rien), `restored_parts` et `shown_mismatch`. `unmask_runnable`
  prend `{"text": réponse, "shown": prompt}`, le prompt une chaîne, la valeur d'un modèle de prompt ou
  un message, et avec `result=True` renvoie l'`UnmaskResult` entier ([RAG](../applications/rag/)). Un
  dictionnaire ou un ensemble donné comme textes est refusé (`TypeError`), car son ordre n'est pas
  celui des résultats ; `forget` prend toujours un ensemble, ou les clés d'un dictionnaire, comme la
  0.1.0. Les nœuds n8n ajoutent la version 2 du nœud, que reçoit chaque
  nouveau nœud : Unmask demande la vérification, prend un Masked Text et envoie un élément qui peut
  contenir une valeur factice vers une seconde sortie, Needs Review, ou le marque, ou arrête le
  workflow (If a Fake May Be Left) ; il refuse un Masked Text qui lit un autre élément (`.first()`,
  `.last()`, tout `.all(` d'un autre nœud) sauf si One Masked Text for All Items est activée, envoie vers Needs Review les éléments
  aux textes différents qui partagent un même Masked Text (`sharedMaskedText`), compte les parties de
  noms restaurées seules (`restoredParts`, et A Name Used Alone pour les faire relire), et envoie 100
  éléments par appel si Batch Size n'est pas défini. Unmask dans la version 2 du nœud demande Latet
  0.18.0 ou plus récent ; les nœuds de la version 1 fonctionnent comme avant, sauf la correction de
  Continue On Fail, qui rend un élément en échec avec `error` seul dans chaque opération
  ([n8n](../applications/n8n/), qui dit aussi où sont conservées les valeurs factices).
- **Un serveur : les tables changent.** La migration 020 ajoute une table pour les clés compactes des
  coffres-forts, les hachages à clé des lettres et chiffres d'une valeur factice et de sa valeur, du
  numéro national d'un téléphone et des mots des valeurs factices des personnes, chacun avec son
  empreinte ([ce que le serveur conserve](../concepts/server/#ce-que-le-serveur-conserve)), et
  construit en s'exécutant un index des entrées de chaque coffre-fort par type : environ 5 s pour 2
  millions d'entrées, 10 à 25 s pour 10 millions, 1 à 2 minutes sur des disques lents. La migration 021
  ajoute à chaque clé d'API le réglage `check_every_unmask`, désactivé. La migration 704 ajoute une
  colonne où chaque approbation de l'entreprise garde, scellé et à part de l'approbation, ce que sa
  décision a examiné : un renouvellement le lit, une lecture des approbations jamais. Chaque serveur
  l'applique, avec ou sans licence. Faites une copie de la base avec
  `pg_dump`, arrêtez chaque instance, lancez une fois `latet server migrate` avec la 0.18.0 et
  démarrez-les toutes avec elle
  ([Exploitation du serveur](../concepts/server-operations/#mettre-à-jour-et-ajouter-des-instances)) :
  une instance d'une version antérieure n'écrit pas de clés compactes pour les valeurs qu'elle garde,
  et n'en retire aucune pour les valeurs factices qu'elle oublie ou redonne. Après le démarrage, les
  clés compactes de chaque coffre-fort sont créées une fois, en arrière-plan ; tant que celles d'une
  clé ne sont pas créées, chaque texte que sa restauration vérifie reçoit `not-checked` ; et tant que
  celles d'un coffre-fort ne sont pas créées, chaque réponse d'une conversation d'un agent de cet espace
  qui contient une valeur factice d'un numéro de téléphone, d'un IBAN, d'une carte, d'un numéro de TVA
  ou d'une pièce d'identité est signalée `not-checked`, et arrêtée avec `leftovers: hold`. Une instance
  les crée un coffre-fort à la fois, celui d'une personne en attente avant celui d'une clé d'API en
  attente (une tâche déjà lancée finit d'abord) : posez une règle
  `hold` verrouillée une fois les premières créées, ou attendez-vous à ces arrêts entre-temps. Les
  empreintes
  des clés compactes comptent dans les 16 777 216 empreintes d'un index (un numéro de téléphone jusqu'à
  quatre, un IBAN ou un numéro de carte deux, une personne deux ou trois) ; un coffre-fort dont les mots
  tiennent et dont les clés compactes ne tiennent pas garde un index de ses mots, et cherche ses clés
  compactes dans PostgreSQL. Une base qui a exécuté la migration 020 d'une version du dépôt construite
  avant cette version doit être recréée : cette migration a changé. Une valeur factice retirée avant la
  0.18.0 (sa valeur oubliée, ou la valeur factice redonnée) n'a pas de clés compactes, si bien qu'une
  valeur factice tirée plus tard peut avoir les mêmes lettres et chiffres. Écrite telle qu'elle était,
  l'ancienne valeur factice n'est jamais restaurée ; regroupée autrement, dans un ancien texte, elle
  pourrait revenir comme la valeur de la valeur factice plus récente. Il faut pour cela un IBAN ou un
  numéro de carte d'au moins 12 caractères tirés que partage sa valeur factice plus récente, avec
  une probabilité proche d'une sur 10<sup>12</sup>, ou une valeur factice plus récente que contient le
  `shown` de l'appel : c'est le risque qui reste.
- **Ce que cela coûte à un agent.** Restaurer une réponse en streaming prend autant de temps qu'avec la
  0.17 (1,01 fois, une conversation de 1 000 valeurs, dont 300 numéros de téléphone, IBAN, numéros de
  carte et numéros d'identité). Plus lent : la première fois que les valeurs factices de ces types
  d'une conversation sont jugées, environ 15 ms pour 300 nouvelles, dont environ 6 ms pour lire chaque
  numéro de téléphone une fois dans chaque processus ; quand le coffre-fort a changé entre une requête
  et sa réponse, les restaurations sont refaites, si bien que le streaming de cette réponse prend 1,1
  fois le temps d'avant, la restauration du plugin 1,45 fois, et l'étape de la requête qui les prépare
  environ 30 ms de plus à 1 000 valeurs. Une conversation de 1 000 valeurs garde environ 3,9 Mo de
  restaurations en mémoire, pour 16 conversations au plus hors d'un serveur. Vérifier chaque réponse
  pour trouver les endroits où une valeur factice a pu rester, ce qui se fait par défaut, ajoute
  environ 2,4 ms pour chaque tranche de 10 Ko de réponse : avec la vérification, une réponse en
  streaming prend 1,26 fois le temps qu'elle prenait avec la 0.17, et la restauration du plugin 2,25
  fois.
- **L'équipe de sécurité renouvelle les approbations de l'entreprise, avec Latet Enterprise.** Une
  approbation d'une nouveauté dure 90 jours, et personne ne pouvait la renouveler : à son dernier
  jour, chaque partie très utilisée arrêtait tout le monde à la fois jusqu'à ce qu'une nouvelle
  carte soit décidée. *Renouveler*, dans *Approuvé par l'équipe de sécurité*, accorde désormais de
  nouveau une approbation en vigueur pour 90 jours à partir de ce moment, comme on accorde une
  approbation : par une personne du rôle Sécurité, tant que les approbations centralisées sont
  activées, et selon la règle des demandeurs. Un renouvellement est examiné deux fois selon cette
  règle et doit passer les deux examens : d'après ce que l'approbation a gardé de sa décision (qui
  avait envoyé la partie, et qui contrôlait alors chaque clé d'API parmi eux), et selon l'état
  actuel des choses. Une approbation accordée par la 0.17.0 ou une version antérieure n'en a rien
  gardé, pas plus qu'une dont la partie a été envoyée par un millier de personnes ou plus : personne
  ne la renouvelle (`not-renewable`), et une fois qu'elle a pris fin, la requête suivante qui porte
  ce qu'elle laissait passer ouvre une nouvelle carte. La liste marque chaque approbation qui prend
  fin dans les 7 jours et indique combien il y en a. Un renouvellement figure dans le journal
  d'administration comme `approval.new_part`, avec la décision `renew`. Le renouvellement par une
  personne de sa propre approbation d'une nouveauté est désormais refusé si l'approbation a été
  révoquée entre-temps, comme celui de l'équipe de sécurité : auparavant, il prolongeait
  l'approbation révoquée. Voir [Approbations
  centralisées](../enterprise/approvals/#nouveau-dans-les-requêtes).
- **Les clés que personne ne contrôle comptent ensemble pour une seule personne, avec Latet
  Enterprise.** Avec les approbations centralisées, une personne de l'équipe de sécurité qui a
  envoyé une nouveauté ne l'approuve pour tout le monde que si deux autres personnes l'ont envoyée
  aussi. L'administration pouvait créer des clés d'API que personne ne contrôle et en distribuer les
  jetons : une personne de l'équipe de sécurité qui détenait les jetons de deux telles clés comptait
  pour trois personnes, et approuvait seule ce qu'elle avait envoyé. Les clés d'API que personne ne
  contrôle maintenant ni ne contrôlait quand elles ont envoyé la partie, et les personnes supprimées
  depuis, comptent désormais toutes ensemble pour une seule autre personne, quel que soit leur
  nombre. Voir [Qui peut décider](../enterprise/approvals/#qui-peut-décider).
- **Une carte dont personne ne décide prend fin après 30 jours.** Une carte d'une nouveauté
  attendait qu'on en décide ou qu'une plus récente la fasse sortir : une carte de l'entreprise non
  décidée gardait le texte de la personne qui l'avait envoyée, et l'une des 512 places de
  l'entreprise, longtemps après la dernière requête qui la portait, et sur un ordinateur `latet
  doctor` continuait d'avertir. Une carte prend désormais fin d'elle-même 30 jours après son
  ouverture, qu'elle soit celle d'une personne, d'une clé d'API ou de l'entreprise, sans rien
  approuver : la requête suivante qui porte ce qu'elle contenait ouvre une nouvelle carte, l'une des
  12 de l'heure. Une carte plus ancienne prend fin à la mise à jour. Les 30 jours d'une carte, ceux
  d'une partie refusée et ceux du registre de qui a envoyé chaque nouveauté se comptent en temps
  écoulé, si bien qu'aucun ne prend fin une heure trop tôt ou trop tard au changement d'heure. Voir
  [Approuver ce qui est
  nouveau](../getting-started/upgrading-to-0-11/#approuver-ce-qui-est-nouveau).
- **12 nouvelles cartes par heure sur toutes les instances d'un serveur ensemble.** Une personne ou
  une clé d'API ouvre au plus 12 nouvelles cartes par heure, mais chaque instance d'un serveur
  comptait les siennes : des cartes refusées sur une instance, un redémarrage ou un espace fermé
  faute d'activité permettaient d'en ouvrir 12 de plus dans la même heure. Le compte est désormais
  unique pour tout le serveur, tenu dans Valkey sous un hachage à clé qui ne nomme personne. Quand
  Valkey ne répond pas dans la demi-seconde, chaque instance compte seule pendant les 30 secondes
  suivantes, comme le font les limites de tentatives de connexion.
- **L'approbation d'une clé d'API désactivée se révoque sans réactiver la clé.** `latet server
  new-parts revoke` refusait l'approbation d'une clé désactivée tant que la clé n'était pas
  réactivée, et dès ce moment l'approbation laissait passer ses requêtes jusqu'à ce qu'elle soit
  révoquée. Elle la révoque désormais pendant que la clé reste désactivée. Désactiver une clé laisse
  toujours ses approbations telles qu'elles sont. Voir [Administration du
  serveur](../reference/server-administration/#les-nouveautés-dune-clé-dapi).
- **Un groupe que SCIM envoie se désigne par son ID, avec Latet Enterprise.** Un jeton SCIM nomme
  ses groupes comme il veut, y compris d'après l'e-mail ou le nom d'une personne. Un jeton qui avait
  déplacé l'e-mail d'Alice pouvait donner ce nom à un groupe à lui, et `latet server roles grant
  alice.rossi@acme.com admin` donnait alors le rôle à ce groupe. `latet server roles` et `latet
  server controllers` n'acceptent plus un groupe envoyé par SCIM que par son ID (`latet server
  groups list` l'affiche), et refusent son nom ; un groupe créé à la main ou pour les réglages de
  connexion se désigne toujours par son nom. Un nom qui a la forme de l'ID d'une personne (`u_…`) ne
  désigne que cette personne, et aucun groupe ne peut le prendre : la modification de SCIM est
  refusée, de même que le prochain enregistrement de réglages de connexion qui associent un groupe
  du fournisseur à un tel groupe. Tout `latet` antérieur à la 0.18.0 trouve un tel groupe par son
  nom sur l'ordinateur de l'administrateur, où le serveur ne peut pas le refuser : mettez à jour
  `latet` sur les ordinateurs d'où les administrateurs l'utilisent. Voir [Connexion, groupes et
  rôles](../enterprise/sign-in/#le-premier-administrateur).
- **Le contrôle quotidien des nouvelles versions d'agents ouvre des issues.** Le contrôle qui fait
  passer chaque jour les dernières versions de Claude Code et de Codex par Latet échouait de la même
  façon sur toute nouveauté, et seul l'e-mail d'une exécution en échec prévenait quelqu'un. Il
  classe désormais ce qu'il trouve en trois : ce qui arrête une personne (un refus, un agent qui a
  planté ou s'est bloqué, et, sur une version publiée, une nouveauté qui attend une approbation), ce
  que le contrôle n'a pas pu voir, et les nouveautés d'une version pas encore publiée ; les deux
  premiers font échouer l'exécution, les nouveautés non. En plus du corps de chaque requête, il en
  lit la méthode, le chemin, les paramètres d'URL et les en-têtes, comme le fait la passerelle. Un
  second job, qui n'exécute aucun code des agents, ouvre une issue GitHub étiquetée `agent-drift`
  pour chaque famille d'agents qui casse, la commente quand cela change et la ferme quand la famille
  fonctionne de nouveau, et une pour les nouveautés, chaque nouveau nom signalé une fois ; les
  nouvelles issues sont assignées au compte que nomme la variable du dépôt `AGENT_DRIFT_ASSIGNEE`.
- **Les versions se construisent sans cache.** La publication et le site de la documentation ne
  restaurent aucun cache, et chaque action de la publication et du contrôle quotidien s'exécute par
  son commit, afin que rien de ce que le contrôle quotidien exécute ne puisse atteindre ce qu'une
  version construit.

## 0.17.0 (2026-12-06)

- **Qui a envoyé une nouveauté est noté pendant 30 jours, avec Latet Enterprise.** Avec les
  approbations centralisées, une personne de l'équipe de sécurité qui a envoyé une nouveauté ne
  l'approuve pour tout le monde que si deux autres personnes l'ont aussi envoyée. Latet comptait les
  demandeurs d'une partie à partir de ce qu'il gardait de la partie : une personne dont la carte
  avait été refusée ou écartée comme sa plus ancienne, ou dont la requête avait été refusée avant
  qu'une carte ne s'ouvre, n'était pas comptée, si bien qu'une personne de l'équipe de sécurité
  pouvait approuver seule ce qu'elle avait envoyé. Latet Enterprise tient désormais un registre de
  qui a envoyé chaque nouveauté, que la règle lit, pendant 30 jours après la dernière de leurs
  requêtes que Latet a retenue pour elle ou laissée passer par une approbation valable pour eux
  seuls, quel que soit le sort de leur carte. Le registre ne garde aucune valeur ni aucun nom de
  champ, seulement leurs hachages à clé, et personne ne le voit. Pour une clé d'API, il garde aussi
  qui la contrôlait alors : pour ces personnes, la clé reste la leur quand elles décident, même
  après qu'elles ont cessé de la contrôler ou si la clé est supprimée, et une clé que plus personne
  ne contrôle compte parmi les autres comme celles qui la contrôlaient alors. Quelqu'un dont les
  requêtes portent plus de 1 024 nouveautés différentes en 30 jours compte, pour chacune au-delà,
  comme ayant envoyé toutes les valeurs de son champ, et au-delà de 1 024 champs aussi comme ayant
  envoyé toutes les nouveautés, jusqu'à 30 jours après la dernière de ces requêtes : son registre se
  ferme, et le journal d'administration l'indique (`approval.new_part.met_full`). Un champ ou un
  registre fermé sert seulement à trouver la personne qui décide parmi les demandeurs d'une partie :
  il ne fait jamais de quiconque l'une des deux autres personnes pour une partie qu'il n'a pas
  envoyée. L'administration rouvre un registre qui s'est fermé ou qui a atteint un plafond avec
  `latet server approvals reopen PERSON_OR_KEY`, et chaque réouverture figure dans le journal
  d'administration (`approval.new_part.met_reopened`) : un registre fermé prend fin dans les 25
  heures, et les deux plafonds comptent de nouveau les nouveautés et les champs envoyés depuis la
  réouverture, y compris les anciens envoyés de nouveau, tandis que ce qui a été envoyé avant compte
  encore jusqu'à son expiration. Les tables d'un serveur changent, avec ou sans licence : faites une
  copie de la base de données avec `pg_dump`, arrêtez chaque instance, lancez une fois
  `latet server migrate` avec la 0.17.0 et démarrez-les toutes avec elle
  ([Exploitation du serveur](../concepts/server-operations/#mettre-à-jour-et-ajouter-des-instances)).
  Voir [Approbations centralisées](../enterprise/approvals/#qui-peut-décider).

## 0.16.1 (2026-12-03)

- **Claude Code et Codex derrière une passerelle qui propose le modèle d'un autre fournisseur.** Une
  passerelle comme free-claude-code, qui propose à un agent le modèle d'un fournisseur compatible
  OpenAI (NVIDIA NIM, Mistral, un serveur qui fait tourner vLLM ou llama.cpp), transmet tel quel
  l'identifiant que ce fournisseur a donné à chaque appel d'outil. Latet ne connaissait ces
  identifiants (`chatcmpl-tool-…`, `functions.Bash:0`, les neuf lettres et chiffres de Mistral, les 32
  de llama.cpp) que sur Chat Completions : dès que le modèle avait appelé un outil, chaque requête
  suivante de la session était refusée (`request body refused (correlation identifier)`), et aucune
  exception de requête ne pouvait la laisser passer. Ils passent désormais aussi sur les protocoles de
  Claude Code et de Codex, et celui de Kimi K2 aussi sur le protocole de Gemini CLI, lus et vérifiés
  comme avant. L'identifiant propre de la passerelle (`tool_` et un UUID), qu'elle donne à un appel
  quand le fournisseur n'en donne pas, ou en donne un déjà utilisé, passe aussi : il attendait une
  approbation avec `ask` et était refusé avec `refuse`.

## 0.16.0 (2026-12-02)

Latet 0.16.0 retient une requête qui porte quelque chose que Latet ne connaît pas encore jusqu'à ce que vous
l'approuviez dans le tableau de bord, et la mise à jour fait passer chaque installation à cette nouvelle valeur par
défaut : lisez **Mettre à jour vers la 0.16.0**, le premier point de cette liste, avant de mettre à jour.

- **Mettre à jour vers la 0.16.0.**
  - **Les nouveaux membres et les nouvelles valeurs attendent votre approbation : chaque installation sur `check` passe
    à `ask`.** La nouvelle valeur par défaut, `unknown_members: ask`, retient une requête qui porte quelque chose que
    Latet ne connaît pas encore jusqu'à ce que vous l'approuviez. La mise à jour fait passer à `ask` chaque ensemble de
    réglages sur `check`, sur un ordinateur comme sur un serveur, sans approbation, puisqu'un `check` que vous avez
    choisi et la valeur par défaut de la 0.15 sont identiques ; un ensemble sur `refuse` le garde. La première fois
    qu'un agent envoie quelque chose de nouveau (une nouvelle valeur comme un effort, un identifiant d'une forme
    nouvelle, un nouveau modèle, un champ qu'aucun profil de requête ne nomme, les nouveaux champs de texte de Claude
    Code compris), sa requête attend, l'agent dit que rien n'a été envoyé et où regarder, et sa carte attend sur
    **Approbations**. Pour que les nouveaux membres et les nouvelles valeurs passent une fois vérifiés, comme dans la
    0.15, indiquez `unknown_members: check`, dans `config.yaml` ou sous *Nouveaux membres des requêtes* sur la page
    **Règles** : une modification qui réduit la protection, et qui attend votre approbation. Un `config.yaml` écrit
    hors de Latet (un modèle, un fichier qu'un conteneur monte) qui indique `check` indique aussi
    `settings_revision: 1`, sinon Latet le fait passer à `ask` au démarrage. `latet doctor` le dit une fois après la
    mise à jour.
  - **Un serveur : les tables changent.** La 0.16.0 ajoute les tables des cartes et des approbations : faites une copie
    de la base de données avec `pg_dump`, arrêtez chaque instance, lancez une fois `latet server migrate` avec la 0.16.0
    et démarrez-les toutes avec elle ([Exploitation du serveur](../concepts/server-operations/#mettre-à-jour-et-ajouter-des-instances)).
    `latet server status` signale chaque instance d'une version antérieure, qui ne sait pas lire `ask` : arrêtez-la et
    démarrez-la avec la 0.16.0. Le premier démarrage écrit une entrée `setting.defaulted` dans le journal
    d'administration, avec la valeur `ask`. Chaque personne décide des cartes de ses propres requêtes dans son tableau
    de bord ; celles d'une clé d'API vont aux personnes qui la contrôlent, ou à l'administration
    (`latet server new-parts`).
  - **Avec Latet Enterprise et les approbations centralisées, les cartes vont à l'équipe de sécurité,** valeurs
    comprises : l'équipe de sécurité voit ce que les requêtes portaient, le nom d'un nouveau modèle par exemple, avec
    les garanties des textes du Relecteur en direct. Prévenez d'abord les personnes : chacune en est informée dans son
    tableau de bord ([Approbations centralisées](../enterprise/approvals/#nouveau-dans-les-requêtes)).
  - **`refuse` refuse désormais les nouveaux champs de texte de Claude Code.** Sous `unknown_members: refuse`, un champ
    de texte qu'aucun profil de requête ne nomme sur une requête que Latet ne fait que vérifier (Claude Code, Bedrock,
    Vertex), qui passait une fois vérifié dans la 0.15, est refusé, pour que `refuse` ne laisse rien passer de ce que
    `ask` arrête. Une entreprise sur `refuse` perd Claude Code à son prochain nouveau champ de texte jusqu'à ce qu'une
    version de Latet le nomme : indiquez `ask` pour approuver plutôt de tels champs.
  - **Revenir** de la 0.16.0 à une version antérieure : indiquez d'abord `check` ou `refuse` pour `unknown_members`, et
    `refuse` pour un projet qui indique `ask`. Une version antérieure ne sait pas lire `ask` : elle ne démarre pas si
    cette valeur figure dans `config.yaml`, et l'écarte du `latet.yaml` d'un dépôt. Un serveur revient en arrière en
    restaurant la copie de sa base de données faite avant la mise à jour, qui garde ses réglages tels qu'ils étaient
    alors.
- **Ce qu'une nouvelle version d'un agent envoie, approuvé dans le tableau de bord.** Une nouvelle version d'un agent
  cessait de fonctionner derrière Latet chaque fois qu'elle envoyait une valeur, une forme d'identifiant ou un modèle
  que les listes de Latet ne contenaient pas, jusqu'à ce qu'une version de Latet le nomme : quatre fois en trois
  semaines. Désormais Latet le lit comme il lit un membre qu'aucun profil de requête ne nomme, avec chaque détecteur, et
  sous `ask` la requête attend : une carte sur **Approbations**, sous *Nouveau dans les requêtes*, montre chaque
  nouveauté, son emplacement dans la requête et ce qui a été envoyé (une valeur de mots en minuscules telle quelle, un
  identifiant par sa forme, tout le reste par son type et sa longueur), avec combien de personnes et de requêtes l'ont
  envoyée. *Approuver* laisse passer exactement cela, sur cette destination et ce profil de requête, en HTTP et dans un
  tour de Codex sur WebSocket, pendant 90 jours au plus, lu et vérifié sur chaque requête ; *Refuser* le refuse pendant
  30 jours. **Agents protégés** liste les approbations, avec *Révoquer* et *Renouveler*, et un échange passé grâce à
  l'une d'elles indique *une nouvelle valeur que vous avez approuvée*. Une valeur qu'un détecteur trouve n'est jamais
  approuvable. Une carte ne se décide que dans le tableau de bord, et celle d'une clé d'API, tant qu'elle attend
  l'administration, aussi avec `latet server new-parts`, qui refuse de s'exécuter dans un agent ; jamais avec la clé de
  lancement d'un agent, et les mots donnés à l'agent ne nomment aucune commande. Ce qui reste fermé dans tous les modes
  demande toujours une version : le type d'un élément et le rôle d'un message, les valeurs qui changent la façon dont
  les données sont traitées, les ressources enregistrées, les nouvelles familles de modèles et les modèles d'un compte,
  de même qu'un identifiant ou une clé de cache dont Latet ne sait pas nommer la forme, comme une clé de cache que Codex
  compose d'un mot nouveau, de deux-points et d'un UUID, ou une nouvelle forme datée comme les identifiants de session
  de Hermes Agent. Sous `check`, une nouvelle valeur passe une fois vérifiée, sauf un nouveau modèle, qui attend. Le
  tableau de bord enregistre ces requêtes sous `body-new-parts-waiting`, `body-new-part-refused` et
  `body-new-parts-limit`, et celles refusées sous `refuse` sous `body-new-value`, `body-new-id`, `body-new-cache-key`,
  `body-new-model` et `envelope-new-model`. Quand aucune carte ne peut s'ouvrir, les mots donnés à l'agent disent
  pourquoi et ce qui aide : une heure d'attente au-delà de 12 nouvelles cartes, des décisions tant que trop de
  nouveautés attendent, ou une requête de plus de 64 nouveautés répartie en requêtes plus petites. `latet doctor` et
  `latet server status` disent combien de cartes attendent. Voir [Nouveaux membres et nouvelles
  valeurs](../getting-started/upgrading-to-0-11/#nouveaux-membres-et-nouvelles-valeurs).
- **Tout texte dans un nouveau champ, approuvé une seule fois.** À côté d'un nouveau champ dont la valeur est un texte,
  une carte propose *Approuver tout texte ici*, si bien qu'un champ dont la valeur courte change à chaque requête
  (`"ab12cd34"`, `"turn-12"`) s'approuve une seule fois, et non valeur par valeur jusqu'aux 12 nouvelles cartes d'une
  heure : dès lors, tout texte à cet emplacement passe, pour cette destination et ce profil de requête, comme sous une
  exception de type `string` écrite à la main, et chaque détecteur lit toujours chaque valeur sur chaque requête. C'est
  proposé sur la carte d'une personne, sur celle d'une clé d'API (`latet server new-parts approve --any-text`) et sur
  une carte de l'entreprise, jamais pour une nouvelle valeur d'un champ que Latet connaît, un identifiant, une clé de
  cache ou un modèle. L'approbation ne garde aucune valeur, est listée comme *Tout texte*, et son entrée dans le journal
  d'administration indique `any_text`. Un mot qu'aucun détecteur ne reconnaît sort alors de ce champ sans que personne
  l'ait vu, comme le dit [Sécurité](../security/).
- **Une seule approbation pour tout le monde, avec Latet Enterprise.** Sur un serveur avec les approbations
  centralisées, l'équipe de sécurité décide des cartes de chaque personne et de chaque clé d'API, et une seule
  approbation les laisse toutes passer, pour cette destination et ce profil de requête. Une personne de l'équipe
  n'approuve ce qu'elle a envoyé elle-même qu'une fois que deux autres personnes l'ont envoyé aussi. La liste montre des
  types, des emplacements et des nombres ; les valeurs d'une carte ne s'ouvrent que pour le rôle Sécurité, dans une
  session de la connexion de l'entreprise, l'ouverture étant d'abord écrite dans le journal d'administration, une fois
  par heure au plus pour chaque personne qui décide et chaque carte. Une personne peut refuser pour elle-même une
  approbation de l'entreprise ; seule l'équipe de sécurité la révoque pour tout le monde. Voir [Approbations
  centralisées](../enterprise/approvals/#nouveau-dans-les-requêtes).
- **Les nouveautés d'une clé d'API, décidées par l'administration.** `latet server new-parts` liste les cartes des clés
  d'API qui attendent l'administration, par types, emplacements et nombres, en décide en entier ou partie par partie,
  liste les approbations des clés et les révoque. Approuver et révoquer figurent dans le journal d'administration,
  `approval.new_part` et `approval.new_part.revoked`, jamais une valeur. Voir
  [Administration du serveur](../reference/server-administration/#les-nouveautés-dune-clé-dapi).
- **Une version qui apprend ce que vous avez approuvé.** Quand une version de Latet déclare quelque chose qu'il fallait
  approuver auparavant, son premier démarrage indique chaque approbation de cette chose exactement comme *Désormais
  connue de Latet* : elle ne laisse plus rien passer, puisque Latet la connaît, et elle quitte la liste 30 jours plus
  tard. Sur un serveur, chacune est écrite dans le journal d'administration sous `approval.new_part.declared`.
- **Le contrôle quotidien des nouvelles versions d'agents liste les nouvelles valeurs.** À côté des membres qu'aucun
  profil de requête ne nomme, il liste les nouvelles valeurs, formes d'identifiant et de clé de cache et les modèles
  qu'il rencontre, par ce qu'une carte en montrerait, et échoue pour chacun d'eux.
- **Codex 0.172 fonctionne de nouveau à travers Latet.** Latet refusait chaque requête de Codex
  0.172.0, la version du 24/11/2026, et de la 0.171.0 avant elle. Codex donne désormais à chaque
  élément qu'il envoie un ID à lui (`at_…`, `ctco_…`) ; il demande par défaut `gpt-6.2-sol`, un
  modèle de sa propre liste que Latet ne connaissait pas, pas plus que `gpt-6.1-terra`,
  `gpt-5.6-luna` et les autres de cette liste ; et il renvoie l'ID qu'OpenAI donne à l'appel d'un
  outil à saisie libre (`ctc_…`). Ils passent maintenant, lus et contrôlés comme avant.
  `reasoning.context` de Codex et `thinking.display` de Claude Code, que Claude Code envoie à chaque
  requête, sont désormais nommés eux aussi, si bien qu'aucun des deux n'attend une approbation, et
  `thinking.type: between_tools` de Claude Code, que Latet refusait, passe désormais ; une valeur
  qu'une version ultérieure ajoute à `reasoning.context` ou à `thinking.display` est une valeur
  nouvelle, à approuver dans le tableau de bord comme plus haut.

## 0.15.2 (2026-11-24)

- **`unknown_members: check` dans un projet n'arrête plus Latet.** Un projet ne peut définir que
  `unknown_members: refuse`, et un `check` écrit à la main dans l'entrée d'un projet sous `projects`
  dans `config.yaml` rendait tout le fichier invalide : Latet ne démarrait pas, et `latet reload`
  échouait. Il est désormais laissé de côté, et `latet reload` et le journal du daemon disent quelle
  entrée ; le reste du fichier s'applique, et le projet suit votre propre `unknown_members`, comme
  sans cette ligne.

- **Une personne que SCIM gère est désignée par son ID.** Sur un serveur avec Latet Enterprise, un jeton SCIM définit
  chaque valeur qui désigne une personne que SCIM gère : son nom d'utilisateur, son e-mail et son nom. Un jeton tombé
  entre de mauvaises mains pouvait déplacer ces valeurs vers un compte créé avec ce jeton, qu'une commande désignant
  la personne par son e-mail ou son nom d'utilisateur, comme `latet server roles grant`, atteignait ensuite. Une telle
  personne est désormais désignée par son ID (`u_…`) seul, qu'aucun jeton ne change : les valeurs qu'un jeton définit
  ne la trouvent plus, ni dans `latet server` ni dans l'API d'administration du serveur. Mettez à jour `latet` sur les
  ordinateurs depuis lesquels les administrateurs l'utilisent : une version plus ancienne trouve encore une telle
  personne par son nom ou son e-mail. Deux groupes dont les noms ne diffèrent que par une lettre comme ß et ss ne sont
  plus pris l'un pour l'autre non plus : `latet server` refuse un tel nom, et le groupe est désigné par son ID. Les
  personnes ajoutées à la main sont toujours désignées par leur e-mail ou leur nom d'utilisateur, et le tableau de
  bord, qui désigne chacun par son ID, ne change pas.

- **Une personne dont une connexion a créé le compte est désignée par son ID.** Sur un serveur avec Latet Enterprise
  et `accounts: group` ou `open`, une première connexion crée un compte avec le nom que donne le jeton d'ID, et
  beaucoup de fournisseurs laissent la personne choisir ce nom : quelqu'un pouvait prendre le nom d'un collègue avant
  que ce collègue se connecte pour la première fois, et `latet server people code "Emily Carter"` donnait alors le
  code au compte qui avait pris ce nom. `latet server people code`, `disable`, `enable`, `remove` et `tokens` refusent
  désormais le nom et l'e-mail d'une personne dont une connexion a créé le compte, comme le faisaient déjà les
  commandes Enterprise, et la désignent par son ID (`u_…`) : `latet server people list` l'affiche, et signale
  désormais ces comptes. La vérification est faite par `latet` sur l'ordinateur depuis lequel vous l'utilisez :
  mettez-le à jour là.

## 0.15.1 (2026-11-22)

- **Une synchronisation demandée ne reste plus en attente.** Sur un serveur avec Latet Enterprise,
  une synchronisation demandée (**Synchroniser maintenant**, ou `latet server terms run`) au moment
  où commençait une synchronisation de la même source, comme celle que lance une modification des
  sources, pouvait rester affichée comme demandée : cette synchronisation lisait la source mais se
  terminait avant que la demande soit enregistrée, si bien qu'aucune ne prenait la demande avant la
  synchronisation suivante de la source à son intervalle, et `latet server terms run` attendait sa
  minute entière et affichait *still running*. Désormais, une synchronisation commencée au moment
  de la demande, ou après, y répond, quelle que soit celle des deux qui est enregistrée en premier.
  Les termes synchronisés et masqués ont toujours été les bons.

## 0.15.0 (2026-11-21)

Latet 0.15.0 apporte Latet Enterprise : sur un serveur Latet, les fonctionnalités dont l'équipe de
sécurité d'une entreprise a besoin, dans le même paquet et la même image que l'édition Community, et
désactivées sans fichier de licence. Sur un serveur, les tables changent, si bien que ses instances
s'arrêtent une fois pour la migration : lisez **Mettre à jour**, à la fin de cette liste, avant de
mettre à jour un serveur.

- **Latet Enterprise.** Les fonctionnalités Enterprise tournent sur un
  [serveur Latet](../getting-started/server/), activées par un fichier de licence. Leur code se
  trouve dans les dossiers `ee` du dépôt, sous la Latet Enterprise License, que le paquet et l'image
  contiennent à côté de la Latet Sustainable Use License. Le fichier de licence est signé par le
  concédant de la licence : `latet server license install` l'installe, et le serveur le vérifie hors
  ligne, avec la clé publique du concédant, intégrée à Latet. Il couvre un nombre d'utilisateurs :
  chaque personne activée et chaque clé d'API activée compte pour un. Une entreprise peut demander
  un essai de 32 jours à [info@latet.ai](mailto:info@latet.ai). Quand une licence se termine, le
  serveur le dit 30 jours avant, tout continue de fonctionner pendant 30 jours de plus, puis les
  rapports, les événements et la synchronisation des termes se mettent en pause. Un essai n'a pas
  ces 30 jours de plus : une fois terminé, ses réglages Enterprise peuvent être consultés, mais pas
  modifiés. Ni l'un ni l'autre ne réduit la protection : les règles verrouillées restent en vigueur,
  et rien ne part sans être masqué. Voir [Éditions et licence](../enterprise/).
- **Règles verrouillées.** Une entreprise fixe sur son serveur un plancher sous lequel aucune
  personne et aucune clé d'API ne peut descendre : des directives au format d'un fichier de règles,
  définies pour toutes les instances avec `latet server policy set`. `latet policy check` lit
  un fichier avant sa mise en place et dit ce qu'il verrouille. Une modification sous le plancher est
  refusée, avec le nom du réglage qu'elle assouplit, et dans le tableau de bord, chaque réglage que
  fixe l'entreprise affiche un cadenas et *Défini par votre entreprise*. Avec
  `exceptions: company`, seules les exceptions de l'entreprise comptent. Voir
  [Règles verrouillées](../enterprise/locked-rules/).
- **Authentification unique (SSO), groupes et rôles.** Les personnes se connectent au tableau de
  bord avec leur compte d'entreprise par OpenID Connect (Microsoft Entra ID, Okta, Google, Keycloak
  et d'autres) ; le fournisseur d'identité crée, modifie et désactive leurs comptes et pousse ses
  groupes par SCIM 2.0 ; cinq rôles (Utilisateur, Responsable de groupe, Sécurité, Auditeur,
  Administrateur), donnés à des personnes ou à des groupes sur la page **Personnes et groupes**,
  décident qui voit et modifie quoi ; et les personnes ou les groupes qu'un administrateur choisit
  contrôlent chaque clé d'API. Voir [Connexion, groupes et rôles](../enterprise/sign-in/).
- **Rapports, journal d'administration et événements vers votre SIEM.** Le serveur compte les
  requêtes, les valeurs masquées et les requêtes arrêtées par groupe, projet, agent, clé d'API et
  type de valeur, jamais une valeur elle-même : la page **Rapports** les montre, avec des exports CSV
  et JSON, et la page **Journal d'administration** montre ce que l'administration du serveur a fait.
  Les événements et les entrées du journal partent vers le HTTP Event Collector de Splunk, vers des
  webhooks JSON ou vers syslog sur TLS. Un événement `stopped` donne pour raison l'une des valeurs de
  la liste *Pourquoi une requête a été arrêtée* de la page des rapports, `settings-changed` compris : une
  règle de SIEM écrite d'après cette liste en tient compte. Voir
  [Rapports et journal d'administration](../enterprise/reports/) et
  [Événements vers votre SIEM](../enterprise/siem/).
- **Approbations centralisées.** L'équipe de sécurité de l'entreprise décide des modifications qui
  réduisent la protection, à la place de la personne qui les a demandées ; celle-ci voit qui décide
  et peut retirer la modification, mais pas l'approuver ; les modifications d'une clé d'API vont aux
  autres personnes qui contrôlent la clé. Si l'entreprise le choisit, l'équipe de sécurité décide
  aussi des textes du Relecteur en direct. Un administrateur les active avec
  `latet server approvals set`. Voir [Approbations centralisées](../enterprise/approvals/).
- **Termes synchronisés.** Le serveur lit à intervalles réguliers les listes de clients, de
  collègues et de noms de code de projets d'une entreprise, depuis un fichier ou une adresse web
  (CSV, JSON ou YAML), Microsoft Entra ID ou un annuaire LDAP comme Active Directory, et les masque
  pour chaque personne et chaque clé d'API qu'il sert, sans que personne n'ait à les saisir. LDAP
  demande le nouveau composant optionnel `ldap`, que l'image contient. Voir
  [Synchronisation des termes](../enterprise/term-sync/).
- **Les connexions propres de Latet Enterprise, à chaque adresse.** Quand la connexion à une adresse
  échoue, le fournisseur d'identité, une sortie SIEM (Splunk, un webhook ou syslog), une source de
  termes à une adresse web, Microsoft Entra ID et un annuaire LDAP sont joints à l'adresse suivante
  que la résolution de leur nom a vérifiée, comme l'est depuis la 0.12.1 une destination propre d'une
  personne. Une fois une connexion établie, aucune autre adresse n'est essayée.
- **Ce qu'un serveur Community montre de l'édition.** `latet server status` termine la ligne de
  chaque instance par son édition, *Community Edition* ou *Enterprise Edition*, et les réglages
  partagés de l'API d'administration indiquent aussi `edition`. Quand un serveur Community
  refuse une règle définie pour tout le monde, il explique qu'avec l'édition Enterprise ces règles
  sont les directives de l'entreprise, définies avec `latet server policy set`, et indique aussi
  comment partager des règles à la main.
- **Les réponses d'un serveur aux agents et aux programmes, dans un bac à sable pour un
  navigateur.** Sur un serveur, chaque réponse sous une adresse pour les modèles (`/u/…`) et chaque
  réponse de l'API pour les applications portent
  `Content-Security-Policy: default-src 'none'; sandbox` : un navigateur qui en ouvre une n'y exécute
  aucun script et ne la traite jamais comme une page du serveur. Un cookie qu'une destination définit
  n'atteint le client que pour cette adresse, et seulement s'il ne porte pas le nom d'un des cookies
  de Latet ; le `Clear-Site-Data` d'une destination n'est plus transmis. Les clients HTTP ignorent
  ce nouvel en-tête.
- **L'image du Relecteur en direct, telle qu'elle part.** Une image en attente dans le Relecteur en
  direct est redessinée quand ses textes sont masqués de nouveau pendant qu'elle attend, après une
  modification des règles ou du coffre-fort, si bien que *Telle qu'elle part* montre ce qui part ;
  auparavant, elle gardait l'image dessinée au moment où son texte avait été mis en attente. Une
  image en attente est aussi servie au tableau de bord avec le type qu'ont réellement ses octets, PNG,
  JPEG, WebP ou GIF, jamais avec celui que sa requête déclarait, sous une politique de sécurité qui
  la place dans un bac à sable.
- **Des tests chronométrés plus stables.** Les deux tests qui mesurent le temps que met Latet à lire
  une ligne de paires `key=value` aussi longue qu'un texte peut l'être vérifient désormais que la
  ligne entière prend moins de 30 fois le temps d'un dixième de la ligne : une lecture dont la durée
  croît avec la longueur y parvient, une lecture dont la durée croît avec son carré non, quelle que
  soit la vitesse de la machine. Une machine de CI lente ne les fait plus échouer.
- **Hermes Agent avec la connexion ChatGPT.** Trois de ses requêtes étaient refusées depuis la
  0.11.0 et passent désormais, chacune sous sa forme exacte : une conversation commencée depuis sa
  ligne de commande ou sa passerelle (un identifiant de session fait de `local-` et de 64 chiffres
  hexadécimaux), la résidence des données d'un espace de travail ChatGPT
  (`x-openai-internal-codex-residency`, deux lettres minuscules ou `no_constraint`, aux seules
  adresses de ChatGPT) et une conversation reprise dont les réponses portent leur phase
  (`commentary`, `partial_answer` ou `final_answer`, sur les seuls messages du modèle). Toute autre
  valeur reste refusée. Voir [Hermes Agent](../agents/autonomous-agents/#avec-la-connexion-chatgpt).
- **Un secret devant un guillemet échappé.** Dans la sortie d'un outil qui contient un document
  JSON, un secret écrit sans guillemets juste devant un guillemet que le document écrit avec un
  échappement (`token=…\"`) était appris avec la barre oblique inverse, et sa valeur factice prenait
  la place de la barre : le document ne se lisait plus. Les barres sont désormais lues comme faisant
  partie du guillemet : seul le secret est masqué, et le document reste entier.
- **Un jeton bearer suivi de points.** Les points après un jeton, là où un texte l'abrège
  (`Bearer <token>...`) ou termine une phrase avec lui, ne sont plus lus comme en faisant partie
  quand ce qui les précède est un jeton entier et non un espace réservé comme `YOUR_API_KEY` : le
  jeton garde son unique valeur factice, et une valeur factice suivie de `...` n'arrête plus une
  requête.
- **Un nom dans la condition d'un appel.** Dans du code, `f(access_token=fallback or "")` désigne
  une variable, comme déjà `f(token=fallback)` : il n'est plus masqué comme un secret. Une valeur qui
  contient un chiffre est masquée comme avant.
- **Un secret découvert plus tard, dans l'historique de la conversation.** Quand une sortie
  ultérieure montre qu'une valeur citée au passage par une sortie précédente est un secret (un jeton
  après `Bearer`), la sortie précédente est masquée à nouveau à partir de la requête suivante, une
  seule fois, au lieu d'être renvoyée en clair. Son texte change pour le fournisseur, si bien que son
  cache de la conversation repart de là, une fois. Les autres valeurs partent toujours comme elles
  étaient parties. Les requêtes de Claude Code ne sont pas concernées : Latet les vérifie et ne les
  réécrit jamais.
- **Claude Code 2.1.323.** Chacune de ses requêtes était refusée, avec *unknown member in message*,
  et rien n'était envoyé. Ses trois nouveaux membres passent désormais, chacun seulement tel que
  Claude Code l'envoie : un message système dans la conversation qui fixe l'effort à partir de son
  tour (`output_config` avec `effort` seul), l'édition du contexte qui garde la réflexion des tours
  précédents (`context_management`, `clear_thinking_20251015` avec `keep: "all"`) et l'effort
  `xhigh`, sa valeur par défaut et l'une des cinq valeurs que prend `--effort`. L'effort `xhigh`
  passe sur toute requête à l'API d'Anthropic. Une exception de requête approuvée auparavant pour un
  membre sous `context_management` ou pour l'`output_config` d'un message, ou pour la `phase` d'un
  message sur l'API Responses d'OpenAI, attend à nouveau une approbation : Latet lit désormais ces
  membres selon leurs propres règles.
- **Un champ qu'aucun profil de requête ne prévoit encore, lu et vérifié.** Un agent cessait de
  fonctionner derrière Latet chaque fois qu'une nouvelle version de cet agent ajoutait un membre à
  ses requêtes, jusqu'à ce qu'une version de Latet nomme ce membre. Latet lit désormais un tel membre
  en entier, sur chaque requête, celles qu'il ne fait que vérifier comme celles qu'il réécrit, le
  vérifie avec la même rigueur qu'un texte qu'il masque, et l'envoie tel quel quand rien en lui ne
  serait masqué et qu'il ne nomme ni fichier, ni adresse, ni conversation enregistrée, ni modèle : un
  mode, un indicateur, un nombre ou un jeton court passe, de même qu'un objet ou une liste de
  ceux-ci. Une adresse web, un fichier, une pièce jointe, du texte libre dans un élément propre au
  fournisseur, des données encodées ou une valeur sensible arrêtent encore la requête, avec les mots
  d'avant. Un tel membre n'est jamais masqué, et son nom n'est jamais enregistré : le tableau de bord
  indique *un champ qu'aucun profil de requête ne prévoit encore, lu et vérifié* parmi ce qui a
  laissé passer une requête, et une valeur trouvée dans l'un d'eux sous le type *Nouveau membre de la
  requête*. `unknown_members: refuse` les refuse comme avant, dans vos réglages ou sur la page
  **Règles** ; les réglages d'un projet et le `latet.yaml` de son dépôt ne peuvent que les refuser,
  et avec Latet Enterprise les directives d'une entreprise peuvent verrouiller `refuse`.
  `latet doctor` et `latet server status` disent quelle valeur est en vigueur. Voir
  [Nouveaux membres des requêtes](../getting-started/upgrading-to-0-11/#nouveaux-membres-et-nouvelles-valeurs).
- **Le schéma d'un outil MCP, nommé.** Quand une valeur en clair dans le schéma des paramètres
  d'un outil MCP arrête les requêtes de Claude Code, où le plugin de Latet ne peut pas la masquer,
  l'erreur nomme l'outil et dit quoi faire : laisser passer la valeur si elle n'est pas sensible, ou
  désactiver le serveur. Le tableau de bord montre le bloc comme *Schéma des paramètres d'outil*,
  avec sa propre explication. Voir [Dépannage](../troubleshooting/).
- **CLAUDE.md et votre adresse e-mail, avec Claude Code 2.1.322 et les versions suivantes.** Dans une
  session interactive, Claude Code lit le contexte du premier message (vos fichiers CLAUDE.md, votre
  mémoire, votre adresse e-mail) avant de démarrer le plugin de Latet, et garde cette réponse pour
  toute la conversation. Le plugin le retenait alors, car il ne savait pas encore où vont les
  requêtes, et Claude travaillait toute la session sans lui ; rien n'était envoyé en clair.
  Désormais, le plugin le fait relire par Claude Code dès qu'il le sait, et le premier message le
  porte masqué. Avec `claude -p`, le contexte des hooks SessionStart, qui arrivait pendant que le
  plugin démarrait encore, l'attend quelques secondes au lieu d'être retenu.
- **La connexion de Claude Code au démarrage.** Au démarrage, Claude Code ouvre sa connexion par un
  appel `HEAD` à `/api/hello`, sans corps et sans identifiants, et n'en lit pas la réponse. Latet le
  refusait, puisqu'aucun profil ne le nommait : rien n'était envoyé, mais chaque démarrage laissait
  dans *Sessions* une requête bloquée, affichée comme `/other`, et `latet doctor` le citait parmi
  les appels qu'aucun profil ne couvre. Il passe désormais tel qu'il est arrivé, sous un profil à
  lui, `anthropic.hello.1` : seulement en `HEAD`, seulement vers la destination d'Anthropic, sans
  paramètre de requête ni corps, et seulement avec les en-têtes qu'un profil nomme.
- **Un secret fait d'un mot et de signes seuls.** Un secret fait d'un mot suivi de signes seuls,
  comme un jeton bearer (`Bearer abcdefghijk.........`, `Bearer abc---------`) ou une valeur après
  `token =`, ne pouvait recevoir aucune valeur factice : Latet prenait le mot pour un préfixe
  public, comme `sk-ant-` en est un, et le gardait avec les signes, si bien que la seule valeur
  factice du secret était le secret lui-même. La requête était refusée, comme chaque requête
  suivante de la même conversation ; rien n'était envoyé. Ses lettres sont désormais remplacées,
  comme celles de tout secret.
- **Une adresse et les mots autour.** Quand le modèle de noms n'était pas sûr que la ville faisait
  partie d'une adresse comme `via Garibaldi 12 a Bologna`, la rue s'arrêtait sur le mot avant la
  ville, et la valeur factice de la rue emportait ce mot avec elle (`via Mariani 90 p Bologna`). Au
  début d'une phrase, les mots avant la rue (`Abito in via Garibaldi 12`) étaient masqués avec elle.
  La rue est désormais masquée seule, et les mots autour restent tels quels.
- **La valeur factice d'un secret ne garde que le préfixe du fournisseur.** La valeur factice d'un
  secret gardait jusqu'à 24 lettres, chiffres et séparateurs du début de la valeur. Dans un jeton
  dont la partie aléatoire contient `-`, `_` ou `.`, cela allait jusque dans la partie aléatoire, et
  dans une valeur affectée à un nom (`my-company-prod-…`), cela gardait les mots de la valeur : ces
  caractères partaient chez le fournisseur du modèle dans la valeur factice. Une valeur factice ne
  garde désormais que le préfixe que le fournisseur met devant chaque clé de ce type (`ghp_`,
  `sk-ant-api03-`, `AKIA`, et le `latet_pat_` de Latet), et tire à nouveau chaque autre lettre et
  chaque autre chiffre ; un secret de tout autre type ne garde aucune de ses lettres ni aucun de ses
  chiffres, seulement ses signes (`-`, `_`, `.`) à leur place. Une valeur factice tirait aussi un
  chiffre là où la valeur a un chiffre, une majuscule là où elle a une majuscule et une minuscule là
  où elle a une minuscule : elle montrait ainsi à quelles places un mot de passe comme
  `Summertime2024`, ou une clé, a un chiffre, une majuscule ou une minuscule. Désormais, chaque suite
  de lettres et de chiffres entre des signes est tirée, à chaque place, parmi toutes les sortes de
  caractères qu'elle contient : une suite de chiffres hexadécimaux parmi les seize (`9f2c4e…`),
  `Summertime2024` parmi les 62 lettres et chiffres ; un de vos reconnaisseurs avec `class: secret`
  garde la forme qu'il documente (`surrogate: shape` : la même sorte de caractère à chaque place).
  Une valeur factice déjà dans votre coffre-fort reste
  telle quelle, pour qu'une conversation en cours voie la même valeur factice ; seule une valeur
  retirée avec *Oublier* reçoit une valeur factice de la nouvelle sorte quand elle revient.
- **Le port de Latet, réservé sous Windows.** Hyper-V, WSL et Docker réservent des blocs de ports à
  chaque démarrage de Windows, dans la plage de ports dynamiques de Windows ; là où un programme a
  fait descendre cette plage au-dessous de 49152, un bloc peut prendre le port 5283. Le daemon ne
  pouvait alors pas démarrer jusqu'au prochain redémarrage, et le conseil que donnait Latet,
  `latet global-install`, ne servait à rien quand le même bloc occupait aussi ses ports de repli. La
  nouvelle commande `latet reserve-port` réserve le port de Latet avec une seule confirmation d'un
  administrateur, de sorte que Windows ne peut plus le prendre ; là où Windows l'occupe déjà, elle
  fait passer Latet sur un port libre, avec les agents que `latet global-install` a configurés, et
  réserve celui-ci. Elle demande avant de changer quoi que ce soit, un agent ne peut pas la lancer,
  et `latet reserve-port --remove` retire les ports qu'elle a réservés. Le script d'installation pour
  Windows la propose à la fin là où Windows peut prendre le port ; `latet start`, `latet claude` et
  les autres lanceurs la nomment là où Windows occupe le port ; `latet doctor` la nomme aussi, avec
  un échec là où Windows occupe le port et un avertissement là où Windows peut le prendre ; et
  `latet global-uninstall` propose de retirer les réservations. `latet global-install` cherche
  désormais un port libre au-delà des ports que Windows occupe, et non plus seulement de 5284 à
  5335, et un port qui se trouve seulement dans une exclusion de port d'un administrateur ou dans
  une plage IPv6 n'est plus pris pour un port que Windows occupe. Voir
  [Le port 5283 est déjà utilisé](../troubleshooting/#le-port-5283-est-déjà-utilisé).
- **Les secrets dans les sessions enregistrées de vos agents.** La nouvelle commande `latet leak`
  lit les sessions que Claude Code, Codex, OpenCode, Copilot CLI, Gemini CLI, Qwen Code et Hermes
  Agent ont enregistrées sur cette machine, avec les détecteurs de Latet, et liste les secrets
  qu'elles contiennent en trois listes : en clair, sans signe que Latet les ait remplacés, donc
  peut-être arrivés chez le fournisseur du modèle ; remplacés par Latet, dont la valeur factice est
  partie à leur place ; et caviardés. Un secret montre son type, un indice qui ne garde que le
  préfixe public de son fournisseur (`ghp_…`), les agents, les sessions, les dossiers et les dates,
  jamais sa valeur ; les clés d'un fournisseur, à remplacer en premier, viennent en tête. La commande
  ne modifie rien et n'a pas besoin du réseau, et le coffre-fort de Latet n'en apprend rien. Voir
  [Secrets dans les sessions enregistrées](../concepts/leaks/).
- **Les versions allemande, française, italienne et espagnole, relues.** La documentation et le
  tableau de bord en allemand, en français, en italien et en espagnol ont été relus phrase par phrase
  en regard de l'anglais. Là où ils disaient autre chose que l'anglais, ou moins, ou davantage, ils
  ont été corrigés, ainsi que leurs termes et leurs tournures.
- **La recherche de la documentation en italien, en allemand et en français.** Dans la
  documentation en italien, en allemand et en français, la recherche répondait en anglais
  (*17 results for eccezione*) : Starlight ne donne ses mots à la recherche qu'en espagnol, et les
  traductions de Pagefind n'atteignent jamais une page construite ainsi. Elle répond désormais dans
  la langue de la page (*17 risultati per eccezione*).
- **Dépendances.** Le composant optionnel `server` apporte PyJWT, qui vérifie le jeton d'ID d'une
  connexion avec un compte d'entreprise ; le nouveau composant optionnel `ldap` installe ldap3 et
  pyasn1, pour la synchronisation des termes depuis LDAP ; et httpcore, qu'apportait déjà httpx,
  devient une dépendance à part entière. Les mentions des composants tiers les citent.
- **Mettre à jour.**
  - **Un serveur : les tables changent.** La 0.15.0 ajoute les tables de l'édition Enterprise à la
    base de données de chaque serveur, vides et inutilisées sans licence, si bien que les instances
    ne peuvent pas être remplacées une à une. Faites une copie de la base avec `pg_dump` et lancez
    `latet server migrate --check` avec la 0.15.0, qui indique que les tables changent ; puis arrêtez
    toutes les instances, lancez `latet server migrate` une fois avec la 0.15.0 et démarrez les
    instances avec cette version, comme le montre
    [Exploitation du serveur](../concepts/server-operations/#mettre-à-jour-et-ajouter-des-instances).
    Dans l'exemple Compose, `ghcr.io/latet-ai/latet:latest` est désormais la 0.15.0 : récupérer cette
    image demande les mêmes étapes. Parmi ses migrations figure la 018 (`server_notes`), où le
    serveur note qu'il a enregistré la nouvelle valeur par défaut pour les nouveaux membres des
    requêtes, ci-dessous : `latet server migrate` l'applique avec les autres. Pour revenir en
    arrière, restaurez la copie et démarrez la 0.12.1.
  - **Une machine :** `latet upgrade` (dans Docker, `docker compose pull` puis
    `docker compose up -d`), et rien d'autre : l'édition Enterprise ne concerne que les serveurs.
  - **Sans licence, l'édition Enterprise ne change rien :** aucune page Enterprise et aucun réglage
    Enterprise. Un script qui lit `latet server status` trouve l'édition à la fin de la ligne de
    chaque instance.
  - **Nouveaux membres des requêtes : chaque installation, serveurs compris, passe à `check` ;
    indiquez `refuse` pour garder le refus d'aujourd'hui.** À partir de la 0.15.0, un membre d'une
    requête qu'aucun profil de requête ne nomme encore est lu et vérifié, et non plus refusé, sans
    approbation. Pour garder le refus, indiquez `unknown_members: refuse` : dans `config.yaml` sur
    une machine, dans les réglages d'une personne ou d'une clé d'API sur un serveur, ou pour tous
    dans les directives de l'entreprise avec Latet Enterprise. Sur une machine, `latet doctor` le
    dit tant que `config.yaml` n'a pas cette clé ; `latet server status` donne la valeur du serveur
    sur une ligne à part, le premier démarrage de la 0.15.0 d'un serveur écrit une entrée
    `setting.defaulted` dans le journal d'administration, et une approbation qui ramène des réglages
    de `refuse` à `check` écrit `setting.loosened`.
  - **Pour essayer Latet Enterprise :** demandez un essai à [info@latet.ai](mailto:info@latet.ai),
    et, pour la synchronisation des termes depuis LDAP, installez le composant optionnel `ldap`.
  - **Les mots des clés ne sont pas refaits :** la 0.15.0 ne refait les mots d'aucune clé d'API.

## 0.12.1 (2026-11-09)

- **Une destination jointe à ses autres adresses.** Sur un serveur, une destination propre d'une
  personne dont le nom a plusieurs adresses est jointe à la suivante, dans l'ordre donné par le
  système, quand la connexion à la première est refusée ou ne se fait pas à temps, avant que rien de
  la requête ne soit envoyé. Un système peut donner d'abord l'adresse IPv6 d'un nom (Windows le fait
  pour `localhost`), et un fournisseur qui ne répond qu'à son adresse IPv4 est alors joint là ; une
  connexion encore ouverte vers l'une d'elles sert en premier, si bien qu'une adresse qui refuse ne
  coûte son temps qu'une fois tant que cette connexion reste ouverte. Seules les adresses vérifiées
  lors de cette même résolution sont essayées, huit au plus, dans le temps dont dispose une
  connexion ; une requête qui en a joint une n'est jamais envoyée à une autre, et un nom dont une
  adresse quelconque est dans le réseau du serveur est toujours refusé.
- **Une restauration refusée pendant un changement de réglages n'est plus journalisée.** Une
  restauration par l'API des applications était refusée (`503`, *send it again*) quand les réglages
  de la clé commençaient à être appliqués pendant qu'on y répondait. Elle ne renvoyait rien, mais
  laissait quand même une entrée `apps.unmasked` dans le journal d'administration, et sa nouvelle
  tentative une deuxième. Une restauration refusée dès son arrivée, parce que les réglages étaient
  déjà en train d'être appliqués, n'en laissait aucune. L'entrée n'est maintenant écrite que pour
  une restauration qui reçoit sa réponse, si bien que chaque entrée est une restauration qui a rendu
  ses textes. Une analyse, un masquage ou une restauration refusés pendant qu'on y répondait ne sont
  plus comptés non plus dans `latet_apps_texts_total` et `latet_apps_values_total`.

## 0.12.0 (2026-11-09)

- **Une requête dont les réglages changent avant son envoi.** Une requête dont les réglages changent
  entre sa décision et son envoi est refusée comme une requête dont les réglages ont changé pendant
  sa préparation : son agent apprend qu'il faut l'envoyer à nouveau et l'historique enregistre un
  refus, là où elle recevait avant un `500` *Latet could not send this request as it was decided* et
  était enregistrée comme un échange. Une requête préparée et envoyée pendant qu'un enregistrement est
  encore en train d'être appliqué ne part plus avec des réglages à moitié appliqués : elle est
  préparée à nouveau une fois qu'ils sont tous en place, ou refusée de la même façon. Un
  enregistrement qui échoue en cours de route remet les réglages d'avant ; si même ceux-ci ne peuvent
  pas être remis, chaque requête est refusée de la même façon jusqu'à ce qu'un enregistrement suivant
  réussisse ou que Latet redémarre.
- **Nouveaux en-têtes de Claude Code.** Sur une requête que Latet ne fait que vérifier (Claude Code,
  Bedrock, Vertex), un en-tête `anthropic-*` qu'aucun profil ne nomme encore, ou une valeur
  d'`anthropic-beta` d'une forme nouvelle, passe une fois lu par la vérification finale, signalé par
  *seulement vérifiée*, comme le fait déjà un nouveau membre du corps qui contient du texte ; un nouvel
  en-tête `x-claude-code-*` est retiré et compté. Claude Code continue de fonctionner avec une version
  qui en ajoute un avant que Latet ne le nomme. Un secret ou l'une de vos valeurs dans un tel en-tête
  est toujours refusé.
- **Mettre à jour un serveur depuis la 0.10.** Calculer les empreintes d'un coffre-fort conservé par
  la 0.10 n'occupe plus l'une des deux constructions d'index d'une instance : les index des autres
  identités sont construits pendant ce temps, et seules les identités dont les empreintes ne sont
  pas encore toutes calculées sont servies par la recherche dans PostgreSQL, comme le disent les
  étapes de la mise à jour.
- **Python 3.14.** Latet fonctionne aussi sous Python 3.14, sur lequel il est testé comme sur 3.12
  et 3.13. Une nouvelle installation sur un ordinateur sans Python reçoit 3.14 ; `latet upgrade` ne
  fait passer un Latet déjà installé à 3.14 que là où un 3.14 est déjà présent.

## 0.11.1 (2026-11-06)

- **Les en-têtes d'indication de Claude Code.** Réglé pour envoyer ses en-têtes d'indication aux
  passerelles (`CLAUDE_CODE_GATEWAY_HINT_HEADERS=1`), Claude Code n'est plus refusé après une
  compaction ou un appel d'outil : `x-claude-code-compaction` et `x-claude-code-context-compacted`
  passent, limités à leurs trois valeurs, et `x-claude-code-prev-tool-durations`, qui nomme les outils
  exécutés, est retiré et compté, comme les identifiants de ses sous-agents.
- **Une requête envoyée pendant que les réglages changent.** Une requête préparée pendant que ses
  réglages étaient appliqués à nouveau (un enregistrement, ou sur un serveur une modification
  partagée) est préparée à nouveau selon les nouveaux, comme Latet le faisait déjà quand seules les
  règles changeaient, au lieu d'être refusée avec *could not account for every part of this request*.
  Une requête dont la route a changé entre-temps, ou dont les réglages ont changé après qu'elle a été
  préparée, n'est toujours pas envoyée, et son agent apprend que les réglages ont changé et qu'il faut
  l'envoyer à nouveau ; l'historique, le journal et le tableau de bord disent la même chose, sous une
  raison qui lui est propre.
- **Une réponse diffusée en entier est enregistrée en entier.** Une réponse diffusée qui a atteint son
  client en entier est enregistrée en entier même quand le client ferme la connexion juste après,
  comme l'était déjà un tour WebSocket ; avant, l'historique la montrait comme une erreur, sans son
  texte.
- **Un WebSocket que le fournisseur refuse figure dans l'historique.** Un WebSocket dont le
  fournisseur refuse (`401`, `403`) ou redirige la poignée de main, ou dont le fournisseur est
  injoignable, est enregistré dans l'historique comme la même réponse sur HTTP ; avant, il ne laissait
  aucune trace.
- **L'index des exceptions de requête du serveur.** Un espace construit sur plusieurs workers ou
  instances à la fois ne réécrit plus à chaque fois l'index des exceptions de requête de l'identité : il
  n'est écrit que s'il a changé, par un seul à la fois, si bien que le journal n'avertit plus qu'il n'a
  pas été écrit, et `latet server status` ne liste jamais une exception révoquée entre-temps.
- **Une route disparue entre deux tentatives AWS.** Quand une route Bedrock est retirée entre les deux
  tentatives AWS d'une requête (la première ayant reçu un jeton expiré), l'agent apprend qu'aucune
  autre tentative n'a été envoyée et que la première a pu arriver, au lieu du seul *no upstream for
  this path*.
- **Qui a approuvé une exception de requête.** Une exception approuvée dont l'`issuer` (qui l'a
  approuvée) a été changé à la main attend à nouveau une approbation, même quand son heure
  d'approbation a aussi été avancée ; avant, cette heure avancée la laissait en vigueur avec le
  nouvel `issuer`.

## 0.11.0 (2026-11-05)

Latet 0.11.0 bloque les requêtes par défaut lorsqu'une partie du chemin, des paramètres de requête,
des en-têtes ou du corps n'est ni inspectée ni explicitement autorisée. Un corps vide ne suffit pas
pour autoriser une requête. Les identifiants nécessaires du fournisseur et les composants signés sont
préservés selon les règles définies. Vérifiez vos routes et vos exceptions limitées avant la mise à
niveau ; les appels auparavant envoyés sans inspection peuvent désormais être bloqués. Le tableau de
bord indique les parties non inspectées explicitement autorisées. Un refus ne dit à l'agent que rien
n'a été envoyé que lorsque rien n'est parti : quand une seconde tentative est refusée après qu'une
première a atteint le fournisseur, l'agent apprend qu'aucune autre tentative n'a été envoyée et que
la première a pu arriver. [Passer à la 0.11](../getting-started/upgrading-to-0-11/) dit ce qu'il faut
vérifier d'abord, et `latet doctor` liste ce qui s'arrêtera.

- **La même chose sur un ordinateur et sur un serveur.** Un ordinateur refuse maintenant ce qu'un
  serveur Latet refusait : une requête dont Latet ne lit pas le corps, un contenu sous une forme qu'il
  ne lit pas, une trame WebSocket qui n'est pas un tour. Les définitions d'outils de Claude Code sont
  aussi vérifiées sur un ordinateur. Sur un ordinateur, le corps d'une requête est limité à 32 Mio.
- **Les appels sans corps.** La liste des modèles et la lecture d'un modèle passent chez chaque
  fournisseur que Latet connaît, profils d'inférence de Bedrock compris, et leurs paramètres de
  requête sont lus. Tout autre appel est refusé, sans nommer aucune de vos routes : fichiers,
  téléversements, lots, audio, génération d'images, modération, une réponse enregistrée, les lectures
  d'un cache de Gemini.
- **Les en-têtes et les paramètres de requête.** Chacun est lu selon une règle propre. Un en-tête
  qu'aucun profil ne nomme est refusé, et son nom n'est donné qu'à l'agent. Les en-têtes de
  télémétrie et de traçage des SDK (`x-stainless-*`, `traceparent`, `amz-sdk-*` du SDK d'AWS,
  `x-goog-api-client`), les identifiants des sous-agents de Claude Code et les valeurs qu'il copie de
  son environnement (`x-claude-code-agent-id`, `x-claude-remote-session-id`...), ainsi que
  `x-codex-turn-metadata` et `x-openai-subagent` de Codex, sont retirés et comptés dans le tableau de
  bord, et un `401` ou un `403` qui suit le dit ([la liste](../getting-started/upgrading-to-0-11/#les-en-têtes-que-latet-retire)). Sur une requête que Latet ne
  fait que vérifier, le corps part toujours octet pour octet. Un corps de requête compressé part
  compressé à nouveau à partir de ce que Latet a lu, jamais tel qu'il est arrivé : un nom de fichier
  dans son en-tête gzip ou des octets après ses données compressées n'atteignent donc jamais le
  fournisseur ; sur une requête que Latet ne fait que vérifier, un corps compressé est refusé, avec
  des mots qui disent de l'envoyer non compressé. Un paramètre de requête qu'aucun profil ne nomme est refusé, et son
  nom n'est donné qu'à l'agent. Une requête refusée pour un en-tête, un paramètre de requête ou sa
  route figure dans l'historique avec cette catégorie, sans en-tête ; un WebSocket refusé ainsi est
  fermé avec le code 1008 et une raison qui dit la même chose. Les en-têtes que
  vous définissez pour un agent (`ANTHROPIC_CUSTOM_HEADERS`, `http_headers` de Codex,
  `COPILOT_PROVIDER_HEADERS`) sont refusés tant qu'une exception ne les nomme pas.
- **Chaque membre du corps.** Un membre qu'aucun profil ne nomme est refusé, avec l'endroit où il se
  trouve, jamais son nom ; sur une requête que Latet ne fait que vérifier (Claude Code, Bedrock,
  Vertex), un nouveau membre qui contient du texte passe une fois vérifié, affiché comme *seulement
  vérifiée*. `client_metadata` de Codex est retiré avant que la requête soit masquée. Les
  identifiants de modèle passent sous les formes documentées par leurs fournisseurs ; un ARN de
  Bedrock, un projet Vertex, le nom de modèle propre à une passerelle ou une `api-version` est d'abord
  listé dans `request_resources`. Sur OpenRouter, un modèle passe sous la forme `anthropic/`,
  `openai/` ou `google/` suivi d'un modèle de ce fournisseur, ou `openrouter/auto` ; le modèle d'un
  autre fournisseur y est aussi listé d'abord.
- **Ce que le fournisseur a renvoyé.** Les signatures du raisonnement, le raisonnement chiffré, les
  compactages et les résultats de recherche web passent quand Latet les a vus arriver du fournisseur
  dans cette conversation, sur n'importe quelle instance d'un serveur ; après un redémarrage du daemon
  d'un ordinateur, une règle intégrée laisse passer les champs chiffrés du fournisseur lui-même,
  seulement dans les tours du modèle et seulement vers l'adresse du fournisseur. Une conversation par
  une passerelle d'entreprise qui relaie les signatures du raisonnement est refusée après un
  redémarrage.
- **Les outils et le code de Google pour Gemini.** Le code que Google exécute pour le modèle et ce
  que ce code a affiché, ainsi que les entrées et les sorties des outils intégrés de Google (Google
  Search, contexte d'URL, Maps, File Search), sont désormais masqués, comme l'appel d'une fonction
  et son résultat ; la 0.10 les laissait tels qu'ils avaient été écrits. La réflexion du modèle
  reste toujours telle que le modèle l'a écrite.
- **Images et documents.** Une requête avec une image n'est envoyée qu'une fois que Latet en a lu le
  texte : sans la reconnaissance de texte, ou avec `ocr: off`, elle est refusée avec des mots qui
  nomment `latet ocr install`. `images: allow` n'envoie plus une image que Latet n'a pas lue, et les
  documents, l'audio et les images désignées par leur adresse sont refusés. Sur une requête que Latet
  ne fait que vérifier, chaque octet d'une image doit être expliqué : la position d'une photo, les
  notes du fabricant d'un appareil photo, une miniature, une seconde image et la vidéo d'une photo
  animée sont refusées, avec la façon de les retirer, et une image WebP d'origine est refusée ; les
  codes QR ne sont pas décodés. Les requêtes que Latet réécrit envoient les images réécrites, sans
  leurs métadonnées.
  Sur un serveur dont la reconnaissance de texte n'est pas disponible (elle n'a pas pu se charger),
  `latet_ocr_unread_total{reason="unavailable"}` compte une fois chaque requête ou tour WebSocket
  refusé, quel que soit le nombre d'images qu'il porte.
- **Un projet où Latet est désactivé n'envoie rien.** Ses requêtes sont refusées, en HTTP et par un
  WebSocket, avec des mots qui disent comment y réactiver Latet ou joindre directement le fournisseur.
  `latet project off` et l'interrupteur du tableau de bord le disent d'abord.
  `latet serve --passthrough` n'existe plus : l'option cachée s'arrête avec un message.
- **Projets de confiance et déclarés.** Un dossier qu'une requête nomme (`x-latet-project`, le dossier de
  travail qu'écrivent Codex, OpenCode et Gemini CLI) ne fait qu'ajouter de la protection : les
  assouplissements et les exceptions de requête de son projet ne s'appliquent pas, et un projet
  déclaré qui est désactivé est refusé. Un projet est de confiance par le lien du plugin de Claude Code, qui
  prend fin après 30 minutes sans appel, ou par une clé de lancement. Les appels de Claude Code avant
  le premier appel du plugin sont jugés avec vos seules règles.
- **Clés de lancement.** `latet claude`, `latet codex`, `latet opencode`, `latet gemini` et
  `latet copilot` donnent à l'agent une clé secrète de ce lancement, dans son propre réglage
  d'en-têtes, que Latet vérifie et retire ; Codex sur ses fournisseurs intégrés, Codex avant la 0.115,
  OpenCode avant la 1.19.5, Gemini CLI en mode ACP, Copilot CLI hors de Chat Completions et
  `latet run` n'en passent aucune, et la commande qui les lance
  le dit en une phrase. Une clé valide dans la sortie d'un outil est masquée comme le jeton de Latet.
  Le tableau de bord montre pour chaque requête si son projet était de confiance ou déclaré, et son
  lancement : *Lancé par Latet, clé vérifiée*, *Lancé par Latet, clé manquante*, *Lié par le plugin
  Claude Code* ou *Non lancé par Latet* ; `latet doctor` nomme les agents vus sans leur clé, et un
  Codex, un OpenCode ou un Gemini CLI trop ancien pour en porter une.
- **Exceptions de requête.** `request_exceptions` nomme exactement ce qu'elle laisse passer (un
  en-tête, un paramètre de requête ou un membre du corps, sur une destination et un profil de
  requête), pour chacune de vos requêtes ou, sous un lien de confiance, pour un projet. Chacune attend votre
  approbation, dure 30 jours par défaut et 90 au plus, avec un avertissement sept jours avant sa fin,
  ou est rendue permanente exprès, marquée comme telle et listée par `latet doctor` et
  `latet server status`. Une révision de profil qui change ce qu'une exception nomme la suspend
  jusqu'à ce que vous l'approuviez de nouveau. Dans la 0.11.0, aucune exception ne s'applique à un
  WebSocket, ni à un membre du corps dans un élément du fournisseur ou la source d'une image, et aucune
  ne nomme une route entière : le tableau de bord n'en propose aucune là. Avec l'historique désactivé, les requêtes que
  chacune a laissées passer sont comptées en mémoire, et additionnées entre les instances d'un
  serveur. Un serveur tient dans PostgreSQL un index des exceptions approuvées de chaque personne, que
  `latet server status` lit : identifiants, types de portée, fins et états seulement, jamais ce
  qu'une exception nomme ni sa description.
- **Couverture visible.** Chaque échange du tableau de bord dit comment sa requête a été couverte :
  bloquée, chaque partie lue, ou laissée passer par une règle ou une exception nommée, avec les
  en-têtes et les membres que son profil a retirés et son profil de requête. Un échange enregistré
  avant la 0.11 n'est jamais affiché comme vérifié : il dit *Enregistrée par une version antérieure de
  Latet. La part de cette requête qu'elle a lue n'a pas été enregistrée : elle n'est donc pas indiquée
  comme vérifiée.* Pas plus qu'un échange qui a laissé passer une partie sans la lire, ni une
  vérification du plugin Claude Code.
- **Ce que gardent les journaux.** Les journaux, les métadonnées de l'historique et les
  enregistrements des décisions d'un serveur gardent des catégories fixes et des modèles de route,
  jamais le nom d'un en-tête ou d'un outil, une valeur ni le chemin d'une requête tel qu'il a été
  envoyé.
- `latet doctor`, et le premier démarrage du daemon en 0.11 dans son journal, listent par type et par
  nombre ce que la 0.11 arrête et que la 0.10 envoyait : les projets où Latet est désactivé, la
  reconnaissance de texte non installée ou désactivée, `--passthrough` dans une entrée qui démarre
  Latet, et les appels de votre historique qu'aucun profil ne couvre.

- Les dossiers des projets dans vos réglages sont enregistrés sous une forme canonique : barres
  obliques inverses et lettre de lecteur en majuscule sous Windows, et aucun séparateur final
  (`C:/work/shop/` est enregistré comme `C:\work\shop`). L'identifiant de chaque projet ne change pas,
  pas plus que les réglages qui s'y appliquent.

- Le coffre-fort d'une personne sur un serveur est gardé entier en mémoire quand il contient 35 000
  valeurs ou moins au moment où son espace est construit (environ 1,6 Ko par valeur sur chaque
  instance et chaque worker qui sert la personne, comptés dans la mémoire de l'espace) : les textes
  de la personne sont masqués sans demander leurs valeurs à PostgreSQL, environ deux fois plus vite
  qu'en les cherchant. Au-delà de 35 000 valeurs, l'espace d'une personne garde en mémoire les valeurs
  que la personne a utilisées en dernier (`key_working_values`) et trouve toutes les autres dans
  PostgreSQL, comme le fait celui d'une clé d'API : l'espace d'une personne de 200 000 valeurs occupe
  24 Mo, là où celui de la 0.10.0 en occupait 495. Dans les deux cas, chaque requête demande d'abord
  à PostgreSQL ce que les autres instances ont changé, de sorte qu'une valeur gardée ou oubliée sur
  une instance est vue par la requête suivante sur n'importe quelle autre
  ([Exploitation du serveur](../concepts/server-operations/)).
- **Un serveur masque plus vite.** Les détecteurs passent moins de motifs sur chaque texte, les textes
  d'un appel de l'API pour les applications sont lus ensemble, et une instance trouve les valeurs
  d'une clé d'API ou d'une personne grâce aux empreintes des mots de son coffre-fort gardées en
  mémoire (environ 15 Mo pour un million de valeurs), en ne demandant à PostgreSQL que les mots qui
  peuvent être une valeur ou une valeur factice. Mesuré sur une instance de la machine de la
  documentation, une clé d'API de 200 000 valeurs masque 871 lignes de journal par seconde et en
  restaure 2 960, là où la 0.10.0, mesurée de la même façon, en masquait 350 et en restaurait 2 114 ;
  une de 1 000 000 de valeurs 773 et 2 967, contre 304 et 2 014 ; une nouvelle clé en masque 191,
  contre 153. L'objectif de 1 000 lignes par seconde à ces tailles n'est pas atteint
  ([À quelle vitesse](../applications/#à-quelle-vitesse)).
- **La mise à jour arrête le serveur une fois.** La 0.11 ajoute à chaque ligne de mot d'un
  coffre-fort une place pour son empreinte et pour le numéro de la modification qui l'a écrite en
  dernier : arrêtez
  chaque instance et chaque worker, lancez `latet server migrate` une fois et démarrez-les avec la
  0.11. Un coffre-fort gardé par la 0.10 reçoit ses empreintes après le redémarrage, en arrière-plan,
  une fois, une instance à la fois, pendant que ses requêtes et ses appels sont servis par la
  recherche dans PostgreSQL, plus lentement, aucun refusé ; chaque instance construit ensuite son
  index des empreintes, en 1,5 seconde pour 1 000 000 de valeurs
  ([Mettre à jour un serveur](../applications/#mettre-à-jour-un-serveur)).
- `latet server migrate`, et `latet server init` sur des tables pour lesquelles une migration est
  due, ne changent rien tant qu'une instance du serveur est en vie, de la 0.10 ou de la 0.11, ou tant
  que Valkey ne répond pas : ils disent combien d'instances sont en vie et de quelle version, et se
  terminent avec 2. Une instance de la 0.10 compte comme en vie pendant 30 secondes après son arrêt.
  Une fois les migrations appliquées, ils interrogent de nouveau, et quand une instance est devenue en
  vie entre-temps ils le disent et se terminent avec une erreur (`migrate` 1, `init` 2) : une instance
  de la 0.10 laissée en marche sur les tables de la 0.11 continuerait à servir des requêtes sans les
  lire comme le fait la 0.11.
- `latet server status` liste une instance de Latet 0.10 encore en vie à côté de celles de la 0.11,
  par son identifiant, comme Latet 0.10 ou antérieure, et dit quand sa liste a été coupée à sa borne
  (`instances: the list is partial, cut at its bound: an instance may be alive and not listed`, et
  `instances_whole` false dans sa réponse).
- **Lire chaque partie d'une requête coûte du temps.** Mesuré sur une instance, en médiane, par
  rapport à la même version sans cette lecture : une petite requête de discussion prend environ 1 ms
  de plus sur un ordinateur (2,02 ms contre 0,94) et sur un serveur (6,99 ms contre 5,95) ; une
  requête de 4 000 emplacements prend 3,8 fois plus de temps sur un ordinateur (362 ms contre 96) et
  1,4 fois sur un serveur ; une requête de 500 textes déjà masqués et d'un nouveau 2,8 fois sur un
  ordinateur (36 ms contre 13) et 1,16 fois sur un serveur.
- `latet server run --workers N` (ou le réglage `workers`) exécute N instances du serveur sur une machine, sur
  le même port, chacune dans son propre processus, pour qu'un serveur utilise davantage de ses cœurs. Sous
  Linux, chaque worker écoute sur le port avec un socket à lui, et le noyau répartit les nouvelles connexions
  entre eux selon un hachage des adresses et des ports de chaque connexion : de nombreuses connexions se
  répartissent également, quelques connexions longues, comme celles d'un répartiteur de charge, peuvent encore
  tomber inégalement. Le processus qui lance les workers garde le port tout le temps, et seuls des programmes
  qui tournent sous l'utilisateur du serveur peuvent y écouter à côté d'eux : cet utilisateur n'exécute donc que
  Latet. Mesuré sous Linux par l'API pour les applications, huit workers masquent 6,28 fois ce qu'en masque un
  seul et restaurent 5,21 fois, et chacun occupe de 185 à 227 Mo avec l'espace d'une clé d'API de 200 000
  valeurs. Plusieurs workers sont refusés sous Windows, et sous macOS ils partagent un socket ([Exploitation du
  serveur](../concepts/server-operations/), Plusieurs instances sur une machine).
- Corrigé : `latet upgrade` ne nommait, dans ce qu'il installait, que la détection des noms et le texte
  des images, et uv, qui installe un outil avec exactement les composants optionnels que nomme son
  exigence, retirait les autres : un serveur installé avec `latet[server]` qu'il mettait à jour perdait
  psycopg et redis, et `latet server run` refusait alors de démarrer. La mise à jour nomme maintenant
  chaque composant optionnel qu'a le Latet installé, comme les liste l'enregistrement d'uv de son
  installation (là où cet enregistrement manque ou ne peut pas être lu, chaque composant dont les
  paquets sont tous installés), à côté de la détection des noms et du texte des images ; là où ces deux
  ne peuvent pas être installés, les autres restent. `--to` et la fenêtre propre à la mise à jour sous
  Windows les gardent aussi, de même que les scripts d'installation, relancés sur un Latet installé
  avec d'autres composants, comme uv les liste (un uv trop ancien pour les lister n'en donne aucun,
  comme avant).

  Une mise à jour exécute le code de la version installée, donc un Latet jusqu'à la 0.10.4 ne nomme
  encore que la détection des noms et le texte des images en passant à cette version. Un serveur en
  0.10.4 ou antérieure prend donc cette version une fois par un autre moyen : la commande avec laquelle
  il a été installé, qui nomme `server` et ses dossiers `UV_*`, ou le script d'installation récupéré de
  nouveau sur GitHub et lancé avec ces variables. Un serveur dont la mise à jour a déjà retiré `server`
  le récupère avec cette commande ([Exploitation du serveur](../concepts/server-operations/), Mettre à
  jour un Latet installé comme service système). Là où le composant manque, `latet server run` donne
  maintenant cette commande avec les autres composants dedans, et `latet upgrade` et le Dépannage
  disent quels composants nomme `LATET_SOURCE` pour une installation à la main.
- Corrigé : `latet upgrade` installait dans le dossier d'outils propre à uv, quel que soit le dossier
  du Latet qui tourne : un serveur installé avec un `UV_TOOL_DIR` à lui, comme le dit Exploitation du
  serveur, n'était jamais mis à jour, et un second Latet était installé et démarré dans le dossier
  personnel du compte qui lançait la commande. `latet upgrade` s'arrête maintenant là avant que rien ne
  change, et affiche la commande à lancer à la place, avec les dossiers qu'il a trouvés. Exploitation
  du serveur a une nouvelle section sur la mise à jour d'un Latet installé comme service système, et
  l'Installation y renvoie un serveur.

## 0.10.4 (2026-11-04)

- Corrigé : sous Windows, la détection locale des noms pouvait cesser de trouver des noms quand
  Latet tournait dans une application installée comme paquet, comme l'application de bureau de
  Claude. Windows garde les fichiers d'une telle application dans un dossier propre à l'application
  (`...\Packages\Claude_...\LocalCache\Local\latet`) et les montre à l'emplacement habituel : le
  dossier du modèle de noms pouvait donc se trouver à l'emplacement habituel alors que ses fichiers
  étaient dans le dossier de l'application, y compris quand on l'atteignait par un lien vers
  l'emplacement habituel. ONNX Runtime, à partir de la version 1.24 (une installation reçoit
  maintenant la 1.30.0), refusait alors de charger le modèle ("External data path escapes model
  directory"), et les requêtes continuaient avec les noms laissés en clair : seul le journal du
  daemon disait que le modèle local de noms n'avait pas pu être chargé. Latet ouvre maintenant le
  modèle depuis l'endroit où se trouve vraiment son fichier, et les noms sont de nouveau trouvés.
  Dans tous les autres cas, le modèle se charge comme avant.

## 0.10.3 (2026-10-29)

- Corrigé : sur un serveur Latet, un enregistrement des réglages qui vérifie les noms des destinations
  (depuis le tableau de bord ou l'administration) lançait la recherche du nom suivant après qu'une
  recherche avait épuisé tout le temps de l'enregistrement, quand l'horloge du système n'avait pas
  encore avancé (vu sous Windows). Il n'en lance plus aucune : ces noms sont vérifiés quand le serveur
  se connecte, comme l'étaient déjà les noms qui ne répondent pas à temps.
- La page [sécurité](../security/) explique comment Latet regroupe les requêtes en conversations : les
  en-têtes et les champs qu'il lit, le début de l'historique qu'il utilise quand il n'y en a pas,
  pourquoi deux discussions qui commencent de la même façon peuvent partager une conversation et
  restaurer les valeurs l'une de l'autre, et que chaque identité d'un serveur a son propre coffre-fort
  et ses propres conversations.
- Une version n'est publiée qu'une fois que la CI complète de son commit exact sur `main` a réussi : le
  workflow de publication le vérifie avant de construire quoi que ce soit, et s'arrête sinon. La
  nouvelle page [Publier Latet](../releasing/) décrit les étapes, les guides de contribution y
  renvoient, et le modèle de pull request demande quelles vérifications ont été lancées, qui a relu la
  modification et où sont les preuves.

## 0.10.2 (2026-10-28)

- Corrigé : un secret de moins de douze caractères (`password=1234`, `token=ab12f3`) recevait une
  valeur factice de sa propre forme, quatre chiffres ou six chiffres hexadécimaux, qu'un texte
  ultérieur pouvait contenir par hasard dans un identifiant ou un nombre. L'unmask de l'API des
  applications, qui lit chaque valeur factice du coffre-fort d'une clé, y mettait alors le secret : une
  ligne de journal qui ne l'avait jamais contenu revenait modifiée (`request_id=347bf309420a2290` en
  `347bf573020a2290`), et son mask prenait la valeur factice trouvée dans un mot pour une valeur à
  part entière. Un tel secret reçoit maintenant une valeur factice plus longue des mêmes sortes, ses
  signes à leur place : quinze chiffres pour un nombre (son signe et sa virgule décimale gardés, pour
  qu'un nombre JSON reste un nombre), douze chiffres hexadécimaux pour une valeur hexadécimale, sinon
  douze lettres et chiffres. Un secret de douze caractères ou plus, et les données personnelles,
  gardent des valeurs factices de leur forme. Une valeur factice courte donnée auparavant (huit
  caractères ou moins) reste, comme toute valeur factice. Une conversation, sur un ordinateur ou un
  serveur, la remplace comme avant, y compris à l'intérieur d'un mot, puisqu'elle ne restaure que les
  valeurs factices qu'on lui a montrées. L'unmask de l'API des applications ne la remplace que là où
  elle est un mot entier, sans lettre, chiffre ni trait de soulignement à côté : là où la valeur d'un
  tel secret a été masquée dans un mot ou un nombre plus long (`postgres` dans `postgresql://`,
  `1234` dans `order_id=9912343`), unmask y laisse sa valeur factice. Une valeur factice de 9 à 11
  caractères est remplacée comme avant partout. Un reconnaisseur à vous de la classe `secret` garde la
  valeur factice que donne sa règle, de la forme de la valeur ; une de huit caractères ou moins est
  remplacée comme une valeur factice courte donnée auparavant. Mettez à jour chaque instance d'un
  serveur : une qui exécute encore la 0.10.0 donne des valeurs factices courtes aux nouveaux secrets
  courts, et celles-ci restent aussi.
- Corrigé : une requête que Latet refuse avant de la masquer (son masquage échoue ou, sur un serveur,
  son corps serait décodé au-delà de `max_request_mb`) apparaissait dans l'Historique comme envoyée
  sans lecture, avec une erreur, alors que rien n'avait été envoyé. Elle apparaît maintenant comme
  bloquée et non envoyée, avec sa raison dans les mots de Latet et la taille de son corps, et sur un
  serveur la métrique des arrêts (`latet_agent_stops_total`) la compte.
- Corrigé : un texte masqué avant que le coffre-fort n'apprenne une valeur autour d'une valeur déjà
  masquée en lui laissait le reste de cette valeur en clair quand il était masqué de nouveau. Un IBAN
  collé à des lettres des deux côtés (`MarioIT60X0542811101000000123456Ferri`) qui contenait un secret
  connu du coffre-fort n'avait que ce secret masqué ; une fois qu'un texte ultérieur avait appris
  l'IBAN entier au coffre-fort, le même texte masqué de nouveau comme il l'avait été (par un appel
  ultérieur aux applications, dans une nouvelle conversation, ou dans le même appel ou la même
  requête) montrait encore les autres caractères de l'IBAN. Un nom appris entier (`Mario Rossi`) autour
  d'un nom de famille masqué auparavant (`Rossi`) laissait `Mario` en clair de la même façon. La
  vérification finale ne l'arrêtait pas, puisqu'aucune valeur entière n'était en clair. Un tel texte
  est maintenant masqué de nouveau, entièrement. Le texte d'une conversation qui n'est jamais parti (sa
  requête bloquée ou abandonnée) est masqué à neuf aussi ; un texte qui est parti est renvoyé tel qu'il
  est parti, comme avant.
