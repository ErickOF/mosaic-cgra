# Pruebas, resultados y límites para la tesis

Registro actualizado el 7 de diciembre de 2026. Este documento distingue el
objetivo experimental completo de la parte efectivamente ejecutable y validada.
Un `PASS` funcional no implica que se haya demostrado ahorro energético,
temporización, área física ni cobertura completa del objetivo de la tesis.

## Procedencia y condiciones comunes

Hay dos fuentes de resultados:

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
   Estos resultados no se presentan como ejecuciones de VCS. La confirmación
   con VCS en el servidor es una validación adicional pendiente.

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
| E0 | 12 | Kernels integrados H/M | Originales de la corrida VCS para revalidar aquí; implementación física para energía/temporización |
| D0 | 4 | Calendarización y fronteras RTL con pares de suministro modelados | UPF, aislamiento/retención físicos y energía |
| E1 | 4 | Perfiles de actividad en componentes | H0/H1/M0/M1 integrados y equivalentes; energía |
| E2 | 24 | Ablaciones de tres celdas independientes | Controles integrados, equivalencia de la malla y lista de puertas |
| E3 | 2 | AXPY con grupos completos y residuo | Energía por salida; otras cargas |
| E4 | 2 | Patrones de bancos de una copia serializada | Contención concurrente y energía |
| E5 | 2 | Dos rutas legales sobre la malla | Barrido de congestión y energía |
| E6 | 2 | Bit de actualización de contadores del cuerpo | Deshabilitación de toda la instrumentación; área/energía |
| E7 | 2 | Recarga o residencia del contexto de cómputo | Configuración externa completa y energía |
| E8 | 4 | Perfilado y selección de dos rutas con costos de modelo | Costos calibrados, mapeo general y repetición en lista de puertas |
| E9 | 42 | Seis composiciones, AXPY/copia, selección congelada y casos reservados | Ejecución nativa dot/FIR, perfiles integrados y energía validada |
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
no se convierten en joules ahorrados. Los candidatos de agrupamiento del plan
son descriptores; no heredan la validación del dominio agregado de D0.

**Ejecución:** `THESIS_ARGS='--experiment D0'`.

## E1. Perfiles de actividad: banco de componentes

**Objetivo completo.** Comparar composición × mecanismos de actividad en
H0/H1/M0/M1 ejecutando un kernel equivalente, incluida la interacción entre
factores. Ese ensayo integrado y su caracterización energética siguen pendientes.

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
aislamiento. Se requiere repetir con VCS y completar el ensayo integrado antes
de afirmar el resultado completo de E1.

**Ejecución:** `THESIS_ARGS='--experiment E1'`.

## E2. Ablaciones independientes de reloj, operandos y escrituras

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

**Ejecución:** `THESIS_ARGS='--experiment E2'`.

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
del equipo anfitrión. El estado es `PASS_PARTIAL_RTL_MODEL_PILOT`; la ejecución
VCS del piloto y la energía física quedan pendientes.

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
demostrar una composición óptima para otras cargas o mapeadores. La validación
VCS y las mediciones físicas permanecen pendientes.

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

**Limitaciones.** El ejecutor nativo todavía no programa producto punto ni FIR:
sus referencias matemáticas y entradas congeladas no constituyen simulaciones
del hardware. Este piloto de AXPY/copia no completa la cobertura de cuatro
kernels exigida por la metodología; tampoco aplica perfiles H1/M1 integrados.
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

En la exportación VCS proporcionada se observan:

| Composición | Área de modelo (GE) | Potencia de modelo | Calibración |
| --- | --- | --- | --- |
| H | 977568 | 23.159248 mW | UNVALIDATED_REFERENCE |
| M | 1117072 | 27.105792 mW | UNVALIDATED_REFERENCE |

Estos números proceden de coeficientes hipotéticos. El hecho de que el
coeficiente de ejemplo haga coincidir el valor numérico de GE y µm² no valida
una tecnología. No son área ni consumo de TSMC o de otra biblioteca. El modelo
no estima área del banco E1/E2 como si fuera un CGRA y no deduce `α` de sus
contadores de eventos. Tampoco acredita ahorro por apagado o gating, parásitos,
glitches, árbol de reloj, pads, área de núcleo ni frecuencia alcanzable.
El intervalo de α es sensibilidad a un supuesto, no intervalo de confianza.

En los 26 registros VCS, `energy_status=BLOCKED` y energía validada = 0.
Los pilotos y sus estimaciones mantienen esa distinción: escribir energía de
modelo no modifica el estado de energía física. La calibración posterior debe
conservar tecnología, esquina, tensión, memoria y fuente de cada coeficiente.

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

Los artefactos locales están en `build/thesis-validation-20261207`; el log de
la regresión de software está en `build/thesis-unit-tests-20261207.log`.
Las simulaciones nuevas anuncian inicio, terminación y un aviso cada 30 s
mientras trabajan; el log completo, comando y estado del proceso se conservan
por intento. Esa señal de progreso no equivale a haber aprobado una prueba.

## Validación pendiente en el servidor y archivos necesarios

Para confirmar con VCS los escenarios nuevos, ejecutar:

```sh
make thesis-rtl SIM=vcs THESIS_BUILD=build/thesis-nuevos-vcs \
  THESIS_RTL_ARGS='--experiment E1 --experiment E2 --experiment E8 --experiment E9'
```

Con las cargas predeterminadas se esperan 74 escenarios nuevos: cuatro de E1,
24 de E2, cuatro de E8 y 42 de E9. La campaña `--all` añade los 26 originales:
100 escenarios funcionales más un registro pendiente de E10. Que todos pasen
no significa que E1/E2 integrados, E8/E9 físicos o E10 estén completos.

Compartir el directorio de exportación `publication/export-*`, preferiblemente
comprimido completo, permite revisar datos, hashes, salidas, logs, XML y
protocolos sin repetir síntesis. Para auditar los 26 resultados anteriores se
necesita también su exportación original `export-jery0ngj`. No hace falta enviar
el PDK ni bibliotecas privadas para revisar la evidencia funcional.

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
