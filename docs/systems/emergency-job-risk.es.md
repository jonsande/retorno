# Riesgo de trabajos de emergencia — TEMP-01B1B

Versión inglesa: [emergency-job-risk.md](emergency-job-risk.md).
Propietarios: [`Job`](../../src/retorno/model/jobs.py), el planificador
compartido de trabajos y el selector de fronteras físicas en
[`Engine`](../../src/retorno/core/engine.py). Este contrato solo afecta a
trabajos marcados `emergency`; los demás riesgos discretos conservan su modelo.

## Implementado

`p_fail_per_s` representa la probabilidad de fallo durante un segundo de
ejecución efectiva. Para `0 < p < 1`, la tasa de riesgo es
`λ = -log1p(-p)`. Al comenzar efectivamente, el trabajo obtiene un único
umbral exponencial unitario `H = -log1p(-U)`. La secuencia determinista
propia del trabajo depende de la semilla de la partida y del identificador
interno persistente, no del final del tick exterior. La partida vigente
persiste `emergency_hazard_threshold` y `emergency_hazard_accumulated`.
Preparaciones repetidas, reanudaciones y cargas no generan otro umbral. Las
consultas no cambian el estado productivo ni el RNG; las previsiones físicas
usan una copia privada cuando necesitan anticipar la activación instantánea.
Las filas públicas de trabajos en CLI y Textual omiten estos datos.

Durante `t` segundos G de ejecución, el planificador suma `λt` al riesgo
acumulado, limitado por el ETA restante. El fallo ocurre al alcanzar `H`;
con tasa constante resulta `P(fallo,t) = 1 - (1 - p)^t`. La duración hasta el
siguiente fallo es de solo lectura y participa en la selección de fronteras
físicas junto con la finalización. Un empate exacto entre fallo y finalización
resuelve primero el fallo, antes del efecto del trabajo. Un tick físico directo
que sobrepasa el corte revierte; el corte seleccionado se resuelve una sola
vez. Al fallar, solo se conserva la exposición hasta el cruce, el trabajo
pasa a terminal y se aplican los daños y la desactivación actuales, incluida
la protección de god mode. Un trabajo sin riesgo no genera umbral. Con
`p = 1`, un trabajo con ETA positivo falla en la frontera instantánea de
activación; con ETA cero no hay exposición al riesgo.

La previsión compara el tiempo positivo hasta el fallo con el ETA restante
antes de decidir sobre la resolución del reloj. Se excluye el fallo posterior
a la finalización; un corte positivo representable sigue siendo positivo
aunque el reloj G esté avanzado. El coordinador causal existente trata los
cortes que no pueden avanzar dicho reloj. La resolución compara la exposición
acumulada con el mismo umbral y solo admite tolerancia de redondeo a escala
del riesgo en el cruce; no convierte un fallo futuro en instantáneo. El empate
exacto sigue resolviendo primero el fallo.

En un tramo causal, cada trabajo activo conserva su ETA positivo hasta
alcanzar su propia frontera de finalización. Una frontera de otro trabajo,
incluida una instantánea, descuenta solo la duración transcurrida. El ULP del
reloj G absoluto no redondea a cero el ETA restante de un trabajo posterior.
Así se conserva también su exposición al riesgo pendiente y se evitan efectos
o cambios de recursos prematuros.

La espera en cola, la suspensión por confirmación, la cancelación y el tiempo
posterior a un resultado terminal no suman riesgo. Las demás tiradas discretas
de trabajos no cambian.

## Límites de B2 y seguimiento relacionado

La vía ordinaria aún resuelve trabajos al final del tick exterior. B1B hace
que el umbral, la exposición acumulada y el resultado de fallo no dependan
de su subdivisión bajo iguales condiciones operativas. La fecha del evento,
su orden frente a una llegada u otro efecto y la activación de una cola por
la finalización anterior todavía pueden depender de ese tick. B2 debe situar
los efectos en sus fronteras causales sin repetir RNG ni débitos. Todos los
ETA productivos y la exposición de emergencia siguen provisionalmente en G;
la migración de dominios temporales es otra intervención.

B2 también debe revisar los cortes de reparación pasiva en navegación física
cuando una transición eléctrica invalide parte de un intervalo de B1A: la
comprobación conservadora del intervalo completo puede omitir tiempo previo
válido para reparar.

Cobertura dirigida: [pruebas B1B](../../tests/test_temp_01b1b.py),
[planificador causal](../../tests/test_causal_job_scheduler.py) y scripts
existentes de identificadores de trabajos y god mode.

El coordinador ordinario B2D2C-F descuenta ETA y acumula riesgo del
tramo positivo completado antes de resolver el apagado terminal de `core_os`.
Si el apagado coincide con una finalización o fallo previsto de un trabajo,
se conserva la exposición transcurrida y se omite el efecto discreto del
trabajo. B2E usa productivamente este coordinador en reposo y tránsito local
legado; `_process_jobs()` queda solo en la vía histórica de referencia.

**Implementado en D2B2-A:** los trabajos interiores ordinarios, incluido el
despliegue de emergencia de drones, se ejecutan durante la inercia con estas
mismas reglas de admisión, exposición transcurrida, fallo y recursos. El estado
operativo y las condiciones locales, no la velocidad galáctica, rigen el
trabajo interior. La vía inercial reutiliza las fases productivas del scheduler
y la exposición al riesgo en G; no añade otro planificador de trabajos. Véase
[física de navegación](nav-physics.es.md).
