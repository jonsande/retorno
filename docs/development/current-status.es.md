# Estado actual del desarrollo y trabajo pendiente

Versión inglesa: [current-status.md](current-status.md). Estado DOC-DEV-01. El
histórico [`TODO.md`](../../TODO.md) permanece intacto y no es por sí solo una
especificación vigente. Los documentos técnicos propietarios están en
[system-contracts.es.md](system-contracts.es.md).

## Implementado y observado

- **Implementado y aprobado:** NAV-BRAKE R2 y R2-F. Como antecedente, la suite
  general de R2-V superó 642 pruebas y 169 subpruebas. Tras R2-F, el usuario
  ejecutó personalmente desde Ubuntu una única suite general definitiva con
  resultado exacto `646 passed, 169 subtests passed in 358.01s (0:05:58)`.
  R2-F también superó cuatro pruebas dirigidas nuevas y 65 regresiones
  relacionadas durante su intervención. Véanse el
  [informe R2](../testing/nav-playtest-r2-review.es.md) y la
  [física de navegación](../systems/nav-physics.es.md).
- **Observación del playtest real comunicada por el desarrollador:** los viajes
  posteriores a HARBOR_12 y P-4.2.2.0 terminaron sin errores técnicos. Esto
  no cierra todos los problemas de tránsito.
- **Medido en copias privadas tras R2-F:** la hibernación de PT001-04 y
  PT001-05 tardó 12,00 s y 13,81 s de procesamiento, con llegada y combustible
  inalterado. R2-E había medido 3,44 s y 7,12 s. R2-F restringió los bloques
  largos al crucero nominal estable; no se intentó otra optimización. Véase el
  [registro de mediciones R2-F](../testing/evidence/MEDICIONES-R2-F.json).
- **Implementado en PT001-07B y corregido en 07B-F:** recarga de drones con
  carga variable, reserva por encima del 25 % y cortes causales tras la
  regulación efectiva. La propuesta 07A, antes conservada
  solo en una conversación, está registrada en la
  [especificación de recarga](../systems/drone-charging.es.md). Véase la
  [validación dirigida](../testing/pt001-07b-review.es.md).
- **PT001-07 aprobado tras la validación general definitiva comunicada por el desarrollador:**
  `677 passed, 169 subtests passed in 362.72s`. Es el resultado completado
  de PT001-07, no una ejecución de la suite en PT001-08.
- **PT001-01/09-B validado definitivamente según lo comunicado por el desarrollador:**
  `727 passed, 169 subtests passed in 461.08s`. TEMP-01A no volvió a ejecutar
  esa suite. El [diagnóstico del planificador](../testing/pt001-01-09-diagnosis.es.md)
  conserva mediciones dirigidas y la limitación del terminal real.
- **Implementado y revisado en PT001-08, 08-F y 08-F2:** la hibernación normal oculta el progreso de
  simulación, relojes y paneles intermedios hasta el despertar; debug conserva
  el progreso real mediante el mecanismo existente. Los bloqueos técnicos
  restauran la interfaz, pausan el tiempo automático y muestran el avance real
  sin narración de despertar. El evento final registrado también presenta una
  detención técnica al consultarlo después. Véase el
  [registro de presentación](../testing/pt001-08-review.es.md).
- **Implementado en PT001-10:** CLI y Textual explican impedimentos concretos
  de partida mediante el mismo diagnóstico público y puro; las filas de rutas
  también lo utilizan. Los destinos ocultos siguen siendo indistinguibles de
  los inexistentes. Véase la
  [validación dirigida](../testing/pt001-10-review.es.md).

## Incidencias abiertas y direcciones de diseño

