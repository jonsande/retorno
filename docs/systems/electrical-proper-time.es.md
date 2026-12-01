# T-04B1 — electricidad ordinaria en tiempo propio de la nave

## TEMP-01B2D3B: coordinación interna de alertas

El selector ordinario interno añade cortes de clasificación de alertas en
SoC 10 % y 25 % y calidad eléctrica 0,25 y 0,70, usando el pronóstico
eléctrico vigente y la trayectoria de energía en tiempo propio. Revalida
alertas tras regulación instantánea y trabajo en el extremo, para que el
cambio de carga o generación de un trabajo terminado no deje un aviso
obsoleto o fugaz. La inestabilidad de distribución usa el umbral G absoluto
vigente de 120 s cuando el sistema está dañado o crítico; su significado
temporal sigue pendiente de una decisión posterior. El integrador físico
productivo y sus umbrales no cambian.

Implementado el 2026-11-10 después de T-04A. El código responsable está en
`src/retorno/core/engine.py`; `core/temporal.py` sigue siendo el único cálculo
de intervalos relativistas. Se mantienen potencias, capacidades, eficiencias,
umbrales y reglas de apagado automático configurados.

La generación de `power_core` y la demanda eléctrica de sistemas/trabajos son
kW a bordo. La batería de la nave almacena kWh.
`Engine._integrate_power_interval(state, dt_ship)` usa segundos a bordo para
carga/descarga, `low_q_shed_timer_s` y `brownout_sustained_s`. Conserva límites
de potencia de carga/descarga, eficiencias, topes de capacidad, calidad y
apagados instantáneos. Generación y demanda son kW instantáneos, sin aplicar
un multiplicador de velocidad a la potencia. Solo cambia el intervalo de
integración. En reposo equivale al intervalo galáctico, incluso con perfil CRUISE.

`Engine._tick_interval` reutiliza los intervalos ya calculados para el reloj
de nave. El movimiento interestelar usa `transit_speed_ly_per_year` congelado
por T-04A, incluso tras daño, reparación o cambios de configuración. El viaje
local usa los 20 km/s existentes. Hibernar no multiplica la energía eléctrica
por la tasa separada de envejecimiento biológico.

Cada tramo eléctrico conserva el orden de muestreo de generación, cálculo de
carga y apagados, temporizador de baja calidad, integración de batería y
actualización de calidad/persistencia del brownout. Sin llegada, sigue en el
mismo punto del tick, después de jobs y scheduler de lore. Se conserva el
muestreo inicial de generación; no se reprograman trabajos ni se reconstruyen
sus instantes de finalización dentro de un intervalo.

Si un tick alcanza o atraviesa una llegada, la electricidad tiene dos tramos:

1. Integra el tiempo propio en movimiento con el estado eléctrico en vuelo,
   antes de que los efectos de llegada o finalización de trabajos lo sustituyan.
2. Procesa llegada, trabajos y llamadas de lore/recuperación una sola vez, en
   su orden galáctico existente. Refresca generación para el estado resultante
   e integra el resto en reposo, donde segundos propios y galácticos coinciden.

En la llegada exacta, el segundo tramo dura cero. Refresca telemetría/regulación
final sin cargar ni descargar energía por ese tramo. Un cambio de generación o
consumo en la llegada no puede aplicarse al tránsito anterior. El integrador
eléctrico no invoca el scheduler narrativo, avanza relojes, procesa trabajos,
cambia ubicación, aplica desgaste ni mantiene drones. No hay bucle por segundo.
Se conservan las fronteras existentes de decisión de drones en `Engine.tick`;
T-04B2 reutiliza también estos tramos para desgaste ordinario de sistemas/casco. Los
eventos eléctricos mantienen la marca galáctica del tick que los contiene.

`clock.t`, `last_dt`, ETA, eventos históricos, narrativa y radio siguen siendo
galácticos. T-04B2 convierte [desgaste ordinario de sistemas/casco](wear-proper-time.es.md)
a tiempo propio sin cambiar esta política eléctrica. Trabajos, reparaciones,
radiación, consumo/carga/mantenimiento de drones y reglas de soporte vital/
hibernación siguen recibiendo una vez su intervalo galáctico existente. El cobro de
antimateria y las reglas de aborto no cambian. Los guardados nuevos persisten
valores y temporizadores eléctricos existentes sin campos nuevos, migraciones
ni cambios de formato.

Se explicitan las dependencias y límites existentes:

