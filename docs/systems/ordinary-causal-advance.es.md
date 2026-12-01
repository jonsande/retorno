# TEMP-01B0 — Diseño del avance causal ordinario

Versión inglesa: [ordinary-causal-advance.md](ordinary-causal-advance.md).
Estado: **validación técnica TEMP-01B2 completada; activación productiva B2E,
regla acotada de salud B2V-A1 y comprobaciones B2V-B/F implementadas;
PLAYTEST-002 siguiente**.
La tabla siguiente registra observaciones de 01B0 anteriores a B1A. El diseño aborda el
[bloqueo TEMP-01B](temporal-bases-audit.es.md) antes de introducir el
planificador compartido de trabajos G/P. La [política de dominios aprobada](temporal-domain-policy.es.md)
todavía no está implementada.
Las secciones B1C–B2D siguientes conservan la redacción de cada hito como
evidencia histórica; el contrato B2E inmediato describe la vía productiva.
La suite general posterior ejecutada por el usuario superó **1002 pruebas en
607,64 s (0:10:07)**. El diagnóstico de ETA físico subresolución sigue abierto;
las migraciones temporales posteriores aprobadas siguen pendientes.

## PT002-01: corrección del arranque productivo de PROLOGUE

PROLOGUE empieza con los sensores deliberadamente OFFLINE y salud 0,85. La
primera petición ordinaria selecciona un corte de salud estricta del núcleo de
energía unos `5,02e-7 s` después de G=0. El desgaste aplicaba después el
clasificador general de salud a todos los sistemas y reactivaba los sensores
dentro de ese tramo. La protección causal rechazaba correctamente esa
transición operativa no seleccionada y revertía el tick. Ahora la degradación
mantiene apagado un sistema que ya estaba OFFLINE; su salud sigue bajando.
El arranque explícito y la reparación conservan sus vías existentes. Siguen
vigentes los cortes de salud seleccionados, el rollback causal y las
comprobaciones de resolución de reloj. Un avance automático fallido conserva
el diagnóstico del coordinador en `GameLoop.last_auto_diagnostic`; `debug
status` lo muestra solo con el modo debug activo, sin añadirlo a eventos ni
salidas de estado normales.

PT002-01V alinea la previsión de salud con esa regla: un sistema apagado que
no sea motor no recibe un corte ordinario de banda operativa cuando la
degradación no puede cambiar su estado operativo. Las comunicaciones aisladas
conservan su clasificación especial visible de daño y sus cortes. Los motores
conservan su clasificador operativo basado en salud. La salud apagada sigue
degradándose y la regla instantánea acotada de salud estricta solo se aplica a
transiciones operativas efectivas. El retorno anticipado de degradación también
detiene el servicio de un sistema apagado si persistía una marca activa obsoleta.

## B2V-A1 aprobado e implementado: transición instantánea acotada de salud estricta

Solo en avance ordinario, una previsión de desgaste integrado puede proyectar
al instante actual un corte positivo de salud estricta si la salud está
exactamente en `0,85`, `0,60` o `0,35`, la petición exterior es representable,
ese corte de salud es el primer límite positivo, G o P no puede representar su
duración y el adelanto no supera `1e-9 s` G. La búsqueda de desgaste debe
demostrar primero el cruce positivo dentro de la petición. Los cortes de salud
exactamente iguales se resuelven de uno en uno, con nueva previsión tras cada
transición efectiva; no se agrupan cortes próximos
distintos. Un corte anterior de trabajo, llegada, electricidad, riesgo o
supervivencia conserva su prioridad. Desgaste nulo, modo dios, sistemas
bloqueados, previsiones diferidas, salud cero inclusiva y saltos materiales de
salud no reciben excepción.

El límite seleccionado se convierte en causa de tiempo cero dentro del bucle
instantáneo acotado existente. La salud pasa un paso `nextafter` por debajo
del umbral estricto, se aplican el clasificador y las consecuencias vigentes,
y se reconstruyen trabajos, regulación eléctrica y todas las previsiones.
El instante no debita tiempo, energía, integral de desgaste, ETA, riesgo,
mantenimiento ni edad de alertas. El tramo positivo siguiente integra una vez
toda su duración seleccionada bajo el nuevo régimen. Salud, estado y eventos
se confirman juntos mediante la transacción existente con candidato
descartable; un candidato rechazado revierte. Se conservan los límites contra
bucles sin progreso.

La aproximación jugable aprobada adelanta el cambio de régimen como máximo
`1e-9 s` G por cruce admitido y añade como máximo un ULP de salud. No omite
tiempo transcurrido G/P/B ni necesita un débito compensatorio. Los ciclos
repetidos de reparación/degradación pueden acumular esos errores acotados de
inicio y cuantización; no se introduce un presupuesto persistente de error.
Los casos fuera de la admisión mantienen el bloqueo numérico ordinario y el
rollback. No cambian el formato de reloj o guardado, la navegación física ni
la política general de resolución temporal. Otra frontera subresolución
alcanzada tras proyectar el cambio de salud puede seguir bloqueando todo el
candidato descartable; nunca se agrupa silenciosamente con ese evento.

## Decisión B2V-A0: transición instantánea acotada de salud (evaluación histórica)

Esta sección conserva la evaluación anterior a la autorización A1; la sección
A1 precedente es el contrato implementado vigente.

Retorno puede tratar como regla instantánea un cruce por desgaste físicamente
justificado e insignificante para el juego. En el estado de referencia, la
salud empieza exactamente en la banda estricta `0,85`. La primera salud
inferior pronosticada es `nextafter(0.85, -inf)`, un cambio de
`1.1102230246251565e-16`; su cruce local sucede tras
`5.5477864512550296e-15 s`. Resolver el estado en el instante actual
no movería los relojes ni debitaría energía, ETA, riesgo, mantenimiento o edad
de alertas **en la transición de tiempo cero**. El tramo positivo siguiente
integraría una vez toda la duración solicitada bajo el nuevo régimen: no se
pierde tiempo G/P/B. La aproximación adelanta ese régimen `5,55e-15 s`.
Fijar directamente la primera salud inferior añade además un ULP de salud
al desgaste integrado posterior. Esa cuantización única es un error explícito,
no una segunda integral de duración positiva. Si incluso ese ULP adicional
fuera inaceptable, haría falta un estado enclavado en la igualdad o un crédito
de desgaste persistente. Salud, estado operativo y evento guardados serían
posteriores a la transición; el nuevo pronóstico buscaría la banda siguiente,
sin residuo temporal oculto en la variante cuantizada.

Es una **primera opción localizada plausible**, sujeta a pruebas dirigidas.
Solo puede admitirse un corte *positivo* seleccionado de salud estricta,
después de comprobar la representabilidad de la petición exterior y de
demostrar desgaste integrado positivo dentro de ella. La propuesta inicial
abarca la igualdad exacta (o un entorno de un ULP de salud demostrado por
separado), no un salto arbitrario desde arriba de la banda. Desgaste nulo,
modo dios, sistemas bloqueados o aislados y cruces inclusivos de salud cero
o terminales no quedan admitidos implícitamente. Un corte positivo anterior
de trabajo, fallo, llegada, electricidad o supervivencia conserva su
prioridad. Empates y varios cortes próximos necesitan regla explícita de
orden o el bloqueo técnico existente; ninguna tolerancia amplia los convierte
en un único acontecimiento.

El bucle `_settle_ordinary_causal_instant()` aporta la estructura útil:
resuelve primero llegada y trabajo ya vencido, revalida regulación eléctrica
tras cambios de estado y limita intentos. Una futura rama de salud tendría
que seleccionar el corte local admisible *antes* de proyectarlo a un marcador
de duración cero, aplicar solo la primera salud inferior representable,
ejecutar las consecuencias de salud vigentes y reiniciar el pronóstico
instantáneo dentro de la transacción descartable. Debe demostrar que ese
corte de salud es el primer límite positivo relevante; insertar sin más un
límite de salud cero adelantaría trabajos anteriores. Un marcador repetido sin
cambio efectivo sigue siendo bloqueo. En A0 era una propuesta; A1 precedente
es la conducta vigente.

La transición de referencia se adelanta como máximo `5,55e-15 s`, cerca de
`4,65e-8` de un ULP absoluto G/P. No se pierde duración G/P/B; el posible
error en energía, desgaste, riesgo y temporizadores está acotado por la
diferencia entre tasas anterior y posterior integrada durante ese adelanto.
La admisión general debe imponer un **límite absoluto pequeño de tiempo
jugable** independiente del ULP absoluto del reloj, más cotas de esas
diferencias de tasas y del ULP de salud cuantizado. Por ejemplo, un límite
provisional de `1e-9 s` acotaría un millón de adelantos admisibles a
`1e-3 s` de desplazamiento acumulado de régimen, no de deriva del reloj.
Ciclos repetidos de reparación y degradación impiden una cota vitalicia
incondicional del error de efectos sin presupuesto persistente o prueba de
un número finito de transiciones. Un límite, un máximo por petición y la
frecuencia medida a largo plazo son criterios de aceptación; el presupuesto
exacto sigue por decidir. Si falla la admisión, se conserva el
`TemporalResolutionError` transaccional en vez de consumir un ULP completo.

| Política | Alcance y ventaja | Coste o límite |
| --- | --- | --- |
| Transición instantánea acotada de salud estricta | Cambio pequeño de vía ordinaria; el caso de referencia puede reanudarse con G/P/B y guardado vigentes. | Adelanta el cambio un tiempo local diminuto y puede añadir un ULP de salud, mientras la petición completa se integra. No resuelve otros cortes subresolución. Necesita cotas de admisión, orden, efectos y acumulación. |
| Política general de tiempo efectivo | Una regla de escala jugable para todos los cortes pequeños. | Cambio amplio en trabajos, fallos, electricidad, radio, supervivencia y navegación física; prioridades y contabilidad requieren un contrato transversal nuevo. |
| Relojes compensados persistentes | Conservan duraciones físicas locales y orden estricto tras guardar/cargar. | Mayor precisión e invasión: cambian reloj, persistencia, fechas y traspaso físico. Proceden si distinciones sub-ULP tienen relevancia jugable. |

