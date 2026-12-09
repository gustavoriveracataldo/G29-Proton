# G29 y freno de mano Arduino para GE-Proton11-12

Variante de **GE-Proton11-12** que permite invertir por juego los pedales del
Logitech G29 (`046d:c24f`), conservando los arreglos HID y Force Feedback de
[s8n/proton-g29](https://github.com/s8n/proton-g29). La inversión de pedales está
desactivada por defecto. No utiliza dispositivos virtuales externos ni modifica los ejes
de Linux. También permite ajustar el rango e invertir un eje de un freno de
mano USB, seleccionado explícitamente por dispositivo y eje.

Incluye la corrección de las fuerzas continuas que utiliza **GT4Recomp**:
el test del launcher podía funcionar mientras el volante quedaba sin fuerza
durante la carrera. El arreglo se aplica automáticamente al compilar SDL3.

La base se verificó el **11 de noviembre de 2026**: la última publicación de
[GE es GE-Proton11-12](https://github.com/GloriousEggroll/proton-ge-custom/releases/tag/GE-Proton11-12),
del 3 de noviembre. La última publicación oficial de
[Valve es Proton 11.0-2e](https://github.com/ValveSoftware/Proton/releases/tag/proton-11.0-2e),
del 9 de octubre. Se eligió GE por su base Wine más reciente y porque ya está
instalado en el equipo. Los commits exactos y el SDK están en `sources.json`.

## Uso en Steam

1. Cierra el juego. Después de instalar esta variante, reinicia Steam para que
   aparezca en la lista de herramientas de compatibilidad.
2. En **JDM → Propiedades → Compatibilidad**, selecciona
   **GE-Proton11-12-G29-pedals**.
3. En **General → Opciones de lanzamiento**, escribe:

   ```text
   G29_INVERT_PEDALS=all %command%
   ```

También puedes usar:

```text
G29_INVERT_PEDALS=throttle %command%
G29_INVERT_PEDALS=brake,clutch %command%
G29_INVERT_PEDALS=off %command%
```

Los nombres se escriben en minúsculas. Se aceptan combinaciones de `throttle`,
`brake`, `clutch` y `all`. `off` se usa solo. Una opción desconocida o una lista
mal formada desactiva toda la inversión y deja un aviso de Wine. Quitar la
variable también la desactiva.

## GT4Recomp: Force Feedback en carrera

Selecciona **GE-Proton11-12-G29-pedals** para GT4 Recomp en Steam y configura
el G29 en **Settings → Wheel** del launcher. La corrección del FFB está
activada por defecto; no necesita opciones de lanzamiento de diagnóstico.
Abre el juego desde el launcher normal.

GT4 pide efectos con repeticiones infinitas. El controlador SDL convertía
ese contador a un entero negativo y detenía el efecto en lugar de iniciarlo.
El parche conserva el contador sin signo, incluidos los efectos finitos y la
orden de parada. Se comprobó físicamente con **G29 y GT4Recomp 1.3.0-rc16 de
64 bits el 13 de noviembre de 2026**. El parche también se aplica al compilar
32 bits, cuya prueba física queda pendiente.

Los detalles del arreglo, la compilación y las pruebas están en
[docs/sdl.md](docs/sdl.md#fuerzas-continuas-de-gt4recomp).

## Freno de mano Arduino

El freno conectado se identifica como **Arduino Leonardo `2341:8036`**.
Aunque su firmware anuncia ocho ejes, la prueba física confirmó que el freno
usa el **índice SDL 7**, correspondiente a `ABS_RUDDER` en Linux. Se observaron
valores de `0..255`; suelto devuelve `0` y accionado llega a `255`.

Si JDM lo muestra al 100% al soltarlo, prueba primero:

```text
HANDBRAKE_AXIS=2341:8036:7:normal %command%
```

Si los pedales G29 ya funcionan con el Proton instalado, conserva su
configuración y usa solo la opción del Arduino mostrada arriba.

`normal` presenta únicamente ese eje como unsigned `0..65535`: reposo `0`,
accionado `65535`. Evita que un juego que lee HID interprete un valor negativo
de SDL como un entero enorme. No invierte físicamente el recorrido.

Para invertir además el sentido del freno:

```text
HANDBRAKE_AXIS=2341:8036:7:invert %command%
```

`invert` intercambia los extremos: reposo `65535`, accionado `0` en este
Arduino. Si el freno ya entrega el recorrido correcto, usa `normal`.
Si un juego también necesita invertir los pedales G29, puedes combinar ambas
opciones añadiendo `G29_INVERT_PEDALS=all` antes de `HANDBRAKE_AXIS`.

El formato general es `HANDBRAKE_AXIS=vvvv:pppp:N[:normal|:invert]`:
VID/PID hexadecimal de cuatro dígitos y eje SDL original empezando en cero.
Omitir el modo equivale a `normal`. `HANDBRAKE_AXIS=off`, quitar la variable o
un valor inválido desactiva el ajuste. Los controladores tratados como
GameController/XInput y el G29 quedan excluidos de esta opción.

El ajuste conserva los otros ejes y botones. Si conectas dos placas con el
mismo VID/PID, seleccionará ese eje en ambas; el VID/PID de un Arduino
identifica la placa y no un firmware exclusivo. Cierra todos los procesos del
juego antes de cambiar la opción. No se modifica el firmware del Arduino.

Estas variables funcionan **únicamente con la variante construida aquí**. Los
Proton originales no la implementan. Wine lee la opción al crear el dispositivo;
cierra todos los procesos del juego/prefijo antes de cambiarla. Otros juegos
en prefijos separados conservan su configuración. Procesos que compartan un
mismo prefijo y servidor Wine comparten también el dispositivo; no se promete
aislamiento entre ellos.

La ruta cubierta es **SDL → winebus → HID de Wine → Raw Input/DirectInput**.
El paso directo por HIDRAW evita esta transformación. Steam Input o un remapeo
que sustituya la identidad física del G29 puede impedir que el filtro lo
reconozca. Si hace falta comprobar la ruta SDL, utiliza temporalmente:

```text
PROTON_LOG=1 WINEDEBUG=+hid,+dinput,+rawinput PROTON_PREFER_SDL=1 G29_INVERT_PEDALS=all %command%
```

Retira los registros de depuración después de una prueba corta. No se ha
confirmado aún la API que JDM selecciona realmente ni su resultado en juego.

## Qué cambia

Se reconstruyen los módulos Unix `winebus.so` y la pareja SDL3/sdl2-compat de
64 y 32 bits. Se mantienen el resto de GE-Proton y sus controladores PE
originales, junto con las modificaciones de GE que usa la interfaz entre
ambos módulos.

El G29 conserva el orden HID del fork s8n (`hat, X, Y, Rz, Z`), su rango
unsigned y la corrección de dirección para Force Feedback de un eje. Las
adaptaciones de rango y tamaño de campo se limitan al G29. En los índices SDL
originales, **1=embrague, 2=acelerador, 3=freno**. La inversión se aplica antes
de reordenar los ejes, tanto al estado inicial como a cada evento.

La sincronización del G29 lee los cuatro ejes actuales, incluyendo los valores
iniciales cuyos eventos SDL suprime. Se comprueban cambios durante el bucle
SDL existente, sin emitir reportes adicionales cuando los valores coinciden.

SDL entrega valores signed de `-32768` a `32767`; se normalizan a `0..65535`.
Para los pedales seleccionados se usa `-valor - 1` antes de normalizar,
equivalente a `65535 - valor_unsigned`. La dirección y los botones no se
invierten. La inversión afecta únicamente a los reportes de entrada que
recibe el juego.

Se incluyen SDL3 del fork s8n y sdl2-compat para conservar sus cuatro arreglos
de Force Feedback, además de los parches locales de inicialización del G29 y
de repeticiones infinitas para GT4Recomp. Esa pareja SDL es anterior a la del
runtime actual; el alcance, los pins y la comprobación del cargador se explican
en [docs/sdl.md](docs/sdl.md).

## Compilar y empaquetar en Bazzite

Necesitas Python 3, Git, GCC para las pruebas, Podman, espacio para el SDK
(aproximadamente 7 GiB) y las fuentes/compilación. La construcción usa el SDK
Steam Runtime 4 fijado por digest; no instala paquetes en la imagen de Bazzite.

```bash
./scripts/test.sh
./scripts/build.sh
python3 scripts/package.py --archive --install
```

`package.py` requiere la distribución original **GE-Proton11-12** ya instalada
en `~/.steam/root/compatibilitytools.d/GE-Proton11-12-x86_64`. Usa `--base RUTA`
si está en otra carpeta. `--install` instala una herramienta con nombre propio;
si el destino ya existe, el script se detiene. Para actualizar una compilación
anterior de este proyecto, añade `--replace`: primero la conserva en
`build/backups/`. Nunca sustituye los Proton originales. `--archive` genera
`dist/GE-Proton11-12-G29-pedals.tar.gz` con su
SHA-256. Puedes omitir ambas opciones para crear solo el directorio en `dist/`.

`scripts/prepare.py` descarga commits fijados, aplica los cambios GE necesarios
a winebus y después los parches de G29 y handbrake. Verifica entradas y archivos preparados en
repeticiones posteriores, y se detiene si las fuentes han cambiado.

`scripts/build-sdl.sh` aplica y verifica los dos parches SDL en ambas
arquitecturas. El empaquetado comprueba los hashes de esos parches, las fuentes
preparadas y las bibliotecas compiladas: rechaza una SDL antigua que todavía
no incorpore el arreglo de GT4Recomp.

El código propio y los parches Wine se distribuyen bajo LGPL-2.1-or-later;
los parches SDL conservan la licencia Zlib de SDL.
Se mantienen atribución y licencias de los componentes originales. El paquete
incluye fuentes winebus modificadas, parche, pruebas, instrucciones y pins.

## Diagnóstico y validación

```bash
python3 scripts/diagnose.py --json
python3 scripts/diagnose.py --watch 20
```

El diagnóstico lee únicamente el G29, sin capturar en exclusiva ni cambiar la
configuración. Muestra valores crudos y rangos. Para la validación manual,
prueba cada pedal en reposo, a media presión y a fondo; confirma dirección,
botones y Force Feedback, y después un juego que antes funcionaba.

Las pruebas C recorren todas las combinaciones de máscaras, ejes y valores
SDL signed, además del parser, identidad y extremos. Las pruebas Python
comprueban la lectura y el alcance del diagnóstico. Esto valida el cálculo y
la herramienta; no sustituye la prueba de JDM.

La selección de handbrake tiene pruebas de parser, aislamiento por dispositivo
y eje, exclusión del G29 y todos los valores signed SDL en los modos normal
e invertido.

La regresión del FFB ejecuta funciones reales del controlador SDL con el
tiempo y el dispositivo simulados: comprueba repeticiones infinitas, efectos
finitos, actualización y parada. Las pruebas de empaquetado rechazan parches,
fuentes o bibliotecas que no coincidan con los metadatos de compilación.

`tools/g29_probe.c` permite comprobar desde Windows bajo el mismo Proton la
enumeración HID, los rangos y muestras de Raw Input durante un intervalo
acotado. No escribe efectos al volante. Consulta también
[docs/validation.md](docs/validation.md) para el estado real de las pruebas.

Después de compilar y empaquetar, puedes ejecutar esa prueba con un prefijo
aislado, sin abrir JDM:

```bash
python3 scripts/probe.py --pedals all --seconds 10
python3 scripts/probe.py --pedals off --seconds 10
python3 scripts/probe.py --device 2341:8036 --handbrake-axis 2341:8036:7:normal
python3 scripts/probe.py --device 2341:8036 --handbrake-axis 2341:8036:7:invert
```

Mueve ligeramente el volante durante la observación para producir un evento;
después acciona cada pedal por separado. Las capacidades HID y los mapas de
las bibliotecas quedan en `build/logs/probe-*/`. El snapshot
`GET_INPUT_REPORT` es una caché de Wine que puede estar vacía al arrancar;
se necesitan muestras `WM_INPUT` reales para validar los valores físicos.

Para volver a la configuración anterior, selecciona el Proton que usabas y
retira `G29_INVERT_PEDALS` de las opciones de lanzamiento. Las herramientas
originales permanecen instaladas.
