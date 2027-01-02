---
title: Dati di produzione
description: Mascherare i risultati delle query, le risposte delle API e i log che un agente legge, ogni valore o campo per campo.
---

Un agente che indaga su un bug spesso legge dati reali: una query sul database di produzione, la
risposta di un'API REST, un log, una pagina nel browser. I rilevatori di Latet vi trovano ciò che ha
un formato riconoscibile, come indirizzi email, IBAN, token e numeri identificativi. Una nota, uno
stipendio o una clausola di un contratto non hanno un formato: in una tabella uscirebbero così come
sono.

Latet legge quegli output in base alla loro struttura. L'output di uno strumento è spesso una tabella,
un documento JSON o righe di coppie `key=value`, e il nome di ogni colonna o chiave dice cosa sono i
suoi valori. Tre cose lo sfruttano:

| | Quando | Cosa maschera |
| --- | --- | --- |
| **Colonne segrete** | sempre | i valori delle colonne e delle chiavi con il nome di un segreto: `password_hash`, `api_key`, `reset_token` |
| **Regole di campo** | quando le scrivi | i valori dei campi che indichi, come un tipo tuo |
| **Modalità dati rigorosa** | con il profilo `max`, o quando la attivi | ogni altro valore della struttura |

## Le strutture che Latet legge

- **Tabelle:** psql, CSV, TSV e separate da `;`, markdown, HTML, e le tabelle dello snapshot di
  accessibilità di un browser (`columnheader`, `cell`), e le tabelle disegnate con caratteri di
  riquadro (`console.table` di Node, lo stile unicode di psql).