Se recomienda experimentar después con la regla acotada de salud estricta,
empezando por igualdad exacta y manteniendo las otras protecciones numéricas.
La aceptación exige negativos sin desgaste y antes del horizonte, varios
cortes cercanos, exclusión terminal, guardado/carga, comparación de peticiones
largas/subdivididas y presupuesto de error medido. El diseño relaja
deliberadamente la hora exacta de inicio y hasta un ULP de salud solo bajo
cotas jugables declaradas; no relaja el tiempo conservado ni repite débitos
de recursos de intervalos positivos. A0 no autorizó implementación; A1
precedente sí.

El alcance estimado de esta opción comprende el selector ordinario de cortes
de salud, el bucle instantáneo acotado, las consecuencias de salud vigentes y
pruebas dirigidas de transacción y guardado. No necesita un nuevo campo de
reloj persistente ni otro esquema de guardado: salud, estado y evento publicado
deben confirmarse juntos, y una petición mixta ordinaria/física debe traspasar
los relojes G/P/B intactos tras integrar el tramo ordinario completo. Reglas
instantáneas semejantes podrían justificarse para umbrales de estado
monótonos, de una sola activación y cuantizados, con causa positiva probada y
efectos acotados. No se aplican automáticamente a llegada, fin de trabajos,
riesgo, agotamiento eléctrico, ventanas de radio o supervivencia terminal:
pueden depender del orden exacto o de un extremo inclusivo y necesitan su
propia demostración. Este alcance es una hipótesis de diseño, no una
autorización de implementación.

## Decisión B2V-A sobre relojes subresolución (diagnóstico histórico)

Con G=P=`1e9 s`, los sensores en salud `0.85` y desgaste positivo llegan a la
primera salud representable estrictamente inferior tras
`5.5477864512550296e-15 s` de tiempo local. El ULP absoluto binario64 de
G/P es `1.1920928955078125e-7 s`. `first_integrated_wear_at()` devuelve
correctamente el cruce local; sumarlo a cualquiera de los relojes absolutos
deja ese reloj intacto. Antes de B2V-A1, el selector ordinario lanzaba por
ello `TemporalResolutionError` antes de integrar. Es un conflicto de representación,
no una falta de pronóstico de desgaste ni un fallo del rollback.
La [regresión productiva](../../tests/test_temp_01b2e.py) comprueba ahora el
rollback técnico de un cruce no admitido que supera el límite aprobado.

Tres alternativas tienen consecuencias distintas:

1. Redondear todos los cortes sub-ULP al siguiente ULP absoluto es sencillo y
   conserva los relojes float y la forma del guardado, pero desplaza esta
   transición de salud unas 21 millones de veces su duración local seleccionada.
   Puede debitar energía, desgaste, ETA, riesgo, mantenimiento y edad de alertas
   bajo el régimen equivocado y juntar acontecimientos locales distintos en
   una misma marca temporal. Incumple el contrato causal y contable.
2. Conservar el progreso sub-ULP solo dentro de la transacción evita cambiar
   el formato de guardado y permite ordenar acontecimientos locales hasta el
   siguiente instante absoluto representable.
   Un terminal, una interrupción, un guardado o una petición reanudada dentro
   del intervalo perdería ese progreso y podría repetir débitos. También
   incumple el contrato vigente.
3. Persistir coordenadas compensadas G/P/B y utilizarlas en selección causal
   ordinaria, integración, comparación y traspaso preservaría el orden local y
   la reanudación, incluso tras guardar y cargar. Añade complejidad aritmética,
   de validación e integración, y cambia la representación de relojes y su
   relación con llegada, radio, fechas narrativas, tránsito físico, serialización y marcas
   temporales de eventos. Requiere persistencia íntegra de la nueva versión
   vigente, pruebas transaccionales y una revisión arquitectónica dirigida
   antes de implementarse. No se exige compatibilidad con guardados de
   versiones experimentales anteriores.

Para un contrato que exija tiempo local sub-ULP exacto, la alternativa 3
confirmaría cada corte una vez y vigilaría el progreso compensado. B2V-A0
evalúa en cambio una abstracción acotada más sencilla. Las peticiones exteriores
cuya duración completa está por debajo de la resolución absoluta soportada
siguen rechazadas; esta regla debe separarse de los cortes internos de una
petición representable. Las comprobaciones globales de resolución se conservan
para los casos realmente irresolubles.

El `ClockState` actual almacena G, P y B como valores absolutos binario64.
`select_duration_boundary()` rechaza un corte positivo si su suma no mueve G
o P; `_advance_ordinary_causal_interval()` también exige que cada candidato
positivo mueva G absoluto. Relajar solo una comprobación deja el tiempo local
transcurrido sin registro persistente. Pronosticar de nuevo desde la misma
fecha absoluta puede repetir un corte o débito y alterar el orden de un
trabajo, llegada o transición de supervivencia cercanos. La regla del
siguiente instante representable del selector físico es válida para su
contrato de segmentos, pero por sí sola no conserva estas duraciones locales
ordinarias ni las causas sub-ULP distintas.

Un diseño de relojes compensados afectaría a `ClockState`, el selector y
candidato ordinarios, la integración de trabajos/riesgo, electricidad/desgaste
y edad P/B, llegadas y fechas G fijas, oportunidades de radio y narrativa,
orden y marcas de eventos, la frontera de duración confirmada de `GameLoop`
y el payload pickle con checksum y `save_version` del guardado. La publicación
transaccional con propietarios estables debe copiar cada componente nuevo del
reloj. La salida física construye hoy `MotionState(clock.t, ...,
clock.ship_elapsed_s)`; los ticks físicos fijan después G/P a partir de
muestras del segmento, y una navegación física concluida puede continuar
ordinariamente en la misma petición pública. Un residuo compensado no nulo
debe cruzar ambos traspasos sin perderse, redondearse a duración extra ni
debitarse otra vez. El tiempo local del segmento físico solo puede seguir
siendo autoritativo si su origen y su conversión de vuelta conservan el mismo
instante.

Si se autoriza, la implementación puede dividirse en unidades acotadas con
verificación sucesiva: (1) aritmética de reloj compensado y guardado/carga
íntegros de la versión vigente; (2) selector ordinario y cortes locales
transaccionales; (3) consumidores de fechas, trabajos y oportunidades con
orden sub-ULP; (4) salida física, llegada y traspaso en petición mixta;
(5) publicación del runtime y validación dirigida de extremo a extremo.
Ninguna unidad parcial puede entregarse de forma independiente mientras sus
rutas temporales afectadas discrepen. La auditoría separada de deuda
automática y presupuesto de hibernación de B2V-B queda fuera de estas unidades.

## Contrato productivo B2E

`Engine.tick()` usa ahora `_advance_ordinary_causal_interval()` en reposo y
tránsito local legado. El tránsito físico conserva su integrador físico.
Una velocidad congelada inválida en un tránsito legado se rechaza con
`ValueError` antes de iniciar la transacción ordinaria. Es un estado inválido,
no una frontera causal recuperable; no se confirma ningún cambio de reloj ni
de partida.
`GameLoop.advance_interval()` comunica al coordinador ordinario la llegada,
las condiciones de despertar y la petición de un solo paso, de modo que cada
frontera confirmada puede detener una petición larga. `step()` y `step_many()`
conservan sus interfaces de listas de eventos; `advance_interval()` guarda en
`clock.last_dt` la duración G local confirmada y `step()` la conserva sin
recalcularla a partir de fechas absolutas.

`OrdinaryCausalAdvanceResult` contiene las duraciones G locales solicitada,
confirmada y pendiente, los eventos confirmados, `interrupted`, `terminal` y
el `blocked_reason` interno. El terminal de supervivencia se distingue del
bloqueo técnico aunque se conserve el texto interno heredado para las pruebas
B2D. `Engine.tick()` lanza `OrdinaryAdvanceStopped` con el resultado tras una
detención parcial técnica o terminal. `GameLoop` lanza
`NavigationAdvanceBlocked` con tiempo y eventos confirmados; su mensaje público
es genérico para bloqueos ordinarios y el diagnóstico interno va separado.
Un terminal confirmado exactamente en el horizonte vuelve normalmente.
Ninguna ruta reintenta un tramo fallido mediante `_tick_interval()`.

Cada petición ordinaria conserva un solo registro de oportunidades narrativas,
radiofónicas y de recuperación entre sus tramos causales. CLI y Textual reciben
una vez el lote de eventos confirmados. El avance automático conserva la
recuperación acotada de deuda monotónica; un terminal lo pausa sin fabricar un
aviso técnico. La hibernación comprueba cada frontera ordinaria para un
despertar legítimo, separa el terminal del bloqueo técnico y conserva el hilo
de trabajo y la política de progreso debug. El paso inicial encola una vez
sus eventos confirmados para CLI/Textual, incluso cuando el terminal coincide
exactamente con el horizonte. La recuperación de exploración al terminar la
hibernación se ejecuta tras un despertar normal o una interrupción no terminal,
pero no después de un terminal confirmado ni de un bloqueo técnico pendiente:
esa llamada puede avanzar planes estructurales, entregar contenido, reintentar
radio y consumir RNG. Una llegada física puede ir
seguida de tiempo ordinario dentro de la misma petición fija. `_tick_interval()`
queda como referencia histórica de validación; `_process_jobs()` y las fases
exteriores antiguas están fuera de la ruta ordinaria productiva. Las bases G
actuales de trabajos y gracia del soporte vital no cambian.