**D2B2-A implementado:** la vía inercial ejecuta ahora trabajos interiores
ordinarios mediante el scheduler causal productivo y comparte con el selector
físico los cortes de batería, dosis, integridad y retorno de drones. Una copia
privada de la partida real PT002-03 reprodujo el bloqueo original de
`drone deploy! D1` en cola; tras el cambio, D1 se desplegó, se desplazó a
`PWR-A1`, reparó `power_core` y volvió a la bahía. Los comandos públicos
`power on` reactivaron `power_core` y `energy_distribution`, con lo que volvió
a existir capacidad de frenado. La nave continuó por inercia con la misma beta
y el mismo combustible; no se afirma recuperación del frenado. Pasaron cuatro
pruebas nuevas y 127 regresiones directamente relacionadas en ejecuciones
dirigidas; no se ejecutó la suite general. Véase
[física de navegación](../systems/nav-physics.es.md). Ese fue el punto de partida D2B2-A.

**D2B2-B implementado localmente, pendiente de revisión:** al restaurarse la
capacidad efectiva de frenado se replantea y reanuda automáticamente el mismo
viaje pagado mediante el GameLoop compartido de CLI y Textual. Se retiró del
motor productivo la preparación manual, evidencia de reparación y secuencia
de cargos repetidos; los campos históricos de estado siguen presentes por el
formato de la partida actual. Una copia privada PT002-03 utilizó comandos
públicos de despliegue, movimiento, reparación, retorno y alimentación: el
frenado se reanudó mientras seguía activo el retorno, sin reparar motores ni
cobrar combustible. El retorno terminó durante el frenado. La nave se detuvo
después de ECHO_7 en el waypoint físico `NAV_PT_0001`, sin llegada ficticia y
con la misma antimateria. Pruebas dirigidas cubren restauración, pérdidas
sucesivas, selección de trayectoria, persistencia, trabajos interiores,
detenciones físicas, cortes de drones y rollback. B1 corrigió la coordinación
causal y eléctrica, el umbral del 15 % y la resolución del horizonte local; B2
verificó persistencia y rollback y corrigió el aviso de sobrepaso durante el
frenado recuperado. Las pruebas dirigidas de cada incremento pasaron; queda
la validación conjunta sobre el árbol final. No se ejecutó la suite general.
La salida desde el waypoint se resolvió en D2B2-C; las pérdidas propulsivas
restantes corresponden a D2B2-D.

**D2B2-D1 implementado localmente:** una pérdida efectiva eléctrica u
operativa durante la aceleración nominal con beta positiva entra en inercia
desde el segmento real de aceleración, despierta de la hibernación y puede
reanudar el mismo viaje pagado mediante el frenado automático D2B2-B. El
frenado preventivo del 35 % sigue disponible si solo se pierde la capacidad
de acelerar. El caso en reposo con beta cero se aborda en D2B2-D3; la pérdida
restante con beta positiva en navegación nominal o preventiva se aborda en
D2B2-D2. Véase [física de navegación](../systems/nav-physics.es.md).

**D2B2-D2 implementado localmente:** una pérdida propulsiva transitoria durante
el crucero nominal conserva el plan pagado si sigue siendo viable. La falta de
frenado en el límite nominal o en la transición preventiva del 35 %, y su
pérdida durante el frenado preventivo activo, llevan a inercia desde el
movimiento real con aviso de emergencia. D2B2-B recupera automáticamente el
frenado sin otro cobro. Las regresiones dirigidas mediante GameLoop también
cubren la pérdida eléctrica tras un intervalo positivo de aceleración, el
despertar de emergencia, la persistencia y la conservación del combustible.
La pérdida con beta cero se aborda en D2B2-D3; NAV-BRAKE-01C sigue
pendiente. Véase [física de navegación](../systems/nav-physics.es.md).

**D2B2-D3 implementado localmente:** una salida nominal pagada que se cancela
antes de acelerar físicamente devuelve una sola vez el combustible anticipado
exacto y retorna la nave al tiempo ordinario en su origen real. Las pérdidas
operativas y eléctricas, el despertar de hibernación, la reparación, un nuevo
viaje público y el guardado/carga tienen cobertura dirigida mediante GameLoop.
Las interrupciones con beta positiva conservan el viaje pagado y no generan
devolución. Véase [física de navegación](../systems/nav-physics.es.md).

