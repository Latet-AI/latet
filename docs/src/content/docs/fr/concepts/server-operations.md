---
title: Exploitation du serveur
description: Gérer le stockage, le réseau, les clés, les limites et l'observabilité d'un serveur Latet.
---

Ces exigences s'appliquent à chaque instance d'un serveur Latet configuré. Conservez
la même adresse HTTPS publique, la même base PostgreSQL, le même Valkey et la même clé
principale sur toutes les instances. [Latet sur un serveur](../server/) explique les
données qui atteignent le serveur et celles qui restent lisibles dans ses systèmes de stockage.

## Configuration et clés

`server.yaml` contient les réglages d'instance. `--config` choisit le fichier pour les
commandes serveur ; `LATET_SERVER_CONFIG` le choisit par l'environnement. Les variables
`LATET_SERVER_*` correspondantes remplacent les valeurs du fichier. Les réglages d'instance
sont distincts des réglages partagés et des réglages et règles propres à chaque identité,
conservés dans PostgreSQL.
Le [tableau généré des réglages du serveur](../../../reference/configuration/#server-settings), en
anglais, présente chaque réglage d'instance, sa valeur par défaut et son rôle.

Fournissez la clé principale par `master_key_file` ou l'entrée d'environnement prise en
charge pour cette clé. Préférez un fichier secret protégé ; ne la mettez pas dans un
dépôt ni sur une ligne de commande. Toutes les instances ont besoin de la même clé.
Sauvegardez-la séparément avec un accès restreint : remplacer le fichier par une nouvelle
clé aléatoire ne renouvelle pas le chiffrement des données et rend les données existantes illisibles.
Une entrée du coffre-fort qui ne s'ouvre pas (scellée avec une autre clé, ou modifiée dans la base de
données) est laissée de côté : le journal donne son identifiant, jamais sa valeur, et le masquage
continue avec les autres entrées.

Utilisez `database_password_file`, `valkey_password_file`, `metrics_token_file` et
`reviewer_key_file` pour les secrets correspondants. La clé du relecteur est lue une
fois au démarrage et envoyée uniquement au relecteur partagé choisi par les administrateurs.
Elle doit être l'identifiant secret de ce relecteur, jamais une clé principale ni un
jeton d'administration. Le serveur ne cherche pas la clé du relecteur dans l'environnement,
le trousseau ou une clé locale enregistrée d'une personne.

## Services système

Installez le paquet serveur dans un emplacement de confiance à l'échelle du système,
hors des dossiers personnels. Préparez `server.yaml` avec les URL, chemins de fichiers
secrets et réglages TLS décrits plus haut ; le service doit pouvoir lire ces fichiers
protégés. Créez d'abord la clé principale et lancez l'initialisation dans votre terminal administrateur
privé : le premier jeton d'administration est affiché une fois. Ne conservez pas cette
sortie dans des journaux partagés.

Sous Linux, quelques étapes viennent d'abord, en tant que root. Installez Latet avec le composant
optionnel `server` pour toute la machine : les dossiers d'uv pour les outils, les commandes et Python,
tous hors des dossiers personnels. Créez l'utilisateur et le groupe `latet` sous lesquels
tourne le service, puis le dossier qui contient les réglages et les secrets, avec la clé
principale et le mot de passe de la base de données :

```sh
UV_TOOL_DIR=/opt/latet/tools UV_TOOL_BIN_DIR=/usr/local/bin UV_PYTHON_INSTALL_DIR=/opt/latet/python \
  uv tool install --python ">=3.12,<3.15" "latet[server] @ https://github.com/Latet-AI/latet/releases/download/vX.Y.Z/latet-X.Y.Z-py3-none-any.whl"
useradd --system --user-group --no-create-home --shell /usr/sbin/nologin latet
install -d -m 0750 -o root -g latet /etc/latet
(umask 077 && openssl rand -base64 32 > /etc/latet/master.key)
(umask 077 && openssl rand -hex 32 > /etc/latet/db.password)   # or the password your database administrator gives
```

Mettez le mot de passe de Valkey dans `/etc/latet/valkey.password`, et le certificat TLS avec sa
clé dans `/etc/latet/server.crt` et `/etc/latet/server.key`. Écrivez ensuite
`/etc/latet/server.yaml` ; en voici un minimal pour un service sur l'hôte :

```yaml
url: https://latet.acme.lan
database_url: postgresql://latet@db.acme.lan:5432/latet?sslmode=verify-full&sslrootcert=system
database_password_file: /etc/latet/db.password
valkey_url: rediss://valkey.acme.lan:6379/0
valkey_password_file: /etc/latet/valkey.password
master_key_file: /etc/latet/master.key
certificate: /etc/latet/server.crt
key: /etc/latet/server.key
```

Donnez `server.yaml` et chaque fichier secret qu'il nomme, `key` compris, à root et au groupe
`latet`, lisibles par eux seuls (`0640`, ou `0440`) :

```sh
cd /etc/latet
chown root:latet server.yaml master.key db.password valkey.password server.key
chmod 0640 server.yaml master.key db.password valkey.password server.key
```

Ajoutez les composants optionnels `ner` et `ocr` pour la détection des noms et la reconnaissance
de texte. L'installation du service signale celles de ces conditions qui ne sont pas remplies : une installation sous un
dossier personnel, aucun utilisateur ou groupe `latet`, ou un fichier avec un autre
propriétaire ou un autre mode.

La configuration par défaut est `/etc/latet/server.yaml`, l'unité `latet-server` et le
dossier de données `/var/lib/latet` :

```sh
latet server init --config /etc/latet/server.yaml
latet server service install --config /etc/latet/server.yaml --print
latet server service install --config /etc/latet/server.yaml
systemctl start latet-server
```

Sous Windows, la configuration par défaut est `C:/ProgramData/Latet/server.yaml`.
Le service s'exécute sous `NT SERVICE\LatetServer`, avec des ACL de dossiers protégées.
Son journal est `C:/ProgramData/Latet/logs/server.log`, avec rotation sur cinq fichiers
de 10 Mio :

```powershell
latet server init --config C:/ProgramData/Latet/server.yaml
latet server service install --config C:/ProgramData/Latet/server.yaml --print
latet server service install --config C:/ProgramData/Latet/server.yaml
Start-Service LatetServer
```

`--print` affiche le plan sans installer. L'installation nécessite root sous Linux ou
les droits administrateur sous Windows et active le service au démarrage ; démarrez-le
explicitement quand vous êtes prêt. Les appels d'agents sont refusés même avec `--print`
ou `--yes`. Dans votre propre terminal, l'installation demande confirmation avant de
modifier quoi que ce soit, avec `--yes` ou sans ; `--yes` permet à un script à vous, sans
terminal, d'installer sans la question. L'installation dans un conteneur est refusée. Ces
commandes décrivent la procédure, pas un service déjà installé sur votre machine.

## Le profil serveur de Compose

Utilisez `compose.yaml` et `deploy/Caddyfile` du dépôt. Préparez un dossier hôte privé
`secrets/` : sous POSIX, il appartient à l'administrateur avec le mode `0700` ; les
fichiers montés individuellement ont le mode `0444` pour que chaque utilisateur de
conteneur puisse les lire. Sous Windows, limitez les ACL des dossiers et fichiers aux
administrateurs et au compte du service Docker qui en a besoin. Les secrets montés par
Compose ne remappent ni propriétaires ni modes ; mettre tous les fichiers en `0600`
peut les rendre illisibles dans les conteneurs.

Créez `master.key` (32 octets aléatoires en base64), `db-admin.password`, `db.password`,
`valkey.password` et `metrics.token` dans ce dossier avant l'initialisation. Utilisez des
valeurs aléatoires robustes ; `db.password` et `valkey.password` doivent être hexadécimaux
pour les commandes de démarrage fournies (`openssl rand -hex 32`). Ne remplacez jamais une
clé principale existante pour faciliter l'installation. Le fichier facultatif `reviewer.key`
nécessite de décommenter ensemble son réglage, son montage et sa définition de secret. Ces
secrets viennent uniquement de fichiers, sans repli sur l'environnement. Fournissez les
fichiers TLS dans `certs/` et protégez la clé privée.

Les instances se connectent à PostgreSQL avec le rôle `latet`, qui n'est pas un
superutilisateur. Sur un nouveau volume de données, `deploy/postgres-init.sh` le crée avec le
mot de passe de `db.password`, comme propriétaire de la base `latet`. Le superutilisateur de
PostgreSQL, `postgres`, a `db-admin.password`, qu'aucune instance ne reçoit : une instance
compromise ne peut pas lancer de programme dans le conteneur de la base (`COPY … PROGRAM`
demande un superutilisateur). Le script ne tourne que tant que le volume est neuf et ne
modifie aucune base existante. Un déploiement dont le volume a été créé avant garde `latet`
comme superutilisateur de PostgreSQL, un attribut que PostgreSQL ne laisse jamais perdre à ce
rôle (`ALTER ROLE latet NOSUPERUSER` est refusé) : pour le faire passer à la nouvelle
configuration, exportez la base avec `pg_dump --no-owner --no-privileges`, démarrez PostgreSQL
sur un nouveau volume et restaurez l'export en tant que `latet`.

