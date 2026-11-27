"""Autoría local con runtime PDF de Codex; no dependencia del pipeline."""

import contextlib
import csv
import io
import json
import re
from collections import Counter
from decimal import Decimal
from html import escape
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Preformatted
from pypdf import PdfReader
import pypdfium2 as pdfium


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'outputs'
DOC = ROOT / 'docs'
DOC.mkdir(exist_ok=True)
META = json.loads((OUT/'ejecucion.json').read_text(encoding='utf-8'))
VAL = json.loads((OUT/'validacion_final.json').read_text(encoding='utf-8'))
with (OUT/'resultado_priorizacion.csv').open(encoding='utf-8', newline='') as f:
    lector = csv.DictReader(f)
    TOP = [next(lector) for _ in range(5)]
with (OUT/'fuente_analitica_orden.csv').open(encoding='utf-8', newline='') as f:
    caso = next(r for r in csv.DictReader(f) if r['id_orden'] == TOP[0]['id_orden'])


def numero(x, dec=0):
    return f'{Decimal(str(x)):,.{dec}f}'.replace(',', '_').replace('.', ',').replace('_', '.')


rss = META['rss_pico_observado_bytes']/1024**3
tiempo = META['tiempos']['total_lectura_hasta_evidencia_s']
pruebas = re.search(r'(\d+) passed', VAL['pruebas']).group(1)
sens = VAL['escenarios']
resumen_sens = '; '.join(
    f"{nombre}: {datos['top_k']['100']['comunes']}/100 órdenes comunes"
    for nombre, datos in sens.items() if nombre != 'repeticion'
)

readme = f'''# Operación Centinela

**Pregunta:** ¿qué órdenes revisar primero y por qué? La salida propone una cola explicable para el cierre sintético **{META['corte']}**. El puntaje no es probabilidad, pérdida, deuda pendiente ni provisión contable.

## Ejecución

Python {META['versiones']['python']} en Windows; versiones fijadas en `requirements.txt`. Desde esta carpeta y conservando el paquete original como carpeta hermana:

```powershell
py -m venv .venv
.\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt
.\\.venv\\Scripts\\python.exe -m pytest -q
.\\.venv\\Scripts\\python.exe src/centinela/ejecutar.py --datos ../datos --corte 2026-11-30 --salida outputs
```

La instalación limpia no se ensayó; el entorno existente pasó `pip check` y las {pruebas} pruebas. El comando acepta rutas absolutas. Para repetir exactamente el CSV, pasar también `--fecha-generacion` con el valor de `outputs/ejecucion.json`. Esa fecha no es un predictor. `--dias-minimos 15` cambia el plazo de revisión; `--incluir-anuladas` activa solo un escenario de sensibilidad. Un corte anterior excluye órdenes con fecha válida posterior; las fechas inválidas se conservan para revisión.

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

La corrida procesó **{numero(META['total_registros'])} registros** y produjo **{numero(META['ordenes'])} órdenes**: {numero(META['niveles']['ALTA'])} ALTA, {numero(META['niveles']['MEDIA'])} MEDIA, {numero(META['niveles']['BAJA'])} BAJA, {numero(META['niveles']['SIN_ALERTA_OBSERVADA'])} SIN_ALERTA_OBSERVADA y {numero(META['niveles']['DATOS_INSUFICIENTES'])} DATOS_INSUFICIENTES. Son categorías de revisión, no incidencias confirmadas. Ejemplo prioritario: {caso['id_orden']}, posición {caso['posicion_evidencia']}, {caso['moneda']}: pedido {numero(caso['cantidad_pedida_validada'],2)} frente a facturado {numero(caso['cantidad_facturada_total'],2)}.

Controles: claves, variantes, cobertura, cardinalidad, conservación por clave/moneda, cortes y referencias; los problemas de maestro se informan, no se ocultan. {pruebas} pruebas pasaron; incluyen casos a mano y mutaciones futuras. Dos corridas dieron CSV idéntico byte a byte con mismos parámetros e instante. Sensibilidad top100: {resumen_sens}. Esto mide estabilidad, no precisión predictiva ni impacto productivo.

Tiempo de lectura a evidencia: **{tiempo:.2f} s**; RSS pico observado **{rss:.2f} GiB**, muestreado cada 100 ms. DuckDB: 2 hilos, límite 1 GB; ese límite no es RSS total. Se excluyen instalación/importaciones iniciales del cronómetro. Versiones, hardware, hashes y tiempos por fase están en `ejecucion.json`; cada corrida puede variar.

Archivos: `resultado_priorizacion.csv` (seis columnas de plantilla), `fuente_analitica_orden.csv`, `controles.csv`, `trazabilidad.json`, `ejecucion.json`, `validacion_final.json` y `pruebas.txt`. La trazabilidad conserva registros originales de diez primeras órdenes y casos de control, incluidos documentos futuros rotulados solo para auditoría. Las sumas concilian técnicamente; no prueban utilidad del ranking. El notebook inspecciona outputs sin otra lógica de negocio.

## IA, defensa y siguiente incremento

ChatGPT/Codex asistió en diseño, generación, explicación, depuración, revisión, pruebas y documentación. La transcripción manual no constituye validación: se contrastaron casos calculables, fuentes originales, conciliaciones, pruebas y corridas repetidas. El candidato debe poder reconstruir los casos y explicar el código; ver `docs/defensa.md` y guion de cinco minutos. No se simuló historial Git; la entrega usa ZIP, modalidad admitida.

Ejecución recurrente propuesta: recibir lote inmutable, seleccionar corte explícito, ejecutar el mismo comando, bloquear publicación ante fallos estructurales y enviar excepciones a revisión humana. Próximo incremento: confirmar unidad, impuestos, tolerancias e indicador del catálogo; obtener historial de estados y disponibilidad, y luego evaluar reglas con etiquetas maduras. No requiere nube ni aplicación. El ZIP omite entorno, cachés y originales completos; estos permanecen como entrada externa.
'''
(ROOT/'README.md').write_text(readme,encoding='utf-8')