PT002-03: una copia privada de la partida real posterior al despertar reprodujo
un deslastre de `power_core` en tiempo cero con SoC del 10 % durante el frenado
nominal. La antigua transacción física rechazaba la propulsión y revertía el
deslastre y su evento, lo que provocaba el bloqueo automático. La transición
localizada de frenado confirma ahora esa pérdida eléctrica, invalida el plan
nominal, continúa por inercia y despierta de la hibernación como emergencia sin
pausar el tiempo automático. Avisos diferenciados señalan la pérdida, la
imposibilidad de detenerse aunque se recupere inmediatamente el frenado
anterior y el cruce efectivo del destino. Se oculta la ETA nominal invalidada.
La entrega de PT002-03 recoge una regresión dirigida y la continuación de la
copia real; no se ejecutó la suite general. Quedan pendientes la restauración
eléctrica y recuperación pública, los historiales de pérdida en otras
maniobras y los límites causales o de supervivencia posteriores. Véase
[física de navegación](../systems/nav-physics.es.md).

PT002-01: el primer arranque real de PROLOGUE en PLAYTEST-002 se detuvo con
G/P/B=0. El diagnóstico y la corrección constan en el [avance causal
ordinario](../systems/ordinary-causal-advance.es.md). El primer tick productivo
y la continuación automática en Textual superan ahora la validación dirigida.
PLAYTEST-002 sigue en curso; no se ha repetido la suite general.
PT002-01V detectó y corrigió un corte de salud obsoleto para sistemas OFFLINE
en B2V-A1 y en la previsión física. Superaron la validación cuatro casos
dirigidos nuevos y 30 regresiones directamente afectadas. Sigue pendiente el
resto del playtest real.

PT002-02: una partida real del segundo viaje en hibernación se bloqueó en un
corte eléctrico físico. El extremo representado incluía 27 ns propios tras el
deslastre; la validación con potencia fija discrepaba de la integración real
de ambos regímenes en 1,125e-12 kWh. Una comprobación local admite solo este
caso temporizado y acotado y conserva el bloqueo de errores materiales.
Superadas cinco pruebas dirigidas nuevas y 65 regresiones relacionadas. Sobre
una copia aislada continuaron el tiempo automático, una hibernación corta y
la hibernación hasta HARBOR_12. La partida original y el perfil real no se
tocaron; no se ejecutó la suite general. El playtest continúa.

Validación dirigida TEMP-01B2E: superadas 11 pruebas productivas nuevas, 145
regresiones B2D/físicas/de hibernación y 60 regresiones históricas/automáticas/
de drones en tandas separadas. Otra tanda de rutas afectadas superó 66 casos;
la última tanda de pruebas nuevas/planificador superó 22. Se completó la petición productiva de
1 000 000 segundos G con semilla 1810; quedan corregidos los cuatro defectos
de trabajos/llegada/electricidad/cola de la sonda ordinaria. En esta fase no
se ejecutó la suite general ni había un guardado real de jugador disponible.
Las medidas breves y el bloqueo de resolución de salud estricta constan en
[avance causal ordinario](../systems/ordinary-causal-advance.es.md).
La validación dirigida TEMP-01B2E-F superó 19 pruebas B2E, 56 regresiones
relacionadas de hibernación/avance automático/físico y 10 de arranque. No se
ejecutaron la suite general ni benchmarks.
Las ejecuciones dirigidas TEMP-01B2V-B superaron 46 casos nuevos/productivos/
de runtime y 60 casos relacionados A1/supervivencia/físicos/de hibernación.
Copias privadas en memoria de PT001-04 y PT001-05 avanzaron un segundo físico
y completaron guardado/carga de la versión vigente; PT001-06 conservó su
bloqueo causal de supervivencia esperado. La reproducción de ETA físico
subresolución y su vía de recuperación
constan en [fronteras de navegación](../systems/nav-boundaries.es.md).
La ejecución general posterior del usuario, con 1 002 pruebas, identificó
regresiones en seis módulos legados. TEMP-01B2V-B-F adapta sus expectativas
a la sustitución de objetos tras la transacción, la partición causal de
intervalos, las duraciones locales confirmadas y redondeos de un ULP. Su
corrección productiva rechaza velocidades congeladas inválidas antes de
iniciar la transacción. Los seis módulos afectados y las regresiones B2V-B
relacionadas superaron una ejecución dirigida. La suite general posterior
ejecutada por el usuario superó **1002 pruebas en 607,64 s (0:10:07)**, con
lo que se completa la validación técnica de TEMP-01B2. PLAYTEST-002 es la
siguiente actividad. El diagnóstico de ETA físico subresolución sigue abierto.

