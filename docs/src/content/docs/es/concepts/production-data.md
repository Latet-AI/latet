---
title: Datos de producción
description: Enmascarar los resultados de consultas, las respuestas de API y los registros que lee un agente, todos los valores o campo a campo.
---

Un agente que investiga un fallo suele leer datos reales: una consulta a la base de datos de
producción, la respuesta de una API REST, un registro, una página en el navegador. Los detectores de
Latet encuentran ahí lo que tiene un formato reconocible, como direcciones de correo electrónico,
IBAN, tokens y números de identificación. Una nota, un salario o una cláusula de un contrato no
tienen formato: en una tabla saldrían tal cual.

Latet lee esas salidas por su estructura. La salida de una herramienta suele ser una tabla, un
documento JSON o líneas de pares `key=value`, y el nombre de cada columna o clave dice qué son sus
valores. Hay tres cosas que lo aprovechan:

| | Cuándo | Qué enmascara |
| --- | --- | --- |
| **Columnas secretas** | siempre | los valores de las columnas y las claves con nombre de secreto: `password_hash`, `api_key`, `reset_token` |
| **Reglas de campo** | cuando las escribes | los valores de los campos que indicas, como un tipo tuyo |
| **Modo de datos estricto** | con el perfil `max`, o cuando lo activas | todos los demás valores de la estructura |

## Las estructuras que lee Latet

- **Tablas:** psql, CSV, TSV y separadas por `;`, markdown, HTML, y las tablas de la instantánea de
  accesibilidad de un navegador (`columnheader`, `cell`), y las tablas dibujadas con caracteres de
  recuadro (`console.table` de Node, el estilo unicode de psql).
