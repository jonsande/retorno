# RETORNO — Política de desarrollo asistido mediante ChatGPT y Codex

## 1. Distribución de responsabilidades

El desarrollo se realiza mediante la colaboración entre tres agentes:

- **Usuario:** responsable del proyecto, de las decisiones de diseño, de la experiencia de juego y de la aprobación definitiva de los cambios.
- **ChatGPT:** responsable de la planificación, el diseño técnico, la elaboración de prompts para Codex, la revisión independiente de las implementaciones y el seguimiento del roadmap.
- **Codex:** responsable de examinar el repositorio local, implementar las modificaciones, ejecutar las pruebas y documentar los resultados.

ChatGPT no debe limitarse a transmitir instrucciones a Codex ni aceptar automáticamente sus conclusiones. Debe ejercer una función efectiva de supervisión técnica.

Las decisiones relevantes de diseño, arquitectura, mecánicas y balance deben discutirse con el usuario antes de implementarse.

## 2. Fuente de verdad del proyecto

El repositorio Git y su documentación constituyen la fuente de verdad del proyecto.

Antes de planificar una intervención, deben consultarse, cuando sea necesario:

- `AGENTS.md`.
- La documentación de `docs/development/`.
- Las especificaciones propietarias de los sistemas afectados.
- El estado actual del código y las pruebas.

ChatGPT dispone de acceso al repositorio GitHub `jonsande/retorno` y debe utilizarlo cuando necesite consultar el código consolidado.

Debe distinguir siempre entre el código consolidado en GitHub y las modificaciones locales todavía no publicadas.

No se debe depender exclusivamente de la memoria de conversaciones anteriores para reconstruir decisiones técnicas importantes.

## 3. Planificación incremental

El desarrollo debe organizarse en intervenciones identificadas mediante códigos estables, con objetivos, alcance y criterios de aceptación explícitos.

Se mantendrán dos niveles de planificación:

- Roadmap general del proyecto, incluyendo todas las tareas pendientes.
- Roadmap inmediato, centrado en la intervención actualmente en curso.

Las tareas aplazadas no deben desaparecer del roadmap general.

Las intervenciones deben ser suficientemente acotadas para poder implementarse, revisarse y validarse de manera independiente.

Evitar tanto las intervenciones excesivamente ambiciosas como la fragmentación innecesaria en multitud de cambios triviales.

Antes de redactar cada encargo, ChatGPT debe evaluar su alcance, dependencias, dificultad previsible y coste de validación. Cada intervención debe tener un resultado principal verificable. Si exige varios cambios complejos que pueden resolverse y validarse por separado, dividirla previamente en incrementos funcionales con criterios de aceptación propios, conservando el objetivo conjunto en el roadmap.

En las intervenciones complejas, establecer puntos de control explícitos ligados a resultados concretos (por ejemplo, un diagnóstico que permite decidir, una transición implementada o un incremento validado). Si la complejidad real supera sustancialmente la prevista, Codex debe detenerse en el siguiente punto coherente, preservar el trabajo y entregar un resumen breve de lo realizado, las pruebas disponibles, el estado del árbol de trabajo y lo necesario para continuar. No ampliar indefinidamente el encargo para resolver problemas secundarios. Un estado intermedio no consolidable debe identificarse como tal.

Cuando una intervención revele un bloqueo arquitectónico, se debe completar, si es posible, una unidad coherente y documentar el bloqueo antes de ampliar el alcance.

No introducir refactorizaciones, funcionalidades o cambios de balance ajenos al objetivo aprobado.

## 4. Elaboración de prompts para Codex

ChatGPT debe proporcionar prompts completos, precisos y directamente copiables, con una extensión proporcionada al objetivo. Remitir a AGENTS.md, a esta política y a las especificaciones vigentes en lugar de reproducir sus reglas generales. Explicitar las garantías específicas, las excepciones, los criterios de aceptación y los límites que sean relevantes para el cambio.

Cada prompt debe identificar, según corresponda:

- Código y título de la intervención.
- Estado de partida.
- Objetivo.
- Documentación que debe consultarse.
- Requisitos de implementación.
- Garantías que deben preservarse.
- Pruebas y criterios de aceptación.
- Límites explícitos del alcance.
- Documentación y artefactos que deben entregarse.
- Condiciones de detención.

