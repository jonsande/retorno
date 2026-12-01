# T-04B2 — desgaste ordinario de sistemas y casco en tiempo propio

Implementado en `main` desde `1b963ea` (T-04A, T-04B1, CANON v0.6.0).
Código responsable: `src/retorno/core/engine.py`, en `_tick_interval`,
`_apply_degradation` y `_apply_hull_degradation`. Los intervalos relativistas
siguen procediendo exclusivamente de `core/temporal.py`.

La pérdida ordinaria de `ShipSystem.health` y el envejecimiento ordinario del
casco usan segundos propios. En reposo usan el intervalo galáctico; en tránsito
usan la velocidad ya congelada y el intervalo del reloj, nunca una velocidad
recalculada desde la salud actual de engines. La velocidad local existente
alimenta ese mismo cálculo. No se añade multiplicador por velocidad. Se
conservan las tasas base, interpretadas ahora por segundo propio en estas dos
rutinas de envejecimiento.

Se conservan los modificadores existentes:

- Penalización `k_power` por calidad e `k_rad` por radiación interna normalizada.
- Multiplicadores de brownout sostenido para power_core y energy_distribution.
- Multiplicador de sistemas en tránsito NORMAL; CRUISE conserva su comportamiento.
- Modificador ambiental de casco y su factor existente de tránsito o hibernación.
- Bandas de salud, bloqueos de estado, aislamiento forzado, protección god y
  transiciones de engines según salud/módulos.

Al llegar se reutilizan las duraciones de movimiento y reposo de T-04B1.
Después del tramo eléctrico en movimiento, antes de llegada/jobs, se conserva
su calidad eléctrica final, booleano de brownout sostenido, modo operativo,
muestra ambiental y muestra interna filtrada por casco. La segunda muestra usa
el estado eléctrico final en reposo y las lecturas ambiental/interna finales.
El desgaste se aplica en orden de tramos, en su punto original del tick,
después de jobs, narrativa e integración eléctrica. Los argumentos explícitos
de tránsito/modo conservan los modificadores del movimiento aunque la nave ya
haya llegado. El resto en reposo solo se aplica si es positivo; una llegada
exacta no produce una pasada adicional de desgaste de duración cero.

Sin llegada hay una sola pasada con el intervalo propio completo y las mismas
muestras de calidad/brownout/entorno al terminar la electricidad que antes.
La persistencia del brownout ya usa segundos a bordo en T-04B1. No se cambia
ningún temporizador ni fórmula eléctrica. Las transiciones de salud conservan
la marca galáctica del tick. El deterioro afecta a operaciones posteriores;
no recalcula retroactivamente electricidad del tick, velocidad congelada,
llegada ni intervalo de reloj propio. La generación del tick siguiente refleja
un reactor reducido por este desgaste.

Se conserva deliberadamente el muestreo grueso:

- Cada tramo usa su calidad final y condición final de brownout sostenido para
  toda su duración. No se reconstruyen cruces de umbrales dentro del tramo.
- Jobs/reparaciones conservan su programación galáctica anterior al desgaste;
  no se reproducen sus instantes de finalización ni saludes intermedias. Se
  desgastan los sistemas disponibles en esa fase, con sus tasas/coeficientes.
- La radiación ambiental sigue siendo puntual. La interpolación usa el reloj
  ya avanzado del tick; al alcanzar/atravesar la llegada se limita a radiación
  de destino incluso para la muestra de movimiento. No distingue con precisión
  exposición del corredor y condiciones de llegada. Ambas muestras internas
  usan el blindaje previo al desgaste diferido del tick; no se integra de forma
  continua la exposición ni el blindaje.
- Se comprueba equivalencia entre intervalos largos/cortos en condiciones
  estables. Calidad muestreada, umbrales, reparaciones o radiación cambiante
  pueden seguir produciendo diferencias entre ticks gruesos y subdivididos.

El daño instantáneo de `_damage_hull` y la dosis de `_apply_radiation` no cambian.
No se inventa flujo relativista externo, daño de medio interestelar ni modelo
radiológico nuevo. Consumo, integridad, carga, descontaminación y mantenimiento
de drones conservan su dominio anterior. Trabajos, reparaciones, temporizadores
de soporte vital, reglas de hibernación, eficacia biológica, narrativa, radio,
worldgen y recuperación no cambian ni se invocan dos veces por estos tramos.
No se añade bucle por segundo, campo de guardado ni migración.

