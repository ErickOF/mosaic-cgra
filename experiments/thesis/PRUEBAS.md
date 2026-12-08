# Pruebas, resultados y límites para la tesis

Registro actualizado el 8 de diciembre de 2026. Este documento distingue el
objetivo experimental completo de la parte efectivamente ejecutable y validada.
Un `PASS` funcional no implica que se haya demostrado ahorro energético,
temporización, área física ni cobertura completa del objetivo de la tesis.

## Extensión funcional del 8 de diciembre de 2026

El código actual amplía la campaña anterior de 100 escenarios a **148 escenarios
funcionales solicitados**, más el registro bloqueado de E10. Este número describe
la matriz solicitada; los `PASS` ejecutados se cuentan en los artefactos de cada
corrida y no se deducen del inventario. Las cifras históricas de las secciones
posteriores conservan su procedencia y no corresponden automáticamente al código
actual ni a sus nuevas ventanas.

- **E0:** AXPY, copia, producto punto y FIR nativos en H/M, incluidos vector
  completo/residuo y contrapresión. Producto punto calcula productos y sumas
  parciales en BCT/VCT con almacenamiento intermedio en SRAM. FIR usa tres pasadas
  MAC con coeficientes `[2, -1, 3]`, entradas desplazadas y relleno cero; las
  acumulaciones se leen y escriben en SRAM. Python prepara datos y verifica una
  referencia independiente, sin conducir resultados calculados a los operandos.
  La recarga de contextos entre coeficientes de FIR se mide como configuración.
- **E1:** H0/H1/M0/M1 ejecutan exactamente el mismo AXPY de nueve elementos.
  Perfil 0 usa máscara `000`, perfil 1 `111`. `tables/profile-effects.csv` guarda
  cambios pareados de ciclos y actividad y la diferencia entre los cambios de
  M y H. No calcula una interacción energética sin evidencia de potencia.
- **E2:** las ocho máscaras se ejecutan en la misma malla M, con el mismo mapeo
  y entradas. `continuous` no agrega pausas, `bursty` agrega 16 ciclos sin trabajo
  pendiente entre paquetes y `waiting` agrega 48. Las esperas son decisiones
  reproducibles del ejecutor, no una suspensión dinámica inferida del hardware.
  Se conservan salidas, flancos, escrituras y transiciones por tile, y ciclos
  hasta la primera entrada aceptada después de cada espera. La contrapresión
  comprueba además la estabilidad de una salida retenida.
- **D0:** además de los cuatro escenarios anteriores, se ejecutan copia/AXPY
  con cada criterio de agrupamiento. La composición se mantiene fija: dos grupos
  de siete cuerpos; envolturas, memoria y routers siempre alimentados. El criterio
  de dependencias coloca juntos el BCT/VCT usados; el de tipo/proximidad puede
  separarlos. Solo despiertan los grupos necesarios y se guardan cruces, miembros,
  decisiones y transiciones. Se trata de control por grupo implementado mediante
  solicitudes nativas por tile, no de una red física de alimentación demostrada.
- **E8/E9:** usan el perfil integrado 1. E9 caracteriza las seis composiciones
  con AXPY 8/9, dot 8, FIR 8 y copia 8 (35 ejecuciones con H); congela la elección
  antes de AXPY 12/13, dot 13, FIR 13 y copia 13. Los dos criterios se perfilan y
  repiten, para un total de 70 registros. `PASS_FUNCTIONAL_RTL_MODEL` identifica
  un procedimiento funcional válido con costos hipotéticos, no energía física.

Los controles de E1/E2 se integran en **copias exportadas de los cuerpos nativos**
con `integrated.py`; los archivos RTL publicados y el generador ordinario no se
modifican. El bit 0 usa `common/clock_gate` para el reloj del cuerpo cuando no hay
trabajo ni transición que atender. El bit 1 aísla los operandos seleccionados de
las FU fuera del estado de ejecución. El bit 2 evita escrituras redundantes con
realimentación en el registro del resultado previo. Las protecciones obligatorias
de colas, RF, validez y propiedad siguen activas en los dos perfiles. Los contadores
de monitor permanecen en el reloj de referencia. Este alcance no equivale a retirar
toda optimización estructural del arreglo. La síntesis deberá comprobar qué
estructuras sobreviven al mapeo y qué celda de reloj se utiliza.

En la corrida integrada local de E1, las nueve salidas verificadas se mantienen
en ambos perfiles. H usa 1085 ciclos y M 485, iguales entre perfiles de cada
composición. Los pulsos observados suman 15190/362 en H0/H1 y 6790/152 en M0/M1;
las escrituras del registro previo, 15190/9 y 6790/6. Las transiciones de los
operandos seleccionados **aumentan** de 2064 a 4350 en H y de 366 a 534 en M:
con este estímulo el bloqueo introduce cambios de entrada/salida del valor cero.
No se fuerza ruido artificial para obtener una reducción. Estos contadores
describen nodos y ventanas concretos; no permiten concluir ahorro energético.
La diferencia de cambios de pulsos M−H es 8190 y la de escrituras 8397;
para transiciones es −2118. Las salidas y ciclos sin cambios también forman
parte del resultado, aunque los eventos no cambien todos en la misma dirección.

Los observadores públicos registran las decisiones de reloj antes de cada flanco,
los enables y las transiciones entre muestras de los operandos. La extracción
recalcula sus totales desde la traza y verifica que cubran todos los BCT/VCT.
Estos recuentos no son SAIF ni se convierten en joules. Los modelos arquitectónicos
actuales tampoco caracterizan el costo de estos controles o su ahorro.

Las corridas nuevas usan `native-functional-v2`: cada carga de rutas tiene un
segmento de configuración, junto con las cargas de contextos. Los segmentos de
kernel excluyen esos intervalos y se comprueba que no se solapen. La configuración
puede intercalarse con ejecución porque las rutas se reprograman durante el
algoritmo serializado. Los tiempos de las corridas anteriores incluían ese costo
en kernel: **no deben mezclarse las dos convenciones en una comparación**.
La ejecución continúa incluyendo la orquestación y las esperas del ejecutor;
el período de 10 ns no acredita frecuencia alcanzable.

```sh
make thesis-rtl SIM=vcs THESIS_BUILD=build/thesis-funcional
make thesis-run SIM=vcs THESIS_BUILD=build/thesis-funcional \
  THESIS_ARGS='--experiment E1 --experiment E2'
make thesis-run SIM=vcs THESIS_BUILD=build/thesis-funcional \
  THESIS_ARGS='--experiment E9'
# Banco auxiliar histórico, separado del ensayo integrado:
make thesis-run SIM=vcs THESIS_BUILD=build/thesis-componentes \
  THESIS_ARGS='--experiment E1 --experiment E2 --component-activity'
```

Los pendientes de energía, área mapeada, temporización, validación con intención
de potencia y comparación externa siguen identificados por separado. La selección
con modelo conserva la limitación de potencia constante por composición y perfilado
de las rutas; no demuestra predicción de un mapeador general ni uso simultáneo de
todos los VCT. Los resultados y comprobaciones locales de esta extensión se
registran al terminar la validación, sin sustituir las capturas del servidor.

La caracterización ampliada eligió **M2_near** usando cinco casos con igual peso:
AXPY 8, AXPY 9, copia 8, producto punto 8 y FIR 8. Sus medias fueron
`E_modelo_M / E_modelo_H = 0.5079512167` y `T_RTL_M / T_RTL_H = 0.4680695847`.
Estos cocientes no son mediciones de ahorro energético ni se comparan directamente
con las medias del piloto histórico de tres casos. Se congelaron composición,
coeficientes y reglas antes de comenzar las cinco reservas de esta corrida.

