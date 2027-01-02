---
title: Données de production
description: Masquer les résultats de requêtes de base de données, les réponses d'API et les journaux que lit un agent, toutes les valeurs ou champ par champ.
---

Un agent qui enquête sur un bug lit souvent de vraies données : une requête de base de données en
production, la réponse d'une API REST, un journal, une page dans le navigateur. Les détecteurs de
Latet y trouvent ce qui a un format reconnaissable, comme les adresses e-mail, les IBAN, les jetons et
les numéros d'identité. Une note, un salaire ou une clause de contrat n'ont pas de format : dans un
tableau, ils partiraient tels quels.

Latet lit ces sorties d'après leur structure. La sortie d'un outil est souvent un tableau, un
document JSON ou des lignes de paires `key=value`, et le nom de chaque colonne ou clé dit ce que sont
ses valeurs. Trois mécanismes s'en servent :

| | Quand | Ce qu'il masque |
| --- | --- | --- |
| **Colonnes secrètes** | toujours | les valeurs des colonnes et des clés nommées comme un secret : `password_hash`, `api_key`, `reset_token` |
| **Règles de champ** | quand vous les écrivez | les valeurs des champs que vous nommez, sous un type de votre choix |
| **Mode données strict** | avec le profil `max`, ou quand vous l'activez | toutes les autres valeurs de la structure |

## Les structures que Latet lit

- **Tableaux :** psql, CSV, TSV et séparés par `;`, markdown, HTML, et les tableaux de l'instantané
  d'accessibilité d'un navigateur (`columnheader`, `cell`), et les tableaux dessinés avec des caractères de cadre
  (`console.table` de Node, le style unicode de psql).
