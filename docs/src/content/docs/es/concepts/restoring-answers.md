---
title: Restaurar las respuestas
description: Qué vuelve de los valores ficticios que un modelo reescribió, de qué informa Latet donde puede quedar un valor ficticio, qué no puede ver, y la regla que retiene una llamada a una herramienta.
---

Un modelo que recibió valores ficticios los escribe en su respuesta, y Latet devuelve los valores
reales a su sitio antes de que tu agente, o tu aplicación, la lea. Un modelo no siempre escribe un
valor ficticio como lo recibió: puede agrupar un IBAN de otra forma, quitar el prefijo internacional de
un número de teléfono, llamar a una persona solo por su nombre de pila o escribir el nombre de una
ciudad en su propio idioma. Un valor ficticio así no es una fuga, porque el valor real nunca llegó al
modelo, pero si se queda en la respuesta da un valor equivocado a quien la lee: un archivo escrito con
un IBAN ficticio, un cliente saludado con un nombre ficticio.

Desde Latet 0.18.0, Latet devuelve un valor ficticio así a su sitio donde es seguro hacerlo, en el
formato que eligió el modelo, e informa de cada punto donde aún puede quedar un valor ficticio. Esta página
dice qué cubre eso en la conversación de un agente, a través de la puerta de enlace o del plugin de
Claude Code, y en una restauración de la [API para aplicaciones](../../applications/#la-respuesta-de-un-modelo),
que tiene sus propias reglas sobre lo que restaura (`shown`, `check`).

## Qué vuelve

- **Un valor ficticio tal como se dio**, también en mayúsculas o minúsculas, o codificado en un enlace,
  como antes.
- **Un número en otro formato.** Un número de teléfono, un IBAN, un número de tarjeta, un número de IVA
  o un documento de identidad nacional escrito con sus letras y cifras en orden, pero con otros
  separadores o en otras mayúsculas (un IBAN en grupos de cuatro, `347-555-1234`, un número de teléfono
  sin prefijo internacional): el valor vuelve en el formato y las mayúsculas del modelo. Donde la
  secuencia podría ser otra cosa (otro valor de la caja fuerte la tiene, o un valor ficticio retirado,
  o dos valores la comparten), donde una letra o una cifra está pegada a ella, o donde un número más
  largo la continúa (`347 555 1234 99`), se queda como está escrita y se informa como `ambiguous`.
- **Una parte del nombre de una persona.** Un nombre de pila o un apellido solo (`Hola Luca,` para el
  valor ficticio `Luca Ferri`), con el genitivo inglés `'s`, como `Ferri, Luca`, o con una inicial
  (`L. Ferri` da la inicial y el apellido reales). Una parte que es una palabra corriente nunca vuelve
  sola: con el valor ficticio `Luca Gentile`, `Gentile cliente` se queda como está escrito, igual que
  `the Green button`. Un valor ficticio de una sola palabra que es una palabra corriente (`Serena`)
  solo vuelve tal como está escrito: en minúsculas o en mayúsculas (`una giornata serena`,
  `SERENA`) se queda como está escrito, y se informa como `name-part` donde esa persona está en
  el alcance. Una parte que comparten los valores ficticios de dos personas se queda como el
  valor ficticio y se informa como `ambiguous`, y cada nombre completo vuelve igualmente. Un nombre de pila
  que el modelo tradujo (`Luke` por `Luca`) no se adivina: se queda como está escrito.
- **Códigos e importes del modo de datos estricto.** Un código que el
  [modo de datos estricto](../production-data/#modo-de-datos-estricto) enmascaró, de al menos 8 letras
  y cifras, vuelve también agrupado de otra forma, como un IBAN. Un importe de al menos 4 cifras escrito
  con otros separadores (`9.974,76` por `9974.76`) vuelve por su valor dentro de los argumentos de una
  llamada a una herramienta, en el formato del modelo, en cualquier turno de una conversación a la
  que se le mostró (antes de Latet 0.19.0, solo cuando la petición a la que responde la respuesta lo
  traía por primera vez); en el texto de la respuesta se queda como está escrito y se informa como
  `number`, igual que un importe redondeado o cortado (`9,975`, `9974`) en cualquier sitio. Un valor
  ficticio escrito como número JSON tiene sus propias reglas ([números en una llamada a una
  herramienta](#números-en-una-llamada-a-una-herramienta)).

Una conversación solo restaura los valores ficticios que se le mostraron: un valor ficticio de otra
conversación, o de una clave de API, se queda como está escrito y no se informa de él. Una restauración de la
API para aplicaciones restaura cada valor ficticio de la caja fuerte de la clave, y una parte de un
nombre sola solo para las personas cuyo valor ficticio contiene su `shown`.

## Qué vuelve, de qué se informa, qué no se detecta

Cada fila es una forma en que un modelo reescribió un valor ficticio; cada columna, un camino:

- **Restauración**: una restauración de la API para aplicaciones que no pide ninguna comprobación (la
  restauración de Latet 0.17);
- **Comprobada**: una restauración con `"check": true` y sin `shown`, o de una clave que comprueba cada
  restauración;
- **`shown`**: una restauración con `shown`, como la envía `latet-client` 0.2.0, y el nodo de n8n de la
  versión 2 cuando su Masked Text está rellenado;
- **Respuesta**: el texto de la respuesta en una conversación, a través de la puerta de enlace o del
  plugin de Claude Code;
- **Llamada**: los argumentos de una llamada a una herramienta, a través de la puerta de enlace;
- **Entrada**: la entrada de una herramienta en Claude Code con el plugin, tal como la envía su hook.

`R`: el valor vuelve, en el formato del modelo. Un motivo: se informa del punto, con ese motivo (dos
cuando se aplican los dos). `R, de otro`: vuelve el valor de otro cliente, como lo da un `shown`
equivocado. `-`: no se detecta, se queda como está escrito sin que se diga nada. `n/a`: no es un caso
de ese camino. `tests/data/coverage-matrix.md`, en el repositorio, es la tabla que escriben las pruebas
al ejecutar cada fila en cada camino; esta se compara con ella.

| Qué escribió el modelo | Restauración | Comprobada | `shown` | Respuesta | Llamada | Entrada |
| --- | --- | --- | --- | --- | --- | --- |
| El valor ficticio entero de una persona, tal como se dio | R | R | R | R | R | R |
| El valor ficticio entero de una persona en mayúsculas | R | R | R | R | R | R |
| El valor ficticio entero de una persona en minúsculas | R | R | R | R | R | R |
| Una dirección de correo, tal como se dio | R | R | R | R | R | R |
| Un IBAN, tal como se dio | R | R | R | R | R | R |
| Un número de teléfono, tal como se dio | R | R | R | R | R | R |
| Un número de tarjeta, tal como se dio | R | R | R | R | R | R |
| Una ciudad, tal como se dio | R | R | R | R | R | R |
| Una empresa, tal como se dio | R | R | R | R | R | R |
| Una dirección de correo en mayúsculas | R | R | R | R | R | R |
| Un IBAN en minúsculas | - | R | R | R | R | R |
| Una ciudad en mayúsculas | R | R | R | R | R | R |
| Una ciudad en minúsculas | R | R | R | R | R | R |
| Una empresa en mayúsculas | R | R | R | R | R | R |
| Una empresa en minúsculas | R | R | R | R | R | R |
| Un IBAN sin espacios | - | R | R | R | R | R |
| Un IBAN en grupos de tres | - | R | R | R | R | R |
| Un IBAN en minúsculas, con los grupos unidos por guiones | - | R | R | R | R | R |
| Un IBAN pegado a `IBAN:` | - | R | R | R | R | R |
| Un número de tarjeta sin espacios | - | R | R | R | R | R |
| Un número de tarjeta en grupos unidos por guiones | - | R | R | R | R | R |
| Un número de teléfono sin espacios | - | `ambiguous` | R | R | R | R |
| Un número de teléfono sin `+39` | - | `ambiguous` | R | R | R | R |
| Un número de teléfono escrito `338-914-0233` | - | `ambiguous` | R | R | R | R |
| Un número de teléfono escrito `(338) 914 0233` | - | `ambiguous` | R | R | R | R |
| Un número de teléfono en un enlace `tel:` | - | `ambiguous` | R | R | R | R |
| Un número de teléfono en un enlace `wa.me` | - | `ambiguous` | R | R | R | R |
| Un número de teléfono en JSON, como número | - | `ambiguous` | R | R | R | R |
| Un número de teléfono en JSON, como cadena | - | `ambiguous` | R | R | R | R |
| Un número de teléfono escrito `0039...` | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un número de teléfono con un `0` delante | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un número de teléfono codificado para una URL (`%2B39...`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un IBAN pegado a una palabra (`IBANIT60...`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un número de teléfono partido en dos líneas | - | - | `ambiguous` | `ambiguous` | `digits` | `ambiguous` |
| Un número de teléfono partido por el formato (`**338** 9140233`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un número de teléfono partido por HTML (`<b>338</b>9140233`) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un número de teléfono partido por una coma | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Un número de teléfono partido por tres separadores (` - `) | - | - | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Las últimas 4 cifras de un IBAN (`terminada en 3456`) | - | - | `digits` | `digits` | `digits` | `digits` |
| Las últimas 4 cifras de un número de tarjeta | - | - | `digits` | `digits` | `digits` | `digits` |
| Un IBAN enmascarado (`IT60 **** 3456`) | - | - | `digits` | `digits` | `digits` | `digits` |
| Un IBAN sin su código de país | - | - | `digits` | `digits` | `digits` | `digits` |
| Las últimas 3 cifras de un número de tarjeta | - | - | - | - | - | - |
| Las primeras 6 cifras de un número de tarjeta | - | - | - | - | - | - |
| Un número de teléfono escrito en letras | - | - | - | - | - | - |
| Un número de teléfono en cifras de ancho completo | - | - | - | - | - | - |
| Un nombre de pila solo | - | `name-part` | R | R | R | R |
| Un apellido solo | - | `name-part` | R | R | R | R |
| Un nombre de pila con `'s` | - | `name-part` | R | R | R | R |
| `Apellido, Nombre` | - | `name-part` | R | R | R | R |
| Un apellido en minúsculas | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Un nombre de pila solo que comparten los valores ficticios de dos personas | - | `name-part` | `ambiguous` | `ambiguous` | `ambiguous` | `ambiguous` |
| Una inicial y el apellido (`F. Rizzo`) | - | `name-part` | R | R | R | R |
| El nombre de pila traducido (`Fabian Rizzo`) | - | `name-part` | R | R | R | R |
| Un apodo o un diminutivo (`Fabietto`) | - | - | - | - | - | - |
| Un nombre transliterado (`Фабио Риццо`) | - | - | - | - | - | - |
| Un nombre sin sus acentos (`Nicolo Zanardi` por `Nicolò Zanardi`) | - | `name-part` | R + `accents` | R + `accents` | R + `accents` | R + `accents` |
| Una parte que es una palabra corriente (`Gentile cliente`, siendo `Luca Gentile` el valor ficticio) | R | R | R + `name-part` | R + `name-part` | R + `name-part` | R + `name-part` |
| Un valor ficticio inventado por analogía (`fabio.rizzo@example.com`) | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Una empresa sin su forma jurídica | - | - | - | - | - | - |
| Una empresa con `S.r.l.` en lugar de `Srl` | - | - | - | - | - | - |
| Una ciudad por su nombre en otro idioma, en la tabla (`Lucques`) | - | - | `translated` | `translated` | `translated` | `translated` |
| Una ciudad por su nombre en otro idioma, fuera de la tabla (`Florence` por `Firenze`) | - | - | - | - | - | - |
| Una dirección de correo con las iniciales en mayúscula | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Una dirección de correo escrita con palabras | R | R | R + `name-part` | R + `name-part` | R + `name-part` | R + `name-part` |
| La parte local de una dirección de correo sola | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| Un nombre sacado de una dirección ficticia (`Hola Nicola,`) | - | - | `name-part` | `name-part` | `name-part` | `name-part` |
| El dominio de una dirección de correo solo | R | R | R | R | R | R |
| El valor ficticio de otro cliente, tal como se dio | R | R | R + `shown_mismatch` | - | - | - |
| El IBAN de otro cliente, agrupado de otra forma | - | R | R + `shown_mismatch` | - | - | - |
| Un `shown` equivocado (el de otro cliente) y `Hola Fabio,` | - | `name-part` | R, de otro | n/a | n/a | n/a |
| Un importe con otros separadores (`9,974.76`) | - | - | R | `number` | R | R |
| Un importe escrito `9.974,76` | - | - | R | `number` | R | R |
| Un importe redondeado (`9,975`) | - | - | `number` | `number` | `number` | `number` |
| Un importe cortado (`9974`) | - | - | `number` | `number` | `number` | `number` |
| Un código agrupado de otra forma (`AFT86593438`) | - | - | R | R | R | R |
| Un importe de 3 cifras (`99.7`) | - | - | - | - | - | - |
| Un IBAN agrupado de otra forma en un texto más allá de lo que consulta una llamada (una tabla larga de números) | - | `ambiguous` + `not-checked` | `ambiguous` + `not-checked` | R | R | R |
| Un IBAN agrupado de otra forma donde no se pudo consultar la caja fuerte de la conversación | n/a | n/a | n/a | `ambiguous` + `not-checked` | `ambiguous` + `not-checked` | `ambiguous` + `not-checked` |

Algunas filas piden una palabra más:

- **Sin `shown` ni conversación** (la columna *Comprobada*), un valor ficticio solo vuelve desde otro
  formato donde no puede ser el de otro valor: la mayoría de los IBAN y números de tarjeta, nunca un
  número de teléfono, y una parte de un nombre nunca vuelve sola.
- **El nombre de pila traducido**: vuelve el apellido, y el nombre traducido se queda como lo escribió
  el modelo, sin que se diga nada. **Un nombre sin sus acentos**: vuelve el apellido, y el nombre de
  pila se informa como `accents`.
- **Una palabra corriente**: el valor ficticio entero `Luca Gentile` vuelve, y `Gentile` solo se queda
  como está escrito (informado como `name-part` donde esa persona está en el alcance).
- **Una dirección de correo escrita con palabras** (`luca punto ferri arroba ...`): su dominio vuelve, y
  se informa de las palabras de su parte local.
- **Otro cliente** en una conversación: un valor ficticio que nunca se le mostró se queda como está
  escrito.
- **Un número de teléfono en JSON, como número**, en una llamada o en la entrada de una herramienta:
  en su lugar vuelven las cifras del número real, como número, con el prefijo del país donde el modelo
  lo escribió en el valor ficticio.
- **`translated`** conoce los nombres en otros idiomas de las tres ciudades de las que Latet saca los
  valores ficticios de ciudades y que otros idiomas llaman de otra forma: Cremona, Lucca y Pavia
  (`Crémone`, `Lucques`, `Pavie`, `Pavía`). Las demás ciudades que saca se escriben igual en los cinco
  idiomas, y una ciudad escrita en otro idioma fuera de esa tabla no se detecta.

Lo que ninguna fila puede mostrar: una paráfrasis (`tu cuenta de siempre` por un IBAN) y un número que
el modelo calculó a partir de valores ficticios (un total de importes ficticios, una fecha movida unos
días) no se detectan.

## De qué se informa

Cada punto tiene un solo motivo:

| Motivo | Qué es |
| --- | --- |
| `ambiguous` | Un valor ficticio en otro formato que no se restaura, porque puede ser el de otro valor o no ser un valor ficticio, o una parte de un nombre que comparten dos personas. |
| `name-part` | Una palabra de al menos 3 letras que es parte del valor ficticio de una persona, sin restaurar (escrita en minúsculas, o sacada de una dirección ficticia). |
| `digits` | Las últimas cifras de un valor ficticio, sin el resto (`tarjeta terminada en 4821`). |
| `number` | Un importe del modo de datos estricto, escrito redondeado o cortado, o en el texto de la respuesta con otros separadores. |
| `accents` | Una palabra de un valor ficticio escrita con otros acentos o sin ellos (`Nicolo` por `Nicolò`). |
| `translated` | Una ciudad de un valor ficticio escrita con su nombre en otro idioma (`Lucques` por `Lucca`). |
| `not-checked` | Una parte de la respuesta que Latet no pudo comprobar: puede quedar en ella un valor ficticio. |

Una conversación se comprueba con reglas pensadas para los agentes, que escriben registros, puertos,
tamaños e identificadores:

- **`digits`** necesita al menos las últimas 6 cifras de un valor ficticio. De cuatro o cinco solo se
  informa para un número de tarjeta, un IBAN o un número de teléfono que la petición a la que responde
  la respuesta traía por primera vez, y solo tras una máscara (`**** 4821`, `xx4821`) o palabras que
  anuncian las últimas cifras justo antes (`terminada en`, `últimos 4` y similares, en español, inglés,
  italiano, alemán y francés). De una secuencia suelta de cuatro o cinco cifras de otro tipo no se informa.
- **`name-part`** lee las personas que se mostraron a la conversación, nunca a nadie más, e informa de una
  parte que es una palabra corriente solo donde esa persona estaba en la petición a la que responde la
  respuesta.
- **`not-checked`** cubre una respuesta, o el resto de una, que Latet no pudo leer mientras la
  petición llevaba un valor ficticio: un tipo de contenido que no es ni un flujo de eventos ni JSON,
  un JSON que no se analiza, un evento o una trama de WebSocket que no se analiza, un flujo que
  termina en medio de un evento. Cubre también una conversación cuya caja fuerte no se pudo
  consultar: un almacén del servidor que no respondió cuando se juzgaban los valores ficticios de la
  conversación, o una dirección cuyo dominio no pudo buscar. Con `hold` cubre un elemento de una
  respuesta de Responses en streaming que no da ni un ID ni su lugar en la respuesta
  (`output_index`), porque Latet no puede distinguirlo de otro. Un texto que Latet deja pasar sin
  leerlo nunca se da por limpio.

## Números en una llamada a una herramienta

Desde Latet 0.19.0, un valor ficticio que el modelo escribió como número JSON en los argumentos de
una llamada a una herramienta (a través de la puerta de enlace) o en la entrada de una herramienta
(Claude Code con el plugin) vuelve como el valor real, escrito como número en su sitio, con el resto
de la llamada tal como la escribió el modelo. La salida de una herramienta dio el importe `4500.00`,
el modelo leyó `2145.1`, y llama a `{"amount": 2145.1}`: la herramienta recibe `4500.0`. Latet 0.18
dejaba ahí el valor ficticio, y se informaba de él, porque el valor real habría vuelto en claro al
proveedor con la petición siguiente. Ahora Latet marca el valor como devuelto antes de que la
llamada llegue al agente, y lo busca en las peticiones siguientes ([una vez devuelto un
valor](../production-data/#una-vez-devuelto-un-valor)).

Un número vuelve cuando se cumple todo esto; si no, se queda como el valor ficticio y se informa de
él, y con `leftovers: hold` su llamada se
[retiene](#retener-una-llamada-a-una-herramienta):

- es un número JSON de la llamada, entero, no una parte de una cadena;
- está escrito de forma simple, sin exponente, y con el signo del valor ficticio; el valor se
  escribe entonces con el suyo (el `-7713.20` de un reembolso da `-4500.05`);
- tiene al menos 4 cifras, y también el valor, sin contar los ceros que cierran los decimales;
- ambos conservan su valor en un programa que lee los números JSON como double (JavaScript, Go,
  Rust): un número entero de hasta 2<sup>53</sup>, o como mucho 15 cifras contadas desde la primera
  que no es 0;
- el valor no necesita más decimales de los que escribió el modelo: `2145.10` da `4500.00`, y un
  valor ficticio cuyo valor necesita dos decimales, escrito con uno, se queda;
- el número no es el número de otro valor ficticio de la conversación;
- es el valor ficticio de un valor que se mostró a la conversación: un valor ficticio exacto, las
  cifras de un número de teléfono o de tarjeta, o un importe del modo de datos estricto por su valor.

| El modelo escribió | Su valor ficticio | La herramienta recibe | Por qué |
| --- | --- | --- | --- |
| `2145.1`, `2145.10` | `2145.1`, para `4500.00` | `4500.0`, `4500.00` | los decimales del modelo |
| `2145` | `2145.1` | `2145`, se informa como `number` | cortado |
| `2.1451e3`, `-2145.1` | `2145.1` | lo mismo, se informa como `ambiguous` | un exponente, en un flujo; un signo |
| `214.5` para `850.0`; `944` para `120` | lo mismo | lo mismo, se informa como `ambiguous` | menos de 4 cifras |
| `393136976854`, `3136976854` | `+39 313 697 6854` | `393389140233`, `3389140233` | las cifras de un número de teléfono |
| `698765432` | `06 9876 5432` | lo mismo, se informa como `ambiguous` | perdió su 0 inicial |
| `4916338506012748` | `4916 3385 0601 2748` | las cifras del número de tarjeta | las cifras de un número de tarjeta |
| `6011555544443333114` | `6011 5555 4444 3333 114` | lo mismo, se informa como `ambiguous` | más allá de 2<sup>53</sup> |

Una llamada que llega como objeto, como en una respuesta entera de la Messages API de Anthropic o en
cualquier respuesta de la API de Gemini, y la entrada de una herramienta en Claude Code, se leen con
un lector de JSON antes de que Latet vea sus números: ahí `2.1451e3` llega a Latet como `2145.1` y
vuelve, y el `2145.10` del modelo vuelve como `4500.0`, el mismo importe con los decimales que
conservó el lector. Una salida JSON de una herramienta que da una clave dos veces se vuelve a escribir
([qué está protegido y qué no](../protection-scope/#no-protegido)), con sus números como los escribe
Python: donde el valor necesita más decimales de los que hay escritos ahí (`2145.1` para el valor
ficticio `2145.10` de `4500.05`), una llamada que copia el número deja a la herramienta el valor
ficticio, y se informa de él.

Donde los números no se devuelven a su sitio, un valor ficticio escrito como número JSON se queda
como el valor ficticio, y se informa de él, como en Latet 0.18: con la API de Gemini cuando una
petición pide los argumentos en streaming por partes (`streamFunctionCallArguments`), cuyas partes
pasan tal como llegaron; con una clave de la API para aplicaciones cuyo token sirve a agentes a
través de la puerta de enlace, ya que la caja fuerte de una clave de API no marca nada; y en Claude
Code con un plugin anterior a la 0.19.0 (una sesión que quedó abierta durante una actualización
conserva el plugin con el que arrancó: reiníciala), o con un daemon anterior a la 0.19.0. Cada número
se lee además como el resto de la respuesta, así que un recuento cuyas cifras son el final de un valor
ficticio puede informarse como `digits`.

Un número de teléfono o de tarjeta que la salida de una herramienta escribe como número entero con
punto decimal (`3389140233.0`) o con un menos se enmascara con las cifras de su valor ficticio
escritas de la misma forma; una llamada que lo copia deja a la herramienta el valor ficticio, y se
informa como `ambiguous`.

Un importe cuyo valor es un número entero de 4 cifras vuelve a la herramienta con los decimales que
escribió el modelo: `4500.0` para `4500.00` donde el modelo escribió `2145.1`. Desde Latet 0.19.4,
un valor ficticio nuevo de un número con decimales nunca tiene solo ceros después del punto, así que
el modelo no puede escribirlo como un número entero; un valor ficticio dado antes los conserva
(`7613.00`), y donde el modelo lo escribe `7613` la herramienta recibe `4500`. Un agente que vuelve
a enviar la llamada al modelo con `4500`, tal como la recibió o porque `JSON.stringify` de
JavaScript escribe `4500.0` como `4500`, envía un número entero de 4 cifras, que solo se enmascara
en la conversación a la que se le mostró: en una conversación nueva, o cuando el agente ya no envía
la salida de la herramienta, como tras una compactación, sale en claro ([lo que queda en
claro](../production-data/#lo-que-queda-en-claro)). Esto no afecta a Claude Code, que vuelve a
enviar la llamada tal como la escribió el modelo, ni a un importe de al menos 5 cifras.

**En Claude Code.** El hook del plugin escribe en la entrada de la herramienta cada número que el
daemon devuelve a su sitio, y deniega la llamada donde no se vuelve a leer como el mismo número.
Claude Code conserva en la conversación la llamada tal como la escribió el modelo, y devuelve esa al
modelo, nunca el número que recibió la herramienta: se comprobó con Claude Code 2.1.350 en la
conversación en vivo, con `--resume` y `--continue`, en la petición de una compactación, en un
subagente y en la transcripción de la sesión, y la comprobación diaria de Latet ejecuta de la misma
forma la versión más reciente de Claude Code. El hook lo comprueba también en cada turno: cuando una
copia de una llamada en la que escribió un número contiene un número distinto del del modelo, detiene
la petición. La llamada se queda en la conversación, así que el mensaje dice que empieces una nueva
con `/clear`, y el hook no devuelve ningún número más a su sitio durante el resto de esa sesión de
Claude Code. Tampoco devuelve ninguno en una llamada sin ID, ni después de 2000 llamadas con números
devueltos en un mismo proceso de Claude Code. Lo que el hook no ve: la petición que envía una
compactación y, en una sesión retomada en un proceso nuevo, las llamadas del antiguo. La comprobación
diaria ejecuta la línea de comandos de Claude Code, no sus extensiones para IDE, Claude Desktop ni una
sesión con la cuenta de Claude, y la comprobación final del daemon lee un importe del modo de datos
estricto como algo que no es un secreto: no detendría uno que Claude Code hubiera devuelto en claro.

## En el panel

Un intercambio con un punto recibe en **En directo** la marca *Puede quedar un valor ficticio*, por la
que **En directo** puede filtrar. Su página dice, encima de la respuesta, en cuántos puntos puede quedar
un valor ficticio y por qué motivos, y marca cada punto en la respuesta tal como la escribió el modelo
y tal como la recibió tu agente ([detalle de la petición](../../dashboard/#detalle-de-la-petición)). Un
punto cuya posición no se guardó (los argumentos de una llamada enviados por partes, algunos tipos de
llamada) se cuenta sin marca. La entrada de una herramienta que el plugin de Claude Code restauró con
un punto es una entrada aparte, una *entrada de herramienta*. Con Latet Enterprise, el SIEM recibe los
puntos de cada intercambio contados por motivo (`leftovers`) y un evento `leftover` para una entrada
así, un evento `stopped` cuando se retuvo ([SIEM](../../enterprise/siem/#campos-de-eventos)).

## Retener una llamada a una herramienta

La regla `leftovers` decide qué pasa con una respuesta con un punto:

- **`report`**, el valor predeterminado: la respuesta sigue, y el intercambio muestra cada punto.
- **`hold`**: una llamada a una herramienta con un punto, o cuya comprobación no pudo hacerse, se
  detiene antes de ejecutarse, igual que una respuesta, o el resto de una, que Latet no pudo leer
  mientras la petición llevaba un valor ficticio. El texto que Latet pudo leer y que no es una llamada a
  una herramienta sigue siempre: de un punto en la prosa se informa, nunca se retiene.

Se ajusta en la página **Reglas** del panel (*Protección*, *Llamadas a herramientas en las que puede
quedar un valor ficticio*) o en `config.yaml` (`leftovers: hold`). También un [proyecto](../projects/)
puede ajustarla: el `latet.yaml` de un repositorio solo puede retener, y tus ajustes para un proyecto
pueden informar donde la regla global retiene, una relajación que espera tu aprobación. Con Latet
Enterprise, una directriz de la empresa con `leftovers: hold` retiene para todos, en cada proyecto
([reglas bloqueadas](../../enterprise/locked-rules/)). Un archivo de reglas la lleva consigo
([exportar e importar](../export-import/)): importar uno añade `hold`, y deja aparte un `report` que
relajaría la tuya. En un servidor de Latet es una de las reglas de cada persona, y de cada clave de API.

Qué muestra cada agente cuando se retiene una llamada:

- **Claude Code con el plugin**: el hook deniega la llamada a la herramienta, y Claude Code la muestra
  como error de la herramienta, con las palabras de Latet: *Latet held this call to the tool Bash: a
  fake may be left in its input (digits). It was not run (the rule leftovers: hold); the call is in
  Latet's dashboard.* El modelo las lee como resultado de la herramienta y sigue; si vuelve a escribir
  la llamada con el mismo punto, también se deniega. Las demás llamadas de la misma respuesta se juzgan
  una por una, y una limpia se ejecuta.
- **Codex**, por HTTP y por su WebSocket: la respuesta termina con `response.failed` y el código
  `invalid_prompt`, con las palabras de Latet. Codex muestra el turno como fallido con ellas y no vuelve
  a intentarlo. Por el WebSocket, Latet cierra después la conexión, y Codex abre una nueva para su
  siguiente turno.
- **Un agente que habla la API Messages de Anthropic** a través de la puerta de enlace: el flujo
  termina con un error `invalid_request_error` con las palabras de Latet, y una respuesta entera se
  rechaza con 400 y las mismas palabras. Cuando la llamada retenida abre la respuesta, un cliente puede
  volver a pedirla sin streaming (Claude Code lo hace) y recibe ese 400.
- **La API de Gemini**: un 400 `INVALID_ARGUMENT` con las palabras. Los trozos de un argumento enviado
  en streaming (`partialArgs`) salen vacíos hasta que el argumento entero está comprobado.
- **Chat Completions**: el flujo termina con la parada habitual de Latet, un error con las palabras.
- **Una respuesta que no es en streaming**, en cualquier protocolo: 400 con las palabras.

Una llamada retenida se juzga cuando termina, así que las llamadas de la misma respuesta que terminaron
antes ya llegaron al agente, y un agente puede haberlas ejecutado (Codex ejecuta una llamada en cuanto
termina). Las palabras están en inglés, como todos los rechazos de Latet. El intercambio se marca como
bloqueado, con la marca *Puede quedar un valor ficticio*; con Latet Enterprise, los Informes lo cuentan
entre las paradas, como `leftover`.