La validación del software incluye **116 pruebas automatizadas**. Las regresiones
existentes de BCT y VCT con el perfil `power`, y de tile shell con `wide_ports`,
también pasaron: 430 comprobaciones de parámetros inválidos y diez comprobaciones
de sus modelos Python, además de las simulaciones PyUVM dirigidas. Esos perfiles
incluyen alimentación y retención en su nivel; no convierten D0 en una ejecución
UPF ni añaden retención al arreglo, cuyo contrato sigue siendo recarga explícita.

El auditor portable se contrastó además con el export local anterior de 74
escenarios: verificó 288 archivos y aceptó su evidencia, conservando su alcance
histórico parcial y sus cero mediciones de energía. No se ha recibido por ello
el archivo original de los 100 escenarios VCS del servidor: esa auditoría
histórica sigue pendiente de disponer del paquete.

## Validación completa y entrega de la extensión funcional

La corrida `build/thesis-functional-20261208-v2` terminó con **148 escenarios RTL
PASS**, cero fallos y un registro E10 bloqueado por ausencia del artefacto externo.
La exportación validada es `publication/export-bjdfm459`: 149 registros en total,
con **cero mediciones energéticas validadas**. Se ejecutó localmente con Icarus,
no con VCS. Los intentos de diagnóstico interrumpidos se conservan aparte y no
se publican como evidencia aceptada de esta corrida.

La auditoría portable aceptó los 670 archivos del manifiesto, revalidó salidas,
paquetes, ventanas y controles, y rechazó 102 alteraciones deliberadas de totales
de actividad hechas sobre copias en memoria. También recalculó la selección
congelada y sus cocientes por caso. Las figuras se entregan en PDF, SVG y PNG;
las escalas logarítmicas de actividad permiten mostrar escrituras pequeñas que
no son cero. El paquete incluye los 19 bundles de RTL y una copia verificada
de los 248 archivos fuente registrados como entradas, junto con dependencias
auxiliares para la auditoría y los cambios respecto a la revisión base.

E0 produjo los siguientes ciclos de ejecución. La programación de rutas y
contextos se informa aparte; estos valores no se mezclan con las ventanas del
export VCS histórico. BP significa contrapresión.

| Caso | H sin BP | M sin BP | H con BP | M con BP | H/M sin BP |
| --- | --- | --- | --- | --- | --- |
| axpy_8 | 792 | 258 | 906 | 294 | 3.070 |
| axpy_9 | 891 | 373 | 1019 | 420 | 2.389 |
| copy_8 | 125 | 125 | 186 | 184 | 1.000 |
| dot_8 | 1584 | 428 | 1810 | 479 | 3.701 |
| dot_9 | 1782 | 642 | 2036 | 717 | 2.776 |
| fir_8 | 2376 | 774 | 2728 | 888 | 3.070 |
| fir_9 | 2673 | 1119 | 3067 | 1264 | 2.389 |

Los quince resultados finales de E9 conservaron las salidas esperadas. En esta
corrida ambos criterios de M2_near eligieron la ruta corta; la coincidencia se
explica por el modelo de potencia constante, sin beneficio energético
independiente demostrado.

| Reserva | Salidas útiles | H1 / tiempo | M2_near / tiempo | M2_near / energía de modelo |
| --- | --- | --- | --- | --- |
| axpy_12 | 12 | 1188 | 387 | 387 |
| axpy_13 | 13 | 1287 | 502 | 502 |
| copy_13 | 13 | 195 | 195 | 195 |
| dot_13 | 1 escalar | 2574 | 856 | 856 |
| fir_13 | 13 | 3861 | 1506 | 1506 |

En E7 ambas alternativas consumieron 1119 ciclos de ejecución para las tres
repeticiones. La configuración completa sumó 1505 ciclos con contexto residente
y 2027 con recarga: incluye 1152 ciclos de rutas en cada alternativa. Hubo dos
reutilizaciones del contexto en la primera y ninguna en la segunda.

El cierre acreditado es funcional, con perfiles y mapeos de alcance explícito.
La energía, el área mapeada, la temporización, las celdas de reloj resultantes y
la simulación con intención de potencia requieren la evidencia correspondiente.
El criterio de búsqueda sigue usando perfilado RTL y coeficientes hipotéticos;
no se presenta como un mapeador predictivo calibrado. La inserción en el manuscrito
de `MastersDegreeThesis` tampoco se acredita porque esas fuentes no están en
este repositorio.

## Procedencia y condiciones comunes de las corridas anteriores

Hay tres fuentes de resultados:

1. **VCS proporcionado por el autor:** las capturas de `thesis-summary.md`,
   `publication/export-jery0ngj/README.md`, `tables/estimates.csv` y
   `results-all.csv` muestran 26 escenarios funcionales aceptados, con
   `vcs / U-2023.03-SP2_Full64`, revisión declarada `7b9550d`, semilla
   `20261124` y período de referencia de 10 ns. Los números de E0, D0 y E3–E7
   de este documento se transcribieron de esas capturas. **No se ha recibido el
   paquete original ni se han revalidado aquí sus hashes, trazas o XML.**
2. **Ejecución local:** los nuevos escenarios se verifican con Icarus 12.0,
   cocotb 2.1.0 y PyUVM 5.0.0 en Python 3.12.
   Los artefactos quedan en `build/thesis-validation-20261207`, con revisión y
   hashes de los archivos modificados registrados en cada `summary.json`.
   Estos resultados no se presentan como ejecuciones de VCS.
3. **Campaña completa del servidor, capturas recibidas el 8 de diciembre de
   2026:** `build/thesis-completa-vcs/thesis-summary.md` muestra los 100
   escenarios funcionales con `PASS` y el registro E10 con `BLOCKED`.
   El README de `publication/export-re5w66bz` identifica los 100 resultados
   funcionales aceptados como `vcs / U-2023.03-SP2_Full64` y confirma 101
   registros totales y cero resultados de energía validados. Las capturas
   permiten contrastar ciclos, salidas, actividad, papeles de selección,
   cobertura y la versión declarada del simulador. No muestran la revisión
   del código ni los hashes completos de la evidencia. No se trasladan a
   esta corrida los metadatos de la exportación anterior. El paquete actual
   sigue pendiente de recepción para verificar sus archivos e identidades.

## Campaña completa del servidor: resultados proporcionados

Esta tabla cuenta escenarios de la corrida completa mostrada en las capturas.
Incluye caracterización, perfilado y repetición de elecciones como escenarios
separados; no son 100 kernels distintos ni 100 observaciones independientes.
E1 y E2 registran por separado M/bursty con máscaras `000` y `111`, aunque
compartan controles: se cuentan como escenarios de experimentos distintos.

| Experimento | Escenarios con PASS funcional | Alcance reportado |
| --- | --- | --- |
| E0 | 12 | Integración H/M y contrapresión |
| D0 | 4 | Calendarización y dominios RTL modelados |
| E1 | 4 | Perfiles del banco de componentes |
| E2 | 24 | Ablaciones del banco de componentes |
| E3 | 2 | Ocupación vectorial |
| E4 | 2 | Patrones de bancos |
| E5 | 2 | Rutas corta y con desvío |
| E6 | 2 | Actualización de contadores del cuerpo |
| E7 | 2 | Residencia y recarga de contextos |
| E8 | 4 | Piloto de selección de rutas |
| E9 | 42 | Piloto de caracterización y evaluación reservada |
| **Total** | **100** | **Resultados funcionales reportados** |
| E10 | 0 | Un registro BLOCKED por ausencia del artefacto externo |