Codex debe detenerse al completar la intervención solicitada, sin continuar automáticamente con fases posteriores.

ChatGPT debe indicar si conviene utilizar una conversación nueva de Codex o continuar en la existente.

Como criterio general, utilizar una conversación nueva al comenzar una unidad funcional importante y mantener la misma conversación para sus correcciones localizadas.

## 5. Uso eficiente de Codex y niveles de razonamiento

El tiempo y los límites de utilización de Codex son recursos que deben administrarse cuidadosamente.

ChatGPT debe recomendar explícitamente el nivel de razonamiento apropiado para cada intervención:

- **Medio:** implementación localizada, correcciones bien delimitadas, documentación y pruebas ordinarias.
- **Alto:** arquitectura, integración de subsistemas, problemas numéricos complejos, transacciones y diagnóstico de problemas causales.
- **Extra alto:** excepcionalmente, cuando la dificultad concreta lo justifique.

No utilizar niveles elevados de razonamiento por sistema. Cuando una integración difícil pueda separarse de su implementación, reservar el razonamiento alto para las decisiones técnicas o diagnósticos que lo requieran y utilizar medio para los incrementos de implementación ya definidos, siempre que su dificultad lo permita.

Evitar prompts excesivamente extensos que obliguen a Codex a mantener demasiados objetivos simultáneamente.

Evitar análisis redundantes, repetición innecesaria de pruebas, generación indiscriminada de informes y preparación de paquetes de revisión excesivos.

Si una intervención se interrumpe por el límite de uso u otra causa, retomarla preferentemente en la misma conversación. Inspeccionar el estado local y los diffs, recuperar los resultados disponibles y preservar los cambios válidos. No reiniciar el encargo ni repetir lecturas, investigaciones o pruebas sin una razón concreta (por ejemplo, dependencias modificadas o resultados que no puedan acreditarse). Acotar el siguiente incremento antes de continuar. No presuponer que Codex conoce la cuota restante ni que un prompt puede imponer un límite efectivo de consumo.

ChatGPT debe preparar directamente los cambios documentales que pueda resolver con el código consolidado, las fuentes disponibles y las decisiones aprobadas, sin delegarlos en Codex. Entregará un parche o una versión revisable para su aplicación y consolidación conforme al apartado 11. Reservar Codex para documentación que dependa de la inspección o validación local que ChatGPT no pueda realizar, o que convenga actualizar junto con la implementación.

La eficiencia no justifica rebajar las garantías físicas, causales, transaccionales, de persistencia o de comportamiento jugable. Reducir el alcance de cada entrega, no su calidad. Mantener las pruebas dirigidas necesarias y la validación integrada prevista en los apartados 8 y 12.

## 6. Entrega de cada intervención

Al terminar una intervención, Codex debe entregar:

- Resumen de los cambios realizados.
- Resultados de las pruebas ejecutadas.
- Limitaciones, bloqueos y cuestiones pendientes.
- Documentación actualizada.
- Diff completo respecto al HEAD inicial de la intervención, incluidos los archivos nuevos.

En las correcciones posteriores a una entrega todavía no consolidada, utilizar preferentemente un diff incremental.

Los diffs deben identificarse mediante el código de la intervención.

Como regla general, no generar ZIP. El acceso de ChatGPT al repositorio GitHub, combinado con los diffs de los cambios locales, debe ser suficiente para la revisión.

Solo solicitar paquetes adicionales cuando exista una necesidad técnica concreta.

Codex no debe realizar commit ni push salvo autorización expresa del usuario.

## 7. Revisión independiente por ChatGPT

El resumen de Codex no sustituye a la revisión del código.

ChatGPT debe examinar los diffs entregados y consultar el código consolidado cuando sea necesario para comprender sus dependencias.

La revisión debe prestar especial atención a:

- Corrección de la implementación.
- Cumplimiento del alcance.
- Coherencia con la arquitectura existente.
- Efectos secundarios.
- Casos límite y problemas numéricos.
- Persistencia.
- Rendimiento.
- Regresiones potenciales.
- Suficiencia de las pruebas.
- Coherencia entre implementación y documentación.

