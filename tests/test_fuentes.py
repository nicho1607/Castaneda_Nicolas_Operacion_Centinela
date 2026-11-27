"""Pruebas pequeñas de lectura y repeticiones exactas."""
from io import StringIO
import duckdb
import pytest
from fuentes import resumir_tabla
from inspeccionar import contar_registros

def test_contador_reconoce_comas_y_saltos_dentro_de_campos():
    archivo=StringIO(
        'id,texto\n'
        '1,"hola,mundo"\n'
        '2,"primera linea\nsegunda linea"\n'
    )
    resultado=contar_registros(archivo,["id","texto"])
    assert resultado==2

@pytest.mark.parametrize(
    "contenido",
    [
        "otros,texto\n1,valor\n",
        "id,texto\n1,valor,sobrante\n",
        "id,texto\n",
        "id,texto\n1\n"
    ],
) 
def test_contador_rechaza_estructura_invalida(contenido):
    with pytest.raises(ValueError):
        contar_registros(StringIO(contenido), ["id", "texto"])


def test_repeticion_exacta_no_equivale_a_clave_repetida():
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE proveedores AS
            SELECT *
            FROM (
                VALUES
                    ('P1', 'Proveedor A'),
                    ('P1', 'Proveedor A'),
                    ('P1', 'Proveedor B'),
                    ('P2', NULL),
                    ('P2', NULL)
            ) AS ejemplo(id_proveedor, nombre_proveedor)
            """
        )

        total, repetidas = resumir_tabla(
            conexion, "proveedores.csv"
        )

        assert total == 5
        assert repetidas == 2

        filas_conservadas = conexion.execute(
            "SELECT COUNT(*) FROM proveedores"
        ).fetchall()[0][0]

        assert filas_conservadas == 5