El resumen de cobertura confirma 101 registros: 100 con `RTL PASS`, cero con
`RTL FAIL` y uno con `RTL BLOCKED/NOT_RUN`, correspondiente a E10. La columna
`Energy PASS` es cero en todos los experimentos. Las filas funcionales aprobadas
mantienen `energy_status=BLOCKED`; la ausencia de cifras de potencia o joules
representa evidencia pendiente, no un valor de consumo igual a cero.

Los ciclos y las salidas visibles de E0, D0 y E3–E7 coinciden con los valores
transcritos de la campaña anterior. Los 74 escenarios nuevos muestran los
mismos ciclos y salidas que la ejecución local de Icarus; los contadores de
actividad de E1/E2 también coinciden con las tablas locales de este documento.
Esta es una concordancia numérica de los valores mostrados, pendiente de
comprobar las identidades de entradas, hardware y verificación en los archivos.

En E8, la ruta corta registra 757 ciclos y el desvío 775; ambas elecciones
repiten la ruta corta en 757 ciclos, con nueve salidas verificadas.
En E9 se muestran H y las seis candidatas durante caracterización, y
`M2_near` en los papeles finales de la candidata elegida. Los casos reservados
reportan las siguientes ejecuciones finales, iguales a las observadas localmente:

| Caso | Salidas | Ciclos H | Ciclos M2_near, criterio tiempo | Ciclos M2_near, criterio energía | H/M en ciclos |
| --- | --- | --- | --- | --- | --- |
| axpy_12 | 12 | 2340 | 771 | 771 | 3.035 |
| axpy_13 | 13 | 2535 | 1014 | 1014 | 2.500 |
| copy_13 | 13 | 195 | 195 | 195 | 1.000 |

`PASS_PARTIAL_RTL_MODEL_PILOT` es el estado esperado de los pilotos E8/E9:
el procedimiento parcial pasó, mientras siguen pendientes la caracterización
completa dot/FIR, los perfiles integrados y la comparación energética física.
`power_intent_status=NOT_RUN` también es coherente con el ensayo RTL de D0;
no acredita una ejecución UPF. Las capturas adicionales de `Energy and time`
y `Coverage and pending work` confirman el bloqueo de la validación energética.
En las filas integradas, el motivo registrado es la falta de un informe de
actividad/potencia a nivel de puertas que corresponda a la ventana del kernel,
con tecnología y punto de operación definidos. En E1/E2 se registran eventos
del banco RTL de componentes. El resumen no publica potencia ni joules para
ninguno de esos casos.

Los tiempos RTL sí están presentes: por ejemplo, `axpy_12` en `M2_near` registra
7.71 µs para la ruta corta. Para obtener energía a partir de esa duración se
necesita además una potencia correspondiente a la misma ventana. El papel
`energy_selected` de E8/E9 identifica la elección guiada por el modelo de costos;
su validación funcional puede completarse mientras el informe energético
permanece bloqueado.

Las cifras transcritas posteriormente de `estimates.csv` se documentan en la
sección de estimaciones arquitectónicas. Los tiempos de perfilado y resultados
locales conservan su procedencia: no se atribuye al servidor, por ejemplo, la
duración de búsqueda medida con Icarus. La identidad exacta de los archivos
de modelo y de los protocolos sigue pendiente de auditoría.

## Condiciones de las pruebas integradas

En las pruebas integradas se usa una malla de 4 × 4 tiles con dos MST en
posiciones fijas `(0,1)` y `(3,2)`, scratchpad de 2048 bytes, ocho bancos,
datos de 128 bits y metadatos de 256 bits. H contiene 14 BCT y ningún VCT;
M contiene 10 BCT y cuatro VCT. Los parámetros completos y las imágenes de
hardware se conservan en `bundles/` y `descriptors/`.

AXPY utiliza entradas de 8 bits con signo, coeficiente −3, acumulación/salida
de 32 bits y desbordamiento modular. La copia conserva palabras de 32 bits.
El ejecutor comprueba las salidas, la imagen de SRAM y sus centinelas, los
contextos y paquetes, y la estabilidad ante contrapresión. Las trazas registran
transacciones aceptadas; no son actividad eléctrica de todas las redes.

Los ciclos de kernel incluyen la orquestación del ejecutor dentro de sus
ventanas. `tiempo RTL = ciclos × 10 ns` es una conversión al reloj de prueba:
no determina la frecuencia máxima ni acredita cierre de temporización.
Las ventanas de configuración y kernel se guardan separadas; las repeticiones
usan segmentos para excluir los huecos entre ellos.

| Prueba | Escenarios predeterminados | Alcance de la ejecución disponible | Evidencia que falta para el objetivo completo |
| --- | --- | --- | --- |
| E0 | 28 | AXPY/copia/dot/FIR integrados H/M | Implementación física para energía/temporización |
| D0 | 8 | Calendarización, dos agrupamientos y fronteras RTL con pares de suministro modelados | UPF y energía |
| E1 | 4 | Perfiles integrados H0/H1/M0/M1 | Lista de puertas, área y energía |
| E2 | 24 | Ablaciones integradas con el mismo trabajo y mapeo | Lista de puertas, área y energía |
| E3 | 2 | AXPY con grupos completos y residuo | Energía por salida; otras cargas |
| E4 | 2 | Patrones de bancos de una copia serializada | Contención concurrente y energía |
| E5 | 2 | Dos rutas legales sobre la malla | Barrido de congestión y energía |
| E6 | 2 | Bit de actualización de contadores del cuerpo | Deshabilitación de toda la instrumentación; área/energía |
| E7 | 2 | Recarga o residencia del contexto de cómputo | Configuración externa completa y energía |
| E8 | 4 | Perfilado y selección de dos rutas con costos de modelo | Costos calibrados, mapeo general y repetición en lista de puertas |
| E9 | 70 | Seis composiciones, cuatro kernels, perfiles integrados, selección congelada y casos reservados | Costos físicos calibrados y energía validada |
| E10 | 0 y una fila pendiente | Registro de ausencia del artefacto externo | Implementación externa versionada y condiciones comparables |

## Cómo ejecutar y conservar la evidencia

Desde la raíz de `mosaic-cgra`, con el entorno Python del proyecto y VCS
configurados en el servidor:

```sh
make thesis-test
make thesis-rtl SIM=vcs THESIS_BUILD=build/thesis-simulacion-completa
```

`thesis-rtl` usa `THESIS_RTL_ARGS='--all'`: ejecuta todos los escenarios
disponibles y exporta el paquete de publicación. E10 deja un registro pendiente.
E1/E2 se etiquetan como banco de componentes y E8/E9 como pilotos parciales.
Este comando no llama a Design Compiler ni PrimeTime. El modelo arquitectónico
predeterminado es ilustrativo; se puede sustituir con
`THESIS_ESTIMATE_MODEL=/ruta/modelo.toml`.

Para ejecutar un experimento concreto, por ejemplo E2:

```sh
make thesis-run SIM=vcs THESIS_BUILD=build/thesis-simulacion-completa \
  THESIS_ARGS='--experiment E2'
make thesis-export THESIS_BUILD=build/thesis-simulacion-completa
```

Para E8/E9 no se admite `--variant`: las composiciones se congelan como parte
del protocolo. En E9, `--case axpy_13` limita solo la evaluación reservada;
siempre se caracteriza H y las seis candidatas sobre el conjunto completo del
piloto. Un directorio nuevo evita mezclar registros de campañas distintas.

El exportador genera un directorio `publication/export-*` nuevo, con:

- `README.md`: resumen y límites de los datos aceptados.
- `results-all.csv` y `records.json`: métricas, controles, ventanas y procedencia.
- `tables/*.csv` y `tables/*.tex`: tablas por tema, incluidas `activity-controls`
  y `selection` para los escenarios nuevos.
- `artifacts.csv`, `evidence/` y `manifest.json`: originales copiados y hashes.
- `estimates/`: modelo y desglose de recursos, cuando se solicitó estimación.