- Brownout sostenido y calidad eléctrica siguen alimentando el modelo de
  desgaste. El umbral de persistencia se mide a bordo. T-04B2 mide también a
  bordo el intervalo de desgaste y conserva sus multiplicadores de calidad/
  brownout. Estas muestras pueden activar consecuencias en otro momento galáctico.
- Trabajos y soporte de drones ya consultan disponibilidad eléctrica. La energía
  distinta puede cambiar admisión/soporte, pero no convierte sus duraciones,
  consumo ni mantenimiento. No se añade coste eléctrico para drones.
- Reconstruir continuamente instantes de batería vacía/llena, transiciones de
  trabajos y umbrales repetidos de apagado dentro de un tick largo queda fuera.
  Se conserva la política muestreada existente. La equivalencia entre intervalos
  largos/cortos se prueba con circuitos estables sin esas transiciones.
- Las previsiones de recuperación de `core/deadnode_opportunities.py` conservan
  sus estimaciones aproximadas de energía por duración galáctica. No son el
  integrador activo y no se migran ni se usan como referencia energética exacta.

Las lecturas eléctricas CLI/Textual conservan comandos y unidades. Los manuales
bilingües explican kW/kWh y temporizadores a bordo; no hacen falta cambios de
sintaxis de help ni de textos de eventos. Pruebas y resultados:
[validación](../testing/electrical-proper-time-review.es.md).

## Actualización PT001-07B

La descripción anterior conserva el alcance histórico de T-04B1. Desde 07B,
la recarga de drones añade carga variable en kW y se integra en segundos
propios junto a la electricidad. El resto del mantenimiento de drones sigue
en segundos galácticos. La [especificación de recarga](drone-charging.es.md)
define calibración, reserva del 25 %, reparto y cortes causales.

## Coordinación ordinaria interna B2D2

El candidato ordinario interno reutiliza `power_limits` para los cortes de
batería, SoC, calidad, recarga y regulación, y `_integrate_power_interval`
para los cambios de estado. B2D2 no altera las ecuaciones ni la vía
productivas. Los cambios de generación y distribución causados por desgaste
aún requieren un corte fiable de salud antes de aplicar sus nuevas
condiciones eléctricas al tramo siguiente. Un cambio no previsto revierte
su candidato.

## Regulación terminal interna B2D2B

El candidato causal usa el mismo tramo eléctrico productivo para integrar
energía, recarga de drones y temporizadores con la carga regulada inicial.
Cuando `power_limits` selecciona un deslastre temporizado en el extremo, el
tramo aplaza esa acción terminal. Después de contabilizar el desgaste del
régimen anterior, el tramo productivo de duración cero ejecuta el deslastre
y actualiza carga, calidad y brownout. El candidato siguiente recalcula sus
límites, y se revalidan trabajos y radio conocida. Un deslastre temporizado
anterior al extremo seleccionado descarta el candidato. Si la batería vacía
produce brownout justo en el extremo, el intervalo precedente no acumula
segundos de brownout.

La energía se contrasta con la previsión de batería existente para la carga
anterior al deslastre. Las llamadas ordinarias históricas y de navegación
física conservan el comportamiento predeterminado y las ecuaciones
eléctricas. Los cortes de salud derivados del desgaste corresponden a B2D2C.

El tramo causal interno usa `power_limits` para determinar el lado vigente de
los umbrales exactos de calidad y SoC. La igualdad con evolución descendente
entra en el régimen inferior; con evolución ascendente o estacionaria, no.
Esto se aplica al temporizador de calidad crítica, la regulación de SoC bajo
y el colapso de calidad. En esta vía, el temporizador no adelanta el deslastre
por una tolerancia dependiente del reloj: ocurre en la frontera seleccionada,
después del desgaste precedente. La resolución de duración cero bloquea si
queda una regulación eléctrica ejecutable pendiente, en vez de marcar su
límite como resuelto. Estas reglas B2D2B-F no modifican el tramo predeterminado
histórico ni el de navegación física.

## Cambios eléctricos por desgaste interno B2D2C

Los cortes de salud de power_core y distribución se seleccionan ahora con el
desgaste integrado anterior a la frontera. Tras cambiar sus estados de
salud, el candidato interno recalcula la generación, aplica las consecuencias
de distribución y ejecuta la regulación productiva de duración cero antes de
comprobar trabajos y radio. El tramo anterior conserva su generación, carga
y débito de energía originales. El tramo siguiente se prevé desde el estado
regulado; los cambios imprevistos siguen revirtiéndose. No cambia el
comportamiento eléctrico productivo histórico ni físico.