| ID | Estado | Incidencia o resultado aprobado; trabajo técnico pendiente |
| --- | --- | --- |
| PT001-01/09 | B implementado; validación general definitiva completada | El tiempo automático conserva la deuda activa tras plazos incumplidos y la recupera con pasos acotados y cesiones. Pausas, avance manual, hibernación, errores y cierre descartan la deuda; los reinicios permitidos comienzan épocas nuevas. Superadas 727 pruebas y 169 subpruebas. Quedan abiertos la sobrecarga sostenida y la percepción en terminal real; véase el [diagnóstico](../testing/pt001-01-09-diagnosis.es.md). |
| PT001-06 | 06B1: apagado físico de core implementado; 06B2 pendiente | La partida real confirma el terminal de `core_os` en el instante físico inicial sin movimiento. Un apagado alcanzado durante el movimiento conserva el estado físico y el débito de trabajo transcurridos y detiene los efectos posteriores. GameLoop, el tiempo automático y la hibernación clasifican el resultado como terminal; el guardado/carga vigente conserva bloqueo y movimiento. Sigue la prevención del apagado público de sistemas críticos. La gracia física del soporte vital corresponde a 06B2. |
| PT001-07 | Aprobado; validación general definitiva completada | Recarga variable y reserva con umbral del 25 %, contabilidad energética y cortes causales tras la regulación eléctrica efectiva. Superadas 677 pruebas y 169 subpruebas. |
| TEMP-01 | Activación productiva B2E y B2V-A1/B/F implementadas; validación técnica TEMP-01B2 completada; PLAYTEST-002 siguiente; B1A/B1B/B1C consolidados; B2A/B2B/B2C aprobados; B2D1/F interna; supervivencia B2D2/F aprobada; B2D2B/F, B2D2C/F, B2D3A/F y B2D3B/F implementadas internamente | La [reparación pasiva de bahía](../systems/drone-passive-repair.es.md) usa oportunidades persistentes por segundo propio. El [riesgo de emergencia](../systems/emergency-job-risk.es.md), incluidas las correcciones numéricas F/F2, usa un umbral exponencial persistente y exposición acumulada. B1C extrae fases del tick ordinario histórico; F/F2 preservan las duraciones locales y la resolución de extremos físicos. Validación general definitiva ejecutada por el usuario tras B1C-F2: **771 pruebas y 169 subpruebas superadas en 484,24 s**. El [diseño causal ordinario](../systems/ordinary-causal-advance.es.md) coordina narrativa programada, ventanas de radio conocidas, recuperación y vencimiento exacto de la gracia de soporte vital en G dentro de tramos transaccionales; B2D2-F comunica el apagado terminal en el extremo exacto y con duración cero. B2D2B separa el deslastre terminal seleccionado de la energía y el desgaste integrado del intervalo anterior, y revalida trabajos y radio. B2D2B-F alinea el sentido de cruce de umbrales eléctricos exactos entre selector e integrador causal e impide adelantar el deslastre temporizado. Una partida nueva completa con semilla 1810 termina una petición interna de 1 000 000 segundos G en la validación dirigida. B2E conecta el avance ordinario productivo con el coordinador causal. B2D2C selecciona cortes integrados de salud de sistemas, suelo del casco y radiación, y resuelve generación, distribución, trabajos, radio y supervivencia en sus fronteras. B2D2C-F contabiliza ETA y riesgo transcurridos antes del apagado terminal de core_os y elimina cortes redundantes de igualdad en salud estricta con relojes avanzados. B2D3A/F coordina mantenimiento de drones, fronteras de batería/dosis, retorno y operadores deshabilitados. B2D3B añade edad fraccionaria G de alertas, fronteras efectivas de alertas/radiación y revalidación en los extremos de la vía interna; B2D3B-F coordina las oportunidades finales con el cierre aritmético de la petición. Todos los trabajos productivos siguen en G; TEMP-01B3 y las migraciones TEMP-01C/D/E/F posteriores no han comenzado. |
| PT001-08 | 08-F2 implementado; validación dirigida completada | La hibernación normal de Textual permanece oscura durante el procesamiento; CLI guarda silencio tras limpiar la pantalla. El debug existente muestra progreso real. Los despertares ordinarios y las emergencias legítimas conservan su secuencia. Las excepciones y los bloqueos causales devueltos pausan el tiempo automático, muestran el avance real y omiten la narración de despertar; el evento final registrado comunica una detención técnica al consultarlo después. CLI puede guardar al salir. |
| PT001-10 | Implementado; validación dirigida completada | Diagnósticos específicos EN/ES para alimentación y salud de motores, velocidad objetivo, tránsito/acoplamiento, rutas conocidas/alcance, combustible y restricciones eléctricas o del sistema operativo. CLI, Textual y filas de rutas comparten el resultado de solo lectura. La admisión y el cobro siguen en Engine. |
| QA-01 | Auditoría futura pendiente | Auditar los scripts de regresión excluidos de la recogida automática de pytest, revisar sus contratos vigentes y decidir expresamente cuáles deben recogerse o ejecutarse por separado. PT001-01/09-A no implementa QA-01. |
| BAL-01A | Auditoría pendiente | Auditar la economía de materiales y chatarra antes de modificar el balance de reparaciones. |
| BAL-01B | Balance pendiente | Revisar los tiempos y la economía de las reparaciones tras BAL-01A. La preferencia provisional del usuario es **35 segundos propios de la nave por operación de reparación pasiva**; la cadencia implementada de un segundo permanece intacta en esta intervención. |
| BAL-01C | Diseño de políticas pendiente | Están aprobadas conceptualmente políticas configurables de mantenimiento automático: activación/desactivación, integridad objetivo y reserva protegida de chatarra. Aún no se implementan. |
| PT001-11 | Diseño aprobado; implementación pendiente | `ACTIVE` durante aceleración y frenado; `STANDBY` durante crucero con reactivación anticipada; `OFFLINE` automático tras detenerse efectivamente en destino. Separar estado operativo, salud del sistema y causa de desconexión. La reactivación para una nueva partida, los consumos, el desgaste y los tiempos de arranque requieren concreción en NAV-BRAKE-01C. |