Se puede regenerar el informe sin ejecutar simulación con `make thesis-report`
y exportar de nuevo con `make thesis-export`, usando el mismo `THESIS_BUILD`.
El exportador revalida la evidencia: no basta con escribir `PASS` en un resumen.

## E0. Integración y comparación H/M

**Objetivo y alcance.** Ejecutar kernels completos sobre la malla plana y
comparar el costo en ciclos de H y M para idéntico trabajo. Verifica el camino
SRAM → MST → cómputo → MST → SRAM y la copia gestionada por MST.

**Diseño.** Tres cargas (`axpy_8`, `axpy_9`, `copy_8`), dos composiciones y dos
condiciones de contrapresión: 12 escenarios. Las parejas mantienen entradas,
contrato numérico, memoria, semilla y controles. La comparación exportada
comprueba también simulador, versión, período y procedencia de verificación.

**Resultados proporcionados con VCS.** Los 12 escenarios aparecen `PASS`.

| Caso | Contrapresión | Salidas por escenario | Ciclos H | Ciclos M | H/M | Reducción de ciclos |
| --- | --- | --- | --- | --- | --- | --- |
| AXPY 8 | No | 8 | 1560 | 514 | 3.035 | 67.05 % |
| AXPY 8 | Sí | 8 | 1674 | 550 | 3.044 | 67.14 % |
| AXPY 9 | No | 9 | 1755 | 757 | 2.318 | 56.87 % |
| AXPY 9 | Sí | 9 | 1883 | 804 | 2.342 | 57.30 % |
| Copia 8 | No | 8 | 125 | 125 | 1.000 | 0.00 % |
| Copia 8 | Sí | 8 | 186 | 184 | 1.011 | 1.08 % |

La aceleración se calcula como `ciclos H / ciclos M`; la reducción como
`100 × (H − M) / H`. AXPY muestra una ventaja en ciclos bajo estas condiciones;
la copia sin contrapresión tiene el mismo costo observado.

**Limitaciones.** Son cargas pequeñas y un ejecutor dirigido, no una medida de
rendimiento sostenido para cualquier kernel. La menor cantidad de ciclos no
prueba ahorro de energía ni una frecuencia física común alcanzable. No se han
validado aquí los archivos originales de la corrida del servidor.

**Ejecución:** `THESIS_ARGS='--experiment E0'`.

## D0. Calendarización y dominios modelados

**Objetivo y alcance.** Comprobar el orden de cierre de admisión, drenado,
apagado, despertar y reinicio con operandos externos. Compara `always_on` con
`phase_aware` sobre el mismo trabajo y composición M. El RTL habilita las
fronteras de apagado; pares de señales de suministro con demora modelan la
respuesta del entorno.

**Diseño.** `copy_8` y `axpy_9`, cada uno con ambas políticas y contrapresión:
cuatro escenarios. Para AXPY se intenta apagar con trabajo aceptado y se
comprueba el rechazo. Se reinician contextos; no se supone retención de RF o
acumuladores. La copia puede completarse mientras el dominio de cómputo está
apagado. La traza y `timeline.svg` permiten inspeccionar la secuencia.

**Resultados proporcionados con VCS.** Cuatro `PASS`.

| Caso | Política | Ciclos de kernel | Despertar | Drenado | Apagado observado |
| --- | --- | --- | --- | --- | --- |
| AXPY 9 | always_on | 804 | — | — | — |
| AXPY 9 | phase_aware | 1372 | 366 | 266 | — |
| Copia 8 | always_on | 184 | — | — | — |
| Copia 8 | phase_aware | 189 | — | — | 189 |

En AXPY el incremento es 568 ciclos, un 70.65 %; los contadores de despertar y
drenado tienen sus propias fronteras y no deben sumarse como una descomposición
exacta de ese incremento. En copia el incremento es de cinco ciclos, un 2.72 %.

**Limitaciones.** `power_intent_status=NOT_RUN`: no hay simulación UPF ni
demostración eléctrica de aislamiento, retención o fuga. Los ciclos apagados
no se convierten en joules ahorrados. En esa corrida histórica los candidatos de
agrupamiento eran solo descriptores; la extensión funcional descrita al principio
añade ejecuciones separadas y no les atribuye los resultados históricos de D0.

**Ejecución:** `THESIS_ARGS='--experiment D0'`.

## E1. Resultados históricos del banco de componentes

**Objetivo completo.** Comparar composición × mecanismos de actividad en
H0/H1/M0/M1 ejecutando un kernel equivalente, incluida la interacción entre
factores. La extensión actual integra el ensayo; la caracterización energética
sigue pendiente. Los números siguientes corresponden al banco anterior.

**Alcance implementado.** Un banco instancia las celdas RTL reales
`clock_gate`, `operand_isolation` y `write_gate`. Durante 96 ciclos se presentan
datos reproducibles de ocho bits por vía; solo cuatro de cada 16 ciclos son
útiles. Perfil `000`: controles deshabilitados; `111`: los tres habilitados.
H observa una vía y M cuatro dentro del banco de 32 bits. Estas etiquetas
**no representan ejecuciones de las composiciones H/M completas** y no tienen
el mismo volumen útil entre sí. La comparación válida es entre perfiles del
mismo ancho, no una diferencia de diferencias de energía H frente a M.

**Comprobaciones.** Se compara cada dato útil con la referencia; se cuentan los
flancos del reloj derivado, las escrituras habilitadas y los cambios de bits en
los operandos. Las combinaciones deben preservar las salidas útiles.

**Resultados locales Icarus.** Cuatro `PASS`; 96 ciclos de prueba por escenario.

| Etiqueta | Perfil | Salidas útiles | Pulsos | Enables de escritura | Escrituras del registro | Transiciones de bits |
| --- | --- | --- | --- | --- | --- | --- |
| H, una vía | 000 | 24 | 96 | 96 | 96 | 369 |
| H, una vía | 111 | 24 | 24 | 24 | 24 | 108 |
| M, cuatro vías | 000 | 96 | 96 | 96 | 96 | 1560 |
| M, cuatro vías | 111 | 96 | 24 | 24 | 24 | 478 |

**Interpretación y límites.** El banco demuestra preservación de transferencias
útiles y supresión de eventos en reposo. No ejecuta AXPY, no caracteriza el
consumo del arreglo y no mide glitches, árbol de reloj, capacitancias ni área.
Una escritura contada es un enable de la celda, no una transacción SRAM de la
malla. `write_events` cuenta esos enables en el reloj de referencia;
`register_writes` cuenta las capturas del registro de datos después del reloj
derivado y del enable de escritura. El registro puede recibir datos inactivos
cuando ambos mecanismos están deshabilitados; solo las salidas útiles se
comparan con la referencia. Los datos inactivos siguen variando para ejercitar el
aislamiento. Las capturas de la campaña completa del servidor muestran los
mismos cuatro resultados y contadores; sus archivos originales están pendientes
de revisión. Sigue siendo necesario completar el ensayo integrado antes de
afirmar el resultado completo de E1.

**Reproducción del banco histórico:** `THESIS_ARGS='--experiment E1 --component-activity'`.

## E2. Resultados históricos de las ablaciones de componentes

**Objetivo y alcance.** Aislar los tres controles en el mismo banco de cuatro
vías, con idénticos datos y slots útiles para cada patrón. Es una validación
de componentes, previa a integrar controles independientes en toda la malla.

**Diseño.** Ocho máscaras por tres patrones, 24 escenarios de 96 ciclos cada
uno. En la cadena binaria `WOC`, bit 0 = clock gating, bit 1 =
aislamiento de operandos, bit 2 = supresión de escrituras. Así `001` cambia
solo reloj, `010` operandos y `100` escrituras. `continuous` tiene 96 ciclos
útiles; `bursty`, 24; `waiting`, ocho. Se verifica cada combinación y su
equivalencia útil frente a la referencia independiente del control.