Écrivez l'adresse du serveur dans un fichier nommé `.env` à côté de `compose.yaml`, que Compose
lit pour chaque commande, afin qu'une mise à jour lancée plus tard depuis un autre terminal la
conserve (il ne contient aucun secret) :

```sh
printf 'LATET_SERVER_URL=https://latet.acme.lan\nLATET_SERVER_HOST=latet.acme.lan\n' > .env
```

Cet exemple pour shell POSIX choisit le projet `latet`, avec le réseau interne
`latet_latet-back`. L'initialisation utilise `--log-driver none` de Docker car elle
affiche le jeton d'administration ; gardez le terminal privé et transférez ce jeton dans
votre magasin de secrets. C'est une personne qui lance l'initialisation, dans son propre terminal,
jamais un agent IA : qui la lance détient le jeton d'administration, et, dans un conteneur, le
garde-fou de Latet contre les agents qui lancent des commandes d'administration ne peut pas savoir
qui la lance.
Vérifiez la réussite avant de démarrer les instances :

```sh
# --wait returns only once PostgreSQL and Valkey are healthy (at most 120 s): go on only if it succeeds
docker compose -p latet --profile server up -d --wait --wait-timeout 120 postgres valkey
docker run --rm --log-driver none --network latet_latet-back \
  --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true \
  --mount "type=bind,source=$PWD/secrets/master.key,target=/run/secrets/latet-master-key,readonly" \
  --mount "type=bind,source=$PWD/secrets/db.password,target=/run/secrets/latet-db-password,readonly" \
  --mount "type=bind,source=$PWD/secrets/valkey.password,target=/run/secrets/latet-valkey-password,readonly" \
  --mount "type=bind,source=$PWD/secrets/metrics.token,target=/run/secrets/latet-metrics-token,readonly" \
  --env LATET_SERVER_URL=https://latet.acme.lan \
  --env LATET_SERVER_DATABASE_URL=postgresql://latet@postgres:5432/latet \
  --env LATET_SERVER_DATABASE_PASSWORD_FILE=/run/secrets/latet-db-password \
  --env LATET_SERVER_DATABASE_PRIVATE_NETWORK=1 \
  --env LATET_SERVER_VALKEY_URL=redis://valkey:6379/0 \
  --env LATET_SERVER_VALKEY_PASSWORD_FILE=/run/secrets/latet-valkey-password \
  --env LATET_SERVER_VALKEY_PRIVATE_NETWORK=1 \
  --env LATET_MASTER_KEY_FILE=/run/secrets/latet-master-key \
  --env LATET_SERVER_METRICS_TOKEN_FILE=/run/secrets/latet-metrics-token \
  ghcr.io/latet-ai/latet:latest server init
```

Après une initialisation réussie, démarrez les instances et Caddy :

```sh
docker compose -p latet --profile server up -d latet-server-1 latet-server-2 caddy
```

Dans le profil serveur, seul Caddy publie un port : `443`. Le service séparé `latet`,
prévu par défaut pour une machine, reste dans le fichier Compose ; la liste explicite ci-dessus ne le démarre pas.
Le réseau frontal est `172.28.0.0/24`, avec allocation automatique dans
`172.28.0.128/25` ; l'adresse fixe de Caddy, `172.28.0.2`, est hors de cette plage
et constitue le seul proxy de confiance. Le réseau arrière est interne.

Caddy utilise les fichiers TLS fournis, une limite de requête de **32 Mio**, la transmission
immédiate des flux et les mises à niveau WebSocket. Gardez les journaux d'accès désactivés
et conservez l'exclusion globale `log default { exclude http.log.error }` : sinon les
erreurs du proxy peuvent journaliser les URI et les en-têtes d'authentification personnalisés.
Le Caddy fourni n'a pas de limiteur de débit ; les limites par client relèvent d'un proxy
externe ou d'un WAF.

Les conteneurs serveur utilisent des journaux JSON-file bornés et non bloquants.
Les instances tournent sous l'utilisateur non privilégié de l'image, uid et gid `10001`,
jamais en root. Elles ont une racine en lecture seule, des capacités supprimées et un `/tmp`
temporaire ; cet exemple n'impose pas de limite mémoire aux instances de production.
Prévoyez la mémoire nécessaire aux espaces, aux modèles et aux traitements OCR simultanés,
plutôt que de reprendre les limites des tests de fumée. Valkey a une mémoire bornée avec `noeviction`.
L'image inclut ses mentions des composants tiers.

## PostgreSQL et Valkey

Pour PostgreSQL hors de la machine de l'instance, utilisez TLS vérifié dans l'URL de
connexion, par exemple `?sslmode=verify-full&sslrootcert=system`, ou indiquez le fichier
du certificat de confiance. `verify-full` sans `sslrootcert` ne suffit pas ici. Les URL
sans hôte et les connexions par nom de service sont refusées ; les variables `PG*` ne
complètent pas les réglages manquants. Encodez les caractères réservés des mots de passe
dans les URL avec l'encodage pour cent, ou utilisez le fichier de mot de passe. Le délai
de connexion n'inclut pas la résolution DNS.

Utilisez Valkey 7.2 ou une version ultérieure, ou Redis 7, comme un seul serveur logique ; les réplicas
sont possibles, Cluster n'est pas pris en charge. Les scripts travaillent sur plusieurs
préfixes de clés. Réglez `maxmemory-policy` sur `noeviction`, prévoyez de la mémoire pour
les espaces attendus et surveillez la capacité. Perdre l'état de coordination n'équivaut
pas à évincer un cache applicatif sans conséquence.

Exigez l'authentification et TLS vérifié (`rediss://`) lorsque Valkey est hors de la machine
de l'instance. Les exceptions `database_private_network`, `valkey_private_network` et
`valkey_unauthenticated` sont des décisions explicites pour des services que seules les
instances prévues peuvent atteindre ; ne les utilisez pas pour masquer une erreur de
certificat ou d'authentification sur un réseau partagé ordinaire.

Avant d'utiliser cette procédure, vérifiez que l'utilisateur Valkey `latet` n'existe pas.
Elle crée un nouvel utilisateur ; s'il existe déjà, arrêtez-vous et faites examiner son
ACL, ses mots de passe et ses sélecteurs par l'opérateur. Appliquer la commande à un
utilisateur existant complète sa configuration ; cette procédure ne la réinitialise pas
et ne renouvelle pas ses mots de passe.

Attribuez à l'application un utilisateur Valkey dédié avec cette ACL. Elle utilise
l'espace de noms par défaut `latet:` ; remplacez le texte d'exemple `password` au moyen d'une
connexion d'administration protégée. C'est une commande Valkey, pas une commande shell :
gardez le vrai secret hors des arguments du shell, de l'historique et des dépôts.

```text
ACL SETUSER latet on >password ~latet:* resetchannels &latet:identity:* &latet:approvals:* &latet:feed:* &latet:shared &latet:identities &latet:signins &latet:beat +@all -@dangerous -monitor -config -keys -debug
```

Conservez littéralement les motifs d'abonnement : les abonnements par motif exigent ces
autorisations exactes. Les scripts Lua et `SCAN` restent disponibles pour la coordination
et la purge ciblée ; `MONITOR`, `CONFIG`, `KEYS` et `DEBUG` sont refusés. Un test automatisé
isolé vérifie cette recette en remplaçant uniquement l'utilisateur, le mot de passe et
l'espace de noms ; il n'examine ni ne configure votre service déployé.

Exécutez les migrations en tant que propriétaire du schéma. La première crée le schéma
et nécessite `CREATE` sur la base ; les suivantes n'ont pas besoin de ce droit de création.
Le verrou de migration attend au plus 600 secondes. Un rôle applicatif sans `DELETE`
sur `audit` et `audit_anchor` ne peut pas purger le journal d'administration : accordez
ces droits ou conservez le rôle du propriétaire pour les instances. Gardez une sauvegarde
récupérable avant une mise à jour. Un pooler de connexions doit préserver les
`options` de démarrage PostgreSQL requises.

### Dimensionner Valkey

