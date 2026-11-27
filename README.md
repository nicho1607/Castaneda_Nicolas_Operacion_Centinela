# Operación Centinela

**Pregunta:** ¿qué órdenes revisar primero y por qué? La salida propone una cola explicable para el cierre sintético **2026-11-30**. El puntaje no es probabilidad, pérdida, deuda pendiente ni provisión contable.

## Ejecución

Python 3.15.2 en Windows; versiones fijadas en `requirements.txt`. Desde esta carpeta y conservando el paquete original como carpeta hermana:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe src/centinela/ejecutar.py --datos ../datos --corte 2026-11-30 --salida outputs
```

La revisión independiente reportó instalación limpia en un entorno virtual nuevo con Python 3.15.2: `pip check` correcto, 41 pruebas aprobadas y el mismo SHA-256 del CSV entregado. El comando acepta rutas absolutas. Para repetir exactamente el CSV, pasar también `--fecha-generacion` con el valor de `outputs/ejecucion.json`. Esa fecha no es un predictor. `--dias-minimos 15` cambia el plazo de revisión; `--incluir-anuladas` activa solo un escenario de sensibilidad. Un corte anterior excluye órdenes con fecha válida posterior; las fechas inválidas se conservan para revisión.

## Arquitectura y granularidad

Una entrada (`ejecutar.py`) valida encabezados y recorre los diez originales, registra SHA-256 y reutiliza los módulos existentes en una conexión DuckDB. Conserva textos originales y valida conversiones antes de usar DECIMAL. Recepciones se agregan por orden/posición; facturación por orden/posición/moneda; movimientos por cadena y factura/cuenta. Los LEFT JOIN conservan posiciones sin documentos. `priorizar.py` consolida posiciones a orden y añade indicadores contables una vez. El puente factura–orden nunca reparte netos. No se suman cantidades heterogéneas como volumen de negocio ni importes de monedas distintas.

Los CSV quedan intactos. Se excluyen 250 copias exactas de posiciones y 300 de recepciones, después de comprobar claves y variantes. Se mantienen las 18.243 repeticiones de detalle: las 75.000 facturas coinciden con su detalle completo; deduplicarlo rompería 16.550 conciliaciones. No existe identificador de línea. Los ordinales de trazabilidad se guardan aparte y no entran en DISTINCT.

## Temporalidad, supuestos y exclusiones

El corte es el fin del último mes de órdenes válidas, no una fecha impuesta por el enunciado ni la fecha del equipo. Facturas requieren documento, registro y carga hasta el corte. Contabilidad requiere contabilización y extracción hasta el corte. De 59.479 movimientos disponibles, 168 cadenas con 187 movimientos no tienen el original disponible; se conserva su neto observado y se bloquea su contraste. Todo es pasivo 240800; no se interpreta como gasto ni pago. La moneda del asiento se atribuye desde factura bajo supuesto, sin verificación independiente.

No hay historial de estados/cancelaciones, modificaciones de entrega ni primera disponibilidad de recepción o línea. La base es una reconstrucción condicionada al snapshot: incluye REGISTRADA/PAGADA y separa ANULADA. Las 1.541 líneas de 893 facturas sin orden compatible quedan en excepciones. Las 46.653 posiciones con recepción e indicador de catálogo no admisible quedan señaladas; no activan automáticamente urgencia y sus comparaciones de recepción pueden ser no evaluables. Las unidades consistentes por posición son un supuesto. El negativo de OC00000036/10 no se transforma en 28 unidades pendientes.

Se auditan proveedores y usuarios: 40 órdenes y 23 facturas carecen de proveedor en maestro; usuarios no tienen referencias huérfanas. Usuarios/áreas sirven como contexto, sin puntuar personas. Históricos se perfilan: 500 copias, una etiqueta vacía y 2.210 positivos únicos con cierre posterior. Sin fecha de etiquetado/horizonte y estados históricos no hay evaluación temporal defendible; no se entrenó ML ni se publican precisión/recall. `riesgo_maestro`, `estado_gestion` y cierre de incidencia no son predictores.

## Reglas de prioridad

S=3: exceso facturado sobre pedido >0,01 unidades o valor de posición >0,01 en su moneda. Se conserva la señal exacta de una centésima como microdiferencia S=1: 303 excesos de cantidad y 824 monetarios tienen esa magnitud. S=2: recibido no cubierto con última recepción de al menos 30 días; facturado sobre recibido con entrega vencida al menos 30 días; negativo, fechas/valores no utilizables o excepción contable. S=1: pendiente de recepción vencido 30 días, microdiferencia o proveedor sin maestro. Los estados observados y condiciones de evaluación permanecen explícitos.

Se toma la máxima severidad, sin sumar alertas del mismo exceso. Se cuentan familias independientes; cantidades e importe sobre pedido forman una familia y las dos brechas recepción/factura otra. Materialidad nominal suma una vez el valor declarado de posiciones con señal; para razón exclusivamente contable usa facturación asignada, nunca netos repartidos. No representa exposición contable. M es PERCENT_RANK entre órdenes candidatas de la misma moneda (sin dispersión vale cero); A es edad pertinente limitada a 90 días/dividida entre 90. Donde no existe edad del incidente se usa edad de orden como proxy identificado. Los desconocidos no se rellenan en la fuente; aportan cero solo al componente del puntaje.

P=0 si S=0; en otro caso P=30S+5A+5M. ALTA=S3, MEDIA=S2, BAJA=S1; sin señal se distingue SIN_ALERTA_OBSERVADA de DATOS_INSUFICIENTES. Desempates: puntaje, familias y edad descendentes, identificador ascendente. Los umbrales son decisiones operativas explícitas, no calibrados. La explicación cita posición, cantidades/importes, moneda, corte, límites y acción.

## Evidencia y resultados

La corrida procesó **1.320.698 registros** y produjo **150.000 órdenes**: 7.867 ALTA, 91.389 MEDIA, 10.830 BAJA, 35.579 SIN_ALERTA_OBSERVADA y 4.335 DATOS_INSUFICIENTES. Son categorías de revisión, no incidencias confirmadas. Ejemplo prioritario: OC00098382, posición 30, COP: pedido 46,00 frente a facturado 71,30.

Controles: claves, variantes, cobertura, cardinalidad, conservación por clave/moneda, cortes y referencias; los problemas de maestro se informan, no se ocultan. 41 pruebas pasaron; incluyen casos a mano y mutaciones futuras. Dos corridas dieron CSV idéntico byte a byte con mismos parámetros e instante. Sensibilidad top100: dias_15: 97/100 órdenes comunes; dias_60: 97/100 órdenes comunes; anuladas_incluidas: 90/100 órdenes comunes. Esto mide estabilidad, no precisión predictiva ni impacto productivo.

Tiempo de lectura a evidencia de la corrida registrada en `outputs/ejecucion.json`: **42,32 s**; RSS pico observado **1.48 GiB**, muestreado cada 100 ms. DuckDB: 2 hilos, límite 1 GB; ese límite no es RSS total. Se excluyen instalación/importaciones iniciales del cronómetro. Versiones, hardware, hashes y tiempos por fase están en `ejecucion.json`; la duración depende del equipo y su carga; no es un tiempo garantizado.

Archivos: `resultado_priorizacion.csv` (seis columnas de plantilla), `fuente_analitica_orden.csv`, `controles.csv`, `trazabilidad.json`, `ejecucion.json`, `validacion_final.json` y `pruebas.txt`. La trazabilidad conserva registros originales de diez primeras órdenes y casos de control, incluidos documentos futuros rotulados solo para auditoría. Las sumas concilian técnicamente; no prueban utilidad del ranking. El notebook inspecciona outputs sin otra lógica de negocio.

## Preguntas al dueño funcional

- ¿Las cantidades de cada posición comparten unidad y qué conversiones se permiten?
- ¿Los importes comparables incluyen impuestos y qué tolerancias aplican por moneda?
- ¿Qué significa el indicador del catálogo en las 46.653 posiciones señaladas?
- ¿Se aprueba el plazo de 30 días y quién revisará las excepciones?
- ¿Hay historial de estados, primera disponibilidad y fechas de etiquetado para validar al cierre?

## IA, defensa y siguiente incremento

ChatGPT/Codex asistió en diseño, generación, explicación, depuración, revisión, pruebas y documentación. La transcripción manual no constituye validación: se contrastaron casos calculables, fuentes originales, conciliaciones, pruebas y corridas repetidas. El candidato debe poder reconstruir los casos y explicar el código; ver `docs/defensa.md` y guion de cinco minutos. No se simuló historial Git; la entrega usa ZIP, modalidad admitida.

Ejecución recurrente propuesta: recibir lote inmutable, seleccionar corte explícito, ejecutar el mismo comando, bloquear publicación ante fallos estructurales y enviar excepciones a revisión humana. Próximo incremento: confirmar unidad, impuestos, tolerancias e indicador del catálogo; obtener historial de estados y disponibilidad, y luego evaluar reglas con etiquetas maduras. No requiere nube ni aplicación. El ZIP omite entorno, cachés y originales completos; estos permanecen como entrada externa.

El ZIP incluye evidencia de soporte: controles, trazabilidad y metadatos permiten auditar el resultado; defensa y guion apoyan la presentación. Son anexos de los entregables. En los metadatos entregados, la ruta de datos se normalizó a ../datos, relativa a la raíz del proyecto, sin cambiar métricas ni hashes.