**Resultados locales Icarus.** Los 24 escenarios aparecen `PASS`.
Las capturas de la corrida completa del servidor muestran los mismos 24
escenarios, contadores y salidas; esta concordancia aún requiere auditar los
archivos de publicación.

| Patrón | Máscara | Salidas | Pulsos | Enables de escritura | Escrituras del registro | Transiciones de bits |
| --- | --- | --- | --- | --- | --- | --- |
| continuous | 000 | 384 | 96 | 96 | 96 | 1560 |
| continuous | 001 | 384 | 96 | 96 | 96 | 1560 |
| continuous | 010 | 384 | 96 | 96 | 96 | 1560 |
| continuous | 011 | 384 | 96 | 96 | 96 | 1560 |
| continuous | 100 | 384 | 96 | 96 | 96 | 1560 |
| continuous | 101 | 384 | 96 | 96 | 96 | 1560 |
| continuous | 110 | 384 | 96 | 96 | 96 | 1560 |
| continuous | 111 | 384 | 96 | 96 | 96 | 1560 |
| bursty | 000 | 96 | 96 | 96 | 96 | 1560 |
| bursty | 001 | 96 | 24 | 96 | 24 | 1560 |
| bursty | 010 | 96 | 96 | 96 | 96 | 478 |
| bursty | 011 | 96 | 24 | 96 | 24 | 478 |
| bursty | 100 | 96 | 96 | 24 | 24 | 1560 |
| bursty | 101 | 96 | 24 | 24 | 24 | 1560 |
| bursty | 110 | 96 | 96 | 24 | 24 | 478 |
| bursty | 111 | 96 | 24 | 24 | 24 | 478 |
| waiting | 000 | 32 | 96 | 96 | 96 | 1560 |
| waiting | 001 | 32 | 8 | 96 | 8 | 1560 |
| waiting | 010 | 32 | 96 | 96 | 96 | 256 |
| waiting | 011 | 32 | 8 | 96 | 8 | 256 |
| waiting | 100 | 32 | 96 | 8 | 8 | 1560 |
| waiting | 101 | 32 | 8 | 8 | 8 | 1560 |
| waiting | 110 | 32 | 96 | 8 | 8 | 256 |
| waiting | 111 | 32 | 8 | 8 | 8 | 256 |

**Limitaciones.** La ausencia de cambio en cómputo continuo es un resultado:
no existen slots inactivos que suprimir. No se mide latencia de reanudación de
un dominio apagado, ni se valida inferencia de ICG en lista de puertas. No se
ha introducido un perfil alternativo completo de BCT/VCT, porque sus mecanismos
nativos de supresión también dependen de la estructura. `resume_cycles`, área
física y energía siguen sin medición aceptada. Este banco no sustituye esas
pruebas ni la equivalencia de transacciones de la malla completa.

**Reproducción del banco histórico:** `THESIS_ARGS='--experiment E2 --component-activity'`.

## E3. Ocupación vectorial y residuo

**Objetivo y alcance.** Contrastar grupos completos y un residuo de una vía
en AXPY sobre M. Se registran vías activas/enmascaradas, salidas verificadas y
ciclos incluyendo la preparación que realiza el ejecutor.

**Diseño.** AXPY de ocho y nueve elementos, cuatro vías, sin contrapresión.
La máscara del último grupo protege las salidas que no corresponden a entradas.

**Resultados proporcionados con VCS.** Dos `PASS`: `axpy_8` produce ocho salidas
en 514 ciclos; `axpy_9`, nueve en 757. En el segundo se acumulan nueve vías
activas y tres enmascaradas: ocupación de slots = 75 %. El caso completo tiene
ocho activas y ninguna enmascarada: 100 %.

**Limitaciones.** Esta ocupación no es la utilización temporal de todas las
unidades funcionales ni equivale a eficiencia energética. La diferencia de
ciclos incluye un grupo adicional y su orquestación; no permite atribuir todo
el incremento al enmascaramiento. No se ha ejecutado producto punto nativo.

**Ejecución:** `THESIS_ARGS='--experiment E3'`.

## E4. Distribución de accesos entre bancos

**Objetivo y alcance.** Verificar que los pasos de direcciones producen los
patrones de bancos deseados manteniendo ocho palabras útiles copiadas.

**Diseño.** `copy_8` sobre M, con contrapresión, pasos de origen de ocho bytes
(distribuido) o 64 bytes (concentrado). Se comprueban datos y centinelas y se
registran accesos por banco, ciclos de espera y conflictos observados.

**Resultados proporcionados con VCS.** Ambos escenarios `PASS`, ocho salidas y
184 ciclos. El patrón distribuido registra dos accesos en cada uno de los ocho
bancos; el concentrado registra 16 en el banco 0 y cero en los demás. No se
observó un incremento de conflictos en esta carga serializada.

**Limitaciones.** Concentración de direcciones no implica contención simultánea.
Esta copia no satura bancos con múltiples productores; la igualdad de tiempos
no demuestra que los conflictos sean gratuitos. No puede afirmarse una mejora
de rendimiento o energía por distribución usando solamente estos resultados.

**Ejecución:** `THESIS_ARGS='--experiment E4'`.

## E5. Rutas legales cortas y con desvío

**Objetivo y alcance.** Ejecutar dos rutas legales para el mismo AXPY y conservar
los puertos, saltos y transferencias en la traza.

**Diseño.** `axpy_9` sobre M con contrapresión; controles `route=short` y
`route=detour`. El volumen y los resultados numéricos permanecen equivalentes.

**Resultados proporcionados con VCS.** Ambos `PASS`, nueve salidas. La ruta
corta requiere 804 ciclos y el desvío 814: incremento de diez ciclos, 1.24 %
respecto a la corta. Los resúmenes muestran 33 y 57 saltos acumulados,
respectivamente, y 24 transferencias en cada caso.

**Limitaciones.** Los saltos son un acumulado de rutas observadas, no longitud
de interconexión física ni consumo por bit. No se barre la congestión de la
red ni todos los posibles mapeos. El resultado energético sigue pendiente.

**Ejecución:** `THESIS_ARGS='--experiment E5'`.

## E6. Actualización de contadores del cuerpo

**Objetivo y alcance.** Comprobar el bit `monitor` de los contextos de cómputo
sin cambiar el hardware. Se contrasta el contador de retiros con las salidas
realmente observadas en BCT/VCT.

**Diseño.** `axpy_9`, M, sin contrapresión, con `monitor=False/True`. Se lee el
contador por debug después del kernel y se verifica su valor esperado.

**Resultados proporcionados con VCS.** Dos `PASS`, nueve salidas en 757 ciclos
en ambos casos. Con actualización deshabilitada se registran cero retiros en
el contador y tres observados en cada cuerpo ejercitado; habilitada, contador
y observación valen tres en cada uno.

**Limitaciones.** No se deshabilita toda la instrumentación: envoltura y SRAM
conservan su contabilidad. La igualdad de ciclos solo indica ausencia de
penalización observada en esta prueba. No mide área ni energía ahorrada por
eliminar físicamente contadores; eso requiere otro contraste de implementación.

**Ejecución:** `THESIS_ARGS='--experiment E6'`.

## E7. Reutilización de contextos y costo amortizado

**Objetivo y alcance.** Separar el costo de configuración del de ejecución y
medir su amortización en tres repeticiones verificadas.

**Diseño.** `axpy_9`, M, sin contrapresión. `resident` conserva el contexto de
cómputo; `reload` lo vuelve a programar entre repeticiones. Los permisos MST
y su configuración inicial siguen residentes en ambas políticas.