La tabla distingue defectos observados de comportamiento futuro aprobado. No
afirma que PT001-11 esté implementada; PT001-06B1/B2 cubren el apagado físico
de core y la gracia del soporte vital. Siguen vigentes los
contratos causales, económicos, transaccionales y de conocimiento.

## Trabajo inmediato de TEMP-01

- **TEMP-01B2D3A-F:** la admisión ordinaria interna y la resolución de duración
  cero rechazan operadores de dron deshabilitados; `REBOOT_DRONE` sigue siendo
  admisible. El corte de integridad usa el máximo efectivo y el cruce estricto.
- **TEMP-01B2D3B/F:** implementadas internamente la coordinación de alertas y
  las oportunidades finales transaccionales al cerrar residuos aritméticos.
- **TEMP-01B2E:** implementadas la ruta ordinaria productiva, los resultados
  parciales, la interrupción en fronteras, la clasificación terminal y la
  integración de hibernación en CLI/Textual. B2E-F cierra la recuperación al
  final de una hibernación terminal o técnicamente bloqueada, publica una vez
  los eventos del paso inicial y conserva la duración local confirmada. Las
  fases ordinarias históricas quedan como referencia.
- **TEMP-01B2V-A1 (aprobado e implementado):** el bloqueo de referencia con
  reloj avanzado y umbral estricto de salud se resuelve mediante una transición
  instantánea acotada. Solo se admite el primer corte de desgaste integrado
  positivo en igualdad exacta con una banda positiva, con un adelanto máximo
  de `1e-9 s` G y cuantización de un ULP de salud. La duración positiva
  completa se contabiliza una vez; los cortes no admitidos siguen bloqueando
  atómicamente. Se ejercitaron guardado/carga y el traspaso ordinario/físico
  dirigido. El [contrato causal ordinario](../systems/ordinary-causal-advance.es.md)
  recoge la regla y sus límites pendientes. No se han aprobado relojes
  compensados persistentes ni una política general de tiempo efectivo.
  **TEMP-01B3** conserva los dominios G/P explícitos de trabajos;
  **TEMP-01C/D/E/F** conservan sus migraciones temporales aprobadas.