defensa = f'''# Defensa técnica

## Explicación de apertura
Construí una cola de revisión, no una provisión. Partí de posiciones, agregué eventos antes del cruce y cerré una fila por orden. El corte es un escenario del paquete. El ranking da prioridad a excesos comparables, luego a desajustes antiguos y problemas de evidencia. Conservo datos insuficientes y excepciones.

## Preguntas y respuestas respaldadas por la ejecución
1. ¿Por qué posición y después orden? Las cantidades pertenecen a posiciones; sumar líneas de recepciones y facturas en un JOIN directo multiplicaría sus importes. El resultado final conserva {numero(META['ordenes'])} órdenes.
2. ¿Por qué conservar líneas idénticas de factura? Sin identificador de línea no puedo distinguir eventos. En F000000002, 18.865,88 + 3.643,28 + 18.865,88 = 41.375,04 USD. Quitar una copia rompe esa conciliación; ocurre en 16.550 facturas del paquete.
3. ¿Por qué deduplicar posiciones y recepciones? Sus PK declaradas permiten contrastar variantes: 250 y 300 copias exactas sin conflicto. No aplico esa política indiscriminadamente al detalle.
4. ¿Qué significan los 168 casos contables? Son referencias directas a originales fuera del corte; afectan 187 movimientos al propagar descendencia. Hay 149 netos negativos y 19 cero en esas cadenas. Cero no demuestra completitud. No traigo importes futuros.
5. ¿Es primera disponibilidad la extracción? No. La uso como restricción conservadora; no puedo reconstruir exactamente lo conocido al cierre. Estados, recepción y líneas tampoco tienen historia completa.
6. ¿Por qué no ML? El histórico tiene una etiqueta vacía, duplicados y 2.210 positivos únicos con cierre posterior. No conozco horizonte ni disponibilidad de etiqueta y de todas las variables. Una precisión contra esos datos no sería validación temporal defendible.
7. ¿Qué significa 100? Máximo de una regla operativa 30S+5A+5M, no 100 % de incidencia. Los componentes son severidad, edad y materialidad relativa dentro de moneda.
8. ¿Cómo elegiste umbrales? Una centésima se conserva sin escalar automáticamente: hay 303 excesos de cantidad y 824 monetarios de ese tamaño. Los 30 días representan una política mensual inicial, no SLA probado; medí sensibilidad 15/60 días y anulación alternativa.
9. ¿Qué validan las pruebas? Corrección estructural y aritmética, límites, conservación, desempate y ausencia de influencia de importes futuros en casos controlados. No prueban beneficio productivo. Se ejecutaron {pruebas} casos.
10. ¿Por qué no convertir todo a COP? No hay tasas. Uso percentiles por moneda y no presento importes consolidados. La moneda contable es atribuida desde factura, no verificada independientemente.
11. ¿Una orden sin factura necesita provisión? No. Puede haber facturas excluidas, sin asignar, anulaciones o actividad no devengada. Haría falta soporte, obligación, periodo y política contable. El código no exporta un monto de provisión.
12. ¿Por qué no puntuar 46.653 inconsistencias del catálogo como urgentes? Son una contradicción sistemática. La conservo como contexto y limito las comparaciones de recepción; requiere dueño funcional.

## Caso prioritario verificable
{TOP[0]['explicacion_para_negocio']}
Buscar la orden en outputs/trazabilidad.json: contiene archivo, registro lógico, línea física final y valores originales. Verificar las facturas y su selección temporal antes de aceptar el desajuste. No atribuir intencionalidad ni irregularidad confirmada.

## Cambio de contexto
- Corte anterior: cambiar --corte; órdenes de fecha válida posterior quedan fuera, las inválidas se conservan como calidad. Los hashes de fuentes no cambian.
- Plazo de revisión 15 días: cambiar --dias-minimos 15; contrastar niveles, top100 y casos nuevos, sin reescribir la lógica.
- Estado histórico desconocido: --incluir-anuladas es sensibilidad, no reconstrucción de cuándo se anuló. Comparar resultados y documentar dependencia.
- Tasas oficiales disponibles: sería otro incremento; hoy no hay conversión y no inventaría tasas.

## Antes de la entrevista
Ejecutar pytest, reconstruir F000000002 y OC00000036/10 a mano y explicar el caso prioritario sin leer una respuesta memorizada. Mostrar controles y supuestos. No atribuirse validaciones manuales que no se hayan realizado personalmente.
'''
(DOC/'defensa.md').write_text(defensa,encoding='utf-8')