**Resultados proporcionados con VCS.** Dos `PASS`, 27 salidas y 2271 ciclos de
kernel en ambos casos.

| Política | Ciclos de configuración total | Por repetición | Reutilizaciones | Tiempo de configuración RTL |
| --- | --- | --- | --- | --- |
| resident | 353 | 117.667 | 2 | 3.53 µs |
| reload | 875 | 291.667 | 0 | 8.75 µs |

El contexto residente evita 522 ciclos de configuración, una reducción de
59.66 % en esa fase. El kernel conserva su costo; los segmentos no incluyen
los huecos ni la verificación externa entre ejecuciones.

**Limitaciones.** No es una recarga completa del chip ni incluye leer un archivo
de configuración desde almacenamiento externo. No demuestra retención durante
apagado. La energía de configuración no está medida; un valor de modelo debe
presentarse separado. Reutilizar contexto tampoco significa reutilizar síntesis:
la caché de síntesis es un mecanismo del flujo de implementación distinto.

**Ejecución:** `THESIS_ARGS='--experiment E7'`.

## E8. Elección de ruta por tiempo o energía de modelo

**Objetivo completo.** Comparar criterios de mapeo con costos calibrados y
ejecutar ambas elecciones sobre una lista de puertas común.

**Piloto implementado.** Se congela un conjunto de dos rutas (`short`, `detour`)
para `axpy_9` en M, sin contrapresión. Se ejecutan ambas como perfilado RTL;
los ciclos medidos alimentan el criterio de tiempo. El modelo arquitectónico
estima energía con la duración de cada ruta. Ambos criterios tienen los mismos
candidatos, presupuesto y desempates: objetivo primario, secundario, ruta corta.
Se vuelven a ejecutar las dos elecciones, incluso si coinciden: cuatro escenarios.

**Evidencia.** Antes de simular se escriben `selections/E8/attempt-*/protocol.json`
y la copia de `model.toml`. `selection.json` registra candidatos, elecciones,
coincidencia y duración total del perfilado en `profiling_wall_time_s`; este
último incluye compilación, simulación y extracción, no solo tiempo del optimizador.
Los hashes se adjuntan a cada resultado y se exportan con la evidencia.

**Resultados locales Icarus.** Los cuatro escenarios pasaron la verificación
funcional. El perfilado midió 757 ciclos para `short` y 775 para `detour`, con
nueve salidas en cada uno. El modelo de referencia produjo, respectivamente,
205.191 y 210.070 nJ de energía estimada de kernel. Ambos criterios eligieron
`short`, y cada repetición de la elección volvió a verificar nueve salidas en
757 ciclos. La duración del perfilado de esta corrida fue 100.581 s, dependiente
del equipo anfitrión. El estado es `PASS_PARTIAL_RTL_MODEL_PILOT`. Las capturas
del servidor reportan los mismos cuatro resultados funcionales y el mismo
estado del piloto. El README del servidor identifica VCS
`U-2023.03-SP2_Full64`; los archivos de identificación, protocolos y coeficientes
están pendientes de auditoría. La energía física sigue sin acreditarse con
estas capturas.

**Limitaciones.** Es búsqueda exhaustiva por perfilado de dos rutas existentes,
no un compilador que prediga tiempos para mapeos arbitrarios. Para una misma
composición el modelo actual supone potencia constante, de modo que minimizar
energía equivale a minimizar duración y las elecciones pueden coincidir por
construcción. No se atribuye a esa coincidencia un beneficio de mapeo energético.
Faltan costos de operaciones/accesos/enlaces calibrados y repetición sobre lista
de puertas. Una ejecución funcional aceptada no convierte este piloto en el E8
energético completo.

**Ejecución:** `THESIS_ARGS='--experiment E8'`.

## E9. Selección de composición y evaluación reservada

**Objetivo completo.** Seleccionar composición en caracterización de AXPY,
producto punto, FIR y copia; congelarla antes de evaluar casos reservados y
comparar H1/rendimiento con M1*/energía y ambos criterios dentro de M1*.

**Piloto implementado.** Se caracterizan H y las seis composiciones
`M2_near`, `M2_far`, `M4_near`, `M4_far`, `M6_near`, `M6_far` con `axpy_8`,
`axpy_9` y `copy_8`: 21 escenarios. Todos usan ruta corta y sin contrapresión.
Se exige que pasen todos los casos y las seis candidatas; una candidata ausente
o fallida impide seleccionar. Se minimiza la media de razones de energía de
modelo respecto a H, con igual peso por caso, y se desempata por razón media
de tiempo, menos VCT y colocación `near`.

El archivo `frozen-selection.json` conserva clasificación, valores por caso y
composición elegida **antes** de ejecutar `axpy_12`, `axpy_13` y `copy_13`
reservados. Por carga se perfilan dos rutas en H y dos en la composición elegida;
después se repiten H/tiempo, M/tiempo y M/energía. Son 21 ejecuciones reservadas
(12 de perfilado y nueve finales), para 42 escenarios por piloto completo.
`--case` reduce solamente las cargas reservadas y no cambia la caracterización.

**Evidencia y estado.** `protocol.json`, `model.toml`, `frozen-selection.json` y
`selection.json` conservan las reglas, entradas, coeficientes, candidatos y
elecciones. Los papeles `characterization`, `mapping_profile`,
`baseline_time_selected`, `time_selected` y `energy_selected` distinguen las
filas; no se deben promediar todos esos papeles como observaciones independientes.

**Resultados locales de caracterización.** Pasaron los 21 escenarios. La tabla
muestra ciclos observados y las medias de razones del modelo sobre los tres
casos, con H como referencia. Las razones de energía son estimaciones sin
calibración; no son resultados de PrimeTime.

| Variante | AXPY 8 | AXPY 9 | Copia 8 | Media E modelo / H | Media ciclos / H |
| --- | --- | --- | --- | --- | --- |
| H | 1560 | 1755 | 125 | 1.000000 | 1.000000 |
| M2_near | 514 | 757 | 125 | 0.636952 | 0.586942 |
| M2_far | 518 | 763 | 125 | 0.639116 | 0.588936 |
| M4_near | 514 | 757 | 125 | 0.686962 | 0.586942 |
| M4_far | 514 | 757 | 125 | 0.686962 | 0.586942 |
| M6_near | 514 | 757 | 125 | 0.736972 | 0.586942 |
| M6_far | 514 | 757 | 125 | 0.736972 | 0.586942 |

La elección congelada fue `M2_near`. El coeficiente energético incluye recursos
ociosos de la composición, y el ejecutor no explota automáticamente VCT
adicionales: esto ayuda a explicar la elección dentro de este piloto, sin
demostrar una composición óptima para otras cargas o mapeadores. Las capturas
del servidor corroboran los ciclos de las siete composiciones. Las capturas
posteriores de `estimates.csv` también permiten recalcular, con las potencias
de modelo publicadas, las medias de razones de esta tabla: coinciden al
redondear a seis decimales. Esto confirma concordancia numérica con el modelo
local; la identidad de los modelos de selección/exportación y el congelamiento
del protocolo siguen sujetos a la auditoría de sus archivos originales.

**Resultados locales reservados.** Pasaron los 21 escenarios reservados
(12 de perfilado y nueve ejecuciones finales); el piloto completo terminó
con 42 `PASS` y `PASS_PARTIAL_RTL_MODEL_PILOT`. La tabla usa únicamente
las ejecuciones finales, sin contrapresión.

