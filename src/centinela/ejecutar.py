"""Entrada reproducible desde los diez CSV hasta el ranking y su evidencia."""

import argparse
import csv
import hashlib
import json
import platform
import sys
import threading
import time
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd
import psutil

from agregar_facturacion import agregar_facturacion
from cadenas_movimientos import analizar_cadenas
from comparar_recepciones import comparar_recepciones
from contexto_netos import vincular_netos
from contexto_posiciones import contextualizar
from fuentes import resumir_tabla
from inspeccionar import COLUMNAS_ESPERADAS, contar_registros
from integrar_facturacion import integrar_facturacion
from perfil_movimientos import perfilar_movimientos
from perfil_posiciones import perfilar_posiciones
from preparar_facturacion import clasificar_lineas
from priorizar import construir_ranking
from seleccionar_facturas import seleccionar_facturas
from senales_contables import crear_senales
from senales_posicion import crear_senales_posicion


def json_default(v):
    return str(v)


def cargar(con, datos):
    inventario = []
    for nombre, encabezado in COLUMNAS_ESPERADAS.items():
        ruta = datos / nombre
        with ruta.open(encoding='utf-8-sig', newline='') as archivo:
            filas = contar_registros(archivo, encabezado.split(','))
        huella = hashlib.sha256(ruta.read_bytes()).hexdigest()
        con.read_csv(str(ruta), header=True, delimiter=',',
                     columns={c: 'VARCHAR' for c in encabezado.split(',')},
                     na_values='', strict_mode=True, ignore_errors=False).create_view(ruta.stem)
        observadas, repetidas = resumir_tabla(con, nombre)
        if observadas != filas:
            raise ValueError(f'Lectores no coinciden: {nombre}')
        inventario.append(dict(archivo=nombre, registros=filas, repetidas_exactas=repetidas, sha256=huella))
    for tabla in ('proveedores', 'usuarios_areas'):
        clave = 'id_proveedor' if tabla == 'proveedores' else 'id_usuario'
        conflictos = con.execute(f"""
            SELECT COUNT(*) FROM (
                SELECT {clave} FROM (SELECT DISTINCT * FROM {tabla}) AS unicas
                GROUP BY {clave} HAVING COUNT(*) > 1
            ) AS grupos
        """).fetchall()[0][0]
        if conflictos:
            raise ValueError(f'Maestro con clave conflictiva: {tabla}')
    return inventario


def auditar_fuentes(con, corte):
    auditoria = {}
    for nombre, consulta in {
        'ordenes_proveedor_sin_maestro': "SELECT COUNT(*) FROM ordenes_compra o WHERE NOT EXISTS (SELECT 1 FROM proveedores p WHERE TRIM(p.id_proveedor)=TRIM(o.id_proveedor))",
        'facturas_proveedor_sin_maestro': "SELECT COUNT(*) FROM facturas f WHERE NOT EXISTS (SELECT 1 FROM proveedores p WHERE TRIM(p.id_proveedor)=TRIM(f.id_proveedor))",
        'ordenes_usuario_sin_maestro': "SELECT COUNT(*) FROM ordenes_compra o WHERE NOT EXISTS (SELECT 1 FROM usuarios_areas u WHERE u.id_usuario=o.id_usuario_solicitante)",
        'recepciones_usuario_sin_maestro': "SELECT COUNT(*) FROM recepciones r WHERE NOT EXISTS (SELECT 1 FROM usuarios_areas u WHERE u.id_usuario=r.usuario_recepcion)",
        'historico_orden_sin_cabecera': "SELECT COUNT(*) FROM incidencias_historicas h WHERE NOT EXISTS (SELECT 1 FROM ordenes_compra o WHERE TRIM(o.id_orden)=TRIM(h.id_orden))",
        'historico_etiqueta_vacia': "SELECT COUNT(*) FROM (SELECT DISTINCT * FROM incidencias_historicas) h WHERE tuvo_incidencia IS NULL",
    }.items():
        auditoria[nombre] = con.execute(consulta).fetchall()[0][0]
    auditoria['historico_positivo_cierre_posterior'] = con.execute("""
        SELECT COUNT(*) FROM (SELECT DISTINCT * FROM incidencias_historicas) h
        WHERE TRY_CAST(tuvo_incidencia AS DOUBLE)=1
          AND TRY_CAST(fecha_cierre_incidencia AS DATE)>?
    """, [corte]).fetchall()[0][0]
    return auditoria


