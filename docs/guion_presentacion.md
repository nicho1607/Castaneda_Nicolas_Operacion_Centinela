# Guion de cinco minutos

## 1. Qué revisar primero — 45 segundos
Mi objetivo es ordenar revisiones antes del cierre. La solución no calcula provisiones ni probabilidades. Procesé 1.320.698 registros y conservé 150.000 órdenes. El resultado distingue prioridad de calidad insuficiente. Los importes permanecen por moneda y las excepciones no desaparecen.

## 2. Integración confiable — 65 segundos
Concilié por posición: agregué recepciones y facturación antes del JOIN. Conservé 383.525 posiciones únicas. Excluí solo copias exactas identificables de posiciones y recepciones. Conservé repeticiones del detalle porque todas las cabeceras coinciden con sus líneas completas. Los movimientos se suman con signo por factura y cuenta. Identifiqué 168 cadenas incompletas que afectan 187 movimientos. Solo trasladé indicadores a las órdenes, sin repartir netos.

## 3. Reglas y evidencia — 65 segundos
La severidad refleja la evidencia principal; antigüedad y materialidad ordenan dentro de ella. No cuento dos veces cantidad e importe sobre pedido como dos problemas. El valor es nominal y relativo dentro de moneda. Los umbrales son supuestos operativos y comparé sensibilidad. Se ejecutaron 41 pruebas con casos calculables y mutaciones futuras. Una segunda corrida reprodujo el CSV exactamente. Eso demuestra repetibilidad, no precisión predictiva.

## 4. Un caso para el responsable — 70 segundos
La orden OC00098382, posición 30, muestra 71,30 facturado frente a 46,00 pedido. Es evidencia para comprobar unidad, precio, condiciones y soporte; no una irregularidad confirmada. La explicación indica moneda y estado observado y la trazabilidad permite volver a los CSV. La conservación por clave evita que el desajuste sea consecuencia de un JOIN multiplicado.

## 5. Límites y siguiente incremento — 55 segundos
Los estados son del snapshot; recepción y detalle no tienen primera disponibilidad. La extracción contable es conservadora y la moneda se atribuye desde factura. No entrené ML porque no hay validación temporal defendible de etiquetas y variables. La sensibilidad muestra dependencia de supuestos. La ejecución recurrente sería el mismo comando con nuevo corte y revisión humana. IA asistió en código y documentos; validé mediante pruebas, conciliaciones y fuentes, y debo poder defender cada decisión.