| Caso | Salidas | H / criterio tiempo (ciclos) | M2_near / criterio tiempo (ciclos) | M2_near / criterio energía (ciclos) | H/M en ciclos |
| --- | --- | --- | --- | --- | --- |
| axpy_12 | 12 | 2340 | 771 | 771 | 3.035 |
| axpy_13 | 13 | 2535 | 1014 | 1014 | 2.500 |
| copy_13 | 13 | 195 | 195 | 195 | 1.000 |

Ambos criterios eligieron la ruta corta en los tres casos. La igualdad de
las dos columnas M responde al modelo de potencia constante por composición;
no demuestra una mejora de un criterio energético independiente. La copia
no obtuvo aceleración; al tener M2_near mayor potencia de modelo que H,
ese mismo modelo asigna a la copia más energía, a igualdad de duración.

**Limitaciones de la corrida histórica.** Esa versión no programaba producto punto
ni FIR: sus referencias y entradas no constituían simulaciones del hardware.
El piloto de AXPY/copia no completaba los cuatro kernels ni aplicaba perfiles
H1/M1 integrados. La extensión descrita al principio añade ambos elementos;
sus resultados nuevos deben publicarse con su propia identidad.
La elección depende de coeficientes hipotéticos y no se denomina M1* física.
El ejecutor utiliza un BCT y, cuando existe, un VCT; incrementar el número de
VCT disponibles no activa automáticamente varias unidades en paralelo. Este
piloto no explora el aprovechamiento de todos los VCT de cada composición.
Los casos reservados no se usan para elegir composición; sí se perfilan para
elegir ruta, por lo que no miden capacidad predictiva de un mapeador sin perfilado.
El registro `PASS_PARTIAL_RTL_MODEL_PILOT` certifica el protocolo parcial,
manteniendo pendientes caracterización completa y validación energética.

**Ejecución:** `THESIS_ARGS='--experiment E9'`.

## E10. Comparación externa con REVAMP/HyCUBE

**Objetivo.** Ejecutar un kernel común con precisión y condiciones documentadas
en MOSAIC y una implementación externa identificable por versión.

**Estado y resultado.** Pendiente. El autor confirmó que no dispone de ese
artefacto. `--all` escribe una fila `BLOCKED` de comparación externa con la
causa; no genera salidas, aceleraciones ni consumos ficticios y no aborta las
demás pruebas por la ausencia de una referencia opcional.

**Para habilitarlo.** Se necesita el código o simulador externo reproducible,
su licencia cuando corresponda, versión, comando, entradas y salidas comparables.
Una comparación de energía también requiere tecnología, tensión, temporización
y tratamiento de memoria compatibles. Simular solamente MOSAIC o reproducir
una cifra de un artículo no constituye una comparación experimental directa.

## Área, potencia y energía sin síntesis

Las tablas `estimates.csv/.tex` son estimaciones arquitectónicas, separadas de
`power.csv/.tex`. El modelo ilustrativo calcula recursos equivalentes NAND2
(GE), área mediante un coeficiente de área por GE, potencia dinámica
`α C V² f`, reloj y fuga; multiplica la potencia por las duraciones RTL para
obtener energía de kernel/configuración y energía por salida.

### Valores del CSV proporcionado

Las capturas de `export-re5w66bz/tables/estimates.csv` ya muestran las filas
numéricas. Los siguientes valores se transcribieron de ellas y se contrastaron
aritméticamente; no se ha recibido el CSV original para auditarlo automáticamente.
Las filas numéricas llevan `estimate_status=UNVALIDATED_MODEL_ESTIMATE` y
`estimate_calibration=UNVALIDATED_REFERENCE`. El punto de referencia declarado
es 1 V, α = 0.1 y el reloj de prueba de 10 ns (100 MHz de referencia, sin
demostración de frecuencia física alcanzable).

| Composición | Área de modelo (GE) | P dinámica de modelo (mW) | P reloj de modelo (mW) | P fuga de modelo (mW) | P total de modelo (mW) |
| --- | --- | --- | --- | --- | --- |
| H | 977568 | 9.775680 | 12.406000 | 0.977568 | 23.159248 |
| M2_near / M2_far | 1047320 | 10.473200 | 13.612000 | 1.047320 | 25.132520 |
| M / M4_near / M4_far | 1117072 | 11.170720 | 14.818000 | 1.117072 | 27.105792 |
| M6_near / M6_far | 1186824 | 11.868240 | 16.024000 | 1.186824 | 29.079064 |

Se comprobó que las tres contribuciones suman la potencia total de cada fila.
Respecto a H, M2 tiene un 7.14 % más de área de modelo y un 8.52 % más de
potencia de modelo; M4, un 14.27 % y un 17.04 %; M6, un 21.41 % y un 25.56 %.
La igualdad near/far en área y potencia refleja que el modelo no representa
parásitos ni longitud física de cables. El tiempo RTL puede diferir por las
rutas ejecutadas, como ocurre en M2_far.

Las columnas `estimated_area_um2` y `estimated_area_ge` tienen el mismo valor
numérico porque esta referencia convierte con 1 µm²/GE. Ese factor es un
supuesto ilustrativo. La precisión decimal mostrada reproduce la aritmética
del modelo y no expresa precisión de una predicción tecnológica.

### Energía de modelo en los casos reservados de E9

Se comprobó `E = P × ciclos × 10 ns` para las ejecuciones finales y
`energía por salida = E / salidas verificadas`. Se omiten las repeticiones del
perfilado para no contar varias veces el mismo papel experimental. Ambos
criterios finales de M2_near eligieron la ruta corta y tienen los mismos valores.

| Caso | E kernel H, modelo (nJ) | E kernel M2_near, modelo (nJ) | E/salida H, modelo (nJ) | E/salida M2_near, modelo (nJ) | Reducción de E de modelo (%) |
| --- | --- | --- | --- | --- | --- |
| axpy_12 | 541.926 | 193.772 | 45.161 | 16.148 | 64.24 |
| axpy_13 | 587.087 | 254.844 | 45.161 | 19.603 | 56.59 |
| copy_13 | 45.161 | 49.008 | 3.474 | 3.770 | −8.52 |

Los porcentajes usan `100 × (E_H − E_M) / E_H`; un porcentaje negativo indica
incremento de energía de modelo. En AXPY, el menor tiempo compensa la mayor
potencia supuesta de M2_near. En la copia, ambos tardan 195 ciclos: la potencia
de modelo un 8.52 % mayor produce también un 8.52 % más de energía estimada.
Los valores son solo del kernel; la configuración se conserva como fase aparte.
Estos porcentajes no son ahorros físicos medidos.

### Energía de modelo en la comparación E0

Aquí M es la composición de cuatro VCT, no la candidata M2_near de E9.
Se calcularon los porcentajes a partir de los valores `estimated_*` visibles.

| Caso | Contrapresión | E kernel H, modelo (nJ) | E kernel M, modelo (nJ) | Reducción de E de modelo (%) |
| --- | --- | --- | --- | --- |
| axpy_8 | No | 361.284 | 139.324 | 61.44 |
| axpy_8 | Sí | 387.686 | 149.082 | 61.55 |
| axpy_9 | No | 406.445 | 205.191 | 49.52 |
| axpy_9 | Sí | 436.089 | 217.931 | 50.03 |
| copy_8 | No | 28.949 | 33.882 | −17.04 |
| copy_8 | Sí | 43.076 | 49.875 | −15.78 |

El modelo favorece AXPY bajo estos supuestos y penaliza la copia. La pequeña
reducción de ciclos de copia con contrapresión no compensa la mayor potencia
de modelo de M. Esto limita cualquier afirmación de mejora energética general.

### Otros contrastes y límites de interpretación

Todos los valores siguientes corresponden a M con cuatro VCT y están
redondeados a tres decimales para presentación.