guion = f'''# Guion de cinco minutos

## 1. Qué revisar primero — 45 segundos
Mi objetivo es ordenar revisiones antes del cierre. La solución no calcula provisiones ni probabilidades. Procesé {numero(META['total_registros'])} registros y conservé {numero(META['ordenes'])} órdenes. El resultado distingue prioridad de calidad insuficiente. Los importes permanecen por moneda y las excepciones no desaparecen.

## 2. Integración confiable — 65 segundos
Concilié por posición: agregué recepciones y facturación antes del JOIN. Conservé 383.525 posiciones únicas. Excluí solo copias exactas identificables de posiciones y recepciones. Conservé repeticiones del detalle porque todas las cabeceras coinciden con sus líneas completas. Los movimientos se suman con signo por factura y cuenta. Identifiqué 168 cadenas incompletas que afectan 187 movimientos. Solo trasladé indicadores a las órdenes, sin repartir netos.

## 3. Reglas y evidencia — 65 segundos
La severidad refleja la evidencia principal; antigüedad y materialidad ordenan dentro de ella. No cuento dos veces cantidad e importe sobre pedido como dos problemas. El valor es nominal y relativo dentro de moneda. Los umbrales son supuestos operativos y comparé sensibilidad. Se ejecutaron {pruebas} pruebas con casos calculables y mutaciones futuras. Una segunda corrida reprodujo el CSV exactamente. Eso demuestra repetibilidad, no precisión predictiva.

## 4. Un caso para el responsable — 70 segundos
La orden {caso['id_orden']}, posición {caso['posicion_evidencia']}, muestra {numero(caso['cantidad_facturada_total'],2)} facturado frente a {numero(caso['cantidad_pedida_validada'],2)} pedido. Es evidencia para comprobar unidad, precio, condiciones y soporte; no una irregularidad confirmada. La explicación indica moneda y estado observado y la trazabilidad permite volver a los CSV. La conservación por clave evita que el desajuste sea consecuencia de un JOIN multiplicado.

## 5. Límites y siguiente incremento — 55 segundos
Los estados son del snapshot; recepción y detalle no tienen primera disponibilidad. La extracción contable es conservadora y la moneda se atribuye desde factura. No entrené ML porque no hay validación temporal defendible de etiquetas y variables. La sensibilidad muestra dependencia de supuestos. La ejecución recurrente sería el mismo comando con nuevo corte y revisión humana. IA asistió en código y documentos; validé mediante pruebas, conciliaciones y fuentes, y debo poder defender cada decisión.
'''
(DOC/'guion_presentacion.md').write_text(guion,encoding='utf-8')

