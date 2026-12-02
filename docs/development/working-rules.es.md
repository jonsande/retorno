# Reglas permanentes de trabajo para agentes de Retorno

Versión inglesa: [working-rules.md](working-rules.md). Desarrolla
[AGENTS.md](../../AGENTS.md). Las incidencias actuales pertenecen a
[current-status.es.md](current-status.es.md).

## Alcance y repositorio

- Trabajar en intervenciones pequeñas y delimitadas. Definir comportamiento,
  superficies afectadas, criterios de aceptación y exclusiones antes de ampliar
  una tarea.
- Revisar primero el árbol. Preservar cambios ajenos, archivos sin rastrear,
  perfiles del jugador y partidas originales de evidencia. Usar copias privadas.
- No hacer commit, push ni merge sin autorización. No restablecer trabajo ajeno.
  Si el problema excede el alcance, detenerse e informar evidencia e impacto.
- Reutilizar infraestructura, unificar lógica duplicada y evitar
  infraestructuras paralelas. Solicitar autorización antes de implementar
  cambios con riesgos arquitectónicos significativos. Para
  Python usar `/home/jon/prog/retorno_case/retorno_venv/bin/python` en este
  checkout; nunca el intérprete del sistema ni `pytest` sin entorno.

## Evidencia y reanudación

- Ejecutar pruebas dirigidas durante el desarrollo; reservar la suite general
  para hitos de integración significativos o requisitos expresos.
- Registrar comandos exactos, resultados, fallos, mediciones y estado del
  código en notas intermedias reutilizables. No dar por superada una prueba
  interrumpida.
- Reutilizar validaciones completas mientras el código cubierto no cambie.
  Repetir solo ante riesgo concreto o requisito. Conservar referencias para
  comparar rendimiento.
- Verificar rutas afectadas y enlaces. Todo documento nuevo o modificado debe
  tener versión EN/ES con paridad semántica, que se verificará al entregar.

## Principios de diseño: coherencia y simplicidad de la simulación

Retorno es un videojuego de ciencia ficción, no un simulador científico. La simulación está al servicio de la experiencia de juego, la inmersión, la exploración y la capacidad del jugador para tomar decisiones significativas.

Un juego de rol tradicional puede ofrecer un universo tremendamente coherente mediante reglas muy sencillas. No necesita calcular exhaustivamente todos los procesos físicos que ocurren en él. Lo que necesita es que sus reglas sean suficientemente consistentes, que las decisiones tengan consecuencias inteligibles y que el mundo no se comporte de una manera arbitraria o contradictoria.

La coherencia del universo simulado no debe confundirse con la exhaustividad ni con la exactitud matemática de su simulación.

**Criterios de diseño e implementación**

- Simular con detalle aquello cuyo detalle enriquece el juego, y abstraer aquello cuyo detalle no aporta nada al jugador.
- Preferir el modelo más sencillo que preserve las consecuencias jugables relevantes y la coherencia del universo.
- Admitir aproximaciones, discretizaciones, modelos probabilísticos, heurísticas y resoluciones simplificadas cuando sean suficientes para representar adecuadamente un fenómeno.
- Ajustar la precisión numérica y temporal a las necesidades efectivas de las mecánicas.
- Valorar el coste de desarrollo, mantenimiento, validación y ejecución de cada solución en relación con su aportación al videojuego.
- Ante un problema técnico complejo, considerar primero si puede resolverse mediante una simplificación legítima de las reglas antes de ampliar la arquitectura de la simulación.

### Suficiencia numérica y robustez jugable

Exigir solo la precisión numérica necesaria para preservar la coherencia de las mecánicas y las consecuencias relevantes para el jugador. Que exista mayor precisión disponible no la convierte en una garantía exigible. Distinguir entre precisión de almacenamiento, cálculo, presentación y validación: conservar internamente la precisión disponible de la coma flotante no obliga a que cálculos independientes coincidan hasta el último decimal.

Las discrepancias despreciables, acotadas y sin consecuencias jugables relevantes pueden tolerarse, reconciliarse o asimilarse mediante reglas consistentes. Por ejemplo, una batería al 78 % frente a otra al 78,01 % puede presentar una diferencia despreciable si no causa consecuencias posteriores relevantes; es un ejemplo ilustrativo, no una tolerancia universal ni un contrato de baterías. Justificar cada tolerancia, aproximación y resolución por sus unidades, escala y consecuencias jugables. Una diferencia relativa pequeña puede importar en décadas de tiempo transcurrido y ser irrelevante en una magnitud normalizada de carga o integridad. No imponer una tolerancia única a todas las magnitudes.

