# Freno de mano Arduino

La captura del 11 de noviembre de 2026 identificó el freno físico como un
Arduino Leonardo USB `2341:8036`. El firmware anuncia ocho ejes analógicos,
32 botones y un hat; SDL no lo trata como GameController. Solo cambió el eje
Linux `ABS_RUDDER`, correspondiente al índice SDL original **7**.

La prueba de accionar y soltar el freno registró 234 cambios y ambos extremos
de su rango `0..255`. En reposo, una lectura posterior devuelve `0`.
La captura está en `build/logs/handbrake-linux-measurement.json`.

## Configuración para este equipo

```text
HANDBRAKE_AXIS=2341:8036:7:normal %command%
```

`normal` normaliza solamente el eje seleccionado a unsigned `0..65535`.
`invert` también invierte su recorrido:

```text
HANDBRAKE_AXIS=2341:8036:7:invert %command%
```

La primera opción es la recomendada aquí: el hardware ya entrega cero al
soltarlo. La opción de inversión está disponible para juegos o dispositivos
que necesiten la polaridad contraria. Quitar `HANDBRAKE_AXIS` o ponerla en
`off` conserva el descriptor y los valores anteriores.

El usuario confirmó que los pedales G29 ya funcionan con el Proton instalado.
Por ello, la prueba del Arduino usa solamente `HANDBRAKE_AXIS`; las opciones
de inversión del G29 se mantienen independientes y no se habilitan por esta
variable.

## Qué implementa el parche

`0003-handbrake-axis-option.patch` selecciona por VID/PID y eje SDL original.
Solo ese eje cambia de signed32 a unsigned16 con padding hasta sus 32 bits
originales, manteniendo los offsets del reporte HID. Los otros ejes, botones,
FFB y dispositivos conservan su representación.

Para el eje habilitado, las transformaciones son:

```text
normal: valor_unsigned = valor_SDL + 32768
invert: valor_unsigned = 32767 - valor_SDL
```

Se usan al inicializar el reporte, recibir eventos y sincronizar su estado.
La sincronización solo publica cambios y se detiene antes de cerrar el
dispositivo. El índice se conserva al dividir los ejes del controlador en
varios dispositivos Wine. Los GameController/XInput y los ejes del G29 quedan
excluidos; el G29 mantiene su variable independiente.

Una placa con el mismo VID/PID también coincidirá con el selector. Este
formato está pensado para un freno separado; no identifica automáticamente
el eje a partir del nombre del Arduino ni modifica su firmware.

## Validación

La prueba C recorre todos los valores signed de SDL en ambos modos y comprueba
parser, overflow, aislamiento por dispositivo/eje y exclusión del G29. Los
backends Wine de 32 y 64 bits se compilan dentro del SDK fijado y conservan las
17 entradas de la tabla Unix y las mismas importaciones que GE-Proton11-12.

Las pruebas Windows bajo Steam Runtime leen el dispositivo real por HID y
comparan los modos `off`, `normal` e `invert`. Los resultados se guardan en
`build/logs/handbrake-runtime-validation.json`; al empaquetar se comprueba que
sus hashes correspondan a los binarios incluidos. Falta confirmar cómo
interpreta JDM estos valores y comprobar la respuesta dentro del juego.

Resultados en reposo:

| Modo | Eje seleccionado en HID | Valor |
| --- | --- | ---: |
| `normal` | unsigned16, rango 0..65535 | 0 |
| `invert` | unsigned16, rango 0..65535 | 65535 |
| `off` | signed32, rango -32768..32767 original | caché inicial vacía, sin movimiento |

Los otros siete ejes conservaron las mismas capacidades en los tres modos y
los mismos valores entre `normal` e `invert`. Con `off` no se interpreta la
caché inicial vacía como una lectura física. La prueba simultánea con
`G29_INVERT_PEDALS=all` mantuvo los tres pedales G29 en cero. La inversión y
normalización no modifican el firmware ni la configuración global de Linux.
