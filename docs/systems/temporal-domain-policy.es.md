# Decisiones sobre dominios temporales (TEMP-01B0)

Versión inglesa: [temporal-domain-policy.md](temporal-domain-policy.md).
Son **reglas de diseño aprobadas, no una declaración de implementación**.
La [auditoría](temporal-bases-audit.es.md) registra las desviaciones actuales
y el [diseño causal ordinario](ordinary-causal-advance.es.md) propone el
prerrequisito de integración de trabajos. El tiempo galáctico `G` es un
marco de coordenadas elegido; el tiempo propio de la nave `P` y el
envejecimiento biológico `B` son magnitudes distintas. La fecha G de un
evento registra historia, pero no fija el dominio de duración de su causa.

1. **Localización de drones.** Los drones a bordo o solidarios con la nave
   usan P de la nave. Los situados en nodos estacionarios usan el tiempo
   local del nodo, coincidente con G en el modelo actual. Un actor
   relativista independiente necesitaría un reloj propio en un modelo
   futuro. La matriz de trabajos de la auditoría es una propuesta; esta
   decisión por sí sola no migra trabajos ambiguos.
2. **Soporte vital y fisiología.** La gracia de soporte vital y los procesos
   ambientales a bordo usan P. El daño fisiológico depende de exposición y
   estado del personaje. El envejecimiento biológico es una magnitud aparte,
   derivada de P y del estado fisiológico; no sustituye silenciosamente un
   temporizador del equipo.
3. **Reparación pasiva de drones.** La bahía requiere oportunidades de
   reparación temporizadas en P y progreso persistente. El número de llamadas
   al integrador no debe determinar reparaciones, débito de chatarra ni
   tiradas de RNG. La cadencia y calibración numérica aún requieren propuesta
   y aprobación.
4. **Marco exterior estacionario.** Nodos y fuentes estacionarios comparten
   su tiempo local con G en esta aproximación. La relatividad gravitatoria y
   el movimiento orbital quedan fuera de este trabajo.
5. **Recepción de radio.** La recepción se determina por intersección de
   ventanas de propagación con la trayectoria y las condiciones operativas
   del receptor, incluso durante hibernación. El tamaño de los tramos no debe
   decidir la adquisición. El reintento actual por tick todavía no cumple
   toda esta regla; implementarla corresponde a otra fase.
6. **Nodos remotos.** Su evolución diferida debe concordar con el tiempo
   transcurrido y no depender arbitrariamente de visitas o consultas.
7. **Narrativa.** Cada acontecimiento utiliza el dominio del fenómeno que
   representa o un contador de acontecimientos, según su naturaleza; no se
   prescribe un reloj narrativo universal.
8. **Duración de hibernación.** Las duraciones galáctica, propia de la nave y
   biológica son distintas. `--galactic`, `--ship`, `--biological` y
   `until_arrival` son sintaxis orientativa, no un diseño definitivo del
   comando. Se conserva por ahora el comportamiento sin opción. La sintaxis
   final y el despertar programado por tiempo biológico requieren diseño y
   aprobación posteriores.

Ninguna de estas decisiones autoriza TEMP-01C/D/E/F ni cambia la simulación
actual. Las fases posteriores que añadan progreso o relojes persistentes
deberán conservar la fidelidad de guardado de la versión vigente.