Validación dirigida: las cinco filas de `temporal_ordinary_probe.py` coinciden
entre 1×10 s y 10×1 s mediante `Engine.tick()`. Una partida nueva con semilla
1810 completó 1 000 000 segundos G solicitados mediante
`GameLoop.advance_interval()` sin bloqueo causal. Con un reloj G avanzado,
un sistema situado exactamente en un umbral de salud estricto puede requerir
un cruce menor que un paso G representable; el selector comunica un bloqueo
explícito de resolución sin debitar tiempo. Esta observación histórica quedó resuelta por B2V-A1. La auditoría separada
del mantenimiento físico sigue pendiente.

La comparación breve reproducible está en `tests/temporal_b2e_measure.py`
(mediana de tres clones privados, salvo una muestra de partida larga). El
tiempo histórico/causal aquí fue 213/135 ms para 1 s en reposo, 211/133 ms
para 1 s con trabajo activo, 205/157 ms para 10 s con trabajo activo y en cola,
213/139 ms con dron acoplado, 210/134 ms con dron desplegado, 206/131 ms para
1 000 s en reposo y 208/297 ms para 1 000 000 s de partida nueva. En el caso
causal de 1 s en reposo, selección/integración/clonación/confirmación costó
0,87/0,53/1,83/0,16 ms; en la partida larga,
44,42/25,59/32,43/3,11 ms. La integración mide la fase de duración causal;
la clonación cubre todas las vueltas pickle. La mayor parte del coste inicial
de ticks cortos procede de otras tareas del candidato: una perfilación dirigida
atribuyó 261 de 312 ms instrumentados al planificador narrativo existente y
216 ms a su evaluación de piezas forzadas. No había guardados reales de
jugadores en este checkout y no se añadió una vía rápida paralela.

## Referencia histórica reproducible

Ejecutar la [sonda sintética](../../tests/temporal_ordinary_probe.py) desde
la raíz del repositorio:

```sh
PYTHONPATH=src:. ../retorno_venv/bin/python tests/temporal_ordinary_probe.py
```

Crea estados sandbox desechables con semilla 1810, cargas base de sistemas
y desgaste nulos, sin plazo narrativo, batería de 50 kWh y un trabajo
`CARGO_AUDIT`. Cada escenario compara un `Engine.tick(10)` con diez
`Engine.tick(1)`. El trabajo es sintético; la sonda no comprueba las reglas
de admisión. Emite JSON. Antes de B2E se observaron estos valores:

| Escenario | 1×10 s | 10×1 s | Consecuencia |
| --- | --- | --- | --- |
| Reposo, ETA de J1: 2 s | J1 termina y registra evento/manifiesto en G+10; ETA −8 s | J1 en G+2; ETA 0 | El final depende del tamaño de la llamada. |
| Llegada local legacy en G+5 | `ARRIVED` antes que J1, ambos con fecha G+10 | J1 en G+2 y después `ARRIVED` en G+5 | Se invierte el orden de efectos no simultáneos; aún hay que fijar el orden de un empate real. |
| J1 consume 36 kW hasta terminar | Batería 50,00 kWh | Batería 49,99 kWh | El tick largo carga 0 s del trabajo; los cortos cargan 1 s, porque el tick terminal resuelve antes de integrar electricidad. Los 2 s correctos debitarían 0,02 kWh con eficiencia de descarga unitaria. |
| J1 ETA 2 s y J2 del mismo propietario en cola con ETA 4 s | J1 en G+10; J2 sigue en cola | J1 en G+2; J2 en G+6 | Activación y resultado dependen del tamaño del tick. |
| D1 acoplado, integridad 0, 100 de chatarra | Integridad 0,05; chatarra 99 | Integridad 0,50; chatarra 90 | La reparación pasiva cobra y repara una vez por llamada a `_update_drone_maintenance`, no según tiempo transcurrido. |

Eran defectos de la base 01B0, no aserciones esperadas del futuro
planificador. B1A corrigió la fila de reparación pasiva; la sonda productiva
de B2E corrige las otras cuatro. La sonda queda fuera de la recogida automática de pytest.
Registra orden de eventos, ETA, energía, chatarra e integridad para comparar
la corrección posterior sin dejar pruebas fallidas en la suite general.
TEMP-01B0 no ejecutó suite general ni benchmarks.

## Orden histórico B1C y fases reutilizables

[`Engine.tick`](../../src/retorno/core/engine.py) envía el tránsito físico
a una transacción preparada, pero el reposo y el tránsito ordinario a
`_tick_interval` sobre el estado vivo. Este método adelanta relojes y
llegada legacy, ejecuta `_process_jobs` una vez y luego narrativa,
electricidad, desgaste, mantenimiento de drones, supervivencia, radio y
edad de alertas. `GameLoop.advance_interval` selecciona cortes físicos y,
opcionalmente, parada en llegada. El corte ordinario por autorretorno de
drones no convierte todos los trabajos en causales.

### Contratos de las fases ordinarias B1C

`_tick_interval` sigue orquestando el comportamiento histórico sobre el estado
vivo. Invoca los métodos extraídos una vez por llamada exterior positiva, en
este orden; no hay planificador, clonación de estado ni subdivisión causal nuevos:

| Método | Contrato actual y restricción para B2 |
| --- | --- |
| `_advance_ordinary_clocks` | Calcula el tramo G/P/B según el estado anterior a la llegada y adelanta los tres relojes. B2 deberá usar el tramo elegido y la trayectoria confirmada, no toda la petición exterior. |
| `_integrate_ordinary_pre_arrival_power` | Solo si la llamada cruza una llegada legacy, integra la electricidad del tramo en movimiento antes de llegar y guarda sus condiciones de desgaste. La regulación y sus eventos permanecen en el integrador eléctrico existente. |
| `_resolve_ordinary_arrival` | Realiza la transición de nodo/conocimiento legacy y emite `ARRIVED` antes de los trabajos. B2 deberá invocarlo en el instante elegido, incluidos empates exactos. |
| `_run_ordinary_pre_power_opportunities` | Comprueba alertas iniciales de batería de drones, ejecuta `_process_jobs` una vez con todo el intervalo G exterior, evalúa narrativa una vez y, si procede, recuperación por llegada. Los trabajos aún mezclan débito temporal y efectos; B2 sustituirá esa llamada por las fases compartidas. La narrativa conservará su oportunidad semántica propia. |
| `_integrate_ordinary_duration_stage` | Ejecuta regulación y electricidad posteriores al trabajo, alertas de radiación, desgaste, exposición y mantenimiento de drones en el orden vigente. Electricidad y desgaste usan P donde ya corresponde; el resto del mantenimiento conserva su base G actual, salvo reparación pasiva P. Sus funciones pueden emitir eventos de umbral o usar recursos/RNG de reparación; B2 no puede repetir el método entero por tramo sin más. |
| `_finish_ordinary_outer_call` | Ejecuta consecuencias críticas y alertas; después avanza planes de recuperación, reintenta oportunidades de radio, registra eventos y envejece alertas una vez por llamada exterior. La recuperación por llegada también avanza planes antes: una llamada que cruza llegada los invoca actualmente dos veces. La edad de alertas aún trunca `dt` por llamada. |

B1C solo trasladó estas operaciones a métodos con nombre. La
[sonda ordinaria](../../tests/temporal_ordinary_probe.py) sigue mostrando
reparación pasiva igual con intervalo largo o subdividido y las mismas cuatro
diferencias pendientes de trabajo/llegada/electricidad/cola anteriores a B1C.
Las [pruebas de caracterización](../../tests/test_temp_01b1c.py) fijan
resultados, orden y número de invocaciones discretas en reposo y llegada
local legacy. La reparación B1A y el riesgo acumulativo B1B/F/F2 conservan
sus implementaciones actuales.

Para B2, hay que seleccionar fronteras ordinarias G de trabajos/fallos,
llegada, electricidad y drones antes de integrar el tramo y mantener la carga
del trabajo anterior a su finalización durante ese tramo. Se integrarán
relojes/electricidad/desgaste/exposición con la duración efectiva y luego se
resolverán umbrales, llegada, trabajos vencidos y colas nuevas en el extremo.
Tras cada cambio habrá que recalcular previsiones. La fase de duración
extraída necesita separarse más donde la regulación o el mantenimiento
resuelven efectos discretos. Narrativa y radio conservarán oportunidades
semánticas propias; el avance de planes de recuperación necesita una regla
explícita entre llegada y cierre de llamada. Cada tramo candidato se
confirmará transaccionalmente sin perder los tramos anteriores confirmados si
otro falla. La reparación pasiva requiere elegibilidad exacta por subintervalo
cuando trabajos o regulación eléctrica cambian la bahía, también durante
navegación física: la comprobación conservadora de B1A puede omitir tiempo
anterior válido. Estas tareas pertenecen a B2 y B1C no las implementa.

### B1C-F: regresión de finalización física en inercia

El usuario comunicó una ejecución general de **761 pruebas y
169 subpruebas superadas, una prueba fallida, en 454,91 s**. El único fallo
fue `test_productive_repair_completes_at_causal_time_while_ship_moves`.
B1C solo reorganizó `_tick_interval`; esta prueba usa inercia física y nunca
entra en ese método. Una ejecución en memoria con `_tick_interval` y
`GameLoop.advance_interval` originales de HEAD reprodujo el fallo sin alterar
archivos. El cambio F2 de `_advance_job_timers` conserva
correctamente ETA positivos y dejó visible un error de redondeo anterior de
`GameLoop.advance_interval`.