- **Pares `key=value`:** dos o más en una línea, como en un registro. Una clave que una
  [regla de campo](#reglas-de-campo) nombra se lee también aislada, y en las otras maneras de escribir
  un valor tras una clave, como `pin = 580274`, `--pin 580274`, `pin: 580274`, `<pin>580274</pin>` o
  un JSON escrito dentro de una cadena; sin una regla, un par aislado queda como texto, como una frase
  que contiene un `=`. Un valor sin comillas termina en su primer espacio, salvo un número de teléfono
  que lo empiece: entonces incluye sus grupos (`phone=+39 347 123 4567`).
- **JSON:** un documento entero valor a valor, cada uno con su ruta (`items[].sku`); un fragmento
  `"key": value` dentro de otro texto, como una línea de registro, por su clave.

Un texto de más de 2.000.000 de caracteres no se lee en busca de estructuras; las claves que nombran
tus reglas de campo se buscan en él de todos modos, y donde cuenta como datos (el modo de datos
estricto, o un archivo o una dirección que una regla nombra), cada una de sus líneas se enmascara
entera.

## Columnas secretas

Siempre están activadas. Un CSV de usuarios:

```text
id,email,api_key,password_hash,reset_token,role
7,ops@acme-intra.com,ak_live_9fK2LmQx7Rt3vW8zB1nY5pD,$2b$12$Kq3v0rZQ8xGm1o5t,8f14e45fceea167a,admin
```

sale así:

```text
id,email,api_key,password_hash,reset_token,role
7,oliver@consolidated-e55f.example,ak_live_3zF1ObRs6Wa1eH2mU6tO2fM,p5cp22yIa9h4bDH9pBx9p8n,a03c15f272977c30,admin
```

La clave, el hash y el token son secretos por su columna, y la dirección de correo electrónico, por
su formato; `admin` se deja tal cual. Una columna secreta sigue enmascarada aunque una regla de campo
deje su campo en claro.

## Modo de datos estricto

Lo activa el [perfil `max`](../profiles/). Con los demás perfiles, o para indicarlo de forma
explícita:

```yaml
data: strict
```

`data: normal` lo desactiva también con `max`; si no pones `data`, decide el perfil. Desactivarlo
donde está activado reduce la protección: si lo hace un agente o la línea de comandos, espera tu
aprobación.

Se enmascaran todos los valores de una tabla, de un documento JSON o de pares `key=value` en la
salida de una herramienta; los nombres de las columnas y de las claves se mantienen, salvo una clave
que es en sí misma un valor, como una dirección de correo, que se enmascara como los valores en
todas partes. El resultado de una consulta:

```text
 id | status  | amount | note
----+---------+--------+-------------------------------
 17 | SHIPPED | 1250.5 | call back on +44 20 7946 0958
```

sale así:

```text
 id | status  | amount | note
----+---------+--------+-------------------------------
 17 | QXWRLTE | 2939.3 | wkqp xoaj zd +44 20 3318 4452
```

- **El mismo valor recibe siempre el mismo valor ficticio.** Los recuentos, las agrupaciones y los
  joins siguen funcionando con lo que lee el modelo.
- **Una consulta escrita con un valor ficticio se ejecuta con el valor real.** El modelo escribe
  `WHERE status = 'QXWRLTE'`; la herramienta ejecuta `WHERE status = 'SHIPPED'`.
- **Un valor ficticio mantiene el formato del valor.** Un número sigue siendo un número con la misma
  cantidad de dígitos; una fecha ISO, una fecha válida (a menos de dos años de la real), y una hora,
  una hora válida. Cuando a un formato no le quedan valores ficticios libres, como con cientos de
  identificadores de tres dígitos en una misma salida, el valor ficticio tiene un carácter más.
- **Un enlace sigue siendo un enlace.** Una dirección web conserva su esquema (`https://`,
  `s3://`...); el resto se enmascara.
- **Lo que nombra un valor o dice cómo se ve una página queda en claro:** un marcador de posición de
  una plantilla o de una shell (`${from}`, `{{ subject }}`, `$MAIL_FROM`), y los atributos `class` y
  `style` del marcado que imprime un comando, salvo que el estilo cargue una dirección. Una fila de
  tabla que no encaja en sus columnas se enmascara entera.
- **Lo que se encuentra dentro de un valor mantiene su propio tipo.** El número de teléfono de la
  nota recibe un número de teléfono ficticio; el resto de la nota se enmascara como nota.
- **Un valor se enmascara en su estructura, y donde Latet lo devolvió.** `SHIPPED` se enmascara en
  la tabla, no en tu código: el modo de datos estricto no añade sus valores a los que se enmascaran en
  todas partes. Una vez que Latet ha devuelto un valor a su sitio para el agente, en una respuesta o
  en una llamada a una herramienta, lo busca también en las peticiones siguientes
  ([una vez devuelto un valor](#una-vez-devuelto-un-valor)).
- **Los valores de uno o dos caracteres se quedan en claro,** como `17` arriba: dicen poco, y un
  valor ficticio tan corto no se podría distinguir en una respuesta. Los valores vacíos y las
  palabras que significan ninguno o sí y no, como `null`, `n/a`, `true` y `false`, también se quedan
  en claro.
- **Un valor de más de 16.384 caracteres se suprime,** no se sustituye por un valor ficticio: el modelo
  recibe `[REDACTED:DATA]`, y no se restaura nada.
- **Los archivos se dejan tal cual.** La salida de las herramientas que leen archivos (`Read`,
  `Grep`, `Glob`, `LS`... de Claude Code) es código y documentos, no datos, salvo que una regla
  nombre el archivo ([archivos que cuentan como datos](#archivos-que-cuentan-como-datos)). Los demás
  detectores se le siguen aplicando, y también lo que Latet devolvió: un código o una frase que
  devolvió a su sitio para el agente se enmascara también en un archivo.
- **Y también los resultados web.** Los resultados de búsqueda y las páginas (`WebSearch`,
  `WebFetch`) son contenido público, no tus datos, y llegan como JSON: el modo de datos estricto
  convertiría cada título y cada dirección en letras al azar, y el modelo no tendría nada que leer
  ni que citar. Los demás detectores se les siguen aplicando, así que una clave o una dirección de
  correo electrónico en una página se enmascara como en cualquier otro sitio, y también un código o
  una frase que Latet devolvió. Para cubrir de todos
  modos una página web, indica su dirección en `data_hosts`
  ([direcciones web que cuentan como datos](#direcciones-web-que-cuentan-como-datos)). Para cubrir una
  herramienta web, añádela a `data_tools` junto con todas las demás herramientas que el modo de datos
  estricto deba cubrir: en cuanto `data_tools` está definido, el modo de datos estricto cubre solo las
  herramientas que nombra, y `"*"` nombra todas menos las que leen archivos.

### Qué herramientas

El modo de datos estricto cubre la salida de todas las herramientas, excepto las que leen archivos y
las herramientas web. Para cubrir solo algunas, indícalas, con `*` para cualquier secuencia de
caracteres:

```yaml
data: strict
data_tools: [mcp__postgres__*, Bash]
```

Una herramienta de un servidor MCP lleva el nombre del servidor: `mcp__crm__*` nombra todas las
herramientas del servidor `crm`.

Un comando que ejecutas con `!` en Claude Code cuenta como salida de la herramienta `Bash`.

Codex lee los archivos con comandos de shell, así que en Codex el modo de datos estricto cubre
también los archivos que lee. Indica su herramienta de base de datos en `data_tools` para cubrir
solo esa.

### Archivos que cuentan como datos

```yaml
data: strict
data_files: ["exports/**", "data/*.csv", ".env*"]
```

Un archivo que un patrón nombra cuenta como datos tanto si el modo de datos estricto está activado como si no: basta con nombrarlo. Un archivo que lee el agente y cuya ruta coincide con un patrón cuenta como datos: se enmascaran
todos sus valores, como en la salida de una herramienta. Un patrón sin barra nombra un archivo por su
nombre (`*.json`, `.env*`), uno con barra el final de su ruta (`exports/**`, `**/*.csv`); `*`
coincide con cualquier secuencia de caracteres, y las mayúsculas y minúsculas no importan. Los
valores se encuentran según el formato del archivo:

- **JSON** (`.json`, `.jsonl`, o un archivo de otro nombre que contiene JSON): cada cadena y cada
  número, según la ruta de su clave, como en la salida JSON de una herramienta. Las claves se
  mantienen.
- **Tablas** (`.csv`, `.tsv`): cada celda, según su columna.
- **Archivos `.env`, properties e ini:** el valor de cada línea `KEY=value`.
- **YAML:** cada valor, según su ruta (`servers[].host`); las claves y la estructura se mantienen.
- **Cualquier otro archivo:** las tablas, los pares `key=value` y los fragmentos JSON que contiene.

Cada valor se sustituye donde está: el archivo conserva sus líneas, la numeración de esas líneas y sus claves, así que
el agente puede seguir editándolo según el texto que leyó, y una edición escrita con un valor
ficticio escribe el valor real. Solo las herramientas que devuelven el texto de un archivo lo
convierten en datos (`Read` y `NotebookRead` de Claude Code): las líneas de una búsqueda (`Grep`) y
un listado (`Glob`, `LS`) se quedan como están. Cuando `Edit`, `MultiEdit` o `Write` de Claude Code
cambian un archivo que un patrón nombra, las líneas del archivo que muestran, que el agente quizá
nunca leyó, se enmascaran como el archivo, aunque `data_tools` nombre otras herramientas.

- **Un patrón amplio cubre más que datos.** `*.json` cubre también `package.json` y `tsconfig.json`,
  cuyos valores se enmascararían entonces en toda la conversación: indica las carpetas que contienen
  datos (`exports/**`).
- **El markdown solo cuenta cuando un patrón lo nombra** (`*.md`, `docs/**/*.md`): los agentes leen
  sus instrucciones y sus documentos en markdown, y un patrón para todos los archivos (`*`) los deja
  tal cual. En un archivo markdown que un patrón nombra solo se enmascaran sus tablas, nunca su
  texto.
- **Los archivos PDF no se cubren:** Latet no lee el texto de un PDF, así que una petición que lleve
  uno como documento no se envía ([imágenes](../images/)).

### Direcciones web que cuentan como datos

```yaml
data: strict
data_hosts: [api.internal.example.com, "*.salesforce.com"]
```

Una dirección que un patrón nombra cuenta como datos tanto si el modo de datos estricto está activado como si no. Una página que una herramienta web (`WebFetch`) obtiene de un host que coincide con un patrón cuenta
como datos, como la salida de una herramienta: se enmascaran todos los valores de sus tablas, de su
JSON y de sus pares `key=value`. `*` coincide con cualquier secuencia de caracteres; las mayúsculas,
las minúsculas y el puerto no importan. Un patrón para todos los subdominios nombra también el
propio dominio: `*.salesforce.com` nombra también `salesforce.com`. Un host escrito con un punto
final (`example.com.`) es el mismo host que sin él. Una búsqueda (`WebSearch`) no tiene una dirección
propia. Para cubrir las búsquedas, añade `WebSearch` a `data_tools` con las demás herramientas que
quieras cubrir, o escribe `data_tools: ["*"]` para todas menos las que leen archivos: un `data_tools`
que nombre solo `WebSearch` cubre únicamente las búsquedas, y deja fuera tus herramientas de base de
datos y de shell. Con el modo de datos estricto activado, definir `data_tools` donde estaba vacío lo
restringe, así que ese cambio espera tu aprobación.

Añadir un patrón o una dirección se aplica enseguida; quitar uno cubre menos, así que reduce la
protección: si lo hace un agente o la línea de comandos, espera tu aprobación. En el panel se
configuran en **Reglas** → **Protección** → **Datos de producción**, junto a las herramientas.

### En un intercambio

El modo de datos estricto se configura en **Reglas** → **Protección** → **Datos de producción**, o
en tus ajustes para un proyecto; un intercambio no tiene un interruptor para él. Mientras está
desactivado para un intercambio (en el proyecto del intercambio, o en tus reglas globales para un
intercambio sin proyecto), el panel pregunta a Latet si una de las diez salidas de herramienta más
recientes de la petición contiene una tabla, JSON o pares `key=value`, leídos como para
[elegir las columnas que dejar en claro](#elegir-las-columnas-que-dejar-en-claro), y viene de una
herramienta que cubre el modo de datos estricto ([qué herramientas](#qué-herramientas): no una que
lee archivos, ni una herramienta web, salvo que una regla nombre el archivo, la dirección o la herramienta). Si alguna los contiene, una línea
encima de los bloques de la petición lo indica, con un enlace a donde se configura el modo de datos
estricto para ese intercambio: tus ajustes para su proyecto cuando configuran `data`; si no,
**Reglas** → **Protección** → **Datos de producción**. Latet lee las salidas de los textos que
guarda el historial: con `history: metadata` u `off` no hay línea.

## Reglas de campo

Una regla de campo indica una columna, una clave JSON o una ruta JSON (`items[].sku`); `*` equivale
a cualquier secuencia de caracteres, y no se distingue entre mayúsculas y minúsculas. Cualquier otro
carácter se toma tal como está escrito, incluidos `?` y los corchetes, así que
`orders[].items[].sku` indica esa ruta. Sus valores se enmascaran como el tipo que indiques, con el
modo de datos estricto o sin él:

```yaml
fields:
  - {name: note_*, type: NOTE}
  - {name: ral, type: SALARY}
  - {name: iban_fornitore, type: IBAN, secret: true}
```

- `secret: true` convierte sus valores en secretos: uno que llega en claro a una petición la
  bloquea.
- `mask: false` deja un campo en claro en el modo de datos estricto. Va en tus propios ajustes, no
  en el `latet.yaml` de un proyecto, que solo puede añadir protección.

Para un campo se comparan tu primera regla que coincide con él (primero tus ajustes para un
proyecto, luego tus reglas globales) y la primera del `latet.yaml` del proyecto que coincide con él:
se aplica la más estricta (suprimido, luego enmascarado, luego en claro), y la tuya si son igual de
estrictas.

Un campo de tipo `EMAIL` lleva consigo el dominio de cada una de sus direcciones, también las de una
lista (separadas por comas, por líneas o por `/`): el dominio se enmascara dondequiera que aparezca,
en el mismo texto y en los siguientes. Donde a un campo así se le aplica la más estricta de las dos
reglas en lugar de la de tipo `EMAIL`, la tuya o la del `latet.yaml`, las direcciones que encuentra
en él llevan consigo sus dominios igualmente, tengan los nombres que tengan las dos reglas
(`contact`, `user.contact`, `cont*`, `*email*`), y esa regla conserva su tipo. Lo mismo vale para
las direcciones de un campo de la empresa de tipo `EMAIL` (Latet Enterprise, [reglas
bloqueadas](../../enterprise/locked-rules/)), sea cual sea la regla que lo toma. Una regla con un
asterisco o con un nombre más general (`contact` en lugar de `user.contact`) puede nombrar también
otros campos, a los que ninguna regla da el tipo `EMAIL`: en ellos, una dirección que encuentra
lleva consigo su dominio donde su última etiqueta es una de las que asigna un registro o que una
empresa da a sus propios hosts (`.corp`, o `.mycorp` donde la dirección es todo el valor).

En un texto, una regla encuentra el valor escrito tras su clave de cada una de estas maneras, aislado
en su línea o entre otro texto:

| Escrito como | Con una regla para `pin` |
| --- | --- |
| Un par | `pin=580274`, `PIN='580274'`, `pin = "580274"`, `if pin == "580274"`, `pin := "580274"`, `PIN = b"580274"` |
| Una opción de un comando | `--pin=580274`, `-pin=580274`, `--pin 580274`, `java -Dpin=580274` |
| Una clave entre comillas o corchetes | `os.environ["PIN"] = "580274"`, `config['pin'] = '580274'`, `{'pin': '580274'}`, `'pin' => '580274'` |
| Una clave con dos puntos al principio de una línea | `pin: 580274`, `PIN:580274`, `- pin: "580274"  # mensual`, `* PIN: 580274`, `1. PIN: 580274`, `**PIN:** 580274` |
| Un JSON escrito dentro de una cadena, con sus comillas escapadas | `{\"pin\": \"580274\"}`, `{\"pin\":580274}`, `{\\\"pin\\\": \\\"580274\\\"}`, `pin=\"580274\"` |
| Una etiqueta XML, en una línea | `<pin>580274</pin>`, `<cfg:pin type="code">580274</cfg:pin>` |

También son pares `export PIN=`, `$env:PIN=`, `$pin =`, el `?pin=` de una dirección web y un
atributo, y una clave con una ruta (`printer.pin`) se nombra por su última parte, como una clave
JSON. Una clave al principio de una línea puede ir tras su sangría, el `- ` de una lista, una viñeta
de markdown (`*`, `+`, `1.`), el número que una herramienta de lectura da a la línea y la negrita de
markdown; su valor llega hasta el final de la línea o hasta su comentario. Dentro de una cadena
JSON, su inicio y un salto de línea escrito como `\n` también empiezan una línea, y el valor termina
con la cadena o con su línea: `{"stdout": "pin: 580274"}`. Un espacio de no separación alrededor del
`=` o de los dos puntos cuenta como un espacio. Una cadena con un prefijo es el valor, con el
prefijo tal cual (`PIN = b"580274"`, `f'580274'`). El valor de una etiqueta llega hasta la etiqueta
que la cierra en la misma línea; sin ella, el valor es la palabra escrita justo después de la
etiqueta (`<pin>580274`, en una línea cortada). Un valor entre comillas escapadas con una barra
invertida se lee tras una clave que una regla nombra, en cualquiera de estas maneras, como en la
cadena de un comando (`pin=\"580274\"`). Tenga el aspecto que tenga, el valor es de la regla: con
una regla para `pin`, también se enmascara el `int` de `pin: int`. Lo que no dice nada no se trata
como un valor, como en cualquier campo: `null`, `None`, `nil`, `true`, `false`, `n/a` y los guiones
(`--`) quedan en claro. Una regla cuyo nombre es también un elemento de HTML (`code`, `title`,
`label`, `time`) enmascara también el texto de ese elemento en una página web, cuando cabe en una
línea.

Con una regla secreta, el código o el texto que usa el nombre del campo, como un elemento de una
lista, puede leerse como su valor. Con una regla secreta para `password`, en la línea
`password: string;` de una interfaz de TypeScript se lee `string;` como la contraseña; con una regla
secreta para `code`, de `<code>npm install</code>` se lee `npm install`; con una regla secreta para
`token`, del elemento de lista `1. Token: copy it from the settings page` se lee
`copy it from the settings page`. Desde ese momento ese texto es un secreto que Latet conoce: se
enmascara dondequiera que aparezca, y una petición que aún lo contenga en claro se bloquea, también
en otras sesiones. Para evitarlo, dale a la regla un nombre más preciso (`db_password` en lugar de
`password`), o deja el campo enmascarado en lugar de secreto. Si ya ha pasado, cambia así la regla y
elige *Olvidar* para el valor en la página **Caja fuerte**: Latet deja de enmascararlo y de
bloquearlo.

Algunas maneras de escribir un valor no se leen, con una regla o sin ella: un bloque YAML (`pin: |`,
con su valor en las líneas de abajo), los dos puntos en medio de una línea (`def check(pin: int)`,
`Enter the pin: 580274`), una clave y su `=` en dos líneas, una clave justo después de una `/`
(`/pin:580274`, `/srv/pin=580274`), una etiqueta cuyo valor está en líneas propias, `!=`
(`if pin != "580274"`), una cadena entre tres comillas (`PIN = """580274"""`) y un valor entre
paréntesis (`pin=(580274)`). En una línea de JSON, un valor acaba en un escape que, una vez leído,
lo termina: un salto de línea, un tabulador o unas comillas (`\n`, `\t`, `\"`). Por eso ahí
`pin=C:\temp` se lee como `C:`, mientras que otro escape, como `\/` para una barra, forma parte del
valor. Una línea que solo empieza por un corchete o unas comillas, como una línea de registro
(`[INFO] ...`) o de un CSV, no es una línea de JSON: ahí una barra invertida forma parte del valor.
Una clave que ninguna regla nombra solo se lee como antes: en una serie de pares y en un fragmento
`"key": value`.

Estas claves se buscan en un texto de cualquier longitud, en una sola pasada sea cual sea el número
de reglas: por encima de 2.000.000 de caracteres, donde ya no se leen tablas, JSON ni series de
pares, son lo único que se busca.

## Una vez devuelto un valor

Cuando el modelo escribe un valor ficticio que dio el modo de datos estricto, una regla de campo o un
archivo que cuenta como datos, Latet devuelve el valor real a su sitio antes de que tu agente lea la
respuesta. La salida de una herramienta lista la factura `AFT-8659-3438` de `4500.00`; el modelo lee
`KRW-2291-7406` y `2145.10`, y llama con ellos a una herramienta de pago; la herramienta recibe
`AFT-8659-3438` y `4500.00`.

A partir de ahí el agente tiene los valores reales, y los vuelve a enviar de otras formas: la
respuesta del modelo con una línea que añadió el agente, el resumen de una conversación compactada,
el prompt de un subagente, un archivo de memoria, una herramienta que vuelve a imprimir la factura.
Desde Latet 0.19.0, Latet marca cada valor que devuelve, en la caja fuerte junto al valor, antes de
que cualquier parte de la respuesta que lo contiene llegue al agente, y busca los valores marcados
como último paso del enmascaramiento de cada petición. Una marca que no se puede escribir detiene la
respuesta en ese punto, con el error de Latet, antes de que salga el valor; si las marcas no se
pueden leer, la petición se rechaza, como cuando no se puede leer la caja fuerte. Un valor se marca
una sola vez en la vida de la caja fuerte, y en un servidor para todas las instancias en pocos
segundos. Un secreto nunca se marca: ya se enmascara en todas partes.

Los valores vuelven en cuatro tipos:

- **Códigos y frases:** un código de al menos 5 letras y cifras, 4 de ellas cifras, que contiene una
  letra, un separador o un cero inicial (`AFT-8659-3438`, `INV-1042`, `00123`); una frase de al menos
  3 palabras, o de al menos 16 caracteres con un espacio (`HIV positive, refused the treatment`). Un
  número o un importe, solo o con su moneda, una fecha y una dirección IP no son ni lo uno ni lo
  otro. Códigos y frases así no aparecen por casualidad en otros textos.
- **Importes:** un número de al menos 4 cifras (`4500.00`, `12480`), salvo un número entero de 4
  cifras.
- **Números enteros de 4 cifras:** `4500`, pero también un año, un puerto o un límite. Lo que es lo
  dice el texto, no el valor: `2000.00`, una vez devuelto, no enmascara un simple `2000` en otras
  conversaciones.
- **El resto:** palabras, fechas, códigos cortos, números de menos de 4 cifras.

| Dónde vuelve | Códigos y frases | Importes | Números enteros de 4 cifras | El resto |
| --- | --- | --- | --- | --- |
| El texto del modelo, las cadenas y claves de sus llamadas | enmascarado | enmascarado | enmascarado donde se mostró | enmascarado donde se mostró |
| Un número en las llamadas del modelo | n/a | enmascarado | enmascarado donde se mostró | n/a |
| La salida de una herramienta, texto o JSON | enmascarado | enmascarado donde se mostró (\*) | enmascarado donde se mostró (\*) | en claro |
| Una línea que escribió el modelo, encontrada en tu texto o en el prompt de sistema | enmascarado | enmascarado (\*) | enmascarado (\*) | palabras y fechas enmascaradas |
| Tu texto, el prompt de sistema | enmascarado | en claro | en claro | en claro |
| La descripción de una herramienta | en claro | en claro | en claro | en claro |

- **Enmascarado, o enmascarado donde se mostró.** *Enmascarado* vale para todo valor devuelto, en
  cualquier conversación en la que Latet los busca (consulta *Cuándo no se busca nada* más abajo).
  *Donde se mostró* vale para un valor devuelto que las peticiones de esta conversación mostraron al
  modelo (con el plugin de Claude Code, su sesión). Una conversación cuyo comienzo Latet no leyó
  cuenta como si se le hubiera mostrado cada importe devuelto, en las salidas de sus herramientas: a
  través de la puerta de enlace, una que sigue a un `previous_response_id` que Latet no conoce, o
  que empieza con la salida de una herramienta cuya llamada no está en la petición; en Claude Code,
  una sesión retomada, o una que el daemon no ha leído desde que arrancó. Un número de menos de 4
  cifras nunca se devuelve a su sitio en una llamada, así que ahí nunca vuelve.
- **Una línea que escribió el modelo.** Latet recuerda cada línea de al menos 16 caracteres que
  contenía un valor devuelto, por un hash con clave y los valores que devolvió en ella, nunca por su
  texto. Encontrada de nuevo en otro texto, como el resumen de una compactación, el prompt de un
  subagente o la respuesta del modelo con una línea añadida, dice qué valores buscar en ella,
  palabras y fechas incluidas. Los detectores siguen leyendo todo el texto, así que también se
  enmascara un nombre o una contraseña que Latet aprendió después de que se escribiera esa línea.
- **(\*) Lo que escribiste tú o una herramienta.** Un importe, o un código solo de cifras, que
  escribiste tú o una herramienta se enmascara solo donde su valor ficticio, escrito por el modelo
  como número en una llamada de esa conversación, volvería como el valor
  ([números en una llamada a una herramienta](../restoring-answers/#números-en-una-llamada-a-una-herramienta)).
  Si no, se queda como está escrito: un subagente al que se le dice *Pide 120 piezas de AFT-8659-3438
  para la tienda 00123* pide 120 piezas para la tienda 00123, nunca para la de un valor ficticio.
  Donde las llamadas de una conversación no devuelven ningún número a su sitio, estos también se
  quedan como están escritos: con la API de Gemini cuando una petición pide los argumentos en
  streaming por partes (`streamFunctionCallArguments`), y en Claude Code con un plugin anterior a la
  0.19.0 o después de que su comprobación de las llamadas detuviera una petición.
- **Un importe que escribes tú se queda.** El agente pregunta *La factura AFT-8659-3438 es de
  4500.00: ¿la pago?*, y tú respondes *Sí, paga la mitad de 4500.00*. Calculado sobre el valor
  ficticio, la herramienta pagaría la mitad de `2145.10`, sin que se informe de nada; así que tu
  importe llega al proveedor tal como lo escribiste. Desde ese mensaje, las llamadas y las salidas de
  las herramientas de la conversación también dejan ese importe en claro, para que el modelo lea lo
  que se le pidió pagar, nunca un valor ficticio que no escribió. Lo que vino antes de tu mensaje no
  cambia.
- **Los números de teléfono y de tarjeta devueltos como cifras solas**, como número en JSON o en una
  cadena (`393389140233`), se buscan por sus cifras en todos los proyectos, con o sin modo de datos
  estricto: en los textos y las llamadas del modelo, y en la salida de una herramienta donde las
  llamadas devuelven números a su sitio. Los detectores no encuentran un número de teléfono sin su
  `+`, y un número de tarjeta que una herramienta repite como número JSON detendría todas las
  peticiones siguientes.
- **Cuándo no se busca nada.** Donde todavía no se ha devuelto ningún valor; donde Latet está
  apagado; y, salvo números de teléfono y de tarjeta, en un proyecto sin modo de datos estricto,
  reglas de campo, ni archivos y direcciones web que cuenten como datos, en una conversación a la
  que no se le mostró ninguno de sus valores. Una sesión sin proyecto, como la de un subagente, se
  lee como una que los usa en cuanto tus reglas globales o cualquiera de tus proyectos los usan. Lo
  que Latet escribió por sí mismo, un valor ficticio de la conversación, nunca se lee, ni lo que
  dejas pasar: la lista de valores permitidos, *No sensible: permitir siempre*, un campo con
  `mask: false`.
- **Qué ocupa el lugar del valor.** Un código se enmascara con su valor ficticio, en el formato del
  lugar al que volvió. Un importe se enmascara con su valor ficticio tal como se dio (`2145.10`), en
  cualquier formato en que haya vuelto (`4,500.00`): el modelo lee el mismo importe en otro formato,
  y una llamada escrita con él da a la herramienta `4500.00`. En un número JSON el valor ficticio se
  escribe como número simple. El valor se suma a los de la conversación, para que la respuesta lo
  devuelva a su sitio y el panel lo muestre.
- **Un número propio del modelo.** Un importe se busca por su valor: donde se devolvió `2000.00`, se
  enmascara también el `2000.0`, el `2e3` o el `2000.00` que el modelo escribe por su cuenta, y lo
  mismo un número entero propio del modelo de al menos 5 cifras, como un `timeout` de `10000` donde se
  devolvió `10,000.00`. Una llamada escrita con el valor ficticio da a la herramienta el mismo número.

Lo que una conversación ya envió conserva sus bytes, para que la caché del proveedor se mantenga: los
textos del modelo que Latet restauró vuelven al modelo tal como los escribió, y un texto tuyo o de
una herramienta sale como salió, enviado de nuevo al mismo proveedor, incluso donde contiene un valor
devuelto después. Enviado a otro proveedor, por ejemplo tras un cambio de la URL base, ese texto se
enmascara de nuevo. En un servidor de Latet estos registros, y las líneas que escribió el modelo,
duran una semana desde su último uso, en cada instancia.

### Lo que queda en claro

- Todo lo que el modo de datos estricto enmascaró en una tabla, donde no se usan el modo de datos
  estricto, las reglas de campo ni los archivos que cuentan como datos, salvo que a la conversación
  se le haya mostrado un valor así.
- Un importe que escribes tú, y el mismo importe después de él en esa conversación.
- Un número, o un código solo de cifras, que una llamada no devolvería a su sitio, donde lo escribiste
  tú o una herramienta: de menos de 4 cifras, legible de dos maneras (`4,500`), más allá de
  2<sup>53</sup>, que empieza por 0. Y un importe escrito con un signo distinto del que Latet
  devolvió: un reembolso devuelto como `-4500.05` que una herramienta escribe sin su menos, un importe
  devuelto como `4500.05` que una herramienta lista como cargo (`-4500.05`), y un menos que Latet no
  lee como tal: tras un espacio (`- 4500.05`, `-€ 4500.05`), tras el número (`4500.05-`), una raya
  corta, o paréntesis (`(4500.05)`).
- Un número entero de 4 cifras, fuera de la conversación a la que se le mostró.
- Palabras, fechas, códigos cortos y números que una herramienta repite, o que llegan en un texto
  cuyas líneas Latet no conoce; en el propio texto del modelo tras un reinicio, cuando el agente ya
  no envía la salida que los mostró.
- En una respuesta del modelo que devolvió valores en más de 256 líneas, las líneas a partir de la
  257: Latet recuerda las 256 primeras, y lee una posterior como una línea que no conoce.
- Tras un reinicio, o en un servidor cuando el registro de la conversación ya no está, en la primera
  petición de una conversación que sigue: un importe devuelto cuyo número es también el del valor
  ficticio de otro valor (`4500.00` devuelto, `4500.0` el valor ficticio de otro valor) se toma por
  ese valor ficticio, y queda en claro.
- Una frase con alguna cifra que el modelo escribió agrupada de otra forma y que Latet devolvió con
  sus letras y cifras seguidas (`North warehouse bay 7` como `northwarehousebay7`), donde vuelve
  así; salvo una frase con al menos 6 cifras, 4 de ellas seguidas (`Pier 7 Dock 448219`), que
  también se busca por sus letras y cifras.
- Un importe pegado a una unidad (`4500.00EUR`) o escrito con un exponente, en un texto.
- Un valor que una herramienta cambió: un total, una fecha en otro formato. Un valor que pegaste
  antes de que se devolviera, en la misma conversación con el mismo proveedor.
- Lo que se devolvió antes de Latet 0.19.0, en una conversación que sigue tras la actualización:
  empieza una nueva. Un valor devuelto después de una copia de seguridad que luego restauras: la copia
  no contiene ninguna marca de él.
- En Claude Code con un plugin anterior a la 0.19.0, como en una sesión que quedó abierta durante la
  actualización: un valor que solo el texto de una respuesta te muestra en pantalla no se marca, y
  queda en claro donde vuelve en otro texto, como el tuyo. Vuelve a iniciar Claude Code después de
  la actualización.
- Tras un *Olvidar*, el valor: no se conserva nada de él, su marca incluida, y una conversación
  antigua que sigue puede volver a enviarlo. Empieza una nueva.
- Los valores que devuelve la caja fuerte de una clave de API, a una aplicación o a los agentes a los
  que su token sirve a través de la puerta de enlace: una caja fuerte así no marca nada
  ([la API para aplicaciones](../../applications/#enmascarado-dos-veces-restaurado-dos-veces)).

Un importe de 3 cifras o menos en una llamada se queda como el valor ficticio, y se informa de él.

## Elegir las columnas que dejar en claro

El modo de datos estricto enmascara todos los valores, así que el modelo tampoco puede leer un
estado ni una fecha: `SHIPPED` pasa a ser `QXWRLTE`, y un agente al que se le pregunta qué pedidos se
enviaron tarde no tiene nada en lo que basarse. La mayoría de las tablas tienen columnas que no
dicen nada de una persona, y el panel las propone.

En un intercambio, debajo de la salida de una herramienta que el modo de datos estricto ha
enmascarado, abre *Elegir las columnas que dejar en claro*. Cada columna de la salida viene con una
propuesta y su motivo:

| Propuesta | Para |
| --- | --- |
| **Dejar en claro** | un nombre que indica identificadores o códigos, fechas de eventos (`created_at`, `order_date`), estados (`status`, `state`), sí o no (`active`), recuentos (`qty`) |
| **Mantener enmascarada** | datos personales o un secreto encontrados en sus valores; un nombre que habla de personas (`customer`, `created_by`, `doctor`), de secretos (`api_key`), de salud, creencias o vida privada (`hiv_status`, `marital_status`); texto libre; fechas de nacimiento o de defunción |
| **Tú decides** | importes; fechas, sí o no, o unos pocos valores que se repiten, cuando el nombre no dice qué son; las columnas sobre las que nada da indicaciones |

Una columna solo se propone en claro cuando su nombre dice lo que contiene y nada en sus valores es
un dato personal o un secreto: los comprueban los mismos detectores que todo lo demás. El formato de
los valores por sí solo nunca deja una columna en claro, porque los nombres de usuario se repiten
igual que los estados. Las propuestas son un punto de partida: mira los valores que se muestran
junto a cada columna antes de aplicar.

Las columnas propuestas en claro vienen marcadas. *Dejar 2 columnas en claro* añade una regla para
cada una, como `{name: status, mask: false}`, al principio de tus ajustes para el proyecto
(*Este proyecto*) o de tus reglas globales (*En todas partes*): de tus reglas gana la primera que
coincide, así que una regla tuya más amplia como `note_*` no la vuelve a enmascarar; una regla del
`latet.yaml` del proyecto que enmascara la columna sigue valiendo ahí, elijas lo que elijas. Las
salidas siguientes muestran esas columnas tal cual. No se aplica nada hasta que haces clic.

- **Se calcula cuando abres la lista.** Las columnas se leen de la salida que conserva el
  historial, en tu equipo, y no se guarda nada nuevo. Con `history: metadata` u `off` no hay lista.
- **La opinión del revisor local, si la pides.** Con el [revisor local](../llm-review/) activado,
  *Preguntar al revisor local* le envía los nombres de las columnas y algunos valores de cada una, y
  muestra su opinión junto a las propuestas. Nunca se aplica por sí sola.
- **Las reglas propias de un proyecto se mantienen.** Una columna que tus ajustes para un proyecto
  enmascaran sigue enmascarada ahí, añada lo que añada *En todas partes*: la lista lo indica, y
  *Este proyecto* la cambia. Una columna que el `latet.yaml` del proyecto enmascara sigue
  enmascarada ahí elijas lo que elijas, y la lista dice cuál.
- **Después de un reinicio,** los ajustes de un proyecto se cargan en su siguiente sesión: hasta
  entonces, la elección solo puede ir en tus reglas globales.
- **Codex y OpenCode** envían toda la conversación con cada petición, y Latet la vuelve a enmascarar
  cada vez: a partir de la petición siguiente, las salidas que ya contiene también se envían con
  esas columnas en claro. En Claude Code, una salida se queda como la enmascaró el plugin cuando
  llegó.

Para una sola columna, haz clic en uno de sus valores: el inspector ofrece
*No enmascarar `status` en este proyecto*, y dice cuándo el nombre de una columna parece un
identificador, una fecha, un estado o un recuento.

## La protección contra volcados

```yaml
dump_guard: 50
```

La salida de una herramienta que contenga más valores personales que este número (nombres,
direcciones de correo electrónico, números de teléfono, números de identificación...) se retiene: en
su lugar, el modelo recibe una nota breve que le dice que pida menos filas o recuentos. El panel
marca el intercambio como *Retenido*. Sin definir, o 0: sin límite.

En el perfil `max`, con el [modelo de nombres local](../../getting-started/installation/) instalado,
la salida de una herramienta también se lee en busca de nombres y direcciones: los textos y las
claves de una salida JSON se leen de una vez, y una que el modelo no puede leer en cinco segundos se
retiene del mismo modo, con una nota que le dice al modelo que pida menos filas o campos. Nada de lo
que habría encontrado en ella sale en claro.

## El navegador

Un agente que maneja un navegador lee las páginas como salidas de herramientas: instantáneas de
accesibilidad, HTML, los resultados de scripts, las respuestas de red. El modo de datos estricto se
les aplica como al resto, tablas incluidas.

Sus capturas de pantalla son imágenes: con el [reconocimiento de texto](../images/) instalado, su
texto se lee y se enmascara, y cada valor se cubre con su valor ficticio. Para enviar en un proyecto
solo las imágenes que Latet ha leído y enmascarado, o ninguna:

```yaml
images: mask    # or block: no image or PDF is sent
```

## En un proyecto

Estas claves funcionan en [config.yaml](../../reference/configuration/), en el
[`latet.yaml`](../projects/) de un proyecto y en tus propios ajustes para un proyecto. El archivo
del proyecto solo puede añadir protección:

| Clave | En `latet.yaml` | En tus ajustes para el proyecto |
| --- | --- | --- |
| `data` | solo `strict` | `strict` o `normal` |
| `data_tools` | se ignora | se suma al tuyo |
| `data_files` | se suma | se suma al tuyo |
| `data_hosts` | se suma | se suma al tuyo |
| `fields` | solo reglas que enmascaran, de un tipo enmascarado allí | cualquier regla, incluida `mask: false` |
| `dump_guard` | solo más bajo | cualquier valor; 0 la desactiva |
| `images` | solo menos imágenes: `mask` y después `block` | `allow`, `mask` o `block` |
| `ocr` | solo `auto` | `auto` u `off` |

Un proyecto cuyo perfil es `max`, en su archivo o en tus ajustes para él, tiene el modo de datos
estricto activado salvo que `data` diga otra cosa ahí o en tus reglas globales.
