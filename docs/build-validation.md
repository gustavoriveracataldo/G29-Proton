# Validación de compilación Winebus

Verificado el 11 de noviembre de 2026. Se compilaron los backends Unix de
Winebus en 64 y 32 bits sobre GE-Proton11-12. Se conserva el resto de GE,
incluidos sus módulos PE y `ntdll.so`.

- Proton: `f85547f0ea51ac356ab42b4de57b927b0044cc85`.
- Wine: `fda79a585939fb7512dc220a11249f9ffe825fcf` más 22 parches GE de Winebus y los parches locales de inversión, inicialización y eje de freno de mano.
- SDK: `registry.gitlab.steamos.cloud/proton/steamrt4/sdk/x86_64:4.0.20260714.251823-0@sha256:6c1789cad862fd8ed9d46d71bbf8752bb7cb2336ab5e9680c0f0e3e7c88d77f1`.
- GCC: Debian 14.2.0-19, igual al registrado en los binarios GE instalados.
- Dependencias de desarrollo: SDL2 2.32.70 y libudev 257, ambas arquitecturas.
- Target: `make -j8 dlls/winebus.sys/winebus.so`.

Los dos backends compilaron correctamente. Las clases ELF son x86-64 e i386.
La tabla exportada `__wine_unix_call_funcs` conserva 17 entradas: 136 bytes
en 64 bits y 68 bytes en 32 bits, igual a GE. El conjunto completo de símbolos
dinámicos importados coincide exactamente con el original en cada arquitectura.
Las dependencias siguen siendo `ntdll.so`, `libudev.so.1` y `libc.so.6`;
el SONAME permanece `winebus.so` y las versiones requeridas GLIBC/LIBUDEV
coinciden con GE. Estos controles verifican la forma de la ABI; la prueba
del controlador durante la ejecución se registra por separado.

## Archivos compilados

Los hashes corresponden a los artefactos sin eliminar símbolos de depuración,
en `build/wine64/dlls/winebus.sys/winebus.so` y
`build/wine32/dlls/winebus.sys/winebus.so`.

| Bits | SHA-256 |
| --- | --- |
| 64 | `fb5378504a69f0e5ddf84ceb84db90996aee327c71ae9c181b6729f421f6bb1c` |
| 32 | `db21063662fd6860304e67f8af9776d18878afab960539fadbdb838618aea3c1` |

## Entradas del parche

- `b36be87196a0798c32a098b20ef19bc777f43556334c5d641ae076451d8b06fb` — `patches/wine/0001-g29-native-hid-and-optional-pedals.patch`
- `494c70765fc6da9d6c736b45c6273c2f48408d435061fe2116d2bdf4f5dd9c41` — `patches/wine/0002-g29-initial-axis-state.patch`
- `fd612ffdbfb43f72831676cd642e1cc25e1b3c2a7115a2274ba01336037684cf` — `patches/wine/0003-handbrake-axis-option.patch`
- `121e941514374a44cbd8c87f6190405cad4aa988848ed8a7b98ef549105cb84c` — `include/g29_pedals.h`
- `15941a222ced712758ed37f640edc1fee5bbcf75074516e831942a6eb4ef23de` — `include/handbrake_axis.h`

Cada arquitectura tiene una atestación `build/wine64/g29-build-source.json` o
`build/wine32/g29-build-source.json` con las entradas, fuentes preparadas y hash
del artefacto exacto tras la recompilación final.

El informe completo, con hashes de fuentes preparadas, bibliotecas originales,
importaciones y detalles ELF, queda en `build/logs/abi.txt`.
No se modificó ninguna instalación Steam durante estas comprobaciones.
Los rangos del recorrido de pedales, la interpretación de JDM y el Force Feedback
requieren pruebas de ejecución y hardware adicionales.

Los registros de la compilación con el eje de freno de mano están en
`build/logs/handbrake-wine-64.log` y `build/logs/handbrake-wine-32.log`.