En la traza fallida, G inicial era `25.199911329735148` (ULP
`3.552713678800501e-15 s`) y el ETA de reparación `45.0 s`. La primera
petición era `22.5 s`, pero la resta de fechas absolutas
pasó `22.499999999999996 s` a `next_physical_step` y `_tick_inertial`. G llegó
a `47.699911329735144`, con ETA `22.500000000000004 s` y ULP de G
`7.105427357601002e-15 s`. La segunda petición usó ese ETA exacto. Su
extremo absoluto era `70.19991132973514`; al restarle G actual resultaron
solo `22.5 s`, también el intervalo local elegido e integrado. El trabajo
conservó correctamente `3.552713678800501e-15 s` de ETA en G
`70.19991132973514` (ULP de G allí: `1.4210854715202004e-14 s`). La antigua
condición de resto de cuatro ULP en GameLoop salió entonces sin otro corte.
No se inventó tiempo físico ni débito de trabajo.

La corrección conserva la duración solicitada sin ajuste al extremo como
presupuesto local y solo descuenta tramos elegidos y confirmados. El atajo de
resto de cuatro ULP se aplica ahora únicamente al ajuste de extremo nominal
absoluto. Previsión y ejecución siguen usando el mismo corte positivo; una
petición que termina antes del ETA de reparación lo deja RUNNING sin efecto
de reparación. La prueba original queda intacta y una regresión nueva cercana
al corte comprueba ETA positivo, recursos y efectos. No se introduce la
subdivisión ordinaria B2.
La validación dirigida superó 100 pruebas entre los cinco módulos solicitados
y tres módulos causales y de planificación directamente relacionados, más
37 pruebas de navegación nominal y física pública. No se repitió la suite
general.

### B1C-F2: restos locales en extremos físicos

La siguiente suite general ejecutada por el usuario comunicó **761 pruebas y
169 subpruebas superadas, dos fallos, en 443,57 s**. La prueba de reparación
inercial pasó. Ambos fallos nuevos terminaron en `NavigationAdvanceBlocked`
después de que la recuperación alcanzara realmente el extremo G solicitado.
El presupuesto local de B1C-F conservaba un resto positivo no representable,
mientras que el antiguo atajo de cuatro ULP solo afectaba al ajuste nominal.
Son restos aritméticos tras movimiento confirmado, no intervalos físicos
pendientes.

En el ciclo de cinco pagos, G inicial era `648.0075573277359`, con ULP
`1.1368683772161603e-13 s`; la petición era `15.026992818043368 s` y su
extremo G `663.0345501457792`. Al frenado de recuperación le quedaban
`15.026992818043336 s`; selector e integrador utilizaron exactamente ese
intervalo. G alcanzó el extremo, beta llegó a cero y terminó el tránsito
físico. El resto local fue `3.197442310920451e-14 s`, inferior a un ULP de G.
No quedaban trabajos ni transiciones físicas.

En el frenado externo, G inicial era `70.19991132973514` (ULP
`1.4210854715202004e-14 s`), petición `507.93132968878496 s` y extremo
`578.1312410185201`. El corte de inercia fue `477.85944551029337 s` y
llevó G a `548.0593568400285`, donde comenzó el frenado. El presupuesto
local quedó en `30.071884178491587 s`; selector e integrador usaron los
`30.071884178491544 s` reales del frenado. G llegó a `578.1312410185201`
(ULP `1.1368683772161603e-13 s`), terminó el tránsito y quedaron
`4.263256414560601e-14 s` en el presupuesto. No quedaban trabajos ni
transiciones. En ambas trazas se registraron por separado los intervalos
integrados y el movimiento G confirmado, sin necesidad de inventar avance.

El bucle cierra ahora un resto no representable solo si ya confirmó algún
intervalo, G coincide con el extremo solicitado, el tránsito terminó o
comenzó una fase nueva sin transición pendiente, y no hay finalización de
trabajo, fallo de emergencia o llegada local debidos dentro del resto. En
otro caso conserva el bloqueo por resolución. Comprueba el estado real, no
una tolerancia general de proximidad en ULP; una petición inicialmente
subresolución sigue bloqueada. El presupuesto local conserva la autoridad
sobre los cortes representables y no se altera el orden de ETA de F/F2.
La subdivisión ordinaria B2 sigue pendiente.

La validación dirigida superó 193 pruebas entre los módulos exigidos y los
de navegación física, resolución numérica, hibernación y planificación
automática relacionados, más 11 pruebas de navegación R2. No se repitió la
suite general.

Las funciones de trabajos existentes aportan casi toda la mecánica
*discreta*:

| Función | Reutilización y restricción |
| --- | --- |
| `_begin_job_interval` | Activa trabajos en cola elegibles en orden estable; cambia estados y puede emitir eventos, así que debe ejecutarse en la transacción candidata. |
| `_next_job_completion_s` | Obtiene de forma pura la menor ETA RUNNING, incluido cero. Hoy presupone ETA G; TEMP-01B debe comparar instantes G convertidos tras etiquetar dominios. |
| `_advance_job_timers` | Débito de un solo uso que impide saltar una finalización causal. Hoy recibe `dt` G; después debe descontar a cada trabajo segundos de su dominio persistido. |
| `_resolve_job_interval` | Resuelve interrupciones, riesgos y efectos una sola vez en orden del planificador. Debe ejecutarse tras los efectos continuos del tramo y en la fecha real de la frontera. Falta decidir el riesgo entre subdivisiones. |
| `_begin_physical_job_slice` | Modelo para cerrar trabajos de ETA cero y reactivar colas en el mismo instante. Reutilizar la lógica compartida, sin ejecutar el integrador físico completo para el reposo. |

### Contrato del selector B2A

[`Engine._select_ordinary_boundary`](../../src/retorno/core/engine.py) es una
previsión interna y de solo lectura para reposo y tránsito local legacy.
Recibe un `GameState` candidato, la **duración G local** restante y un
`_JobInterval` causal reciente devuelto por `_begin_job_interval` sobre ese
mismo candidato. La preparación puede activar o interrumpir trabajos y
generar el único umbral persistente de riesgo, así que pertenecerá a una
transacción preparada; el selector nunca la ejecuta. Los marcadores opcionales
de límites eléctricos instantáneos y las selecciones cero ya vistas se
limitan a ese instante candidato. Rechaza un intervalo obsoleto o resuelto y
un estado de navegación física.

El resultado reutiliza `BoundarySelection` y `TemporalLimit`: duración G
local elegida, extremo G y P acumulado, `causes` ordenadas, límites
condicionales `deferred` y marca de reevaluación. La duración cero es una
frontera **instantánea** que exige resolución sin adelantar el reloj; una
duración positiva debe mover los relojes G y P de forma representable. La
repetición de una firma cero sin resolver produce `TemporalResolutionError`.
La nueva utilidad `select_duration_boundary` de `nav_coordinator` compara
duraciones locales exactamente. No agrupa ETA y fallos positivos separados
por pocos ULP aunque redondeen a la misma fecha G absoluta. Un corte positivo
no representable bloquea; la regla de resto aritmético B1C-F2 sigue siendo
una regla separada y posterior a la confirmación en `GameLoop`.

Los candidatos son el horizonte pedido, `arrival_t` (la única resta necesaria
de fecha absoluta para la llegada legacy), ETA de trabajos RUNNING, fallos
previsibles de emergencia, `power_limits` de la fotografía eléctrica y de
recarga actual convertidos desde P mediante el factor propio constante previo
a la llegada, y el corte de reserva por consumo inactivo de drones desplegados.
Los empates exactos conservan el orden de entrada: llegada antes que trabajos,
orden estable de trabajos preparados y fallo antes de finalización del mismo
trabajo. Los trabajos en cola o pendientes de confirmación carecen de ETA de
finalización hasta ser ejecutables. La reserva supone consumo y requisito de
retorno constantes; el coste discreto de un trabajo se reconsidera al
terminarlo. La selección no cambia recursos, RNG, eventos, conocimiento ni
salida pública.

**Contrato para B2B/B2C:** dentro de la transacción candidata, preparar trabajos,
resolver trabajos de tiempo cero y regulación eléctrica, y seleccionar un
tramo positivo. Integrar relojes, electricidad con la carga de trabajos
*anterior a su finalización*, desgaste y otros efectos continuos solo hasta
ese corte. Descontar ETA por la duración G confirmada. En el extremo,
resolver umbrales continuos, llegada, fallos y trabajos en el orden aprobado;
revalidar trabajos tras la llegada, activar nuevas colas y volver a prever.
Publicar cada tramo solo tras validarlo y conservar los tramos anteriores si
falla uno posterior. No repetir oportunidades narrativas, de radio,
mantenimiento ni RNG por cada subdivisión. Sin cortes relevantes, conservar
la vía ordinaria rápida de una sola llamada.

Este selector **no** prevé cambios de estado causados por deslastre, efectos
de trabajos, elegibilidad de bahía, recursos de reparación pasiva, creación
de autorretorno, supervivencia, ventanas de radio u oportunidades narrativas.
Los controles eléctricos instantáneos deben resolverse en el candidato y
rehacer la fotografía; los cambios posteriores exigen nueva previsión o
bloqueo técnico explícito. `deferred` solo describe límites suministrados con
tiempo desconocido, no todos los fenómenos aún sin modelo. B2B/C deberán
establecer esas garantías antes de usar el selector en el avance productivo.
B2A deja intactos `_tick_interval` y la navegación física. La sonda ordinaria
conserva las cuatro diferencias conocidas de trabajos/llegada/electricidad/
colas y la equivalencia de reparación pasiva.

Validación dirigida de B2A: 151 pruebas y 14 subpruebas superadas entre el
selector y las regresiones de riesgo y planificación de trabajos, B1C/F2,
electricidad y tiempo propio. La sonda ordinaria finalizó con las mismas
cuatro diferencias pendientes; no se ejecutó la suite general para B2A.

### Tramo B2B sobre candidato desechable