- **Paires `key=value` :** deux ou plus sur une ligne, comme dans un journal. Une clé qu'une
  [règle de champ](#règles-de-champ) nomme est lue seule aussi, et dans les autres façons d'écrire une
  valeur après une clé, comme `pin = 580274`, `--pin 580274`, `pin: 580274`, `<pin>580274</pin>` ou
  du JSON écrit dans une chaîne ; sans règle, une paire seule reste du texte, comme une phrase qui
  contient un `=`. Une valeur sans guillemets se termine à son premier espace, sauf un numéro de
  téléphone qui la commence : elle en reprend alors les groupes (`phone=+39 347 123 4567`).
- **JSON :** un document entier valeur par valeur, chacune avec son chemin (`items[].sku`) ; un
  fragment `"key": value` dans un autre texte, comme une ligne de journal, d'après sa clé.

Un texte de plus de 2 000 000 caractères n'est pas lu pour ses structures ; les clés que vos règles
de champ nomment y sont cherchées quand même, et là où il compte comme données (le mode données
strict, ou un fichier ou une adresse qu'une règle nomme), chacune de ses lignes est masquée en
entier.

## Colonnes secrètes

Elles sont toujours actives. Un CSV d'utilisateurs :

```text
id,email,api_key,password_hash,reset_token,role
7,ops@acme-intra.com,ak_live_9fK2LmQx7Rt3vW8zB1nY5pD,$2b$12$Kq3v0rZQ8xGm1o5t,8f14e45fceea167a,admin
```

part ainsi :

```text
id,email,api_key,password_hash,reset_token,role
7,oliver@consolidated-e55f.example,ak_live_3zF1ObRs6Wa1eH2mU6tO2fM,p5cp22yIa9h4bDH9pBx9p8n,a03c15f272977c30,admin
```

La clé, le hachage et le jeton sont des secrets à cause de leur colonne, l'adresse e-mail à cause de
son format ; `admin` n'est pas touché. Une colonne secrète reste masquée même quand une règle de champ
laisse son champ en clair.

## Mode données strict

Le [profil `max`](../profiles/) l'active. Avec les autres profils, ou pour l'indiquer explicitement :

```yaml
data: strict
```

`data: normal` le désactive même avec `max` ; sans `data`, c'est le profil qui décide. Le désactiver
là où il est activé réduit la protection : depuis un agent ou la ligne de commande, le changement
attend votre approbation.

Chaque valeur d'un tableau, d'un document JSON ou de paires `key=value` dans la sortie d'un outil est
masquée ; les noms des colonnes et des clés restent, sauf une clé qui est elle-même une valeur, comme
une adresse e-mail : elle est masquée partout, comme le sont les valeurs. Le résultat d'une requête de base de données :

```text
 id | status  | amount | note
----+---------+--------+-------------------------------
 17 | SHIPPED | 1250.5 | call back on +44 20 7946 0958
```

part ainsi :

```text
 id | status  | amount | note
----+---------+--------+-------------------------------
 17 | QXWRLTE | 2939.3 | wkqp xoaj zd +44 20 3318 4452
```

- **La même valeur reçoit toujours la même valeur factice.** Les comptages, les regroupements et les
  jointures fonctionnent toujours sur ce que lit le modèle.
- **Une requête de base de données écrite avec une valeur factice s'exécute avec la vraie valeur.** Le
  modèle écrit `WHERE status = 'QXWRLTE'` ; l'outil exécute `WHERE status = 'SHIPPED'`.
- **Une valeur factice garde le format de la valeur.** Un nombre reste un nombre d'autant de
  chiffres, une date ISO une date valide (à moins de deux ans de la vraie), une heure une heure
  valide. Quand un format n'a plus de valeur factice disponible, comme avec des centaines d'ID à trois
  chiffres dans une même sortie, la valeur factice a un caractère de plus.
- **Un lien reste un lien.** Une adresse web garde son schéma (`https://`, `s3://`...) ; le reste est
  masqué.
- **Ce qui nomme une valeur ou dit à quoi ressemble une page reste en clair :** un espace réservé
  d'un gabarit ou d'un shell (`${from}`, `{{ subject }}`, `$MAIL_FROM`), et les attributs `class` et
  `style` du balisage qu'une commande affiche, sauf si le style charge une adresse. Une ligne de
  tableau qui ne correspond pas à ses colonnes est masquée en entier.
- **Une valeur trouvée à l'intérieur d'une autre garde son propre type.** Le numéro de téléphone de la
  note reçoit un numéro de téléphone factice ; le reste de la note est masqué comme la note.
- **Une valeur est masquée dans sa structure, et là où Latet l'a rendue.** `SHIPPED` est masqué
  dans le tableau, pas dans votre code : le mode données strict n'ajoute pas ses valeurs à celles qui
  sont masquées partout. Une fois que Latet a remis une valeur en place pour l'agent, dans une réponse
  ou un appel d'outil, il la cherche aussi dans les requêtes suivantes
  ([une fois une valeur rendue](#une-fois-une-valeur-rendue)).
- **Les valeurs d'un ou deux caractères restent en clair,** comme `17` ci-dessus : elles en disent
  peu, et une valeur factice aussi courte ne pourrait pas être distinguée dans une réponse. Les
  valeurs vides et les mots qui tiennent lieu de rien, ou de oui et non, comme `null`, `n/a`, `true`
  et `false`, restent eux aussi en clair.
- **Une valeur de plus de 16 384 caractères est caviardée,** pas remplacée par une valeur factice : le
  modèle reçoit `[REDACTED:DATA]`, et rien n'est remis en place.
- **Les fichiers ne sont pas touchés.** La sortie des outils qui lisent des fichiers (`Read`, `Grep`,
  `Glob`, `LS`... de Claude Code) est du code et des documents, pas des données, sauf si une règle
  désigne le fichier ([fichiers qui comptent comme données](#fichiers-qui-comptent-comme-données)).
  Les autres détecteurs s'y appliquent toujours, de même que ce que Latet a rendu : un code ou une
  phrase qu'il a remis en place pour l'agent est masqué dans un fichier aussi.
- **Les résultats web non plus.** Les résultats de recherche et les pages (`WebSearch`, `WebFetch`)
  sont du contenu public, pas vos données, et ils arrivent en JSON : le mode données strict
  transformerait chaque titre et chaque adresse en lettres aléatoires, et ne laisserait au modèle rien
  à lire ni à citer. Les autres détecteurs s'y appliquent toujours : une clé ou une adresse e-mail
  dans une page est donc masquée comme partout ailleurs, tout comme un code ou une phrase que Latet
  a rendus. Pour couvrir malgré tout une page web,
  nommez son adresse dans `data_hosts`
  ([adresses web qui comptent comme données](#adresses-web-qui-comptent-comme-données)). Pour couvrir
  un outil web, ajoutez-le à `data_tools` avec tous les autres outils que le mode données strict doit
  couvrir : dès que `data_tools` est défini, le mode données strict ne couvre que les outils qu'il
  nomme, et `"*"` nomme tous les outils sauf ceux qui lisent des fichiers.

### Quels outils

Le mode données strict couvre la sortie de tous les outils, sauf ceux qui lisent des fichiers et les
outils web. Pour n'en couvrir que certains, nommez-les, avec `*` pour n'importe quels caractères :

```yaml
data: strict
data_tools: [mcp__postgres__*, Bash]
```

Un outil d'un serveur MCP porte le nom du serveur : `mcp__crm__*` désigne chaque outil du serveur
`crm`.

Une commande que vous lancez avec `!` dans Claude Code compte comme la sortie de l'outil `Bash`.

Codex lit les fichiers avec des commandes shell : dans Codex, le mode données strict couvre donc aussi
les fichiers qu'il lit. Nommez son outil de base de données dans `data_tools` pour ne couvrir que
celui-ci.

### Fichiers qui comptent comme données

```yaml
data: strict
data_files: ["exports/**", "data/*.csv", ".env*"]
```

Un fichier qu'un motif désigne compte comme données, que le mode données strict soit activé ou non : le désigner suffit. Un fichier que lit l'agent et dont le chemin correspond à un motif compte comme données : chacune de
ses valeurs est masquée, comme dans la sortie d'un outil. Un motif sans barre oblique désigne un
fichier par son nom (`*.json`, `.env*`), un motif avec une barre oblique, par la fin de son chemin
(`exports/**`, `**/*.csv`) ; `*` correspond à n'importe quels caractères, et la casse ne compte pas.
Les valeurs sont trouvées selon le format du fichier :

- **JSON** (`.json`, `.jsonl`, ou un fichier d'un autre nom qui contient du JSON) : chaque chaîne et
  chaque nombre, selon le chemin de sa clé, comme dans la sortie JSON d'un outil. Les clés restent.
- **Tableaux** (`.csv`, `.tsv`) : chaque cellule, selon sa colonne.
- **Fichiers `.env`, properties et ini :** la valeur de chaque ligne `KEY=value`.
- **YAML :** chaque valeur, selon son chemin (`servers[].host`) ; les clés et la structure restent.
- **Tout autre fichier :** les tableaux, les paires `key=value` et les fragments JSON qu'il contient.

Chaque valeur est remplacée là où elle se trouve : le fichier garde ses lignes, leurs numéros et ses
clés, l'agent peut donc toujours le modifier d'après le texte qu'il a lu, et une modification écrite
avec une valeur factice écrit la vraie valeur. Seuls les outils qui renvoient le texte d'un fichier
en font des données (`Read` et `NotebookRead` de Claude Code) : les lignes d'une recherche (`Grep`)
et une liste (`Glob`, `LS`) restent telles quelles. Quand `Edit`, `MultiEdit` ou `Write` de Claude
Code modifie un fichier qu'un motif désigne, les lignes du fichier qu'il affiche, que l'agent n'a
peut-être jamais lues, sont masquées comme le fichier, même quand `data_tools` nomme d'autres outils.

- **Un motif large couvre plus que des données.** `*.json` couvre aussi `package.json` et
  `tsconfig.json`, dont les valeurs seraient alors masquées partout dans la conversation : désignez les
  dossiers qui contiennent des données (`exports/**`).
- **Le markdown ne compte que si un motif le désigne** (`*.md`, `docs/**/*.md`) : les agents lisent
  leurs instructions et leurs documents en markdown, et un motif pour tous les fichiers (`*`) ne les
  touche pas. Dans un fichier markdown qu'un motif désigne, seuls ses tableaux sont masqués, jamais
  son texte.
- **Les fichiers PDF ne sont pas couverts :** Latet ne lit pas le texte d'un PDF, donc une requête qui
  en porte un comme document n'est pas envoyée ([images](../images/)).

### Adresses web qui comptent comme données

```yaml
data: strict
data_hosts: [api.internal.example.com, "*.salesforce.com"]
```

Une adresse qu'un motif désigne compte comme données, que le mode données strict soit activé ou non. Une page qu'un outil web (`WebFetch`) récupère sur un hôte qui correspond à un motif compte comme
données, comme la sortie d'un outil : chaque valeur de ses tableaux, de son JSON et de ses paires
`key=value` est masquée. `*` correspond à n'importe quels caractères ; la casse et le port ne
comptent pas. Un motif pour tous les sous-domaines désigne aussi le domaine lui-même :
`*.salesforce.com` désigne aussi `salesforce.com`. Un hôte écrit avec un point final
(`example.com.`) est le même hôte que sans ce point. Une recherche (`WebSearch`) n'a pas d'adresse
propre. Pour couvrir les recherches, ajoutez `WebSearch` à `data_tools` avec les autres outils que
vous voulez couvrir, ou écrivez `data_tools: ["*"]` pour tous les outils sauf ceux qui lisent des
fichiers : un `data_tools` qui nomme `WebSearch` seul ne couvre que les recherches, et laisse de
côté vos outils de base de données et de shell. Quand le mode données strict est activé, définir
`data_tools` là où il était vide le restreint : le changement attend donc votre approbation.

Ajouter un motif ou une adresse s'applique tout de suite ; en retirer un couvre moins, donc réduit la
protection : depuis un agent ou la ligne de commande, le changement attend votre approbation. Dans
le tableau de bord, ils se règlent dans **Règles** → **Protection** → **Données de production**, à
côté des outils.

### Dans un échange

Le mode données strict se règle dans **Règles** → **Protection** → **Données de production**, ou
dans vos réglages pour un projet ; un échange n'a pas d'interrupteur pour lui. Tant qu'il est
désactivé pour un échange (dans le projet de l'échange, ou dans vos règles globales pour un échange
sans projet), le tableau de bord demande à Latet si l'une des dix sorties d'outil les plus récentes
de la requête contient un tableau, du JSON ou des paires `key=value`, lus comme pour
[choisir les colonnes à laisser en clair](#choisir-les-colonnes-à-laisser-en-clair), et vient d'un
outil que couvre le mode données strict ([quels outils](#quels-outils) : pas un outil qui lit des
fichiers, ni un outil web, sauf si une règle désigne le fichier, l'adresse ou l'outil). Si l'une d'elles en contient, une ligne
au-dessus des blocs de la requête le signale, avec un lien vers l'endroit où le mode données strict
se règle pour cet échange : vos réglages pour son projet quand ils règlent `data`, sinon **Règles**
→ **Protection** → **Données de production**. Latet lit les sorties dans les textes que conserve
l'historique : avec `history: metadata` ou `off`, il n'y a pas de ligne.

## Règles de champ

Une règle de champ nomme une colonne, une clé JSON ou un chemin JSON (`items[].sku`) ; `*` correspond
à n'importe quels caractères, et la casse ne compte pas. Tout autre caractère est pris tel qu'il est
écrit, `?` et crochets compris : `orders[].items[].sku` nomme donc ce chemin. Ses valeurs sont
masquées sous le type que vous indiquez, avec ou sans mode données strict :

```yaml
fields:
  - {name: note_*, type: NOTE}
  - {name: ral, type: SALARY}
  - {name: iban_fornitore, type: IBAN, secret: true}
```

- `secret: true` fait de ses valeurs des secrets : une valeur qui arrive en clair dans une requête la
  bloque.
- `mask: false` laisse un champ en clair en mode données strict. Sa place est dans vos propres
  réglages, pas dans le `latet.yaml` d'un projet, qui ne peut qu'ajouter de la protection.

Pour un champ, votre première règle qui lui correspond (d'abord vos réglages pour un projet, puis
vos règles globales) et la première du `latet.yaml` du projet qui lui correspond sont comparées : la
plus stricte s'applique (caviardé, puis masqué, puis en clair), la vôtre à égalité.

Un champ de type `EMAIL` emporte le domaine de chacune de ses adresses, celles d'une liste aussi
(séparées par des virgules, des lignes ou des `/`) : le domaine est masqué partout où il apparaît
ailleurs, dans le même texte et dans les suivants. Là où la plus stricte des deux règles s'applique
à un tel champ à la place de celle de type `EMAIL`, la vôtre ou celle du `latet.yaml`, les adresses
qu'elle y trouve emportent quand même leur domaine, quels que soient les noms des deux règles
(`contact`, `user.contact`, `cont*`, `*email*`), et cette règle garde son type. Il en va de même des
adresses d'un champ de l'entreprise de type `EMAIL` (Latet Enterprise, [règles
verrouillées](../../enterprise/locked-rules/)), quelle que soit la règle qui le prend. Une règle
avec un astérisque ou un nom plus général (`contact` à la place de `user.contact`) peut aussi nommer
d'autres champs, auxquels aucune règle ne donne le type `EMAIL` : dans ces champs, une adresse
qu'elle trouve emporte son domaine là où sa dernière étiquette est une de celles qu'un registre
attribue ou qu'une entreprise donne à ses propres hôtes (`.corp`, ou `.mycorp` là où l'adresse est
la valeur tout entière).

Dans un texte, une règle trouve la valeur écrite après sa clé de chacune de ces façons, seule sur sa
ligne ou au milieu d'autre texte :

| Écrite comme | Avec une règle pour `pin` |
| --- | --- |
| Une paire | `pin=580274`, `PIN='580274'`, `pin = "580274"`, `if pin == "580274"`, `pin := "580274"`, `PIN = b"580274"` |
| Une option d'une commande | `--pin=580274`, `-pin=580274`, `--pin 580274`, `java -Dpin=580274` |
| Une clé entre guillemets ou entre crochets | `os.environ["PIN"] = "580274"`, `config['pin'] = '580274'`, `{'pin': '580274'}`, `'pin' => '580274'` |
| Une clé suivie de deux-points en début de ligne | `pin: 580274`, `PIN:580274`, `- pin: "580274"  # mensuel`, `* PIN: 580274`, `1. PIN: 580274`, `**PIN:** 580274` |
| Du JSON écrit dans une chaîne, ses guillemets échappés | `{\"pin\": \"580274\"}`, `{\"pin\":580274}`, `{\\\"pin\\\": \\\"580274\\\"}`, `pin=\"580274\"` |
| Une balise XML, sur une ligne | `<pin>580274</pin>`, `<cfg:pin type="code">580274</cfg:pin>` |

`export PIN=`, `$env:PIN=`, `$pin =`, le `?pin=` d'une adresse web et un attribut sont aussi des
paires, et une clé avec un chemin (`printer.pin`) est nommée par sa dernière partie, comme une clé
JSON. Une clé en début de ligne peut suivre son indentation, le `- ` d'une liste, une puce markdown
(`*`, `+`, `1.`), le numéro qu'un outil de lecture donne à la ligne et le gras de markdown ; sa
valeur va jusqu'à la fin de la ligne ou jusqu'à son commentaire. Dans une chaîne JSON, son début et
un saut de ligne écrit `\n` commencent aussi une ligne, et la valeur s'arrête avec la chaîne ou avec
sa ligne : `{"stdout": "pin: 580274"}`. Une espace insécable autour du `=` ou des deux-points compte
comme une espace. Une chaîne avec un préfixe est la valeur, son préfixe laissé tel quel
(`PIN = b"580274"`, `f'580274'`). La valeur d'une balise va jusqu'à la balise qui la ferme sur la
même ligne ; sans elle, la valeur est le mot écrit juste après la balise (`<pin>580274`, dans une
ligne coupée). Une valeur entre guillemets échappés par une barre oblique inverse est lue après une
clé qu'une règle nomme, dans chacune de ces façons, comme dans la chaîne d'une commande
(`pin=\"580274\"`). Quelle que soit son allure, la valeur est celle de la règle : avec une règle
pour `pin`, le `int` de `pin: int` est masqué aussi. Ce qui ne dit rien n'est pas traité comme une
valeur, comme dans tout champ : `null`, `None`, `nil`, `true`, `false`, `n/a` et les tirets (`--`)
restent en clair. Une règle dont le nom est aussi un élément HTML (`code`, `title`, `label`, `time`)
masque aussi le texte de cet élément dans une page web, quand il tient sur une ligne.

Avec une règle secrète, du code ou du texte qui utilise le nom du champ, comme un élément de liste,
peut être lu comme sa valeur. Avec une règle secrète pour `password`, dans la ligne
`password: string;` d'une interface TypeScript, `string;` est lu comme le mot de passe ; avec une
règle secrète pour `code`, `<code>npm install</code>` donne `npm install` ; avec une règle secrète
pour `token`, l'élément de liste `1. Token: copy it from the settings page` donne
`copy it from the settings page`. Dès lors, ce texte est un secret que Latet connaît : il est masqué
partout où il apparaît, et une requête qui le contient encore en clair est bloquée, dans d'autres
sessions aussi. Pour l'éviter, donnez à la règle un nom plus précis (`db_password` plutôt que
`password`), ou gardez le champ masqué plutôt que secret. Si c'est déjà arrivé, changez ainsi la
règle et choisissez *Oublier* pour la valeur dans la page **Coffre-fort** : Latet cesse alors de la
masquer et de la bloquer.

Certaines façons d'écrire une valeur ne sont pas lues, avec une règle ou sans : un bloc YAML
(`pin: |`, sa valeur sur les lignes en dessous), les deux-points au milieu d'une ligne
(`def check(pin: int)`, `Enter the pin: 580274`), une clé et son `=` sur deux lignes, une clé juste
après un `/` (`/pin:580274`, `/srv/pin=580274`), une balise dont la valeur est sur des lignes à
part, `!=` (`if pin != "580274"`), une chaîne entre trois guillemets (`PIN = """580274"""`) et une
valeur entre parenthèses (`pin=(580274)`). Sur une ligne de JSON, une valeur s'arrête à un
échappement qui la termine une fois lu : un saut de ligne, une tabulation ou un guillemet (`\n`,
`\t`, `\"`). `pin=C:\temp` y est donc lu comme `C:`, tandis qu'un autre échappement, comme `\/`
pour une barre oblique, fait partie de la valeur. Une ligne qui commence seulement par un crochet
ou un guillemet, comme une ligne de journal (`[INFO] ...`) ou d'un CSV, n'est pas une ligne de
JSON : une barre oblique inverse y fait partie de la valeur. Une clé qu'aucune règle ne nomme n'est
lue que comme avant : dans une suite de paires et dans un fragment `"key": value`.

Ces clés sont cherchées dans un texte de toute longueur, en un seul passage quel que soit le nombre
de règles : au-delà de 2 000 000 caractères, où tableaux, JSON et suites de paires ne sont plus lus,
elles sont tout ce qui est cherché.

## Une fois une valeur rendue

Quand le modèle écrit une valeur factice donnée par le mode données strict, une règle de champ ou un
fichier qui compte comme données, Latet remet la vraie valeur en place avant que votre agent ne lise
la réponse. La sortie d'un outil liste la facture `AFT-8659-3438` de `4500.00` ; le modèle lit
`KRW-2291-7406` et `2145.10`, et appelle avec elles un outil de paiement ; l'outil reçoit
`AFT-8659-3438` et `4500.00`.

À partir de là, l'agent détient les vraies valeurs, et les envoie de nouveau sous d'autres formes : la
réponse du modèle avec une ligne ajoutée par l'agent, le résumé d'une conversation compactée, le
prompt d'un sous-agent, un fichier de mémoire, un outil qui affiche de nouveau la facture. Depuis
Latet 0.19.0, Latet marque chaque valeur qu'il rend, dans le coffre-fort à côté de la valeur, avant
qu'une partie quelconque de la réponse qui la contient n'atteigne l'agent, et cherche les valeurs
marquées comme dernière étape du masquage de chaque requête. Une marque qui ne peut pas être écrite
arrête la réponse à cet endroit, avec l'erreur de Latet, avant que la valeur ne sorte ; des marques
qui ne peuvent pas être lues font refuser la requête, comme un coffre-fort qui ne peut pas être lu.
Une valeur est marquée une seule fois dans la vie du coffre-fort, et sur un serveur pour toutes les
instances en quelques secondes. Un secret n'est jamais marqué : il est déjà masqué partout.

Les valeurs reviennent sous quatre sortes :

- **Codes et phrases :** un code d'au moins 5 lettres et chiffres, dont 4 chiffres, qui contient une
  lettre, un séparateur ou un zéro initial (`AFT-8659-3438`, `INV-1042`, `00123`) ; une phrase d'au
  moins 3 mots, ou d'au moins 16 caractères avec une espace (`HIV positive, refused the treatment`).
  Un nombre ou un montant, seul ou avec sa devise, une date et une adresse IP ne sont ni l'un ni
  l'autre. De tels codes et de telles phrases n'apparaissent pas par hasard dans d'autres textes.
- **Montants :** un nombre d'au moins 4 chiffres (`4500.00`, `12480`), sauf un nombre entier de 4
  chiffres.
- **Nombres entiers de 4 chiffres :** `4500`, mais aussi une année, un port ou une limite. C'est le
  texte qui dit lequel, pas la valeur : `2000.00`, une fois rendu, ne masque pas un simple `2000` dans
  d'autres conversations.
- **Le reste :** mots, dates, codes courts, nombres de moins de 4 chiffres.

| Où elle revient | Codes et phrases | Montants | Nombres entiers de 4 chiffres | Le reste |
| --- | --- | --- | --- | --- |
| Le texte du modèle, les chaînes et les clés de ses appels d'outils | masqué | masqué | masqué là où montré | masqué là où montré |
| Un nombre dans les appels d'outils du modèle | s.o. | masqué | masqué là où montré | s.o. |
| La sortie d'un outil, texte ou JSON | masqué | masqué là où montré (\*) | masqué là où montré (\*) | en clair |
| Une ligne écrite par le modèle, retrouvée dans votre texte ou le prompt système | masqué | masqué (\*) | masqué (\*) | mots et dates masqués |
| Votre texte, le prompt système | masqué | en clair | en clair | en clair |
| La description d'un outil | en clair | en clair | en clair | en clair |

- **Masqué, ou masqué là où montré.** *Masqué* vaut pour toute valeur rendue, dans n'importe quelle
  conversation où Latet les cherche (voir *Quand rien n'est cherché* plus bas). *Là où montré* vaut
  pour une valeur rendue que les requêtes de cette conversation ont montrée au modèle (avec le
  plugin de Claude Code, sa session). Une conversation dont Latet n'a pas lu le début compte comme
  ayant vu chaque montant rendu, dans les sorties de ses outils : par la passerelle, une
  conversation qui fait suite à un `previous_response_id` que Latet ne connaît pas, ou qui commence
  par la sortie d'un outil dont l'appel n'est pas dans la requête ; dans Claude Code, une session
  reprise, ou une session que le daemon n'a pas lue depuis son démarrage. Un nombre de moins de 4
  chiffres n'est jamais remis en place dans un appel d'outil, il n'y revient donc jamais.
- **Une ligne écrite par le modèle.** Latet retient chaque ligne d'au moins 16 caractères qui
  contenait une valeur rendue, par un hachage à clé et les valeurs qu'il y a rendues, jamais par son
  texte. Retrouvée dans un autre texte, comme le résumé d'une compaction, le prompt d'un sous-agent
  ou la réponse du modèle avec une ligne ajoutée, elle dit quelles valeurs y chercher, mots et dates
  compris. Les détecteurs lisent toujours tout le texte, si bien qu'un nom ou un mot de passe que
  Latet a appris après l'écriture de cette ligne est masqué aussi.
- **(\*) Ce que vous ou un outil avez écrit.** Un montant, ou un code fait de chiffres seuls, que vous
  ou un outil avez écrit n'est masqué que là où sa valeur factice, écrite par le modèle comme nombre
  dans un appel d'outil de cette conversation, reviendrait comme la valeur
  ([nombres dans un appel d'outil](../restoring-answers/#nombres-dans-un-appel-doutil)). Sinon il
  reste tel qu'il est écrit : un sous-agent à qui l'on dit *Commande 120 pièces de AFT-8659-3438 pour
  le magasin 00123* commande 120 pièces pour le magasin 00123, jamais pour celui d'une valeur factice.
  Là où les appels d'outils d'une conversation ne remettent aucun nombre en place, ceux-ci restent
  aussi tels qu'ils sont écrits : avec l'API de Gemini quand une requête demande les arguments en
  flux par morceaux (`streamFunctionCallArguments`), et dans Claude Code avec un plugin antérieur à
  la 0.19.0 ou une fois que sa vérification des appels a arrêté une requête.
- **Un montant que vous tapez reste.** L'agent demande *La facture AFT-8659-3438 est de 4500.00 :
  je la paie ?*, et vous répondez *Oui, paie la moitié de 4500.00*. Calculé sur la valeur factice,
  l'outil paierait la moitié de `2145.10`, sans aucun signalement ; votre montant parvient donc au
  fournisseur tel que vous l'avez tapé. À partir de ce message, les appels d'outils et les sorties
  des outils de la conversation gardent eux aussi ce montant en clair, afin que le modèle lise ce
  qu'on lui a demandé de payer, jamais une valeur factice qu'il n'a pas écrite. Ce qui précédait
  votre message ne change pas.
- **Les numéros de téléphone et de carte remis en place sous forme de chiffres seuls**, comme nombre
  en JSON ou dans une chaîne (`393389140233`), sont cherchés par leurs chiffres dans chaque projet,
  avec ou sans mode données strict : dans les textes et les appels du modèle, et dans la sortie d'un
  outil là où les appels d'outils remettent les nombres en place. Les détecteurs ne trouvent pas un
  numéro de téléphone sans son `+`, et un numéro de carte qu'un outil répète comme nombre JSON
  arrêterait toutes les requêtes suivantes.
- **Quand rien n'est cherché.** Là où aucune valeur n'a encore été rendue ; là où Latet est
  désactivé ; et, hors numéros de téléphone et de carte, dans un projet sans mode données strict,
  règles de champ, ni fichiers et adresses web qui comptent comme données, dans une conversation à
  laquelle aucune de leurs valeurs n'a été montrée. Une session sans projet, comme celle d'un
  sous-agent, est lue comme une session qui les utilise dès que vos règles globales ou l'un de vos
  projets les utilisent. Ce que Latet a écrit lui-même, une valeur factice de la conversation, n'est
  jamais lu, ni ce que vous laissez passer : la liste des valeurs autorisées, *Non sensible :
  toujours autoriser*, un champ avec `mask: false`.
- **Ce qui prend la place de la valeur.** Un code est masqué par sa valeur factice, dans la
  présentation de l'endroit où il est revenu. Un montant est masqué par sa valeur factice telle
  qu'elle a été donnée (`2145.10`), quelle que soit la présentation sous laquelle il est revenu
  (`4,500.00`) : le modèle lit le même montant dans une autre présentation, et un appel écrit avec
  lui donne `4500.00` à l'outil. Dans un nombre JSON, la valeur factice est écrite comme un nombre
  simple. La valeur rejoint celles de la conversation, afin que la réponse la remette en place et que
  le tableau de bord la montre.
- **Un nombre propre au modèle.** Un montant est cherché par sa valeur : là où `2000.00` a été rendu,
  le `2000.0`, le `2e3` ou le `2000.00` que le modèle écrit de lui-même est masqué aussi, de même
  qu'un nombre entier d'au moins 5 chiffres propre au modèle, comme un `timeout` de `10000` là où
  `10,000.00` a été rendu. Un appel écrit avec la valeur factice donne à l'outil le même nombre.

Ce qu'une conversation a déjà envoyé garde ses octets, afin que le cache du fournisseur tienne : les
textes du modèle que Latet a restaurés retournent au modèle tels qu'il les a écrits, et un texte de
vous ou d'un outil part tel qu'il était parti, renvoyé au même fournisseur, même là où il contient une
valeur rendue depuis. Envoyé à un autre fournisseur, par exemple après un changement d'URL de base,
ce texte est masqué à nouveau. Sur un serveur Latet, ces enregistrements, et les lignes écrites par le
modèle, durent une semaine après leur dernière utilisation, sur chaque instance.

### Ce qui reste en clair

- Tout ce que le mode données strict a masqué dans un tableau, là où le mode données strict, les
  règles de champ et les fichiers qui comptent comme données ne sont pas utilisés, sauf si une telle
  valeur a été montrée à la conversation.
- Un montant que vous tapez, et le même montant après lui dans cette conversation.
- Un nombre, ou un code fait de chiffres seuls, qu'un appel d'outil ne remettrait pas en place, là où
  vous ou un outil l'avez écrit : de moins de 4 chiffres, lisible de deux façons (`4,500`), au-delà de
  2<sup>53</sup>, commençant par 0. Et un montant écrit avec un autre signe que celui que Latet a
  rendu : un remboursement rendu comme `-4500.05` qu'un outil écrit sans son moins, un montant rendu
  comme `4500.05` qu'un outil liste comme débit (`-4500.05`), et un moins que Latet ne lit pas comme
  tel : après une espace (`- 4500.05`, `-€ 4500.05`), après le nombre (`4500.05-`), un tiret
  demi-cadratin, ou des parenthèses (`(4500.05)`).
- Un nombre entier de 4 chiffres, hors de la conversation à laquelle il a été montré.
- Les mots, dates, codes courts et nombres qu'un outil répète, ou qui arrivent dans un texte dont
  Latet ne connaît pas les lignes ; dans le texte propre du modèle après un redémarrage, une fois que
  l'agent n'envoie plus la sortie qui les avait montrés.
- Dans une réponse du modèle qui a rendu des valeurs sur plus de 256 lignes, les lignes au-delà de
  la 256e : Latet retient les 256 premières, et lit une ligne suivante comme une ligne qu'il ne
  connaît pas.
- Après un redémarrage, ou sur un serveur une fois l'enregistrement de la conversation disparu, dans
  la première requête d'une conversation qui continue : un montant rendu dont le nombre est aussi
  celui de la valeur factice d'une autre valeur (`4500.00` rendu, `4500.0` la valeur factice d'une
  autre valeur) est pris pour cette valeur factice, et reste en clair.
- Une phrase qui contient un chiffre, que le modèle a écrite regroupée autrement et que Latet a
  rendue avec ses lettres et ses chiffres d'un seul tenant (`North warehouse bay 7` en
  `northwarehousebay7`), là où elle revient ainsi ; sauf une phrase d'au moins 6 chiffres, dont 4 à
  la suite (`Pier 7 Dock 448219`), qui est aussi recherchée par ses lettres et ses chiffres.
- Un montant collé à une unité (`4500.00EUR`) ou écrit avec un exposant, dans un texte.
- Une valeur qu'un outil a changée : un total, une date dans un autre format. Une valeur que vous
  avez collée avant qu'elle soit rendue, dans la même conversation avec le même fournisseur.
- Ce qui a été rendu avant Latet 0.19.0, dans une conversation qui continue après la mise à jour :
  commencez-en une nouvelle. Une valeur rendue après une sauvegarde que vous restaurez ensuite : la
  sauvegarde ne contient aucune marque d'elle.
- Dans Claude Code avec un plugin antérieur à la 0.19.0, comme dans une session restée ouverte
  pendant la mise à jour : une valeur que seul le texte d'une réponse vous montre à l'écran n'est
  pas marquée, et reste en clair là où elle revient dans un autre texte, comme le vôtre. Relancez
  Claude Code après la mise à jour.
- Après un *Oublier*, la valeur : rien n'en est gardé, sa marque comprise, et une ancienne
  conversation qui continue peut l'envoyer de nouveau. Commencez-en une nouvelle.
- Les valeurs que le coffre-fort d'une clé d'API rend, à une application ou aux agents que son jeton
  sert par la passerelle : un tel coffre-fort ne marque rien
  ([l'API pour les applications](../../applications/#masqué-deux-fois-restauré-deux-fois)).

Un montant de 3 chiffres ou moins dans un appel d'outil reste la valeur factice, et il est signalé.

## Choisir les colonnes à laisser en clair

Le mode données strict masque toutes les valeurs : le modèle ne peut donc pas non plus lire un état
ou une date. `SHIPPED` devient `QXWRLTE`, et un agent à qui l'on demande quelles commandes ont été
expédiées en retard n'a rien sur quoi s'appuyer. La plupart des tableaux ont des colonnes qui ne
disent rien d'une personne, et le tableau de bord les propose.

Dans un échange, sous une sortie d'outil que le mode données strict a masquée, ouvrez *Choisir les
colonnes à laisser en clair*. Chaque colonne de la sortie est accompagnée d'une proposition et de sa
raison :

| Proposition | Pour |
| --- | --- |
| **Laisser en clair** | un nom qui indique des ID ou des codes, des dates d'événements (`created_at`, `order_date`), des états (`status`, `state`), oui ou non (`active`), des comptages (`qty`) |
| **Laisser masquée** | des données personnelles ou un secret trouvés dans ses valeurs ; un nom qui concerne des personnes (`customer`, `created_by`, `doctor`), des secrets (`api_key`), la santé, les convictions ou la vie privée (`hiv_status`, `marital_status`) ; du texte libre ; des dates de naissance ou de décès |
| **À vous de voir** | les montants ; des dates, oui ou non, ou quelques valeurs qui se répètent, quand le nom ne dit pas ce qu'elles sont ; les colonnes sur lesquelles rien ne renseigne |

Une colonne n'est proposée en clair que si son nom dit ce qu'elle contient et que rien dans ses
valeurs n'est une donnée personnelle ou un secret : les mêmes détecteurs les vérifient, comme tout le
reste. Le format des valeurs ne suffit jamais à mettre une colonne en clair, car les noms
d'utilisateur se répètent comme les états. Les propositions sont un point de départ : regardez les
valeurs affichées à côté de chaque colonne avant d'appliquer.

Les colonnes proposées en clair sont déjà cochées. *Laisser 2 colonnes en clair* ajoute une règle pour
chacune, comme `{name: status, mask: false}`, en tête de vos réglages pour le projet (*Ce projet*) ou
de vos règles globales (*Partout*) : parmi vos règles, la première qui correspond l'emporte, donc une
règle plus large que vous avez écrite, comme `note_*`, ne la masque pas à nouveau ; une règle du `latet.yaml` du
projet qui masque la colonne continue de s'y appliquer, quoi que vous choisissiez. Les sorties
suivantes montrent ces colonnes telles quelles. Rien ne s'applique tant que vous n'avez pas cliqué.

- **Calculée à l'ouverture de la liste.** Les colonnes sont lues dans la sortie que conserve
  l'historique, sur votre machine, et rien de nouveau n'est stocké. Avec `history: metadata` ou `off`,
  il n'y a pas de liste.
- **L'avis du relecteur local, si vous le demandez.** Avec le [relecteur local](../llm-review/)
  activé, *Demander au relecteur local* lui envoie les noms des colonnes et quelques valeurs de
  chacune, et affiche son avis à côté des propositions. Il n'est jamais appliqué tout seul.
- **Les règles propres à un projet tiennent.** Une colonne que vos réglages pour un projet masquent y
  reste masquée, quoi qu'ajoute *Partout* : la liste l'indique, et *Ce projet* la change. Une colonne
  que le `latet.yaml` du projet masque y reste masquée quoi que vous choisissiez, et la liste dit
  laquelle.
- **Après un redémarrage,** les réglages d'un projet se chargent à sa session suivante : d'ici là, le
  choix ne peut aller que dans vos règles globales.
- **Codex et OpenCode** envoient toute la conversation avec chaque requête, et Latet la masque de
  nouveau à chaque fois : dès la requête suivante, les sorties qu'elle contient déjà partent aussi avec
  ces colonnes en clair. Dans Claude Code, une sortie reste telle que le plugin l'a masquée à son
  arrivée.

Pour une seule colonne, cliquez sur l'une de ses valeurs : le panneau qui s'ouvre propose
*Ne pas masquer `status` dans ce projet*, et indique quand le nom d'une colonne ressemble à un ID, une
date, un état ou un comptage.

## Le garde-fou anti-extraction

```yaml
dump_guard: 50
```

Une sortie d'outil qui contient plus de valeurs personnelles que ce nombre (noms, adresses e-mail,
numéros de téléphone, numéros d'identité...) est retenue : le modèle reçoit à la place une courte note
qui lui demande de réclamer moins de lignes ou des comptages. Le tableau de bord marque l'échange
*Sortie retenue*. Non défini, ou 0 : aucune limite.

Dans le profil `max`, avec le [modèle local de noms](../../getting-started/installation/) installé,
une sortie d'outil est aussi lue à la recherche de noms et d'adresses : les textes et les clés d'une
sortie JSON sont lus d'un coup, et une sortie que le modèle ne peut pas lire en cinq secondes est
retenue de la même façon, avec une note qui demande au modèle de réclamer moins de lignes ou de
champs. Rien de ce qu'il y aurait trouvé ne part en clair.

## Le navigateur

Un agent qui pilote un navigateur lit les pages comme des sorties d'outils : instantanés
d'accessibilité, HTML, résultats de scripts, réponses réseau. Le mode données strict s'y applique
comme au reste, tableaux compris.

Ses captures d'écran sont des images : avec la [reconnaissance de texte](../images/) installée, leur
texte est lu et masqué, et chaque valeur est recouverte par sa valeur factice. Pour n'envoyer dans un
projet que les images que Latet a lues et masquées, ou aucune :

```yaml
images: mask    # or block: no image or PDF is sent
```

## Dans un projet

Ces clés fonctionnent dans [config.yaml](../../reference/configuration/), dans le
[`latet.yaml`](../projects/) d'un projet et dans vos propres réglages pour un projet. Le fichier du
projet ne peut qu'ajouter de la protection :

| Clé | Dans `latet.yaml` | Dans vos réglages pour le projet |
| --- | --- | --- |
| `data` | seulement `strict` | `strict` ou `normal` |
| `data_tools` | ignoré | ajouté aux vôtres |
| `data_files` | ajouté | ajouté aux vôtres |
| `data_hosts` | ajouté | ajouté aux vôtres |
| `fields` | seulement les règles qui masquent, d'un type qui y est masqué | toute règle, `mask: false` compris |
| `dump_guard` | seulement plus bas | toute valeur ; 0 le désactive |
| `images` | seulement moins d'images : `mask`, puis `block` | `allow`, `mask` ou `block` |
| `ocr` | seulement `auto` | `auto` ou `off` |

Un projet dont le profil est `max`, dans son fichier ou dans vos réglages pour lui, a le mode données
strict activé, sauf si `data` en dispose autrement à cet endroit ou dans vos règles globales.
