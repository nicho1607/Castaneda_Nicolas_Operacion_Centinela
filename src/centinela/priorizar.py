"""Consolidación y reglas de revisión; ningún puntaje es una probabilidad."""

from decimal import Decimal

import pandas as pd


RAZONES = {
    'EXCESO_FACTURADO': ('Contrastar cantidades, unidad, precio, impuestos y soporte de factura contra la posición.', 120),
    'RECEPCION_NEGATIVA': ('Revisar soporte de devolución o corrección; no interpretar el neto negativo como pendiente físico.', 110),
    'FECHA_ORDEN_NO_UTILIZABLE': ('Corregir la fecha contra el documento original antes de interpretar antigüedad.', 100),
    'FECHA_ENTREGA_NO_UTILIZABLE': ('Verificar la entrega prevista contra el documento original antes de interpretar vencimiento.', 98),
    'VALORES_NO_UTILIZABLES': ('Comprobar cantidades, precio y valor declarado de la posición.', 95),
    'CADENA_CONTABLE_INCOMPLETA': ('Revisar las referencias y extracciones contables; no completar la cadena con importes futuros.', 80),
    'EXCEPCION_CONTABLE': ('Revisar la cuenta y el contexto de la factura antes de usar su neto.', 79),
    'RECIBIDO_NO_CUBIERTO_ANTIGUO': ('Comprobar facturas no asignadas, anulaciones, documentos futuros y aceptación del bien o servicio.', 70),
    'FACTURADO_SOBRE_RECIBIDO_VENCIDO': ('Contrastar recepción, unidad y condiciones de anticipo o facturación parcial.', 60),
    'PENDIENTE_RECEPCION_VENCIDO': ('Confirmar entrega, vigencia de la orden y actualización de la fecha prevista.', 40),
    'MICRODIFERENCIA': ('Revisar redondeo y unidad; se conserva la diferencia de una centésima sin elevarla automáticamente.', 30),
    'PROVEEDOR_SIN_MAESTRO': ('Verificar el identificador de proveedor contra el maestro y los documentos de compra.', 20),
    'DATOS_INSUFICIENTES': ('Resolver la cobertura funcional antes de concluir ausencia de riesgo.', 0),
    'SIN_ALERTA_OBSERVADA': ('Mantener los controles habituales; no equivale a probabilidad de incidencia cero.', 0),
}