[`Engine._advance_ordinary_causal_candidate`](../../src/retorno/core/engine.py)
avanza como máximo un tramo positivo elegido por B2A sobre un **candidato
desechable propiedad del invocador** y devuelve la selección y los eventos.
No lo llaman `Engine.tick`, `GameLoop` ni el integrador físico. No clona,
confirma ni revierte el estado; ante cualquier excepción o
`OrdinaryCausalBlocked`, el invocador debe desechar el candidato. Un
horizonte solicitado de cero solo resuelve trabajos instantáneos, sin crear
avance ficticio de los relojes.

`_settle_ordinary_causal_instant` resuelve una llegada legacy vencida antes
de los trabajos, prepara los elegibles mediante `_begin_job_interval`,
resuelve ETA o riesgo cero con el temporizador y resolutor compartidos, y
repite para las colas recién elegibles. Ejecuta la regulación eléctrica de
duración cero, revalida trabajos si cambia el estado operativo, vincula los
límites matemáticos cero ya tratados a la fotografía actual y atiende una
decisión de reserva de retorno de drones vencida y el aviso inmediato de
batería. Tiene un límite finito de progreso. Antes del tramo positivo, la
unidad bloquea límites diferidos y condiciones conocidas todavía no
coordinadas de supervivencia, narrativa, radio, recuperación y bus eléctrico.

La duración G positiva elegida alimenta `_advance_ordinary_clocks`; su
duración P efectiva alimenta la fase eléctrica y de desgaste ordinaria
existente y las oportunidades B1A de reparación pasiva. Esa fase se ejecuta
**antes** de los efectos terminales del trabajo, por lo que un trabajo activo
aporta todo su consumo hasta su corte de finalización o fallo. La misma
duración G se descuenta una sola vez mediante `_advance_job_timers`, incluida
la exposición B1B al riesgo. Los controles de umbrales continuos preceden
a la llegada; la llegada se resuelve antes del planificador de trabajos,
que da prioridad al fallo frente a la finalización del mismo trabajo. La
unidad activa después las colas nuevas y cierra sucesores de tiempo cero en
el mismo instante G. Registra los eventos devueltos una sola vez en el
candidato. Cada llamada siguiente vuelve a preparar y prever; un efecto de
trabajo que cambie la demanda no reutiliza la decisión eléctrica antigua.
`causes` describe coincidencias, pero no determina por sí sola el orden de
resolución de efectos distintos.

La unidad bloquea si cambia un estado operativo, se alcanza el límite del
casco o cambia el estado de un dron dentro de un tramo sin un corte ordinario
seguro. También bloquea antes de integrar una fecha narrativa conocida, un
registro de radio pendiente, un plan de recuperación, un estado crítico de
supervivencia, una alerta de bus eléctrico o un cruce de batería baja de un
dron desplegado aún sin previsión. Son guardas conservadoras: no
constituyen previsiones completas de desgaste, radiación, gracia de soporte
vital, descubrimiento radiofónico ni todas las condiciones de drones. En
particular, se rechaza un deslastre de extremo que cambie el estado de un
sistema antes que atribuir desgaste o reparación previos a las condiciones
posteriores. El candidato bloqueado se desecha; B2C publica solo tramos
validados, informa los restos locales pendientes sin omitir trabajos reales
y conserva el progreso ya confirmado. B2D deberá coordinar
narrativa, radio, recuperación estructural, edad de alertas y demás
oportunidades de la llamada externa, y ampliar los cortes o las guardas para
transiciones aún no modeladas. La ambigüedad B1A de reparación en navegación
física tras cambios eléctricos sigue siendo independiente.

Si una suma de coma flotante sitúa el reloj G absoluto en la llegada legacy
aunque la **duración local** elegida sea menor, el candidato bloquea en vez
de declarar la llegada. El temporizador compartido también conserva una ETA
positiva ante un corte próximo; B2C informa cualquier resto positivo sin
convertirlo en trabajo ni transiciones anticipadas.

Validación dirigida B2B: **174 pruebas y 14 subpruebas superadas**, incluidas
23 pruebas nuevas sobre candidatos, regresiones de trabajos, electricidad y
reparación, y casos de relojes avanzados. La sonda ordinaria histórica aún
presenta sus cuatro resultados pendientes dependientes de la subdivisión;
B2B no está conectado a esa vía. No se ejecutó la suite general ni benchmarks
para B2B.

### Coordinador transaccional interno B2C

[`Engine._advance_ordinary_causal_interval`](../../src/retorno/core/engine.py)
acepta una duración local G finita sobre un estado sin navegación física y
devuelve `OrdinaryCausalAdvanceResult(requested_s, advanced_s, remaining_s,
events, blocked_reason)`. Es una **vía interna explícita**: ni `Engine.tick` ni
`GameLoop.advance_interval` la invocan. Cada iteración serializa el último
estado confirmado en un candidato desechable dentro del ámbito existente
`universe_rules_transaction`, ejecuta un tramo B2B, valida su duración y el
avance representable del reloj y publica mediante `_commit_physical_state`,
que conserva las referencias principales. La iteración siguiente parte del
estado recién confirmado. Una excepción en preparación, integración,
resolución o publicación devuelve un bloqueo técnico y descarta el tramo
actual. Los anteriores permanecen confirmados. El mismo ámbito aísla el
diccionario mutable de configuración local a la llamada; los registros del
universo, conocimiento, recursos, RNG y eventos están en el `GameState`
preparado.

El coordinador conserva la duración local solicitada como presupuesto
restante. Solo un tramo positivo publicado lo descuenta; un trabajo
instantáneo puede confirmarse sin añadir tiempo. Un corte positivo no
representable o un resto pendiente se devuelve con causa de bloqueo. Ninguna
tolerancia de fechas absolutas completa trabajos, riesgos o llegadas aún
pendientes. Una guarda finita evita candidatos instantáneos repetidos. Se
puede guardar el estado confirmado y reanudar desde `remaining_s`; tras un
bloqueo no se recurre al integrador histórico.

B2B puede recibir eventos de funciones que también los añaden internamente.
Antes de publicar, B2C registra esas inserciones y las combina con los eventos devueltos por
el tramo según su secuencia monótona, registra cada uno una sola vez y
conserva el límite del historial reciente. Los candidatos descartados no
publican eventos. El resultado solo contiene eventos de tramos confirmados.
Las referencias principales de `GameState` mantienen su identidad también
tras avances parciales.

Las [pruebas dirigidas B2C](../../tests/test_temp_01b2c.py) cubren los cuatro
escenarios de la sonda ordinaria, ETA cero, colas, empates con llegada, fallo
de emergencia, fronteras próximas de pocos ULP, reparación pasiva,
guardado/carga, fallos inyectados en cada fase, reintento y orden de eventos.
Una partida sandbox nueva y sin simplificar **al validar B2C** se bloqueaba
antes del primer tramo positivo por la oportunidad narrativa pendiente, sin
alterar estado ni tiempo. B2D1 eliminó después ese bloqueo concreto. Una
medición local breve (12 estados sintéticos nuevos por caso, petición de
10 segundos) obtuvo medianas de **3,0 ms sin trabajos** y **6,9 ms con un
trabajo de 2 segundos** (dos tramos). Son tiempos diagnósticos, no un
benchmark de rendimiento ni una medida de la futura vía rápida productiva.
La validación dirigida superó **136 pruebas** entre B2C, B2B, B2A, B1A,
B1B, B1C, el planificador causal de trabajos, la coordinación de navegación
y la reparación de motores en inercia. La sonda ordinaria histórica sigue
reproduciendo sus cuatro defectos esperados dependientes de la subdivisión;
B2C no ha sustituido esa vía. No se ejecutó la suite general.

**Prerequisitos restantes de activación B2D:** contabilizar la edad de alertas y el mantenimiento
restante dependiente de llamadas; prever o bloquear de forma conservadora las
transiciones eléctricas, de desgaste, supervivencia y drones antes de
cruzarlas. La vía rápida segura deberá usar la misma semántica causal y el
mismo contrato validado de fronteras cuando no haya trabajos elegibles ni
cortes relevantes, evitando clonar candidatos en ese caso demostrado. No
deberá volver silenciosamente al orden histórico de trabajos. La
ambigüedad B1A de reparación durante navegación física y los cambios amplios
de dominios G/P, relojes externos independientes y propagación radiofónica
pertenecen a trabajos posteriores TEMP-01C/D/E/F cuando no bloqueen una
transición productiva concreta.

### Oportunidades semánticas B2D1 en la vía interna

El coordinador B2C pasa a cada candidato un contexto de oportunidades que solo
se actualiza al confirmar el tramo. El selector B2A admite cortes G positivos
para la evaluación narrativa periódica programada y para el comienzo de la
ventana de una emisión radiofónica **conocida y pendiente** cuando el receptor
y las condiciones espaciales y de contenido la admiten; no añade cortes si
esas fechas son irrelevantes. Una
evaluación narrativa vencida al inicio se resuelve tras los trabajos ETA cero,
sin adelantar el reloj. En una frontera positiva, el orden es integración
continua, llegada, riesgo/finalización de trabajos y colas, evaluación
narrativa programada, recuperación motivada por llegada y captura de radio
conocida. Al terminar la petición exterior se ejecuta una vez la evaluación
narrativa forzada, seguida de `advance_recovery_plans()` general y un solo
`retry_radio_opportunities()` completo. La invocación productiva normal del
planificador narrativo conserva las dos evaluaciones; B2D1 usa sus parámetros
opcionales solo en la vía interna. La llegada conserva
`ensure_exploration_recovery(..., "arrival")`, que incluye su propio avance
de planes y reintento de radio. Los cortes de trabajos o electricidad no
añaden búsquedas radiofónicas, pases generales de planes ni evaluaciones
narrativas forzadas.