- **Coppie `key=value`:** due o più su una riga, come in un log. Una chiave che una
  [regola di campo](#regole-di-campo) nomina viene letta anche da sola, e negli altri modi in cui si
  scrive un valore dopo una chiave, come `pin = 580274`, `--pin 580274`, `pin: 580274`,
  `<pin>580274</pin>` o un JSON scritto dentro una stringa; senza una regola, una coppia da sola resta
  testo, come una frase che contiene un `=`. Un valore senza virgolette termina al suo primo spazio,
  tranne un numero di telefono che lo inizia: ne comprende allora i gruppi
  (`phone=+39 347 123 4567`).
- **JSON:** un documento intero valore per valore, ognuno con il suo percorso (`items[].sku`); un
  frammento `"key": value` dentro un altro testo, come una riga di log, in base alla sua chiave.

Un testo di più di 2.000.000 di caratteri non viene letto per le sue strutture; le chiavi che le tue
regole di campo nominano vi vengono cercate comunque, e dove conta come dati (la modalità dati
rigorosa, o un file o un indirizzo che una regola nomina) ognuna delle sue righe è mascherata per
intero.

## Colonne segrete

Sono sempre attive. Un CSV di utenti:

```text
id,email,api_key,password_hash,reset_token,role
7,ops@acme-intra.com,ak_live_9fK2LmQx7Rt3vW8zB1nY5pD,$2b$12$Kq3v0rZQ8xGm1o5t,8f14e45fceea167a,admin
```

esce così:

```text
id,email,api_key,password_hash,reset_token,role
7,oliver@consolidated-e55f.example,ak_live_3zF1ObRs6Wa1eH2mU6tO2fM,p5cp22yIa9h4bDH9pBx9p8n,a03c15f272977c30,admin
```

La chiave, l'hash e il token sono segreti per via della loro colonna, l'indirizzo email per via del
suo formato; `admin` resta com'è. Una colonna segreta resta mascherata anche quando una regola di
campo lascia in chiaro il suo campo.

## Modalità dati rigorosa

La attiva il [profilo `max`](../profiles/). Con gli altri profili, o per dirlo esplicitamente:

```yaml
data: strict
```

`data: normal` la disattiva anche con `max`; se ometti `data`, decide il profilo. Disattivarla dove è
attiva riduce la protezione: se lo fa un agente o la riga di comando, la modifica attende la tua
approvazione.

Ogni valore di una tabella, di un documento JSON o di coppie `key=value` nell'output di uno strumento
viene mascherato; i nomi delle colonne e delle chiavi restano, tranne una chiave che è essa stessa un
valore, come un indirizzo email, che viene mascherata come i valori ovunque. Il risultato di una
query:

```text
 id | status  | amount | note
----+---------+--------+-------------------------------
 17 | SHIPPED | 1250.5 | call back on +44 20 7946 0958
```

esce così:

```text
 id | status  | amount | note
----+---------+--------+-------------------------------
 17 | QXWRLTE | 2939.3 | wkqp xoaj zd +44 20 3318 4452
```

- **Lo stesso valore riceve sempre lo stesso valore fittizio.** Conteggi, raggruppamenti e join
  continuano a funzionare su ciò che il modello legge.
- **Una query scritta con un valore fittizio viene eseguita con il valore reale.** Il modello scrive
  `WHERE status = 'QXWRLTE'`; lo strumento esegue `WHERE status = 'SHIPPED'`.
- **Un valore fittizio mantiene il formato del valore.** Un numero resta un numero con altrettante
  cifre, una data ISO una data valida (entro due anni da quella reale), un orario un orario valido.
  Quando per un formato non restano valori fittizi liberi, come con centinaia di id di tre cifre in
  un solo output, il valore fittizio è più lungo di un carattere.
- **Un link resta un link.** Un indirizzo web mantiene lo schema (`https://`, `s3://`...); il resto è
  mascherato.
- **Ciò che nomina un valore o dice come appare una pagina resta in chiaro:** un segnaposto di un
  template o di una shell (`${from}`, `{{ subject }}`, `$MAIL_FROM`), e `class` e `style` del markup
  che un comando stampa, a meno che lo stile carichi un indirizzo. Una riga di tabella che non
  corrisponde alle sue colonne è mascherata per intero.
- **Un valore trovato dentro un altro mantiene il suo tipo.** Il numero di telefono nella nota riceve
  un numero di telefono fittizio; il resto della nota viene mascherato come nota.
- **Un valore viene mascherato nella sua struttura, e dove Latet l'ha restituito.** `SHIPPED` viene
  mascherato nella tabella, non nel tuo codice: la modalità dati rigorosa non aggiunge i suoi valori a
  quelli mascherati ovunque. Una volta che Latet ha rimesso a posto un valore per l'agente, in una
  risposta o in una chiamata a uno strumento, lo cerca anche nelle richieste successive
  ([quando un valore viene restituito](#quando-un-valore-viene-restituito)).
- **I valori di uno o due caratteri restano in chiaro,** come `17` qui sopra: dicono poco, e un valore
  fittizio così corto non si potrebbe distinguere in una risposta. Restano in chiaro anche i valori
  vuoti e le parole che stanno per nessun valore o per sì e no, come `null`, `n/a`, `true` e `false`.
- **Un valore più lungo di 16.384 caratteri viene oscurato,** non sostituito con un valore fittizio:
  il modello riceve `[REDACTED:DATA]`, e niente viene rimesso al suo posto.
- **I file restano come sono.** L'output degli strumenti che leggono file (`Read`, `Grep`, `Glob`,
  `LS`... di Claude Code) è codice e documenti, non dati, a meno che una regola indichi il file
  ([file che contano come dati](#file-che-contano-come-dati)). Gli altri rilevatori vi si applicano
  comunque, e così ciò che Latet ha restituito: un codice o una frase che ha rimesso a posto per
  l'agente viene mascherato anche in un file.
- **Lo stesso vale per i risultati web.** I risultati delle ricerche e le pagine (`WebSearch`,
  `WebFetch`) sono contenuti pubblici, non i tuoi dati, e arrivano come JSON: la modalità dati
  rigorosa trasformerebbe ogni titolo e ogni indirizzo in lettere casuali, lasciando al modello niente
  da leggere o da citare. Gli altri rilevatori vi si applicano comunque, quindi una chiave o un
  indirizzo email in una pagina viene mascherato come in qualsiasi altro posto, e così un codice o una
  frase che Latet ha restituito. Per coprire comunque
  una pagina web, indica il suo indirizzo in `data_hosts`
  ([indirizzi web che contano come dati](#indirizzi-web-che-contano-come-dati)). Per coprire uno
  strumento web, aggiungilo a `data_tools` insieme a ogni altro strumento che la modalità dati
  rigorosa deve coprire: una volta impostato `data_tools`, la modalità dati rigorosa copre solo gli
  strumenti che indica, e `"*"` indica tutti gli strumenti tranne quelli che leggono file.

### Quali strumenti

La modalità dati rigorosa copre l'output di ogni strumento, tranne quelli che leggono file e gli
strumenti web. Per coprirne solo alcuni, indicali, con `*` per qualsiasi sequenza di caratteri:

```yaml
data: strict
data_tools: [mcp__postgres__*, Bash]
```

Uno strumento di un server MCP porta il nome del server: `mcp__crm__*` indica ogni strumento del
server `crm`.

Un comando che esegui con `!` in Claude Code conta come output dello strumento `Bash`.

Codex legge i file con comandi della shell, quindi in Codex la modalità dati rigorosa copre anche i
file che legge. Indica il suo strumento per il database in `data_tools` per coprire solo quello.

### File che contano come dati

```yaml
data: strict
data_files: ["exports/**", "data/*.csv", ".env*"]
```

Un file indicato da un pattern conta come dati, che la modalità dati rigorosa sia attiva o no: basta indicarlo. Un file che l'agente legge e il cui percorso corrisponde a un pattern conta come dati: ogni suo
valore viene mascherato, come nell'output di uno strumento. Un pattern senza barra indica un file per
nome (`*.json`, `.env*`), uno con la barra la fine del suo percorso (`exports/**`, `**/*.csv`); `*`
indica qualsiasi sequenza di caratteri, e maiuscole e minuscole non contano. I valori si trovano
secondo il formato del file:

- **JSON** (`.json`, `.jsonl`, o un file con un altro nome che contiene JSON): ogni stringa e ogni
  numero, secondo il percorso della sua chiave, come nell'output JSON di uno strumento. Le chiavi
  restano.
- **Tabelle** (`.csv`, `.tsv`): ogni cella, secondo la sua colonna.
- **File `.env`, properties e ini:** il valore di ogni riga `KEY=value`.
- **YAML:** ogni valore, secondo il suo percorso (`servers[].host`); le chiavi e la struttura restano.
- **Qualsiasi altro file:** le tabelle, le coppie `key=value` e i frammenti JSON che contiene.

Ogni valore viene sostituito dov'è: il file conserva le sue righe, i loro numeri e le sue chiavi,
così l'agente può ancora modificarlo in base al testo che ha letto, e una modifica scritta con un
valore fittizio scrive il valore reale. Solo gli strumenti che restituiscono il testo di un file lo
rendono dati (`Read` e `NotebookRead` di Claude Code): le righe di una ricerca (`Grep`) e un elenco
(`Glob`, `LS`) restano come sono. Quando `Edit`, `MultiEdit` o `Write` di Claude Code modificano un
file indicato da un pattern, le righe del file che mostrano, che l'agente potrebbe non aver mai letto,
vengono mascherate come il file, anche quando `data_tools` indica altri strumenti.

- **Un pattern ampio copre più dei dati.** `*.json` copre anche `package.json` e `tsconfig.json`, i
  cui valori verrebbero allora mascherati ovunque nella conversazione: indica le cartelle che
  contengono dati (`exports/**`).
- **Il markdown conta solo quando un pattern lo indica** (`*.md`, `docs/**/*.md`): gli agenti
  leggono le loro istruzioni e i loro documenti in markdown, e un pattern per ogni file (`*`) li
  lascia come sono. In un file markdown indicato da un pattern vengono mascherate solo le tabelle, mai
  il testo.
- **I PDF non sono coperti:** Latet non legge il testo di un PDF, quindi una richiesta che ne contiene
  uno come documento non viene inviata ([immagini](../images/)).

### Indirizzi web che contano come dati

```yaml
data: strict
data_hosts: [api.internal.example.com, "*.salesforce.com"]
```

Un indirizzo indicato da un pattern conta come dati, che la modalità dati rigorosa sia attiva o no. Una pagina che uno strumento web (`WebFetch`) scarica da un host che corrisponde a un pattern conta
come dati, come l'output di uno strumento: ogni valore delle sue tabelle, del suo JSON e delle coppie
`key=value` viene mascherato. `*` indica qualsiasi sequenza di caratteri; maiuscole, minuscole e
porta non contano. Un pattern per ogni sottodominio indica anche il dominio stesso: anche
`salesforce.com` rientra in `*.salesforce.com`. Un host scritto con un punto finale (`example.com.`)
è lo stesso host scritto senza. Una ricerca (`WebSearch`) non ha un indirizzo proprio. Per coprire le
ricerche, aggiungi `WebSearch` a `data_tools` insieme agli altri strumenti che vuoi coprire, oppure
scrivi `data_tools: ["*"]` per ogni strumento tranne quelli che leggono file: un `data_tools` che
indica solo `WebSearch` copre soltanto le ricerche, e lascia fuori i tuoi strumenti per il database e
per la shell. Con la modalità dati rigorosa attiva, impostare `data_tools` dove era vuoto la
restringe, quindi questa modifica attende la tua approvazione.

Aggiungere un pattern o un indirizzo si applica subito; toglierne uno copre meno, quindi riduce la
protezione: se lo fa un agente o la riga di comando, la modifica attende la tua approvazione. Nella
dashboard si impostano in **Regole** → **Protezione** → **Dati di produzione**, accanto agli
strumenti.

### In uno scambio

La modalità dati rigorosa si imposta in **Regole** → **Protezione** → **Dati di produzione**, o
nelle tue impostazioni per un progetto; uno scambio non ha un interruttore per attivarla. Mentre è
disattivata per uno scambio (nel progetto dello scambio, o nelle tue regole globali per uno scambio
senza progetto), la dashboard chiede a Latet se uno dei dieci output di strumenti più recenti della
richiesta contiene una tabella, del JSON o coppie `key=value`, letto come per
[scegliere le colonne da lasciare in chiaro](#scegliere-le-colonne-da-lasciare-in-chiaro), e viene
da uno strumento che la modalità dati rigorosa copre ([quali strumenti](#quali-strumenti): non uno
che legge file, né uno strumento web, a meno che una regola indichi il file, l'indirizzo o lo strumento). Se ne trova uno, una riga sopra i
blocchi della richiesta lo segnala, con un link a dove si imposta la modalità dati rigorosa per quello
scambio: le tue impostazioni per il suo progetto quando impostano `data`, altrimenti **Regole** →
**Protezione** → **Dati di produzione**. Latet legge gli output dai testi che conserva la
cronologia: con `history: metadata` o `off` la riga non c'è.

## Regole di campo

Una regola di campo indica una colonna, una chiave JSON o un percorso JSON (`items[].sku`); `*`
corrisponde a qualsiasi sequenza di caratteri, e maiuscole e minuscole non contano. Ogni altro
carattere viene preso com'è scritto, `?` e parentesi quadre comprese, quindi `orders[].items[].sku`
indica proprio quel percorso. I suoi valori vengono mascherati come il tipo che indichi, con o senza
modalità dati rigorosa:

```yaml
fields:
  - {name: note_*, type: NOTE}
  - {name: ral, type: SALARY}
  - {name: iban_fornitore, type: IBAN, secret: true}
```

- `secret: true` rende segreti i suoi valori: uno che arriva in chiaro in una richiesta la blocca.
- `mask: false` lascia un campo in chiaro nella modalità dati rigorosa. Va nelle tue impostazioni, non
  nel `latet.yaml` di un progetto, che può solo aggiungere protezione.

Per un campo si confrontano la tua prima regola che gli corrisponde (prima le tue impostazioni per
un progetto, poi le tue regole globali) e la prima del `latet.yaml` del progetto che gli
corrisponde: si applica la più severa (oscurato, poi mascherato, poi in chiaro), la tua a parità di
severità.

Un campo di tipo `EMAIL` porta con sé il dominio di ciascuno dei suoi indirizzi, anche di quelli di
un elenco (separati da virgole, da righe o da `/`): il dominio viene mascherato ovunque compaia
altrove, nello stesso testo e in quelli successivi. Dove a un campo così si applica, al posto di
quella di tipo `EMAIL`, la più severa delle due regole, la tua o quella del `latet.yaml`, gli
indirizzi che vi trova portano comunque con sé i loro domini, qualunque nome abbiano le due regole
(`contact`, `user.contact`, `cont*`, `*email*`), e quella regola mantiene il suo tipo. Lo stesso
vale per quelli di un campo dell'azienda di tipo `EMAIL` (Latet Enterprise, [regole
bloccate](../../enterprise/locked-rules/)), qualunque regola lo prenda. Una regola con un asterisco
o con un nome più generico (`contact` al posto di `user.contact`) può riguardare anche altri campi,
a cui nessuna regola dà il tipo `EMAIL`: lì un indirizzo che trova porta con sé il suo dominio dove
l'ultima etichetta è una che un registro assegna o che un'azienda dà ai propri host (`.corp`, oppure
`.mycorp` dove l'indirizzo è l'intero valore).

In un testo, una regola trova il valore scritto dopo la sua chiave in ognuno di questi modi, da solo
sulla sua riga o in mezzo ad altro testo:

| Scritto come | Con una regola per `pin` |
| --- | --- |
| Una coppia | `pin=580274`, `PIN='580274'`, `pin = "580274"`, `if pin == "580274"`, `pin := "580274"`, `PIN = b"580274"` |
| Un'opzione di un comando | `--pin=580274`, `-pin=580274`, `--pin 580274`, `java -Dpin=580274` |
| Una chiave tra virgolette o parentesi quadre | `os.environ["PIN"] = "580274"`, `config['pin'] = '580274'`, `{'pin': '580274'}`, `'pin' => '580274'` |
| Una chiave con i due punti all'inizio di una riga | `pin: 580274`, `PIN:580274`, `- pin: "580274"  # mensile`, `* PIN: 580274`, `1. PIN: 580274`, `**PIN:** 580274` |
| Un JSON scritto dentro una stringa, le virgolette precedute da `\` | `{\"pin\": \"580274\"}`, `{\"pin\":580274}`, `{\\\"pin\\\": \\\"580274\\\"}`, `pin=\"580274\"` |
| Un tag XML, su una riga | `<pin>580274</pin>`, `<cfg:pin type="code">580274</cfg:pin>` |

Anche `export PIN=`, `$env:PIN=`, `$pin =`, il `?pin=` di un indirizzo web e un attributo sono
coppie, e una chiave con un percorso (`printer.pin`) viene indicata dalla sua ultima parte, come una
chiave JSON. Una chiave all'inizio di una riga può seguire il suo rientro, il `- ` di un elenco, un
punto elenco di markdown (`*`, `+`, `1.`), il numero che uno strumento di lettura dà alla riga e il
grassetto di markdown; il suo valore arriva fino alla fine della riga o al suo commento. Dentro una
stringa JSON, il suo inizio e un a capo scritto come `\n` iniziano anch'essi una riga, e il valore
finisce con la stringa o con la sua riga: `{"stdout": "pin: 580274"}`. Uno spazio indivisibile
intorno all'`=` o ai due punti conta come uno spazio. Una stringa con un prefisso è il valore, con
il prefisso lasciato com'è (`PIN = b"580274"`, `f'580274'`). Il valore di un tag arriva fino al tag
che lo chiude sulla stessa riga; senza quello, il valore è la parola scritta subito dopo il tag
(`<pin>580274`, in una riga tagliata). Un valore tra virgolette precedute da una barra rovesciata
viene letto dopo una chiave che una regola nomina, in ognuno di questi modi, come nella stringa di
un comando (`pin=\"580274\"`). Qualunque aspetto abbia, il valore è della regola: con una regola per
`pin`, anche l'`int` di `pin: int` viene mascherato. Ciò che non dice nulla non viene trattato come
un valore, come in ogni campo: `null`, `None`, `nil`, `true`, `false`, `n/a` e i trattini (`--`)
restano in chiaro. Una regola il cui nome è anche un elemento HTML (`code`, `title`, `label`,
`time`) maschera il testo di quell'elemento anche in una pagina web, quando sta su una riga.

Con una regola segreta, il codice o il testo che usa il nome del campo, come una voce di un elenco,
può essere letto come il suo valore. Con una regola segreta per `password`, nella riga
`password: string;` di un'interfaccia TypeScript `string;` viene letto come la password; con una
regola segreta per `code`, da `<code>npm install</code>` viene letto `npm install`; con una regola
segreta per `token`, dalla voce di elenco `1. Token: copy it from the settings page` viene letto
`copy it from the settings page`. Da quel momento quel testo è un segreto che Latet conosce: viene
mascherato ovunque compaia, e una richiesta che lo contiene ancora in chiaro viene bloccata, anche
in altre sessioni. Per evitarlo, dai alla regola un nome più preciso (`db_password` invece di
`password`), oppure lascia il campo mascherato invece che segreto. Se è già successo, cambia così la
regola e usa *Dimentica* sul valore nella pagina **Cassaforte**: Latet smette di mascherarlo e di
bloccarlo.

Alcuni modi di scrivere un valore non vengono letti, con una regola o senza: un blocco YAML
(`pin: |`, con il valore sulle righe sotto), i due punti dentro una riga (`def check(pin: int)`,
`Enter the pin: 580274`), una chiave e il suo `=` su due righe, una chiave subito dopo una `/`
(`/pin:580274`, `/srv/pin=580274`), un tag il cui valore sta su righe proprie, `!=`
(`if pin != "580274"`), una stringa tra tre virgolette (`PIN = """580274"""`) e un valore tra
parentesi (`pin=(580274)`). Su una riga di JSON un valore finisce a un escape che, una volta letto,
lo chiude: un a capo, una tabulazione o una virgoletta (`\n`, `\t`, `\"`). Lì `pin=C:\temp` viene
quindi letto come `C:`, mentre un altro escape, come `\/` per una barra, fa parte del valore. Una
riga che inizia soltanto con una parentesi quadra o una virgoletta, come una riga di log
(`[INFO] ...`) o di un CSV, non è una riga di JSON: lì una barra rovesciata fa parte del valore.
Una chiave che nessuna regola nomina viene letta solo come prima: in una serie di coppie e in un
frammento `"key": value`.

Queste chiavi vengono cercate in un testo di qualsiasi lunghezza, in un solo passaggio qualunque sia
il numero delle regole: oltre 2.000.000 di caratteri, dove tabelle, JSON e serie di coppie non
vengono più lette, sono tutto ciò che si cerca.

## Quando un valore viene restituito

Quando il modello scrive un valore fittizio dato dalla modalità dati rigorosa, da una regola di campo o
da un file che conta come dati, Latet rimette a posto il valore reale prima che il tuo agente legga la
risposta. L'output di uno strumento elenca la fattura `AFT-8659-3438` di `4500.00`; il modello legge
`KRW-2291-7406` e `2145.10`, e chiama con questi uno strumento di pagamento; lo strumento riceve
`AFT-8659-3438` e `4500.00`.

Da lì in poi l'agente ha i valori reali, e li invia di nuovo in altre forme: la risposta del modello
con una riga aggiunta dall'agente, il riassunto di una conversazione compattata, il prompt di un
subagente, un file di memoria, uno strumento che stampa di nuovo la fattura. Da Latet 0.19.0, Latet
marca ogni valore che restituisce, nella cassaforte accanto al valore, prima che qualsiasi parte della
risposta che lo contiene arrivi all'agente, e cerca i valori marcati come ultimo passo del
mascheramento di ogni richiesta. Una marcatura che non si può scrivere ferma lì la risposta, con
l'errore di Latet, prima che il valore esca; se le marcature non si possono leggere, la richiesta viene
rifiutata, come quando non si può leggere la cassaforte. Un valore viene marcato una volta sola nella
vita della cassaforte, e su un server per tutte le istanze nel giro di pochi secondi. Un segreto non
viene mai marcato: è già mascherato ovunque.

I valori tornano in quattro tipi:

- **Codici e frasi:** un codice di almeno 5 lettere e cifre, di cui 4 cifre, che contiene una
  lettera, un separatore o uno zero iniziale (`AFT-8659-3438`, `INV-1042`, `00123`); una frase di
  almeno 3 parole, o di almeno 16 caratteri con uno spazio (`HIV positive, refused the treatment`). Un
  numero o un importo, da solo o con la sua valuta, una data e un indirizzo IP non sono né codici né
  frasi. Codici e frasi così non compaiono per caso in altri testi.
- **Importi:** un numero di almeno 4 cifre (`4500.00`, `12480`), tranne un numero intero di 4 cifre.
- **Numeri interi di 4 cifre:** `4500`, ma anche un anno, una porta o un limite. È il testo a dire
  quale sia, non il valore: `2000.00`, una volta restituito, non maschera un semplice `2000` in altre
  conversazioni.
- **Il resto:** parole, date, codici brevi, numeri sotto le 4 cifre.

| Dove torna | Codici e frasi | Importi | Numeri interi di 4 cifre | Il resto |
| --- | --- | --- | --- | --- |
| Il testo del modello, le stringhe e le chiavi delle sue chiamate | mascherato | mascherato | mascherato dove mostrato | mascherato dove mostrato |
| Un numero nelle chiamate del modello | n/a | mascherato | mascherato dove mostrato | n/a |
| L'output di uno strumento, testo o JSON | mascherato | mascherato dove mostrato (\*) | mascherato dove mostrato (\*) | in chiaro |
| Una riga scritta dal modello, trovata nel tuo testo o nel prompt di sistema | mascherato | mascherato (\*) | mascherato (\*) | parole e date mascherate |
| Il tuo testo, il prompt di sistema | mascherato | in chiaro | in chiaro | in chiaro |
| La descrizione di uno strumento | in chiaro | in chiaro | in chiaro | in chiaro |

- **Mascherato, o mascherato dove mostrato.** *Mascherato* vale per ogni valore restituito, in
  qualsiasi conversazione in cui Latet li cerca (vedi *Quando non si cerca nulla* qui sotto). *Dove
  mostrato* vale per un valore restituito che le richieste di questa conversazione hanno mostrato al
  modello (con il plugin di Claude Code, la sua sessione). Una conversazione di cui Latet non ha
  letto l'inizio conta come se le fosse stato mostrato ogni importo restituito, negli output dei
  suoi strumenti: attraverso il gateway, una che prosegue da un `previous_response_id` che Latet non
  conosce, o che comincia con l'output di uno strumento la cui chiamata non è nella richiesta; in
  Claude Code, una sessione ripresa, o una che il daemon non ha letto da quando è partito. Un numero
  sotto le 4 cifre non viene mai rimesso a posto in una chiamata, quindi lì non torna mai.
- **Una riga scritta dal modello.** Latet ricorda ogni riga di almeno 16 caratteri che conteneva un
  valore restituito, con un hash con chiave e i valori che vi ha restituito, mai con il suo testo.
  Ritrovata in un altro testo, come il riassunto di una compattazione, il prompt di un subagente o la
  risposta del modello con una riga aggiunta, dice quali valori cercarvi, parole e date comprese. I
  rilevatori leggono comunque tutto il testo, quindi anche un nome o una password che Latet ha
  imparato dopo che quella riga è stata scritta viene mascherato.
- **(\*) Ciò che hai scritto tu o uno strumento.** Un importo, o un codice di sole cifre, scritto da
  te o da uno strumento viene mascherato solo dove il suo valore fittizio, scritto dal modello come
  numero in una chiamata di quella conversazione, tornerebbe come il valore
  ([numeri in una chiamata a uno strumento](../restoring-answers/#numeri-in-una-chiamata-a-uno-strumento)).
  Altrimenti resta com'è scritto: un subagente a cui si dice *Ordina 120 pezzi di AFT-8659-3438 per
  il negozio 00123* ordina 120 pezzi per il negozio 00123, mai per quello di un valore fittizio. Dove
  le chiamate di una conversazione non rimettono a posto nessun numero, anche questi restano come
  sono scritti: con l'API di Gemini quando una richiesta chiede gli argomenti in streaming a pezzi
  (`streamFunctionCallArguments`), e in Claude Code con un plugin precedente alla 0.19.0 o dopo che il
  suo controllo delle chiamate ha fermato una richiesta.
- **Un importo che scrivi tu resta.** L'agente chiede *La fattura AFT-8659-3438 è di 4500.00: la
  pago?*, e tu rispondi *Sì, paga metà di 4500.00*. Calcolata sul valore fittizio, lo strumento
  pagherebbe metà di `2145.10`, senza alcuna segnalazione; quindi il tuo importo arriva al provider
  come l'hai scritto. Da quel messaggio in poi, anche le chiamate e gli output degli strumenti della
  conversazione lasciano quell'importo in chiaro, così che il modello legga quello che gli è stato
  chiesto di pagare, mai un valore fittizio che non ha scritto lui. Ciò che veniva prima del tuo
  messaggio non cambia.
- **Numeri di telefono e numeri di carta rimessi a posto come sole cifre**, come numero in JSON o in
  una stringa (`393389140233`), vengono cercati per le loro cifre in ogni progetto, con o senza la
  modalità dati rigorosa: nei testi e nelle chiamate del modello, e nell'output di uno strumento dove
  le chiamate rimettono a posto i numeri. I rilevatori non trovano un numero di telefono senza il suo
  `+`, e un numero di carta che uno strumento ripete come numero JSON fermerebbe tutte le richieste
  successive.
- **Quando non si cerca nulla.** Dove non è ancora stato restituito nessun valore; dove Latet è
  spento; e, a parte numeri di telefono e numeri di carta, in un progetto senza modalità dati
  rigorosa, regole di campo, o file e indirizzi web che contano come dati, in una conversazione a
  cui non è stato mostrato nessuno dei loro valori. Una sessione senza progetto, come quella di un
  subagente, viene letta come una che li usa quando li usano le tue regole globali o uno qualsiasi
  dei tuoi progetti. Ciò che Latet ha scritto da sé, un valore fittizio della conversazione, non
  viene mai letto, né ciò che lasci passare: la lista dei valori consentiti, *Non sensibile:
  consenti sempre*, un campo con `mask: false`.
- **Che cosa prende il posto del valore.** Un codice viene mascherato con il suo valore fittizio,
  nel formato del punto in cui è tornato. Un importo viene mascherato con il suo valore fittizio come
  era stato dato (`2145.10`), in qualunque formato sia tornato (`4,500.00`): il modello legge lo
  stesso importo in un altro formato, e una chiamata scritta con quello dà allo strumento `4500.00`.
  In un numero JSON il valore fittizio viene scritto come numero semplice. Il valore si aggiunge a
  quelli della conversazione, così che la risposta lo rimetta a posto e la dashboard lo mostri.
- **Un numero del modello stesso.** Un importo viene cercato per il suo valore: dove è stato
  restituito `2000.00`, viene mascherato anche `2000.0`, `2e3` o `2000.00` scritto dal modello per
  conto suo, e così un numero intero di almeno 5 cifre del modello, come un `timeout` di `10000` dove
  è stato restituito `10,000.00`. Una chiamata scritta con il valore fittizio dà allo strumento lo
  stesso numero.

Ciò che una conversazione ha già inviato mantiene i suoi byte, così che la cache del provider regga:
i testi del modello che Latet ha ripristinato tornano al modello così come li ha scritti, e un tuo
testo o quello di uno strumento esce come era uscito, inviato di nuovo allo stesso provider, anche
dove contiene un valore restituito dopo. Inviato a un altro provider, per esempio dopo un cambio
dell'URL di base, quel testo viene mascherato da capo. Su un server di Latet questi registri, e le
righe scritte dal modello, durano una settimana dal loro ultimo uso, su ogni istanza.

### Cosa resta in chiaro

- Tutto ciò che la modalità dati rigorosa ha mascherato in una tabella, dove non si usano la
  modalità dati rigorosa, le regole di campo e i file che contano come dati, a meno che alla
  conversazione sia stato mostrato un valore così.
- Un importo che scrivi tu, e lo stesso importo dopo di esso in quella conversazione.
- Un numero, o un codice di sole cifre, che una chiamata non rimetterebbe a posto, dove l'hai scritto
  tu o uno strumento: sotto le 4 cifre, leggibile in due modi (`4,500`), oltre 2<sup>53</sup>, che
  comincia con 0. E un importo scritto con un segno diverso da quello che Latet ha restituito: un
  rimborso restituito come `-4500.05` che uno strumento scrive senza il meno, un importo restituito
  come `4500.05` che uno strumento elenca come addebito (`-4500.05`), e un meno che Latet non legge
  come tale: dopo uno spazio (`- 4500.05`, `-€ 4500.05`), dopo il numero (`4500.05-`), un trattino
  medio, o le parentesi (`(4500.05)`).
- Un numero intero di 4 cifre, fuori dalla conversazione a cui è stato mostrato.
- Parole, date, codici brevi e numeri che uno strumento ripete, o che arrivano in un testo di cui
  Latet non conosce le righe; nel testo del modello stesso dopo un riavvio, quando l'agente non invia
  più l'output che li aveva mostrati.
- In una risposta del modello che ha restituito valori su più di 256 righe, le righe oltre la 256ª:
  Latet ricorda le prime 256, e legge una riga successiva come una riga che non conosce.
- Dopo un riavvio, o su un server quando il registro della conversazione non c'è più, nella prima
  richiesta di una conversazione che prosegue: un importo restituito il cui numero è anche quello
  del valore fittizio di un altro valore (`4500.00` restituito, `4500.0` il valore fittizio di un
  altro valore) viene preso per quel valore fittizio, e resta in chiaro.
- Una frase che contiene una cifra, che il modello ha scritto raggruppata in altro modo e che Latet
  ha restituito con lettere e cifre tutte attaccate (`North warehouse bay 7` come
  `northwarehousebay7`), dove torna così; tranne una frase con almeno 6 cifre, di cui 4 di fila
  (`Pier 7 Dock 448219`), che viene cercata anche per le sue lettere e cifre.
- Un importo attaccato a un'unità (`4500.00EUR`) o scritto con un esponente, in un testo.
- Un valore che uno strumento ha cambiato: un totale, una data in un altro formato. Un valore che hai
  incollato prima che venisse restituito, nella stessa conversazione con lo stesso provider.
- Ciò che è stato restituito prima di Latet 0.19.0, in una conversazione che prosegue dopo
  l'aggiornamento: iniziane una nuova. Un valore restituito dopo un backup che poi ripristini: il
  backup non contiene la sua marcatura.
- In Claude Code con un plugin precedente alla 0.19.0, come in una sessione rimasta aperta durante
  l'aggiornamento: un valore che solo il testo di una risposta ti mostra sullo schermo non viene
  marcato, e resta in chiaro dove torna in un altro testo, come il tuo. Riavvia Claude Code dopo
  l'aggiornamento.
- Dopo un *Dimentica*, il valore: non se ne conserva nulla, marcatura compresa, e una vecchia
  conversazione che prosegue può inviarlo di nuovo. Iniziane una nuova.
- I valori che la cassaforte di una chiave API restituisce, a un'applicazione o agli agenti che il
  suo token serve attraverso il gateway: una cassaforte così non marca nulla
  ([l'API per le applicazioni](../../applications/#mascherato-due-volte-ripristinato-due-volte)).

Un importo di 3 cifre o meno in una chiamata resta il valore fittizio, e viene segnalato.

## Scegliere le colonne da lasciare in chiaro

La modalità dati rigorosa maschera ogni valore, quindi il modello non può leggere nemmeno uno stato o
una data: `SHIPPED` diventa `QXWRLTE`, e un agente a cui si chiede quali ordini sono stati spediti in
ritardo non ha niente su cui basarsi. La maggior parte delle tabelle ha colonne che non dicono nulla
di una persona, e la dashboard le propone.

In uno scambio, sotto l'output di uno strumento che la modalità dati rigorosa ha mascherato, apri
*Scegli le colonne da lasciare in chiaro*. Ogni colonna dell'output ha una proposta e il suo motivo:

| Proposta | Per |
| --- | --- |
| **Lascia in chiaro** | un nome che indica id o codici, date di eventi (`created_at`, `order_date`), stati (`status`, `state`), sì o no (`active`), conteggi (`qty`) |
| **Lascia mascherata** | dati personali o un segreto trovati nei suoi valori; un nome che riguarda persone (`customer`, `created_by`, `doctor`), segreti (`api_key`), salute, convinzioni o vita privata (`hiv_status`, `marital_status`); testo libero; date di nascita o di morte |
| **Decidi tu** | importi; date, sì o no, o pochi valori che si ripetono, quando il nome non dice cosa sono; le colonne su cui niente dà indicazioni |

Una colonna viene proposta in chiaro solo quando il suo nome dice cosa contiene e niente nei suoi
valori è un dato personale o un segreto: li controllano gli stessi rilevatori di tutto il resto. Il
formato dei valori da solo non mette mai una colonna in chiaro, perché i nomi utente si ripetono come
gli stati. Le proposte sono un punto di partenza: guarda i valori mostrati accanto a ogni colonna
prima di applicare.

Le colonne proposte in chiaro sono già selezionate. *Lascia 2 colonne in chiaro* aggiunge una regola
per ognuna, come `{name: status, mask: false}`, in cima alle tue impostazioni per il progetto
(*Questo progetto*) o alle tue regole globali (*Ovunque*): tra le tue regole vince la prima che
corrisponde, quindi una tua regola più ampia come `note_*` non la maschera di nuovo; una regola del
`latet.yaml` del progetto che maschera la colonna continua a valere lì, qualunque cosa tu scelga.
Gli output successivi mostrano quelle colonne così come sono. Non si applica nulla finché non fai
clic.

- **Calcolato quando apri l'elenco.** Le colonne vengono lette dall'output che conserva la cronologia,
  sul tuo computer, e non viene salvato nulla di nuovo. Con `history: metadata` o `off` non c'è
  nessun elenco.
- **Il parere del revisore locale, se lo chiedi.** Con il [revisore locale](../llm-review/) attivo,
  *Chiedi al revisore locale* gli invia i nomi delle colonne e alcuni valori di ognuna, e mostra il
  suo parere accanto alle proposte. Non viene mai applicato da solo.
- **Le regole di un progetto continuano a valere.** Una colonna che le tue impostazioni per un progetto
  mascherano lì resta mascherata, qualunque cosa aggiunga *Ovunque*: l'elenco lo dice, e *Questo
  progetto* la cambia. Una colonna che il `latet.yaml` del progetto maschera lì resta mascherata
  qualunque cosa tu scelga, e l'elenco dice quale.
- **Dopo un riavvio,** le impostazioni di un progetto si caricano alla sua sessione successiva: fino
  ad allora la scelta può andare solo nelle tue regole globali.
- **Codex e OpenCode** inviano tutta la conversazione con ogni richiesta, e Latet la maschera di nuovo
  ogni volta: dalla richiesta successiva, anche gli output già presenti escono con quelle colonne in
  chiaro. In Claude Code un output resta come il plugin l'ha mascherato quando è arrivato.

Per una sola colonna, fai clic su uno dei suoi valori: il pannello che si apre propone
*Non mascherare `status` in questo progetto*, e dice quando il nome di una colonna sembra un id, una
data, uno stato o un conteggio.

## La protezione dai dump

```yaml
dump_guard: 50
```

L'output di uno strumento che contiene più valori personali di questo numero (nomi, indirizzi email,
numeri di telefono, numeri identificativi...) viene trattenuto: il modello riceve al suo posto una
breve nota che gli dice di chiedere meno righe o dei conteggi. La dashboard segna lo scambio con
*Trattenuto*. Non impostato, o 0: nessun limite.

Nel profilo `max`, con il [modello locale dei nomi](../../getting-started/installation/) installato,
l'output di uno strumento viene letto anche in cerca di nomi e indirizzi: i testi e le chiavi di un
output JSON vengono letti tutti insieme, e uno che il modello non riesce a leggere entro cinque
secondi viene trattenuto allo stesso modo, con una nota che dice al modello di chiedere meno righe o
campi. Nulla di ciò che vi avrebbe trovato esce in chiaro.

## Il browser

Un agente che guida un browser legge le pagine come output di strumenti: snapshot di accessibilità,
HTML, risultati di script, risposte di rete. La modalità dati rigorosa si applica a essi come al
resto, tabelle comprese.

I suoi screenshot sono immagini: con il [riconoscimento del testo](../images/) installato, il loro
testo viene letto e mascherato, e ogni valore viene coperto con il suo valore fittizio. Per inviare in
un progetto solo le immagini che Latet ha letto e mascherato, o nessuna:

```yaml
images: mask    # or block: no image or PDF is sent
```

## In un progetto

Queste chiavi funzionano in [config.yaml](../../reference/configuration/), nel
[`latet.yaml`](../projects/) di un progetto e nelle tue impostazioni per un progetto. Il file del
progetto può solo aggiungere protezione:

| Chiave | In `latet.yaml` | Nelle tue impostazioni per il progetto |
| --- | --- | --- |
| `data` | solo `strict` | `strict` o `normal` |
| `data_tools` | ignorato | aggiunto ai tuoi |
| `data_files` | aggiunto | aggiunto ai tuoi |
| `data_hosts` | aggiunto | aggiunto ai tuoi |
| `fields` | solo regole che mascherano, di un tipo mascherato lì | qualsiasi regola, `mask: false` compreso |
| `dump_guard` | solo più basso | qualsiasi valore; 0 la disattiva |
| `images` | solo meno immagini: `mask`, poi `block` | `allow`, `mask` o `block` |
| `ocr` | solo `auto` | `auto` o `off` |

Un progetto il cui profilo è `max`, nel suo file o nelle tue impostazioni per il progetto, ha la
modalità dati rigorosa attiva, a meno che `data` non dica altrimenti lì o nelle tue regole globali.