| Prueba | Contraste, en el orden indicado | E kernel de modelo (nJ) |
| --- | --- | --- |
| D0, axpy_9 | always_on / phase_aware | 217.931 / 371.891 |
| D0, copy_8 | always_on / phase_aware | 49.875 / 51.230 |
| E3 | axpy_8 / axpy_9 | 139.324 / 205.191 |
| E4 | distributed / concentrated | 49.875 / 49.875 |
| E5 | short / detour | 217.931 / 220.641 |
| E6 | monitor=False / monitor=True | 205.191 / 205.191 |
| E7 | resident / reload | 615.573 / 615.573 |
| E8 | short / detour | 205.191 / 210.070 |

En E7, la energía de configuración de modelo es 95.683 nJ con contexto
residente y 237.176 nJ con recarga. Su energía de kernel es igual en ambas
políticas. La separación de fases evita atribuir al cómputo la diferencia de
configuración.

La potencia de modelo es constante para cada composición, independientemente
de la política, los contadores o los bancos ejercitados. Por ello, D0 muestra
el costo de sus ciclos adicionales sin representar un ahorro de fuga por
apagado; E4 y E6 dan energías iguales cuando sus tiempos son iguales. Estos
resultados no permiten concluir que apagar dominios carezca de beneficio
físico, que los conflictos de bancos no cuesten energía o que instrumentar
contadores sea gratis. Para evaluar esos efectos se necesitan costos de
actividad calibrados o el flujo de potencia correspondiente.

Las 28 filas de E1/E2 tienen campos de estimación vacíos: el modelo de recursos
de un CGRA no se aplica al banco de componentes. No representan cero área ni
cero potencia. E10 lleva `UNAVAILABLE` porque su evidencia RTL está pendiente.

### Alcance tecnológico de las cifras

Estos números proceden de coeficientes hipotéticos. El hecho de que el
coeficiente de ejemplo haga coincidir el valor numérico de GE y µm² no valida
una tecnología. No son área ni consumo de TSMC o de otra biblioteca. El modelo
no estima área del banco E1/E2 como si fuera un CGRA y no deduce `α` de sus
contadores de eventos. Tampoco acredita ahorro por apagado o gating, parásitos,
glitches, árbol de reloj, pads, área de núcleo ni frecuencia alcanzable.
El intervalo de α es sensibilidad a un supuesto, no intervalo de confianza.

En la exportación original de 26 registros VCS, `energy_status=BLOCKED` y
energía validada = 0. Las capturas adicionales de la campaña completa también
reportan cero `Energy PASS` y los campos de potencia y energía vacíos.
Los pilotos y sus estimaciones mantienen esa distinción: escribir energía de
modelo no modifica el estado de energía física. La calibración posterior debe
conservar tecnología, esquina, tensión, memoria y fuente de cada coeficiente.

`thesis-summary.md`, sección `Energy and time`, conserva los campos de energía
que requieren evidencia validada del flujo de potencia. Las estimaciones
arquitectónicas se exportan por separado a
`publication/export-*/tables/estimates.csv` y `.tex`, con nombres
`estimated_area_ge`, `estimated_area_um2`, `estimated_total_power_w` y
`estimated_kernel_energy_j`. Por eso un escenario puede tener estimaciones
numéricas y conservar `energy_status=BLOCKED`.

Para regenerar las tablas de estimaciones de la corrida existente, sin volver
a ejecutar simulación ni síntesis:

```sh
make thesis-estimate THESIS_BUILD=build/thesis-completa-vcs
```

El README de la exportación `export-re5w66bz` declara las tablas
`tables/estimates.csv` y `.tex`, el modelo
`Illustrative NAND2-equivalent resource model`, la calibración
`UNVALIDATED_REFERENCE` y la fuente
`Explicit reference assumptions; no technology measurements`.
Las capturas posteriores del CSV permiten documentar las cifras anteriores
y comprobar su consistencia aritmética con los tiempos reportados. Siguen
pendientes el archivo completo, el TOML exportado y los protocolos para
verificar hashes y que selección y exportación usaron exactamente los mismos
coeficientes. Las cifras pueden presentarse como estimaciones ilustrativas,
con sus supuestos, sin atribuirlas a una tecnología real ni tratarlas como
energía física validada.

## Verificación local realizada

Se ejecutaron los 74 escenarios nuevos con Icarus: E1 (4), E2 (24), E8 (4)
y E9 (42), todos `PASS` funcional. Los 111 tests automatizados también pasaron;
comprueban referencias, rechazo de evidencia alterada, exportación, selección
completa de candidatas, congelamiento previo a los casos reservados, invalidez
ante cambios del modelo y reutilización de síntesis. Sus fixtures sintéticos
son comprobaciones de software y no se cuentan como mediciones de hardware.

Se verificó además que E10 produzca un registro pendiente exportable sin
requerir una instalación de VCS. Aquí no está instalado VCS; no se ejecutó
síntesis ni potencia física. Los 26 resultados previos de VCS mantienen el
estado de evidencia proporcionada por el autor, pendiente de revisar sus archivos.
La campaña completa posterior del servidor incorpora los 100 escenarios
funcionales reportados en la sección inicial, también pendientes de auditoría
del paquete original.

Los artefactos locales están en `build/thesis-validation-20261207`; el log de
la regresión de software está en `build/thesis-unit-tests-20261207.log`.
Las simulaciones nuevas anuncian inicio, terminación y un aviso cada 30 s
mientras trabajan; el log completo, comando y estado del proceso se conservan
por intento. Esa señal de progreso no equivale a haber aprobado una prueba.

## Auditoría pendiente del servidor y archivos necesarios

La campaña completa del servidor y el README de `export-re5w66bz` ya fueron
proporcionados mediante capturas. La exportación existe; desde la raíz del
repositorio en el servidor se puede comprimir directamente:

```sh
tar -czf tesis-vcs-resultados.tar.gz \
  -C build/thesis-completa-vcs/publication export-re5w66bz
```

Este comando no ejecuta simulación, síntesis ni análisis de potencia y conserva
el paquete que se está documentando. Si se requiere otra exportación, se puede
generar aparte con `make thesis-export THESIS_BUILD=build/thesis-completa-vcs`.
El archivo `tesis-vcs-resultados.tar.gz` permite auditar los archivos de versión
de VCS, revisión y procedencia del código, métricas completas, XML, trazas,
protocolos de selección, copias de modelos y hashes. La exportación nueva cubre
también la repetición de los 26 escenarios originales; `export-jery0ngj` solo
es adicionalmente necesario para auditar aquella corrida histórica concreta.

Compartir el directorio de exportación `publication/export-*`, preferiblemente
comprimido completo, permite revisar datos, hashes, salidas, logs, XML y
protocolos. Que los 100 escenarios reporten `PASS` no significa que E1/E2
integrados, E8/E9 físicos o E10 estén completos. No hace falta enviar el PDK
ni bibliotecas privadas para revisar la evidencia funcional.

Si una corrida falla, conservar el paquete exportado y el `simulation.log` del
intento correspondiente. Los casos posteriores pueden quedar `NOT_RUN`; no
deben contarse como fallos funcionales del hardware ni como cobertura aprobada.

La síntesis y potencia físicas se solicitan por separado con `thesis-power`.
El flujo existente reutiliza handoffs completos mediante una caché identificada
por RTL, bibliotecas, restricciones, herramienta y opciones; un cambio de carga
por sí solo no justifica resintetizar el mismo diseño. Los cambios de composición
o habilitación de apagado sí pueden requerir otra síntesis. El error previo
`OPT-1603` significa que Design Compiler agotó la memoria virtual disponible;
no invalida una simulación RTL ya comprobada, pero esa síntesis fallida no puede
publicarse ni reutilizarse como un handoff completo.