La captura de emisiones conocidas reutiliza `capture_radio_opportunity()` y
responde al inicio de ventana o a cambios de admisión efectiva de cada emisión
pendiente. La firma usa la comprobación productiva
`radio_block_reason(state, opportunity)`, incluidas las restricciones
espaciales, de acoplamiento y contenido. Si una recepción modifica la
admisión de otra emisión en el mismo instante, el coordinador reevalúa en
orden determinista de claves hasta que no queda ninguna identidad recién
admisible; cada identidad se intenta como máximo una vez por invocación,
con una guarda finita. Una admisión rechazada sin cambios no se reintenta por
cada corte computacional. La recuperación de llegada y la captura de una
emisión conocida invalidan el corte anterior aunque la rutina no devuelva
un evento de recepción. Un cambio no previsto del régimen del receptor dentro del tramo
bloquea y revierte explícitamente el candidato. Las emisiones aún no
descubiertas conservan el presupuesto de búsqueda por llamada exterior;
la intersección completa de trayectoria y ventana, y la recepción durante
hibernación, pertenecen a trabajos radiofónicos posteriores. La recuperación
estructural no tiene fecha independiente según su contrato actual: la
reevaluación general ocurre una vez por petición exterior terminada, y la
llegada usa su ruta específica. Si falla un tramo posterior, solo persisten
los efectos ya confirmados; la reanudación no repite evaluaciones periódicas
ni capturas registradas.

B2C registra cada inserción en el historial de eventos del candidato antes
de que el límite de 50 entradas pueda expulsarla, combina ese registro con
los eventos devueltos por el tramo y publica IDs únicos en orden de creación.
Así incluye rutinas que registran internamente múltiples eventos sin depender
solo del historial reciente. El registro se descarta con el candidato fallido.
Ni el candidato oculto ni una emisión no recibida divulgan conocimiento.

Las [pruebas B2D1](../../tests/test_temp_01b2d1.py) cubren fechas iniciales y
futuras, empates, independencia del número de cortes, radio local y ventanas
conocidas, recuperación general y por llegada, más de 50 eventos internos,
rollback, reanudación parcial y variación de mundo oculto. Una partida nueva
completa de prueba avanza **30 segundos G** superando la oportunidad narrativa
inicial sin nuevo bloqueo. Esta sonda breve no demuestra preparación
productiva: B2D2/D3 conservan la edad de alertas y las transiciones
eléctricas, de desgaste, supervivencia y drones aún no modeladas. La vía
ordinaria histórica y la navegación física productiva no cambian.

Validación dirigida: **39 pruebas superadas** en B2D1/B2C tras el ajuste
final de admisión radiofónica; **59 superadas** en el grupo B2B/B2A/trabajos/
navegación sin cambios durante esta intervención; **29 superadas** en pruebas
de navegación física directamente relacionadas y **13 superadas** en casos
seleccionados del smoke de recuperación estructural. Pasaron el smoke de
narrativa y 43 grupos del smoke de radio espacial y temporal. Los scripts
completos de recuperación estructural y exploración se detienen en aserciones
heredadas sobre `ship.in_transit` tras Travel físico; quedan fuera de esta
vía interna y sujetos a QA-01. La sonda ordinaria histórica conservó sus
cuatro defectos conocidos dependientes de subdivisión y la reparación pasiva
independiente del número de llamadas. No se ejecutaron suite general ni
benchmarks extensos.

**Validación dirigida B2D1-F:** pasaron 46 pruebas B2D1/B2C tras corregir la
admisión efectiva, los 43 grupos del smoke de radio espacial y temporal y
los 18 grupos de comunicaciones pasivas. Los casos añadidos cubren una
restricción de contenido liberada durante o después de una ventana finita,
liberación discreta, restricciones sin cambios, emisiones dependientes,
invalidación sin evento, rollback y reanudación, y presupuesto exterior de
búsqueda inalterado. B2D2 y el trabajo radiofónico posterior quedan fuera de
esta corrección.

## Orden causal propuesto para un intervalo ordinario

1. En el instante actual, preparar trabajos elegibles en una transacción
   candidata. Resolver sucesivamente ETA cero y nuevas colas desbloqueadas
   sin adelantar relojes. Terminar cuando no quede transición instantánea;
   cada vuelta debe cambiar estado, evento o cola, o informar bloqueo técnico.
2. Prever el límite positivo más cercano entre final de trabajo RUNNING,
   llegada legacy, cortes eléctricos/de reserva de dron existentes y fin del
   intervalo pedido. Seleccionar solo duraciones locales exactamente
   coincidentes. Una futura ETA P se convierte en instante G sobre
   la trayectoria activa; en reposo P=G y el tránsito legacy tiene factor
   propio constante a cada lado de la llegada. Reprever tras cambios de
   carga, estado o fase.
3. Integrar los **efectos continuos** de relojes, electricidad (con la
   carga de los trabajos activos durante todo el tramo), desgaste,
   exposición y demás tasas durante el tramo elegido. Descontar las ETA
   RUNNING con esos mismos tiempos reales G/P. No ejecutar mantenimiento
   contado por llamadas, narrativa, reintentos de radio ni RNG discreto
   solo porque se añadió un corte de trabajo.
4. En el extremo, resolver umbrales continuos y después la llegada legacy
   si fue seleccionada; luego resolver trabajos vencidos o interrumpidos en
   orden estable. Se conserva así la prioridad actual llegada-antes-trabajo
   en un *empate exacto*; esta política ya está aprobada para B2.
   Un trabajo estrictamente anterior a la llegada se resuelve antes.
   Registrar eventos con la fecha G del extremo y recalcular potencia y
   elegibilidad para el tramo siguiente.
5. Activar trabajos en cola recién desbloqueados y cerrar ETA cero en ese
   mismo instante. Proseguir solo si avanza el reloj o cambia de forma finita
   el estado discreto. Una frontera positiva por debajo de la resolución
   del reloj debe producir bloqueo causal técnico, no saltarse ni repetirse.

La interrupción se comprueba contra el estado confirmado en la frontera
candidata, tras los efectos simultáneos anteriores según el orden declarado.
Si una previsión condicional deja de ser válida, hay que recalcularla antes
de integrar energía o ETA. Activar una cola no cobra retroactivamente energía
ni tiempo. Un trabajo terminal no puede cobrar combustible/chatarra ni
consumir RNG dos veces.

## Obstáculos de subdivisión y límites del alcance

| Proceso / código | Por qué cambia con una subdivisión ingenua | Prerrequisito o aplazamiento |
| --- | --- | --- |
| Reparación pasiva en `_update_drone_maintenance` | En 01B0, una chatarra y posible RNG por llamada con independencia de `dt`; la sonda mostró 1 frente a 10 débitos. | **B1A implementada:** oportunidades P persistentes con cadencia provisional de 1 s; véase la [especificación](drone-passive-repair.es.md). Los cambios ordinarios dentro del intervalo aún requieren B2. |
| Riesgo de emergencia en `_maybe_fail_emergency_job` | En 01B0, una tirada con `clamp(p_fail_per_s × interval.dt_s)` al resolver cambiaba probabilidad y orden RNG entre tramos. | **B1B implementada:** [riesgo acumulativo](emergency-job-risk.es.md) y umbral persistente; la fecha del evento ordinario aún requiere B2. |
| Carga eléctrica y efectos de trabajos | Hoy `_process_jobs` termina el trabajo antes de integrar electricidad para esa llamada. | **Imprescindible.** Integrar la carga anterior a la frontera y después cambiar estado; recalcular recarga y regulación tras el efecto. |
| Consumo en reposo, descontaminación, exposición y edad de alertas | El mantenimiento mezcla tasas G con reparación por llamada; `_update_alert_timers` trunca cada `dt` mediante `int(dt)`. | **Imprescindible para no crear nuevos artefactos.** Extraer las tasas, mantener dominios actuales hasta migración y acumular fracciones de edad o dejar esa edad en una fase exterior explícita. |
| Planificador narrativo y planes de recuperación | Se evalúan una vez por llamada ordinaria; pueden certificar conocimiento o usar RNG. | Una invocación por oportunidad semántica programada, nunca por nuevo tramo de trabajo. Rediseño completo aplazable si los trabajos no alteran elegibilidad; en otro caso prever o bloquear. |
| Reintento y paginación de radio | Reintentos y presupuesto de búsqueda dependen de llamadas, y un trabajo puede cambiar el receptor. | No multiplicar reintentos por corte. La intersección trayectoria/ventana y recepción durante hibernación están aprobadas para trabajo posterior; cambio de receptor por trabajo exige corte explícito o aplazamiento técnico. |
| Supervivencia, alertas, autorretorno y disparadores del mundo | Algunos se muestrean al final de la llamada; repetirlos puede duplicar avisos o RNG. | Auditar cada función antes de llevarla al bucle de tramos; comprobar transiciones idempotentes y tratar semánticas de umbral pendientes aparte. |

Las tres primeras filas y la separación segura de funciones por llamada son
condiciones para subdividir trabajos de forma general. Migrar por completo
radio, narrativa, nodos remotos, soporte vital y biología corresponde a otras
fases TEMP-01, pero no se puede ignorar un cambio de sus condiciones causado
por un trabajo. Sin trabajo activo ni frontera relevante, no añadir cortes:
conservar vía rápida ordinaria y rendimiento de hibernación R2.

## Transacción acotada y avance parcial