def construir_ranking(con, corte, fecha_generacion, dias_minimos=30):
    if dias_minimos < 1:
        raise ValueError('dias_minimos debe ser positivo')
    con.execute("""
        CREATE OR REPLACE TEMP TABLE evaluacion_posiciones AS
        WITH familias AS (
            SELECT *,
                CASE WHEN COALESCE(brecha_facturado_pedido > 0.01, FALSE)
                       OR COALESCE(brecha_importe_facturado > 0.01, FALSE)
                     THEN 3
                     WHEN COALESCE(facturado_superior_pedido, FALSE)
                       OR COALESCE(importe_facturado_superior_posicion, FALSE)
                     THEN 1 ELSE 0 END AS f_exceso,
                CASE WHEN recibido_no_cubierto_factura_base
                       AND estado_orden_observado IN ('ABIERTA', 'CERRADA')
                       AND tipo_cuenta = 'GASTO'
                       AND DATE_DIFF('day', ultima_recepcion, CAST(? AS DATE)) >= ?
                     THEN 2 ELSE 0 END AS f_recibido,
                CASE WHEN facturado_superior_recibido
                       AND estado_orden_observado IN ('ABIERTA', 'CERRADA')
                       AND dias_desde_entrega_prevista >= ?
                     THEN 2 ELSE 0 END AS f_facturado_recibido,
                CASE WHEN recepcion_pendiente_vencida
                       AND dias_desde_entrega_prevista >= ?
                     THEN 1 ELSE 0 END AS f_entrega,
                CASE WHEN recepcion_negativa OR fecha_orden_no_utilizable
                       OR fecha_entrega_no_utilizable OR valores_no_utilizables
                     THEN 2 ELSE 0 END AS f_calidad
            FROM senales_posicion
        ), razones AS (
            SELECT *, GREATEST(f_exceso, f_recibido, f_facturado_recibido,
                               f_entrega, f_calidad) AS severidad_posicion,
                CASE
                    WHEN f_exceso = 3 THEN 'EXCESO_FACTURADO'
                    WHEN recepcion_negativa THEN 'RECEPCION_NEGATIVA'
                    WHEN fecha_orden_no_utilizable THEN 'FECHA_ORDEN_NO_UTILIZABLE'
                    WHEN fecha_entrega_no_utilizable THEN 'FECHA_ENTREGA_NO_UTILIZABLE'
                    WHEN valores_no_utilizables THEN 'VALORES_NO_UTILIZABLES'
                    WHEN f_recibido = 2 THEN 'RECIBIDO_NO_CUBIERTO_ANTIGUO'
                    WHEN f_facturado_recibido = 2 THEN 'FACTURADO_SOBRE_RECIBIDO_VENCIDO'
                    WHEN f_entrega = 1 THEN 'PENDIENTE_RECEPCION_VENCIDO'
                    WHEN f_exceso = 1 THEN 'MICRODIFERENCIA'
                    ELSE 'SIN_ALERTA_OBSERVADA'
                END AS razon_posicion
            FROM familias
        )
        SELECT *,
            CASE razon_posicion
                WHEN 'RECIBIDO_NO_CUBIERTO_ANTIGUO' THEN DATE_DIFF('day', ultima_recepcion, CAST(? AS DATE))
                WHEN 'FACTURADO_SOBRE_RECIBIDO_VENCIDO' THEN dias_desde_entrega_prevista
                WHEN 'PENDIENTE_RECEPCION_VENCIDO' THEN dias_desde_entrega_prevista
                ELSE antiguedad_orden_dias
            END AS edad_senal_dias
        FROM razones
    """, [corte, dias_minimos, dias_minimos, dias_minimos, corte])

    # Cada posición aporta su valor una vez, aunque active varias familias.
    con.execute("""
        CREATE OR REPLACE TEMP TABLE resumen_posiciones_orden AS
        SELECT orden_clave AS id_orden,
            COUNT(*) AS posiciones,
            COUNT(*) FILTER (WHERE severidad_posicion > 0) AS posiciones_con_senal,
            MAX(severidad_posicion) AS severidad_posiciones,
            COUNT(*) FILTER (WHERE recepcion_evaluable OR facturacion_evaluable) AS posiciones_evaluables,
            COUNT(*) FILTER (WHERE recepcion_contexto_incierto) AS posiciones_contexto_incierto,
            COUNT(*) FILTER (WHERE fecha_orden_no_utilizable) AS posiciones_fecha_no_utilizable,
            COUNT(*) FILTER (WHERE recibido_no_cubierto_factura_base) AS posiciones_recibidas_no_cubiertas,
            COUNT(*) FILTER (WHERE recepcion_pendiente_vencida) AS posiciones_pendientes_vencidas,
            MAX(f_exceso) AS f_exceso, MAX(f_recibido) AS f_recibido,
            MAX(f_facturado_recibido) AS f_facturado_recibido,
            MAX(f_entrega) AS f_entrega, MAX(f_calidad) AS f_calidad,
            SUM(CASE WHEN severidad_posicion > 0 AND NOT valores_no_utilizables
                      AND NOT fecha_orden_no_utilizable THEN valor_posicion_validado END) AS valor_posiciones_revision,
            SUM(CASE WHEN tiene_factura_base THEN importe_facturado END) AS facturacion_asignada
        FROM evaluacion_posiciones GROUP BY orden_clave
    """)
    # Prioridad de razón fija; no depende del orden de lectura del CSV.
    prioridades = 'CASE razon_posicion ' + ' '.join(
        f"WHEN '{k}' THEN {v[1]}" for k, v in RAZONES.items()
    ) + ' ELSE 0 END'
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE posicion_representativa AS
        SELECT * EXCLUDE (numero)
        FROM (
            SELECT orden_clave AS id_orden, posicion_clave AS posicion_evidencia,
                razon_posicion, severidad_posicion, edad_senal_dias,
                cantidad_pedida_validada, cantidad_neta, cantidad_facturada_total,
                valor_posicion_validado, importe_facturado,
                brecha_facturado_pedido, brecha_importe_facturado,
                ROW_NUMBER() OVER (PARTITION BY orden_clave ORDER BY
                    severidad_posicion DESC, {prioridades} DESC,
                    edad_senal_dias DESC NULLS LAST,
                    valor_posicion_validado DESC NULLS LAST, posicion_clave) AS numero
            FROM evaluacion_posiciones
        ) AS ordenadas WHERE numero = 1
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE fuente_orden AS
        WITH base AS (
            SELECT TRIM(o.id_orden) AS id_orden, o.moneda, o.estado_orden AS estado_orden_observado,
                o.id_proveedor, o.id_usuario_solicitante, o.sociedad,
                r.* EXCLUDE (id_orden), p.* EXCLUDE (id_orden),
                c.* EXCLUDE (id_orden),
                NOT EXISTS (SELECT 1 FROM proveedores AS v
                            WHERE TRIM(v.id_proveedor) = TRIM(o.id_proveedor)) AS proveedor_sin_maestro,
                CASE WHEN TRY_CAST(o.fecha_orden AS DATE) <= CAST(? AS DATE)
                     THEN DATE_DIFF('day', TRY_CAST(o.fecha_orden AS DATE), CAST(? AS DATE)) END AS edad_orden_dias,
                GREATEST(COALESCE(r.severidad_posiciones, 0),
                         CASE WHEN c.facturas_con_excepcion_contable > 0 THEN 2 ELSE 0 END,
                         CASE WHEN NOT EXISTS (SELECT 1 FROM proveedores AS v
                              WHERE TRIM(v.id_proveedor) = TRIM(o.id_proveedor)) THEN 1 ELSE 0 END) AS severidad
            FROM ordenes_compra AS o
            LEFT JOIN resumen_posiciones_orden AS r ON TRIM(o.id_orden) = r.id_orden
            LEFT JOIN posicion_representativa AS p ON TRIM(o.id_orden) = p.id_orden
            LEFT JOIN senales_contables_orden AS c ON TRIM(o.id_orden) = c.id_orden
            WHERE TRY_CAST(o.fecha_orden AS DATE) <= CAST(? AS DATE)
               OR TRY_CAST(o.fecha_orden AS DATE) IS NULL
        ), motivos AS (
            SELECT *,
                CASE
                    WHEN severidad_posicion = severidad AND severidad >= 2
                         AND razon_posicion IN ('EXCESO_FACTURADO', 'RECEPCION_NEGATIVA',
                             'FECHA_ORDEN_NO_UTILIZABLE', 'FECHA_ENTREGA_NO_UTILIZABLE', 'VALORES_NO_UTILIZABLES') THEN razon_posicion
                    WHEN facturas_con_cadena_incompleta > 0 THEN 'CADENA_CONTABLE_INCOMPLETA'
                    WHEN facturas_con_excepcion_contable > 0 THEN 'EXCEPCION_CONTABLE'
                    WHEN COALESCE(severidad_posicion, 0) > 0 THEN razon_posicion
                    WHEN proveedor_sin_maestro THEN 'PROVEEDOR_SIN_MAESTRO'
                    WHEN COALESCE(posiciones_evaluables, 0) = 0 THEN 'DATOS_INSUFICIENTES'
                    ELSE 'SIN_ALERTA_OBSERVADA'
                END AS razon_principal,
                (CASE WHEN COALESCE(f_exceso, 0) > 0 THEN 1 ELSE 0 END
                 + CASE WHEN COALESCE(f_recibido, 0) > 0 OR COALESCE(f_facturado_recibido, 0) > 0 THEN 1 ELSE 0 END
                 + CASE WHEN COALESCE(f_entrega, 0) > 0 THEN 1 ELSE 0 END
                 + CASE WHEN COALESCE(f_calidad, 0) > 0 OR proveedor_sin_maestro THEN 1 ELSE 0 END
                 + CASE WHEN facturas_con_excepcion_contable > 0 THEN 1 ELSE 0 END) AS familias_independientes
            FROM base
        )
        SELECT *,
            CASE WHEN razon_principal IN ('CADENA_CONTABLE_INCOMPLETA','EXCEPCION_CONTABLE') THEN edad_orden_dias
                 ELSE COALESCE(edad_senal_dias, edad_orden_dias) END AS edad_priorizacion_dias,
            CASE WHEN valor_posiciones_revision > 0 THEN valor_posiciones_revision
                 WHEN razon_principal IN ('CADENA_CONTABLE_INCOMPLETA','EXCEPCION_CONTABLE') THEN facturacion_asignada
            END AS materialidad_nominal
        FROM motivos
    """, [corte, corte, corte])
    con.execute("""
        CREATE OR REPLACE TEMP TABLE ranking_interno AS
        WITH percentiles AS (
            SELECT id_orden,
                PERCENT_RANK() OVER (PARTITION BY moneda ORDER BY materialidad_nominal) AS materialidad_relativa
            FROM fuente_orden WHERE severidad > 0 AND materialidad_nominal > 0
              AND moneda IN ('COP', 'USD', 'EUR')
        )
        SELECT f.*, COALESCE(p.materialidad_relativa, 0) AS materialidad_relativa,
            CASE WHEN severidad = 0 THEN 0.0 ELSE
                ROUND(30 * severidad
                      + 5 * LEAST(GREATEST(COALESCE(edad_priorizacion_dias, 0), 0) / 90.0, 1.0)
                      + 5 * COALESCE(p.materialidad_relativa, 0), 2)
            END AS puntaje_prioridad,
            CASE WHEN severidad = 3 THEN 'ALTA' WHEN severidad = 2 THEN 'MEDIA'
                 WHEN severidad = 1 THEN 'BAJA'
                 WHEN razon_principal = 'DATOS_INSUFICIENTES' THEN 'DATOS_INSUFICIENTES'
                 ELSE 'SIN_ALERTA_OBSERVADA' END AS nivel_prioridad
        FROM fuente_orden AS f LEFT JOIN percentiles AS p USING (id_orden)
        ORDER BY puntaje_prioridad DESC, familias_independientes DESC,
                 edad_priorizacion_dias DESC NULLS LAST, id_orden
    """)
    result = con.execute('SELECT * FROM ranking_interno')
    columnas = [x[0] for x in result.description]
    interno = pd.DataFrame(result.fetchall(), columns=columnas)
    if interno.id_orden.duplicated().any() or not interno.puntaje_prioridad.between(0, 100).all():
        raise ValueError('Ranking fuera de contrato')
    esperado = con.execute('SELECT COUNT(*) FROM ordenes_compra WHERE TRY_CAST(fecha_orden AS DATE)<=? OR TRY_CAST(fecha_orden AS DATE) IS NULL', [corte]).fetchall()[0][0]
    if len(interno) != esperado:
        raise ValueError('Se perdió el universo de órdenes')
    interno['explicacion_para_negocio'] = [explicar(r, corte) for r in interno.to_dict('records')]
    interno['fecha_generacion'] = fecha_generacion
    final = interno[['id_orden', 'puntaje_prioridad', 'nivel_prioridad', 'razon_principal',
                     'explicacion_para_negocio', 'fecha_generacion']].copy()
    return final, interno


def mostrar(valor):
    if valor is None or pd.isna(valor):
        return 'no disponible'
    return format(valor, 'f') if isinstance(valor, Decimal) else str(valor)


def explicar(r, corte):
    razon = r['razon_principal']
    partes = [f"Corte {corte}; moneda {r['moneda']}; estado observado {r['estado_orden_observado']}."]
    if razon in ('CADENA_CONTABLE_INCOMPLETA', 'EXCEPCION_CONTABLE'):
        partes.append(f"{r['facturas_con_excepcion_contable']} factura(s) vinculada(s) con excepción contable; no se distribuyen netos a posiciones.")
    elif razon == 'PROVEEDOR_SIN_MAESTRO':
        partes.append(f"Proveedor {r['id_proveedor']} sin correspondencia en maestro.")
    elif razon not in ('SIN_ALERTA_OBSERVADA', 'DATOS_INSUFICIENTES'):
        partes.append(f"Posición {mostrar(r['posicion_evidencia'])}: pedida={mostrar(r['cantidad_pedida_validada'])}, recibida neta={mostrar(r['cantidad_neta'])}, facturada base={mostrar(r['cantidad_facturada_total'])}; valor posición={mostrar(r['valor_posicion_validado'])}, facturado={mostrar(r['importe_facturado'])}.")
    partes.append(RAZONES[razon][0])
    contexto = r.get('posiciones_contexto_incierto')
    if contexto is not None and pd.notna(contexto) and contexto > 0:
        partes.append('Existe contexto de recepción por aclarar en el catálogo.')
    partes.append('Base condicionada por estados observados y disponibilidad técnica; no es una provisión ni probabilidad.')
    return ' '.join(partes)