Les budgets en octets par identité sont de 32 Mio pour les textes tels qu'ils sont sortis,
32 Mio pour les textes du modèle, 32 Mio pour leurs lignes, 64 Mio pour la file d'approbation
et 16 Mio pour les événements du flux stockés par référence. Leur somme, **176 Mio, n'est pas
une limite de mémoire totale**. D'autres familles sont limitées en nombre d'entrées : la taille
de leurs enregistrements compte aussi. Les conversations admettent 1 000 000 de champs et
textes approuvés répartis sur au plus 10 000 conversations. Les marques de blocs vérifiés et
enregistrés admettent 200 000 entrées chacune ; les textes du modèle et leurs lignes 50 000
chacun dans leurs budgets ; les notes indiquant que le modèle a écrit un texte et les
associations de réponses 50 000 chacune, les sessions AWS 200 et les sessions du tableau de
bord 10 par personne.
Les textes du modèle sont ses sorties que Latet a restaurées, conservées pour les reconnaître
lorsqu'elles reviennent dans une requête ultérieure, avec les identifiants des valeurs restaurées
dedans ; leurs lignes sont celles d'au moins 16 caractères qui contenaient une valeur rendue par
Latet, chacune conservée par un hachage à clé avec les identifiants de ces valeurs
([une fois une valeur rendue](../production-data/#une-fois-une-valeur-rendue)). Les deux sont
gardés une semaine après leur dernière utilisation. Les notes indiquant que le modèle a écrit un
texte, que lit la vérification finale, sont gardées une heure. Pour qu'un *Oublier* les trouve,
chaque enregistrement d'un texte du modèle et chaque ligne sont aussi listés par les identifiants
des entrées du coffre-fort qu'ils nomment (`records-named:`, `lines-named:`, et une liste à côté
de la taille de chaque enregistrement) : ces identifiants sont en clair dans Valkey, comme le sont
déjà les identifiants des entrées d'une conversation ; les textes et les lignes sont scellés.

Ce sont des exemples de planification, pas des mesures. On suppose 256 octets alloués
par entrée de conversation et 192 par marque de bloc. Les autres tailles désignent le
texte en clair encodé : les estimations ajoutent les 30 octets de la structure de chiffrement,
l'arrondi d'allocation et 256 octets estimés pour la clé et l'index. Les cinq budgets
en octets comptent déjà ces coûts.

| Famille | Exemple d'occupation modérée | Nombres saturés, mêmes tailles d'enregistrement |
| --- | --- | --- |
| Textes / textes du modèle / leurs lignes / file / événements | 8 / 8 / 2 / 8 / 1 Mio | 32 / 32 / 32 / 64 / 16 Mio |
| Entrées de conversation | 20 000 de 256 octets | 1 000 000 de 256 octets |
| Marques vérifiées / enregistrées | 10 000 chacune de 192 octets | 200 000 chacune de 192 octets |
| Notes indiquant que le modèle a écrit un texte | 5 000 de 1 octet | 50 000 de 1 octet |
| Associations de réponses | 5 000 de 64 octets | 50 000 de 64 octets |
| Sessions AWS | 10 de 2 Kio | 200 de 2 Kio |
| Sessions du tableau de bord | 2 de 128 octets | 10 de 128 octets |
| **Sous-total modélisé par identité** | **38,70 Mio** | **525,21 Mio** |

Une réserve illustrative de 50 % donne 58,05 et 787,81 Mio par identité, soit environ
5,67 et 76,93 Gio pour 100 identités. Prévoyez séparément la mémoire de base de Valkey,
les connexions, la réplication ou la persistance et les structures restantes ou la fragmentation
qui dépassent cette réserve. Comptez les identités dont les données sont encore conservées,
pas seulement celles qui envoient des requêtes maintenant. Les caches applicatifs et les
modèles OCR nécessitent leur propre RAM.

L'exemple saturé **n'est pas le pire cas absolu** : la petite taille de ses enregistrements
est une hypothèse. Les textes du modèle et leurs lignes sont limités en octets, comme les textes
tels qu'ils sont sortis ; les familles limitées en nombre seulement ne le sont pas, et une longue
clé de conversation ou un long chemin de dossier peut dépasser la taille supposée. Gardez
`noeviction`, surveillez tailles et occupation réelles, et dimensionnez
pour la charge admise ; ne promettez pas un plafond de mémoire réduit par identité d'après les
seuls nombres d'entrées.

Latet 0.11 ajoute trois sortes de clés, chacune bornée, aucune ne contenant un texte, une valeur ou
une valeur factice :

- **Ce que le fournisseur a donné à une conversation** (signatures du raisonnement, raisonnement
  chiffré, compactages), sous forme de hachages à clé, pour que le tour suivant passe sur n'importe
  quelle instance : au plus 20 000 entrées et 4 Mio par identité, et 256 Mio pour tout le serveur,
  gardés une semaine après leur dernière utilisation. Une écriture que Valkey refuse (une limite, ou
  `noeviction` à court de mémoire) n'enregistre rien : un tel élément est alors admis par la règle
  intégrée pour les champs chiffrés du fournisseur là où elle s'applique, ou refusé, jamais avec une réponse
  `503`.
- **Les clés de lancement** des agents lancés par Latet sur les machines connectées : un
  enregistrement scellé d'au plus 16 Kio par lancement ouvert à ce moment, au plus 64 à la fois par
  identité. Quand la réponse de Valkey sur un lancement se perd, ou que son instance s'arrête en cours
  de route, le lancement garde sa place parmi les 64 pendant environ six minutes ; ensuite, n'importe
  quelle instance y met fin et libère la place. PostgreSQL garde une petite entrée par lancement, avec
  des identifiants, des heures et des hachages à clé seulement, au plus 256 par identité et 4 096 pour
  tout le serveur : elle disparaît quand la sortie de l'agent est confirmée, ou un jour après la fin du
  lancement.
- **Les exceptions de requête utilisées pendant que l'historique est désactivé** : une ligne par
  instance et par identité, avec des identifiants et des nombres seulement, rafraîchie quand l'instance
  vérifie ses espaces et disparue 30 secondes après l'arrêt de l'instance. Valkey tel que le livre le
  profil Compose ne garde rien sur disque (`save ""`, `appendonly no`) ; un opérateur qui active sa
  persistance écrit ces comptes sur disque.

## HTTPS, proxys et capacité

Terminez TLS à l'instance ou au répartiteur de charge. Réglez `forwarded_allow_ips` sur
les proxys réellement fiables, jamais `*` ; les en-têtes transférés depuis d'autres
adresses ne sont pas considérés comme fiables. Synchronisez les horloges avec un écart
de 60 secondes au plus. Restreignez séparément l'accès direct aux fournisseurs si le
serveur est le point de contrôle obligatoire de l'entreprise.

La limite par défaut du corps d'une requête est de 32 Mio. `requests_in_flight` vaut 16
par identité sur une instance, avec des quotas séparés pour les destinations, le tableau
de bord, le bridge et l'API pour les applications. Les requêtes longues et les flux ont leurs propres limites. Un
refus de capacité appelle une vérification de la charge et des limites, pas la désactivation
de la protection. Une instance qui s'arrête cesse d'abord d'accepter de nouvelles connexions,
puis termine aussitôt ce qui reste ouvert tant que son client reste : le flux d'un tableau de
bord, l'attente de votre décision dans le Relecteur en direct, les connexions qu'un agent lancé
par Latet garde ouvertes. Chaque client se reconnecte, par le répartiteur de charge, à une autre
instance, qui reprend la clé de lancement de l'agent et sa session AWS. Une réponse d'un modèle
en cours a 30 secondes pour se terminer et est coupée ensuite, les clients doivent donc toujours
gérer la déconnexion. Sans autre instance, un agent ne garde sa clé de lancement que si une
instance le sert à nouveau dans les 40 secondes qui suivent l'arrêt ; ensuite, ses requêtes sont
refusées jusqu'à ce qu'il soit relancé.

Une instance fait l'essentiel de son travail sur un seul cœur du processeur. Une machine qui a plus de
cœurs sert davantage avec plusieurs workers sous Linux ([plus bas](#plusieurs-instances-sur-une-machine)),
et un serveur sert davantage avec plus d'instances derrière le répartiteur de charge.
[À quelle vitesse](../../applications/#à-quelle-vitesse) donne ce qu'une instance et plusieurs
workers ont masqué par l'API pour les applications sur la machine de mesure.

Latet 0.11 lit chaque partie de chaque requête qu'il transmet
([Passer à la 0.11](../../getting-started/upgrading-to-0-11/)), ce qui coûte du temps sur chacune.
Mesuré avec une instance sous Windows sur cette machine, en médiane, par rapport à la même version
sans cette lecture : une petite requête de discussion a pris 6,99 ms au lieu de 5,95, la première
requête d'une nouvelle clé 104 ms au lieu de 97, un corps JSON de 1 Mio 391 ms au lieu de 373, une
requête de 4 000 emplacements 1 088 ms au lieu de 779, et une requête de 500 textes déjà masqués et
d'un nouveau 183 ms au lieu de 158.

L'OCR utilise des lecteurs limités, chacun gardant ses modèles en mémoire. `ocr_readers`
vaut 2 par défaut et ne peut pas dépasser les processeurs disponibles pour l'instance (avec plusieurs workers, la part
d'un worker : les processeurs de la machine divisés par les workers).
`ocr_read_seconds` vaut 30 ; `ocr_wait_seconds` vaut 35 et ne peut pas être inférieur
au budget de lecture. Ajouter des lecteurs consomme de la mémoire et du CPU. Une image
non lue est retenue, ou sa requête vérifiée est refusée, selon le chemin protégé ;
augmenter les délais n'améliore pas la précision de reconnaissance.

L'espace d'une clé d'API garde en mémoire les valeurs que la clé a utilisées en dernier
(`key_working_values`, 5 000 par défaut, environ 10 Mio par clé), les empreintes des mots de tout
son coffre-fort (environ 15 Mo pour un million de valeurs) et, pour de bon, ses secrets courts les
plus récents qu'aucun mot d'un texte ne trouve quand d'autres lettres y sont collées
(`key_held_secrets`, 1 000 par défaut, environ 23 Ko chacun, surtout dans le détecteur qui les
trouve). Chaque instance et chaque worker qui sert la clé garde tout cela. Pendant qu'elle construit
l'index des empreintes d'un coffre-fort, une instance garde davantage un instant : 49 Mo de plus pour
1 000 000 de valeurs, pendant environ 1,4 seconde, dans les 64 Mo qu'elle réserve d'abord, et deux
constructions à la fois au plus. Augmentez `key_held_secrets` pour une clé qui voit beaucoup de
secrets courts, comme un jeton de session dans chaque ligne de journal : chaque texte que la clé
masque ou restaure est parcouru pour chercher chacun de ceux qui sont gardés, ses appels ralentissent
donc un peu aussi (la restauration environ un dixième plus lente avec 1 000 gardés, mesuré avec
Latet 0.10.0)
([le coffre-fort d'une clé](../../applications/#le-coffre-fort-dune-clé)).

L'espace d'une personne construit quand son coffre-fort a 35 000 valeurs ou moins le garde
entier en mémoire (environ 1,6 Ko par valeur sur chaque instance qui sert la personne, comptés dans la
mémoire de l'espace) : les textes de la personne sont masqués sans demander leurs valeurs à
PostgreSQL, environ deux fois plus vite qu'en les cherchant. Chaque requête demande tout de
même d'abord à PostgreSQL ce que les autres instances ont changé, si bien qu'une valeur
gardée ou oubliée sur une instance est vue par la requête suivante sur n'importe quelle
autre. Au-delà de 35 000 valeurs, et dans un espace construit au-delà jusqu'à ce qu'il soit reconstruit
(même après que des valeurs ont été oubliées), l'espace d'une personne fonctionne comme celui d'une
clé d'API : il garde en mémoire les valeurs que la personne a utilisées en dernier
(`key_working_values`) et, pour de bon, chaque valeur qu'aucun mot d'un texte ne trouve, quel
que soit son âge, et cherche toute autre valeur dans PostgreSQL quand un texte en a besoin,
si bien qu'aucune instance ne garde entier un grand coffre-fort. Un coffre-fort gardé par une
version antérieure de Latet est servi depuis la mémoire, comme avant, jusqu'à ce que ses mots
soient calculés, une seule fois, en arrière-plan sur une instance ; l'espace construit ensuite
travaille avec PostgreSQL.

Mesuré avec Latet 0.11 sur la machine d'[à quelle vitesse](../../applications/#à-quelle-vitesse),
sur le moteur (le masquage de la passerelle seul, pas par HTTP), une ligne à la fois, par tours de
500 lignes en alternance avec le coffre-fort de Latet 0.10.0 dans le même processus, cinq chacun
(médianes des tours) : le coffre-fort d'une personne de 20 000 valeurs, gardé entier, a masqué 851
lignes par seconde contre 558 pour la 0.10.0, 1,52 fois là où cette version visait le double ; un de
5 000 valeurs 885 contre 1 094, 0,81 fois, car la lecture du compteur de modifications faite avant
chaque ligne, environ une demi-milliseconde là, est une grande part du temps d'une ligne ; un de 200 000
valeurs, sur son stockage, 385 contre 59. À 200 000 valeurs, l'espace d'une personne occupait 24 Mo
de plus après ses lignes, là où le coffre-fort de la 0.10.0 en occupait 495.

L'espace d'une personne garde chaque valeur qu'aucun mot d'un texte ne trouve quand d'autres
lettres y sont collées, quoi que dise `key_held_secrets` (environ 23 Ko chacune sur chaque
instance). Une requête dont les textes dépassent les limites d'une recherche, comme un
fichier de verrouillage ou un long journal de hachages, n'est jamais refusée : l'espace
d'une personne qui garde son coffre-fort entier le lit en mémoire ; un plus grand lit son
coffre-fort entier une fois pour elle, partage cette lecture avec les requêtes qui en ont
besoin au même moment et la compte dans la mémoire de l'espace tant qu'elle dure (à 200 000
valeurs, mesuré avec Latet 0.11, les 500 premières lignes au-delà d'une limite ont pris environ
10 secondes, lecture comprise, et la lecture occupait environ 380 Mo sur l'instance ou le worker qui
l'a faite, à peu près ce que gardait le coffre-fort de la 0.10.0) ; l'espace d'une clé d'API cherche
les mots de ses textes comme le faisait Latet 0.10.2.

### Connexions, limites et confiance

- **Les identifiants refusés** comptent pour l'adresse d'où ils viennent : une adresse IPv4 ou, en IPv6, son /64
  et, ensemble, son /48. Un identifiant reconnu valide dans l'heure écoulée, et un lien de connexion émis par le
  serveur, échappent à cette limite : les tentatives échouées d'un voisin derrière le même NAT ne retiennent que les
  identifiants non reconnus valides récemment, tant que les tentatives durent ; un proxy ou un pare-feu en amont qui
  limite chaque client l'évite. Tant que les threads qui vérifient les identifiants sont occupés, les
  inscriptions de machines et les identifiants nouveaux pour toutes les instances reçoivent 503 avec
  `Retry-After`, et un lien de connexion au tableau de bord est redirigé vers `?login=busy`.
- **Le jeton et la clé d'une machine :** le jeton que gardent les agents d'une machine ouvre le bridge du plugin,
  le proxy de l'espace et les deux appels de la machine au démarrage d'un agent (une destination ajoutée pour
  une adresse, qui ne réduit rien, et la valeur factice du nom d'utilisateur), dit à qui il appartient et se
  révoque lui-même ; un lien de connexion au tableau de
  bord et une modification de l'identité de la personne demandent aussi la clé de la machine (en-tête
  `x-latet-computer-key`), qui reste dans le magasin d'identifiants de cette machine. Une clé absente ou fausse
  est refusée (403 `computer_key_required`) et compte pour son adresse comme un identifiant refusé.
- **Une identité** a au plus `requests_in_flight` requêtes en cours sur une instance (16 par défaut) ; au-delà,
  429 avec `Retry-After`. Un corps est lu jusqu'à `max_request_mb` (32 Mio par défaut), un appel de l'API pour les
  applications jusqu'à `apps_request_mb` (8 Mio) ; un corps JSON proche de
  cette limite tient le verrou de l'interpréteur une à trois secondes partout où il est analysé : gardez la limite
  aussi basse que vos agents le permettent et faites tourner plusieurs instances.
- **PostgreSQL :** chaque instance garde jusqu'à `database_pool` connexions (10 par défaut) pour le travail de
  toutes les identités, et chaque worker est une instance ; le `max_connections` de PostgreSQL doit couvrir le
  pool de chaque instance et les commandes des administrateurs. Pendant qu'elle construit l'index d'un
  coffre-fort, celui d'une clé d'API ou d'une personne, une instance ouvre aussi jusqu'à deux connexions à elle,
  fermées à la fin de la construction : comptez-les aussi dans `max_connections`. S'il n'y en a aucune de libre,
  la construction utilise une connexion du pool. Un appel à l'API pour les applications qui conserve de
  nouvelles valeurs en garde une jusqu'à sa fin, trois dixièmes du pool au plus (trois sur dix) ; au-delà, les
  appels conservent chaque nouvelle valeur aussitôt, plus lentement. Augmentez `database_pool`, et avec lui
  `max_connections`, pour une instance qui masque pour beaucoup de nouvelles clés à la fois.
- **Valkey :** chaque instance, et aussi chaque worker, garde jusqu'à `valkey_connections` connexions (100 par
  défaut), et au-delà un appel attend cinq secondes au plus. Le `maxclients` de Valkey doit couvrir les connexions
  de toutes les instances. La connexion à Valkey, son TLS et sa première réponse partagent une seule limite de
  cinq secondes.
- **Mémoire :** chaque instance, et aussi chaque worker, donne aux espaces qu'elle garde 2 Gio, évalués d'après les
  comptes que tiennent leurs parties plutôt que lus sur le processus. Un espace en prend au plus la moitié, et ses
  détecteurs jusqu'à un huitième de cette moitié en plus (128 Mio), qu'un espace occupé garde tant que ses
  requêtes tournent : plusieurs espaces occupés peuvent dépasser les 2 Gio d'autant chacun. Le processus
  lui-même, les modèles de reconnaissance et les index en construction s'y ajoutent. Avec la synchronisation des
  termes de Latet Enterprise, chaque instance, et aussi chaque worker, garde une seule copie des termes synchronisés
  pour tous les espaces qu'elle sert : environ 30 Mo à 50 000 termes, en plus des 2 Gio, et autant pendant un
  instant quand de nouveaux termes les remplacent. Un worker est redémarré quand il s'arrête ou se tait, jamais
  pour sa mémoire : prévoyez la mémoire de la machine pour N workers
  ([plusieurs instances sur une machine](#plusieurs-instances-sur-une-machine)).
- **Les certificats des fournisseurs :** une instance fait confiance au magasin de certificats du système
  d'exploitation ; sous Linux, aux chemins par défaut d'OpenSSL, que `SSL_CERT_FILE` et `SSL_CERT_DIR` changent
  pour tout le processus. Ne les changez que pour ajouter l'autorité de votre entreprise.
- **`SSLKEYLOGFILE`** ne doit pas être définie pour une instance : les connexions TLS qui la lisent, dont celle
  vers Valkey, écrivent leurs clés de session dans ce fichier, et qui le lit lit ce trafic. Une instance démarrée
  avec elle le signale dans son journal.

## Mettre à jour et ajouter des instances

De la 0.10 à la 0.11, lisez d'abord [Passer à la 0.11](../../getting-started/upgrading-to-0-11/) : la
0.11 refuse les parties des requêtes qu'elle ne lit pas, sur un serveur comme sur une machine, et
`latet doctor` liste ce qui s'arrêtera.

La 0.11 change aussi les tables, si bien que le serveur s'arrête pour sa migration :

1. Faites la copie de la base de données décrite plus bas, et lancez `latet server migrate --check`
   avec la 0.11 : elle dit que les tables changent.
2. Arrêtez chaque instance, chaque worker de chaque machine. Un serveur encore en 0.10 répond à
   `latet server status` avec la seule instance qui a répondu, puisque la 0.10 ne signale pas ses
   instances : la vérification qu'il n'en reste aucune est celle de l'étape suivante.
3. Attendez 30 secondes, puis lancez `latet server migrate` une fois, avec la 0.11 : une instance de
   la 0.10 laisse sa clé dans Valkey quand elle s'arrête, et compte comme en vie jusqu'à ce que la
   clé expire, 30 secondes après son dernier battement. Tant qu'une instance de la 0.10 ou de la 0.11
   est en vie, la commande ne migre rien, dit combien sont en vie et de quelle version (`1 instance of the
   server is alive (1 of Latet 0.10 or older): nothing was migrated`) et se termine avec 2 :
   arrêtez-les et relancez-la. Avec une migration à appliquer, ni elle ni `latet server init` ne
   migrent rien non plus tant que Valkey ne répond pas. La migration ajoute à chaque ligne de mot de
   chaque coffre-fort une place vide pour son empreinte et pour le numéro de la modification qui l'a
   écrite en dernier, avec leurs index : sur une base de données aux gros coffres-forts, cela prend
   plus de temps que les migrations précédentes, et les empreintes elles-mêmes sont calculées plus
   tard, en arrière-plan (plus bas). Une fois les migrations appliquées, la commande interroge Valkey
   de nouveau, et quand une instance a démarré entre-temps, elle le dit après ce qu'elle a
   appliqué et se termine avec 1 (`The tables are migrated, and 1 instance of the server is alive (1
   of Latet 0.10 or older): stop it, then start it with this version of Latet`).
4. Démarrez chaque instance avec la 0.11. Aucun appel n'est servi entre l'arrêt et ce démarrage.

Ensuite, en arrière-plan : les empreintes de chaque coffre-fort gardé par la 0.10 sont calculées par
la première instance qui construit son espace, une fois, une instance à la fois, et chaque instance
construit son propre index de ces empreintes, pour le coffre-fort d'une personne comme pour celui
d'une clé d'API. Jusque-là, les requêtes et les appels de cette identité sont servis en cherchant
leurs mots dans PostgreSQL, comme le faisait la 0.10, plus lentement, et aucun n'est refusé pour
autant. Une instance dont l'index ne peut pas être construit (les empreintes pas encore toutes
calculées, PostgreSQL ou Valkey qui ne répondent pas, une mise à jour de l'index qui a échoué) garde
cette identité sur la recherche dans PostgreSQL et construit l'index de nouveau : aussitôt quand le
calcul des empreintes se termine, sur cette instance ou une autre, sinon 10, 20 et 30 secondes après
chaque essai puis une fois par minute, deux constructions à la fois sur chaque instance, la suivante
dès qu'une se termine. Le journal dit une fois quand l'index d'un espace cesse d'être utilisé (`the
vault index of <id> is not used (<why>): its lookups go to PostgreSQL until it is built again`) et
une fois quand il l'est de nouveau. Un coffre-fort au-delà de 16 777 216 empreintes, environ huit
millions de valeurs, n'a pas d'index tant que son espace dure : ses recherches vont à PostgreSQL, et
un nouvel espace de ce coffre-fort essaie de nouveau, une fois. Depuis Latet 0.18.0, les clés compactes d'un
coffre-fort ont aussi des empreintes, qui comptent dans ces 16 777 216 : un numéro de téléphone en ajoute jusqu'à
quatre, un IBAN ou un numéro de carte deux, une personne une pour chaque mot d'au moins 3 lettres de sa valeur factice
(deux ou trois). Un coffre-fort dont les mots tiennent, mais pas les mots avec les clés compactes, reçoit un index de
ses seuls mots, et ses clés compactes sont cherchées dans PostgreSQL. Le coffre-fort d'une personne gardé avant Latet 0.10.0,
dont les valeurs n'ont pas encore de mots, est gardé entier en mémoire, comme avant, jusqu'à ce que
ses mots et ses empreintes soient calculés, une fois, sur une instance ; l'espace de la personne
construit ensuite travaille avec PostgreSQL. La 0.11 ne refait les mots d'aucune clé ([mettre à jour
un serveur](../../applications/#mettre-à-jour-un-serveur)).

Latet lit chaque requête selon le profil de sa route, qui nomme chaque champ, en-tête et paramètre de
requête qu'elle porte. À chaque version de Latet, et au moins toutes les deux semaines, les versions les
plus récentes des agents que Latet prend en charge passent par les requêtes que ces profils décrivent.
Un nouveau membre du corps, ou une nouvelle valeur d'un membre que Latet connaît (une valeur de contrôle, un
identifiant ou une clé de cache d'une forme nouvelle, un nouveau modèle), est lu en entier et vérifié et, quand rien en
lui ne serait masqué et qu'il ne nomme rien sur quoi le fournisseur agit, attend une approbation sur une carte : celle
de la personne, celle de l'équipe de sécurité avec Latet Enterprise et les approbations centralisées, ou pour une clé
d'API celle des personnes qui la contrôlent ou de l'administration (`latet server new-parts`). Sous
`unknown_members: check`, il passe plutôt tel quel, sauf un nouveau modèle ([Nouveaux membres et nouvelles
valeurs](../../getting-started/upgrading-to-0-11/#nouveaux-membres-et-nouvelles-valeurs)). Sur une requête que
Latet ne fait que vérifier (Claude Code, Bedrock, Vertex), un nouvel en-tête `anthropic-*` ou une
nouvelle valeur d'`anthropic-beta` passe une fois lu par la vérification finale, et un nouvel en-tête
`x-claude-code-*` est retiré. Quand la mise à jour d'un agent envoie autre chose qu'aucun profil ne
nomme, comme un autre en-tête ou un membre du corps qui nomme une ressource, la nouvelle révision du
profil sort dans une version corrective ; tant que vous ne l'avez pas installée, cette requête est
refusée, en nommant sa catégorie, et rien n'en part. Une version qui apprend ce qui avait été approuvé avant met fin
à ces approbations à son premier démarrage, chacune écrite dans le journal d'administration sous
`approval.new_part.declared`. Gardez les instances sur la dernière version corrective de leur version.

Les instances partagent les mêmes tables, et une instance ne démarre que sur des tables de sa version. C'est
à vous de conserver la base de données : Latet n'en copie rien. Avant de récupérer une nouvelle image et de
lancer `latet server migrate`, faites-en une copie avec `pg_dump`, qui reste cohérente même pendant que les
instances écrivent :

```sh
pg_dump --format=custom --file=latet-before-upgrade.dump "postgresql://latet@db.acme.lan/latet"
```

Pour revenir en arrière, restaurez cette copie (`pg_restore --clean --if-exists`) et démarrez l'image
précédente : une instance ne démarre pas sur les tables d'une version plus récente. Les valeurs de la copie
restent chiffrées, comme dans la base : seule la clé principale du serveur les ouvre. Avant une mise à jour, demandez à la
nouvelle version si elle modifie les tables :

```sh
latet server migrate --check
```

- **Les tables restent les mêmes :** remplacez les instances une par une derrière le répartiteur de
  charge. Une instance arrêtée laisse 30 secondes à une réponse d'un modèle en cours pour se
  terminer, et ses agents et tableaux de bord continuent avec les autres instances.
- **Les tables changent :** arrêtez toutes les instances, lancez `latet server migrate` une fois avec la
  nouvelle version, puis démarrez les instances avec elle. `latet server migrate` refuse tant qu'une
  instance est en vie (une de la 0.10 pendant 30 secondes après son arrêt), et une instance ne
  démarre pas sur les tables d'une autre version.
- **Des programmes utilisent l'API pour les applications :** arrêtez chaque instance plus ancienne
  avant que les nouvelles démarrent, même quand les tables ne changent pas. Tant que deux versions
  tournent côte à côte, une valeur qu'une instance plus ancienne écrit dans le coffre-fort d'une clé
  peut ne pas être trouvée par une plus récente avant que l'espace de la clé soit reconstruit
  ([mettre à jour un serveur](../../applications/#mettre-à-jour-un-serveur)).
- **Une version qui refait les mots d'une clé** (le changelog le dit ; la 0.11 ne le fait pas) : la première
  instance qui construit l'espace de chaque clé d'API refait les mots de son coffre-fort avant de répondre au
  premier appel de cette clé, ce qui prenait à Latet 0.10.0 environ 40 secondes pour 200 000 valeurs et quatre
  minutes et demie pour 1 000 000. Cela se fait une fois par clé, mais une instance construit quatre espaces à
  la fois, de personnes comme de clés, si bien que plusieurs grandes clés construites ensemble après un
  redémarrage retiennent les premiers appels de tous les autres espaces de cette instance : envoyez un appel à
  chaque grande clé, une clé après l'autre, avant que le trafic ne revienne.

**Vers la 0.16.0.** Latet 0.16.0 écrit `unknown_members: ask` dans les réglages de chaque identité dont la valeur était
`check`, et dans les réglages partagés, et une version antérieure ne sait pas lire `ask` : elle arrête l'espace de
chaque identité dont les réglages le disent. La 0.16.0 change aussi les tables, si bien que les instances y passent
ensemble : arrêtez chaque instance, lancez une fois `latet server migrate` avec la 0.16.0, et démarrez-les toutes avec
elle. `latet server status` indique *stop it and start it with 0.16.0* sur la ligne de chaque instance active qui
exécute une version antérieure. À son premier démarrage, la 0.16.0 écrit une entrée `setting.defaulted` dans le journal
d'administration, et les réglages de chaque identité passent à `ask` quand son espace est créé pour la première fois.
Avec Latet Enterprise et les approbations centralisées, prévenez d'abord les personnes : ce que leurs agents envoient et
que Latet ne connaît pas encore va à l'équipe de sécurité, valeurs comprises
([Approbations centralisées](../../enterprise/approvals/#nouveau-dans-les-requêtes)). Pour revenir à une version
antérieure à la 0.16.0, restaurez la copie faite avant la mise à jour, comme pour toute version qui change les tables :
elle contient les réglages tels qu'ils étaient avant le passage à `ask`, et une version antérieure sait les lire.

**Vers la 0.18.0.** Les tables de Latet 0.18.0 changent. La migration 020 ajoute une table pour les clés compactes de
chaque coffre-fort, celui d'une personne comme celui d'une clé d'API (les hachages à clé par lesquels
[la réponse d'un modèle](../../applications/#la-réponse-dun-modèle) trouve une valeur factice dans une autre
présentation), et construit en s'exécutant un index des entrées de chaque coffre-fort par type : environ 5 s pour 2
millions d'entrées, 10 à 25 s pour 10 millions, 1 à 2 minutes sur des disques lents ; la migration 021 ajoute à
chaque clé d'API le réglage `check_every_unmask`, désactivé
([chaque restauration d'une clé, vérifiée](../../applications/#chaque-restauration-dune-clé-vérifiée)) ; la
migration 704 ajoute une colonne où chaque approbation de l'entreprise garde, scellé et à part de l'approbation, ce que
sa décision a examiné (un renouvellement le lit, une lecture des approbations jamais), sur chaque serveur, avec ou
sans licence. Arrêtez
chaque instance, lancez une fois `latet server migrate` avec la 0.18.0, et démarrez-les toutes avec elle. Aucune
instance d'une version
antérieure ne doit tourner sur les nouvelles tables (une qui a démarré pendant la migration, que
`latet server migrate` nomme avant de sortir avec 1) : elle attend cet index pour enregistrer une nouvelle valeur,
puis n'écrit pas de clés compactes pour les valeurs qu'elle garde et n'en retire aucune pour les valeurs factices
qu'elle oublie ou redonne, alors que les instances de la 0.18.0 tiennent les clés d'un coffre-fort pour toutes
créées. Arrêtez-la, et démarrez-la avec la 0.18.0. Après le démarrage, la première instance qui construit
un espace crée les clés compactes de son coffre-fort en arrière-plan, une fois, une instance à la fois ; tant qu'elles
ne sont pas créées, chaque texte qu'une restauration de cette clé vérifie reçoit `not-checked`, sans aucune valeur
factice remise en place depuis une autre présentation. Il en va de même pour les conversations d'un agent dans cet
espace : tant que les clés de son coffre-fort ne sont pas créées, chaque réponse d'une conversation qui
contient une valeur factice d'un numéro de téléphone, d'un IBAN, d'une carte, d'un numéro de TVA ou d'une
pièce d'identité est signalée `not-checked` (dans le tableau de bord, les événements et le SIEM), et arrêtée
avec `leftovers: hold`. Une instance crée les clés de ses coffres-forts une à une, celles d'une personne en
attente avant celles d'une clé d'API en attente (une tâche déjà lancée finit d'abord) : lors d'une mise à niveau avec de nombreuses personnes, l'attente est donc celle de
cette file. Posez une règle `hold` verrouillée (une politique Enterprise) une fois les premières créées, ou
attendez-vous à ces arrêts entre-temps. Une valeur factice retirée avant la 0.18.0 (sa valeur oubliée,
ou la valeur factice redonnée) n'a pas de clés compactes, si bien qu'une valeur factice tirée plus tard peut avoir les
mêmes lettres et chiffres. Écrite telle qu'elle était, l'ancienne valeur factice n'est jamais restaurée, car sa chaîne
reste retirée ; regroupée autrement, dans un ancien texte, elle pourrait revenir comme la valeur de la valeur factice
plus récente. Il faut pour cela un IBAN ou un numéro de carte d'au moins 12 caractères tirés, dont la valeur factice
plus récente a les mêmes lettres et chiffres que l'ancienne, avec une probabilité proche d'une sur 10<sup>12</sup>, ou
une valeur factice plus récente que contient le `shown` de l'appel : un numéro de téléphone ne revient jamais d'une
autre présentation sans `shown`.

**Vers la 0.19.0.** Les tables de Latet 0.19.0 changent. La migration 022 ajoute une table où le
coffre-fort d'une personne garde lesquelles de ses entrées Latet a rendues à un agent
([une fois une valeur rendue](../production-data/#une-fois-une-valeur-rendue)) : l'identifiant de
chaque entrée et le compteur de la modification qui l'a marquée, rien d'une valeur, la marque partant
avec son entrée. Arrêtez toutes les instances, exécutez `latet server migrate` une fois avec la
0.19.0, et redémarrez-les toutes avec elle : aucune instance d'une version antérieure ne démarre sur
les nouvelles tables. Pour revenir à Latet 0.18, restaurez la copie faite avant la mise à jour, comme
pour toute version dont les tables changent : les marques posées depuis n'y sont pas, et une mise à
jour ultérieure vers la 0.19.0 ne cherche pas ces valeurs. Valkey garde désormais une semaine les
textes du modèle et leurs lignes, dans leurs budgets ([dimensionner Valkey](#dimensionner-valkey)).
Ce que Latet 0.18 gardait des textes qu'une conversation avait déjà envoyés ne nomme aucun
fournisseur, et la 0.19.0 le lit comme rien d'envoyé : par la passerelle, un tel texte est masqué à
nouveau la fois suivante, et Claude Code, que la passerelle ne fait que vérifier, arrête une
conversation dont l'historique contient une valeur que Latet a apprise après l'envoi de ce texte,
jusqu'à `/clear`, une fois après la mise à jour.

**Une version qui déclare quelque chose approuvé auparavant** (son journal des modifications le dit) : remplacez toutes
les instances ensemble. Une instance de la version antérieure tient encore une telle partie pour à approuver, alors que
la nouvelle a fait passer son approbation à *Désormais connue de Latet* ; l'ancienne n'en trouve donc aucune, et ses
requêtes qui portent la partie attendent.

Avec Latet Enterprise, les [directives](../../enterprise/locked-rules/) du serveur s'appliquent sur chaque instance au
fur et à mesure de sa mise à jour : une instance d'une version antérieure, ou sans l'édition Enterprise, n'en applique
aucune. Pendant que vous remplacez les instances une par une, ne fixez les directives qu'une fois que chaque instance
exécute cette version, ou fixez-les de nouveau à ce moment-là ; `latet server policy set` avertit tant qu'une instance
active ne les applique pas encore.

Dans l'exemple Compose, quand les tables changent, les mêmes étapes tournent dans des conteneurs de la
nouvelle image (la pause laisse expirer les clés des instances de la 0.10 arrêtées ; une instance de
la 0.11 retire la sienne quand elle s'arrête) :

```sh
docker compose -p latet --profile server pull
docker compose -p latet --profile server run --rm latet-server-1 server migrate --check
docker compose -p latet --profile server stop latet-server-1 latet-server-2
sleep 30
docker compose -p latet --profile server run --rm latet-server-1 server migrate
docker compose -p latet --profile server up -d latet-server-1 latet-server-2
```

Pour ajouter une instance, démarrez-en une autre avec les mêmes réglages, la même clé principale et les
mêmes PostgreSQL et Valkey, puis ajoutez son adresse au répartiteur de charge. Les instances gardent leur
état dans PostgreSQL et Valkey : n'importe laquelle peut répondre à n'importe quelle requête.

### Plusieurs instances sur une machine

Une instance fait l'essentiel de son travail sur un seul cœur du processeur. Pour utiliser davantage de
cœurs d'une machine, `latet server run --workers N` (ou le réglage `workers`, `LATET_SERVER_WORKERS`)
démarre N instances, appelées workers, sur le même port, chacune dans son propre processus : elles
partagent PostgreSQL et Valkey comme le feraient des instances sur N machines, et le répartiteur de charge
reste tel quel. Dans l'exemple Compose, définissez `LATET_SERVER_WORKERS` dans le fichier `.env`.
Commencez par un worker pour chaque cœur que la machine donne au serveur.

- **Combien :** `--workers` sur la ligne de commande, sinon `LATET_SERVER_WORKERS`, sinon `workers`
  dans `server.yaml`, sinon un seul ; de 1 à 64. Les réglages refusent un nombre dont les ports de
  métriques (plus bas) dépasseraient 65535 ou prendraient le port de l'instance elle-même. Dans
  l'exemple Compose, chaque conteneur du serveur démarre ses propres workers : deux conteneurs avec
  `LATET_SERVER_WORKERS=4` font huit instances, avec huit pools de connexions.
- **Ce qu'ils apportent :** mesuré sous Linux par l'API pour les applications, huit workers ont masqué
  6,28 fois ce qu'en masquait un seul et restauré 5,21 fois, là où cette version visait 5 fois
  ([à quelle vitesse](../../applications/#à-quelle-vitesse)). Moins de cœurs libres, ou quelques
  connexions de longue durée, donnent moins : N workers ne font pas N fois un seul.
- **Comment les connexions leur parviennent :** sous Linux, chaque worker écoute sur le port avec son
  propre socket, et le système répartit les nouvelles connexions entre eux selon un hachage des
  adresses et des ports de chacune. De nombreuses connexions se répartissent de façon égale ;
  quelques connexions de longue durée, comme celles d'un répartiteur de charge, peuvent malgré tout
  se répartir de façon inégale, et plus il y a de connexions, mieux elles se répartissent. Sous
  macOS, qui donnerait chaque connexion à un seul des sockets ouverts sur un port, les workers
  partagent plutôt un même socket, et les connexions leur parviennent de façon moins égale. Pour que
  le noyau répartisse les connexions, faites tourner le serveur sous Linux ou dans l'image du
  conteneur.
- **L'utilisateur du serveur :** sous Linux, le processus qui démarre les workers garde le port
  pendant toute l'exécution du serveur, si bien qu'aucun autre programme ne le prend, même quand aucun
  worker n'écoute ; juste après l'arrêt d'un serveur à une seule instance sur le même port, il
  attend jusqu'à une minute que les connexions fermées de ce serveur disparaissent. Un programme ne
  peut écouter sur le port à côté des workers que s'il tourne sous le même utilisateur que le
  serveur, et il pourrait alors prendre une part des connexions, ou toutes. Faites tourner le
  serveur sous un utilisateur qui n'exécute rien d'autre : l'utilisateur `latet` du service système,
  ou celui du conteneur.
- **Mémoire et connexions :** chaque worker occupe à peu près autant de mémoire qu'une instance :
  sous Linux, environ 110 Mo résidents au repos, et de 185 à 227 Mo avec l'espace d'une clé d'API de
  200 000 valeurs après avoir servi 200 000 lignes de journal distinctes, mesurés pour chaque worker
  sans modèles de reconnaissance ; davantage pour d'autres espaces, ses caches et les modèles de
  reconnaissance quand ils sont installés. Un worker qui sert une personne dont le coffre-fort est
  gardé entier le garde tout entier, environ 1,6 Ko par valeur (environ 58 Mo à 35 000 valeurs).
  Prévoyez N fois cela, plus jusqu'à environ 70 Mo pour le processus qui les démarre et les surveille.
  La reconnaissance de texte donne à chaque worker sa part des processeurs de la machine. Chaque
  worker a aussi ses propres connexions, `database_pool` vers PostgreSQL et `valkey_connections` vers
  Valkey : faites en sorte que `max_connections` de PostgreSQL et `maxclients` de Valkey couvrent
  chaque worker de chaque machine.
- **Le processus qui les démarre :** il ne construit aucun espace et n'ouvre ni base de données, ni
  clé principale, ni certificat ; chaque worker le fait dans son propre processus. Il démarre avec les
  réglages et l'environnement du serveur et les transmet aux workers : protégez-le comme une instance.
- **Métriques :** le worker 0 répond à Prometheus sur `metrics_port`, chaque autre worker sur le port
  suivant (7283, 7284 et ainsi de suite) : collectez chacun d'eux. `latet_process_memory_bytes` est la
  mémoire d'un worker (sa mémoire résidente sous Linux, ses octets privés sous Windows), et
  `latet_vault_index_bytes` la part qu'en occupent les index de ses coffres-forts.
- **Surveillance :** un worker qui s'arrête, ou qui n'envoie aucun battement pendant 30 secondes,
  est arrêté puis redémarré, au plus une fois toutes les dix secondes. Un worker qui ne peut pas
  démarrer trois fois de suite (ses réglages, sa base de données ou son certificat le refusent)
  arrête tous les workers et le serveur, comme s'arrête une instance seule, afin que le gestionnaire
  de services décide. Un worker qui n'est pas prêt (PostgreSQL ou Valkey ne répondent pas) reste :
  c'est le contrôle de disponibilité du répartiteur qui décide. `latet server status` liste chaque
  instance en vie, chaque worker de chaque machine, avec son numéro de worker, s'il est prêt, sa
  mémoire, sa version et son édition (Community ou Enterprise) ; un worker mort reste listé jusqu'à 30 secondes après le démarrage de celui
  qui le remplace. Une requête qu'un worker servait quand il s'est arrêté n'obtient pas de réponse :
  son client reçoit une erreur et doit la renvoyer, et aucune n'obtient de réponse non masquée. Sous
  Linux, les connexions qui attendaient encore un worker arrêté sont coupées et
  leurs clients doivent se reconnecter ; un worker qui n'envoie plus de battement fait attendre sa
  part des nouvelles connexions jusqu'à ce qu'il soit arrêté.
- **Passer les connexions en attente aux autres workers (facultatif) :** à partir de Linux 5.14,
  avec `net.ipv4.tcp_migrate_req` à 1, le système passe aux autres workers les connexions qui
  attendent un worker qui s'arrête, au lieu de les couper. Dans l'exemple Compose, décommentez
  l'entrée `sysctls` des services du serveur ; pour un service système, mettez
  `net.ipv4.tcp_migrate_req = 1` dans un fichier sous `/etc/sysctl.d/` et chargez-le avec
  `sysctl --system`. Ce réglage n'est pas actif par défaut : sur un noyau plus ancien, Docker refuse
  de démarrer un conteneur qui le définit.
- **Arrêt :** un signal d'arrêt atteint chaque worker, et chacun s'arrête comme une instance seule :
  ce qui reste ouvert tant que son client reste se termine aussitôt, et une réponse d'un modèle en
  cours a 30 secondes pour se terminer.
- **Windows :** plusieurs workers nécessitent Linux ou l'image du conteneur. Sous Windows,
  `latet server run` en refuse plus d'un : un socket n'y sert qu'un processus, et la seule boucle
  d'événements qui pourrait le partager arrête un worker au-delà de 512 connexions. Démarrez une instance
  sur chaque machine Windows derrière le répartiteur de charge ; le service Windows en démarre une, quoi que
  dise le réglage.

### Mettre à jour un Latet installé comme service système

Un Latet installé comme service système, comme ci-dessus, se met à jour avec la commande qui l'a
installé, relancée avec le wheel de la nouvelle version, les mêmes dossiers `UV_*` et les mêmes
composants optionnels (`server`, avec `ner` et `ocr` s'il les a) :

```sh
UV_TOOL_DIR=/opt/latet/tools UV_TOOL_BIN_DIR=/usr/local/bin UV_PYTHON_INSTALL_DIR=/opt/latet/python \
  uv tool install --upgrade --python ">=3.12,<3.15" "latet[server] @ https://github.com/Latet-AI/latet/releases/download/vX.Y.Z/latet-X.Y.Z-py3-none-any.whl"
```

Demandez ensuite à la nouvelle version si elle change les tables, comme ci-dessus
(`latet server migrate --check`), et redémarrez le service (`systemctl restart latet-server`). Sous
Windows, qui ne remplace aucun fichier d'un programme en cours d'exécution, arrêtez le service avant
l'installation (`Stop-Service LatetServer`) et démarrez-le après (`Start-Service LatetServer`).
`latet upgrade` installe dans les dossiers d'uv : sur un Latet installé dans ses propres dossiers, il
s'arrête avant de rien changer et affiche cette commande, avec les dossiers qu'il a trouvés.

Jusqu'à la 0.10.4, `latet upgrade` ne nommait que la détection des noms et la lecture du texte des
images, et uv retirait les autres composants optionnels : un serveur mis à jour ainsi perdait `server` (psycopg et
redis), et `latet server run` refusait ensuite de démarrer. Un serveur en version 0.10.4 ou antérieure passe
donc une fois à une version ultérieure avec la commande ci-dessus, en nommant `server`, ou avec le
script d'installation téléchargé de nouveau depuis GitHub et lancé avec les mêmes variables `UV_*`.
Un serveur qui a déjà perdu `server` le retrouve avec la commande ci-dessus : le script
d'installation ne peut pas savoir qu'un composant optionnel a disparu.

## Modèles de reconnaissance sur un serveur

La détection des noms et la reconnaissance de texte lisent leurs modèles dans le dossier de données du
serveur, pas sur la machine de l'administrateur. Installez-les là, avec le compte sous lequel
tournent les instances : `latet ner install` et `latet ocr install` avec `LATET_DATA_DIR` pointant vers
ce dossier. Dans l'exemple Compose, ce dossier est le volume `latet-server-data`, monté sur `/data`
dans chaque instance : installez-les depuis un conteneur d'une instance, puis redémarrez les instances.

```sh
docker compose -p latet --profile server run --rm latet-server-1 ner install --yes
docker compose -p latet --profile server run --rm latet-server-1 ocr install --yes
docker compose -p latet --profile server restart latet-server-1 latet-server-2
```

Avec le service Linux, les instances tournent sous l'utilisateur `latet`, et leur dossier est
`/var/lib/latet`, que systemd crée au premier démarrage du service. Une fois celui-ci démarré,
installez les modèles sous cet utilisateur, puis redémarrez le service :

```sh
sudo -u latet env LATET_DATA_DIR=/var/lib/latet latet ner install --yes
sudo -u latet env LATET_DATA_DIR=/var/lib/latet latet ocr install --yes
systemctl restart latet-server
```

Pour le service Windows, cette page ne donne pas de procédure d'installation des modèles.

## Programmes avec une clé d'API

Un programme atteint ses routes avec sa clé d'API et garde sa propre clé de fournisseur. Écrivez la
clé d'API dans un fichier privé, puis affichez les variables qui font passer le programme par le
serveur :

```sh
latet env --key-file program.key --server https://latet.acme.lan
```

Les variables affichées portent la clé de routage : gardez-les aussi secrètes que la clé, jamais dans un dépôt
ni dans un profil partagé. Seul le premier jeton de la clé a ces adresses : un jeton créé avec
`keys add-token` n'en a pas, quelles que soient ses permissions, et appelle uniquement l'API pour les
applications. `latet env` demande au serveur de quel type est le jeton : pour un tel jeton, il le dit,
échoue et n'affiche pas les adresses du serveur mais celles de cet ordinateur, pour qu'aucune requête du
programme n'atteigne son fournisseur sans masquage.

Le programme doit faire confiance au certificat du serveur : celui d'une autorité à laquelle il fait
déjà confiance, ou le certificat ajouté à ses propres réglages de confiance.

Un programme qui masque ses propres journaux ou documents appelle plutôt
l'[API pour les applications](../../applications/) : aucune variable, un jeton de la clé dans son en-tête
`Authorization`, avec les seules permissions dont il a besoin. Ses appels partagent l'espace de la clé avec
les agents de la clé, et donc son coffre-fort et ses valeurs factices.

Deux sortes de travaux d'une clé passent par une file d'attente commune à tout le serveur, et non
propre à chaque clé. L'entrée du journal
d'administration de chaque restauration est écrite avant sa réponse, une à la fois sur la chaîne du
journal, par deux threads de chaque instance pour les restaurations de toutes les clés ; et les oublis
tournent deux à la fois sur chaque instance, pour toutes les clés. Une clé qui envoie beaucoup de
restaurations à la fois, ou qui oublie une longue liste, retarde les restaurations ou les oublis des
autres clés, jamais une inscription, une révocation ou ce qu'envoient les agents. Le journal
d'administration grandit d'une ligne par appel de restauration.

## Journaux, métriques et récupération

Les journaux applicatifs vont sur la sortie standard en `text` ou `json`. Protégez les
fichiers de journaux du déploiement et organisez leur rotation. Le journal d'administration
est distinct et consigne les opérations, dont l'émission de codes et les changements
d'identifiants. Lisez-le avec `latet server log` et vérifiez sa chaîne avec
`latet server log verify`. Gardez la tête renvoyée hors de la base : supprimer la fin
de la chaîne peut laisser la partie restante valide.

Le verdict de chaîne de la commande status est mis en cache et peut être inconnu ;
ce n'est pas une nouvelle vérification complète. Les métriques Prometheus utilisent
un écouteur séparé, `127.0.0.1:7283` par défaut, et nécessitent `metrics_token_file`.
Distinguez un verdict inconnu d'une
chaîne rompue. La [référence d'administration](../../reference/server-administration/)
définit la pagination du journal et le sens précis de `latet_ocr_unread_total{reason}`.

Avec la synchronisation des termes de Latet Enterprise, configurez une alerte pour chaque instance où
`latet_terms_masked` manque, où `latet_terms_behind_seconds` dépasse 60 ou où `latet_terms_unreadable` dépasse 0 :
cette instance n'a jamais chargé les termes synchronisés, ou en masque de plus anciens que ceux du serveur.

Chaque restauration par l'API pour les applications est une entrée `apps.unmasked` du journal
d'administration, avec le jeton, le nombre de textes lus et de valeurs restaurées, et pour une
restauration vérifiée le nombre d'endroits listés où une valeur factice peut être restée
(`unrestored`, avec parmi eux les textes `not-checked`), et chaque
oubli une entrée
`apps.forgotten`, avec le jeton et le nombre de valeurs retirées du coffre-fort de la clé ; l'analyse
et le masquage ne sont
comptés que dans les métriques (`latet_apps_texts_total` et `latet_apps_values_total`, par opération,
et les requêtes comme `latet_http_requests_total{kind="apps"}`), sans étiquette pour la clé
([ce que le serveur enregistre](../../reference/apps-api/#ce-que-le-serveur-enregistre)).

Dans cette configuration Compose, collectez `127.0.0.1:7283` depuis l'intérieur de chaque
instance avec son jeton de métriques. Il n'y a ni port publié, ni route Caddy, ni réseau de
surveillance fourni. Un autre déploiement doit prévoir explicitement un chemin de collecte protégé
et authentifié ; le port HTTPS de l'application ne fournit pas ces métriques. L'écouteur des
métriques ne répond qu'à `GET /_latet/metrics`, à tout autre chemin par `404` : Prometheus demande
`/metrics`, sauf si son `metrics_path` dit autre chose.

Une instance par heure parcourt la chaîne du journal d'administration et en garde le verdict ; l'état et les
métriques montrent ce verdict pendant deux heures, et le disent inconnu quand il n'y en a pas (un nouveau
serveur, ou un Valkey redémarré à vide). Latet n'a aucun outil qui répare une chaîne rompue : comparez-la avec la
tête que vous avez gardée hors de la base, trouvez l'entrée qu'elle désigne et restaurez la base depuis une
sauvegarde si le journal a été modifié.

Un Prometheus à côté d'une instance l'interroge ainsi, toutes les 30 secondes ; tout intervalle jusqu'à
deux minutes convient. Les alertes attendent plus d'une interrogation, car la première après un
démarrage n'a pas encore les mesures des services :

```yaml
scrape_configs:
  - job_name: latet
    scrape_interval: 30s
    metrics_path: /_latet/metrics
    authorization:
      credentials_file: /etc/prometheus/latet-metrics.token
    static_configs:
      - targets: ["127.0.0.1:7283"]
```

```yaml
groups:
  - name: latet
    rules:
      - alert: LatetDatabaseDown
        expr: latet_database_up == 0
        for: 2m
      - alert: LatetValkeyDown
        expr: latet_valkey_up == 0
        for: 2m
      - alert: LatetAuditChainBroken
        expr: latet_audit_chain_known == 1 and latet_audit_chain_ok == 0
        for: 5m
      - alert: LatetLogsDropped
        expr: increase(latet_log_dropped_total[10m]) > 0
```

Sauvegardez PostgreSQL, la clé principale correspondante et la configuration du déploiement
avec les contrôles d'accès appropriés. Testez la restauration dans un environnement isolé avant
de compter sur la sauvegarde. Restaurer une ancienne base peut aussi restaurer d'anciennes
autorisations : réconciliez identifiants et révocations avant de rouvrir le service.
Les agents qui étaient en cours d'exécution avec une clé de lancement sont refusés jusqu'à ce
qu'ils soient relancés ; un agent configuré à la main ou lancé avec `latet run` continue.
La conservation de l'historique et son effacement dans le tableau de bord ne suppriment
ni sauvegardes ni coffre-fort. Surveillez ces stockages séparément.