El deterioro de engines sigue produciendo LIMITED/DAMAGED/CRITICAL y puede
bloquear futuras salidas. La implementación posterior de [engines speed](engines-antimatter.es.md)
añade selección, techos según equipo y precio por escalón, conservando intactos
este integrador de desgaste en tiempo propio y sus coeficientes.

Se cierra la discrepancia concreta de envejecimiento de sistemas/casco de
A-TECH-005 respecto a C-TIME-003, como ya recoge CANON v0.6.0. Maniobras locales,
aceleración/frenado y cambios de velocidad en ruta siguen abiertos. Se deja
`docs/canon/universo.md` intacto. Los manuales EN/ES distinguen envejecimiento
y dosis. No hacen falta comandos, sintaxis de help ni textos de eventos nuevos.

Véanse [validación](../testing/wear-proper-time-review.es.md) y
[contrato eléctrico](electrical-proper-time.es.md).

## Integración ordinaria interna B2D2B

El candidato causal interno combina la integral exacta de calidad existente
con la exposición acoplada de radiación/casco y `integrated_system_wear` de
navegación física. Captura antes del tramo el estado eléctrico y operativo
regulado y lo usa para el intervalo precedente. En una frontera de deslastre
temporizado seleccionada, la regulación productiva de duración cero cambia
el sistema después de aplicar ese desgaste. El multiplicador de brownout
sostenido empieza en el tramo siguiente cuando su umbral se alcanza en el
extremo actual. La etapa histórica productiva y la navegación física siguen
intactas.

En reposo el campo ambiental es constante. El tránsito legacy representa su
interpolación temporal lineal mediante un tramo a velocidad constante; la
pérdida de casco, la exposición interna de desgaste y la dosis de drones
siguen así el campo durante todo el tramo. Un cambio de banda de salud o el
suelo del casco sin frontera de desgaste seleccionada todavía descarta y
revierte el candidato. B2D2C debe localizar esas primeras transiciones
derivadas del desgaste, también cuando cambian generación, radio o
elegibilidad de trabajos.

## Cortes de desgaste ordinario interno B2D2C

El coordinador interno selecciona ahora el primer cruce por desgaste
integrado de la siguiente banda de salud de cada sistema dentro del régimen
eléctrico vigente. Utiliza el mismo `integrated_system_wear` y la misma
exposición radiológica para prever y contabilizar; en reposo pasa a
`first_integrated_wear_at` las condiciones reales del casco sin tránsito.
Las bandas estrictas requieren un valor inferior al umbral; cero es
inclusivo. Los cambios seleccionados se aplican después del desgaste
anterior y luego se reconstruyen las condiciones eléctricas y de trabajo.
También se seleccionan el suelo acoplado del casco y los cortes radiológicos
existentes. Un cambio de estado no seleccionado sigue descartando el
candidato. B2D3 conserva la coordinación del mantenimiento de drones y la
edad de alertas.

B2D2C-F elimina el tramo redundante de mera igualdad en las bandas estrictas
positivas: la búsqueda por desgaste integrado apunta a la primera salud
representable inferior desde cualquier lado de la igualdad. El cero
inclusivo no cambia. Un cruce positivo realmente no representable con un
reloj absoluto avanzado mantenía un bloqueo transaccional explícito antes de
B2V-A1; los cruces fuera de su admisión aprobada siguen bloqueados.

## Regla instantánea acotada de salud estricta B2V-A1 aprobada

Para un corte seleccionado de banda estricta positiva inferior a la
resolución absoluta G/P, el [contrato causal ordinario](ordinary-causal-advance.es.md)
implementa una degradación instantánea acotada. Si la salud comienza
exactamente en un umbral estricto positivo, se aplica la primera salud inferior
con `nextafter` mediante el clasificador vigente con tiempo transcurrido cero,
solo tras demostrar desgaste integrado positivo dentro de una petición
exterior representable, que el corte es el primero y que el adelanto no supera
`1e-9 s` G. La transición de tiempo cero no debita desgaste de
duración positiva, energía, tiempo de trabajo, riesgo ni mantenimiento; el
tramo positivo siguiente integra una vez toda la duración solicitada bajo el
nuevo régimen. La aproximación adelanta el cambio de régimen y puede añadir
un ULP de salud mediante `nextafter`, pero no omite tiempo de reloj ni repite
un débito de duración positiva. El corte inclusivo de salud cero y los saltos
de salud materialmente grandes quedan fuera de la regla. Los cortes no
admitidos conservan el bloqueo transaccional. No cambian el formato de reloj
ni el guardado.
