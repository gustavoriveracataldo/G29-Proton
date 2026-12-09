# SDL y Force Feedback del G29

`scripts/build-sdl.sh` conserva la pareja SDL del proyecto original sobre una
base Proton actual. Compila dentro del SDK de Steam Runtime, sin instalar
paquetes en Bazzite ni modificar Steam. Produce `build/sdl-install/lib/` para
64 bits y `build/sdl-install/lib32/` para 32 bits. Cada carpeta contiene
`libSDL2-2.0.so.0` y `libSDL3.so.0`, con sus archivos reales y enlaces.

## Fuentes fijadas

| Componente | Versión y commit | SHA-256 del archivo codeload |
| --- | --- | --- |
| [s8n/SDL-g29](https://github.com/s8n/SDL-g29/tree/1a2d8032c891a2eaa523c0666fd15ff04e81c932) | SDL 3.4.12, `1a2d8032c891a2eaa523c0666fd15ff04e81c932` | `21ba89596c32dc14a717ecb89973175be62fac742f469818c56e8d6555a17f7e` |
| [libsdl-org/sdl2-compat](https://github.com/libsdl-org/sdl2-compat/tree/a53b6ad90ecd2d0ccfe01d5cfd2059793acf8c12) | release-2.32.70, `a53b6ad90ecd2d0ccfe01d5cfd2059793acf8c12` | `92a04d5e34f0200aeb504b643522d58491e345b1e6a8f23aeaf7b349f1d21dab` |

Las descargas usan commits completos y se verifican antes de extraer. Los
árboles extraídos son cachés para compilar; no se deben editar manualmente. Para recuperar
un árbol modificado se puede mover su carpeta fuera del directorio de fuentes
y repetir `--prepare-only`, que vuelve a extraer el archivo verificado.

Se aplica automáticamente
[`patches/sdl/0001-g29-initial-input-report.patch`](../patches/sdl/0001-g29-initial-input-report.patch),
una modificación local bajo licencia Zlib compatible con SDL. En este equipo,
el G29 en reposo no enviaba ningún paquete de entrada después de abrirlo:
SDL devolvía cero y un estado inicial desconocido para los cuatro ejes incluso
tras tres segundos de actualizaciones. Esto dejaba los pedales a mitad de su
rango en Wine hasta moverlos, aunque Linux ya conocía su posición real.

El parche pide una única lectura `GET_INPUT_REPORT` del G29 al abrir el
joystick. Valida los 13 bytes y el identificador cero, elimina ese byte de
identificador y entrega los 12 bytes de estado al decodificador original. Se
fuerza la actualización de todos los campos, también al reabrir un dispositivo
sin cambios o con un pedal mantenido a fondo. Mantiene la ruta original de
inicialización de Force Feedback. Si el dispositivo no admite la lectura, se
conserva la recepción normal de paquetes sin repetir peticiones en cada poll.

El segundo parche local,
[`patches/sdl/0002-lg4ff-unsigned-effect-iterations.patch`](../patches/sdl/0002-lg4ff-unsigned-effect-iterations.patch),
corrige las repeticiones infinitas del controlador de FFB descritas abajo.
Ambos parches conservan la licencia Zlib de SDL y se aplican en las
compilaciones de 64 y 32 bits.

`.g29-source-pin` conserva el pin del archivo original. `.g29-patch-pin`
registra el SHA-256 del primer parche y del controlador de joystick preparado;
`.g29-ffb-patch-pin` hace lo mismo para el segundo parche y el controlador
háptico. Las invocaciones posteriores verifican los parches y sus fuentes
antes de compilar. Una caché con solo el primer parche puede incorporar el
segundo tras verificar la fuente original correspondiente. Esos hashes
también quedan en los metadatos del resultado.

El fork SDL incluye cuatro correcciones de ave que se mantienen en esta
compilación:

- [`8b1ece87`](https://github.com/s8n/SDL-g29/commit/8b1ece87939be218ee64a5cdc00ee2b5cf491599): enviar los comandos de inicialización de los slots.
- [`f291f890`](https://github.com/s8n/SDL-g29/commit/f291f8907f283df2bd3b9c5cc590c4377ef53109): conservar aritmética con signo en envolventes y ondas de sierra.
- [`24bfd37f`](https://github.com/s8n/SDL-g29/commit/24bfd37f0c47b8010edf7f664bd066db08fc1a75): actualizar efectos activos sin reiniciar su envolvente.
- [`1a2d8032`](https://github.com/s8n/SDL-g29/commit/1a2d8032c891a2eaa523c0666fd15ff04e81c932): omitir el desvanecimiento en efectos de duración infinita.

El script adapta el procedimiento de
[s8n/proton-g29-pkg/slr/inject-sdl-incontainer.sh](https://github.com/s8n/proton-g29-pkg/blob/179317b140fc9435d80c41fa982092559c0d2b46/slr/inject-sdl-incontainer.sh).
Las licencias SDL se copian a `share/licenses/g29-sdl/` del resultado.

## Fuerzas continuas de GT4Recomp

GT4Recomp solicita un efecto con `SDL_HAPTIC_INFINITY` repeticiones
(`4294967295`, o `0xffffffff`). La función pública del controlador recibe
`Uint32 iterations`, pero lo pasaba a `lg4ff_play_effect(..., int value)`.
La conversión producía `-1`: la condición `value > 0` fallaba y se ejecutaba
la rama de parada, aunque SDL devolvía éxito. El test corto del launcher
pedía una sola repetición y por eso sí producía fuerza.

El parche `0002` cambia ese parámetro a `Uint32`. El contador interno ya usa
ese tipo; las repeticiones infinitas conservan su valor, los efectos finitos
se inician como antes y cero sigue siendo la orden de parada. No necesita
una variable de entorno ni cambios en GT4Recomp.

La prueba de regresión utiliza las funciones y los headers reales de SDL,
con reloj, sincronización y USB simulados. Cubre inicio infinito y finito,
actualización de una fuerza activa, persistencia, reinicio y parada. El
caso original reproduce el fallo y el parcheado lo corrige sin abrir el
volante. Las pruebas se incluyen en `./scripts/test.sh`; para ejecutarlas
con las fuentes disponibles, prepara SDL antes con `--prepare-only`.

El **13 de noviembre de 2026** se confirmó físicamente el FFB de carrera con
**GT4Recomp 1.3.0-rc16, G29 y la biblioteca de 64 bits corregida**, iniciando
desde el launcher normal. Esa comprobación no certifica juegos de 32 bits,
JDM ni otros volantes.

La opción de diagnóstico `GT4_WHEEL_HAPTIC_THREAD=0` no es necesaria para el
arreglo. Además, el launcher de esa versión filtra variables heredadas
`GT4_*`, por lo que añadirla a las opciones de Steam no la transmite al juego
cuando se inicia a través del launcher.

## Compilación

Se pueden descargar las fuentes en el host antes de abrir el SDK:

```bash
./scripts/build-sdl.sh --prepare-only --source-dir "$PWD/upstream/sdl"
```

Ejemplo dentro del SDK, con el proyecto montado en `/src` y una carpeta de
trabajo persistente en `/work`:

```bash
/src/scripts/build-sdl.sh --arch 64 --source-dir /work/sdl-sources \
    --build-dir /work/sdl-build --output-dir /work/sdl-install --jobs 8
/src/scripts/build-sdl.sh --arch 32 --source-dir /work/sdl-sources \
    --build-dir /work/sdl-build --output-dir /work/sdl-install --jobs 8
```

Para GE-Proton11-12 el SDK fijado en su `Makefile.in` es
`registry.gitlab.steamos.cloud/proton/steamrt4/sdk/x86_64:4.0.20260714.251823-0`.
El manifiesto comprobado de esa imagen es
`sha256:6c1789cad862fd8ed9d46d71bbf8752bb7cb2336ab5e9680c0f0e3e7c88d77f1`;
se puede usar la referencia con `@sha256:…` para evitar cambios de etiqueta.
Las dos arquitecturas usan ese mismo SDK. Se necesitan los compiladores y
bibliotecas multilib del SDK; el script comprueba que puede enlazar un programa
de la arquitectura elegida antes de comenzar. Si el SDK se ejecuta sin los
archivos de identificación de Docker/Podman, el lanzador puede indicar
`G29_BUILD_SDK=1` explícitamente.

El resultado comprueba la clase ELF, la compilación del objeto lg4ff y que
sdl2-compat no depende por enlace de SDL3. Los metadatos de fuentes quedan en
`metadata/sdl-64.txt` y `metadata/sdl-32.txt`. Incluyen los hashes de los dos
parches, las fuentes de joystick y haptics preparadas y las bibliotecas SDL3
y sdl2-compat resultantes.

`scripts/package.py` verifica esos metadatos para ambas arquitecturas antes
de reemplazar un paquete anterior. Si falta el arreglo de repeticiones
infinitas, cambió un parche o una fuente, o el hash de una biblioteca no
coincide, exige reconstruir SDL. El paquete conserva los parches, los archivos
fuente modificados y los metadatos para reproducir la compilación.

## Alcance y validación en juego

La inversión de pedales pertenece a Wine; estas bibliotecas preservan el
Force Feedback de la base s8n e incorporan los dos parches locales. Son
versiones anteriores a las SDL incluidas
actualmente por Steam Runtime. Compilarlas dentro del SDK mantiene la
compatibilidad con su ABI, pero no incorpora automáticamente los arreglos de
versiones SDL posteriores. Actualizar SDL exige portar y probar los cambios
del fork y los parches locales por separado.

Al cargarse en un proceso, la biblioteca SDL también atiende otros dispositivos
de ese proceso. Las correcciones lg4ff afectan los volantes que usen ese
controlador; no se puede afirmar que sustituir SDL carezca de efectos sobre
otros controles. El paquete debe instalarse con un nombre propio y conservar
la versión anterior de Proton.

La cadena esperada es Wine `winebus` → sdl2-compat → SDL3 con lg4ff. La
compilación no prueba que el cargador elija estas bibliotecas. La confirmación
física de GT4Recomp se limita al caso descrito arriba; el FFB en JDM sigue
pendiente. Para validar otro juego, comprueba con el proceso abierto que SDL2
y SDL3 provienen del nuevo paquete y prueba pedales, dirección, botones y FFB.