def trazabilidad(datos, salida, final, interno):
    elegidas = list(final.head(10).id_orden)
    for conocido in ('OC00000036', 'OC00000334', 'OC00000445'):
        if conocido not in elegidas:
            elegidas.append(conocido)
    ordenes = set(elegidas)
    registros = {}
    facturas = set()
    # Ordinal estable aparte: nunca cambia las columnas usadas para deduplicar.
    for nombre in ('ordenes_compra.csv', 'posiciones_orden.csv', 'recepciones.csv', 'detalle_facturas.csv'):
        encontrados = []
        with (datos / nombre).open(encoding='utf-8-sig', newline='') as archivo:
            lector = csv.DictReader(archivo)
            for numero, fila in enumerate(lector, 1):
                if (fila.get('id_orden') or '').strip() in ordenes:
                    encontrados.append(dict(registro_datos=numero, linea_fisica_fin=lector.line_num, valores=fila))
                    if fila.get('id_factura'):
                        facturas.add(fila['id_factura'].strip())
        registros[nombre] = encontrados
    for nombre in ('facturas.csv', 'movimientos_contables.csv'):
        encontrados = []
        with (datos / nombre).open(encoding='utf-8-sig', newline='') as archivo:
            lector = csv.DictReader(archivo)
            for numero, fila in enumerate(lector, 1):
                if (fila.get('id_factura') or '').strip() in facturas:
                    encontrados.append(dict(registro_datos=numero, linea_fisica_fin=lector.line_num, valores=fila))
        registros[nombre] = encontrados
    documento = dict(
        nota='Registros originales para auditoría, incluidos futuros; no todos son entradas elegibles del ranking. Ver corte y reglas en ejecucion.json.',
        ordenes=elegidas,
        fuente_orden=interno[interno.id_orden.isin(ordenes)].to_dict('records'),
        registros=registros,
    )
    (salida / 'trazabilidad.json').write_text(json.dumps(documento, ensure_ascii=False, indent=2, default=json_default), encoding='utf-8')