WIDTH, HEIGHT = 1120, 630
NAVY, TEAL, GRAY = colors.HexColor('#102A43'), colors.HexColor('#087E8B'), colors.HexColor('#526477')


def par(c, text, x, y, width=1000, size=18, color=NAVY):
    style = ParagraphStyle('p',fontName='Helvetica',fontSize=size,leading=size*1.35,textColor=color,alignment=TA_LEFT)
    p = Paragraph(escape(text),style)
    _, h = p.wrap(width, HEIGHT)
    if y-h < 48:
        raise ValueError(f'Texto fuera de diapositiva: {text[:50]}')
    p.drawOn(c,x,y-h)
    return y-h


def pagina(c, n, title, subtitle=''):
    c.setFillColor(colors.white); c.rect(0,0,WIDTH,HEIGHT,fill=1,stroke=0)
    par(c,'OPERACIÓN CENTINELA  /  CIERRE SINTÉTICO',54,595,size=11,color=TEAL)
    par(c,title,54,554,size=31)
    if subtitle: par(c,subtitle,54,500,size=15,color=GRAY)
    c.setStrokeColor(colors.HexColor('#D8E2EC'));c.line(54,42,1066,42)
    c.setFont('Helvetica',10);c.setFillColor(GRAY)
    c.drawString(54,24,'Datos sintéticos · fuentes y parámetros: outputs/ejecucion.json')
    c.drawRightString(1066,24,f'{n} / 5')


pdf = DOC/'presentacion.pdf'
c = canvas.Canvas(str(pdf),pagesize=(WIDTH,HEIGHT))
c.setTitle('Operación Centinela — prioridades de revisión')
c.setAuthor('Nicolás Castañeda · asistencia de IA declarada')
pagina(c,1,'Qué operaciones revisar primero y por qué','Una cola explicable; no una estimación de provisiones ni una probabilidad.')
par(c,numero(META['niveles']['ALTA'])+' órdenes con prioridad alta',54,432,size=37,color=TEAL)
y=par(c,f"{numero(META['ordenes'])} órdenes conservadas · {numero(META['total_registros'])} registros originales",54,360,size=22)
y=par(c,'Primero: excesos comparables de facturación. Después: desajustes antiguos y problemas de evidencia.',54,y-33,width=970,size=22)
par(c,f"También se distinguen {numero(META['niveles']['DATOS_INSUFICIENTES'])} órdenes con datos insuficientes.",54,y-35,size=19,color=GRAY)
c.showPage()