Comprobar errores acumulativos, creación o desaparición material de recursos, exploits, transiciones operativas y umbrales, supervivencia y disponibilidad de sistemas, diferencias entre escalas temporales, dependencias causales y sensibilidad a la frecuencia o partición de los ticks. Evitar redondeos indiscriminados que eliminen consumos pequeños, generen sesgos o hagan depender el resultado de la frecuencia de actualización.

Preservar la coherencia causal sin exigir exactitud matemática exhaustiva. Reservar los bloqueos técnicos para incoherencias que no puedan resolverse de forma segura, no para discrepancias numéricas despreciables. Ante discrepancias recuperables, considerar primero tolerancias justificadas, reconciliaciones, reevaluaciones o reglas inequívocas de resolución de umbrales; no utilizarlas para ocultar incoherencias materiales. Priorizar robustez, sencillez, mantenibilidad, rendimiento y continuidad de la experiencia de juego frente a exactitud matemática sin relevancia jugable. Justificar y solicitar aprobación para toda solución que modifique un contrato de simulación aprobado.

**Evaluación de la complejidad**

Antes de proponer una modificación arquitectónica importante, responder a las siguientes preguntas:

1. ¿Qué problema experimentaría realmente el jugador si no realizásemos este cambio?
2. ¿Podemos resolverlo mediante una regla o abstracción más sencilla?
3. ¿La mejora jugable justifica el coste técnico de la solución?

Puede utilizarse como referencia el modo en que un buen director de una partida de rol resolvería un fenómeno: qué información necesita conservar, qué consecuencias debe representar y qué detalles puede ignorar sin perjudicar la coherencia del mundo.

**Límites de las simplificaciones**

Las simplificaciones no deben introducir contradicciones relevantes, comportamientos arbitrarios, posibilidades de explotación, pérdidas injustificadas de recursos ni inconsistencias significativas entre distintas modalidades de avance temporal.

Deben preservarse la persistencia, la coherencia del universo, los límites del conocimiento del jugador y las consecuencias relevantes de sus decisiones.

Cuando una simplificación modifique un contrato de simulación previamente aprobado, deberá justificarse, documentarse y someterse a la aprobación del responsable del diseño.

La complejidad de una implementación no constituye por sí misma una virtud. El criterio de éxito es la calidad del videojuego resultante.

Retorno debe aspirar a ser un videojuego profundo, no necesariamente un videojuego complicado de programar.

## Juego y presentación

- Preservar continuidad física y causal, recursos finitos y recibos de
  combustible, orden determinista, rollback atómico y guardado/carga de la
  **versión actual**. Migrar partidas antiguas requiere alcance expreso.
- Actualizar el documento técnico propietario ante cambios observables;
  revisar también manuales, ayuda, pruebas e idiomas. Distinguir implementación,
  diseño aprobado y propuesta técnica. Índice: [system-contracts.es.md](system-contracts.es.md).
- Todo texto visible al jugador y manual diegético requiere EN/ES mediante la
  localización existente. Mantener identificadores; los comentarios no
  requieren traducción artificial. Seguir la
  [guía de manuales](../manuals_style_guide.md).
- Aplicar [`C-DATA-004`](../canon/universo.md) y la
  [guía de coherencia](../canon/guia_coherencia.md): separar verdad física,
  conocimiento de la nave y scheduler. Nodos ocultos, lore y ledgers de
  recuperación no son conocimiento del jugador. Revisar CLI, Textual, eventos,
  sonidos, autocompletado y errores; probar no divulgación y retención de
  información adquirida. Cuando corresponda, mantener constantes las
  observaciones del jugador, variar los datos internos ocultos y comprobar
  que la salida pública no cambia.
- Reservar diagnósticos omniscientes a comandos `debug_enabled`. `status` y
  `diag` siguen siendo públicos incluso en debug. Consultar no debe mutar,
  consumir RNG, generar lugares ni importar intel. La interfaz normal usa
  términos diegéticos sobre el estado de la nave; progreso interno y detalles
  de implementación quedan en debug. Controles y guardado/carga no necesitan
  ficción forzada.
