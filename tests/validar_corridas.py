"""Verifica la entrega sobre los originales; no forma parte de pytest rápido."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd


def main():
    proyecto = Path(__file__).resolve().parents[1]
    salida = proyecto / 'outputs'
    base_meta = json.loads((salida / 'ejecucion.json').read_text(encoding='utf-8'))
    contrato = ['id_orden','puntaje_prioridad','nivel_prioridad','razon_principal',
                'explicacion_para_negocio','fecha_generacion']
    csv_base = salida / 'resultado_priorizacion.csv'
    base = pd.read_csv(csv_base)
    assert list(base.columns) == contrato
    assert base.id_orden.is_unique and len(base) == base_meta['ordenes']
    assert base.puntaje_prioridad.between(0,100).all()
    assert base[contrato].notna().all().all()
    assert (base.explicacion_para_negocio.str.len() > 50).all()
    moneda = pd.read_csv(salida / 'fuente_analitica_orden.csv', usecols=['id_orden','moneda']).set_index('id_orden').moneda
    env = dict(os.environ, PYTHONUTF8='1')
    pruebas = subprocess.run([sys.executable,'-B','-m','pytest','-q'], cwd=proyecto,
                             capture_output=True, text=True, encoding='utf-8', env=env)
    (salida / 'pruebas.txt').write_text(pruebas.stdout + pruebas.stderr, encoding='utf-8')
    if pruebas.returncode:
        raise RuntimeError(pruebas.stdout + pruebas.stderr)
    informe = dict(contrato_csv='OK', pruebas=pruebas.stdout.strip(), escenarios={})
    temporal = salida / '_validacion'
    temporal.mkdir(exist_ok=True)
    for nombre, extra in [
        ('repeticion', []), ('dias_15', ['--dias-minimos','15']),
        ('dias_60', ['--dias-minimos','60']), ('anuladas_incluidas', ['--incluir-anuladas']),
    ]:
        with tempfile.TemporaryDirectory(prefix='centinela_', dir=temporal) as carpeta:
            destino = Path(carpeta).resolve()
            if not destino.is_relative_to(temporal.resolve()):
                raise ValueError('Carpeta temporal fuera del destino autorizado')
            comando = [sys.executable,'-B', str(proyecto/'src'/'centinela'/'ejecutar.py'),
                       '--datos',base_meta['datos'],'--salida',str(destino),
                       '--corte',base_meta['corte'],'--fecha-generacion',base_meta['fecha_generacion']]
            print(f'Ejecutando {nombre}...', flush=True)
            resultado = subprocess.run(comando + extra, cwd=proyecto, capture_output=True,
                                       text=True, encoding='utf-8', env=env)
            if resultado.returncode:
                raise RuntimeError(resultado.stdout + resultado.stderr)
            meta = json.loads((destino/'ejecucion.json').read_text(encoding='utf-8'))
            alterno = pd.read_csv(destino/'resultado_priorizacion.csv', usecols=['id_orden','puntaje_prioridad','nivel_prioridad','razon_principal'])
            assert set(alterno.id_orden) == set(base.id_orden)
            assert meta['fuentes'] == base_meta['fuentes']
            resumen = dict(niveles=meta['niveles'], razones=meta['razones'],
                           tiempos=meta['tiempos'], rss_pico_observado_bytes=meta['rss_pico_observado_bytes'],
                           resultado_sha256=meta['resultado_sha256'], top_k={})
            for k in (50,100,200):
                a, b = set(base.head(k).id_orden), set(alterno.head(k).id_orden)
                resumen['top_k'][str(k)] = dict(comunes=len(a & b), jaccard=len(a & b)/len(a | b))
            resumen['top100_por_moneda'] = {}
            for divisa in ('COP','USD','EUR'):
                a = set(base[base.id_orden.map(moneda)==divisa].head(100).id_orden)
                b = set(alterno[alterno.id_orden.map(moneda)==divisa].head(100).id_orden)
                resumen['top100_por_moneda'][divisa] = len(a & b)
            if nombre == 'repeticion':
                assert meta['resultado_sha256'] == base_meta['resultado_sha256']
                resumen['igualdad_byte_a_byte'] = True
            informe['escenarios'][nombre] = resumen
    (salida/'validacion_final.json').write_text(json.dumps(informe,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(informe,ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
