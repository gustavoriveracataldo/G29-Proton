# Validación local

Fecha de trabajo: 11 de noviembre de 2026, America/Santiago.

## Equipo y entrada Linux

- Bazzite 45.20261105, kernel 7.2.15.
- G29 USB `046d:c24f`, modo PS3, con Force Feedback anunciado por evdev.
- Linux: `X` de 0 a 65535; `Y`, `Z` y `Rz` de 0 a 255.
- Los tres pedales muestran 255. El usuario confirmó que están en reposo.
- Descriptor físico: dirección X de 16 bits, pedales Z/Rz/Y de 8 bits,
  valores unsigned. El mapeo individual se deriva del código/descriptor;
  aún hay que confirmar cada identidad accionando cada pedal.

JDM fue añadido a Steam durante esta sesión. No se deduce la API usada por el
juego de su motor ni del nombre del ejecutable. Falta capturar una ejecución
controlada de JDM y contrastar su interpretación con las lecturas de Wine.

## Pruebas automatizadas y compilación

- Parser y cálculo en C: extremos, máscaras, identidad y recorrido exhaustivo
  de 3.145.728 combinaciones de eje, máscara y valor signed SDL.
- Diez pruebas Python de diagnóstico: ioctl, filtrado, rangos y errores.
- `winebus.so` 64 y 32 bits compilados dentro del SDK Steam Runtime 4 fijado.
- Clases ELF, dependencias, símbolos importados y tabla Unix comparados con
  GE-Proton11-12. Los imports son iguales; la tabla conserva 17 entradas.
- SDL3 y sdl2-compat compiladas en ambas arquitecturas con el backend lg4ff.
- Pruebas de inicialización SDL 64/32 dentro del SDK superadas. Una inspección
  de los mapas del proceso de prueba confirmó que carga las SDL construidas.
- Prueba Windows de 64 bits dentro de Steam Runtime 4 superada para enumeración
  y capacidades: detecta `046d:c24f`, orden `hat,X,Y,Rz,Z`, ejes unsigned
  `0..65535` de 16 bits y apertura de lectura compartida correcta.
- `/proc` confirmó que `winedevice.exe` del prefijo de prueba carga nuestro
  `winebus.so`, `libSDL2-2.0.so.0` y `libSDL3.so.0`. Evidencia en
  `build/logs/probe-all-64/`.
- El snapshot inicial de `GET_INPUT_REPORT` contenía una caché vacía, incluso
  en la dirección. No se toma como una medida física.
- Al accionar los pedales se capturaron 14 muestras `WM_INPUT` reales con
  `G29_INVERT_PEDALS=all`: Y de 0 a 65278, Z de 0 a 65278 y Rz de 0 a 65021.
  El snapshot final del informe, ya actualizado, muestra Rz en 65535.
  Se observan valores intermedios y ejes independientes; la captura no etiqueta
  qué pedal físico se accionó en cada gesto ni certifica su recorrido completo.
- Antes del primer movimiento de cada pedal, las primeras muestras muestran
  32767 en los ejes aún no accionados, aunque Linux los mide en 255 en reposo.
  Esto reveló una limitación de inicialización de SDL, corregida después;
  estos resultados corresponden a la compilación previa a esa corrección.

## Resultado final en reposo, sin accionar el volante

Se añadió una consulta HID inicial real en SDL y la sincronización de ejes
en Wine. El sampler nativo confirmó desde 5 ms valores conocidos de 32767
para los tres pedales SDL, sin movimiento. El probe Windows bajo Steam Runtime
verificó después estas lecturas, con el G29 físico en reposo:

| Opción | Embrague Y | Acelerador Z | Freno Rz | Dirección X |
| --- | ---: | ---: | ---: | ---: |
| `all` | 0 | 0 | 0 | 32588 |
| `off` | 65535 | 65535 | 65535 | 32588 |
| `throttle` | 65535 | 0 | 65535 | 32588 |

Las tres comprobaciones pasaron. La dirección se mantuvo igual y la selección
individual solo cambió el eje indicado. Los mapas del `winedevice.exe` de cada
prefijo confirmaron los módulos y bibliotecas construidos. La evidencia final
está en `build/logs/runtime-idle-validation.json` y en los directorios
`build/logs/probe-{all,off,throttle}-64/`. Los hashes del informe se contrastan
al empaquetar para evitar atribuir esta validación a otros binarios.

La comparación reproduce la interpretación de HID dentro de Wine y resuelve
la inicialización sin una pisada previa. La interpretación específica de JDM
y la fuerza de sus efectos todavía deben comprobarse en el juego.

Los logs SDL están en `build/logs/`; los resultados locales de compilación
Wine están en `build/wine64/` y `build/wine32/`. El paquete incluye hashes de
los seis binarios sustituidos en `g29-build.json`.

## Pendiente de aceptación con el usuario

La incorporación posterior del freno Arduino se detalla en
[handbrake.md](handbrake.md). Se verificaron su eje SDL 7, normalización,
inversión, aislamiento de los otros ejes y compatibilidad con la inversión
G29 mediante el probe Windows; la comprobación dentro de JDM sigue pendiente.

| Prueba | Resultado requerido |
| --- | --- |
| JDM, tres pedales en reposo | 0% |
| Cada pedal a media presión y a fondo | Respuesta analógica creciente hasta 100%, sin intercambio |
| Dirección y botones | Igual que antes |
| FFB dentro de JDM | Fuerza y efectos correctos |
| Variable ausente u `off` | Polaridad original |
| Un juego que antes funcionaba | Sin regresión apreciable |
| Mapas de `winedevice.exe` del juego | SDL2/SDL3 del paquete nuevo |

La prueba de módulos, ABI y aritmética no demuestra estos resultados manuales.
