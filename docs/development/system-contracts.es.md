# Contratos de sistemas: índice e invariantes transversales

Versión inglesa: [system-contracts.md](system-contracts.md). Este índice remite
a las especificaciones propietarias, sin sustituirlas. **Implementado** es el
comportamiento actual; **aprobado** vincula el diseño aunque falte código;
**propuesta** necesita una decisión técnica.

## Interpretación de los contratos de simulación

La coherencia física y causal exigida por estos contratos no implica una precisión matemática ilimitada ni una simulación exhaustiva de todos los fenómenos.

Los contratos pueden establecer aproximaciones, abstracciones, discretizaciones y modelos probabilísticos explícitos cuando sean suficientes para preservar la coherencia del universo y las consecuencias jugables relevantes.

Las garantías deben evaluarse conforme a la resolución y las reglas de simulación aprobadas, no conforme a una exigencia de exactitud matemática absoluta.

Interpretar las garantías numéricas con la precisión que cada mecánica necesita para producir resultados coherentes y relevantes; la precisión de almacenamiento por sí sola no determina la de validación. Las discrepancias despreciables pueden resolverse de forma consistente cuando no puedan acumularse hasta producir cambios materiales de recursos, exploits, decisiones incorrectas en umbrales o diferencias causales. Documentar las tolerancias concretas y las reglas de resolución en la especificación propietaria de cada subsistema, con sus unidades, escala y justificación jugable; este índice no establece una tolerancia universal.

Este principio no autoriza a debilitar unilateralmente los contratos existentes. Las modificaciones de sus garantías requieren una justificación y una decisión de diseño aprobada.

Véase la formulación completa del principio de suficiencia numérica en [working-rules.es.md](working-rules.es.md).

## Contratos e invariantes

- **D2B2-A/B implementados:** las
  operaciones interiores ordinarias durante la inercia siguen el estado
  operativo y las condiciones locales, no la velocidad galáctica. Al recuperar
  capacidad efectiva de frenado se replantea automáticamente el viaje original
  ya pagado, sin nueva autorización ni cobro. El antiguo contrato manual es histórico. Propietarios:
  [física de navegación](../systems/nav-physics.es.md),
  [motores y antimateria](../systems/engines-antimatter.es.md),
  [riesgo de trabajos de emergencia](../systems/emergency-job-risk.es.md) y
  [recarga de drones](../systems/drone-charging.es.md).

- **Exigido; implementado en las vías documentadas:** movimiento físico,
  relojes galáctico y propio, electricidad, radiación, desgaste, límites de
  trabajos y propulsión avanzan causalmente donde existe soporte. Un tick físico atómico
  fallido conserva el estado consolidado. La finalización de trabajos
  ordinarios se resuelve ahora en fronteras causales G mediante B2E; un cruce
  de salud estricto inferior a la resolución G aún puede bloquear expresamente.
  Propietarios: [física de navegación](../systems/nav-physics.es.md),
  [fronteras](../systems/nav-boundaries.es.md),
  [tiempo eléctrico](../systems/electrical-proper-time.es.md),
  [desgaste](../systems/wear-proper-time.es.md),
  [radiación](../systems/nav-radiation.es.md).
- **Implementado:** la recarga de drones consume potencia variable y energía
  contabilizada en segundos propios, con reserva condicionada por SoC.
  Propietario: [recarga de drones](../systems/drone-charging.es.md).
- **Implementado en TEMP-01B1A:** las oportunidades de reparación pasiva de
  drones acoplados físicamente en bahía usan progreso persistente en tiempo
  propio de la nave y la calibración existente de chatarra, degradación y
  fallo. B2D3A coordina los cambios de condiciones en la vía ordinaria interna;
  la vía ordinaria productiva usa esa coordinación tras B2E; la física
  conserva su límite documentado de mantenimiento. Propietario:
  [reparación pasiva de drones](../systems/drone-passive-repair.es.md).
- **Implementado en TEMP-01B1B:** los trabajos de emergencia acumulan riesgo
  persistente durante la ejecución efectiva; el tránsito físico corta ante
  un fallo previsto. Los resultados ordinarios se resuelven en fronteras
  causales B2E.
  Propietario: [riesgo de trabajos de emergencia](../systems/emergency-job-risk.es.md).
- **Invariante temporal aprobado; implementación parcial:** los procesos
  físicos internos de la nave usan tiempo propio. Los procesos externos usan
  la base temporal físicamente correspondiente. El tiempo biológico deriva
  del propio, modulado por el estado fisiológico. Los relojes de la nave, la
  recarga eléctrica y las rutas de desgaste físico documentadas ya usan tiempo
  propio; la integración del reloj biológico deriva de él. **TEMP-01** auditará
  y corregirá progresivamente los demás subsistemas, sin dar por conforme su
  comportamiento temporal actual. Propietarios:
  [tiempo eléctrico](../systems/electrical-proper-time.es.md),
  [desgaste](../systems/wear-proper-time.es.md), la [política aprobada de
  dominios temporales](../systems/temporal-domain-policy.es.md), el [diseño
  causal ordinario](../systems/ordinary-causal-advance.es.md) y
  [estado actual](current-status.es.md).
- **Implementado/exigido:** cada viaje nuevo paga su tarifa ordinaria una vez;
  interrupción y recuperación tras movimiento físico conservan ese pago sin
  nuevo cargo ni devolución. D2B2-D3 devuelve una sola vez una salida nominal
  no iniciada si se pierde la propulsión antes de acelerar.
  Llegar requiere detención física real en destino.
  Propietarios: [motores y antimateria](../systems/engines-antimatter.es.md) y
  [física de navegación](../systems/nav-physics.es.md).
- **Implementado/exigido:** operaciones sobre navegación, trabajos y mundo
  conservan orden transaccional y guardado/carga fiel de la versión actual.
  Migrar partidas antiguas es alcance separado. Propietarios:
  [física de navegación](../systems/nav-physics.es.md) y
  [recuperación estructural](../systems/structural-recovery.es.md).
- **Límite de conocimiento aprobado:** distinguir existencia física,
  conocimiento adquirido y rutas operativas; fundamentar la salida pública en
  evidencias. Propietarios:
  [navegación e intel](../systems/discovery-navigation-intel.es.md),
  [capacidades de información](../systems/information-capabilities.es.md),
  [contrato de diseño](../design/navigation-recovery-contract.es.md) y
  [`C-DATA-004`](../canon/universo.md).

El [estado actual](current-status.es.md) enumera fases e incidencias abiertas.
Una propuesta allí no altera los contratos implementados. Umbrales, ecuaciones,
economía y esquemas de persistencia detallados pertenecen a los documentos
propietarios; no copiarlos íntegros a prompts ni a este índice.