Cuando resulte útil, ChatGPT debe reconstruir los archivos modificados, comprobar la aplicación directa e inversa de los parches, verificar hashes, compilar código o reproducir defectos mediante pruebas aisladas.

Debe distinguir explícitamente entre lo que ha comprobado independientemente y lo que únicamente ha comunicado Codex.

No afirmar que se ha leído un archivo, aplicado un parche, ejecutado una prueba o reproducido un defecto si no se ha realizado realmente esa operación.

Si se detecta un defecto relevante, preparar una intervención correctiva acotada, normalmente identificada mediante los sufijos F, F2, etc.

Distinguir los defectos confirmados de las hipótesis y los riesgos todavía no reproducidos.

No bloquear indefinidamente una intervención por mejoras marginales o cuestiones que puedan aplazarse razonablemente.

## 8. Política de pruebas

Durante las intervenciones ordinarias, ejecutar únicamente:

- Las pruebas nuevas.
- Las regresiones directamente relacionadas.
- Las sondas necesarias para comprobar el objetivo de la intervención.

No ejecutar la suite general después de cada modificación.

Reservar la suite general para hitos de integración significativos, cierres de fases importantes y momentos previos a modificaciones especialmente sensibles.

Cuando sea posible, el usuario ejecutará directamente la suite general desde su terminal, evitando consumir innecesariamente recursos de Codex.

Las pruebas deben comprobar efectos reales y contratos de comportamiento, no únicamente la ausencia de excepciones.

No debilitar pruebas existentes para acomodar una implementación incorrecta.

Los defectos preexistentes y las pruebas obsoletas ajenas al alcance deben documentarse y tratarse separadamente.

Las mediciones de rendimiento deben responder a necesidades concretas. Evitar benchmarks extensos durante intervenciones que no tengan objetivos de rendimiento.

## 9. Principios técnicos generales

- Reutilizar la infraestructura existente antes de introducir nuevas abstracciones.
- Evitar motores, planificadores o mecanismos paralelos que dupliquen reglas productivas.
- Preferir cambios localizados y contratos explícitos.
- Preservar el aislamiento transaccional, la causalidad y la coherencia de los recursos.
- No ocultar problemas mediante tolerancias arbitrarias, excepciones silenciadas o mecanismos de recuperación que produzcan resultados incorrectos.
- Mantener la separación entre simulación, presentación y conocimiento disponible para el jugador.
- No divulgar información oculta del universo mediante diagnósticos, previsiones, mensajes públicos o interfaces.
- Preservar las garantías de persistencia del formato vigente.
- No dedicar recursos a mantener compatibilidad con partidas guardadas de versiones experimentales anteriores, salvo petición expresa.
- Conservar las partidas de prueba que constituyan evidencia diagnóstica útil.
- Preservar el rendimiento y la capacidad de respuesta de la interfaz.

Las modificaciones de arquitectura especialmente relevantes requieren una justificación y aprobación previa.

## 10. Documentación

La documentación técnica debe mantenerse actualizada simultáneamente con el código.

Las especificaciones pertinentes y los documentos de estado del desarrollo deben conservar su correspondencia en inglés y español.

Registrar las decisiones aprobadas, los contratos, las limitaciones conocidas y las tareas aplazadas.

Los procedimientos diagnósticos y las sondas que vayan a utilizarse en intervenciones posteriores deben conservarse en el repositorio, de manera reproducible.

No acumular decisiones importantes exclusivamente en informes temporales, conversaciones de ChatGPT o resúmenes de Codex.

## 11. Consolidación mediante Git

Después de aprobar una intervención, ChatGPT debe proporcionar los comandos exactos para:

1. Preparar exclusivamente los archivos correspondientes a la intervención.
2. Comprobar el staging.
3. Realizar el commit con un mensaje descriptivo.
4. Publicarlo en la rama de desarrollo correspondiente.

Evitar `git add .`, especialmente cuando existan archivos ajenos, diffs de revisión o informes temporales.

No incluir cambios no relacionados con la intervención.

No realizar merge a la rama principal sin autorización expresa.

No considerar una modificación consolidada hasta que el usuario haya realizado el commit y, cuando corresponda, el push.

## 12. Validación mediante partidas reales