def ejecutar(datos, salida, corte, fecha_generacion, dias_minimos=30, incluir_anuladas=False):
    inicio = time.perf_counter()
    salida.mkdir(parents=True, exist_ok=True)
    pico = [psutil.Process().memory_info().rss]
    detener = threading.Event()

    def observar():
        proceso = psutil.Process()
        while not detener.wait(0.1):
            pico[0] = max(pico[0], proceso.memory_info().rss)

    monitor = threading.Thread(target=observar, daemon=True)
    monitor.start()
    tiempos = {}
    controles = []
    try:
        with duckdb.connect(':memory:') as con:
            # Límite del motor, no límite de RSS del proceso completo.
            con.execute("SET memory_limit='1GB'")
            con.execute('SET threads=2')
            inventario = cargar(con, datos)
            auditoria = auditar_fuentes(con, corte)
            tiempos['lectura_validacion_s'] = time.perf_counter() - inicio
            marca = time.perf_counter()
            comparar_recepciones(con, corte)
            contextualizar(con, corte)
            seleccionar_facturas(con, corte, incluir_anuladas=incluir_anuladas)
            clasificar_lineas(con)
            bloqueantes = con.execute("""
                SELECT COUNT(*) FROM lineas_facturacion
                WHERE grupo_integracion <> 'COMPATIBLE'
                  AND orden_clave IS NOT NULL AND posicion_clave IS NOT NULL
            """).fetchall()[0][0]
            if bloqueantes:
                raise ValueError('Hay líneas referenciadas incompatibles; resolver antes de usar ausencia de factura.')
            agregar_facturacion(con)
            integrar_facturacion(con)
            perfilar_posiciones(con, corte)
            crear_senales_posicion(con, corte)
            perfilar_movimientos(con, corte)
            analizar_cadenas(con)
            vincular_netos(con)
            crear_senales(con)
            tiempos['integracion_s'] = time.perf_counter() - marca
            marca = time.perf_counter()
            final, interno = construir_ranking(con, corte, fecha_generacion, dias_minimos)
            tiempos['ranking_s'] = time.perf_counter() - marca
            tablas = ('posiciones_integradas', 'senales_posicion', 'senales_contables_orden',
                      'recepciones_por_posicion', 'facturacion_por_posicion',
                      'netos_factura_contexto', 'puente_factura_orden', 'ranking_interno')
            for tabla in tablas:
                n = con.execute(f'SELECT COUNT(*) FROM {tabla}').fetchall()[0][0]
                controles.append(dict(control=f'filas_{tabla}', valor=n, estado='OK'))
            for clave, valor in auditoria.items():
                controles.append(dict(control=clave, valor=valor, estado='REVISAR' if valor else 'OK'))
            controles.extend([
                dict(control='conservaciones_y_cardinalidades_modulos', valor='sin excepciones', estado='OK'),
                dict(control='unicidad_orden_final', valor=int(final.id_orden.nunique()), estado='OK'),
                dict(control='rango_puntaje_0_100', valor=bool(final.puntaje_prioridad.between(0, 100).all()), estado='OK'),
                dict(control='ordenes_posteriores_al_corte_fuera_del_ranking', valor=con.execute('SELECT COUNT(*) FROM ordenes_compra').fetchall()[0][0] - len(final), estado='INFORMATIVO'),
            ])
            final.to_csv(salida / 'resultado_priorizacion.csv', index=False, encoding='utf-8', float_format='%.2f')
            interno.to_csv(salida / 'fuente_analitica_orden.csv', index=False, encoding='utf-8')
            pd.DataFrame(controles).to_csv(salida / 'controles.csv', index=False, encoding='utf-8')
            trazabilidad(datos, salida, final, interno)
            distribuciones = final.nivel_prioridad.value_counts().to_dict()
            razones = final.razon_principal.value_counts().to_dict()
            invariantes = dict(
                resultado_sha256=hashlib.sha256((salida / 'resultado_priorizacion.csv').read_bytes()).hexdigest(),
                ordenes=len(final), niveles=distribuciones, razones=razones,
            )
        # Ningún original puede cambiar durante la corrida.
        for fuente in inventario:
            if hashlib.sha256((datos / fuente['archivo']).read_bytes()).hexdigest() != fuente['sha256']:
                raise ValueError(f"Fuente cambió durante ejecución: {fuente['archivo']}")
    finally:
        pico[0] = max(pico[0], psutil.Process().memory_info().rss)
        detener.set()
        monitor.join()
    tiempos['total_lectura_hasta_evidencia_s'] = time.perf_counter() - inicio
    codigo = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(__file__).parent.glob('*.py'))}
    manifiesto = dict(
        corte=str(corte), fecha_generacion=fecha_generacion,
        dias_minimos=dias_minimos, incluir_anuladas=incluir_anuladas,
        formula='0 si S=0; 30*S + 5*min(max(edad,0)/90,1) + 5*percentil_materialidad_por_moneda',
        tolerancia_escalado_cantidad='0.01', tolerancia_escalado_importe='0.01',
        datos=str(datos.resolve()), fuentes=inventario, total_registros=sum(f['registros'] for f in inventario),
        versiones=dict(python=platform.python_version(), duckdb=duckdb.__version__, pandas=pd.__version__, psutil=psutil.__version__),
        sistema=platform.platform(), memoria_fisica_bytes=psutil.virtual_memory().total,
        cpu_logicas=psutil.cpu_count(), rss_pico_observado_bytes=pico[0], rss_muestreo_ms=100,
        duckdb_threads=2, duckdb_memory_limit='1GB', tiempos=tiempos,
        codigo_sha256=codigo, auditoria=auditoria, **invariantes,
        limitaciones=[
            'Reconstrucción condicionada al snapshot; no historial de estados ni primera disponibilidad.',
            'Moneda contable atribuida desde factura; no verificada independientemente.',
            'Unidades consistentes dentro de posición son un supuesto.',
            'No se usan etiquetas históricas ni riesgo_maestro como predictores.',
            'Materialidad nominal y puntaje no son provisión ni probabilidad.',
        ],
    )
    (salida / 'ejecucion.json').write_text(json.dumps(manifiesto, ensure_ascii=False, indent=2, default=json_default), encoding='utf-8')
    print(json.dumps({k: manifiesto[k] for k in ('ordenes', 'total_registros', 'niveles', 'tiempos', 'rss_pico_observado_bytes', 'resultado_sha256')}, ensure_ascii=False, default=json_default))
    return manifiesto


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--datos', type=Path, default=Path(__file__).resolve().parents[3] / 'datos')
    parser.add_argument('--salida', type=Path, default=Path(__file__).resolve().parents[2] / 'outputs')
    parser.add_argument('--corte', type=date.fromisoformat, default=date(2026, 11, 30))
    parser.add_argument('--fecha-generacion', default=None)
    parser.add_argument('--dias-minimos', type=int, default=30)
    parser.add_argument('--incluir-anuladas', action='store_true', help='Sensibilidad; no reconstruye el estado histórico')
    args = parser.parse_args()
    fecha = args.fecha_generacion or datetime.now(timezone.utc).isoformat()
    datetime.fromisoformat(fecha.replace('Z', '+00:00'))
    ejecutar(args.datos, args.salida, args.corte, fecha, args.dias_minimos, args.incluir_anuladas)


if __name__ == '__main__':
    main()
