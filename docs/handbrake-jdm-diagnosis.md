# JDM: freno Arduino con respuesta casi digital

Diagnóstico del 11 de noviembre de 2026. El usuario confirma que el salto se
observa también en la pantalla de configuración de controles de JDM.

## Datos comprobados

- El Arduino `2341:8036` entrega valores intermedios en el eje Linux
  `ABS_RUDDER`, índice SDL original 7. La captura previa registró 234 cambios
  entre 0 y 255; no es una entrada física de solo dos estados.
- Con `HANDBRAKE_AXIS=2341:8036:7:normal`, el probe Windows lee el eje como
  unsigned16, rango 0..65535, y devuelve 0 en reposo. Con `invert`, devuelve
  65535. Los valores intermedios de la función de transformación se probaron
  exhaustivamente; falta correlacionar un movimiento lento con la barra de JDM.
- Wine declara `Dial` como eje absoluto, no como botón. Su uso HID no demuestra
  por sí mismo una conversión digital. Véase el
  [código Wine fijado](https://github.com/ValveSoftware/wine/blob/fda79a585939fb7512dc220a11249f9ffe825fcf/dlls/dinput/joystick_hid.c#L886).

## Configuración guardada de JDM

Se leyó `JDMSlot_S.sav` del prefijo Steam `3161445585`, sin escribirlo.
La captura examinada tiene 806259 bytes y SHA-256:

```text
df9fc9d0b4f7c72eb2ca6f0a0616c5514d69e53ad0167d714ca11b306cd09e40
```

`CustomInputPresets/Custom1` contiene un dispositivo `LLC Arduino Leonardo`
con VID/PID `2341:8036` y una entrada `ETGInputAction::Handbrake`:

| Campo | Valor |
| --- | --- |
| IsAxis | true |
| InputIndex | 7 |
| Offset | 1 |
| Scale | -1/65536 |
| RequiredValue | aproximadamente 0.898039 |
| Clamp | 0..1 |
| NativeKey / WheelKey | None / vacío |

Otros perfiles analógicos tienen escalas ±1, pero el guardado no demuestra las
unidades de cada ruta de entrada durante la ejecución. `RequiredValue` elevado
también aparece en otros ejes analógicos: no prueba que sea un botón.

Si JDM aplica `Offset + Scale * valor`, la interpretación depende de las
unidades que reciba:

| Entrada de JDM | Salida con esa calibración |
| --- | --- |
| raw 0..65535 | aproximadamente 1..0, recorrido gradual invertido |
| normalizada 0..1 | aproximadamente 1..0.999985, prácticamente constante |

Por eso no se debe sustituir automáticamente esa escala por 1 basándose solo
en su tamaño. Una corrección de calibración requiere confirmar la ruta activa
y contrastar la barra del juego.

## Comprobaciones pendientes

1. Confirmar en la interfaz Steam las opciones de lanzamiento de **JDM**:

   ```text
   HANDBRAKE_AXIS=2341:8036:7:normal %command%
   ```

2. Confirmar que JDM utiliza `Custom1`, donde está guardado el Arduino.
3. Comparar posiciones suelto, un cuarto, mitad, tres cuartos y fondo entre
   Wine y la prueba de entrada del juego. La
   [guía oficial de controles](https://jdmgame.com/drift-hub/control-binding/)
   describe esa prueba en el menú de asignación personalizada.
4. Corregir únicamente la calibración del freno que se haya demostrado
   incompatible, con respaldo del guardado y verificación del cambio.

El usuario aclaró después que los pedales ya funcionan con el archivo de
Proton instalado y que no dejó el comando combinado propuesto. La prueba
pendiente debe aislar el Arduino mediante el comando anterior, sin habilitar
`G29_INVERT_PEDALS`. Esta aclaración no demuestra todavía si `HANDBRAKE_AXIS`
estaba presente por separado en su prueba previa.

El archivo de accesos de Steam en disco muestra opciones vacías para JDM;
Steam abierto puede mantener cambios en memoria. Esto no demuestra por sí
solo qué comando se utilizó al ejecutar la prueba. Los procesos Wine activos
observados pertenecían al prefijo de Tokyo Xtreme Racer, no al de JDM; no se
usan como evidencia del entorno de JDM.

## Prueba de calibración preparada

`scripts/fix_jdm_handbrake.py` prepara, sin escribir por defecto, el cambio
`Offset=0 / Scale=1` para la captura exacta descrita arriba. El plan local está
en `build/logs/jdm-handbrake-calibration-plan.json`. No se ha aplicado.

Ese ajuste es una prueba para la hipótesis de entrada normalizada 0..1; no es
una corrección demostrada para una ruta que entregue datos raw 0..65535.
Antes de aplicarlo hay que confirmar el comando y perfil activos y contrastar
un valor intermedio. La herramienta admite únicamente el hash y los tags
inspeccionados, conserva todos los demás bytes y tiene pruebas sintéticas de
respaldo completo, rechazo si el juego está abierto y reemplazo atómico.
