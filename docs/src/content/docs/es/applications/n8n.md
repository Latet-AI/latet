---
title: Enmascarar los textos de un flujo de n8n
description: Los nodos de Latet para n8n analizan, enmascaran, restauran y olvidan los textos de los elementos de un flujo, a través de la API para aplicaciones.
sidebar:
  label: n8n
---

Los nodos de Latet para n8n ([`@latet-ai/n8n-nodes-latet`](https://www.npmjs.com/package/@latet-ai/n8n-nodes-latet),
con licencia MIT) llaman a la [API para aplicaciones](../) de un servidor de Latet desde un flujo.
Analizan, enmascaran, restauran y olvidan los textos de los elementos del flujo: un flujo enmascara lo
que envía a un modelo o a un servicio, y restaura lo que vuelve. Necesitan un servidor de Latet, 0.10.0
o posterior (0.18.0 o posterior para Unmask en la versión 2 del nodo,
[más abajo](#valores-ficticios-que-el-modelo-reescribió)), y el token de una clave de API; el token del
equipo de una persona se rechaza.

**Un nodo de la versión 1 con Latet 0.18.0.** Un nodo de Latet añadido a un flujo antes de la versión
1.1.0 del paquete es de la versión 1 del nodo, y funciona como antes: su Unmask devuelve a su sitio los
valores ficticios que el modelo escribió tal como los recibió, y un valor ficticio que el modelo
reescribió (un IBAN agrupado de otra forma, un nombre de pila solo) se queda en el texto sin que nada lo
diga. Añade el nodo de nuevo para tener la versión 2, o pide al administrador del servidor de Latet que
haga comprobar cada restauración de la clave del flujo (`latet server keys check-every-unmask`,
[cada restauración de una clave, comprobada](../#cada-restauración-de-una-clave-comprobada)): la
versión 1 recibe entonces también la mayoría de los IBAN y números de tarjeta devueltos a su sitio
desde otro formato, como una restauración sin texto enmascarado, mientras que un número de teléfono
en otro formato o un nombre de pila solo se queda como el valor ficticio; y sigue sin leer nada de
dónde puede quedar un valor ficticio.

## Instalar los nodos

En n8n: **Settings > Community Nodes > Install**, y luego escribe `@latet-ai/n8n-nodes-latet`. La
[guía de instalación](https://docs.n8n.io/integrations/community-nodes/installation/) de n8n tiene los
detalles.

## Un token para el flujo

El administrador del servidor de Latet crea un token con los permisos que usa el flujo, y ninguno más
([claves de API y tokens](../#claves-de-api-y-tokens)):

```sh
latet server --server https://latet.acme.lan keys add-token "Support desk" n8n --mask --unmask --out n8n.token
```

| Operación | Permiso |
| --- | --- |
| Scan | `scan`, o `mask` |
| Mask | `mask` |
| Unmask | `unmask` |
| Forget | `forget`, que ningún otro permiso incluye |

En n8n, las credenciales **Latet API** guardan la dirección del servidor (`https://latet.acme.lan`) y
el token, es decir, el contenido de `n8n.token`. Usa una dirección `https://`: por `http://`, el token
y los textos viajan en claro. n8n prueba las credenciales con el análisis de una palabra, que no guarda
nada y necesita `scan` o `mask`: un token que solo puede restaurar u olvidar no pasa la prueba, y aun
así funciona en el nodo.

## Qué hace cada operación

Cada operación lee el texto de cada elemento de un campo (**Text Field**, `text` por defecto) y envía
los elementos en llamadas de 1000 textos como mucho.

- **Scan** dice dónde están los valores en cada texto, por tipo, y no guarda nada.
- **Mask** devuelve cada texto con valores ficticios en lugar de sus valores, el mismo valor ficticio
  para el mismo valor en cada llamada de la clave. **Kind** dice qué son los textos: **Prose** para el
  texto que escriben las personas, **Data** para registros, fichas y la salida de un programa
  ([prosa y datos](../#prosa-y-datos)).
- **Unmask** vuelve a poner los valores reales en lugar de los valores ficticios de la clave, y en la
  versión 2 del nodo dice dónde puede haber quedado un valor ficticio
  ([más abajo](#valores-ficticios-que-el-modelo-reescribió)). El servidor escribe cada restauración en
  su registro de administración.
- **Forget** quita valores de la caja fuerte de la clave, uno por elemento (**Value Field**, `value`
  por defecto), escritos como se enmascararon ([olvidar valores](../forget/)).

Un texto al que el servidor no responde, porque su revisor local lo detuvo o su protección contra
volcados lo retuvo, sale con `blocked` y sin texto, para que el texto en claro no vaya más allá.

## Un modelo que nunca ve los valores

Un flujo que responde a los mensajes de soporte con un modelo:

1. Un disparador recibe el mensaje.
2. **Latet: Mask**, kind **Prose**, enmascara el mensaje.
3. El nodo del modelo (OpenAI, Anthropic, Gemini, un AI Agent) recibe el mensaje enmascarado en su
   prompt.
4. **Latet: Unmask**, con **Text Field** en el campo que guarda la respuesta del modelo y **Masked
   Text** en el texto enmascarado que recibió el modelo, vuelve a poner los valores reales.
5. El flujo envía las respuestas de la salida **Restored**; las de **Needs Review** pasan antes por una
   persona.

El modelo solo ve valores ficticios, los mismos en los mensajes de un mismo cliente, y el cliente lee
los valores reales. Donde el modelo lleva una conversación (un AI Agent con memoria), su memoria
debería guardar el mensaje enmascarado y la respuesta tal como la escribió el modelo, nunca la salida
de Unmask: la API para aplicaciones no marca los valores que devuelve, así que una respuesta
restaurada y enmascarada de nuevo puede dejar salir en claro un valor del modo de datos estricto
([enmascarado dos veces, restaurado dos veces](../#enmascarado-dos-veces-restaurado-dos-veces)). No le
des a un agente de IA la operación Unmask como herramienta: le entregaría al
modelo justo los valores que el enmascaramiento le oculta, y un agente solo lee la primera salida de un
nodo, así que los elementos de Needs Review nunca le llegarían.

## Valores ficticios que el modelo reescribió

Un modelo no siempre escribe un valor ficticio tal como lo recibió: puede agrupar un IBAN de otra
forma, quitar el prefijo internacional de un número de teléfono, o llamar a una persona solo por su
nombre de pila. Latet 0.18.0 y posteriores devuelven a su sitio un valor ficticio así donde es seguro, y
dicen dónde aún puede haber quedado un valor ficticio, cuando la restauración pide esa comprobación
([la respuesta de un modelo](../#la-respuesta-de-un-modelo)). Unmask en la versión 2 del nodo la pide
siempre, y lee la respuesta.

Un nodo de Latet añadido a un flujo con la versión 1.1.0 del paquete o posterior es de la versión 2 del
nodo. Un nodo añadido antes conserva la versión 1, que funciona como antes, salvo la corrección de
Continue On Fail en cada operación (un elemento que falló sigue solo con `error`, más abajo, donde
n8n pasaba adelante el elemento que el nodo había recibido): una salida, sin Masked Text, sin leer
nada de lo que puede haber quedado. Scan, Mask y Forget son iguales en las dos versiones, con una
salida.

- **Masked Text**, debajo de Text Field: el texto enmascarado que recibió el modelo para el elemento,
  como una expresión que lo lee del nodo que lo enmascaró, por ejemplo
  `{{ $('Latet Mask').item.json.text }}`. Con él, Latet también devuelve a su sitio los valores
  ficticios de ese texto que el modelo reescribió (un nombre de pila solo, un número de teléfono sin
  prefijo internacional), comprueba los demás (las últimas cifras de una tarjeta, un nombre con otros
  acentos, una ciudad con su nombre en otro idioma), y no enumera las palabras que ese texto contiene
  en claro, como el nombre del agente en sus instrucciones. Si se deja vacío, no se envía nada para él,
  y más elementos van a Needs Review. Si se rellena pero no da ningún texto para un elemento, se envía
  como texto vacío, para que una expresión equivocada se vea como `shownMismatch` dondequiera que la
  respuesta contenga un valor ficticio entero, en lugar de saltarse esas comprobaciones.
- **Tómalo del mismo elemento**, con la expresión del elemento emparejado de arriba (`.item`): el texto
  enmascarado de otro elemento solo se marca donde la respuesta contiene un valor ficticio entero, y una
  respuesta que llama al cliente solo por su nombre de pila podría recibir el nombre real de otro
  cliente. Por eso el nodo se detiene ante un Masked Text que lee los elementos de otro nodo por su
  posición, con `.first()`, `.last()`, cualquier `.all(` (`$('Latet Mask').all()[$itemIndex]` es el
  elemento del nodo Mask en el índice de este nodo, que un Filter o un elemento fallido entre los dos
  desplaza), `.itemMatching(` de otro índice o `$node["Latet Mask"].json`; la entrada de este nodo por su
  posición (`$input.first()`, `.last()`, `.all()` distinto de `$input.all()[$itemIndex]`, `.itemMatching(`
  de otro índice); o `$items(`, con un error que dice que se lea con `.item` o
  `.itemMatching($itemIndex)`, o que se active One Masked Text for All Items, sin citar ni la expresión
  ni un texto. Y cuando elementos de una misma ejecución con textos distintos tienen exactamente el
  mismo Masked Text, todos van a Needs Review con `sharedMaskedText` activado, cada texto enviado sin
  texto enmascarado, de modo que ninguna parte de un nombre vuelve sola en él y un nombre de pila
  solo se queda como valor ficticio, enumerado `name-part`.
- **One Masked Text for All Items**, en las opciones, desactivada por defecto: actívala cuando cada
  elemento recibió el mismo texto enmascarado, un prompt compartido o una respuesta dividida en
  elementos. El nodo acepta entonces un Masked Text que lee otro elemento, y deja seguir como los demás
  a los elementos que comparten uno.
- **A Name Used Alone**, en las opciones: Latet devuelve a su sitio una parte del nombre de una persona
  sola (`Hola Luca,` para el valor ficticio `Luca Ferri`) solo para las personas que nombra el Masked
  Text del elemento, y `restoredParts` cuenta cada uno de esos puntos. **Restore**, el predeterminado,
  deja seguir el elemento; **Send to Needs Review** lo convierte en un elemento donde puede quedar un
  valor ficticio.
- **Dos salidas, Restored y Needs Review.** Un elemento va a Needs Review cuando en su texto restaurado
  puede haber quedado un valor ficticio (`unrestored` no está vacío, `not-checked` incluido), cuando su
  texto contiene un valor ficticio entero que su Masked Text no contiene (`shownMismatch`), cuando su
  Masked Text es también el de otro texto (`sharedMaskedText`), o, con A Name Used Alone en revisión,
  cuando una parte de un nombre volvió sola. Ningún elemento va a Restored sin que el servidor haya
  comprobado su texto.
- **If a Fake May Be Left**, en las opciones: **Send to Needs Review**, el predeterminado; **Mark the
  Item**, una salida, con cada elemento siguiendo con los campos de abajo; o **Stop the Workflow**, un
  error que nombra el índice del elemento y cuenta por motivo lo que puede haber quedado, sin citar
  nunca un texto.
- **Campos**, junto a `restored`: `restoredParts`, cuántas veces una parte del nombre de una persona
  volvió sola, contando cada punto (`null` de un servidor que no las cuenta); `unrestored`, los puntos
  del texto restaurado donde puede haber quedado un valor ficticio, cada uno
  `{type, class, start, end, reason}` con uno de los siete motivos de
  [la respuesta de un modelo](../#la-respuesta-de-un-modelo), vacío cuando se comprobó todo el texto y
  no se encontró nada; `shownMismatch`, `true` cuando el texto contiene un valor ficticio entero que su
  Masked Text no contiene (el texto enmascarado de otro elemento, el texto en claro, un texto vacío), y
  si no `false`; y `sharedMaskedText`, `true` cuando otro elemento de la ejecución con otro texto tiene
  el mismo Masked Text, y si no `false`.

**Un elemento que falló.** Con Continue On Fail, un elemento que falló sigue solo con `error`, sin texto
y sin `unrestored`: uno cuyo Masked Text, campo de texto u opciones n8n no pudo leer (una expresión
cuyo nodo no se ejecutó, o cuyo elemento n8n no sabe emparejar con este), uno cuya llamada rechazó el
servidor, uno que Stop the Workflow detuvo (los demás siguen), o cada elemento cuando no se pudieron
leer las credenciales o las opciones, o cuando el Masked Text lee otro elemento. Va a Needs Review, o,
con Mark the Item o Stop the Workflow, a la única salida, donde un filtro que lee `unrestored`,
`shownMismatch` y `sharedMaskedText` tiene que comprobar también `error`. Con **On Error** en
*Continue (using error output)*, es el propio n8n el que pone en la salida Error el elemento que
recibió el nodo, es decir, la respuesta del modelo sin comprobar: esa rama tampoco debe llegar a un
cliente.

**Un servidor más antiguo.** Unmask en la versión 2 del nodo, con un servidor anterior a Latet 0.18.0,
que no dice lo que puede haber quedado, falla con un error que lo dice en lugar de dejar pasar sus
elementos como comprobados: actualiza el servidor, o usa un nodo de la versión 1. Justo después de
actualizar el servidor a la 0.18.0, hasta que ha creado las nuevas claves de la caja fuerte, cada
elemento vuelve `not-checked` y va a Needs Review.

**Muchos elementos `not-checked`.** Una llamada consulta la caja fuerte de la clave solo hasta cierto
límite, para sus elementos uno tras otro, cada texto con su Masked Text, los dos contados juntos: un
elemento pasado ese límite vuelve `not-checked`, con todos los elementos que lo siguen en la llamada,
y va a Needs Review; los elementos anteriores quedan comprobados. Un Unmask de la versión 2 del nodo
envía 100 elementos por llamada cuando **Batch Size**, en las opciones, no está definido. Una llamada
de 1.000 respuestas corrientes (unas 115 palabras, cada una con un importe, una fecha, una referencia
y un IBAN), cada una con su Masked Text (instrucciones, y luego el mensaje de un cliente tan largo como
la respuesta), se comprueba entera, así que el valor predeterminado deja margen. Baja Batch Size cuando
vuelvan elementos `not-checked`, y envía un texto muy largo solo (Batch Size 1).

**Pide al modelo que deje los valores como están.** Latet no añade nada al prompt del modelo. Una línea
como esta, en el prompt del nodo del modelo, deja menos valores ficticios para Needs Review:

```text
Copia nombres, números, direcciones de correo e IBAN exactamente como están escritos; no les cambies el formato ni los traduzcas.
```

## Dónde se guardan los valores ficticios

Los valores ficticios, y los valores reales que representan, se guardan en la caja fuerte de la clave
de API, en el servidor de Latet que gestiona quien es responsable del flujo: en el PostgreSQL del
servidor, cifrados con la clave de identidad de la clave de API, que a su vez está cifrada con la
clave maestra del servidor ([qué guarda el servidor](../../concepts/server/#qué-guarda-el-servidor)). Los nodos no
guardan ninguno; n8n solo guarda los textos de los elementos tal como pasan por el flujo, en sus
ejecuciones guardadas, como con cualquier nodo.

- **Un reinicio no pierde nada**, ni de n8n ni del servidor de Latet: un valor conserva su valor
  ficticio, y un texto enmascarado el año pasado todavía se restaura.
- **Un valor solo sale de la caja fuerte con Forget, o con su clave** (`latet server keys remove`).
  Los valores no caducan.
- **Un servidor que no responde hace fallar el nodo** (un 503, o una llamada que no llega) en lugar de
  dejar pasar un texto en claro: Mask no da ningún texto, Unmask no restaura nada. Con Continue On
  Fail, el elemento sigue con `error` y sin texto; con *Continue (using error output)*, n8n pone en la
  salida Error el elemento que recibió el nodo, con su texto tal como llegó: mantén esa rama lejos del
  modelo y de los clientes.
- **Una clave maestra perdida deja la caja fuerte ilegible** para siempre: ninguno de sus valores
  ficticios se puede volver a restaurar. Guarda una copia de la clave maestra en un lugar seguro,
  aparte de las copias de seguridad de la base de datos.

El [README](https://github.com/Latet-AI/n8n-nodes-latet#readme) del paquete enumera cada campo que
escriben los nodos y los errores que dan.