Aplicar los principios existentes de confirmación de estado y transacción
de reglas del universo **por cada tramo causal seleccionado**, sin imponer
clonar todo el estado en cada tick ordinario. Una primera implementación
puede preparar solo los tramos sensibles a trabajo/llegada con la transacción
pickle existente; la vía rápida sin fronteras sigue siendo directa. Tras
medir, se podría sustituir por un diario de campos. Publicar estado y
eventos solo después de validar previsión y efectos del tramo. Si falla el
tramo N, descartar solo N; los tramos 1…N−1 siguen confirmados, con relojes,
recursos, RNG y eventos. Devolver o lanzar un resultado estructurado con
tiempo G y eventos confirmados para que `GameLoop` informe del avance real y
pause el tiempo automático. No repetir tramos confirmados al reintentar ni
permitir guardado entre mutación provisional y rollback.

El reloj G del extremo gobierna el avance parcial; los relojes propio y
biológico avanzan por la trayectoria efectivamente integrada. Las ETA y el
progreso persistidos deben corresponder a ese extremo. Usar la misma frontera
seleccionada para previsión e integración y tratar límites simultáneos una
vez. Conservar las referencias externas estables a `GameState` al confirmar
un tramo preparado. Antes de extender las transacciones, comparar el
rendimiento de hibernación sin trabajos y ticks automáticos cortos con la
vía rápida actual.

## Contrato de aceptación e implementación incremental

Comparar 1×10 s y 10×1 s por observables causales: instantes G de trabajo y
llegada y orden estable de empates, estados/ETA, cantidad y orden de débitos
económicos, energía dentro de tolerancia de coma flotante con eficiencias
actuales, conocimiento adquirido y oportunidades RNG confirmadas una sola
vez. Comparar trabajos P en reposo y aceleración/crucero/frenado por duración
P integrada y frontera G inversa. No exigir igualdad binaria de todos los
registros del universo ni de identificadores incidentales de eventos; la
salida pública no puede revelar conocimiento oculto. Probar además ETA cero,
fronteras simultáneas, interrupciones, activación de colas, fallo parcial,
guardado/recarga a mitad de trabajo y rendimiento de hibernación.

1. **01B1, prerrequisito:** separar tramo continuo ordinario y fase discreta
   de frontera; conservar comportamiento sin trabajos. Inventariar funciones
   por llamada con sondas. B1A ya aporta reparación pasiva P y B1B aporta
   riesgo acumulativo antes de subdividir en general.
2. **01B2, trabajos G ordinarios:** utilizar las fases existentes de trabajo,
   seleccionar cortes G de finalización/llegada, contabilizar energía antes
   de resolver, tratar ETA cero y colas y confirmar por tramo. Validar las
   cinco sondas, atomicidad y ausencia de funciones repetidas. Los trabajos
   productivos permanecen en G.
3. **TEMP-01B reanudada:** persistir dominio G/P explícito para `Job.eta_s` y
   convertir duración P restante a G en trayectorias ordinarias y físicas
   mediante el coordinador compartido. Probar trabajos P sintéticos y
   guardado/recarga vigente; no migrar trabajos productivos ambiguos.
4. **TEMP-01C/D/E/F:** migrar trabajos aprobados y subsistemas restantes
   por dependencias, con validación separada de radio, drones, supervivencia,
   narrativa y evolución externa. Ninguna migración pertenece a 01B0.

Aprobado tras 01B0: cadencia provisional de reparación pasiva P de 1 s
(B1A), riesgo acumulativo con umbral persistente (implementado en B1B) y prioridad
de llegada antes de trabajo en empate exacto con revalidación (pendiente B2).
Siguen pendientes los marcos de trabajos ambiguos, sintaxis final de
hibernación y programación del despertar biológico. Los otros cuatro
defectos de la sonda 01B0 permanecen pendientes de B2.

## Unidad acotada de supervivencia B2D2 (vía interna)

El selector interno incluye ahora la duración restante de la gracia de
soporte vital en tiempo **galáctico** cuando `life_support` está apagado. Se
conserva la base productiva actual; la migración aprobada a P pertenece a
TEMP-01E. Cada tramo carga la duración sólo al régimen apagado que ocupó el
tramo. Llegada y trabajos vencidos se resuelven en el extremo antes de la
consecuencia de supervivencia de duración cero; una reparación exactamente al
vencimiento puede evitar el bloqueo terminal. Si un trabajo apaga el soporte
vital en el extremo, la gracia empieza allí sin cargar retroactivamente el
tramo previo. La rutina productiva existente gestiona aviso, contador,
reinicio y motivo terminal. El apagado de `core_os` se resuelve al instante.

El coordinador confirma el corte exacto de vencimiento y devuelve `terminal
survival: life_support_offline` o `terminal survival: core_os_offline` junto con
la duración local restante. Es un estado terminal confirmado, distinto del
rollback técnico `OrdinaryCausalBlocked`. Otra petición no puede avanzar el
tiempo. El aviso de inicio de gracia se emite una sola vez en el mismo
instante. En empate exacto, la llegada sigue precediendo al trabajo y el
fallo de emergencia precede a la finalización del mismo trabajo.

B2D2-F comunica ese motivo terminal también cuando el vencimiento coincide
exactamente con el horizonte solicitado o una petición de duración cero
confirma un estado terminal ya vencido. Cuando se apaga `core_os`, se detiene
el cierre de la cola de ETA cero antes de iniciar otro trabajo; tampoco se
ejecutan una evaluación narrativa inicialmente vencida ni oportunidades
posteriores de radio o recuperación. Al vencer la gracia, llegada y trabajos
vencidos, incluido un sucesor de reparación con ETA cero, aún se resuelven
antes de comprobar el estado terminal.

Los `power_limits` existentes siguen seleccionando batería vacía/llena, SoC,
calidad, recarga y regulación. El integrador eléctrico productivo y su
deslastre instantáneo siguen siendo los únicos que escriben estado. B2D2 no
altera esas ecuaciones. B2D2B, descrito abajo, resuelve los cambios eléctricos
seleccionados en el extremo y la calidad variable. Un cambio de salud o suelo
del casco no previsto todavía descarta el candidato y conserva el último
tramo confirmado. B2D2C se ocupa de los cortes derivados del desgaste de
sistemas y casco; B2D3 conserva el mantenimiento de drones y la edad de
alertas. No se activa este coordinador en la vía ordinaria productiva ni se
cambia la navegación física.

Validación dirigida: `tests/test_temp_01b2d2.py` cubre vencimiento,
restauración, apagado inmediato de `core_os`, empates de llegada/trabajo,
agotamiento/recarga de batería y rollback por transición de desgaste no
soportada. Una partida sandbox nueva completa con semilla 1810 avanzó tanto
30 como 3600 segundos G por esta vía interna sin bloqueo. Antes de B2D2B,
una petición de 1 000 000 segundos confirmó 4624,000000000002 segundos G y
se bloqueó en el corte siguiente de `low_quality_shed_timer`, a +10 segundos G.

## B2D2B: intervalo eléctrico y regulación terminal

El candidato interno resuelve la regulación inicial de duración cero antes
de seleccionar el tramo. Captura generación y carga reguladas, asignación de
recarga, energía, modo operativo, persistencia de brownout y factores de
desgaste. El tramo eléctrico productivo integra energía, recarga y
temporizadores durante el tiempo propio seleccionado. En una frontera de
deslastre temporizado, aplaza el deslastre terminal hasta contabilizar el
desgaste del intervalo anterior. Una regulación productiva de duración cero
resuelve el deslastre en esa frontera. El candidato siguiente reconstruye su
previsión con el estado resultante.

El desgaste de sistemas combina `nav_electricity.integrate_quality` e
`integrated_system_wear` de navegación física: la integral exacta por tramos
afines de calidad con la instantánea anterior al deslastre, la exposición
acoplada de radiación/casco y los coeficientes productivos de desgaste
ordinario. En reposo el campo ambiental es fijo; el tránsito legacy usa su
interpolación lineal de radiación entre extremos sobre un tramo a velocidad
constante. La dosis de drones usa la integral galáctica de radiación del
tramo. No se aplica retroactivamente el deslastre ni se mantiene constante
la calidad inicial. Un brownout nacido justo al agotarse la batería comienza
allí su temporizador en cero. No se modifican el tick histórico ni la
navegación física.

Un deslastre temporizado seleccionado puede cambiar un sistema no crítico en
el extremo. Se revalidan interrupciones y elegibilidad de trabajos, y se
comprueba la admisión de radio conocida con el receptor terminal. Una
transición de sistema no seleccionada, un cambio de banda de salud, un débito
energético inesperado o el suelo del casco todavía descartan el candidato.
B2D2C debe seleccionar primero las fronteras derivadas del desgaste de
sistemas y casco. Si el campo del tránsito legacy varía sin distancia física
positiva, el candidato se bloquea en vez de inventar una exposición.

`tests/test_temp_01b2d2b.py` cubre deslastre en el extremo exacto, energía y
desgaste anteriores y posteriores, calidad variable, cortes de batería y
brownout, subdivisión, revalidación de trabajos/radio, rollback y supervivencia
terminal. La sonda sandbox completa de semilla 1810 confirma el corte de
deslastre a +10 segundos G y completa la petición de 1 000 000 segundos G sin
bloqueo técnico.

### B2D2B-F: sentido del cruce eléctrico exacto

En un umbral exacto de calidad crítica, SoC bajo o colapso de calidad, el
integrador causal interno usa el mismo sentido de cruce que `power_limits` en
el selector. La igualdad descendente aplica el régimen posterior al cruce;
la ascendente y la estacionaria conservan el superior. Así, el temporizador
de calidad crítica acumula durante todo el intervalo anterior al deslastre
cuando la calidad empieza exactamente en 0,4 y desciende. El deslastre
temporizado se aplaza hasta el extremo seleccionado; la comparación causal
del temporizador no lo adelanta mediante una tolerancia dependiente del reloj.
La resolución instantánea solo marca un límite eléctrico como resuelto tras
completarse cualquier regulación ejecutable. Se conserva el orden de energía,
desgaste anterior al deslastre y revalidación posterior de trabajos/radio.
Las vías predeterminadas histórica y física siguen iguales; las fronteras
derivadas del desgaste corresponden todavía a B2D2C.