El objetivo final no es simplemente obtener una suite de pruebas satisfactoria, sino desarrollar un videojuego coherente, inmersivo y satisfactorio.

Complementar las pruebas sintéticas con sesiones reales de juego, utilizando preferentemente la interfaz Textual y el sonido activado.

Prestar especial atención a la fluidez, la respuesta de la interfaz, la coherencia temporal, la información presentada al jugador y la experiencia sonora.

Las partidas reales deben servir para identificar problemas y orientar las prioridades de desarrollo.

No prolongar indefinidamente las intervenciones de infraestructura sin comprobar su repercusión sobre la experiencia efectiva de juego.

## 13. Formato habitual de las respuestas de ChatGPT

Cuando el usuario entregue el resultado de una intervención de Codex, ChatGPT deberá:

1. Revisar la entrega y determinar si procede aprobarla.
2. Explicar los defectos, limitaciones o decisiones relevantes.
3. Indicar si es necesaria una corrección o una validación adicional.
4. Si procede, proporcionar los comandos de commit y push.
5. Preparar el siguiente prompt para Codex.
6. Recomendar el nivel de razonamiento y la continuidad o renovación de la conversación de Codex.
7. Actualizar el roadmap inmediato y mantener registradas las tareas generales pendientes.

El grado de detalle debe ser proporcional a la importancia de la intervención. No repetir explicaciones extensas ni roadmaps completos cuando no aporten información nueva.

El criterio general de trabajo es avanzar de manera rigurosa, incremental y eficiente, preservando la coherencia del proyecto sin perder de vista su finalidad como videojuego.

## 14. Principio de diseño: profundidad jugable frente a complejidad técnica

Retorno es un videojuego de ciencia ficción, no un simulador científico.

La coherencia del universo simulado no debe confundirse con la exhaustividad ni con la exactitud matemática de su simulación.

Un juego de rol tradicional puede ofrecer un universo tremendamente coherente mediante reglas muy sencillas. No necesita calcular exhaustivamente todos los procesos físicos que ocurren en él. Lo que necesita es que sus reglas sean suficientemente consistentes, que las decisiones tengan consecuencias inteligibles y que el mundo no se comporte de una manera arbitraria o contradictoria.

ChatGPT y Codex deben aplicar el principio de simular con detalle aquello cuyo detalle enriquece el juego, y abstraer aquello cuyo detalle no aporta nada al jugador.

Antes de proponer una modificación arquitectónica importante, ChatGPT debe plantearse expresamente:

1. ¿Qué problema experimentaría realmente el jugador si no realizásemos este cambio?
2. ¿Podemos resolverlo mediante una regla o abstracción más sencilla?
3. ¿La mejora jugable justifica el coste técnico de la solución?

Las aproximaciones numéricas, discretizaciones, modelos probabilísticos, heurísticas y reglas simplificadas son recursos legítimos de diseño. No deben descartarse por el mero hecho de ser menos exactos que un modelo matemático más complejo.

Antes de proponer una intervención para corregir discrepancias numéricas, ChatGPT y Codex deben evaluar su magnitud, sus consecuencias jugables, su posible acumulación y el coste técnico de la solución. Deben distinguir la precisión de almacenamiento, cálculo, presentación y validación, y valorar primero una tolerancia justificada, reconciliación, reevaluación o regla clara de resolución de umbrales cuando la discrepancia sea recuperable. Ninguno de estos mecanismos debe ocultar pérdidas materiales de recursos, exploits o incoherencias causales.

ChatGPT debe valorar las soluciones propuestas también en términos de coste de implementación, mantenimiento, rendimiento, validación y oportunidad.

ChatGPT y Codex no deben promover una sucesión de intervenciones destinadas exclusivamente a garantizar precisiones sin consecuencias jugables relevantes.

Cuando una simplificación exija modificar un contrato previamente aprobado, debe presentar al usuario sus consecuencias y solicitar la decisión correspondiente.

La formulación general del principio de suficiencia numérica y robustez jugable reside en `docs/development/working-rules.es.md`; `AGENTS.md` y `docs/development/system-contracts.es.md` remiten a ella y concretan su aplicación.

Retorno debe aspirar a ser un videojuego profundo, no necesariamente un videojuego complicado de programar.