- **TEMP-01B2V-B (validación dirigida completada):** el soporte vital apagado
  dentro de su gracia pausa el tiempo automático pero permite la recuperación
  exploratoria posterior a hibernación. `last_dt` físico, deuda automática y
  presupuestos de hibernación usan ahora duraciones locales confirmadas. El
  [diagnóstico de ETA físico](../systems/nav-boundaries.es.md) reproduce un
  residuo aritmético subresolución y un resto positivo distinto; cambiar la
  regla de finalización física exige aprobación del diseño antes de modificar
  el contrato actual de ETA exacta. El caso demostrado con espera DEBUG se
  recupera cancelando el trabajo afectado y no impide por sí solo PLAYTEST-002.
  Se desconoce la frecuencia en juego normal; PLAYTEST-002 sigue pendiente.

## Roadmap general posterior a TEMP-01

- **TEMP-01B3 y TEMP-01C/D/E/F:** conservar las migraciones aprobadas de
  dominio tipado de trabajos, trabajo a bordo, drones, supervivencia/registros
  y evolución externa/narrativa en el orden de la [auditoría temporal](../systems/temporal-bases-audit.es.md).
- **PT001-06B2 implementado localmente:** la gracia física del soporte vital
  usa el cómputo en G, la recuperación y el orden terminal ordinarios en los
  cortes causales, incluidas las reparaciones simultáneas. Las comprobaciones
  dirigidas cubren GameLoop, el avance automático, el despertar de hibernación
  y el guardado/carga vigente. Véase [física de navegación](../systems/nav-physics.es.md).
- **NAV-BRAKE-01B3H-D2B2:** A/B implementados localmente; C/D pendientes.
  Conserva el identificador completo del hito antes registrado como D2B2.
- **NAV-BRAKE-01C:** pendiente el estado operativo de motores asociado a
  PT001-11.
- **NAV-BRAKE-02:** pendientes nuevos sonidos, acontecimientos y alertas de
  navegación.
- **BAL-01A/B/C** y **QA-01:** pendientes la economía, las políticas de
  mantenimiento y la auditoría de regresiones descritas en la tabla anterior.
- **Auditoría del mantenimiento causal en navegación física:** pendiente una
  revisión equivalente de la coordinación de mantenimiento de drones en la
  navegación física productiva.
- **PLAYTEST-002:** en curso; la corrección del arranque PT002-01 superó la validación dirigida y queda pendiente el resto de la validación en una partida real.
- **GIT-01:** auditar la integración y valorar una posible fusión de
  `feature/nav-brake` con la rama principal. Su primera evaluación será tras
  B2E/B2V y una partida real de validación satisfactoria; no autoriza la fusión.

Tratar incidencias en intervenciones pequeñas y revisables. Preservar partidas
originales y cambios ajenos; aplicar las [reglas de trabajo](working-rules.es.md).