## B2D2C: fronteras seleccionadas de desgaste y casco

El selector interno limita primero el régimen eléctrico y operativo vigente
por el corte ordinario anterior. Dentro de ese intervalo reutiliza el mismo
tramo legacy a velocidad constante y el mismo perfil de radiación ambiental
que la etapa de integración. `radiation_limits` aporta cortes positivos de
radiación ambiental e interna y del suelo del casco. `first_integrated_wear_at`
localiza el siguiente umbral de salud de cada sistema: 0,85, 0,60, 0,35 o
cero inclusivo, mediante la integral de calidad existente y la exposición
acoplada de casco/radiación. Si el estado empieza exactamente en un umbral
estricto, busca el primer valor representable inferior. El selector compara
estos cortes con trabajos, llegada, electricidad, supervivencia y horizonte
solicitado mediante duraciones locales G/P.

La energía, la exposición y el desgaste se contabilizan con el régimen
anterior a la frontera seleccionada. Solo las transiciones de salud
seleccionadas pueden cambiar allí un sistema; una transición no prevista
sigue revirtiendo el candidato. Se actualizan generación y distribución y la
regulación eléctrica de duración cero sigue al cambio de salud. Las nuevas
condiciones gobiernan interrupciones y efectos vencidos de trabajos y,
después, la admisión de radio conocida. La llegada conserva prioridad sobre
el trabajo vencido. El apagado de core_os resuelve la supervivencia terminal
antes de trabajos u oportunidades posteriores; la pérdida de life_support
en la frontera inicia allí su gracia en tiempo G. El tramo siguiente vuelve
a prever desde el nuevo estado. El casco puede llegar a cero sin una
consecuencia terminal nueva. El tick ordinario histórico y la navegación
física no cambian.

La validación dirigida cubre bandas de salud, igualdad exacta, generación,
distribución, servicios y trabajos, radio, supervivencia terminal, agotamiento
del casco, proximidad eléctrica, conversión G/P y rollback transaccional.
B2D3 conserva la coordinación del mantenimiento de drones y la edad de
alertas; las transiciones no seleccionadas o no soportadas mantienen un
bloqueo explícito.

### B2D2C-F: débito del tramo terminal y cortes estrictos de salud

Tras un tramo positivo, el candidato interno descuenta exactamente una vez
el ETA en tiempo G y acumula la exposición de emergencia de los trabajos
activos antes de comprobar si `core_os` se apagó en el extremo. El apagado
terminal impide los efectos discretos de finalización y fallo, sucesores en
cola y oportunidades posteriores; el intervalo ya transcurrido queda
contabilizado. Sin terminal, la llegada precede al trabajo vencido, y este
precede al vencimiento de la gracia de soporte vital en empate exacto.

Para un umbral estricto positivo, el selector busca directamente la primera
salud representable inferior a la banda, incluso cuando la salud inicial la
supera. Ya no confirma un tramo intermedio de mera igualdad que pueda dejar
el siguiente cruce por debajo de la resolución de relojes G o P avanzados.
El umbral de salud cero sigue siendo inclusivo. Si la salud ya está
exactamente en un umbral estricto y el siguiente cruce real no puede avanzar
el reloj absoluto, el candidato sigue bloqueando y revierte; ninguna
tolerancia de reloj adelanta la transición.

### B2D3A: mantenimiento de drones y fronteras de transición

El selector ordinario interno corta la descarga en batería baja, agotamiento
y reserva de autorretorno. Corta también la dosis exterior en las bandas
productivas de aviso y desgaste, la descontaminación de drones acoplados en
sus bandas y los suelos de integridad de drones desplegados. Las oportunidades
de reparación conservan la cadencia P de un segundo, el orden estable por ID,
los costes de chatarra y el RNG; no se añaden cortes G por segundo. La recarga
sigue en el integrador eléctrico productivo en P, incluidos sus cortes de SoC
y batería llena.

La recarga, descarga, descontaminación y reparación continuas utilizan el
régimen vigente al comienzo de cada tramo seleccionado. La dosis exterior se
aplica en el extremo, por lo que la banda recién cruzada rige el tramo
siguiente. La reparación se acredita antes de la transición terminal de salud
y del deslastre; una bahía restaurada empieza a acumular tiempo en el tramo
siguiente. Primero se descuentan ETA y riesgo G de los trabajos activos. El
apagado de core_os impide después sus efectos discretos y nuevas
oportunidades de retorno. En caso contrario, la llegada precede a los avisos
de batería y al autorretorno; estos preceden a los efectos y la revalidación
de trabajos. Un dron desplegado se deshabilita en la frontera seleccionada de
batería agotada.

Las pruebas dirigidas cubren deslastre y desgaste de bahía, reparación
concurrente y RNG, recarga normal y lenta, cortes de batería y dosis, empates
de retorno y trabajos, guardado/carga, rollback y supervivencia terminal. La
petición interna completa con semilla 1810 sigue terminando. La vía ordinaria
histórica y la navegación física productiva no cambian. La edad de alertas y
sus umbrales ordinarios corresponden a B2D3B; la activación general y las
migraciones posteriores permanecen en B2E y las siguientes fases TEMP-01.

### B2D3A-F: operadores deshabilitados e integridad efectiva

El planificador ordinario interno rechaza en la preparación los trabajos en
cola y activos cuyo operador es un dron deshabilitado, antes de ocupar al
operador o consumir energía, ETA o exposición de emergencia del trabajo. La
resolución de duración cero y la revalidación en un extremo positivo comparten
la misma interrupción y la devolución única de chatarra reservada. Se conserva
el tiempo de trabajo transcurrido antes de la deshabilitación en el extremo.
`REBOOT_DRONE` conserva la excepción productiva de recuperación: puede comenzar
al liberarse el operador. La navegación física y el planificador ordinario
histórico conservan sus rutas.

El corte de integridad para autorretorno utiliza ahora el máximo efectivo del
dron, igual que la admisión productiva. La igualdad aún supera la compuerta;
el selector busca el primer valor representable inferior. Un cruce que no
pueda avanzar el reloj absoluto mantiene el bloqueo transaccional explícito.
Los niveles descendentes de descontaminación y sus avisos se resuelven en B2D3B.

### B2D3B: edad de alertas y fronteras efectivas

El candidato ordinario interno revalida alertas tras trabajos instantáneos y
regulación, acredita la duración G de cada tramo positivo a las alertas
activas y sin reconocer durante él y vuelve a revalidar después de llegada,
trabajos, regulación eléctrica y supervivencia en el extremo. La edad se
guarda como flotante en la partida de versión vigente. Una alerta nueva no
recibe tiempo anterior; una alerta desaparecida conserva toda la edad previa.
El reconocimiento suspende el incremento y la reactivación crea una alerta
nueva sin reconocer según la regla existente de severidad. `alerts` y
`alert explain` siguen mostrando segundos enteros; acontecimientos y fechas
de primera/última aparición conservan su cronología G entera. El auxiliar de
la vía histórica y física también conserva fracciones, sin cambiar su orden
ni el comportamiento de navegación.

El selector ordinario corta en el tiempo G absoluto vigente de inestabilidad
del bus cuando distribución está dañada o crítica. Selecciona también los
cruces efectivos de SoC 10 %/25 % y calidad 0,25/0,70 usados por alertas,
además de los límites eléctricos existentes. La descontaminación en bahía
elige la primera dosis inferior al umbral inclusivo. Los niveles descendentes
ambientales e internos de nave usan un corte local de clasificación efectiva;
los pronósticos físicos compartidos de radiación no cambian. Trabajos y
llegada se resuelven antes de publicar alertas ordinarias, de modo que una
condición de duración nula en un empate no emite aviso fugaz. Los cortes
siguen siendo transaccionales: edad y avisos de candidatos descartados se
revierten. El apagado del núcleo conserva la edad previa y suprime los
efectos discretos posteriores.
### B2D3B-F: cierre transaccional del residuo aritmético

Si la resta local deja como máximo un ULP G y el reloj absoluto alcanza el
extremo solicitado, el candidato sondea el intervalo residual después de los
efectos del extremo. Solo cierra la petición cuando no queda ninguna frontera
causal en ese residuo. Una evaluación narrativa programada ya vencida en el
extremo redondeado se resuelve una vez antes de la sonda. Entonces el candidato
ejecuta narrativa forzada, recuperación general y búsqueda general de radio
dentro de su transacción y marca el cierre aritmético. El coordinador exige
esa marca; no deduce el cierre solo del reloj. Una frontera real pendiente o
un bloqueo técnico conservan el residuo, y la supervivencia terminal impide
las oportunidades finales ordinarias. El cierre no acredita tiempo, ETA,
riesgo, energía, desgaste ni edad adicional de alertas. La finalización
exacta conserva el orden anterior de oportunidades finales.

Los bloqueos explícitos restantes se clasifican para B2E así. Las barreras
de llamada exterior de narrativa/radio/recuperación del candidato aislado no
requieren otro mecanismo en el intervalo coordinado; la activación productiva
debe usar ese coordinador y verificar orden de acontecimientos y rendimiento.
El aislamiento radiológico aplazado, cortes G/P irrepresentables, pronósticos
incoherentes, cortes cero sin progreso y cambios de estado sin frontera son
defensas numéricas o de invariantes; deben seguir visibles. La conversión de
dominios G/P de trabajos corresponde a TEMP-01B3; trabajos a bordo, tiempos
de drones, supervivencia/registros y evolución externa/narrativa a
TEMP-01C/D/E/F. Las auditorías de mantenimiento y supervivencia en navegación
física son independientes. B2E aún requiere conexión productiva, integración
dirigida con estados reales y validación de rendimiento antes de B2V.
