---
title: Registro de cambios
description: Los cambios importantes de Latet, los más recientes primero.
---

Latet sigue el [versionado semántico](https://semver.org). Los cambios que todavía no están en una
versión aparecen en **Sin publicar**; cada versión enumera sus cambios, los más recientes primero.

Esta página recoge los cambios sin publicar y las versiones desde la 0.10.2. Las versiones
anteriores, de la 0.10.0 hacia atrás, están en el
[registro de cambios en inglés](../../changelog/#0100-2026-10-27).

## Sin publicar

Lo que viene después está en la [hoja de ruta](../roadmap/): un rechazo claro del modo automático,
las herramientas MCP enmascaradas antes de que Claude Code las lea, un instalador firmado para
Windows, tus propios modelos de nombres, más agentes, y la documentación en más idiomas.

## 0.20.0 (2027-01-02)

Latet 0.20.0 trae lo que encontró una revisión completa de su código. El texto ya no sale en claro
cuando falla el detector de datos personales o una línea lleva un comentario `gitleaks:allow`; Latet
nunca crea una clave raíz nueva sobre una caja fuerte que no puede abrir, y dice qué hacer; los
archivos de configuración se escriben enteros o no se escriben, y una reversión o una restauración
interrumpida deja tus archivos como estaban; los comandos lanzados con `sudo` ya no dejan archivos
de root en tu carpeta personal; y un servidor Latet libera el lugar de cada agente que ha terminado.
Cuando Latet no se inicia, ahora dice por qué.

- **Un fallo del detector de datos personales detiene la petición.** Un error en una de sus
  búsquedas dejaba pasar el texto como si no contuviera datos personales: cada dirección de correo
  electrónico, número de teléfono, IBAN y número de tarjeta que contenía salía en claro, y la
  comprobación final los dejaba pasar. Ahora Latet detiene la petición, como ya hacía cuando fallaba
  cualquier otro detector.
- **Un comentario `gitleaks:allow` ya no deja salir en claro las claves de su línea.** El comentario
  le dice al análisis de un repositorio que pase por alto una clave subida a propósito, y Latet
  también lo respetaba: bastaba un comentario así en un archivo que leía un agente, o en la salida
  de un comando, para enviar en claro al proveedor una clave de GitHub, AWS o Stripe de la misma
  línea. Ahora Latet enmascara esas claves como cualquier otra.
- **El modo de datos estricto enmascara línea a línea un texto de más de 2.000.000 de caracteres.**
  La salida de una herramienta o un valor JSON tan largo no se lee en busca de estructuras, y el
  modo de datos estricto no enmascaraba nada en él: una exportación grande salía con cada nombre,
  dirección y salario en claro. Ahora cada una de sus líneas se enmascara entera, como ya ocurría
  con un archivo que nombra una regla ([datos de
  producción](../concepts/production-data/#las-estructuras-que-lee-latet)).
- **Un texto comprobado o enmascarado mientras cambian tus ajustes se comprueba y se enmascara de
  nuevo con los nuevos.** Cuando un cambio de tus ajustes (un término o una regla de campo que
  añades, por ejemplo) entraba en vigor mientras se comprobaba una petición, lo que esa comprobación
  había encontrado limpio con las reglas anteriores se recordaba como limpio también con las nuevas,
  y el mismo texto no se volvía a comprobar: en Claude Code, donde es la comprobación final la que
  lee cada petición antes de enviarla, un valor que las nuevas reglas detienen podía salir en claro.
  Un texto enmascarado en ese momento con las reglas anteriores también podía reutilizarse con las
  nuevas, con lo que estas enmascaran en claro. Ahora lo que encuentra una comprobación o un
  enmascaramiento se guarda con las reglas con las que se hizo. Una petición preparada de nuevo por
  ese motivo ya no se rechaza por lo que reenvía de los elementos del proveedor (las firmas del
  razonamiento o el razonamiento cifrado, por ejemplo): su primera preparación conservaba su sitio
  en el espacio que Latet reserva para el registro de esos elementos mientras la segunda tomaba
  otro, y con ese espacio casi lleno la petición se rechazaba y no se enviaba nunca.
- **OpenCode se deja como está cuando uno de sus proveedores ya tiene una dirección propia.** Un
  `baseURL` para Anthropic, OpenAI u OpenRouter en el `opencode.json` de OpenCode, como el de la
  pasarela de tu empresa, se sobrescribía con el de Latet: las peticiones de OpenCode iban entonces
  a través de Latet directamente al proveedor, saltándose la pasarela, con la clave de la pasarela.
  Como con Codex y una dirección delante de la que Latet no puede ponerse,
  `latet agents apply opencode`, `latet global-install` y `latet upgrade` ahora dejan OpenCode como
  está e indican la dirección, y OpenCode sigue enviando allí sus peticiones, sin pasar por Latet.
  Para pasarlo por Latet, quita ese `baseURL`. Cuando el archivo de OpenCode tiene un error que
  impide a Latet leerlo, por ejemplo uno que dejó una edición a mano, OpenCode también se queda como
  está, y los mismos comandos dicen que corrijas el archivo. Latet también lee el archivo de
  OpenCode exactamente como lo lee OpenCode: una coma seguida de `]` o `}` dentro de un valor de
  texto (`"a, ]b"`) se quitaba, y de esa lectura depende que se pueda confiar al archivo la clave de
  lanzamiento de `latet opencode`. Deshacer Latet en OpenCode ya no quita un `baseURL` que pusiste
  después de aplicarlo. Si una versión anterior sobrescribió tu dirección,
  `latet agents revert opencode` la devuelve si no has modificado el archivo de OpenCode desde
  entonces; si no, vuelve a ponerla a mano ([OpenCode](../agents/opencode/)).
- **Una imagen del historial se abre sin que se ejecute nada de lo que contiene.** Con
  `history: full`, una imagen que había enviado un agente y que se guardó como SVG se abría como una
  página del propio panel: un script dentro de ella podía llamar a la API del panel con tu sesión.
  Ahora esas imágenes se sirven con el tipo que tienen realmente sus bytes (PNG, JPEG, WebP o GIF),
  nunca con el que declaraba su petición, y bajo una política que no deja ejecutar nada dentro de
  ellas, como ya ocurría con una imagen en espera en el Revisor en directo; todo lo demás se ofrece
  como archivo para guardar.
- **Una petición al panel que Latet no puede leer se rechaza, nunca se lee como vacía.** Una
  petición cuyo cuerpo no era un objeto JSON, estaba cortado o superaba 8 MB se leía como vacía:
  aprobar todos los textos en espera de un proyecto, con el cuerpo cortado, aprobaba todos los
  textos en espera en el Revisor en directo, de todos los proyectos, como hace a propósito una
  petición vacía. Ahora una petición así se rechaza, y no cambia nada.
- **Un valor que encuentra Latet nunca se escribe en una línea del registro ni en una traza de
  llamadas.** Una línea del registro, el mensaje de un error o una traza de llamadas que citaba uno
  de los valores que Latet había encontrado o enmascarado podía mostrar el propio valor. Ahora
  muestra su tipo y su valor ficticio, nunca el valor.
- **Una petición más grande de lo que lee Latet se rechaza por su tamaño, también cuando es el
  enmascaramiento el que la agranda.** Por un WebSocket, como el que usa Codex con tu cuenta de
  ChatGPT, un turno más grande de lo que lee Latet (32 MiB por defecto, el `max_request_mb` de un
  servidor) se rechazaba como una trama de texto que no es JSON, y uno que sus valores ficticios
  agrandaban cerraba la conexión. Por HTTP como por un WebSocket, una petición que agrandaban las
  máscaras del revisor local o las tuyas en el Revisor en directo terminaba en un error del
  servidor, o cerraba el WebSocket. Ahora cada una se rechaza indicando el tamaño que no puede
  superar, sin enviar nada, como ya ocurría con una petición que llegaba demasiado grande por HTTP.
- **Un doble clic en Aprobaciones de la empresa ya no decide el elemento siguiente sin leerlo, con
  Latet Enterprise.** Cuando un cambio en los ajustes o un texto del Revisor en directo salía de la
  lista una vez decidido, el siguiente subía bajo el puntero, y el segundo clic de un doble clic lo
  aprobaba sin leerlo; también cuando un cambio que salía de la lista por encima de un texto abierto
  dejaba su *Aprobar* bajo el puntero. Una decisión en **Aprobaciones de la empresa**, sobre un
  cambio, un texto o una tarjeta de *Nuevo en las peticiones*, solo cuenta ahora una vez que toda la
  lista, y el texto abierto, se han mostrado tal como están durante 400 ms, como ya en
  **Aprobaciones**.
- **Los ajustes de Latet y los de tus agentes se escriben enteros o no se escriben.** Un corte de
  luz o una pantalla azul justo después de que Latet escribiera `config.yaml` o
  `config.reviewed.json` podía dejar el archivo vacío o lleno de ceros: ahora cada uno está en el
  disco antes de tomar su nombre. El `config.toml` de Codex, el `opencode.json` de OpenCode y el
  `settings.json` de Claude Code se sobrescribían directamente al aplicar, deshacer o desconectar
  Latet (`latet disconnect`), y un disco lleno o un fallo podía dejar uno escrito a medias, que ni
  el agente ni el siguiente deshacer podían leer. Ahora también se escriben enteros, cada uno con
  sus permisos, y un enlace a uno de ellos, como los que crean los gestores de dotfiles, sigue
  siendo un enlace. La clave raíz en `root.key`, la clave del revisor local y el token del bridge
  del plugin de Claude Code ahora también se escriben enteros, y solo tú puedes leerlos antes de que
  la clave esté en ellos: un fallo entre la creación del archivo y su escritura dejaba un token del
  bridge vacío, que apagaba para siempre el bridge del plugin, y la clave quedaba en un archivo con
  los permisos de cualquier archivo nuevo hasta que Latet lo hacía privado un momento después, o
  para siempre donde el sistema de archivos no lo permite. Ahora un token del bridge vacío se crea
  de nuevo.
- **Los Latet que arrancan por primera vez en el mismo momento usan las mismas claves.** El daemon
  al iniciar sesión, el wrapper de un agente y un plugin pueden arrancar a la vez, y cada uno creaba
  su propio token del bridge y su propia clave raíz (en `root.key` o en el llavero del sistema). El
  daemon podía entonces rechazar `latet stop` y el plugin de Claude Code hasta que lo reiniciabas, o
  sellar la caja fuerte con una clave que no encontraba en el siguiente arranque. Ahora todos usan
  los del primero, también en un disco de red que no admite bloqueos. `latet server init` hace lo
  mismo con el archivo de la clave maestra.
- **Una aplicación interrumpida se puede deshacer.** `latet agents apply` registraba cómo deshacer
  un archivo solo después de escribirlo: detenido por un archivo que no podía escribir o por un
  disco lleno, no dejaba ningún registro, y la dirección de Latet podía quedarse para siempre en los
  ajustes de un agente (el `config.toml` de Codex, por ejemplo), leída por la siguiente aplicación
  como tuya. Ahora la forma de deshacer cada archivo se registra antes de escribirlo, y la de Claude
  Code antes de instalar su plugin; `latet agents apply` indica entonces el archivo que no pudo
  escribir, en una frase en lugar de con una traza de llamadas, y que `latet agents revert` deshace
  lo que cambió.
- **La restauración de un agente dice lo que no ha podido restaurar, y sigue con el resto.** `latet
  agents revert` y `latet global-uninstall` se detenían en el primer archivo de ajustes que no podían
  leer, y decían `not applied` de un agente cuyos ajustes seguían llevando a Latet sin que Latet
  tuviera constancia. Ahora restauran todos los demás agentes, nombran el archivo, dicen cómo terminar
  y salen con 1, y también `latet disconnect` da el motivo. Y un agente que una actualización no
  consigue aplicar de nuevo sigue pasando por Latet: algunos acababan yendo directamente a su
  proveedor.
- **`latet upgrade` espera a que termine el daemon antes de instalar.** Seguía en cuanto se cerraba
  el puerto del daemon, mientras el daemon aún cerraba su caja fuerte y su historial: en Windows,
  sustituir los archivos de un Latet todavía en marcha podía dejar la instalación a medio quitar.
  Ahora espera a que termine el proceso del daemon, como ya hacía `latet restore`, y solo entonces
  copia tu caja fuerte, tu historial y tus ajustes; si no termina, no copia nada, no instala nada y
  dice que lo vuelvas a intentar. Una actualización que se interrumpe después de detener el daemon,
  con Ctrl+C o por un error durante la copia, vuelve a iniciar el daemon, y lo dice cuando no vuelve
  a arrancar: el daemon podía quedarse detenido sin que nada lo dijera, y las peticiones de los
  agentes fallaban hasta `latet start`.
- **Un Latet ocupado ya no se toma por otro programa, ni por uno que no está en marcha.** Cuando Latet
  no respondía durante unos segundos, `latet global-install` movía tus agentes a un segundo puerto,
  donde arrancaba un segundo Latet con los mismos datos, y `latet upgrade` y `latet restore`
  sustituían archivos que tenía abiertos. Ahora cada uno dice qué se lo impide y no cambia nada; y dos
  Latet iniciados a la vez ya no pierden de vista el que está en marcha.
- **Latet ya no crea una clave raíz nueva sobre una caja fuerte que no puede abrir.** Cuando el
  llavero del sistema no respondía al iniciar (un llavero bloqueado, o una sesión que no tiene uno),
  o había perdido la clave (porque se había restablecido, por ejemplo), Latet creaba una clave raíz
  nueva sobre la caja fuerte existente, lo que dejaba la caja fuerte y el historial repartidos entre
  dos claves; y una clave raíz guardada dañada (en `LATET_ROOT_KEY`, en el archivo que indica
  `LATET_ROOT_KEY_FILE`, en el llavero o en `root.key`) se usaba tal cual, o detenía el inicio sin
  decir dónde estaba guardada, y un `root.key` vacío daba una clave vacía. Ahora el daemon no se
  inicia, y dice dónde está guardada la clave y que no contiene 32 bytes en base64, o que el llavero
  no respondió o no muestra ninguna clave, y qué hacer entonces.
- **Lo que `latet restore` restaura con `LATET_KEYRING=off` se abre cuando el llavero vuelve a
  usarse.** Es lo que el comando dice que definas donde no puede acceder al llavero del sistema (por
  SSH, por ejemplo). Si en el llavero quedaba una clave raíz más antigua, el siguiente Latet que
  accedía a él leía esa, y los valores restaurados no se abrían. Ahora se lee la clave restaurada en
  `root.key`.
- **Una carpeta de datos tiene una sola clave raíz, se inicie como se inicie Latet.** Cuando un inicio
  accedía al llavero del sistema y otro no (tu escritorio y una sesión SSH, `LATET_KEYRING=off` en un
  solo shell, o un llavero que no guarda nada, definido para otro programa en
  `PYTHON_KEYRING_BACKEND`), cada uno podía crear su propia clave raíz, y lo sellado con una no se
  abría con la otra. Ahora el primer inicio anota en la carpeta de datos dónde se guarda la clave, en
  `root.key.first`. Un Latet que no puede leerla ahí ya no crea otra: no se inicia, y dice qué hacer.
  En ese caso `latet backup --vault` no guarda nada, cuando antes guardaba la caja fuerte con una
  clave que no la abría.
- **`latet restore --abort` deja los archivos de este equipo como estaban.** En un equipo sin
  `config.yaml`, como tras una instalación nueva, los ajustes de la copia de seguridad seguían en
  vigor después de deshacer la restauración, y nada lo decía: si incluían el perfil `secrets`, los
  datos personales llegaban al proveedor. Además, cuando una restauración se interrumpía mientras
  apartaba la caja fuerte de este equipo, o se interrumpía su anulación, al deshacerla se podía
  borrar `latet.db-wal`, el archivo donde SQLite guarda lo que acaba de escribir, y con él los
  últimos valores encontrados. Los ajustes, la caja fuerte, el historial y `root.key` vuelven ahora
  tal como estaban.
- **Un valor que olvidas ya no vuelve desde una copia en uso.** Cuando *Olvidar* encontraba una
  copia que hizo `latet upgrade` y que otro programa tenía abierta, y no podía anotar junto a las
  copias lo que había que hacerle después (con el disco lleno, por ejemplo), la copia conservaba el
  valor, y restaurarla con `latet upgrade --to` traía el valor de vuelta; el registro podía incluso
  decir que se haría la próxima vez. Ahora una copia así se borra, o se aparta y no se vuelve a
  ofrecer donde no se puede borrar, y el registro dice por qué ([Seguridad y modelo de
  amenazas](../security/#cómo-se-protege-latet)).
- **Un error inesperado del revisor local cuenta como un servidor que no responde.** Un error que
  ninguna revisión prevé (un servidor cuya lista de modelos no es un objeto JSON, o un fallo de
  Latet) terminaba la petición con un error del servidor; en segundo plano (`background`), dejaba el
  texto sin respuesta y el revisor se detenía hasta el texto siguiente, y un servidor local cuyo
  número de slots no es un número detenía el revisor en segundo plano en su primer texto, y todos
  los siguientes quedaban sin revisar. Ahora una revisión así falla como una cuyo servidor no
  responde: la petición sigue `on_failure`, el revisor en segundo plano pasa al texto siguiente, y
  un número de slots que no puede leer cuenta como uno.
- **`latet stop` nunca termina un programa que no sea el daemon de Latet.** Cuando lo que respondía
  en el puerto de Latet rechazaba el token de esta carpeta de datos (el Latet de otra carpeta, u
  otro programa) mientras `daemon.pid` aún tenía el número de un proceso antiguo, `latet stop`
  terminaba a la fuerza el programa que tuviera ahora ese número; y una detención fallida borraba
  `daemon.pid`, que necesitaba la siguiente. Ahora termina el proceso del daemon solo cuando ese
  daemon ha aceptado detenerse y no ha salido a tiempo, conserva `daemon.pid` mientras algo responda
  en el puerto, y, como `latet connect`, dice que lo que responde allí rechazó el token de esta
  carpeta y que no se detuvo nada, en lugar de decir que Latet sigue en marcha y ofrecer
  `latet stop`. Otro programa en el puerto de Latet ya no se toma por Latet.
- **El Latet de otra cuenta ya no se toma por el tuyo.** En un equipo con varias cuentas, `latet
  start` y `latet status` decían que Latet estaba en marcha aunque el del puerto fuera de otra
  persona, y `latet reload`, `latet stop` y otros comandos le daban tu token. Ahora dicen que el
  puerto está `in use by another account's Latet` y no dan tu token al programa de ninguna otra
  cuenta, `latet global-install` mueve el tuyo a un puerto libre, y `latet stop` dice `Latet
  stopped.` solo cuando un Latet se ha detenido ([Solución de
  problemas](../troubleshooting/#el-puerto-5283-ya-está-en-uso)).
- **Con el revisor local activado, *Olvidar* ya no detiene las respuestas de todos los agentes.** El
  revisor local leía y escribía las respuestas que recuerda, guardadas en la caja fuerte, en el
  bucle principal del daemon: mientras *Olvidar* tenía la caja fuerte, a veces durante segundos,
  cada respuesta que el daemon estaba transmitiendo esperaba. Ahora lo hace en un hilo aparte; en un
  servidor, sus escrituras en PostgreSQL ya no detienen las peticiones de todos en la instancia.
- **Un agente cuyo archivo de ajustes tiene un error se muestra como tal.** Cuando el archivo de
  ajustes de Claude Code o de OpenCode tenía un error (una coma final, o un `env` o un proveedor que
  no es un objeto), `latet agents status` se detenía con una traza de llamadas, **Agentes
  protegidos** no podía mostrar los agentes, y `latet doctor` daba por fallido a cada agente. Ahora
  un agente así aparece como *Ajustes ilegibles* en el panel, que dice que corrijas el archivo y ya
  no ofrece `latet agents apply`, que tampoco podría leerlo; `latet agents status` lo muestra como
  ilegible, y `latet doctor` dice que corrijas su archivo de ajustes.
- **Un error en un archivo de ajustes se explica en una frase, sin citar el archivo.** Cuando
  `config.yaml`, un archivo de reglas o un valor dado a `latet config set`, `latet config add` o
  `latet server config` no era YAML válido, algunos comandos terminaban con un traceback, solo con
  el nombre de un error o con las palabras del lector de YAML, que citan la línea y pueden mostrar
  un secreto que contenga. Ahora cada comando dice qué está mal y en qué línea, y nada de lo que hay
  escrito en ella.
- **Un WebSocket que falla antes de que su proveedor responda aparece en el registro del daemon.**
  Se cerraba como si no se pudiera llegar al proveedor, sin una línea que dijera por qué, así que un
  fallo de Latet parecía una caída del proveedor. Ahora el registro nombra el error por su tipo,
  como hace con una petición HTTP.
- **En un servidor, una persona ya no puede ocupar todas las entradas de lanzamiento.** Cada agente
  que una persona había iniciado a través de Latet (`latet claude`, por ejemplo) conservaba su
  entrada después de terminar cuando su salida no estaba confirmada, y una sola persona podía llenar
  las 4.096 entradas del servidor: los lanzamientos de todos los demás se rechazaban entonces. Ahora
  cada persona conserva 256 como máximo.
- **En un servidor, un panel abierto ya no detiene las peticiones de todos.** El número de paneles
  abiertos, que lee el Revisor en directo, y los cambios en los ajustes en espera se leían de Valkey
  o PostgreSQL en el bucle que atiende las peticiones de cada persona, que esperaban cada ida y
  vuelta; ahora se leen en un hilo aparte.
- **El registro de un servidor dice cuándo fallan su base de datos o Valkey al lanzar un agente.**
  Un error de la base de datos o de Valkey en el trabajo de un lanzamiento, o con lo que una
  petición guarda en Valkey, que Latet no preveía se trataba como no disponible o ausente, sin nada
  en el registro que un operador pudiera seguir. Ahora el registro lo nombra por el tipo del error,
  como máximo una vez por minuto para cada uno. Una línea sobre las escrituras de los textos del
  modelo que Valkey no aceptó a tiempo cuenta ahora cada una de las escrituras descartadas juntas,
  donde las contaba como una sola y decía las demás un minuto después o nunca.
- **El registro de un servidor dice qué pasó cuando un paso de su trabajo no terminó.** Cuando
  PostgreSQL o Valkey no respondían, la línea acababa siempre con "the request was refused" (la
  petición se rechazó), también donde no se había rechazado ninguna: un ordenador que devolvía su
  token, por ejemplo, recibía su respuesta, y se volvía a intentar terminar las sesiones de la
  persona, al momento y después cada diez segundos. Ahora la línea dice que una petición se rechazó
  solo donde se rechazó alguna.
- **Un valor ficticio generado de nuevo al iniciar Latet sigue las reglas de uno nuevo.** Para un
  valor guardado tal como está escrito con escapes (`Mario%20Rossi`, `Niccol&#242;`) y cuyo valor
  ficticio lo contenía, el que se generaba en su lugar salía de los escapes tal como están escritos,
  no de lo que representan: no estaba escrito con los escapes del valor, podía seguir conteniendo el
  valor tal como se lee, y el dominio de una dirección podía recibir un valor ficticio distinto del
  que tiene en otros sitios. Ahora se genera y se comprueba como el de un valor nuevo.
- **Una petición ya no deshace un *Olvidar* hecho mientras tanto, ni al revés.** Cuando *Olvidar* y
  una petición de la misma conversación cambiaban a la vez los valores que Latet recuerda que
  escribiste en claro en esa conversación, y que a partir de ahí deja en claro, en un ordenador o en
  un servidor, un cambio podía borrar el otro: un valor olvidado podía quedarse en la lista, o los
  valores que añadía la petición podían perderse. Ahora se mantienen los dos cambios.
- **El arranque al iniciar sesión funciona desde una carpeta cuya ruta contiene un espacio, `&`,
  `<`, `%` o `$`.** En macOS y Linux, un Latet instalado en una ruta así (una carpeta personal con
  un espacio en el nombre, por ejemplo) recibía una entrada de arranque automático que el sistema no
  podía leer, o que ejecutaba una ruta partida, mientras `latet service install` decía que estaba
  instalada: el daemon no arrancaba al iniciar sesión. Vuelve a ejecutar `latet service install`.
- **En macOS, `latet service install` avisa cuando launchd no ha cargado la entrada de arranque
  automático de Latet.** `latet service install` y `latet global-install` entregaban la entrada a
  launchd, que en macOS arranca los programas al iniciar sesión, y no hacían caso de su respuesta:
  `latet service install` decía que estaba instalada aunque launchd la hubiera rechazado. Ahora los
  dos preguntan a launchd si tiene la entrada. Si no la tiene y hay una sesión de escritorio tuya
  abierta, `latet service install` termina con el código de salida 1 y el motivo que da launchd, y
  `latet global-install` indica el motivo y sigue con lo demás. Si no tienes ninguna sesión de
  escritorio abierta, por ejemplo por SSH, los dos dicen que Latet arrancará la próxima vez que
  inicies sesión. Como root (con `sudo`), los dos se detienen antes de escribir nada, como explica
  el punto siguiente.
- **Los comandos de Latet ya no se ejecutan con `sudo` en tu carpeta personal.** En macOS, y en
  Linux con `sudo -E`, `sudo` conserva tu carpeta personal: lo que `latet config set`,
  `latet service install` u otro comando escribía allí pertenecía a root, y tu propio Latet ya no
  podía modificarlo, o ni siquiera arrancaba. Ahora cada comando se detiene antes de hacer nada,
  termina con el código de salida 2 y te pide que lo ejecutes con tu usuario, sin `sudo`;
  `latet claude` y los demás wrappers no arrancan ningún agente. Solo siguen funcionando
  `latet server`, `latet stop`, `latet env`, `latet version` y, en un Latet que root instaló para
  todo el equipo, `latet upgrade`. `latet server` pide `sudo -H` cuando necesitaría la conexión o un
  certificado guardados en tu carpeta personal, y `latet upgrade` avisa primero de que no hace
  ninguna copia de tu caja fuerte, y detiene tu daemon. Si un `sudo` anterior dejó un archivo o una
  carpeta de root, el comando sin `sudo` que lo encuentra lo nombra, junto con el comando
  `sudo chown` que te lo devuelve.
- **Un daemon que arrancó un `sudo` anterior deja su sitio al tuyo.** En cuanto su carpeta vuelve a
  ser tuya, `latet start`, `latet claude` y los demás wrappers, y `latet dashboard` detienen el
  daemon de root, arrancan el tuyo en su lugar y te lo dicen. Mientras tanto, las peticiones de tus
  agentes fallan en la dirección de Latet y no van a ningún otro sitio. Si el tuyo no pudiera
  arrancar, el de root sigue protegiendo a tus agentes, y el comando dice qué hacer. Si el de root
  sigue en marcha junto al tuyo, por ejemplo porque entretanto cambiaste el puerto, o si ocupa el
  puerto y no responde, el comando indica el `sudo kill` que lo termina; si Latet no puede saber si
  es el de root el que ocupa el puerto, indica el comando que te lo muestra. `latet status` avisa
  cuando el daemon es de root.
- **Un `latet env` que falla ya no deja sin Latet a los agentes de una shell.** Cuando no podía leer
  `config.yaml`, o la conexión de este equipo a un servidor, no mostraba ninguna variable, y los
  agentes arrancados desde una shell cuyo perfil lo ejecuta iban directamente a su proveedor. Sigue
  fallando y dice por qué, pero ahora muestra las direcciones de este equipo, así que esos agentes
  llegan a Latet o a nadie.
- **`latet global-uninstall` nombra un agente que todavía pasa por Latet.** Cuando Latet no tenía
  constancia de haber cambiado los ajustes de un agente, porque los habías combinado a mano o se
  habían escrito con otra carpeta de datos, decía "not applied" y terminaba como si todo estuviera
  hecho. Ahora nombra el archivo que todavía lleva a Latet, lo deja como está y termina con el
  código de salida 1.
- **Un registro del historial para el que no queda espacio en disco dice que el disco está lleno.**
  Con el disco lleno, escribir un intercambio en el historial fallaba con el error "no transaction
  is active", que ocultaba la causa.
- **Una petición aparece en el historial aunque Latet no consiga prepararse para leer su
  respuesta.** Cuando un error imprevisto detenía a Latet mientras se preparaba para leer una
  respuesta (para volver a poner tus valores en lugar de sus valores ficticios, por ejemplo), la
  petición había llegado al proveedor pero faltaba en el historial, y la respuesta del proveedor
  seguía abierta hasta que Latet volvía a liberar su memoria. Ahora la respuesta se cierra en el
  acto, y la petición aparece en el historial con el estado del proveedor, la marca *Error* y
  ninguna respuesta, ya que a tu agente no le llegó ninguna.
- **`NaN`, `Infinity` y `-Infinity` en una petición a la API de Latet se rechazan.** No son JSON,
  pero la API del panel, las llamadas de los plugins de los agentes, la API para aplicaciones, el
  tutorial y la administración de un servidor los leían como números, y un límite comparado con uno
  de ellos no limita nada. Ahora cada una de esas llamadas responde 400, también a un número
  demasiado grande para representarlo, como `1e999`, algo que las llamadas de Latet Enterprise ya
  hacían. Lo que un agente envía a su modelo se lee como antes.
- **Un aviso sobre un término que no se puede enmascarar nunca repite el término.** Cuando el
  `latet.yaml` de un proyecto o sus ajustes contenían un término sin letras ni cifras, el aviso en
  la página del proyecto lo citaba, y un término es un valor tuyo. Ahora dice de qué entrada se
  trata («entry 2 left out»), como ya hacían los avisos sobre los términos demasiado largos y sobre
  los patrones. Una importación lo dice con las mismas palabras. Un error en el YAML de un
  `latet.yaml` o de un archivo importado se indica ahora con su línea y su columna, nunca con su
  texto: un término escrito sin comillas que empieza por `!` se citaba entero.
- **Cuando un error interno impide abrir una clave de lanzamiento, el terminal lo dice.** El agente
  arrancaba sin la clave, y el terminal decía que Latet no había respondido a tiempo, que no era la
  causa. Ahora una línea indica el tipo del error, nunca su texto, que podría contener una carpeta o
  un token, y la frase siguiente ya no da una causa que no conoce. Un paso del tutorial que no se
  pudo ejecutar también muestra ahora el tipo del error, en lugar de su texto.
- **Lo que buscas en la Caja fuerte queda fuera de la dirección de la página.** El panel escribía la
  búsqueda, a menudo un valor real, en la dirección, y el navegador la guardaba en su historial.
  Ahora la dirección solo contiene el tipo, la clase y la página. Un enlace guardado antes que
  contiene una búsqueda abre la Caja fuerte sin ella y la quita de la dirección, pero al abrirlo
  queda registrado una vez más en el historial de tu navegador; las entradas que ya están ahí siguen
  hasta que las borres. Si recargas la página, o la abres en una pestaña nueva, empieza sin la
  búsqueda.
- **Lo que buscas en la Caja fuerte tampoco está ya en las direcciones que pide el panel.** La
  página enviaba la búsqueda a Latet en la dirección de su petición. La dirección de una petición es
  lo que un proxy escribe en su registro de accesos, así que el proxy de una empresa delante de un
  servidor Latet podía guardar los valores reales que se buscaban. Ahora el panel envía la búsqueda
  en el cuerpo de la petición. Las entradas que ya están en un registro así siguen hasta que las
  borres; recarga un panel que quedara abierto durante la actualización.
- **En un servidor, un lanzamiento que se quedó a medias devuelve su plaza.** Cuando la respuesta de
  Valkey se perdía mientras Latet abría o renovaba el lanzamiento de un agente, o la instancia se
  detenía a mitad, el lanzamiento conservaba su plaza para siempre: una de las 64 de la persona y
  una de las 1.024 del servidor. Solo la instancia que había empezado el paso podía liberarla, y una
  que se había detenido no lo hacía nunca. Ahora cualquier instancia termina un lanzamiento así unos
  seis minutos después y libera su plaza. Una respuesta que llega más tarde no cambia nada: un
  lanzamiento terminado nunca vuelve.
- **En un servidor, un lanzamiento terminado se olvida al cabo de un día, como en un equipo.** Cuando
  la salida de un agente nunca se confirmaba (se había cerrado su terminal, por ejemplo), su
  lanzamiento dejaba para siempre una entrada en el servidor, una de las 4.096 que puede contener
  (256 por persona, desde esta versión). Ahora cualquier instancia quita la entrada un día después
  del fin del lanzamiento, o en cuanto se confirma la salida. La próxima vez, el agente abre su
  propio lanzamiento, con una clave nueva ([claves de
  lanzamiento](../concepts/projects/#las-claves-de-lanzamiento)).
- **En un servidor, un agente que termina por sí solo ya no deja una entrada.** El comando que inició
  el agente avisa de que ha terminado mientras el servidor todavía está cerrando su lanzamiento, y
  el servidor no aceptaba el aviso, así que cada final normal dejaba allí una entrada para siempre.
  Ahora el servidor espera dos segundos como máximo a que el lanzamiento se cierre y después quita su
  entrada.
- **En un servidor, una clave de lanzamiento que Latet no conoce se rechaza.** Una petición con una
  clave de lanzamiento que el servidor no conocía (de otro servidor, o de un lanzamiento que había
  olvidado) se decidía como declarada: si no indicaba ninguna carpeta, salía sin los términos
  propios de su proyecto, incluso desde un proyecto donde Latet está desactivado. Un servidor guarda
  sus lanzamientos abiertos en la base de datos, así que una clave que no conoce no es la de ninguno
  de ellos. Ahora la petición se rechaza, igual que justo después de terminar el lanzamiento, y se
  le dice al agente que hay que cerrarlo y volver a iniciarlo desde una terminal nueva. Una petición
  sin clave de lanzamiento, y Latet en tu propio equipo, funcionan como antes ([claves de
  lanzamiento](../concepts/projects/#las-claves-de-lanzamiento)).
- **Un agente que no se puede configurar ya no detiene `latet global-install`.** El comando terminaba
  con un traceback, con los ajustes ya guardados, los demás agentes sin configurar y el daemon sin
  arrancar. Ahora sigue, completa sus demás pasos, enumera al final cada agente que falló con el
  motivo y el comando para volver a intentarlo, y termina con el código de salida 1. También dice que,
  hasta que se aplique, un agente así puede ir a su proveedor sin Latet. Un `settings.json` de Claude
  Code que no es JSON válido se nombra, y para ese agente no cambia nada. `latet agents apply` sigue
  adelante del mismo modo.
- **`latet global-install` ya no cambia el puerto por un daemon de root.** Cuando un Latet arrancado
  por un `sudo` anterior ocupaba el puerto y no respondía durante un momento, se tomaba por otro
  programa, y tus agentes pasaban a otro puerto. Ahora el comando se detiene sin cambiar nada, y
  nombra el comando que termina ese daemon.
- **Lo que responde en el puerto de Latet en su lugar ya no hace fallar un comando.** Cuando otro
  programa escuchaba allí y enviaba algo que Latet no envía, algunos comandos terminaban con un
  traceback, o leían su respuesta mientras durara. Ahora cada respuesta se lee hasta un límite, y una
  que no es de Latet cuenta como ninguna respuesta.
- **Cuando Latet se niega a arrancar, dice por qué.** `latet start`, `latet claude` y los demás
  comandos que lo inician solo decían que se había detenido durante el arranque, y `latet doctor`
  decía que se ejecutara `latet start`. Ahora dan el motivo que indicó el propio Latet, por ejemplo
  una clave raíz que no se puede leer, con lo que hay que hacer, y `latet doctor` dice cuándo ocurrió.
- **`latet doctor` describe lo que Latet hace ahora.** Lo que enumeraba bajo «Stops in 0.11» tiene
  títulos propios: los proyectos en los que Latet está desactivado, las llamadas que Latet no admite,
  los agentes que no llevan clave de lanzamiento. Ahora cuenta, por destino, las peticiones de tu
  historial rechazadas por una llamada que Latet no admite: buscaba rutas que el historial no guarda,
  y por eso no encontraba ninguna. Una imagen que nadie lee se indica una sola vez, bajo *Text in
  images*. El daemon ya no busca esto en su primer arranque.
- **Un servicio que todavía ejecuta `latet serve --passthrough` vuelve a arrancar.** Desde la 0.11
  terminaba enseguida con un mensaje. Ahora arranca como sin la opción, con cada petición
  enmascarada, y dice que la opción no hace nada: quítala.
- **En macOS, la carpeta del token de administración de un servidor, y la de una clave escrita con
  `--out`, se comprueba como cualquier otra carpeta privada.** Una carpeta tuya debe estar cerrada
  para los demás usuarios (`chmod 700`), y ninguna entrada de su lista de acceso puede dejar entrar a
  otra cuenta. Una carpeta de root que solo root puede modificar se sigue aceptando.
- **Un *Olvidar* prevalece sobre lo que el revisor local está leyendo.** Latet conserva lo que
  respondió el revisor local, para no leer dos veces el mismo texto, y aprende lo que encuentra en
  segundo plano. Una respuesta que llegaba justo mientras olvidabas un valor que contenía podía
  devolver el valor a la caja fuerte. Ahora el valor queda fuera. En un servidor, una respuesta así
  todavía puede conservarse si su texto se está leyendo en otro lugar en ese momento, y las
  respuestas cifradas ya conservadas para una persona no se examinan: cada una se borra cuando su
  texto lleva 90 días sin enviarse. El momento del último uso de una respuesta se escribe una vez al
  día como máximo, ya no en cada lectura.
- **Cada petición que Latet rechaza después de leerla está en el historial**, por HTTP y por un
  WebSocket. Algunos rechazos no dejaban rastro en él: una petición a una dirección a la que Latet
  no envía, una que llegó mientras no se podían leer los ajustes, una de una conversación que no se
  podía leer, y varios rechazos por un WebSocket. Ahora cada una tiene su fila, que dice por qué se
  rechazó y no contiene nada de su texto. La dirección por la que se rechazó una petición no aparece
  nunca en ella. Una petición por HTTP cuya conversación no se puede leer se rechaza ahora con el
  motivo de Latet y el error 503, ya no con un simple error 500.
- **Un *Olvidar* dice cuándo una copia de la caja fuerte puede contener todavía el valor.**
  `latet upgrade` guarda copias de la caja fuerte, y un *Olvidar* las limpia también. Cuando una copia
  estaba en uso, o no se podía ni limpiar ni borrar, solo lo decía el registro. Ahora la página Caja
  fuerte muestra un aviso, y la
  [página de seguridad](../security/#cómo-se-protege-latet) dice qué puedes hacer.
- **Aprobar todas las pendientes aprueba solo las peticiones que contó la pregunta.** En el Revisor
  en directo, una petición que llegaba antes de tu confirmación se aprobaba con las demás, incluso
  con la pregunta ya abierta. Ahora se aprueban las que esperan cuando pulsas el botón, tantas como
  dice la pregunta. Una que llega después sigue pendiente de tu decisión. Un programa que llama a la
  API del panel sin nombrar las peticiones aprueba todas las pendientes, como antes.

## 0.19.7 (2026-12-29)

Latet 0.19.7 corrige una nueva aplicación que deshacía Claude Code por una dirección que Latet
rechaza, un cambio aplicado aunque Latet no podía registrarlo como aprobado, puntos de conexión de
VPC de otros servicios rechazados como Bedrock, un Codex cuya versión no se puede leer tomado por
uno reciente, y el daemon y una instancia de servidor lentos en detenerse con agentes conectados.
Las notas sobre los agentes, adónde van sus peticiones y las comprobaciones en Agentes protegidos
ahora están en el idioma del panel.

- **Volver a aplicar Latet a Claude Code ya no lo deshace por una dirección que Latet rechaza.**
  Si habías cambiado a mano la dirección en el `settings.json` de Claude Code después de que Latet
  escribiera la suya, `latet agents apply claude` y `latet upgrade` comprobaban la dirección que
  Latet había sustituido, no la tuya. Con una dirección que Latet rechaza (`http` simple hacia un
  servidor en internet), desinstalaban el plugin y luego decían que Claude Code se había quedado
  como estaba, mientras sus peticiones iban directamente a esa dirección. Ahora rechazan antes de
  deshacer nada, y una dirección tuya que Latet acepta ya no se rechaza por la que había
  sustituido.
- **Un cambio que Latet no puede registrar como aprobado ya no se aplica.** Cuando
  `config.reviewed.json` no se podía escribir (bloqueado por otro programa, como un antivirus o
  OneDrive), Latet solo lo decía en su registro, y evaluaba el cambio siguiente respecto a la
  versión anterior de ese archivo: deshacer lo que acababas de aprobar se aplicaba sin preguntar, y
  también un `config.yaml` devuelto a su estado anterior mientras Latet estaba detenido. Ahora
  Latet escribe primero ese archivo y lo vuelve a intentar durante unos dos segundos; si sigue
  bloqueado, no se aplica nada, el panel y el comando dicen por qué, y un cambio que apruebas sigue
  esperándote.
- **Solo un punto de conexión de VPC de un servicio de Amazon Bedrock se rechaza como Bedrock.**
  Con tu inicio de sesión de AWS, un `ANTHROPIC_BEDROCK_BASE_URL` en cualquier punto de conexión de
  VPC (`….vpce.amazonaws.com`) se rechazaba como Amazon Bedrock a través de un punto de conexión de
  VPC, y Latet no iniciaba Claude Code, también con PrivateLink hacia la pasarela de tu empresa o
  con el punto de conexión de una API privada de API Gateway. Ahora solo se rechazan los puntos de
  conexión de los servicios de Bedrock (el runtime,
  `vpce-….bedrock-runtime.<region>.vpce.amazonaws.com`, y los demás como `bedrock-agent-runtime`,
  incluidos los zonales y los FIPS); un punto de conexión de otro servicio es un destino como
  cualquier dirección de empresa ([puntos de conexión de
  empresa](../agents/company-endpoints/#dónde-latet-no-puede-ponerse-delante)).
- **Un Codex cuya versión no se puede leer ya no se toma por uno reciente.** Cuando
  `codex --version` fallaba o no respondía a tiempo, Latet trataba Codex como la 0.115 o una versión
  posterior. Con un Codex anterior, `latet codex` le pasaba entonces la dirección solo en una opción
  que un Codex así ignora, de modo que sus peticiones esquivaban Latet, y `latet agents apply codex`
  escribía en `config.toml` una dirección que nunca lee. Ahora `latet codex` le pasa también la
  dirección en `OPENAI_BASE_URL`, la única que lee un Codex anterior, y no lo inicia si tiene un
  proveedor propio; `latet agents apply codex` y `latet global-install` lo dejan tal como está y,
  como `latet doctor`, te dicen que compruebes que `codex --version` funciona
  ([Codex](../agents/codex/)).
- **El daemon se detiene en el acto aunque haya un agente o un panel conectados.** Con un agente
  iniciado a través de Latet (como `latet claude`) en marcha, un panel abierto o Claude Code
  esperando tu decisión en el Revisor en directo, detener el daemon (con `latet stop`, por ejemplo)
  esperaba tres segundos a esas conexiones, que siguen abiertas mientras duran, luego las cortaba y
  escribía dos errores en su registro, uno con una traza de llamadas ("Exception in ASGI
  application"). Ahora terminan en cuanto el daemon deja de aceptar conexiones nuevas, y la espera
  de tu decisión recibe como respuesta que sigue pendiente: el daemon se detiene en el acto sin
  registrar ningún error, y los agentes y los paneles se vuelven a conectar al daemon que arranca
  después, como antes. Una respuesta de un modelo aún en curso tiene tres segundos para terminar,
  como antes, y la que dura más se sigue cortando con esos dos errores.
- **Una instancia de un servidor Latet se detiene en el acto aunque haya agentes o paneles
  conectados.** Detener una instancia (para sustituirla en una actualización, por ejemplo) esperaba
  sus 30 segundos a los flujos de los paneles y a las conexiones que los agentes iniciados a través
  de Latet mantienen abiertas, y luego las cortaba, con errores y trazas de llamadas en su registro.
  Para un agente cortado así, la clave de lanzamiento terminaba en todas las instancias, así que
  cada una de sus peticiones se rechazaba hasta que se volvía a iniciar, y `latet claude` perdía la
  sesión AWS que había entregado. Esas conexiones, y la espera de tu decisión por parte de Claude
  Code en el Revisor en directo, terminan ahora en cuanto la instancia deja de aceptar conexiones
  nuevas, y sus clientes se vuelven a conectar a través del equilibrador de carga a otra instancia,
  que retoma la clave de lanzamiento del agente y su sesión AWS, que `latet claude` vuelve a
  mantener allí para que siga terminando con él. Un texto que apruebas justo cuando la instancia se
  detiene llega ahora a Claude Code a través de la instancia siguiente; antes podía perderse, y
  Claude Code lo retenía. Una respuesta de un modelo aún en curso tiene 30 segundos para terminar,
  como antes ([Operación del
  servidor](../concepts/server-operations/#actualizar-y-añadir-instancias)).
- **Las notas sobre los agentes, adónde van sus peticiones y las comprobaciones en Agentes
  protegidos están en el idioma del panel.** Las notas junto a cada agente (un Codex anterior, Codex
  Desktop u OpenCode Desktop encontrado, una dirección en este equipo que Latet deja como está, y
  las demás), adónde van las peticiones de cada agente o por qué Latet no puede ponerse delante, y
  las comprobaciones encima de la tabla estaban en inglés, fuera cual fuera el idioma elegido para
  el panel. Ahora están en su idioma, con los comandos que citan sin cambios y aún disponibles para
  copiar, cada uno una sola vez; el comando que actualiza un Codex anterior y el que añade una
  dirección en este equipo como destino ahora también se pueden copiar. `latet doctor` y
  `latet agents status` las siguen diciendo en inglés.

## 0.19.6 (2026-12-27)

Latet 0.19.6 corrige una importación rechazada entera: una regla de campo que reduciría la
protección ahora se deja fuera con lo que la reduciría, y el resto de la importación se añade.

- **Una importación ya no se rechaza entera por una sola regla de campo.** Una importación deja
  fuera lo que reduciría la protección y añade el resto. Una regla de campo que podía quitar un
  campo a una regla secreta o `EMAIL`, y reducir así la protección, solo se evaluaba junto con el
  resto de la importación: se rechazaba toda la importación, y con ella las reglas que solo añaden
  protección. En el panel, que evalúa una importación en los repositorios con un `latet.yaml` propio
  que Latet ha visto, era una regla de campo que allí podía quitar un campo a la regla secreta o
  `EMAIL` del archivo (un `contact` de otro tipo junto al `contact` de tipo `EMAIL` del archivo);
  con `latet rules import --project`, una que podía quitar un campo a una de tus reglas globales
  (`x.contact` junto a tu `contact` de tipo `EMAIL`). Ahora una regla así se deja fuera con lo que
  reduciría la protección, `--all` o *Aplicar también estas* también la aplica, y el resto se añade.
  Una importación cuyas adiciones solo reducen la protección juntas, o con demasiadas adiciones para
  encontrar las que la reducen por sí solas, se sigue rechazando ([exportación e
  importación](../concepts/export-import/)).

## 0.19.5 (2026-12-25)

Latet 0.19.5 trae dos correcciones sobre los dominios de las direcciones. Donde una regla más
estricta toma un campo de tipo `EMAIL`, el dominio de la dirección ya no sale en claro en otra parte
del texto, y cada dirección de una lista en un campo así lleva ahora consigo su dominio. Más formas
de una dirección llevan también consigo su dominio: en la consulta de un enlace, con la parte local
entre comillas, en una escritura con diacríticos combinantes y en un JSON escrito dentro de un texto
más largo.

- **El dominio de una dirección ya no sale en claro donde una regla más estricta toma un campo de
  tipo `EMAIL`, ni de una lista de direcciones.** Un campo de tipo `EMAIL` lleva consigo el dominio
  de su dirección: el dominio se enmascara dondequiera que aparezca. En un proyecto, de tu primera
  regla para un campo y la primera del `latet.yaml` del repositorio se aplica la más estricta; donde
  una de las dos daba al campo el tipo `EMAIL` y la otra, más estricta (suprimida, o un secreto), se
  aplicaba en su lugar, la dirección se enmascaraba como dice esa regla, y su dominio salía en claro
  en otra parte del texto, por ejemplo en una nota al lado. Con Latet Enterprise pasaba lo mismo con
  una regla más estricta de un `latet.yaml` sobre un campo de la empresa de tipo `EMAIL`. Y de una
  lista de direcciones en un campo de tipo `EMAIL`, separadas por comas, por `/` o por líneas, solo
  se enmascaraba el dominio de la última; sin `EMAIL` en `pii`, ni siquiera el de una dirección
  después de un nombre (`Ops desk <ops@acme.example>`). Ahora se enmascara también el dominio de
  cada dirección de un campo de tipo `EMAIL`, en el mismo texto y en los siguientes, contenga además
  lo que contenga el valor. Donde una regla más estricta toma un campo así, la tuya o la del
  `latet.yaml`, las direcciones que encuentra en él llevan consigo sus dominios igualmente, tengan
  los nombres que tengan las dos reglas (`contact`, `user.contact`, `cont*`, `*email*`), y esa regla
  conserva su tipo; lo mismo vale para las direcciones de un campo de la empresa de tipo `EMAIL`
  (Latet Enterprise), sea cual sea la regla que lo toma. Una regla con un asterisco o con un nombre
  más general (`contact` en lugar de `user.contact`) puede nombrar también otros campos, a los que
  ninguna regla da el tipo `EMAIL`: en ellos, una dirección que encuentra lleva consigo su dominio
  donde su última etiqueta es una de las que asigna un registro o que una empresa da a sus propios
  hosts (`.corp`, o `.mycorp` donde la dirección es todo el valor) ([Reglas de
  campo](../concepts/production-data/#reglas-de-campo)).
- **Más formas de una dirección llevan consigo su dominio.** Cada dirección de un campo de tipo
  `EMAIL` lleva consigo su dominio, tanto si le da ese tipo una regla tuya como si se lo da la del
  `latet.yaml` o la de tu empresa (Latet Enterprise, [reglas
  bloqueadas](../enterprise/locked-rules/)), sea cual sea la regla que toma el campo. Ahora lo hacen
  también en la cadena de consulta de un enlace (`?to=ops@acme.example`), con una parte local entre
  comillas, en un dominio de una escritura con diacríticos combinantes (devanagari, tailandés) y en
  un JSON escrito dentro de un texto más largo con sus escapes tal cual (`\n`). En los demás campos
  que puede nombrar una regla con un asterisco o con un nombre más general, una dirección lleva
  consigo su dominio también donde la dirección es todo el valor y la última etiqueta de su dominio
  es una de las que una empresa da a sus propios hosts (`acme.mycorp`). Si ninguna regla da al campo
  el tipo `EMAIL`, una versión (`node@20.11.1`), una rama (`origin@main`) o un archivo como
  `logo@retina.svg` o `getty@tty1.service` sigue sin llevar nada.

## 0.19.4 (2026-12-24)

Latet 0.19.4 trae dos correcciones. Un valor ficticio nuevo de un importe con decimales nunca
termina en solo ceros después del punto, así que un modelo ya no puede escribirlo como un número
entero que da a la herramienta el valor. Con Latet Enterprise, una dirección que una regla de campo
tuya encuentra en un campo de la empresa de tipo `EMAIL` lleva consigo su dominio, enmascarado
dondequiera que aparezca.

- **Un valor ficticio nuevo de un importe ya no termina en solo ceros después del punto.** Latet da
  a un número con decimales un valor ficticio con tantos decimales como él, elegidos al azar, así
  que cerca de 1 importe de cada 100 recibía un valor ficticio como `7613.00` para `4500.00`, o
  `8,866.00` para `1,382.00`, y 1 de cada 10 de los que tienen un solo decimal (`7695.0` para
  `4500.0`). Un modelo que escribía un valor así en una llamada a una herramienta sin sus ceros
  (`7613`) daba a la herramienta `4500`, un número entero de 4 cifras que solo se enmascara en la
  conversación a la que se le mostró, y un importe con decimales propios, como `4500.05`, dejaba a
  la herramienta el valor ficticio. Ahora un valor ficticio nuevo siempre tiene un decimal distinto
  de 0; un valor ficticio que Latet ya dio a un valor se queda como está ([números en una llamada a
  una herramienta](../concepts/restoring-answers/#números-en-una-llamada-a-una-herramienta)).
- **Una regla de campo tuya ya no deja en claro el dominio de una dirección de la empresa, con Latet
  Enterprise.** Con las [reglas bloqueadas](../enterprise/locked-rules/) de la empresa, un campo al
  que la empresa da el tipo `EMAIL` lleva consigo el dominio de su dirección: el dominio se
  enmascara dondequiera que aparezca. Si una regla de campo tuya tenía el nombre de ese campo, como
  `contact` de tipo `MYTYPE`, o podía nombrarlo primero, como `cont*`, la dirección se enmascaraba
  con tu tipo y su dominio salía en claro en otra parte del texto, por ejemplo en una nota al lado.
  Ahora una dirección que tu regla encuentra allí también lleva consigo su dominio, en este texto y
  en los siguientes, en los dos modos de excepción; tu regla conserva su tipo, y sus valores se
  enmascaran como dicen tus ajustes.

## 0.19.3 (2026-12-24)

Latet 0.19.3 trae dos correcciones. Con Latet Enterprise, una regla de campo tuya con el nombre de
un campo de la empresa ya no deja en claro los valores del campo con un tipo propio que tus
políticas dejan pasar. Una petición que solo nombra su carpeta ya no toma tus ajustes para esa
carpeta que deshacen lo que añade el `latet.yaml` del repositorio.

- **Una regla de campo tuya con el nombre de un campo de la empresa ya no lo deja en claro por su
  tipo, con Latet Enterprise.** Con las [reglas bloqueadas](../enterprise/locked-rules/) de la
  empresa y `exceptions: personal`, el valor por defecto, una regla de campo tuya con el nombre de
  una de la empresa se une a ella, y el campo se enmascara. Si tu regla daba al campo un tipo
  propio, como `ledger_code` de tipo `MYTYPE`, y tus políticas, las de un proyecto o un reconocedor
  tuyo dejaban pasar `MYTYPE`, los valores del campo salían en claro, también los de un campo que la
  empresa mantiene secreto. Ahora tu tipo se enmascara al menos tan estrictamente como el campo de
  la empresa, como ya ocurría con una regla tuya que puede nombrar el campo primero, como
  `customer.*`: tampoco un término o un reconocedor tuyo de ese tipo deja ya en claro lo que
  encuentra. Con `exceptions: company` no cambia nada: el campo ya se enmascaraba.
- **Una carpeta que solo se nombra en la petición ya no toma tus ajustes que deshacen el
  `latet.yaml` de su repositorio.** Una petición que solo nombra su carpeta, con la cabecera
  `x-latet-project` o con la carpeta de trabajo que Codex, OpenCode y Gemini CLI escriben en sus
  peticiones, recibe las reglas del [proyecto](../concepts/projects/) que añaden protección, nunca
  sus relajaciones. Tus ajustes para una carpeta que deshacían lo que su `latet.yaml` añade, como
  `profile: balanced` donde el archivo pone `profile: max`, no bajaban nada respecto a tus reglas
  globales, y no se tomaban como una relajación: una petición así los recibía, y una dirección IP
  privada que el perfil del archivo enmascara salía en claro. Ahora se evalúan respecto a tus reglas
  globales junto con las del archivo, y una petición así recibe las reglas del archivo. No salió en
  claro nada que solo tus reglas globales enmascaren, y un agente vinculado a la carpeta, por el
  plugin o iniciado por Latet en ella, sigue recibiendo tus ajustes enteros.

## 0.19.2 (2026-12-22)

Latet 0.19.2 trae correcciones que se dejaron aparte mientras se preparaban la 0.19.0 y la 0.19.1.
Con el modo de datos estricto, un número con miles de decimales en lo que lee un agente ya no detiene
a Latet durante segundos. Un cambio de tus reglas de campo o de tus políticas que reducía la
protección que da el `latet.yaml` de un repositorio, al mover tus reglas en un repositorio cuyo
`latet.yaml` pone su tipo en `redact` o al dejar fuera de uso una regla del archivo para secretos o
direcciones, se aplicaba sin preguntar: ahora espera tu aprobación. Un cambio de tus reglas de campo
hecho con un comando, como lo hace un agente, ahora se evalúa en cada repositorio que Latet recuerda,
no solo en aquellos a los que una conversación llegó desde el arranque del daemon. Añadir reglas de
campo encima de una lista larga, u ordenarla, ya no espera tu aprobación cuando no enmascara menos
ningún campo, mientras que un cambio que mueve muchas reglas por delante de muchas otras sigue
esperándola sin compararse. En un servidor, cada marca de un valor devuelto ahora se escribe una sola
vez, y no dos; las tablas no cambian, y las instancias se sustituyen una a una ([Operación del
servidor](../concepts/server-operations/#actualizar-y-añadir-instancias)).

- **Un número con miles de decimales ya no detiene a Latet.** Con el modo de datos estricto, un
  número con miles de decimales en lo que lee un agente, como una página, un archivo o la respuesta
  de una herramienta, detenía a Latet durante segundos y ocupaba cientos de MB mientras se preparaba
  para comprobar los valores ficticios que quedan en las respuestas de la conversación. Un número de
  16.000 decimales tardaba 7,1 s y ocupaba 500 MB, y ahora tarda unos 20 ms y ocupa menos de 1 MB.
  Con un número de 3000 decimales en la conversación, una parte de una respuesta llena de números
  tardaba hasta 25 veces más en comprobarse, y ahora tarda más o menos lo mismo que sin él; una
  restauración comprobada de la API para aplicaciones con ese número en el `shown` de la restauración
  tardaba 230 ms, y ahora unos 8 ms. Las respuestas se comprueban como antes, y se informa de los
  mismos puntos. Ningún valor salió en claro por ello: solo cambian el tiempo y la memoria.
- **Un cambio que mueve tus reglas de campo en un repositorio cuyo `latet.yaml` pone su tipo en
  `redact` espera tu aprobación.** En un repositorio cuyo `latet.yaml` pone un tipo en `redact` y
  tiene una regla de campo propia, un campo sigue la más estricta entre tu regla y la del archivo,
  la tuya cuando son igual de estrictas. Un cambio que movía una de tus reglas de ese tipo debajo de
  otra de tus reglas con una política menos estricta, como `*` encima de tu regla `iban` de tipo
  `IBAN` donde el archivo pone `IBAN` en `redact` y tiene su propia regla `iban`, convertía
  `[REDACTED:IBAN]` en un valor ficticio en ese repositorio, y se aplicaba sin preguntar: tus reglas
  se comparaban como una sola lista con las del archivo, cuya regla del mismo nombre ocultaba la
  tuya. Ahora tus reglas se comparan aparte de las del archivo, y un cambio así espera tu
  aprobación, con el motivo `field rules: changed or removed` para ese proyecto. Ningún valor salió
  en claro: el valor seguía enmascarado, como un valor ficticio en lugar de `[REDACTED:IBAN]`. Donde
  una regla del archivo mantiene el campo igual de estricto, el cambio espera tu aprobación de todos
  modos, aunque allí no reduce nada. Las reglas propias del archivo también se comparan aparte de
  las tuyas: donde tus ajustes para ese proyecto ponen `IBAN` en `allow`, lo que deja de lado la
  regla `iban` de tipo `IBAN` del archivo para que se aplique su regla `*` que hace secretos los
  valores, un cambio que ya no ponía `IBAN` en `allow` convertía el valor en un simple valor
  ficticio en lugar de un secreto, y se aplicaba sin preguntar donde tenías una regla `*` propia.
  Ahora también espera tu aprobación.
- **Añadir reglas de campo encima de una lista larga, u ordenarla, ya no espera tu aprobación
  cuando no enmascara menos ningún campo.** Desde la 0.19.0 un cambio que pone las reglas de campo
  en otro orden se compara par por par: cada regla colocada encima de otra que puede nombrar el
  mismo campo. Hasta la 0.19.1 cada regla colocada encima de otra contaba como un par, pudieran las
  dos nombrar el mismo campo o no, y por encima de 20.000 pares el cambio esperaba tu aprobación sin
  compararse: añadir 41 reglas encima de una lista de 500, u 11 encima de una lista de 2000, ordenar
  500 reglas por nombre o invertir una lista de más de 200 reglas que enmascaran esperaba tu
  aprobación con el motivo `field rules: changed or removed` aunque no enmascaraba menos ningún
  campo. Ahora solo cuentan las reglas que pueden nombrar el mismo campo, y un cambio así se aplica
  enseguida, también una lista invertida de hasta unas 450 reglas. Una regla añadida encima de ellas
  que enmascara menos un campo, como `*` con `mask: false`, sigue esperando tu aprobación. Un cambio
  que mueve muchas reglas por delante de muchas otras, como una lista de 2000 reglas que enmascaran,
  ordenada por nombre, o de unas 450 o más invertida, sigue esperando tu aprobación sin compararse.
  Una lista invertida de reglas que dejan los valores en claro (`mask: false`) se aplica como antes
  hasta unas 6300 reglas; una más larga ahora espera tu aprobación enseguida, donde antes se
  aplicaba tras hasta más de un segundo de comparación (1,2 s para 60.000 reglas, ahora unos 25 ms).
- **Un servidor escribe una sola vez la marca de cada valor devuelto.** En un servidor, escribir en
  PostgreSQL las marcas de los 200 nuevos valores devueltos de una respuesta tarda unos 25 ms, unos
  6 ms menos que antes en el mismo equipo (31 ms): cada marca se escribía y luego se volvía a
  escribir con el número por el que las demás instancias la leen, y ahora se escribe una sola vez,
  con ese número. Las demás instancias leen las marcas como antes.
- **Un cambio de tus reglas de campo o de tus políticas que deja fuera de uso una regla de un
  repositorio para secretos o direcciones espera tu aprobación.** En un repositorio cuyo
  `latet.yaml` tiene reglas de campo propias, un campo sigue la más estricta entre tu regla y la del
  archivo, la tuya cuando son igual de estrictas. Una regla tuya igual de estricta o más estricta le
  quitaba el campo a la regla del archivo, y el cambio se aplicaba sin preguntar, también donde la
  regla del archivo hace secretos los valores y la tuya no, o es de tipo `EMAIL` y la tuya de otro
  tipo. Donde el archivo da a `customer.*` el tipo `EMAIL` y tú añades `*notes` de tipo `CUSTOMER`,
  ambos enmascarados, el campo `customer.notes` seguía tu regla: su valor quedaba enmascarado, como
  un valor ficticio de otro tipo, pero el dominio de una dirección que contenía, que una regla de
  tipo `EMAIL` enmascara también dondequiera que aparezca, quedaba en claro en el resto del texto
  con el perfil `secrets`, que no encuentra direcciones por sí mismo. Lo mismo pasaba con una regla
  tuya que dejaba `*.email` en claro convertida en secreto, que entonces superaba la regla `email`
  de tipo `EMAIL` del archivo, y con una política tuya hecha más estricta de modo que una regla del
  archivo superaba a una tuya que hace secretos los valores. Un cambio así ahora espera tu
  aprobación, con el motivo `field rules: changed or removed` para ese proyecto. Donde Latet no
  puede saber si las dos reglas se aplican a un mismo campo, como con dos nombres con asterisco, el
  cambio espera tu aprobación de todos modos, como uno que mueve muchísimas reglas tuyas más allá de
  tales reglas del archivo.
- **Un cambio de tus reglas de campo hecho con un comando se evalúa en cada repositorio que Latet
  recuerda.** Un cambio solo de tus reglas de campo, hecho con `latet config` o `latet reload`, los
  comandos que usa un agente, se evaluaba solo en los repositorios a los que una conversación había
  llegado desde el arranque del daemon, no en los demás repositorios con un `latet.yaml` propio que
  Latet recuerda. Donde reducía la protección solo en uno de ellos, se aplicaba sin preguntar, y ese
  repositorio lo seguía en cuanto una conversación llegaba a él. Así pasaba con un cambio que mueve
  tus reglas de campo en un repositorio cuyo `latet.yaml` pone su tipo en `redact`, o que deja fuera
  de uso una regla de un repositorio para secretos o direcciones (ambos más arriba), y, desde la
  0.19.0, con una regla tuya que se queda sin tipo, como `acct` de tipo `IBAN` en un repositorio
  cuyo `latet.yaml` pone `IBAN` en `redact`, donde el valor pasaba a ser un valor ficticio en lugar
  de `[REDACTED:IBAN]`. Un cambio así ahora se evalúa en cada repositorio que Latet recuerda, y
  espera tu aprobación como cuando lo guardas en el panel; un arranque que lo encuentra en
  `config.yaml` también lo evalúa allí. Mientras uno de esos repositorios no se pueda leer,
  `latet reload` no cambia nada y lo dice, como con un cambio de tus políticas.
- **Actualización.** En un servidor las tablas no cambian: sustituye las instancias una a una.
  Mientras una instancia de la 0.19.0 o la 0.19.1 sigue en marcha junto a una de esta versión, las
  dos pueden marcar el mismo valor devuelto en el mismo momento, y PostgreSQL interrumpe entonces
  una de las dos escrituras tras alrededor de un segundo (su `deadlock_timeout`). Donde interrumpe
  la de esta versión, la marca se intenta una vez más y la respuesta vuelve con alrededor de un
  segundo de retraso; donde interrumpe la de la instancia más antigua, esa instancia rechaza su
  respuesta (503). Cuando todas las instancias ejecutan esta versión, esto ya no ocurre.

## 0.19.1 (2026-12-21)

Latet 0.19.1 acelera la lectura que añadió la 0.19.0, con la que Latet busca en cada petición los
valores que devolvió. Salen los mismos bytes que con la 0.19.0: cada petición se enmascara, y cada
respuesta se restaura, exactamente como antes. Las tablas de un servidor no cambian ([Operación del
servidor](../concepts/server-operations/#actualizar-y-añadir-instancias)).

- **Lo que es más rápido.** Medido en un solo equipo frente a la 0.19.0, junto a 100.000 valores
  devueltos, como mediana de tres ejecuciones. Con el modo de datos estricto activado, el último
  paso del enmascaramiento lee el resultado de una herramienta de 1,1 MB con 24.000 números en
  37,5 ms, donde la 0.19.0 tardaba 45,8; un historial de 1400 llamadas tarda de un 6 a un 9 % menos
  en enmascararse la primera vez (10,0 s frente a 11,0), y de un 9 a un 13 % menos cuando se vuelve
  a enviar con dos turnos más (1,37 s frente a 1,57). Marcar los 200 valores de una respuesta en un
  equipo, en una caja fuerte que ya marcó 100.000, tarda 5,4 ms, donde tardaba 6,6. Con el modo de
  datos estricto desactivado, el resultado de 1,1 MB (enviado una vez o de nuevo, en una
  conversación a la que no se mostró ningún valor que el modo de datos estricto enmascara) y una
  respuesta en streaming tardan alrededor de un 2 % menos que con la 0.19.0, y el historial enviado
  de nuevo más o menos lo mismo.
- **Lo que es más lento que con la 0.19.0.** En un servidor, escribir en PostgreSQL las marcas de
  los 200 valores de una respuesta tarda unos 33 ms, donde la 0.19.0 tardaba 30 en el mismo equipo:
  el código de Latet para esa escritura es el mismo que en la 0.19.0, no se encontró la causa, y
  sigue por debajo de los 50 ms que Latet le permite. En un servidor, una vez que a una conversación
  se le mostró un valor que el modo de datos estricto enmascara, Latet vuelve ahora a anotar ese
  hecho en Valkey con cada texto que muestra a la conversación entradas nuevas para ella, para que
  todas las instancias lo sigan sabiendo si Valkey perdió la conversación entretanto. Para una
  conversación que tiene 8000 entradas en Valkey, lo máximo que Valkey guarda de una conversación,
  esto cuesta, por cada uno de esos textos, unos 0,7 ms más que con la 0.19.0. Por último, dos
  medidas salen de un 1 a un 4 % más lentas que con la 0.19.0, dentro del ruido de este equipo: con
  el modo de datos estricto desactivado, un historial de 1400 llamadas enmascarado la primera vez, y
  un resultado de 1,1 MB enviado de nuevo una vez que a la conversación se le mostró un valor que el
  modo de datos estricto enmascara.
- **Lo que sigue siendo más lento que con la 0.18.2,** que no busca los valores devueltos. Con el
  modo de datos estricto desactivado, en una conversación a la que no se mostró ningún valor que el
  modo de datos estricto enmascara, una petición tarda de 1,05 a 1,20 veces lo que tardaba con la
  0.18.2, donde Latet aspira a 1,05 como máximo: el historial de 1400 llamadas 1,06 veces la primera
  vez y 1,14 veces enviado de nuevo, el resultado de 1,1 MB algo más de 1,05 veces, y 1,20 veces
  enviado de nuevo. Una respuesta en streaming a través de la puerta de enlace tarda 1,10 veces más,
  donde Latet aspira a 1,05. Con el modo de datos estricto activado, el historial tarda 1,125 veces
  más la primera vez, donde Latet aspira a 1,1. En Claude Code, el plugin restaura una respuesta en
  el tiempo que tardaba con la 0.18.2.
- **Más memoria en un equipo.** La base de datos SQLite de la caja fuerte guarda ahora hasta 32 MiB
  de sus páginas en memoria, donde guardaba los 2 MB aproximados que SQLite guarda por defecto, para
  que el marcado de los valores de una respuesta encuentre en memoria las páginas que escribe. Un
  daemon tiene una sola conexión con su caja fuerte, así que puede ocupar hasta 32 MiB más de
  memoria. Un daemon lleva además un registro de hasta 60.000 textos en los que el último paso del
  enmascaramiento no escribió ningún valor ficticio, con los valores marcados que encontró en ellos,
  para que un texto así no tenga que volver a leerse entero una vez que a su conversación se le
  mostraron más valores: según el cálculo del propio Latet, ese registro ocupa hasta unos 46 MB, más
  120 bytes por cada valor marcado encontrado. Las cajas fuertes de un servidor están en PostgreSQL
  y no cambian. Las lecturas de 100.000 valores marcados siguen ocupando unos 18 MB.
- **Lo que Latet lee por adelantado ocupa 64 MiB como máximo.** En un equipo, mientras el modelo
  responde, Latet lee los textos que la siguiente petición de la conversación volverá a enviar. Los
  que esperan a leerse así ocupan ahora 64 MiB de memoria como máximo: por encima, los más antiguos
  se leen cuando llegan sus peticiones. Un texto de más de 1 MiB se lee siempre cuando llega su
  petición, porque, leído por adelantado, retrasaría el enmascaramiento de las demás peticiones. En
  ambos casos la petición sale con los mismos bytes.
- **Un texto escrito a propósito para muchos valores marcados ya no retiene el enmascaramiento
  durante segundos.** Donde una caja fuerte marcó muchos valores del tipo [el
  resto](../concepts/production-data/#una-vez-devuelto-un-valor) (palabras, fechas, códigos cortos)
  que empiezan por la misma palabra, un texto de 2 MB escrito a propósito para ellos mantenía
  ocupado el enmascaramiento de Latet de 2,6 a 23 s con la 0.19.0, y las demás peticiones esperaban
  detrás. Un texto así tarda ahora menos de un segundo.

## 0.19.0 (2026-12-19)

Latet 0.19.0 da a una herramienta el número real donde el modelo escribió un valor ficticio como
número en una llamada a una herramienta, e impide que un valor devuelto salga en claro cuando vuelve
en otro texto. En un servidor las tablas cambian: lee **Actualización** al final de esta lista antes
de actualizar uno.

- **Un valor devuelto sigue enmascarado donde vuelve.** El modo de datos estricto enmascara un valor
  en su tabla, en su documento JSON o en sus pares `key=value`, y Latet devuelve el valor real a su
  sitio cuando el modelo escribe su valor ficticio en una respuesta o en una llamada a una
  herramienta. Hasta la 0.18.2, Latet reconocía un valor así solo en el texto exacto que había
  restaurado: salía en claro con una petición posterior cada vez que volvía de otra forma, como en
  la respuesta del modelo con una línea que añadió el agente, en un argumento con un espacio de más,
  en el mismo historial después de reiniciar el daemon, en una respuesta interrumpida y luego
  seguida, en el resumen de una compactación, en el prompt de un subagente, en un prompt de sistema
  o en un archivo de memoria, en un archivo que el agente escribió y volvió a leer, o en una
  herramienta que lo repite en prosa; en un servidor, también en una respuesta que no se devolvió
  dentro de la hora. Ahora Latet marca cada valor que devuelve, antes de que la respuesta que lo
  contiene llegue al agente, y busca los valores marcados como último paso del enmascaramiento de
  cada petición, en un proyecto que usa el modo de datos estricto, reglas de campo, o archivos y
  direcciones web que cuentan como datos, y en una conversación a la que se le mostró uno de sus
  valores: un código o una frase (`AFT-8659-3438`, `HIV positive, refused the treatment`)
  dondequiera que vuelvan, también en archivos y resultados web; un importe donde lo escribe el
  modelo, y donde lo repite una herramienta en una conversación a la que se le mostró; un número
  entero de 4 cifras, una palabra o una fecha donde los escribe el modelo en una conversación así.
  Lo mismo vale para los valores de una regla de campo que enmascara, y de los archivos y
  direcciones web que cuentan como datos. Los números de teléfono y de tarjeta devueltos como cifras
  solas se buscan en todos los proyectos. Lo que sigue saliendo en claro: cualquier otro valor
  devuelto, en un proyecto sin modo de datos estricto, reglas de campo, ni archivos y direcciones
  web que cuenten como datos, en una conversación a la que no se le mostró ninguno de sus valores;
  un importe que escribes tú, y el mismo importe después de él; un importe o un número entero en un
  archivo leído en otra conversación; una palabra o una fecha que repite una herramienta; un valor
  que una herramienta cambió, como un total; y los demás casos de [lo que queda en
  claro](../concepts/production-data/#lo-que-queda-en-claro). Consulta [Una vez devuelto un
  valor](../concepts/production-data/#una-vez-devuelto-un-valor).
- **El número real en una llamada a una herramienta.** Un valor ficticio que el modelo escribe como
  número JSON en una llamada vuelve como el valor, así que la herramienta recibe `4500.0` donde el
  modelo escribió `2145.1`. Desde la 0.18.0 un número así se quedaba como el valor ficticio y se
  informaba de él. Vuelve cuando está escrito de forma simple con el signo del valor ficticio, tiene
  al menos 4 cifras, conserva su valor en un programa que lee los números como double, y no necesita
  más decimales de los que escribió el modelo; cualquier otro se queda como el valor ficticio y se
  informa de él, como un número cortado (`2145`), uno de 3 cifras, o un número de tarjeta de 19
  cifras. En todos los protocolos, en streaming o enteros, a través de la puerta de enlace, y en
  Claude Code con el plugin; no donde a la API de Gemini se le piden los argumentos en streaming por
  partes, ni para los agentes a los que sirve el token de una clave de API; ahí un número de
  teléfono o de tarjeta que una herramienta repite como cifras solas se queda como lo escribió la
  herramienta. Un importe del modo de datos estricto escrito con otros separadores en la cadena de
  una llamada vuelve ahora en cualquier turno de la conversación, no solo en el turno que lo mostró.
  Consulta [Números en una llamada a una
  herramienta](../concepts/restoring-answers/#números-en-una-llamada-a-una-herramienta).
- **Claude Code: el plugin también devuelve los números a su sitio.** Se comprobó que Claude Code
  2.1.350 conserva una llamada tal como la escribió el modelo y devuelve esa, nunca el número que
  recibió la herramienta: en vivo, con `--resume` y `--continue`, en la petición de una compactación,
  en un subagente y en la transcripción. Así que el hook del plugin escribe en la entrada de la
  herramienta los números que el daemon devuelve a su sitio, y comprueba en cada turno que cada copia
  de una llamada así siga conteniendo el número del modelo: una que contiene otro detiene la petición,
  con un mensaje que dice que empieces una conversación nueva con `/clear`, y el hook no devuelve
  ningún número más durante el resto de esa sesión. Latet comprueba así cada día la versión más
  reciente de Claude Code. El plugin devuelve los números solo con un daemon 0.19.0 o posterior, y
  una sesión de Claude Code que quedó abierta durante la actualización conserva el plugin con el que
  arrancó: reiníciala. Una llamada cuya entrada contiene, como número JSON, 16 cifras que se leen como
  un número de tarjeta detiene ahora la petición, también en la pestaña Code de Claude Desktop; en
  una cadena, cifras así pasan como antes. Lo que el hook no ve, y lo que la comprobación diaria no
  ejecuta, está en [En Claude
  Code](../concepts/restoring-answers/#números-en-una-llamada-a-una-herramienta).
- **Una petición que el plugin detiene dice por qué en la conversación.** Cuando el plugin de Claude
  Code detiene una petición (un camino que rodea Latet, una copia de una llamada a una herramienta
  que contiene otro número, un valor en claro, una conversación de antes de Latet, un servidor de
  Latet que falló o rechazó, un daemon que no respondió), su mensaje es ahora también el texto del
  turno: `claude -p` lo imprime, y `--output-format json` lo pone en `result`, donde antes una
  ejecución así no imprimía nada. La ejecución sigue terminando con `0`, así que un script reconoce
  una petición detenida por su mensaje. La conversación guarda el mensaje como respuesta del turno,
  y una petición posterior lo envía con el historial: no nombra ningún valor.
- **Un texto ya enviado cuenta como enviado solo a su proveedor.** Un texto tuyo o de una
  herramienta que una conversación ya envió sale como salió, para que la caché del proveedor se
  mantenga. Lo que Latet guardaba de él no nombraba ningún proveedor: una sesión que pasó de un modelo
  local a uno en la nube enviaba al proveedor en la nube, en claro, un valor que Latet había aprendido
  entretanto, de cualquier tipo que no sea un secreto. El registro nombra ahora el proveedor: a través
  de la puerta de enlace, un texto así se vuelve a enmascarar para otro proveedor, y en Claude Code
  una conversación retomada con otra URL base se detiene hasta `/clear`, como dicen sus mensajes.
  Amazon Bedrock y Google Vertex cuentan cada uno como un solo proveedor, sea cual sea la región, la
  cuenta o el proyecto.
- **El nuevo valor ficticio de un número nunca parece uno que se escribe por sí solo.** Un número del
  modo de datos estricto o de una regla de campo recibe un valor ficticio que, leído como número,
  nunca es un múltiplo de 100, una potencia de 2, un año de 1900 a 2100 o un puerto conocido (`2000`,
  `8080.0`): un `"limit": 2000` o un `"port": 8080` propios del modelo nunca se toman entonces por un
  valor ficticio ni se sustituyen por un valor. De los 9000 números enteros de 4 cifras, quedan 8591
  como valores ficticios. Los valores ficticios sacados antes se quedan como están.
- **Lo que Latet guarda de las respuestas del modelo.** Latet recuerda los textos del modelo que
  restauró, para que el modelo reciba de vuelta lo que escribió, y ahora con ellos los valores
  restaurados en cada uno, que se muestran a una conversación nueva que envía un texto así, para que
  sus valores ficticios sigan volviendo; y, por un hash con clave, cada línea de al menos 16
  caracteres que contenía un valor devuelto. En un servidor duran una semana desde su último uso (en
  la 0.18 los textos del modelo duraban una hora), dentro de 32 MiB cada uno por identidad
  ([dimensionar Valkey](../concepts/server-operations/#dimensionar-valkey)).
- **Olvidar quita también la marca del valor**, con los registros de los textos del modelo y de las
  líneas que lo nombraban: no se conserva nada del valor. Una conversación que sigue puede volver a
  enviarlo, así que empieza una nueva ([Caja fuerte](../dashboard/#caja-fuerte)). Para los agentes a
  los que sirve el token de una clave de API, una respuesta del modelo que nombraba el valor se lee
  entonces como un texto nuevo ([qué se quita](../applications/forget/#qué-se-quita)).
- **La API para aplicaciones no marca nada.** Una aplicación tiene los dos textos: devuelve al modelo
  los textos enmascarados y sus propias respuestas, nunca las restauradas ([enmascarado dos veces,
  restaurado dos veces](../applications/#enmascarado-dos-veces-restaurado-dos-veces)). Los agentes a
  los que el token de una clave de API sirve a través de la puerta de enlace funcionan como en la
  0.18: no se marca nada de lo que se les devuelve, y no se devuelve ningún número a su sitio en sus
  llamadas.
- **Lo que cuesta.** Latet lee cada texto que envía una vez más, en busca de los valores que
  devolvió. Medido frente a la 0.18.1, junto a 100.000 valores devueltos: con el modo de datos
  estricto activado, esa lectura tarda unos 48 ms en el resultado de una herramienta de 1,1 MB con
  24.000 números, y un historial de 1400 llamadas tarda 1,27 veces más en enmascararse la primera
  vez (13,4 s frente a 10,6); con el modo de datos estricto desactivado, el historial tarda de 1,08
  a 1,17 veces más la primera vez, y el resultado de 1,04 a 1,17. En un equipo, la petición
  siguiente de una conversación, que Latet lee mientras el modelo responde a la anterior, tarda de
  1,03 a 1,04 veces más, y unos 30 ms más para un resultado de 1,1 MB una vez que a la conversación
  se le mostró un valor que el modo de datos estricto enmascara. Una conversación retomada de 200
  llamadas, junto a 3000 valores devueltos, tarda de 1,12 a 1,16 veces más en su primera petición
  (de 1,20 a 1,33 una vez que a la conversación se le mostró un valor que el modo de datos estricto
  enmascara), y una respuesta en streaming unas 1,15 veces más, por los números de sus llamadas.
  Marcar los 200 valores de una respuesta tarda unos 4 ms en un equipo (7 ms en una caja fuerte que
  ya marcó 100.000) y 34 ms en un servidor con PostgreSQL; las lecturas de 100.000 valores marcados
  ocupan unos 18 MB de memoria. La salida JSON de una herramienta que el modo de datos estricto o
  una regla de campo enmascara sale ahora tal como la escribió la herramienta, con sus espacios y
  saltos de línea, en lugar de compacta, para que salga igual antes y después de que Latet devuelva
  un valor, y la caché del proveedor se mantenga: una salida con sangría de 1,64 MB sale con
  1,65 MB, donde escrita compacta salía con 1,03 MB, aproximadamente un 60 % más de tokens.
- **Actualización.** Empieza una conversación nueva donde Latet devolvió valores del modo de datos
  estricto antes de la actualización: no tienen marca, y una conversación que sigue puede enviarlos en
  claro. Vuelve a iniciar también Claude Code: una sesión que quedó abierta conserva el plugin con
  el que se inició, que no marca nada de lo que el texto de una respuesta te muestra en pantalla. En
  un equipo la caja fuerte solo gana una tabla, y `latet upgrade --to` vuelve a la 0.18
  como antes: un valor olvidado allí pierde también su marca. En un servidor
  las tablas cambian (migración 022): haz una copia de la base de datos con
  `pg_dump`, detén todas las instancias, ejecuta `latet server migrate` una vez con la 0.19.0 y
  vuelve a arrancarlas todas con ella; un servidor vuelve a la 0.18 solo desde esa copia. Lo que la
  0.18 guardaba de los textos que envió una conversación no nombra ningún proveedor y se lee como nada
  enviado: a través de la puerta de enlace un texto así se vuelve a enmascarar, y en Claude Code a
  través de la puerta de enlace del servidor, una conversación cuyo historial contiene un valor que
  Latet aprendió después del envío del texto se detiene una vez, hasta `/clear`. Consulta [Operación
  del servidor](../concepts/server-operations/#actualizar-y-añadir-instancias).
- **Una conversación detenida por su historial.** El mensaje que muestra Claude Code, y el del panel,
  nombran ahora entre las causas una conversación retomada con otra URL base.
- **Un cambio que pone las reglas de campo en otro orden espera tu aprobación cuando enmascara
  menos un campo.** Latet enmascara un campo según la primera de tus reglas de campo cuyo nombre
  coincide con el campo, con su nombre entero o con su última parte: con `customer.*` encima de
  `notes`, el campo `customer.notes` sigue a `customer.*`. Hasta la 0.18.2 un cambio solo se
  comparaba con la primera regla de cada nombre, así que una regla movida encima de otra que nombra
  el mismo campo se aplicaba enseguida, incluso cuando los valores de ese campo salían luego en
  claro (un tipo cuya política es `allow`, o `mask: false`), ya no se enmascaraban como un secreto
  o se enmascaraban con una política menos estricta. Una regla añadida encima de la otra también se
  aplicaba enseguida cuando ya no los enmascaraba como un secreto, o los enmascaraba con una
  política menos estricta (una que los dejaba en claro ya esperaba tu aprobación). Ahora un cambio
  así espera tu aprobación, con el motivo `field rules: changed or removed`, como cualquier otro
  cambio que reduce la protección.
- **Una regla de campo que solo pasa a ser secreta ya no espera aprobación.** Hasta la 0.18.2, un
  cambio que hace secreta una regla de campo de un tipo cuya política es `allow`, sin cambiar nada
  más en ella, se tomaba por uno que deja más en claro, y esperaba aprobación. Con Latet Enterprise,
  el mínimo de la empresa hace secreta una regla así donde puede nombrar uno de los campos secretos
  de la empresa. De lo que tus políticas enmascaran, la regla no deja nada más en claro, y el cambio
  ahora se aplica enseguida.

## 0.18.2 (2026-12-17)

Latet 0.18.2 corrige dos maneras en que un valor podía llegar en claro al proveedor. Las tablas de un
servidor no cambian ([Operación del
servidor](../concepts/server-operations/#actualizar-y-añadir-instancias)).

- **Un valor tras una clave que nombra una regla de campo se lee, se escriba como se escriba.** Un par
  `key=value` solo se leía en una serie de dos o más en una línea, y la comprobación final leía los
  pares de la misma manera: la salida de una herramienta que solo contenía `pin=580274`, con una regla
  que hace secreto `pin`, salía en claro. Una clave que nombra una de tus reglas de campo, secreta o
  enmascarada, se lee ahora también aislada, y en las otras maneras de escribir un valor tras una
  clave, como `pin = 580274`, `--pin 580274`, `pin: 580274` al principio de una línea,
  `os.environ["PIN"] = "580274"`, `<pin>580274</pin>` o JSON escrito dentro de una cadena; la
  comprobación final lee las mismas formas. En un texto de más de 2.000.000 de caracteres también se
  buscan estas claves. Con una regla secreta, el código que usa el nombre del campo puede leerse como
  su valor, como `string;` en la línea `password: string;`: la página explica cómo evitarlo. Consulta
  [Reglas de campo](../concepts/production-data/#reglas-de-campo). Informado por
  [@FusionOfFleshAndBone](https://github.com/FusionOfFleshAndBone).
- **Claude Code: el resumen de una compactación se enmascara.** Desde Claude Code 2.1.350, el resumen
  que deja una compactación termina con la ruta de la transcripción de la sesión, que contiene tu
  nombre de usuario en el ordenador. El plugin dejaba pasar ese resumen tal cual, como texto del
  modelo: la comprobación final del daemon detenía entonces el turno que sigue a `/compact` (en una
  sesión interactiva, cada turno siguiente hasta `/clear`), y una segunda compactación, que envía el
  historial en una petición propia, enviaba el nombre de usuario en claro al proveedor. El plugin
  enmascara ahora el resumen como enmascara el resto de una petición, y lo retiene cuando el daemon no
  puede enmascararlo.

## 0.18.1 (2026-12-14)

Latet 0.18.1 hace que Codex vuelva a funcionar desde la 0.174, y corrige lo que añadió la 0.18.0: la
comprobación de los valores ficticios que quedan en una respuesta, y lo que guarda una aprobación de la
empresa. Las tablas de un servidor no cambian
([Operación del servidor](../concepts/server-operations/#actualizar-y-añadir-instancias)).

- **Codex vuelve a funcionar a través de Latet desde la 0.174.** Latet rechazaba cada pregunta que Codex
  enviaba a un modelo desde la 0.174.0, la versión del 04/12/2026, por dos cabeceras que no conocía:
  `x-codex-exclude` y `x-codex-exclude-stream-fields`, con las que Codex pide al proveedor que deje
  algunos campos fuera de su respuesta. Ahora Latet quita las dos, y las cuenta en el panel como las
  demás cabeceras que quita: así el proveedor envía la respuesta entera, la que Latet lee y comprueba.
- **Un elemento de una respuesta sin ID se comprueba como los demás.** En la API Responses, la de Codex,
  un proveedor da un ID a cada elemento de su respuesta, un mensaje o una llamada a una herramienta.
  Algunos proveedores compatibles con OpenAI no dan ninguno, o dan uno vacío, y Latet no distinguía dos
  elementos así: tras uno enviado por partes, uno enviado entero salía sin comprobar, igual que un
  mensaje dado solo al final de la respuesta. No se informaba de un punto de ese elemento donde puede
  quedar un valor ficticio, y con `leftovers: hold` una llamada a una herramienta con un punto así
  llegaba al agente, y solo después fallaba la respuesta. Lo que podía quedar era un valor ficticio, es
  decir, un valor equivocado, nunca uno real. Latet distingue ahora estos elementos por su lugar en la
  respuesta y por lo que dicen. Con `hold`, en una conversación que contiene un valor ficticio, un
  elemento de una respuesta en streaming sin ID ni lugar (`output_index`) detiene la respuesta, porque
  Latet no puede comprobarlo: con un proveedor que no da ninguno de los dos se detiene cada respuesta
  así, y la regla que conviene es `report`. Ahora se comprueban también los argumentos que una llamada a
  una herramienta da enteros al final cuando difieren de los enviados por partes, con ID o sin él: antes
  salían sin comprobar. Consulta [Retener una llamada a una
  herramienta](../concepts/restoring-answers/#retener-una-llamada-a-una-herramienta).
- **Codex por WebSocket: los turnos que fallan o se retienen.** Un turno que fallaba en medio de los
  argumentos de una llamada a una herramienta pasaba por limpio, aunque Latet no podía comprobar esos
  argumentos cortados: con `leftovers: report`, el valor predeterminado, ahora se informa de él como
  `not-checked`. Ninguno de esos argumentos había llegado al agente, porque Latet los retiene hasta que
  están completos. El turno siguiente de la misma conexión podía entonces detenerse al final, por la
  llamada que el turno fallido había dejado abierta: ahora nada de un turno fallido pasa al siguiente.
  Un turno que `leftovers: hold` detenía en su último evento contaba como dos intercambios en las
  métricas de un servidor (`latet_agent_exchanges_total`); ahora cuenta como uno.
- **El panel nombra los dos motivos por los que una respuesta aún no se podía comprobar.** La tarjeta de
  una respuesta detenida por eso nombraba solo una actualización, mientras un servidor aún crea las
  claves de su caja fuerte. Ahora nombra también la base de datos de la caja fuerte que no responde, y
  dice cuándo sirve intentarlo de nuevo.
- **Lo que guarda una aprobación ya no dice cuántas personas enviaron la parte, con Latet Enterprise.**
  Desde la 0.18.0 una aprobación de la empresa guarda, sellado, lo que su decisión examinó, y la
  longitud del texto sellado decía a quien puede leer la base de datos cuántas personas, más o menos,
  habían enviado la parte nueva. Ahora todas ocupan el mismo tamaño, 256 KiB: unos 134 MiB para 512
  aprobaciones, el máximo en vigor a la vez en una empresa (una terminada o revocada ocupa su espacio 30
  días más). Una aprobación concedida por la 0.18.0 funciona como antes, y toma ese tamaño la próxima
  vez que el equipo de seguridad la renueve. Una instancia de la 0.18.0 no puede renovar una aprobación
  concedida o renovada por la 0.18.1 (`not-renewable`): arranca cada instancia con la 0.18.1. Renovar
  una aprobación eliminada desde que se leyó la lista responde ahora que ya no está (404), no que no se
  puede renovar (409). Consulta [Aprobaciones
  centrales](../enterprise/approvals/#nuevo-en-las-peticiones).
- **En un servidor, una conversación pequeña con números del modo de datos estricto no espera a nadie.**
  Tras un cambio de sus valores, sus respuestas esperaban detrás de las respuestas largas de otras
  personas. Ahora se comprueban enseguida, como las de cualquier otra conversación pequeña.

## 0.18.0 (2026-12-12)

Latet 0.18.0 devuelve a su sitio los valores ficticios que un modelo reescribió, en cada camino, e
informa de dónde puede quedar uno. Una aplicación escrita para la 0.17 (un nodo de n8n de la versión 1,
`latet-client` 0.1.0) recibe la restauración de la 0.17, los valores ficticios tal como se dieron y
nada más, hasta que su clave compruebe cada restauración (`latet server keys check-every-unmask`) o
pase a un cliente que pida la comprobación.

- **Los valores ficticios que un modelo reescribió vuelven, o se informa de ellos.** Un modelo que recibió
  valores ficticios no siempre los escribe como los recibió: agrupa un IBAN de otra forma, quita el
  prefijo internacional de un número de teléfono, llama a una persona solo por su nombre de pila. Latet
  solo devolvía un valor ficticio a su sitio donde la respuesta lo contenía tal como se dio, así que los
  demás se quedaban en la respuesta, donde un cliente o un archivo podía recibirlos: un valor
  equivocado, nunca una fuga, porque el valor real nunca llegó al modelo. Latet devuelve ahora un valor
  ficticio así a su sitio donde es seguro, en el formato que eligió el modelo, en la conversación de un
  agente (a través de la puerta de enlace y del plugin de Claude Code) y en una restauración comprobada
  de la API para aplicaciones, e informa de cada punto donde aún puede quedar un valor ficticio, con un solo
  motivo (`ambiguous`, `name-part`, `digits`, `number`, `accents`, `translated` o `not-checked`), nunca
  con el texto que hay en él. También vuelven un nombre de pila o un apellido solo, una inicial con el
  apellido, y los códigos e importes del modo de datos estricto, donde la conversación, o el `shown` de
  la restauración, contiene ese valor ficticio. Lo que no se detecta: una paráfrasis, un apodo, un
  número escrito en letras, un nombre en otro alfabeto, una ciudad nombrada en otro idioma fuera de una
  tabla de tres ciudades, y un número que el modelo calculó a partir de valores ficticios. Consulta
  [Restaurar las respuestas](../concepts/restoring-answers/), que tiene la tabla de cada caso en cada
  camino.
- **La API para aplicaciones: una restauración comprobada, pedida o ajustada para una clave.** Una
  restauración se comprueba cuando envía `"check": true` o `shown` (el texto enmascarado que el modelo
  recibió para cada texto), o cuando su clave comprueba cada restauración; cualquier otra se restaura
  exactamente como lo hacía la 0.17, a la misma velocidad, y devuelve solo su texto y `restored`. Una
  restauración comprobada devuelve `unrestored` (los puntos donde puede quedar un valor ficticio),
  `restored_parts` (cada punto donde una parte del nombre de una persona volvió sola) y, con `shown`,
  `shown_mismatch` (un texto que contiene un valor ficticio entero que su entrada no contiene, la única
  forma en que se ve una entrada equivocada: cada entrada debe ser el texto enmascarado de su propio
  texto, o una respuesta que llama a un cliente solo por su nombre de pila puede recibir el nombre de
  otro cliente). Sin `shown`, la mayoría de los IBAN y números de tarjeta vuelven desde otro formato, un
  número de teléfono, un número de IVA o un documento de identidad nunca, y un nombre solo entero. Una
  restauración comprobada tarda más: con una clave de 200.000 valores, 1278 líneas de registro por
  segundo frente a 2775 sin comprobar, y una llamada de 100 respuestas con sus prompts como `shown` en
  362 ms. Una llamada de 1.000 respuestas corrientes se comprueba entera, enviadas solas o con sus
  prompts; más allá de lo que consulta una llamada, los textos que quedan son `not-checked`, nunca los
  leídos antes. `latet server keys check-every-unmask KEY on` comprueba cada restauración de una clave
  sin cambiar la aplicación, que sigue leyendo solo el texto y `restored`; `keys list` marca una clave
  así, y `key.updated` anota el cambio. `apps.unmasked` en el registro de administración añade, para una
  restauración comprobada, los textos enviados con `shown`, los valores restaurados desde otro formato
  (`loose`), las partes de nombres restauradas solas, los puntos enumerados, los textos `not-checked` y
  los que tienen `shown_mismatch`. Consulta
  [La respuesta de un modelo](../applications/#la-respuesta-de-un-modelo).
- **Los agentes: se informa, y se retiene si lo eliges.** En la conversación de un agente, un punto
  donde puede quedar un valor ficticio da al intercambio la marca *Puede quedar un valor ficticio*, por
  la que **En directo** filtra, y el intercambio marca cada punto en la respuesta con su motivo; el SIEM
  de Latet Enterprise recibe los puntos contados por motivo (`leftovers`) y un evento `leftover` para
  una entrada de herramienta del plugin de Claude Code. Las reglas están pensadas para lo que escriben
  los agentes: de las últimas cifras de un valor ficticio se informa a partir de seis, o de cuatro para un
  número de tarjeta, un IBAN o un número de teléfono de la misma petición tras una máscara (`**** 4821`)
  o palabras como `terminada en`, en los cinco idiomas. Una respuesta que Latet no pudo leer, en una
  conversación que contiene un valor ficticio, se informa como `not-checked`, nunca se deja pasar como
  limpia. La nueva regla `leftovers: hold` (el valor predeterminado es `report`) detiene además, antes de
  que se ejecute, una llamada a una herramienta con un punto o cuya comprobación no pudo hacerse, y una
  respuesta, o el resto de una, que Latet no pudo leer: Claude Code con el plugin deniega la llamada con
  las palabras de Latet, y el modelo las lee; Codex muestra el turno como fallido y no vuelve a
  intentarlo; los demás protocolos terminan la respuesta con un error que lleva las palabras. Las
  llamadas de la misma respuesta que terminaron antes de la retenida ya llegaron al agente. La prosa
  nunca se retiene. Se ajusta en la página **Reglas** del panel o en `config.yaml`, para un proyecto (el
  `latet.yaml` de un repositorio solo puede retener), en un archivo de reglas, y con Latet Enterprise en
  una directriz de la empresa que la bloquea. Consulta
  [Retener una llamada a una herramienta](../concepts/restoring-answers/#retener-una-llamada-a-una-herramienta).
- **Un número en el JSON de una llamada se queda como el valor ficticio, y se informa de él.** Un valor
  ficticio que el modelo escribió como número JSON en los argumentos de una llamada a una herramienta
  volvía como su valor a través de la puerta de enlace, que después mandaba ese valor en claro al
  proveedor con la petición siguiente, porque Latet solo reconoce una llamada que vuelve por sus
  cadenas. Un número así se queda ahora como el valor ficticio y se informa de él (se retiene con `hold`), en
  la puerta de enlace y en una entrada de herramienta de Claude Code, donde el plugin lo pasaba a la
  herramienta sin comprobarlo. Una herramienta que recibe importes o números de teléfono como números
  JSON recibe el valor ficticio; un importe del modo de datos estricto sigue volviendo por su valor
  dentro de una cadena.
- **Una palabra corriente ya no se restaura como un nombre.** Una parte del valor ficticio de una
  persona volvía dondequiera que apareciera como palabra: con `Marco Rossi` enmascarado como
  `Luca Gentile`, una respuesta que empezaba por `Gentile cliente` volvía como `Rossi cliente`, y en una
  conversación `the Green button` podía recibir un apellido real. Una parte que es una palabra corriente
  de los cinco idiomas vuelve ahora solo dentro del valor ficticio entero; sola, se queda como está
  escrita, informada como `name-part` donde esa persona está en el alcance.
- **Un nombre de pila que comparten dos personas se queda como el valor ficticio.** Donde dos personas
  que se mostraron a la conversación de un agente tienen valores ficticios que comparten una parte del
  nombre (dos valores ficticios llamados Marco), esa parte, usada sola en la respuesta del modelo,
  volvía como una de las dos, la que venía primero. Ahora se queda como la escribió el modelo, y se
  informa como `ambiguous`; cada nombre completo sigue volviendo.
- **El dominio de una dirección ficticia, escrito solo, vuelve en una conversación.** La conversación
  de un agente a la que se mostró `marco.rossi@acme.it` dejaba el dominio de su valor ficticio, escrito
  solo (`consulta margie-6e5a.example`), como valor ficticio, sin decir nada, donde la API para
  aplicaciones devolvía `acme.it`. Ahora vuelve, a través de la puerta de enlace y en el plugin; donde el
  almacén de un servidor aún no sabe decir qué dominio enseñó una dirección a la caja fuerte, las
  respuestas de esa conversación se informan como `not-checked` hasta que lo sepa.
- **Listas de nombres ficticios más grandes.** El valor ficticio de una persona se saca de 753 nombres
  de pila y 8.135 apellidos italianos (de Wikidata), y de 10.000 nombres de pila y 10.000 apellidos
  ingleses (de la Social Security Administration de Estados Unidos y del censo estadounidense de 2010),
  donde una caja fuerte de muchas personas sacaba una y otra vez los mismos pocos nombres. Un nombre que
  es una palabra frecuente, un mes o un día de la semana de los cinco idiomas, una palabra técnica común,
  o un sustantivo o un adjetivo de los cinco idiomas se deja fuera, así que ninguna parte de un valor
  ficticio nuevo es una palabra corriente. Los valores ficticios que guarda una caja fuerte se quedan.
  Las fuentes se citan en `THIRD_PARTY_NOTICES.md`.
- **Las personas del tutorial tienen nombres sencillos**, los mismos en cada ejecución y en cada
  Empezar de nuevo (Laura Bennett, `laura.bennett@...`).
- **`latet-client` 0.2.0 y los nodos de n8n 1.1.0.** `latet.unmask(texts, shown=...)` pide al servidor
  que compruebe cada texto, envía los textos enmascarados (`shown` siempre con nombre), y
  `UnmaskResult` gana `unrestored`, una lista de `Unrestored(type, entity_class, start, end, reason)`
  (`None` de un servidor anterior a la 0.18.0, que no comprueba nada), `restored_parts` y
  `shown_mismatch`. `unmask_runnable` acepta `{"text": respuesta, "shown": prompt}`, el prompt una
  cadena, el valor de una plantilla de prompt o un mensaje, y con `result=True` devuelve el
  `UnmaskResult` entero ([RAG](../applications/rag/)). Un diccionario o un conjunto dados como textos se
  rechazan (`TypeError`), porque su orden no es el de los resultados; `forget` sigue aceptando un
  conjunto, o las claves de un diccionario, como la 0.1.0. Los nodos de n8n
  añaden la versión 2 del nodo, que recibe cada nodo nuevo: Unmask pide la comprobación, acepta un Masked
  Text y manda un elemento que puede contener un valor ficticio a una segunda salida, Needs Review, o lo
  marca, o detiene el flujo (If a Fake May Be Left); rechaza un Masked Text que lee otro elemento
  (`.first()`, `.last()`, cualquier `.all(` de otro nodo) salvo que One Masked Text for All Items esté activada, manda a Needs Review los
  elementos con textos distintos que comparten un mismo Masked Text (`sharedMaskedText`), cuenta las
  partes de nombres restauradas solas (`restoredParts`, y A Name Used Alone para que se revisen), y
  envía 100 elementos por llamada si Batch Size no está definido. Unmask en la versión 2 del nodo
  necesita Latet 0.18.0 o posterior; los nodos de la versión 1 funcionan como antes, salvo la
  corrección de Continue On Fail, que da un elemento que falló solo con `error` en cada operación
  ([n8n](../applications/n8n/), que también dice dónde se guardan los valores ficticios).
- **Un servidor: las tablas cambian.** La migración 020 añade una tabla para las claves compactas de
  las cajas fuertes, los hashes con clave de las letras y cifras de un valor ficticio y de su valor, del
  número nacional de un teléfono y de las palabras de los valores ficticios de personas, cada uno con
  su huella ([qué guarda el servidor](../concepts/server/#qué-guarda-el-servidor)), y construye
  mientras se ejecuta un índice de las entradas de cada caja fuerte por tipo: unos 5 s para 2 millones
  de entradas, de 10 a 25 s para 10 millones, de 1 a 2 minutos en discos lentos. La migración 021 añade
  a cada clave de API el ajuste `check_every_unmask`, desactivado. La migración 704 añade una
  columna donde cada aprobación de la empresa guarda, sellado y aparte de la aprobación, lo que su
  decisión examinó: lo lee una renovación, nunca una lectura de las aprobaciones. Todo servidor la
  aplica, con o sin licencia. Haz una copia de la base de datos con
  `pg_dump`, detén cada instancia, ejecuta `latet server migrate` una vez con la 0.18.0 y arráncalas
  todas con ella
  ([Operación del servidor](../concepts/server-operations/#actualizar-y-añadir-instancias)): una
  instancia de una versión anterior no escribe claves compactas para los valores que guarda, ni retira
  ninguna para los valores ficticios que olvida o vuelve a dar. Tras el arranque, las claves compactas
  de cada caja fuerte se crean una vez, en segundo plano; hasta que estén creadas las de una clave,
  cada texto que su restauración comprueba recibe `not-checked`; y hasta que estén creadas las de una
  caja fuerte, de cada respuesta de una conversación de un agente de ese espacio que contenga un valor
  ficticio de un número de teléfono, un IBAN, una tarjeta, un número de IVA o un documento de identidad
  se informa como `not-checked`, y se detiene con `leftovers: hold`. Una instancia las crea una caja
  fuerte cada vez, la de una persona en espera antes que la de una clave de API
  en espera (una ya en marcha termina antes): fija un `hold` bloqueado cuando
  las primeras estén creadas, o cuenta con esas detenciones mientras tanto. Las huellas de las claves
  compactas
  cuentan en las 16.777.216 huellas de un índice (un número de teléfono hasta cuatro, un IBAN o un
  número de tarjeta dos, una persona dos o tres); una caja fuerte cuyas palabras caben y cuyas claves
  compactas no, mantiene un índice de sus palabras y busca sus claves compactas en PostgreSQL. Una base
  de datos que ejecutó la migración 020 de una compilación del repositorio hecha antes de esta versión
  debe crearse de nuevo: esa migración cambió. Un valor ficticio retirado antes de la 0.18.0 (su valor
  olvidado, o el valor ficticio vuelto a dar) no tiene claves compactas, así que un valor ficticio
  sacado después puede tener sus mismas letras y cifras. Escrito como era, el valor ficticio antiguo
  nunca se restaura; agrupado de otra forma, en un texto antiguo, podría volver como el valor del valor
  ficticio más reciente. Para ello hace falta un IBAN o un número de tarjeta con al menos 12 caracteres
  sacados al azar cuyo valor ficticio más reciente los comparta, con una probabilidad cercana a una
  entre 10<sup>12</sup>, o un valor ficticio más reciente contenido en el `shown` de la llamada: ese es
  el riesgo que queda.
- **Lo que le cuesta a un agente.** Restaurar una respuesta en streaming tarda lo mismo que con la 0.17
  (1,01 veces, una conversación de 1.000 valores, 300 de ellos números de teléfono, IBAN, números de
  tarjeta y documentos de identidad). Más lento: la primera vez que se juzgan los valores ficticios de
  esos tipos de una conversación, unos 15 ms para 300 nuevos, de los que unos 6 ms son para leer cada
  número de teléfono una vez en cada proceso; cuando la caja fuerte cambió entre una petición y su
  respuesta, las restauraciones se rehacen, así que el streaming de esa respuesta tarda 1,1 veces lo
  que tardaba, la restauración del plugin 1,45 veces, y el paso de la petición que las prepara unos 30
  ms más con 1.000 valores. Una conversación de 1.000 valores guarda unos 3,9 MB de restauraciones en
  memoria, como mucho para 16 conversaciones fuera de un servidor. Comprobar cada respuesta en busca de
  lugares donde puede quedar un valor ficticio, algo que se hace por defecto, añade unos 2,4 ms por
  cada 10 KB de respuesta: con la comprobación, una respuesta en streaming tarda 1,26 veces lo que
  tardaba con la 0.17, y la restauración del plugin 2,25 veces.
- **El equipo de seguridad renueva las aprobaciones de la empresa, con Latet Enterprise.** Una
  aprobación de algo nuevo dura 90 días, y nadie podía renovarla: en su último día, cada parte muy
  usada detenía a todos a la vez hasta que se decidía una tarjeta nueva. *Renovar*, en *Aprobado por
  el equipo de seguridad*, ahora concede de nuevo una aprobación en vigor durante 90 días a partir
  de ese momento, como se concede una aprobación: lo hace una persona del rol Seguridad, mientras
  las aprobaciones centrales están activadas, y según la regla de quienes lo enviaron. Una
  renovación se examina dos veces según esa regla y debe superar ambos exámenes: según lo que la
  aprobación guardó de su decisión (quién había enviado la parte y quién controlaba entonces cada
  clave de API entre ellos), y como están las cosas ahora. Una aprobación concedida por la 0.17.0 o
  una versión anterior no guardó nada de ello, ni tampoco una cuya parte enviaron unas mil personas
  o más: nadie la renueva (`not-renewable`), y cuando termina, la siguiente petición que lleve lo
  que dejaba pasar abre una tarjeta nueva. La lista marca cada aprobación que termina en los
  próximos 7 días e indica cuántas son. Una renovación queda en el registro de administración como
  `approval.new_part`, con la decisión `renew`. La renovación que una persona hace de su propia
  aprobación de algo nuevo ahora se rechaza si la aprobación se revocó entretanto, como la del
  equipo de seguridad: antes prolongaba la aprobación revocada. Consulta [Aprobaciones
  centrales](../enterprise/approvals/#nuevo-en-las-peticiones).
- **Las claves que nadie controla cuentan juntas como una sola persona, con Latet Enterprise.** Con
  las aprobaciones centrales, una persona del equipo de seguridad que envió una parte nueva la
  aprueba para todos solo si también la enviaron otras dos personas. La administración podía crear
  claves de API que nadie controla y repartir sus tokens: una persona del equipo de seguridad con
  los tokens de dos de esas claves contaba como tres personas, y aprobaba sola lo que había enviado.
  Las claves de API que nadie controla ahora ni controlaba cuando enviaron la parte, y las personas
  eliminadas desde entonces, ahora cuentan todas juntas como una sola persona más, sean cuantas sean
  las que la enviaron. Consulta [Quién puede decidir](../enterprise/approvals/#quién-puede-decidir).
- **Una tarjeta que nadie decide termina a los 30 días.** Una tarjeta de algo nuevo esperaba hasta
  que alguien la decidía o una más reciente la sacaba: una tarjeta de la empresa sin decidir
  guardaba el texto de quien la envió, y uno de los 512 puestos de la empresa, mucho después de la
  última petición que la llevaba, y en un equipo `latet doctor` seguía avisando. Ahora una tarjeta
  termina sola 30 días después de abrirse, sea de una persona, de una clave de API o de la empresa,
  y no aprueba nada: la siguiente petición que lleve lo que contenía abre una tarjeta nueva, una de
  las 12 de la hora. Una tarjeta más antigua termina con la actualización. Los 30 días de una
  tarjeta, los de una parte rechazada y los del registro de quién envió cada cosa nueva se cuentan
  en tiempo transcurrido, de modo que ninguno termina una hora antes o después con el cambio de
  hora. Consulta [Aprobar lo nuevo](../getting-started/upgrading-to-0-11/#aprobar-lo-nuevo).
- **12 tarjetas nuevas por hora en todas las instancias de un servidor juntas.** Una persona o una
  clave de API abre como máximo 12 tarjetas nuevas por hora, pero cada instancia de un servidor
  contaba las suyas: tarjetas rechazadas en una instancia, un reinicio o un espacio cerrado por
  inactividad dejaban abrir 12 más en la misma hora. Ahora el recuento es uno solo para todo el
  servidor, guardado en Valkey bajo un hash con clave que no nombra a nadie. Cuando Valkey no
  responde en medio segundo, cada instancia cuenta por su cuenta durante los 30 segundos siguientes,
  como hacen los límites de intentos de inicio de sesión.
- **La aprobación de una clave de API desactivada se revoca sin activar la clave.** `latet server
  new-parts revoke` rechazaba la aprobación de una clave desactivada hasta que la clave se activaba
  de nuevo, y desde ese momento la aprobación dejaba pasar sus peticiones hasta que se revocaba.
  Ahora la revoca mientras la clave sigue desactivada. Desactivar una clave sigue dejando sus
  aprobaciones como están. Consulta [Administración del
  servidor](../reference/server-administration/#lo-nuevo-de-una-clave-de-api).
- **Un grupo que envía SCIM se nombra por su ID, con Latet Enterprise.** Un token SCIM nombra sus
  grupos como quiere, también con el correo electrónico o el nombre de una persona. Uno que hubiera
  movido a otra cuenta el correo electrónico de Alice podía dar ese nombre a un grupo suyo, y `latet
  server roles grant alice.rossi@acme.com admin` daba entonces el rol a ese grupo. `latet server
  roles` y `latet server controllers` ahora aceptan un grupo enviado por SCIM solo por su ID (`latet
  server groups list` lo muestra), y rechazan su nombre; un grupo creado a mano o para los ajustes
  de inicio de sesión se sigue nombrando por su nombre. Un nombre con la forma del ID de una persona
  (`u_…`) nombra solo a esa persona, y ningún grupo puede tomarlo: se rechaza el cambio de SCIM, y
  también el siguiente guardado de unos ajustes de inicio de sesión que asocian un grupo del
  proveedor a un grupo así. Todo `latet` anterior a la 0.18.0 encuentra un grupo así por su nombre
  en el equipo del administrador, donde el servidor no puede rechazarlo: actualiza `latet` en los
  equipos desde los que lo usan los administradores. Consulta [Inicio de sesión, grupos y
  roles](../enterprise/sign-in/#el-primer-administrador).
- **La comprobación diaria de las nuevas versiones de los agentes abre issues.** La comprobación que
  pasa cada día por Latet las últimas versiones de Claude Code y Codex fallaba igual ante cualquier
  novedad, y solo el correo de una ejecución fallida avisaba a alguien. Ahora clasifica lo que
  encuentra en tres: lo que detiene a una persona (un rechazo, un agente que falló o se colgó y, en
  una versión publicada, algo nuevo que espera una aprobación), lo que la comprobación no pudo ver,
  y las novedades de una versión aún no publicada; las dos primeras hacen fallar la ejecución, las
  novedades no. Además del cuerpo de cada petición, lee su método, su ruta, los parámetros de la URL
  y las cabeceras, como hace la pasarela. Un segundo job, que no ejecuta código de los agentes, abre
  una issue de GitHub con la etiqueta `agent-drift` para cada familia de agentes que se rompe, la
  comenta cuando eso cambia y la cierra cuando la familia vuelve a funcionar, y otra para las
  novedades, cada nombre nuevo contado una vez; las issues nuevas se asignan a la cuenta que nombra
  la variable del repositorio `AGENT_DRIFT_ASSIGNEE`.
- **Las versiones se construyen sin caché.** La publicación de una versión y el sitio de la
  documentación no restauran ninguna caché, y cada acción de la publicación y de la comprobación
  diaria se ejecuta por su commit, para que nada de lo que ejecuta la comprobación diaria pueda
  alcanzar lo que construye una versión.

## 0.17.0 (2026-12-06)

- **Quién envió cada cosa nueva se recuerda durante 30 días, con Latet Enterprise.** Con las
  aprobaciones centrales, una persona del equipo de seguridad que envió algo nuevo solo lo aprueba
  para todos cuando lo han enviado también otras dos personas. Latet contaba a quienes pidieron una
  parte a partir de lo que guardaba de ella: una persona cuya tarjeta se rechazó o se descartó por
  ser su más antigua, o cuya petición se rechazó antes de que se abriera una tarjeta, no se contaba,
  así que una persona del equipo de seguridad podía aprobar sola lo que había enviado. Ahora Latet
  Enterprise lleva un registro de quién envió cada cosa nueva, que la regla lee, durante 30 días
  después de la última de sus peticiones que Latet retuvo por ella o dejó pasar con una aprobación
  válida solo para esa persona o clave, pasara lo que pasara con su tarjeta. El registro no guarda
  ningún valor ni ningún nombre de campo, solo hashes con clave de ellos, y nadie lo ve. Para una
  clave de API guarda también quién la controlaba entonces: para esas personas la clave sigue siendo
  suya cuando deciden, aunque hayan dejado de controlarla o la clave se haya borrado, y una clave
  que ya nadie controla cuenta entre las otras como quienes la controlaban entonces. Quien, con sus
  peticiones, envía más de 1024 cosas nuevas distintas en 30 días cuenta, por cada una más, como si
  hubiera enviado todos los valores de su campo, y más allá de 1024 campos también como si hubiera
  enviado todas las cosas nuevas, hasta 30 días después de la última de esas peticiones: su registro
  se cierra, y el registro de administración lo indica (`approval.new_part.met_full`). Un campo o un
  registro cerrado solo sirve para encontrar a quien decide entre quienes pidieron una parte: nunca
  convierte a nadie en una de las otras dos personas para una parte que no envió. La administración
  reabre un registro que se cerró o que llegó a un límite con
  `latet server approvals reopen PERSON_OR_KEY`, y cada reapertura queda en el registro de
  administración (`approval.new_part.met_reopened`): un registro cerrado termina en 25 horas como
  mucho, y los dos límites vuelven a contar las cosas nuevas y los campos enviados desde la
  reapertura, incluidos los antiguos enviados de nuevo, mientras que lo que se envió antes sigue
  contando hasta que caduca. Las tablas de un servidor cambian, con o sin licencia: haz una copia de
  la base de datos con `pg_dump`, detén cada instancia, ejecuta una vez `latet server migrate` con
  la 0.17.0 y arráncalas todas con ella
  ([Operación del servidor](../concepts/server-operations/#actualizar-y-añadir-instancias)).
  Consulta [Aprobaciones centrales](../enterprise/approvals/#quién-puede-decidir).

## 0.16.1 (2026-12-03)

- **Claude Code y Codex detrás de una pasarela que ofrece el modelo de otro proveedor.** Una pasarela
  como free-claude-code, que ofrece a un agente el modelo de un proveedor compatible con OpenAI
  (NVIDIA NIM, Mistral, un servidor con vLLM o llama.cpp), pasa tal cual el ID que ese proveedor dio a
  cada llamada a una herramienta. Latet conocía estos ID (`chatcmpl-tool-…`, `functions.Bash:0`, las
  nueve letras y cifras de Mistral, los 32 caracteres de llama.cpp) solo en Chat Completions: una vez
  que el modelo había llamado a una herramienta, se rechazaba cada petición posterior de la sesión
  (`request body refused (correlation identifier)`), y ninguna excepción de petición podía dejarla
  pasar. Ahora pasan también en los protocolos de Claude Code y de Codex, y el de Kimi K2 también en
  el protocolo de Gemini CLI, leídos y comprobados como antes. También pasa el ID propio de la
  pasarela (`tool_` y un UUID), que da a una llamada cuando el proveedor no da ninguno, o da uno ya
  usado: esperaba una aprobación con `ask` y se rechazaba con `refuse`.

## 0.16.0 (2026-12-02)

Latet 0.16.0 retiene una petición que lleva algo que Latet aún no conoce hasta que la apruebes en el panel, y la
actualización pasa cada instalación a este nuevo valor predeterminado: lee **Actualizar a la 0.16.0**, el primer punto
de esta lista, antes de actualizar.

- **Actualizar a la 0.16.0.**
  - **Los miembros y valores nuevos esperan tu aprobación: cada instalación en `check` pasa a `ask`.** El nuevo valor
    predeterminado, `unknown_members: ask`, retiene una petición que lleva algo que Latet aún no conoce hasta que la
    apruebes. La actualización pasa a `ask` cada conjunto de ajustes en `check`, en un ordenador y en un servidor, sin
    aprobación, porque un `check` que elegiste y el valor predeterminado de la 0.15 son iguales; uno en `refuse` lo
    conserva. La primera vez que un agente envía algo nuevo (un valor nuevo como un effort, un ID de una forma nueva, un
    modelo nuevo, un campo que ningún perfil de petición nombra, incluidos los campos de texto nuevos de Claude Code),
    su petición espera, el agente dice que no se envió nada y dónde mirar, y su tarjeta espera en **Aprobaciones**.
    Para que los miembros y valores nuevos pasen una vez comprobados, como en la 0.15, pon `unknown_members: check`, en
    `config.yaml` o en *Nuevos miembros de las peticiones* en la página **Reglas**: un cambio que reduce la protección,
    y que espera tu aprobación. Un `config.yaml` escrito fuera de Latet (una plantilla, un archivo que monta un
    contenedor) que pone `check` pone también `settings_revision: 1`, o Latet lo pasa a `ask` al arrancar.
    `latet doctor` lo dice una vez después de la actualización.
  - **Un servidor: las tablas cambian.** La 0.16.0 añade las tablas de las tarjetas y las aprobaciones: haz una copia
    de la base de datos con `pg_dump`, detén cada instancia, ejecuta una vez `latet server migrate` con la 0.16.0 y
    arráncalas todas con ella ([Operación del servidor](../concepts/server-operations/#actualizar-y-añadir-instancias)).
    `latet server status` señala cada instancia de una versión anterior, que no sabe leer `ask`: detenla y arráncala
    con la 0.16.0. El primer arranque escribe una entrada `setting.defaulted` en el registro de administración, con el
    valor `ask`. Cada persona decide las tarjetas de sus propias peticiones en su panel; las de una clave de API van a
    las personas que la controlan, o a la administración (`latet server new-parts`).
  - **Con Latet Enterprise y aprobaciones centrales, las tarjetas van al equipo de seguridad,** valores incluidos: el
    equipo de seguridad ve lo que llevaban las peticiones, por ejemplo el nombre de un modelo nuevo, con las garantías
    de los textos del Revisor en directo. Avisa antes a las personas: a cada una se le informa en su panel
    ([Aprobaciones centrales](../enterprise/approvals/#nuevo-en-las-peticiones)).
  - **`refuse` rechaza ahora los campos de texto nuevos de Claude Code.** Con `unknown_members: refuse`, un campo de
    texto que ningún perfil de petición nombra en una petición que Latet solo comprueba (Claude Code, Bedrock, Vertex),
    que en la 0.15 pasaba una vez comprobado, se rechaza, para que `refuse` no deje pasar nada que `ask` detiene. Una
    empresa en `refuse` pierde Claude Code en su próximo campo de texto nuevo hasta que una versión de Latet lo nombre:
    pon `ask` para aprobar esos campos en su lugar.
  - **Volver** de la 0.16.0 a una versión anterior: pon antes `unknown_members` en `check` o `refuse`, y cada proyecto
    que indique `ask` en `refuse`. Una versión anterior no sabe leer `ask`: no arranca si lo encuentra en `config.yaml`,
    y lo omite en el `latet.yaml` de un repositorio. Un servidor vuelve atrás restaurando la copia de su base de datos
    hecha antes de la actualización, que guarda sus ajustes como estaban entonces.
- **Lo que envía una nueva versión de un agente, aprobado en el panel.** Una nueva versión de un agente dejaba de
  funcionar detrás de Latet cada vez que enviaba un valor, una forma de ID o un modelo que las listas de Latet no
  tenían, hasta que una versión de Latet lo nombraba: cuatro veces en tres semanas. Ahora Latet lo lee como lee un
  miembro que ningún perfil de petición nombra, con cada detector, y con `ask` la petición espera: una tarjeta en
  **Aprobaciones**, en *Nuevo en las peticiones*, muestra cada cosa nueva, su lugar en la petición y lo que se envió (un
  valor de palabras en minúsculas tal cual, un ID por su forma, todo lo demás por su tipo y su longitud), con cuántas
  personas y peticiones lo enviaron. *Aprobar* deja pasar exactamente eso, en ese destino y ese perfil de petición, por
  HTTP y en un turno de Codex por WebSocket, durante 90 días como máximo, leído y comprobado en cada petición;
  *Rechazar* lo rechaza durante 30 días. **Agentes protegidos** lista las aprobaciones, con *Revocar* y *Renovar*, y un
  intercambio que pasó gracias a una de ellas dice *un valor nuevo que aprobaste*. Un valor que encuentra un detector
  nunca se puede aprobar. Una tarjeta solo se decide en el panel, y la de una clave de API, mientras espera a la
  administración, también con `latet server new-parts`, que se niega a ejecutarse dentro de un agente; nunca con la
  clave de lanzamiento de un agente, y las palabras que recibe el agente no nombran ningún comando. Lo que sigue cerrado
  en cualquier modo aún necesita una versión: el tipo de un elemento y el rol de un mensaje, los valores que cambian
  cómo se tratan los datos, los recursos guardados, las familias nuevas de modelos y los modelos de una cuenta, y
  también un ID o una clave de caché cuya forma Latet no sabe nombrar, como una clave de caché que Codex forma con una
  palabra nueva, dos puntos y un UUID, o una forma fechada nueva como los ID de sesión de Hermes Agent. Con `check` un
  valor nuevo pasa una vez comprobado, salvo un modelo nuevo, que espera. El panel registra estas peticiones como
  `body-new-parts-waiting`, `body-new-part-refused` y `body-new-parts-limit`, y las rechazadas con `refuse` como
  `body-new-value`, `body-new-id`, `body-new-cache-key`, `body-new-model` y `envelope-new-model`. Cuando no se puede
  abrir ninguna tarjeta, las palabras que recibe el agente dicen por qué y qué ayuda: una hora de espera pasadas 12
  tarjetas nuevas, decisiones mientras hay demasiadas cosas pendientes, o una petición de más de 64 cosas nuevas
  dividida en peticiones más pequeñas. `latet doctor` y `latet server status` dicen cuántas tarjetas esperan. Consulta
  [Nuevos miembros y valores](../getting-started/upgrading-to-0-11/#nuevos-miembros-y-valores).
- **Cualquier texto en un campo nuevo, aprobado una sola vez.** Junto a un campo nuevo cuyo valor es un texto, una
  tarjeta ofrece *Aprobar cualquier texto aquí*, de modo que un campo cuyo valor corto cambia en cada petición
  (`"ab12cd34"`, `"turn-12"`) se aprueba una sola vez, no valor por valor hasta las 12 tarjetas nuevas de una hora:
  desde entonces pasa cualquier texto en ese lugar, para ese destino y ese perfil de petición, como con una excepción de
  tipo `string` escrita a mano, y cada detector sigue leyendo cada valor en cada petición. Se ofrece en la tarjeta de
  una persona, en la de una clave de API (`latet server new-parts approve --any-text`) y en una tarjeta de la empresa,
  nunca para un valor nuevo de un campo que Latet conoce, un ID, una clave de caché o un modelo. La aprobación no guarda
  ningún valor, se lista como *Cualquier texto*, y su entrada en el registro de administración dice `any_text`. Una
  palabra que ningún detector reconoce sale entonces de ese campo sin que nadie la haya visto, como dice
  [Seguridad](../security/).
- **Una sola aprobación para todos, con Latet Enterprise.** En un servidor con aprobaciones centrales, el equipo de
  seguridad decide las tarjetas de cada persona y cada clave de API, y una sola aprobación las deja pasar a todas, para
  ese destino y ese perfil de petición. Una persona del equipo aprueba algo que envió ella también solo cuando lo han
  enviado otras dos personas. La lista muestra tipos, lugares y recuentos; los valores de una tarjeta solo se abren para
  el rol Seguridad, en una sesión del inicio de sesión de la empresa, y la apertura se escribe antes en el registro de
  administración, como mucho una vez por hora para cada persona que decide y cada tarjeta. Una persona puede rechazar
  para sí una aprobación de la empresa; solo el equipo de seguridad la revoca para todos. Consulta [Aprobaciones
  centrales](../enterprise/approvals/#nuevo-en-las-peticiones).
- **Lo nuevo de una clave de API, decidido por la administración.** `latet server new-parts` lista las tarjetas de las
  claves de API que esperan a la administración, por tipos, lugares y recuentos, las decide enteras o parte por parte,
  lista las aprobaciones de las claves y las revoca. Aprobar y revocar quedan en el registro de administración,
  `approval.new_part` y `approval.new_part.revoked`, nunca un valor. Consulta
  [Administración del servidor](../reference/server-administration/#lo-nuevo-de-una-clave-de-api).
- **Una versión que aprende lo que aprobaste.** Cuando una versión de Latet declara algo que antes había que aprobar, su
  primer arranque marca cada aprobación exactamente de eso como *Latet ya lo conoce*: ya no deja pasar nada, porque
  Latet lo conoce, y sale de la lista 30 días después. En un servidor, cada una se escribe en el registro de
  administración como `approval.new_part.declared`.
- **La comprobación diaria de las nuevas versiones de los agentes lista los valores nuevos.** Junto a los miembros que
  ningún perfil de petición nombra, lista los valores nuevos, las formas nuevas de ID y de clave de caché y los modelos
  que encuentra, por lo que una tarjeta mostraría de ellos, y falla por cualquiera de ellos.
- **Codex 0.172 vuelve a funcionar a través de Latet.** Latet rechazaba cada petición de Codex
  0.172.0, la versión del 24/11/2026, y de la 0.171.0 anterior. Codex da ahora a cada elemento que
  envía un ID propio (`at_…`, `ctco_…`); pide por defecto `gpt-6.2-sol`, un modelo de su propia
  lista que Latet no conocía, como tampoco conocía `gpt-6.1-terra`, `gpt-5.6-luna` y los demás de
  esa lista; y devuelve el ID que OpenAI da a la llamada de una herramienta de texto libre
  (`ctc_…`). Ahora pasan, leídos y comprobados como antes. También `reasoning.context` de Codex y
  `thinking.display` de Claude Code, que Claude Code envía en cada petición, se nombran ahora, así
  que ninguno de los dos espera una aprobación, y `thinking.type: between_tools` de Claude Code, que
  Latet rechazaba, ahora pasa; un valor que una versión posterior añada a `reasoning.context` o a
  `thinking.display` es un valor nuevo, que se aprueba en el panel como arriba.

## 0.15.2 (2026-11-24)

- **`unknown_members: check` en un proyecto ya no detiene a Latet.** Un proyecto solo puede fijar
  `unknown_members: refuse`, y un `check` escrito a mano en la entrada de un proyecto en `projects`
  de `config.yaml` invalidaba todo el archivo: Latet no arrancaba, y `latet reload` fallaba. Ahora
  se deja fuera, y `latet reload` y el registro del daemon dicen qué entrada; el resto del archivo
  se aplica, y el proyecto sigue tu propio `unknown_members`, como sin esa línea.

- **A una persona que SCIM gestiona se la indica por su ID.** En un servidor con Latet Enterprise, un token SCIM fija
  cada valor que identifica a una persona que SCIM gestiona: su nombre de usuario, su correo electrónico y su nombre.
  Un token caído en malas manos podía mover esos valores a una cuenta creada con ese token, a la que luego llegaba un
  comando que indicaba a la persona por su correo electrónico o su nombre de usuario, como `latet server roles grant`.
  Ahora a esa persona se la indica solo por su ID (`u_…`), que ningún token cambia: los valores que fija un token ya
  no la encuentran, ni en `latet server` ni en la API de administración del servidor. Actualiza `latet` en los
  ordenadores desde los que lo usan los administradores: una versión anterior todavía encuentra a esa persona por su
  nombre o su correo electrónico. Tampoco se confunden ya dos grupos cuyos nombres solo difieren en una letra como ß y
  ss: `latet server` rechaza un nombre así, y al grupo se le indica por su ID. A las personas añadidas a mano se las
  sigue indicando por su correo electrónico o su nombre de usuario, y el panel, que indica a todos por su ID, no
  cambia.

- **A una persona cuya cuenta creó un inicio de sesión se la indica por su ID.** En un servidor con Latet Enterprise y
  `accounts: group` u `open`, un primer inicio de sesión crea una cuenta con el nombre que da el token de ID, y muchos
  proveedores dejan elegir ese nombre a la persona: alguien podía tomar el nombre de un compañero antes de que el
  compañero iniciara sesión por primera vez, y `latet server people code "Emily Carter"` daba entonces el código a la
  cuenta que había tomado ese nombre. `latet server people code`, `disable`, `enable`, `remove` y `tokens` ahora
  rechazan el nombre y el correo electrónico de una persona cuya cuenta creó un inicio de sesión, como ya hacían los
  comandos Enterprise, y la indican por su ID (`u_…`): `latet server people list` lo muestra, y ahora marca estas
  cuentas. La comprobación la hace `latet` en el ordenador desde el que lo usas: actualízalo allí.

## 0.15.1 (2026-11-22)

- **Una sincronización pedida ya no se queda esperando.** En un servidor con Latet Enterprise, una
  sincronización pedida (**Sincronizar ahora**, o `latet server terms run`) en el momento en que
  empezaba una sincronización de la misma fuente, como la que inicia un cambio en las fuentes,
  podía quedar mostrada como pedida: esa sincronización leía la fuente pero terminaba antes de que
  la petición quedara guardada, así que ninguna atendía la petición hasta la siguiente
  sincronización de la fuente en su intervalo, y `latet server terms run` esperaba su minuto entero
  y mostraba *still running*. Ahora una sincronización que empezó al hacer la petición, o después,
  la atiende, se guarde primero la que se guarde. Los términos sincronizados y enmascarados fueron
  siempre los correctos.

## 0.15.0 (2026-11-21)

Latet 0.15.0 trae Latet Enterprise: en un servidor de Latet, las funciones que necesita el equipo
de seguridad de una empresa, en el mismo paquete y la misma imagen que la Community Edition, y
desactivadas sin un archivo de licencia. En un servidor las tablas cambian, así que sus instancias
se detienen una vez para la migración: lee **Actualizar**, al final de esta lista, antes de
actualizar un servidor.

- **Latet Enterprise.** Las funciones Enterprise se ejecutan en un
  [servidor de Latet](../getting-started/server/), activadas por un archivo de licencia. Su código
  está en las carpetas `ee` del repositorio, bajo la Latet Enterprise License, que el paquete y la
  imagen incluyen junto a la Latet Sustainable Use License. El archivo de licencia lo firma el
  licenciante: `latet server license install` lo instala, y el servidor lo comprueba sin conexión,
  con la clave pública del licenciante, que Latet incluye. Cubre un número de usuarios: cada
  persona activada y cada clave de API activada cuenta como uno. Una empresa puede pedir una prueba
  de 32 días escribiendo a [info@latet.ai](mailto:info@latet.ai). El servidor avisa 30 días antes de
  que termine una licencia; después del final, todo sigue funcionando 30 días más, y luego se pausan
  los informes, los eventos y la sincronización de términos. Una prueba no tiene esos 30 días más:
  cuando termina, sus ajustes Enterprise se pueden consultar, pero no cambiar. Ninguno de los dos
  finales reduce la protección: las reglas bloqueadas siguen en vigor, y nada sale sin enmascarar.
  Consulta [Ediciones y licencia](../enterprise/).
- **Reglas bloqueadas.** Una empresa fija en su servidor un mínimo por debajo del cual no puede
  bajar ninguna persona ni ninguna clave de API: unas directrices con el formato de un archivo de
  reglas, establecidas para todas las instancias con `latet server policy set`.
  `latet policy check` lee un archivo antes de ponerlo en vigor y dice qué bloquea. Un cambio por
  debajo del mínimo se rechaza, con el nombre del ajuste que rebaja, y el panel muestra cada ajuste
  que define la empresa con un candado y *Definido por tu empresa*. Con `exceptions: company` solo
  cuentan las excepciones de la empresa. Consulta [Reglas bloqueadas](../enterprise/locked-rules/).
- **Inicio de sesión único (SSO), grupos y roles.** Las personas inician sesión en el panel con su
  cuenta de empresa mediante OpenID Connect (Microsoft Entra ID, Okta, Google, Keycloak y otros); el
  proveedor de identidad crea, modifica y desactiva sus cuentas y envía sus grupos mediante
  SCIM 2.0; cinco roles (Usuario, Responsable de grupo, Seguridad, Auditor, Administrador),
  asignados a personas o a grupos en la página **Personas y grupos**, deciden quién ve y cambia qué;
  y las personas o los grupos que elige un administrador controlan cada clave de API. Consulta
  [Inicio de sesión, grupos y roles](../enterprise/sign-in/).
- **Informes, registro de administración y eventos a tu SIEM.** El servidor cuenta las peticiones,
  los valores enmascarados y las peticiones detenidas por grupo, proyecto, agente, clave de API y
  tipo de valor, nunca un valor en sí: la página **Informes** los muestra, con exportaciones en CSV y
  JSON, y la página **Registro de administración** muestra lo que ha hecho la administración del
  servidor. Los eventos y las entradas del registro van al HTTP Event Collector de Splunk, a webhooks
  JSON o a syslog sobre TLS. Un evento `stopped` indica su motivo con uno de los de la lista *Por qué
  se detuvo una petición* de la página de informes, entre ellos `settings-changed`: una regla del SIEM
  escrita a partir de esa lista lo recoge. Consulta
  [Informes y registro de administración](../enterprise/reports/) y
  [Eventos a tu SIEM](../enterprise/siem/).
- **Aprobaciones centrales.** El equipo de seguridad de la empresa decide sobre los cambios que
  reducen la protección, en lugar de la persona que los pidió, que ve quién decide y puede retirar el
  cambio, pero no aprobarlo; los cambios de una clave de API van a las demás personas que la
  controlan. Si la empresa así lo establece, el equipo de seguridad decide también sobre los textos
  del Revisor en directo. Un administrador las activa con `latet server approvals set`. Consulta
  [Aprobaciones centrales](../enterprise/approvals/).
- **Términos sincronizados.** El servidor lee cada cierto tiempo las listas de clientes, compañeros
  y nombres en clave de proyectos de una empresa, desde un archivo o una dirección web (CSV, JSON o
  YAML), Microsoft Entra ID o un directorio LDAP como Active Directory, y enmascara esos nombres para
  cada persona y clave de API que atiende, sin que nadie tenga que escribirlos. LDAP necesita el nuevo
  extra `ldap`, que la imagen incluye. Consulta
  [Sincronización de términos](../enterprise/term-sync/).
- **Las conexiones propias de Latet Enterprise, en cada dirección.** El proveedor de identidad, una
  salida SIEM (Splunk, un webhook o syslog), una fuente de términos en una dirección web, Microsoft
  Entra ID y un directorio LDAP se alcanzan en la siguiente dirección comprobada en la resolución de
  su nombre cuando falla la conexión a la anterior, como ocurre desde la 0.12.1 con el destino propio
  de una persona. Una vez hecha una conexión, no se prueba ninguna otra dirección.
- **Lo que un servidor Community muestra de la edición.** `latet server status` termina la línea de
  cada instancia con su edición, *Community Edition* o *Enterprise Edition*, y los ajustes
  compartidos de la API de administración incluyen también `edition`. Al rechazar una regla para
  todos, un servidor Community explica que con la Enterprise Edition esas reglas son las directrices
  de la empresa, establecidas con `latet server policy set`, además de cómo compartir reglas a mano.
- **Las respuestas de un servidor a agentes y programas, aisladas para un navegador.** En un
  servidor, cada respuesta bajo una dirección para modelos (`/u/…`) y cada respuesta de la API para
  aplicaciones lleva `Content-Security-Policy: default-src 'none'; sandbox`: un navegador que abra
  una no ejecuta en ella ningún script y nunca la trata como una página del servidor. Una cookie
  fijada por un destino llega al cliente solo para esa dirección y solo si no lleva el nombre de una
  de las cookies de Latet, y el `Clear-Site-Data` de un destino ya no se reenvía. Los clientes HTTP
  ignoran la nueva cabecera.
- **La imagen del Revisor en directo, tal como sale ahora.** Una imagen que espera en el Revisor en
  directo se vuelve a dibujar cuando sus textos se enmascaran de nuevo mientras espera, tras un
  cambio en las reglas o en la caja fuerte, así que *Tal como sale ahora* muestra lo que sale; antes
  seguía como se dibujó cuando su texto empezó a esperar. Una imagen en espera también se sirve al
  panel con el tipo que tienen realmente sus bytes, PNG, JPEG, WebP o GIF, nunca con el que
  declaraba su petición, y bajo una política que la aísla.
- **Pruebas de tiempos más estables.** Las dos pruebas que miden cuánto tarda Latet en leer una
  línea de pares `key=value` tan larga como puede serlo un texto comprueban ahora que la línea entera
  tarda menos de 30 veces lo que tarda su décima parte: una lectura cuyo tiempo crece con la longitud
  lo cumple, y una cuyo tiempo crece con el cuadrado de la longitud no, sea cual sea la velocidad del
  equipo. Una máquina de CI lenta ya no las hace fallar.
- **Hermes Agent con tu cuenta de ChatGPT.** Tres de sus peticiones se rechazaban desde la 0.11.0 y
  ahora pasan, cada una con su forma exacta: una conversación iniciada desde su línea de comandos o su
  gateway (un id de sesión formado por `local-` y 64 dígitos hexadecimales), la residencia de datos de
  un espacio de trabajo de ChatGPT (`x-openai-internal-codex-residency`, dos letras minúsculas o
  `no_constraint`, solo en las direcciones de ChatGPT) y una conversación reanudada cuyas respuestas
  llevan su fase (`commentary`, `partial_answer` o `final_answer`, solo en los mensajes del propio
  modelo). Cualquier otro valor se sigue rechazando. Consulta
  [Hermes Agent](../agents/autonomous-agents/#con-tu-cuenta-de-chatgpt).
- **Un secreto antes de unas comillas escapadas.** En la salida de una herramienta que contiene un
  documento JSON, un secreto escrito sin comillas justo antes de unas comillas que el documento
  escribe con un escape (`token=…\"`) se aprendía junto con la barra invertida, y su valor ficticio
  ocupaba el lugar de la barra: el documento ya no se podía leer. Ahora las barras se leen como parte
  de las comillas: solo se enmascara el secreto, y el documento queda entero.
- **Un token bearer seguido de puntos.** Los puntos después de un token, donde un texto lo acorta
  (`Bearer <token>...`) o termina una frase con él, ya no se leen como parte de él cuando lo que los
  precede es un token completo y no un marcador como `YOUR_API_KEY`: el token conserva su único
  valor ficticio, y un valor ficticio seguido de `...` ya no detiene una petición.
- **Un nombre en la condición de una llamada.** En el código, `f(access_token=fallback or "")`
  nombra una variable, como ya `f(token=fallback)`: ya no se enmascara como secreto. Un valor que
  contiene un dígito se enmascara como antes.
- **Un secreto descubierto después, en el historial de la conversación.** Cuando una salida
  posterior muestra que un valor que una salida anterior nombró de pasada es un secreto (un token
  después de `Bearer`), la salida anterior se vuelve a enmascarar desde la petición siguiente, una
  sola vez, en lugar de enviarse de nuevo en claro. Su texto cambia para el proveedor, así que su
  caché de la conversación vuelve a empezar desde ahí, una vez. Los demás valores siguen saliendo como
  salieron. Las peticiones de Claude Code no se ven afectadas: Latet las comprueba y nunca las
  reescribe.
- **Claude Code 2.1.323.** Todas sus peticiones se rechazaban, con *unknown member in message*, y no
  se enviaba nada. Sus tres miembros nuevos pasan ahora, cada uno solo como Claude Code lo envía: un
  mensaje de sistema en la conversación que fija el esfuerzo desde su turno (`output_config` solo con
  `effort`), la edición del contexto que conserva el razonamiento de los turnos anteriores
  (`context_management`, `clear_thinking_20251015` con `keep: "all"`) y el esfuerzo `xhigh`, su valor
  predeterminado y uno de los cinco valores que acepta `--effort`. El esfuerzo `xhigh` pasa en
  cualquier petición a la API de Anthropic. Una excepción de petición aprobada antes para un miembro
  bajo `context_management` o para el `output_config` de un mensaje, o para la `phase` de un mensaje
  en la API Responses de OpenAI, vuelve a esperar aprobación: Latet lee ahora estos miembros con sus
  propias reglas.
- **Un campo que ningún perfil de petición prevé todavía, leído y comprobado.** Un agente dejaba de
  funcionar detrás de Latet cada vez que una nueva versión suya añadía un miembro a sus peticiones,
  hasta que una versión de Latet nombraba ese miembro. Ahora Latet lee un miembro así entero, en cada
  petición, en las que solo comprueba y en las que reescribe, lo comprueba con el mismo rigor que un
  texto que enmascara, y lo envía tal como llegó cuando nada en él se enmascararía y no nombra ningún
  archivo, dirección, conversación guardada ni modelo: un modo, un indicador, un número o un token
  corto pasan, y también un objeto o una lista de ellos. Una dirección web, un archivo, un adjunto,
  texto libre dentro de un elemento propio del proveedor, datos codificados o un valor sensible siguen
  deteniendo la petición, con las palabras de antes. Un miembro así nunca se enmascara, y su nombre
  nunca se registra: el panel incluye *un campo que ningún perfil de petición prevé todavía, leído y
  comprobado* entre lo que dejó pasar una petición, y un valor encontrado en uno de ellos con el tipo
  *Nuevo miembro de la petición*. `unknown_members: refuse` los rechaza como antes, en tus ajustes o
  en la página **Reglas**; los ajustes de un proyecto y el `latet.yaml` de su repositorio solo pueden
  rechazarlos, y con Latet Enterprise las directrices de una empresa pueden bloquear `refuse`.
  `latet doctor` y `latet server status` dicen qué valor está en vigor. Consulta
  [Nuevos miembros de las peticiones](../getting-started/upgrading-to-0-11/#nuevos-miembros-y-valores).
- **El esquema de una herramienta MCP, con su nombre.** Cuando un valor en claro en el esquema de
  parámetros de una herramienta MCP detiene las peticiones de Claude Code, donde el plugin de Latet
  no puede enmascararlo, el error nombra la herramienta y dice qué hacer: dejar pasar el valor si no
  es sensible, o desactivar el servidor. El panel muestra el bloque como *Esquema de parámetros de
  una herramienta*, con su propia explicación. Consulta [Solución de problemas](../troubleshooting/).
- **CLAUDE.md y tu dirección de correo, con Claude Code 2.1.322 y posteriores.** En una sesión
  interactiva, Claude Code lee el contexto del primer mensaje (tus archivos CLAUDE.md, tu memoria, tu
  dirección de correo) antes de iniciar el plugin de Latet, y guarda esa respuesta para toda la
  conversación. El plugin lo retenía entonces, porque aún no sabía adónde van las peticiones, y
  Claude trabajaba toda la sesión sin él; no se enviaba nada en claro. Ahora el plugin hace que
  Claude Code lo vuelva a leer en cuanto lo sabe, y el primer mensaje lo lleva enmascarado. Con
  `claude -p`, el contexto de los hooks SessionStart, que llegaba mientras el plugin aún se iniciaba,
  lo espera unos segundos en lugar de retenerse.
- **La conexión de Claude Code al arrancar.** Al arrancar, Claude Code abre su conexión con una
  llamada `HEAD` a `/api/hello`, sin cuerpo y sin credenciales, y no lee la respuesta. Latet la
  rechazaba, porque ningún perfil la nombraba: no se enviaba nada, pero cada arranque dejaba en
  *Sesiones* una petición bloqueada, mostrada como `/other`, y `latet doctor` la incluía entre las
  llamadas que ningún perfil cubre. Ahora pasa tal como llegó, con un perfil propio,
  `anthropic.hello.1`: solo como `HEAD`, solo hacia el destino de Anthropic, sin parámetros de
  consulta ni cuerpo, y solo con las cabeceras que nombra un perfil.
- **Un secreto hecho de una palabra y solo signos.** Un secreto hecho de una palabra seguida solo de
  signos, como un token bearer (`Bearer abcdefghijk.........`, `Bearer abc---------`) o un valor
  tras `token =`, no podía recibir ningún valor ficticio: Latet tomaba la palabra por un prefijo
  público, como lo es `sk-ant-`, y la conservaba junto con los signos, de modo que el único valor
  ficticio del secreto era el propio secreto. La petición se rechazaba, y también cada petición
  posterior de la misma conversación; no se enviaba nada. Ahora sus letras se sustituyen, como las
  de cualquier secreto.
- **Una dirección y las palabras de alrededor.** Cuando el modelo de nombres no estaba seguro de
  que la ciudad formara parte de una dirección como `via Garibaldi 12 a Bologna`, la calle terminaba
  en la palabra anterior a la ciudad, y el valor ficticio de la calle se llevaba esa palabra
  (`via Mariani 90 p Bologna`). Al principio de una frase, las palabras anteriores a la calle
  (`Abito in via Garibaldi 12`) se enmascaraban con ella. Ahora la calle se enmascara sola, y las
  palabras de alrededor se quedan como están.
- **El valor ficticio de un secreto solo conserva el prefijo del proveedor.** El valor ficticio de un
  secreto conservaba hasta 24 letras, cifras y separadores del principio del valor. En un token cuya
  parte aleatoria contiene `-`, `_` o `.`, eso llegaba hasta la parte aleatoria, y en un valor
  asignado a un nombre (`my-company-prod-…`) conservaba las palabras del valor: esos caracteres
  llegaban al proveedor del modelo dentro del valor ficticio. Ahora un valor ficticio solo conserva
  el prefijo que el proveedor pone delante de cada clave de su tipo (`ghp_`, `sk-ant-api03-`, `AKIA`,
  y el `latet_pat_` propio de Latet), y vuelve a sortear cada una de las demás letras y cifras; un
  secreto de cualquier otro tipo no conserva ninguna de sus letras ni de sus cifras, solo sus signos
  (`-`, `_`, `.`) en su sitio. Un valor ficticio también sorteaba una cifra donde el valor tiene una
  cifra, una mayúscula donde tiene una mayúscula y una minúscula donde tiene una minúscula, así que
  mostraba en qué posiciones una contraseña como `Summertime2024`, o una clave, tiene una cifra, una
  mayúscula o una minúscula. Ahora cada tramo de letras y cifras entre signos se sortea, en cada
  posición, entre todos los tipos de caracteres que contiene: un tramo de cifras hexadecimales entre
  las dieciséis (`9f2c4e…`), `Summertime2024` entre las 62 letras y cifras; un reconocedor tuyo con
  `class: secret` conserva la forma que documenta (`surrogate: shape`: el mismo tipo de carácter en
  cada posición). Un
  valor ficticio que ya está en tu caja fuerte se queda como está, para que una conversación en curso
  vea el mismo valor ficticio; solo un valor que quitas con *Olvidar* recibe un valor ficticio de la
  nueva clase cuando vuelve a aparecer.
- **El puerto de Latet, reservado en Windows.** Hyper-V, WSL y Docker reservan bloques de puertos
  cada vez que Windows arranca, dentro del intervalo de puertos dinámicos de Windows; donde un
  programa ha bajado ese intervalo por debajo de 49152, un bloque puede quedarse con el puerto 5283.
  El daemon no podía iniciarse entonces hasta el siguiente reinicio, y el consejo que daba Latet,
  `latet global-install`, no servía cuando el mismo bloque ocupaba también sus puertos
  alternativos. El nuevo comando `latet reserve-port` reserva el puerto de Latet con una sola
  confirmación de un administrador, para que Windows ya no pueda quedárselo; donde Windows ya lo
  ocupa, pasa Latet a un puerto libre, con los agentes que configuró `latet global-install`, y
  reserva ese. Pregunta antes de cambiar nada, un agente no puede ejecutarlo, y
  `latet reserve-port --remove` quita los puertos que ha reservado. El instalador de Windows lo
  ofrece al terminar donde Windows puede quedarse con el puerto; `latet start`, `latet claude` y los
  demás wrappers lo nombran donde Windows ocupa el puerto; `latet doctor` también lo nombra, con un
  fallo donde Windows ocupa el puerto y un aviso donde Windows puede quedárselo; y
  `latet global-uninstall` ofrece quitar las reservas.
  `latet global-install` busca ahora un puerto libre más allá de los que ocupa Windows, ya no solo
  entre 5284 y 5335, y un puerto que solo está en una exclusión de puertos de un administrador o en
  un intervalo IPv6 ya no se toma por uno que ocupa Windows. Consulta
  [El puerto 5283 ya está en uso](../troubleshooting/#el-puerto-5283-ya-está-en-uso).
- **Los secretos de las sesiones guardadas de tus agentes.** El nuevo `latet leak` lee las sesiones
  que Claude Code, Codex, OpenCode, Copilot CLI, Gemini CLI, Qwen Code y Hermes Agent guardaron en
  este equipo, con los detectores de Latet, y enumera los secretos que contienen en tres listas: en
  claro, sin señal de que Latet los sustituyera, así que pueden haber llegado al proveedor del
  modelo; sustituidos por Latet, cuyo valor ficticio salió en su lugar; y suprimidos. Un secreto
  muestra su tipo, una pista que solo conserva el prefijo público de su proveedor (`ghp_…`), los
  agentes, las sesiones, las carpetas y las fechas, nunca su valor; las claves de un proveedor, las
  primeras que hay que cambiar, van delante. No modifica nada ni necesita red, y la caja fuerte de
  Latet no aprende nada de él. Consulta [Secretos en las sesiones guardadas](../concepts/leaks/).
- **Las versiones en alemán, francés, italiano y español, releídas.** La documentación y el panel en
  alemán, francés, italiano y español se han vuelto a leer frase por frase, cotejándolos con el
  inglés. Donde decían algo distinto, o menos o más, se han corregido, junto con sus términos y su
  redacción.
- **La búsqueda de la documentación en italiano, alemán y francés.** En la documentación en
  italiano, alemán y francés, la búsqueda respondía en inglés (*17 results for eccezione*): Starlight
  solo da sus palabras a la búsqueda en español, y las traducciones de Pagefind nunca llegan a una
  página construida así. Ahora responde en el idioma de la página
  (*17 risultati per eccezione*).
- **Dependencias.** El extra `server` trae PyJWT, que comprueba el token de ID de un inicio de
  sesión con la cuenta de empresa; el nuevo extra `ldap` instala ldap3 y pyasn1, para la
  sincronización de términos desde LDAP; y httpcore, que ya llegaba con httpx, pasa a ser una
  dependencia propia. Los avisos de los componentes de terceros los recogen.
- **Actualizar.**
  - **Un servidor: las tablas cambian.** La 0.15.0 añade las tablas de la Enterprise Edition a la
    base de datos de cada servidor, vacías y sin usar mientras no haya licencia, así que las
    instancias no se pueden sustituir de una en una. Haz una copia de la base de datos con
    `pg_dump` y ejecuta `latet server migrate --check` con la 0.15.0, que dice que las tablas
    cambian; luego detén todas las instancias, ejecuta `latet server migrate` una vez con la 0.15.0 y
    arranca las instancias con ella, como muestra
    [Operación del servidor](../concepts/server-operations/#actualizar-y-añadir-instancias). En el
    ejemplo de Compose, `ghcr.io/latet-ai/latet:latest` es ahora la 0.15.0: descargarla requiere los
    mismos pasos. Entre sus migraciones está la 018 (`server_notes`), donde el servidor anota que
    registró el nuevo valor predeterminado para los nuevos miembros de las peticiones, más abajo:
    `latet server migrate` la aplica con las demás. Para volver atrás, restaura la copia y arranca la
    0.12.1.
  - **Un equipo:** `latet upgrade` (en Docker, `docker compose pull` y luego `docker compose up -d`),
    y nada más: la Enterprise Edition solo funciona en un servidor.
  - **Sin licencia, la Enterprise Edition no cambia nada:** ni páginas Enterprise ni ajustes
    Enterprise. Un script que lee `latet server status` encuentra la edición al final de la línea de
    cada instancia.
  - **Nuevos miembros de las peticiones: cada instalación, servidores incluidos, pasa a `check`; pon
    `refuse` para mantener el rechazo de hoy.** Desde la 0.15.0, un miembro de una petición que
    ningún perfil de petición nombra todavía se lee y se comprueba, ya no se rechaza, sin
    aprobación. Para mantener el rechazo, pon `unknown_members: refuse`: en `config.yaml` en un
    equipo, en los ajustes de una persona o de una clave de API en un servidor, o para todos en las
    directrices de la empresa con Latet Enterprise. En un equipo, `latet doctor` lo dice mientras
    `config.yaml` no tenga esa clave; `latet server status` dice el valor del servidor en una línea
    propia, el primer arranque de la 0.15.0 de un servidor escribe una entrada `setting.defaulted` en
    el registro de administración, y una aprobación que vuelve a pasar unos ajustes de `refuse` a
    `check` escribe `setting.loosened`.
  - **Para probar Latet Enterprise:** pide una prueba escribiendo a
    [info@latet.ai](mailto:info@latet.ai) y, para la sincronización de términos desde LDAP, instala
    el extra `ldap`.
  - **Las palabras de las claves no se rehacen:** la 0.15.0 no rehace las palabras de ninguna clave de
    API.

## 0.12.1 (2026-11-09)

- **Un destino alcanzado en sus otras direcciones.** En un servidor, un destino propio de una
  persona cuyo nombre tiene varias direcciones se alcanza en la siguiente, en el orden que da el
  sistema, cuando la conexión a la primera se rechaza o no se logra a tiempo, antes de que salga
  nada de la petición. Un sistema puede dar primero la dirección IPv6 de un nombre (Windows lo hace
  con `localhost`), y un proveedor que responde solo en su dirección IPv4 se alcanza entonces allí;
  una conexión todavía abierta a una de ellas se usa primero, así que, mientras esa conexión siga
  abierta, una dirección que rechaza cuesta su tiempo una sola vez. Solo se prueban las direcciones
  comprobadas en esa misma resolución, ocho como máximo, en el tiempo que tiene una conexión; una
  petición que alcanzó una nunca se envía a otra, y un nombre con cualquier dirección dentro de la
  red del servidor se sigue rechazando.
- **Una restauración rechazada mientras cambian los ajustes ya no se registra.** Una restauración
  por la API de aplicaciones se rechazaba (`503`, *send it again*) cuando los ajustes de la clave
  empezaban a aplicarse mientras se preparaba su respuesta. No devolvía nada, pero aun así dejaba
  una entrada `apps.unmasked` en el registro de administración, y su nuevo intento una segunda. Una
  restauración rechazada al llegar, porque los ajustes ya se estaban aplicando, no dejaba ninguna.
  Ahora la entrada solo se escribe para una restauración que recibe respuesta, así que cada entrada
  es una restauración que devolvió sus textos. Un análisis, un enmascaramiento o una restauración
  rechazados mientras se preparaba su respuesta tampoco se cuentan ya en `latet_apps_texts_total` y
  `latet_apps_values_total`.

## 0.12.0 (2026-11-09)

- **Una petición cuyos ajustes cambian antes de salir.** Una petición cuyos ajustes cambian entre su
  decisión y su envío se rechaza como una cuyos ajustes cambiaron mientras se preparaba: a su agente
  se le dice que la envíe de nuevo y el historial registra un rechazo, donde antes recibía un `500`
  *Latet could not send this request as it was decided* y se registraba como un intercambio. Una
  petición preparada y enviada mientras un guardado todavía se está aplicando ya no sale con los
  ajustes aplicados a medias: se prepara de nuevo cuando están todos en su sitio, o se rechaza del
  mismo modo. Un guardado que falla a medio camino vuelve a poner los ajustes de antes; si ni siquiera
  esos pueden volver, cada petición se rechaza del mismo modo hasta que un guardado posterior salga
  bien o Latet vuelva a arrancar.
- **Cabeceras nuevas de Claude Code.** En una petición que Latet solo comprueba (Claude Code,
  Bedrock, Vertex), una cabecera `anthropic-*` que ningún perfil nombra todavía, o un valor de
  `anthropic-beta` de forma nueva, pasa una vez leída por la comprobación final, mostrada como *solo
  comprobada*, como ya ocurre con un miembro nuevo del cuerpo que contiene texto; una cabecera
  `x-claude-code-*` nueva se quita y se cuenta. Claude Code sigue funcionando con una versión que
  añade una antes de que Latet la nombre. Un secreto o un valor tuyo en una de estas cabeceras se
  sigue rechazando.
- **Actualizar un servidor desde la 0.10.** Calcular las huellas de una caja fuerte guardada por la
  0.10 ya no ocupa una de las dos construcciones de índice de una instancia: los índices de las
  demás identidades se construyen mientras tanto, y solo a las identidades cuyas huellas aún no
  están todas calculadas se les responde con la búsqueda en PostgreSQL, como dicen los pasos de la
  actualización.
- **Python 3.14.** Latet funciona también con Python 3.14, con el que se prueba igual que con 3.12 y
  3.13. Una instalación nueva en un ordenador sin Python recibe 3.14; `latet upgrade` pasa un Latet
  ya instalado a 3.14 solo donde ya hay un 3.14.

## 0.11.1 (2026-11-06)

- **Las cabeceras de indicación de Claude Code.** Configurado para enviar sus cabeceras de indicación a
  las pasarelas (`CLAUDE_CODE_GATEWAY_HINT_HEADERS=1`), Claude Code ya no se rechaza tras una
  compactación o una llamada a una herramienta: `x-claude-code-compaction` y
  `x-claude-code-context-compacted` pasan, limitadas a sus tres valores, y
  `x-claude-code-prev-tool-durations`, que nombra las herramientas ejecutadas, se quita y se cuenta,
  como los id de sus subagentes.
- **Una petición enviada mientras cambian los ajustes.** Una petición preparada mientras sus ajustes
  se aplicaban de nuevo (un guardado, o en un servidor un cambio compartido) se prepara de nuevo con
  los nuevos, como Latet ya hacía cuando solo cambiaban las reglas, en lugar de rechazarse con
  *could not account for every part of this request*. Una petición cuya ruta cambió mientras tanto,
  o cuyos ajustes cambiaron después de prepararla, sigue sin enviarse, y a su agente se le dice que
  los ajustes cambiaron y que la envíe de nuevo; el historial, el registro y el panel dicen lo
  mismo, con un motivo propio.
- **Una respuesta transmitida entera se registra entera.** Una respuesta transmitida que llegó entera a
  su cliente se registra entera aunque el cliente cierre la conexión justo después, como ya ocurría
  con un turno de WebSocket; antes, el historial la mostraba como un error, sin su texto.
- **Un WebSocket que el proveedor rechaza queda en el historial.** Un WebSocket cuyo handshake el
  proveedor rechaza (`401`, `403`) o redirige, o cuyo proveedor no se alcanza, se registra en el
  historial como la misma respuesta por HTTP; antes no dejaba registro.
- **El índice de excepciones de peticiones del servidor.** Un espacio construido en varios workers o
  instancias a la vez ya no reescribe cada vez el índice de excepciones de peticiones de la identidad:
  se escribe solo cuando cambió, uno a la vez, así que el registro ya no avisa de que no se escribió,
  y `latet server status` nunca lista una excepción revocada mientras tanto.
- **Una ruta que desaparece entre dos intentos de AWS.** Cuando una ruta de Bedrock se quita entre los
  dos intentos de AWS de una petición (al primero se respondió con un token caducado), al agente se le
  dice que no se envió ningún otro intento y que el primero pudo llegar, en lugar de solo *no
  upstream for this path*.
- **Quién aprobó una excepción de petición.** Una excepción aprobada cuyo `issuer` (quién la aprobó)
  se cambió a mano vuelve a esperar aprobación, aunque su hora de aprobación también se haya
  adelantado; antes, esa hora adelantada la mantenía en vigor con el nuevo `issuer`.

## 0.11.0 (2026-11-05)

Latet 0.11.0 bloquea las solicitudes de forma predeterminada cuando una parte de la ruta, los
parámetros de consulta, las cabeceras o el cuerpo no está inspeccionada ni autorizada explícitamente.
Un cuerpo vacío no basta para permitir una solicitud. Las credenciales necesarias del proveedor y los
componentes firmados se conservan según las reglas definidas. Revisa las rutas y las excepciones
limitadas antes de actualizar; las llamadas antes enviadas sin inspección pueden quedar bloqueadas.
El panel identifica las partes no inspeccionadas permitidas explícitamente. Un rechazo solo le dice
al agente que no se envió nada cuando no salió nada: cuando se rechaza un segundo intento después de
que un primero llegara al proveedor, al agente se le dice que no se envió ningún intento más y que el
primero pudo llegar. [Pasar a la 0.11](../getting-started/upgrading-to-0-11/) explica qué comprobar
primero, y `latet doctor` enumera lo que se detendrá.

- **Lo mismo en un equipo y en un servidor.** Un equipo rechaza ahora lo que rechazaba un servidor de
  Latet: una petición cuyo cuerpo Latet no lee, contenido en una forma que no lee, un frame de
  WebSocket que no es un turno. Las definiciones de herramientas de Claude Code también se comprueban
  en un equipo. En un equipo, el cuerpo de una petición tiene un límite de 32 MiB.
- **Llamadas sin cuerpo.** La lista de modelos y la lectura de un modelo pasan en cada proveedor que
  Latet conoce, incluidos los perfiles de inferencia de Bedrock, y se leen sus parámetros de consulta.
  Cualquier otra llamada se rechaza, sin nombrar ninguna ruta tuya: archivos, subidas, lotes, audio,
  generación de imágenes, moderación, una respuesta guardada, las lecturas de una caché de Gemini.
- **Cabeceras y parámetros de consulta.** Cada uno se lee con una regla propia. Una cabecera que
  ningún perfil nombra se rechaza, y su nombre solo se le dice al agente. Las cabeceras de telemetría
  y de trazado de los SDK (`x-stainless-*`, `traceparent`, `amz-sdk-*` del SDK de AWS,
  `x-goog-api-client`), los id de los subagentes de Claude Code y los valores que copia de su entorno
  (`x-claude-code-agent-id`, `x-claude-remote-session-id`...), y `x-codex-turn-metadata` y
  `x-openai-subagent` de Codex se quitan y se cuentan en el panel, y un `401` o un `403` que siga lo
  dice ([la lista](../getting-started/upgrading-to-0-11/#las-cabeceras-que-quita-latet)). En una petición que Latet solo comprueba, el cuerpo sigue saliendo byte a
  byte. Un cuerpo de petición comprimido sale comprimido de nuevo a partir de lo que Latet leyó,
  nunca tal como llegó, así que un nombre de archivo en su cabecera gzip o los bytes tras sus datos
  comprimidos nunca llegan al proveedor; en una petición que Latet solo comprueba, un cuerpo
  comprimido se rechaza, con palabras que dicen que se envíe sin comprimir. Un parámetro de consulta que ningún perfil nombra se rechaza, y su nombre solo se le dice al
  agente. Una petición rechazada por una cabecera, un parámetro de consulta o su ruta queda en el
  historial con esa categoría, sin cabeceras; un WebSocket rechazado así se cierra con el código 1008
  y un motivo que dice lo mismo. Las cabeceras que
  defines para un agente (`ANTHROPIC_CUSTOM_HEADERS`, `http_headers` de Codex,
  `COPILOT_PROVIDER_HEADERS`) se rechazan hasta que una excepción las nombre.
- **Cada miembro del cuerpo.** Un miembro que ningún perfil nombra se rechaza, diciendo dónde está,
  nunca su nombre; en una petición que Latet solo comprueba (Claude Code, Bedrock, Vertex), un miembro
  nuevo que contiene texto pasa una vez comprobado, mostrado como *solo comprobada*. `client_metadata`
  de Codex se quita antes de enmascarar la petición. Los id de modelo pasan en las formas que
  documentan sus proveedores; un ARN de Bedrock, un proyecto de Vertex, el nombre de modelo propio de
  una pasarela o una `api-version` se enumeran antes en `request_resources`. En OpenRouter un modelo
  pasa como `anthropic/`, `openai/` o `google/` seguido de un modelo de ese proveedor, o como
  `openrouter/auto`; el modelo de otro proveedor también se enumera antes allí.
- **Lo que devolvió el proveedor.** Las firmas del razonamiento, el razonamiento cifrado, las
  compactaciones y los resultados de búsquedas web pasan cuando Latet los vio llegar del proveedor en
  esa conversación, en cualquier instancia de un servidor; tras un reinicio del daemon de un equipo,
  una regla integrada deja pasar los campos cifrados del propio proveedor, solo en los turnos del
  modelo y solo hacia la dirección del proveedor. Una conversación a través de una pasarela de empresa
  que reenvía las firmas del razonamiento se rechaza después de un reinicio.
- **Las herramientas y el código de Google en Gemini.** El código que Google ejecuta para el modelo
  y lo que ese código imprimió, y las entradas y salidas de las herramientas integradas de Google
  (Google Search, contexto de URL, Maps, File Search), ahora se enmascaran, como la llamada a una
  función y su resultado; la 0.10 los dejaba como se habían escrito. El razonamiento del modelo
  sigue quedando como el modelo lo escribió.
- **Imágenes y documentos.** Una petición con una imagen solo se envía cuando Latet ha leído su texto:
  sin reconocimiento de texto, o con `ocr: off`, se rechaza con palabras que nombran
  `latet ocr install`. `images: allow` ya no envía una imagen que Latet no haya leído, y los
  documentos, el audio y las imágenes indicadas por su dirección se rechazan. En una petición que
  Latet solo comprueba, cada byte de una imagen tiene que tener explicación: la ubicación de una foto,
  las notas del fabricante de una cámara, una miniatura, una segunda imagen y el vídeo de una foto en
  movimiento se rechazan, con el modo de quitarlos, y una imagen WebP original se rechaza; los códigos
  QR no se descodifican. Las peticiones que Latet reescribe envían las imágenes reescritas, sin sus
  metadatos.
  En un servidor cuyo reconocimiento de texto no está disponible (no pudo cargarse),
  `latet_ocr_unread_total{reason="unavailable"}` cuenta una vez cada petición o turno de WebSocket
  rechazado, lleve las imágenes que lleve.
- **Un proyecto en el que Latet está desactivado no envía nada.** Sus peticiones se rechazan, por HTTP
  y por un WebSocket, con palabras que dicen cómo activar Latet ahí o llegar directamente al
  proveedor. `latet project off` y el interruptor del panel lo dicen antes.
  `latet serve --passthrough` ya no existe: la opción oculta termina con un mensaje.
- **Proyectos de confianza y declarados.** Una carpeta que nombra una petición (`x-latet-project`, la
  carpeta de trabajo que escriben Codex, OpenCode y Gemini CLI) solo añade protección: las
  relajaciones y las excepciones de petición de su proyecto no se aplican, y un proyecto declarado que
  está desactivado se rechaza. Un proyecto es de confianza gracias al vínculo del plugin de Claude
  Code, que termina tras 30 minutos sin llamadas, o gracias a una clave de lanzamiento. Las llamadas de
  Claude Code antes de la primera llamada del plugin se deciden solo con tus propias reglas.
- **Claves de lanzamiento.** `latet claude`, `latet codex`, `latet opencode`, `latet gemini` y
  `latet copilot` dan al agente una clave secreta de ese lanzamiento, en su propio ajuste de cabeceras,
  que Latet comprueba y quita; Codex en sus proveedores integrados, Codex anterior a la 0.115,
  OpenCode anterior a la 1.19.5, Gemini CLI en modo ACP, Copilot CLI fuera de Chat Completions y
  `latet run` no pasan ninguna, y el comando que los lanza lo dice en
  una frase. Una clave vigente en la salida de una herramienta se enmascara como el token de Latet. El
  panel muestra para cada petición si su proyecto era de confianza o declarado, y su lanzamiento:
  *Iniciado por Latet, clave verificada*, *Iniciado por Latet, falta la clave*, *Vinculado por el
  plugin de Claude Code* o *No iniciado por Latet*; `latet doctor` nombra los agentes vistos sin su
  clave, y un Codex, un OpenCode o un Gemini CLI demasiado antiguo para llevar una.
- **Excepciones de petición.** `request_exceptions` nombra exactamente lo que deja pasar (una
  cabecera, un parámetro de consulta o un miembro del cuerpo, en un destino y un perfil de petición),
  para todas tus peticiones o, con un vínculo de confianza, para un proyecto. Cada una espera tu
  aprobación, dura 30 días de forma predeterminada y 90 como máximo, con un aviso siete días antes de
  que acabe, o se hace permanente a propósito, marcada como tal y enumerada por `latet doctor` y
  `latet server status`. Una revisión de un perfil que cambia lo que nombra una excepción la suspende
  hasta que vuelvas a aprobarla. En la 0.11.0 ninguna excepción se aplica a un WebSocket, ni a
  un miembro del cuerpo dentro de un elemento del proveedor o en la fuente de una imagen, y ninguna
  nombra una ruta entera: el panel no ofrece ninguna ahí. Con el historial desactivado, las peticiones que dejó pasar cada una se
  cuentan en memoria, y se suman entre las instancias de un servidor. Un servidor guarda en
  PostgreSQL un índice de las excepciones aprobadas de cada persona, que lee `latet server status`:
  solo ids, tipos de alcance, fines y estados, nunca lo que nombra una excepción ni su descripción.
- **Cobertura visible.** Cada intercambio del panel dice cómo se cubrió su petición: bloqueada, cada
  parte leída, o dejada pasar por una regla o una excepción nombrada, con las cabeceras y los miembros
  que quitó su perfil y su perfil de petición. Un intercambio registrado antes de la 0.11 nunca se
  muestra como verificado: dice *Registrada por una versión anterior de Latet. No consta cuánto de
  esta solicitud leyó, así que no figura como verificada.* Tampoco uno que dejó pasar una parte sin
  leerla, ni una comprobación del plugin de Claude Code.
- **Lo que guardan los registros.** Los registros, los metadatos del historial y los registros de las
  decisiones de un servidor guardan categorías fijas y plantillas de ruta, nunca el nombre de una
  cabecera o de una herramienta, un valor ni la ruta de una petición tal como se envió.
- `latet doctor`, y el primer arranque del daemon con la 0.11 en su registro, enumeran por tipo y por
  número lo que la 0.11 detiene y la 0.10 enviaba: los proyectos en los que Latet está desactivado, el
  reconocimiento de texto sin instalar o desactivado, `--passthrough` en una entrada que arranca Latet,
  y las llamadas de tu historial que ningún perfil cubre.

- Las carpetas de los proyectos en tus ajustes se guardan en forma canónica: barras invertidas y letra
  de unidad en mayúscula en Windows, y sin separador final (`C:/work/shop/` se guarda como
  `C:\work\shop`). El id de cada proyecto no cambia, ni tampoco los ajustes que se le aplican.

- La caja fuerte de una persona en un servidor se mantiene entera en memoria cuando tiene 35.000
  valores o menos al construirse su espacio (unos 1,6 KB por valor en cada instancia y cada worker que
  atiende a la persona, contados en la memoria del espacio): los textos de la persona se enmascaran
  sin preguntar sus valores a PostgreSQL, unas dos veces más rápido que buscándolos. Por encima de
  35.000 valores, el espacio de una persona guarda en memoria los valores que la persona usó por
  última vez (`key_working_values`) y encuentra cualquier otro en PostgreSQL, como hace el de una clave
  de API: el espacio de una persona de 200.000 valores ocupa 24 MB, donde el de la 0.10.0 ocupaba 495.
  En los dos casos, cada petición pregunta primero a PostgreSQL qué cambiaron las demás
  instancias, de modo que un valor guardado u olvidado en una instancia lo ve la siguiente petición en
  cualquier otra ([Operación del servidor](../concepts/server-operations/)).
- **Un servidor enmascara más deprisa.** Los detectores pasan menos patrones por cada texto, los
  textos de una llamada de la API para aplicaciones se leen juntos, y una instancia encuentra los
  valores de una clave de API o de una persona mediante huellas de las palabras de su caja fuerte que
  guarda en memoria (unos 15 MB por un millón de valores), y pregunta a PostgreSQL solo por las
  palabras que pueden ser un valor o un valor ficticio. Medido en una instancia del equipo de la
  documentación, una clave de API de 200.000 valores enmascara 871 líneas de registro por segundo y
  restaura 2.960, donde la 0.10.0, medida de la misma manera, enmascaraba 350 y restauraba 2.114; una
  de 1.000.000 de valores 773 y 2.967, frente a 304 y 2.014; una clave nueva enmascara 191, frente
  a 153. El objetivo de 1.000 líneas por segundo con esos tamaños no se alcanza
  ([Velocidad](../applications/#velocidad)).
- **La actualización detiene el servidor una vez.** La 0.11 añade a cada fila de palabra de una caja
  fuerte un sitio para su huella y para el número del cambio que la escribió por última vez: detén
  cada instancia y cada
  worker, ejecuta `latet server migrate` una vez y arráncalos con la 0.11. Una caja fuerte guardada
  por la 0.10 recibe sus huellas tras el reinicio, en segundo plano, una vez, una instancia cada vez,
  mientras sus peticiones y llamadas se responden mediante la búsqueda en PostgreSQL, más despacio,
  sin rechazar ninguna; luego cada instancia construye su índice de las huellas, en 1,5 segundos para
  1.000.000 de valores ([Actualizar un servidor](../applications/#actualizar-un-servidor)).
- `latet server migrate`, y `latet server init` sobre tablas a las que les toca una migración, no
  cambian nada mientras una instancia del servidor está viva, de la 0.10 o de la 0.11, o mientras
  Valkey no responde: dicen cuántas instancias están vivas y de qué versión, y terminan con 2. Una
  instancia de la 0.10 cuenta como viva durante 30 segundos después de detenerse. Una vez aplicadas
  las migraciones vuelven a preguntar, y cuando una instancia se ha puesto viva entretanto lo dicen y
  terminan con un error (`migrate` 1, `init` 2): una instancia de la 0.10 que siguiera en marcha sobre
  las tablas de la 0.11 seguiría sirviendo peticiones sin leerlas como lo hace la 0.11.
- `latet server status` lista una instancia de Latet 0.10 todavía viva junto a las de la 0.11, por su
  id, como Latet 0.10 o anterior, y dice cuándo su lista se cortó en su límite (`instances: the list
  is partial, cut at its bound: an instance may be alive and not listed`, e `instances_whole` false
  en su respuesta).
- **Leer cada parte de una petición cuesta tiempo.** Medido en una instancia, como mediana, frente a
  la misma versión sin esa lectura: una petición de chat pequeña tarda alrededor de 1 ms más en un
  equipo (2,02 ms frente a 0,94) y en un servidor (6,99 ms frente a 5,95); una petición de 4.000
  huecos tarda 3,8 veces más en un equipo (362 ms frente a 96) y 1,4 veces en un servidor; una
  petición de 500 textos ya enmascarados y uno nuevo 2,8 veces en un equipo (36 ms frente a 13) y
  1,16 veces en un servidor.
- `latet server run --workers N` (o el ajuste `workers`) ejecuta N instancias del servidor en una máquina, en el
  mismo puerto, cada una en un proceso propio, para que un servidor use más de sus núcleos. En Linux cada worker
  escucha en el puerto con un socket propio, y el kernel reparte las conexiones nuevas entre ellos según un hash
  de las direcciones y los puertos de cada conexión: muchas conexiones se reparten de forma uniforme, unas pocas
  de larga duración, como las de un equilibrador de carga, pueden caer de forma desigual. El proceso que arranca
  los workers mantiene el puerto todo el tiempo, y solo los programas que se ejecutan con el usuario del
  servidor pueden escuchar ahí junto a ellos, así que ese usuario solo ejecuta Latet. Medido en Linux a través
  de la API para aplicaciones, ocho workers enmascaran 6,28 veces lo que uno y restauran 5,21 veces, y cada uno
  ocupa de 185 a 227 MB con el espacio de una clave de API de 200.000 valores. Varios workers se rechazan en
  Windows, y en macOS comparten un socket ([Operación del servidor](../concepts/server-operations/), Varias
  instancias en una máquina).
- Corregido: `latet upgrade` solo nombraba, en lo que instalaba, la detección de nombres y el texto en
  imágenes, y uv, que instala una herramienta con exactamente los extras que nombra su requisito,
  quitaba los demás: un servidor instalado con `latet[server]` que actualizaba perdía psycopg y redis,
  y `latet server run` se negaba entonces a arrancar. La actualización nombra ahora cada extra que
  tiene el Latet instalado, tal como los enumera el registro de uv de su instalación (donde ese
  registro falta o no se puede leer, cada extra cuyos paquetes están todos instalados), junto a la
  detección de nombres y el texto en imágenes; donde esos dos no se pueden instalar, los demás extras
  se quedan. `--to` y la ventana propia de la actualización en Windows también los conservan, y lo
  mismo los instaladores, ejecutados de nuevo sobre un Latet instalado con otros extras, tal como uv
  los enumera (un uv demasiado antiguo para enumerarlos no da ninguno, como antes).

  Una actualización ejecuta el código de la versión instalada, así que un Latet hasta la 0.10.4 sigue
  nombrando solo la detección de nombres y el texto en imágenes al pasar a esta versión. Un servidor
  con la 0.10.4 o anterior toma por tanto esta versión una vez por otra vía: el comando con el que se
  instaló, que nombra `server` y sus carpetas `UV_*`, o el instalador descargado de nuevo de GitHub y
  ejecutado con esas variables. Un servidor cuya actualización ya quitó `server` lo recupera con ese
  comando ([Operación del servidor](../concepts/server-operations/), Actualizar un Latet instalado
  como servicio del sistema). Donde falta el extra, `latet server run` da ahora ese comando con los
  demás extras dentro, y `latet upgrade` y la Solución de problemas dicen qué extras nombra
  `LATET_SOURCE` para una instalación a mano.
- Corregido: `latet upgrade` instalaba en la carpeta de herramientas propia de uv, fuera cual fuera la
  carpeta del Latet en ejecución: un servidor instalado con un `UV_TOOL_DIR` propio, como dice
  Operación del servidor, nunca se actualizaba, y se instalaba y arrancaba un segundo Latet en la
  carpeta personal de la cuenta que ejecutaba el comando. `latet upgrade` se detiene ahora ahí antes
  de que cambie nada, y muestra en su lugar el comando que hay que ejecutar, con las carpetas que
  encontró. Operación del servidor tiene una sección nueva sobre cómo actualizar un Latet instalado
  como servicio del sistema, e Instalación remite a ella a un servidor.

## 0.10.4 (2026-11-04)

- Corregido: en Windows, la detección local de nombres podía dejar de encontrar nombres cuando Latet
  se ejecutaba dentro de una aplicación instalada como paquete, como la aplicación de escritorio de
  Claude. Windows guarda los archivos de una aplicación así en una carpeta propia de la aplicación
  (`...\Packages\Claude_...\LocalCache\Local\latet`) y los muestra en el lugar de siempre, así que
  la carpeta del modelo de nombres podía encontrarse en el lugar de siempre mientras sus archivos
  estaban en la carpeta de la aplicación, también cuando se llegaba a ella a través de un enlace al
  lugar de siempre. ONNX Runtime, desde la versión 1.24 (una instalación recibe ahora la 1.30.0), se
  negaba entonces a cargar el modelo ("External data path escapes model directory"), y las
  peticiones seguían con los nombres en claro: solo el registro del daemon decía que el modelo local de nombres
  no se podía cargar. Latet abre ahora el modelo desde el lugar donde está realmente su archivo, y
  los nombres se vuelven a encontrar. En todos los demás casos, el modelo se carga como antes.

## 0.10.3 (2026-10-29)

- Corregido: en un servidor de Latet, un guardado de los ajustes que comprueba los nombres de los
  destinos (desde el panel o desde la administración) iniciaba la búsqueda del nombre siguiente después
  de que una búsqueda hubiera agotado todo el tiempo del guardado, cuando el reloj del sistema aún no
  había avanzado (visto en Windows). Ahora no inicia ninguna: esos nombres se comprueban cuando el
  servidor se conecta, como ya pasaba con los nombres que no responden a tiempo.
- La página de [seguridad](../security/) explica cómo agrupa Latet las peticiones en conversaciones:
  las cabeceras y los campos que lee, el principio del historial que usa cuando no hay ninguno, por qué
  dos chats que empiezan igual pueden compartir una conversación y restaurar cada uno los valores del
  otro, y que cada identidad de un servidor tiene su propia caja fuerte y sus propias conversaciones.
- Una versión solo se publica después de que la CI completa de su commit exacto en `main` haya salido
  bien: el flujo de publicación lo comprueba antes de construir nada, y si no, se detiene. La página
  nueva [Publicar Latet](../releasing/) describe los pasos, las guías para contribuir remiten a ella, y
  la plantilla de pull request pregunta qué comprobaciones se ejecutaron, quién revisó el cambio y
  dónde están las pruebas.

## 0.10.2 (2026-10-28)

- Corregido: un secreto de menos de doce caracteres (`password=1234`, `token=ab12f3`) recibía un valor
  ficticio de su misma forma, cuatro cifras o seis cifras hexadecimales, que un texto posterior podía
  contener por casualidad dentro de un id o un número. El unmask de la API de aplicaciones, que lee
  cada valor ficticio de la caja fuerte de una clave, ponía entonces ahí el secreto: una línea de
  registro que nunca lo había contenido volvía cambiada (`request_id=347bf309420a2290` como
  `347bf573020a2290`), y su mask tomaba el valor ficticio encontrado dentro de una palabra por un valor
  propio. Un secreto así recibe ahora un valor ficticio más largo de los mismos tipos, con sus signos
  en su sitio: quince cifras para un número (con su signo y su separador decimal, para que un número
  JSON siga siendo un número), doce cifras hexadecimales para un valor hexadecimal, y si no, doce
  letras y cifras. Un secreto de doce caracteres o más, y los datos personales, conservan valores
  ficticios de su forma. Un valor ficticio corto dado antes (ocho caracteres o menos) se queda, como
  cualquier valor ficticio. Una conversación, en un equipo o en un servidor, lo devuelve a su sitio
  como antes, también dentro de una palabra, porque solo restaura los valores ficticios que se le
  mostraron. El unmask de la API de aplicaciones solo lo devuelve donde está como palabra entera, sin
  letra, cifra ni guion bajo al lado: donde el valor de un secreto así se enmascaró dentro de una
  palabra o un número más largos (`postgres` en `postgresql://`, `1234` en `order_id=9912343`), unmask
  deja ahí su valor ficticio. Un valor ficticio de 9 a 11 caracteres se devuelve como antes en todas
  partes. Un reconocedor tuyo de la clase `secret` conserva el valor ficticio que da su regla, de la
  forma del valor; uno de ocho caracteres o menos se devuelve como un valor ficticio corto dado antes.
  Actualiza cada instancia de un servidor: una que todavía ejecute la 0.10.0 da valores ficticios
  cortos a los secretos cortos nuevos, y esos también se quedan.
- Corregido: una petición que Latet rechaza antes de enmascararla (su enmascaramiento falla o, en un
  servidor, su cuerpo se descodificaría por encima de `max_request_mb`) aparecía en el Historial como
  enviada sin leer, con un error, aunque no se había enviado nada. Ahora aparece como bloqueada y no
  enviada, con su motivo en las palabras de Latet y el tamaño de su cuerpo, y en un servidor la métrica
  de las paradas (`latet_agent_stops_total`) la cuenta.
- Corregido: un texto enmascarado antes de que la caja fuerte aprendiera un valor alrededor de un valor
  ya enmascarado en él dejaba en claro el resto de ese valor cuando se enmascaraba de nuevo. Un IBAN
  pegado a letras por los dos lados (`MarioIT60X0542811101000000123456Ferri`) que contenía un secreto
  conocido por la caja fuerte solo tenía enmascarado ese secreto; una vez que un texto posterior había
  enseñado a la caja fuerte el IBAN entero, el mismo texto enmascarado de nuevo como se había
  enmascarado antes (por una llamada posterior a las aplicaciones, en una conversación nueva, o dentro
  de la misma llamada o petición) seguía mostrando los demás caracteres del IBAN. Un nombre aprendido
  entero (`Mario Rossi`) alrededor de un apellido enmascarado antes (`Rossi`) dejaba `Mario` en claro
  del mismo modo. La comprobación final no lo detenía, porque ningún valor entero estaba en claro. Un
  texto así se enmascara ahora de nuevo, entero. También se enmascara de nuevo el texto de una
  conversación que nunca salió (su petición bloqueada o abandonada); uno que salió se vuelve a enviar
  tal como salió, como antes.
