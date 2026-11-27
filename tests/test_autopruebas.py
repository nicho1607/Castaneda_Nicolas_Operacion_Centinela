"""Recoge las autopruebas existentes, con oráculos literales ya calculados."""

import ast
import importlib
from pathlib import Path

import pytest


BASE = Path(__file__).resolve().parents[1] / 'src' / 'centinela'
CASOS = []
for ruta in sorted(BASE.glob('*.py')):
    arbol = ast.parse(ruta.read_text(encoding='utf-8-sig'))
    CASOS.extend((ruta.stem, nodo.name) for nodo in arbol.body
                 if isinstance(nodo, ast.FunctionDef) and nodo.name.startswith('comprobar_'))


@pytest.mark.parametrize('modulo,funcion', CASOS, ids=[f'{m}.{f}' for m, f in CASOS])
def test_autoprueba(modulo, funcion):
    getattr(importlib.import_module(modulo), funcion)()
