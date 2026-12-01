# Reparación pasiva de drones — TEMP-01B1A

Versión inglesa: [drone-passive-repair.md](drone-passive-repair.md).
Propietarios: [`Engine._advance_passive_drone_repair`](../../src/retorno/core/engine.py),
[`DroneState`](../../src/retorno/model/drones.py) y
[`Balance`](../../src/retorno/config/balance.py). Esta especificación solo
trata la reparación pasiva de bahía. Recarga, consumo en reposo, dosis,
descontaminación y demás mantenimiento conservan sus bases actuales hasta
otras intervenciones TEMP-01.

## Implementado en B1A

- Existe una oportunidad tras cada
  `Balance.DRONE_PASSIVE_REPAIR_INTERVAL_PROPER_S` de **tiempo propio efectivo
  de la nave**, provisionalmente 1,0 s. Cada dron guarda la fracción
  `passive_repair_progress_s` en la partida de la versión vigente. Una
  fracción en pausa se conserva, pero no recibe tiempo cuando falta
  disponibilidad; no se acumulan oportunidades perdidas.
- Solo es elegible un dron `DOCKED` situado físicamente en el sector de la
  bahía de la nave. La bahía debe funcionar, la distribución eléctrica debe
  cumplir la regla existente de disponibilidad, la chatarra debe cubrir la
  siguiente oportunidad y la integridad debe estar bajo el máximo efectivo.
  Un dron elegible solo al final del intervalo no recibe tiempo anterior.
- Las oportunidades se procesan por instante creciente de tiempo propio y,
  en empates, por identificador estable de dron. Cada una gasta el coste de
  chatarra existente según la bahía antes de una tirada de riesgo, si el
  riesgo existente es positivo. Un éxito añade
  `DRONE_REPAIR_INTEGRITY_PER_SCRAP` por el multiplicador de bahía; un fallo
  aplica la pérdida existente salvo que god mode la suprima. Alcanzar el
  máximo efectivo detiene intentos y débitos posteriores. El agotamiento
  de recursos congela las fracciones restantes en ese instante.
- `_tick_interval` ordinario entrega el `dt_ship` integrado; la vía física
  `_tick_physical_segment` entrega su `proper_dt` real. Solo esta reparación
  usa esas duraciones P. El procesamiento se detiene al llenar integridad o
  agotar recursos, sin iterar segundos irrelevantes en intervalos largos.

## Límite causal actual

El integrador ordinario todavía resuelve trabajos antes de electricidad y
mantenimiento al final del tick solicitado. No puede situar *dentro* de ese
tick un cambio de bahía, recursos, localización o integridad causado por un
trabajo. La regulación eléctrica también puede alterar disponibilidad.
B1A captura las condiciones iniciales y las compara en la fase de
mantenimiento. Si cambian las condiciones globales de bahía/riesgo/recursos
o la integridad/máximo/elegibilidad de un dron candidato, no acredita **nada**
de ese intervalo ambiguo y conserva su fracción previa. Esta regla
conservadora impide reparación retroactiva bajo condiciones nuevas, aunque
puede omitir tiempo anterior válido. El crédito parcial exacto y el orden de
eventos necesitan los tramos causales ordinarios de B2. Aquí no se añaden
subdivisiones ni se cambian reglas de trabajos. B1A no resuelve un cambio
transitorio que regrese a la misma instantánea; corresponde a la auditoría
de fronteras de B2.

El tránsito físico ya dispone de cortes por segmento y transacción
preparada. B1A toma como inicio el estado tras los trabajos instantáneos y
ejecuta reparación antes de los efectos de trabajos al final del segmento,
comprobando cambios eléctricos. La política de partida física puede dejar
la bahía apagada; el tiempo P por sí solo no la hace reparar.

## Validación dirigida

Las [pruebas directas](../../tests/test_temp_01b1a.py) cubren reposo y
duraciones relativistas legacy, movimiento físico, fracciones,
guardado/recarga, grados de bahía, competencia por recursos, integridad
máxima, fallo crítico y RNG. La [sonda ordinaria](../../tests/temporal_ordinary_probe.py)
ahora da el mismo resultado pasivo para 1×10 s y 10×1 s: integridad 0,50 y
chatarra 90 partiendo de integridad 0 y chatarra 100. Sus otros cuatro
defectos de trabajos/llegada/electricidad/cola siguen pendientes de B2.
Una medición directa breve con un dron casi lleno tardó 0,97 ms para 10⁶ s
y 0,76 ms para 10⁸ s, con una oportunidad en ambos casos; son diagnósticos,
no un benchmark extenso.

**Aprobado para B1B posterior:** riesgo de trabajos de emergencia continuo
y acumulativo, con `P(fallo,t) = 1 − (1 − p)^t` y umbral aleatorio persistente.
**Regla de empate aprobada para B2:** la llegada precede al trabajo en un
empate temporal exacto, seguida de revalidación del trabajo. B1A no
implementa ninguna de estas dos reglas.

## Coordinación ordinaria interna en B2D3A

El candidato causal ejecuta ahora la reparación pasiva productiva antes de
las transiciones terminales seleccionadas de salud de bahía y deslastre
eléctrico. Su instantánea inicial vale durante todo el tramo anterior,
incluido uno que termina con la bahía indisponible. Una bahía restaurada en
el extremo solo contribuye a tramos posteriores. El progreso P fraccionario
persiste tras guardado/carga y durante periodos inelegibles; las oportunidades
vencidas conservan el orden por tiempo/ID, el débito exacto de chatarra y las
tiradas de riesgo. No cambian la cadencia ni los costes vigentes.

Tras B2E esta coordinación es productiva en reposo y tránsito local legado.
`_tick_interval()` conserva el orden histórico solo como referencia de
validación. Queda pendiente la auditoría equivalente de condiciones en el extremo de
navegación física. Las pruebas dirigidas de B2D3A comparan intervalos grandes
y subdivididos, drones concurrentes, agotamiento de chatarra, RNG y cambios
de bahía.
