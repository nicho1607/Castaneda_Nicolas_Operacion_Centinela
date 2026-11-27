# Defensa técnica

## Explicación de apertura
Construí una cola de revisión, no una provisión. Partí de posiciones, agregué eventos antes del cruce y cerré una fila por orden. El corte es un escenario del paquete. El ranking da prioridad a excesos comparables, luego a desajustes antiguos y problemas de evidencia. Conservo datos insuficientes y excepciones.

## Preguntas y respuestas respaldadas por la ejecución
1. ¿Por qué posición y después orden? Las cantidades pertenecen a posiciones; sumar líneas de recepciones y facturas en un JOIN directo multiplicaría sus importes. El resultado final conserva 150.000 órdenes.
2. ¿Por qué conservar líneas idénticas de factura? Sin identificador de línea no puedo distinguir eventos. En F000000002, 18.865,88 + 3.643,28 + 18.865,88 = 41.375,04 USD. Quitar una copia rompe esa conciliación; ocurre en 16.550 facturas del paquete.
3. ¿Por qué deduplicar posiciones y recepciones? Sus PK declaradas permiten contrastar variantes: 250 y 300 copias exactas sin conflicto. No aplico esa política indiscriminadamente al detalle.
4. ¿Qué significan los 168 casos contables? Son referencias directas a originales fuera del corte; afectan 187 movimientos al propagar descendencia. Hay 149 netos negativos y 19 cero en esas cadenas. Cero no demuestra completitud. No traigo importes futuros.
5. ¿Es primera disponibilidad la extracción? No. La uso como restricción conservadora; no puedo reconstruir exactamente lo conocido al cierre. Estados, recepción y líneas tampoco tienen historia completa.
6. ¿Por qué no ML? El histórico tiene una etiqueta vacía, duplicados y 2.210 positivos únicos con cierre posterior. No conozco horizonte ni disponibilidad de etiqueta y de todas las variables. Una precisión contra esos datos no sería validación temporal defendible.
7. ¿Qué significa 100? Máximo de una regla operativa 30S+5A+5M, no 100 % de incidencia. Los componentes son severidad, edad y materialidad relativa dentro de moneda.
8. ¿Cómo elegiste umbrales? Una centésima se conserva sin escalar automáticamente: hay 303 excesos de cantidad y 824 monetarios de ese tamaño. Los 30 días representan una política mensual inicial, no SLA probado; medí sensibilidad 15/60 días y anulación alternativa.
9. ¿Qué validan las pruebas? Corrección estructural y aritmética, límites, conservación, desempate y ausencia de influencia de importes futuros en casos controlados. No prueban beneficio productivo. Se ejecutaron 41 casos.
10. ¿Por qué no convertir todo a COP? No hay tasas. Uso percentiles por moneda y no presento importes consolidados. La moneda contable es atribuida desde factura, no verificada independientemente.
11. ¿Una orden sin factura necesita provisión? No. Puede haber facturas excluidas, sin asignar, anulaciones o actividad no devengada. Haría falta soporte, obligación, periodo y política contable. El código no exporta un monto de provisión.
12. ¿Por qué no puntuar 46.653 inconsistencias del catálogo como urgentes? Son una contradicción sistemática. La conservo como contexto y limito las comparaciones de recepción; requiere dueño funcional.

## Caso prioritario verificable
Corte 2026-11-30; moneda COP; estado observado CERRADA. Posición 30: pedida=46.000000, recibida neta=46.000000, facturada base=71.300000; valor posición=4567189089.64, facturado=7079143088.94. Contrastar cantidades, unidad, precio, impuestos y soporte de factura contra la posición. Base condicionada por estados observados y disponibilidad técnica; no es una provisión ni probabilidad.
Buscar la orden en outputs/trazabilidad.json: contiene archivo, registro lógico, línea física final y valores originales. Verificar las facturas y su selección temporal antes de aceptar el desajuste. No atribuir intencionalidad ni irregularidad confirmada.

## Cambio de contexto
- Corte anterior: cambiar --corte; órdenes de fecha válida posterior quedan fuera, las inválidas se conservan como calidad. Los hashes de fuentes no cambian.
- Plazo de revisión 15 días: cambiar --dias-minimos 15; contrastar niveles, top100 y casos nuevos, sin reescribir la lógica.
- Estado histórico desconocido: --incluir-anuladas es sensibilidad, no reconstrucción de cuándo se anuló. Comparar resultados y documentar dependencia.
- Tasas oficiales disponibles: sería otro incremento; hoy no hay conversión y no inventaría tasas.

## Antes de la entrevista
Ejecutar pytest, reconstruir F000000002 y OC00000036/10 a mano y explicar el caso prioritario sin leer una respuesta memorizada. Mostrar controles y supuestos. No atribuirse validaciones manuales que no se hayan realizado personalmente.