pagina(c,2,'Conservar antes de interpretar','Posición para conciliar; orden para decidir; factura/cuenta para contabilidad.')
y=425
for texto in [
    '383.525 posiciones únicas: recepciones y facturas agregadas antes del LEFT JOIN.',
    '250 copias de posiciones y 300 de recepciones excluidas con controles; detalle de factura conservado.',
    '168 cadenas incompletas afectan 187 movimientos: no se completan con importes futuros.',
    'Indicadores contables llegan a la orden sin repartir netos entre posiciones.',
]:
    y=par(c,'• '+texto,54,y,width=1000,size=20)-24
par(c,f"Corrida completa: {tiempo:.2f} s · RSS pico observado: {rss:.2f} GiB · {pruebas} pruebas aprobadas",54,116,size=18,color=TEAL)
c.showPage()

pagina(c,3,'Una regla que puede explicarse','Severidad principal; edad pertinente y materialidad relativa dentro de cada moneda.')
par(c,'P = 30 S + 5 A + 5 M',54,430,size=34,color=TEAL)
y=355
for texto in [
    'S: máximo entre familias; cantidad e importe sobre pedido no cuentan dos veces.',
    'A: edad limitada a 90 días. M: percentil del valor nominal por moneda; no pérdida.',
    'Una centésima permanece como microdiferencia. Plazo inicial: 30 días, con sensibilidad 15/60.',
    'Empates: familias independientes, edad y luego identificador. CSV repetido byte a byte.',
]: y=par(c,'• '+texto,54,y,width=1000,size=20)-23
c.showPage()

pagina(c,4,f"Caso verificable: {caso['id_orden']} / {caso['posicion_evidencia']}",f"Moneda {caso['moneda']} · estado observado {caso['estado_orden_observado']} · no confirma una incidencia")
qpedido,qfact=Decimal(caso['cantidad_pedida_validada']),Decimal(caso['cantidad_facturada_total'])
for label,value,y,color in [('Pedido',qpedido,390,NAVY),('Facturado base',qfact,295,TEAL)]:
    par(c,label,54,y+50,size=18)
    c.setFillColor(color);c.rect(54,y-14,650*float(value/max(qpedido,qfact)),27,fill=1,stroke=0)
    par(c,numero(value,2),735,y+14,width=300,size=24,color=color)
y=par(c,f"Valor posición: {numero(caso['valor_posicion_validado'],2)} {caso['moneda']}. Facturado: {numero(caso['importe_facturado'],2)} {caso['moneda']}.",54,220,size=19)
par(c,'Acción: comprobar unidad, precio, impuestos y soporte. Registros originales e identificadores en trazabilidad.json.',54,y-29,width=990,size=20)
c.showPage()

pagina(c,5,'Qué puede defenderse y qué falta confirmar','Los controles prueban integración y repetibilidad; no impacto real en producción.')
y=427
for texto in [
    'Estados y cancelaciones sin historia; recepción y líneas sin primera disponibilidad.',
    'Moneda del asiento atribuida desde factura. Indicador de recepción requiere aclaración funcional.',
    'No ML ni precisión predictiva: etiquetas sin horizonte y sin disponibilidad temporal defendible.',
    'Repetir el comando con nuevo corte, controlar excepciones y mantener revisión humana.',
    'IA asistió en código y documentos; validación con fuentes, casos manuales y pruebas ejecutadas.',
]: y=par(c,'• '+texto,54,y,width=1000,size=19)-20
par(c,'Sensibilidad top100: '+resumen_sens,54,103,width=1000,size=13,color=GRAY)
c.showPage();c.save()
assert len(PdfReader(str(pdf)).pages)==5

