"""Construye ZIP por lista permitida y prueba su ejecución tras extraerlo."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def main():
    raiz = Path(__file__).resolve().parents[1]
    salida = raiz/'outputs'
    meta = json.loads((salida/'ejecucion.json').read_text(encoding='utf-8'))
    validacion = json.loads((salida/'validacion_final.json').read_text(encoding='utf-8'))
    if not validacion['escenarios']['repeticion']['igualdad_byte_a_byte']:
        raise ValueError('Falta repetibilidad verificada')
    for nombre, huella in meta['codigo_sha256'].items():
        if hashlib.sha256((raiz/'src'/'centinela'/nombre).read_bytes()).hexdigest() != huella:
            raise ValueError(f'Código cambió después de generar resultados: {nombre}')
    archivos = [raiz/n for n in ('README.md','requirements.txt','.gitignore','pytest.ini')]
    archivos += list((raiz/'src').rglob('*.py')) + list((raiz/'tests').rglob('*.py'))
    archivos += [raiz/'notebooks'/'evidencia.ipynb']
    archivos += [raiz/'docs'/n for n in ('presentacion.pdf','guion_presentacion.md','defensa.md')]
    archivos += [salida/n for n in ('resultado_priorizacion.csv','fuente_analitica_orden.csv',
        'controles.csv','ejecucion.json','trazabilidad.json','validacion_final.json','pruebas.txt')]
    for p in archivos:
        if not p.is_file() or not p.resolve().is_relative_to(raiz.resolve()):
            raise ValueError(f'Archivo ausente o fuera del proyecto: {p}')
    paquete = raiz.parent/(raiz.name+'.zip')
    with zipfile.ZipFile(paquete,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in sorted(set(archivos)):
            z.write(p, (Path(raiz.name)/p.relative_to(raiz)).as_posix())
    with zipfile.ZipFile(paquete) as z:
        if z.testzip() is not None:
            raise ValueError('CRC inválido en ZIP')
        for nombre in z.namelist():
            partes=Path(nombre).parts
            if '..' in partes or any(x in partes for x in ('.venv','__pycache__','.git','.vscode','datos')):
                raise ValueError(f'Contenido no permitido: {nombre}')
        temporal=salida/'_validacion'
        temporal.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='centinela_zip_',dir=temporal) as carpeta:
            destino=Path(carpeta).resolve()
            if not destino.is_relative_to(temporal.resolve()):
                raise ValueError('Destino fuera de la carpeta autorizada')
            z.extractall(destino)
            proyecto=destino/raiz.name
            comando=[sys.executable,'-B',str(proyecto/'src'/'centinela'/'ejecutar.py'),
                     '--datos',meta['datos'],'--corte',meta['corte'],
                     '--salida',str(destino/'corrida'),
                     '--fecha-generacion',meta['fecha_generacion'],
                     '--dias-minimos',str(meta['dias_minimos'])]
            if meta['incluir_anuladas']:
                comando.append('--incluir-anuladas')
            print('Verificando ejecución del paquete extraído...',flush=True)
            resultado=subprocess.run(comando,cwd=proyecto,capture_output=True,text=True,
                                      encoding='utf-8',env=dict(os.environ,PYTHONUTF8='1'))
            if resultado.returncode:
                raise RuntimeError(resultado.stdout+resultado.stderr)
            repeticion=json.loads((destino/'corrida'/'ejecucion.json').read_text(encoding='utf-8'))
            if repeticion['resultado_sha256'] != meta['resultado_sha256']:
                raise ValueError('El paquete extraído produce otro resultado')
    for f in meta['fuentes']:
        if hashlib.sha256((Path(meta['datos'])/f['archivo']).read_bytes()).hexdigest() != f['sha256']:
            raise ValueError('Una fuente original cambió')
    informe=dict(paquete=str(paquete),bytes=paquete.stat().st_size,
                 sha256=hashlib.sha256(paquete.read_bytes()).hexdigest(),
                 archivos=len(set(archivos)),crc='OK',
                 ejecucion_extraida='CSV idéntico byte a byte usando entorno existente y fuentes originales',
                 originales_sin_cambios=True,entorno_limpio_no_verificado=True)
    (salida/'verificacion_paquete.json').write_text(json.dumps(informe,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(informe,ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
