# TEMP-01B0 — Diseño del avance causal ordinario

Versión inglesa: [ordinary-causal-advance.md](ordinary-causal-advance.md).
Estado: **diagnóstico y propuesta 01B0; prerrequisito de reparación B1A ya implementado**.
La tabla siguiente registra observaciones de 01B0 anteriores a B1A. El diseño aborda el
[bloqueo TEMP-01B](temporal-bases-audit.es.md) antes de introducir el
planificador compartido de trabajos G/P. La [política de dominios aprobada](temporal-domain-policy.es.md)
todavía no está implementada.

## Reproducción del estado actual

Ejecutar la [sonda sintética](../../tests/temporal_ordinary_probe.py) desde
la raíz del repositorio:

```sh
PYTHONPATH=src:. ../retorno_venv/bin/python tests/temporal_ordinary_probe.py
```

Crea estados sandbox desechables con semilla 1810, cargas base de sistemas
y desgaste nulos, sin plazo narrativo, batería de 50 kWh y un trabajo
`CARGO_AUDIT`. Cada escenario compara un `Engine.tick(10)` con diez
`Engine.tick(1)`. El trabajo es sintético; la sonda no comprueba las reglas
de admisión. Emite JSON. En esta versión se observaron estos valores:

| Escenario | 1×10 s | 10×1 s | Consecuencia |
| --- | --- | --- | --- |
| Reposo, ETA de J1: 2 s | J1 termina y registra evento/manifiesto en G+10; ETA −8 s | J1 en G+2; ETA 0 | El final depende del tamaño de la llamada. |
| Llegada local legacy en G+5 | `ARRIVED` antes que J1, ambos con fecha G+10 | J1 en G+2 y después `ARRIVED` en G+5 | Se invierte el orden de efectos no simultáneos; aún hay que fijar el orden de un empate real. |
| J1 consume 36 kW hasta terminar | Batería 50,00 kWh | Batería 49,99 kWh | El tick largo carga 0 s del trabajo; los cortos cargan 1 s, porque el tick terminal resuelve antes de integrar electricidad. Los 2 s correctos debitarían 0,02 kWh con eficiencia de descarga unitaria. |
| J1 ETA 2 s y J2 del mismo propietario en cola con ETA 4 s | J1 en G+10; J2 sigue en cola | J1 en G+2; J2 en G+6 | Activación y resultado dependen del tamaño del tick. |
| D1 acoplado, integridad 0, 100 de chatarra | Integridad 0,05; chatarra 99 | Integridad 0,50; chatarra 90 | La reparación pasiva cobra y repara una vez por llamada a `_update_drone_maintenance`, no según tiempo transcurrido. |

Eran defectos de la base 01B0, no aserciones esperadas del futuro
planificador. B1A corrigió la fila de reparación pasiva; quedan las otras
cuatro. La sonda queda fuera de la recogida automática de pytest.
Registra orden de eventos, ETA, energía, chatarra e integridad para comparar
la corrección posterior sin dejar pruebas fallidas en la suite general.
TEMP-01B0 no ejecutó suite general ni benchmarks.

## Orden actual y fases reutilizables

[`Engine.tick`](../../src/retorno/core/engine.py) envía el tránsito físico
a una transacción preparada, pero el reposo y el tránsito ordinario a
`_tick_interval` sobre el estado vivo. Este método adelanta relojes y
llegada legacy, ejecuta `_process_jobs` una vez y luego narrativa,
electricidad, desgaste, mantenimiento de drones, supervivencia, radio y
edad de alertas. `GameLoop.advance_interval` selecciona cortes físicos y,
opcionalmente, parada en llegada. El corte ordinario por autorretorno de
drones no convierte todos los trabajos en causales.

Las funciones de trabajos existentes aportan casi toda la mecánica
*discreta*:

| Función | Reutilización y restricción |
| --- | --- |
| `_begin_job_interval` | Activa trabajos en cola elegibles en orden estable; cambia estados y puede emitir eventos, así que debe ejecutarse en la transacción candidata. |
| `_next_job_completion_s` | Obtiene de forma pura la menor ETA RUNNING, incluido cero. Hoy presupone ETA G; TEMP-01B debe comparar instantes G convertidos tras etiquetar dominios. |
| `_advance_job_timers` | Débito de un solo uso que impide saltar una finalización causal. Hoy recibe `dt` G; después debe descontar a cada trabajo segundos de su dominio persistido. |
| `_resolve_job_interval` | Resuelve interrupciones, riesgos y efectos una sola vez en orden del planificador. Debe ejecutarse tras los efectos continuos del tramo y en la fecha real de la frontera. Falta decidir el riesgo entre subdivisiones. |
| `_begin_physical_job_slice` | Modelo para cerrar trabajos de ETA cero y reactivar colas en el mismo instante. Reutilizar la lógica compartida, sin ejecutar el integrador físico completo para el reposo. |

## Orden causal propuesto para un intervalo ordinario

1. En el instante actual, preparar trabajos elegibles en una transacción
   candidata. Resolver sucesivamente ETA cero y nuevas colas desbloqueadas
   sin adelantar relojes. Terminar cuando no quede transición instantánea;
   cada vuelta debe cambiar estado, evento o cola, o informar bloqueo técnico.
2. Prever el límite positivo más cercano entre final de trabajo RUNNING,
   llegada legacy, cortes eléctricos/de reserva de dron existentes y fin del
   intervalo pedido. Seleccionar todos los límites dentro de la tolerancia
   numérica compartida. Una futura ETA P se convierte en instante G sobre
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