# Notebook con una celda realmente ejecutada; no duplica la lógica del ranking.
codigo = '''from pathlib import Path
import csv, json
from collections import Counter
from decimal import Decimal

raiz = Path.cwd()
if not (raiz / 'outputs' / 'ejecucion.json').exists():
    raiz = raiz.parent
meta = json.loads((raiz / 'outputs' / 'ejecucion.json').read_text(encoding='utf-8'))
niveles = Counter()
primeras = []
with (raiz / 'outputs' / 'resultado_priorizacion.csv').open(encoding='utf-8', newline='') as archivo:
    lector = csv.DictReader(archivo)
    for n, fila in enumerate(lector, 1):
        assert Decimal('0') <= Decimal(fila['puntaje_prioridad']) <= Decimal('100')
        niveles[fila['nivel_prioridad']] += 1
        if len(primeras) < 5:
            primeras.append((fila['id_orden'], fila['puntaje_prioridad'], fila['razon_principal']))
assert n == meta['ordenes']
print('Ordenes:', n)
print('Niveles:', dict(niveles))
print('Primeras cinco:', primeras)
print('Tiempo medido:', meta['tiempos']['total_lectura_hasta_evidencia_s'])
print('RSS pico observado:', meta['rss_pico_observado_bytes'])
'''
captura=io.StringIO()
with contextlib.redirect_stdout(captura): exec(compile(codigo,'notebook','exec'),{})
nb=dict(nbformat=4,nbformat_minor=5,metadata=dict(kernelspec=dict(display_name='Python 3',language='python',name='python3'),
        language_info=dict(name='python',version=META['versiones']['python']),
        ejecucion='Celda ejecutada con CPython al construir la entrega; no se utilizó kernel Jupyter.'),cells=[
    dict(cell_type='markdown',id='introduccion',metadata={},source=['# Evidencia de Operación Centinela\n','Este notebook lee las salidas reales. La lógica ejecutable está en src/centinela. El puntaje no es probabilidad ni provisión.']),
    dict(cell_type='code',id='validar-salida',metadata={},execution_count=1,source=codigo.splitlines(keepends=True),
         outputs=[dict(output_type='stream',name='stdout',text=captura.getvalue().splitlines(keepends=True))]),
])
(ROOT/'notebooks'/'evidencia.ipynb').write_text(json.dumps(nb,ensure_ascii=False,indent=2),encoding='utf-8')

# QA visual: todas las diapositivas, más una representación del README.
visual=Path(__file__).parent
doc=pdfium.PdfDocument(str(pdf))
for i in range(len(doc)):
    doc[i].render(scale=1.1).to_pil().save(visual/f'diapositiva_{i+1}.png')
doc.close()
story=[];codeblock=False;code_lines=[]
body=ParagraphStyle('body',fontName='Helvetica',fontSize=10,leading=13,spaceAfter=5)
heading=ParagraphStyle('head',parent=body,fontName='Helvetica-Bold',fontSize=12,leading=15,spaceBefore=7)
for linea in readme.splitlines():
    if linea.startswith('```'):
        if codeblock:
            story.append(Preformatted('\n'.join(code_lines),ParagraphStyle('code',fontName='Courier',fontSize=7.5,leading=10)))
            code_lines=[]
        codeblock=not codeblock;continue
    if codeblock: code_lines.append(linea);continue
    if not linea.strip(): continue
    limpio=re.sub(r'`([^`]+)`',r'\1',linea.lstrip('# '))
    limpio=re.sub(r'\*\*([^*]+)\*\*',r'\1',limpio)
    story.append(Paragraph(escape(limpio),heading if linea.startswith('#') else body))
SimpleDocTemplate(str(visual/'README_revision.pdf'),pagesize=A4,leftMargin=45,rightMargin=45,topMargin=40,bottomMargin=40).build(story)
paginas=len(PdfReader(str(visual/'README_revision.pdf')).pages)
if paginas>3: raise ValueError(f'README excede tres páginas equivalentes: {paginas}')
doc=pdfium.PdfDocument(str(visual/'README_revision.pdf'))
for i in range(len(doc)):
    doc[i].render(scale=1.2).to_pil().save(visual/f'readme_{i+1}.png')
doc.close()
print(json.dumps(dict(paginas_presentacion=5,paginas_readme=paginas,palabras_readme=len(readme.split()),notebook_ejecutado=True),ensure_ascii=False))
