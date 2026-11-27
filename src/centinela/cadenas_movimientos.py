"""Diagnostica cadenas disponibles y conserva sus netos con signo."""

from pathlib import Path

import duckdb
import pandas as pd

from calidad_ordenes import FECHA_CORTE
from inspeccionar import COLUMNAS_ESPERADAS
from perfil_movimientos import perfilar_movimientos


def resolver_cadenas(padres):
    """Asigna raíz y diagnóstico sin recursión ni incorporar nodos futuros."""
    resueltos = {}

    for inicio in padres:
        if inicio in resueltos:
            continue

        camino = []
        posiciones = {}
        actual = inicio

        while True:
            if actual in resueltos:
                raiz, resolucion = resueltos[actual]
                break

            if actual in posiciones:
                ciclo = camino[posiciones[actual]:]
                raiz = min(ciclo)
                resolucion = "CICLO"
                break

            if actual not in padres:
                raiz = actual
                resolucion = "REFERENCIA_NO_DISPONIBLE"
                break

            posiciones[actual] = len(camino)
            camino.append(actual)

            if padres[actual] is None:
                raiz = actual
                resolucion = "RAIZ_DISPONIBLE"
                break

            actual = padres[actual]

        for movimiento in camino:
            resueltos[movimiento] = (raiz, resolucion)

    return resueltos


def analizar_cadenas(conexion):
    """Requiere perfil_movimientos preparado y trabaja solo hasta el corte."""
    no_interpretables = conexion.execute(
        """
        SELECT COUNT(*)
        FROM perfil_movimientos
        WHERE situacion_temporal = 'HASTA_EL_CORTE'
          AND (
              importe_validado IS NULL
              OR factura_clave IS NULL
              OR cuenta_clave IS NULL
          )
        """
    ).fetchall()[0][0]

    if no_interpretables:
        raise ValueError(
            "Hay movimientos disponibles sin importe, factura o cuenta "
            "interpretables."
        )

    filas = conexion.execute(
        """
        SELECT movimiento_clave, referencia_clave
        FROM perfil_movimientos
        WHERE situacion_temporal = 'HASTA_EL_CORTE'
        ORDER BY movimiento_clave
        """
    ).fetchall()

    padres = dict(filas)

    if not padres:
        raise ValueError("No hay movimientos con fechas hasta el corte.")

    if len(padres) != len(filas):
        raise ValueError("Hay identificadores repetidos en el perfil.")

    resueltos = resolver_cadenas(padres)

    mapa = pd.DataFrame(
        [
            (movimiento, raiz, resolucion)
            for movimiento, (raiz, resolucion) in resueltos.items()
        ],
        columns=["movimiento", "id_cadena", "resolucion"],
    )

    conexion.register("mapa_cadenas", mapa)

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE movimientos_cadena AS
        SELECT
            m.*,
            c.id_cadena,
            c.resolucion,
            p.tipo_normalizado AS tipo_referido_al_corte,
            r.tipo_normalizado AS tipo_raiz_al_corte,

            CASE
                WHEN m.referencia_clave IS NULL
                    THEN 'NO_APLICA'

                WHEN p.movimiento_clave IS NULL
                    THEN 'REFERIDO_NO_DISPONIBLE'

                WHEN p.factura_clave IS DISTINCT FROM m.factura_clave
                  OR p.cuenta_clave IS DISTINCT FROM m.cuenta_clave
                    THEN 'REFERENCIA_INCOHERENTE'

                WHEN p.importe_validado IS NULL
                    THEN 'REFERIDO_IMPORTE_NO_VALIDO'

                WHEN m.tipo_normalizado = 'REVERSO'
                  AND p.tipo_normalizado IN (
                      'REGISTRO', 'RECONTABILIZACION'
                  )
                  AND m.importe_validado + p.importe_validado = 0
                    THEN 'REVERSO_COMPENSA_EXACTO'

                WHEN m.tipo_normalizado = 'REVERSO'
                    THEN 'REVERSO_POR_REVISAR'

                WHEN m.tipo_normalizado = 'RECONTABILIZACION'
                  AND p.tipo_normalizado = 'REVERSO'
                  AND m.importe_validado + p.importe_validado = 0
                    THEN 'RECONT_RESTITUYE_IMPORTE'

                WHEN m.tipo_normalizado = 'RECONTABILIZACION'
                    THEN 'RECONT_POR_INTERPRETAR'

                ELSE 'OTRA_RELACION_POR_REVISAR'
            END AS comparacion_referido

        FROM perfil_movimientos AS m

        JOIN mapa_cadenas AS c
            ON m.movimiento_clave = c.movimiento

        LEFT JOIN perfil_movimientos AS p
            ON m.referencia_clave = p.movimiento_clave
           AND p.situacion_temporal = 'HASTA_EL_CORTE'

        LEFT JOIN perfil_movimientos AS r
            ON c.id_cadena = r.movimiento_clave
           AND r.situacion_temporal = 'HASTA_EL_CORTE'

        WHERE m.situacion_temporal = 'HASTA_EL_CORTE'
        """
    )

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE resumen_cadenas AS
        SELECT
            id_cadena,
            factura_clave,
            cuenta_clave,
            resolucion,
            tipo_raiz_al_corte,
            COUNT(*) AS movimientos,
            SUM(importe_validado) AS neto_observado,

            COUNT(*) FILTER (
                WHERE situacion_signo <> 'ESPERADO'
            ) AS signos_por_revisar,

            COUNT(*) FILTER (
                WHERE comparacion_referido = 'REVERSO_POR_REVISAR'
            ) AS reversos_por_revisar,

            COUNT(*) FILTER (
                WHERE comparacion_referido = 'RECONT_POR_INTERPRETAR'
            ) AS recontabilizaciones_por_interpretar,

            COUNT(*) FILTER (
                WHERE comparacion_referido IN (
                    'REFERENCIA_INCOHERENTE',
                    'REFERIDO_IMPORTE_NO_VALIDO',
                    'OTRA_RELACION_POR_REVISAR'
                )
            ) AS otras_relaciones_por_revisar

        FROM movimientos_cadena
        GROUP BY
            id_cadena,
            factura_clave,
            cuenta_clave,
            resolucion,
            tipo_raiz_al_corte
        """
    )

    despues = conexion.execute(
        "SELECT COUNT(*) FROM movimientos_cadena"
    ).fetchall()[0][0]

    if despues != len(filas):
        raise ValueError("Se perdieron o multiplicaron movimientos.")

    antes = conexion.execute(
        """
        SELECT
            factura_clave,
            cuenta_clave,
            COUNT(*),
            SUM(importe_validado)
        FROM perfil_movimientos
        WHERE situacion_temporal = 'HASTA_EL_CORTE'
        GROUP BY factura_clave, cuenta_clave
        ORDER BY factura_clave, cuenta_clave
        """
    ).fetchall()

    agregado = conexion.execute(
        """
        SELECT
            factura_clave,
            cuenta_clave,
            SUM(movimientos),
            SUM(neto_observado)
        FROM resumen_cadenas
        GROUP BY factura_clave, cuenta_clave
        ORDER BY factura_clave, cuenta_clave
        """
    ).fetchall()

    if antes != agregado:
        raise ValueError(
            "Las cadenas no conservan movimientos e importes "
            "por factura y cuenta."
        )

    return despues


def comprobar_cadenas():
    """Prueba resolución de cadenas, ciclos y referencias ausentes."""
    assert resolver_cadenas({
        "A": None,
        "B": "A",
        "C": "B",
    }) == {
        "A": ("A", "RAIZ_DISPONIBLE"),
        "B": ("A", "RAIZ_DISPONIBLE"),
        "C": ("A", "RAIZ_DISPONIBLE"),
    }

    ciclo = resolver_cadenas({"A": "B", "B": "A", "C": "A"})
    assert all(valor == ("A", "CICLO") for valor in ciclo.values())

    incompleta = resolver_cadenas({"A": "X", "B": "A"})
    assert all(
        valor == ("X", "REFERENCIA_NO_DISPONIBLE")
        for valor in incompleta.values()
    )

    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE perfil_movimientos AS
            SELECT
                *,
                CAST(importe AS DECIMAL(38, 2)) AS importe_validado,
                '240800' AS cuenta_clave,
                'ESPERADO' AS situacion_signo
            FROM (
                VALUES
                    ('M1', NULL, 'F1', '100', 'REGISTRO', 'HASTA_EL_CORTE'),
                    ('M2', 'M1', 'F1', '-100', 'REVERSO', 'HASTA_EL_CORTE'),
                    ('M3', 'M2', 'F1', '100', 'RECONTABILIZACION', 'HASTA_EL_CORTE'),
                    ('M4', NULL, 'F2', '50', 'REGISTRO', 'FUERA_DEL_CORTE'),
                    ('M5', 'M4', 'F2', '-50', 'REVERSO', 'HASTA_EL_CORTE'),
                    ('M6', 'M5', 'F2', '50', 'RECONTABILIZACION', 'HASTA_EL_CORTE'),
                    ('M7', NULL, 'F3', '80', 'REGISTRO', 'HASTA_EL_CORTE'),
                    ('M8', 'M7', 'F3', '-20', 'REVERSO', 'HASTA_EL_CORTE')
            ) AS ejemplo(
                movimiento_clave,
                referencia_clave,
                factura_clave,
                importe,
                tipo_normalizado,
                situacion_temporal
            )
            """
        )

        assert analizar_cadenas(conexion) == 7

        resultado = conexion.execute(
            """
            SELECT
                id_cadena,
                movimientos,
                neto_observado,
                resolucion,
                reversos_por_revisar
            FROM resumen_cadenas
            ORDER BY id_cadena
            """
        ).fetchall()

        assert resultado == [
            ("M1", 3, 100, "RAIZ_DISPONIBLE", 0),
            ("M4", 2, 0, "REFERENCIA_NO_DISPONIBLE", 0),
            ("M7", 2, 60, "RAIZ_DISPONIBLE", 1),
        ]


def main():
    comprobar_cadenas()
    print("Autoprueba de cadenas: OK")
    print(f"Fecha de corte: {FECHA_CORTE}\n")

    proyecto = Path(__file__).resolve().parents[2]
    carpeta_datos = proyecto.parent / "datos"

    with duckdb.connect(":memory:") as conexion:
        for nombre in [
            "movimientos_contables.csv",
            "facturas.csv",
            "catalogo_cuentas.csv",
        ]:
            ruta = carpeta_datos / nombre

            if not ruta.is_file():
                raise FileNotFoundError(f"No existe: {ruta}")

            columnas = {
                columna: "VARCHAR"
                for columna in COLUMNAS_ESPERADAS[nombre].split(",")
            }

            conexion.read_csv(
                str(ruta),
                header=True,
                delimiter=",",
                columns=columnas,
                na_values="",
                strict_mode=True,
                ignore_errors=False,
            ).create_view(ruta.stem)

        perfilar_movimientos(conexion, FECHA_CORTE)
        movimientos = analizar_cadenas(conexion)

        print(f"Movimientos disponibles analizados: {movimientos}")
        print("Conservacion del numero de movimientos: OK")
        print("Conservacion del neto por factura y cuenta: OK")

        resumen = conexion.execute(
            """
            SELECT
                resolucion,
                tipo_raiz_al_corte,
                COUNT(*) AS grupos,
                SUM(movimientos) AS movimientos
            FROM resumen_cadenas
            GROUP BY resolucion, tipo_raiz_al_corte
            ORDER BY resolucion, tipo_raiz_al_corte
            """
        ).fetchall()

        print("\nRESOLUCION / TIPO DE RAIZ / GRUPOS / MOVIMIENTOS")

        for resolucion, tipo, grupos, cantidad in resumen:
            print(f"  {resolucion} | {tipo}: {grupos} | {cantidad}")

        comparaciones = conexion.execute(
            """
            SELECT
                tipo_normalizado,
                tipo_referido_al_corte,
                comparacion_referido,
                COUNT(*)
            FROM movimientos_cadena
            WHERE referencia_clave IS NOT NULL
            GROUP BY
                tipo_normalizado,
                tipo_referido_al_corte,
                comparacion_referido
            ORDER BY
                tipo_normalizado,
                tipo_referido_al_corte,
                comparacion_referido
            """
        ).fetchall()

        print("\nCOMPARACION CON EL REFERIDO DISPONIBLE")

        for tipo, referido, comparacion, cantidad in comparaciones:
            print(f"  {tipo} | {referido} | {comparacion}: {cantidad}")

        directas = conexion.execute(
            """
            SELECT tipo_normalizado, COUNT(*)
            FROM perfil_movimientos
            WHERE situacion_temporal = 'HASTA_EL_CORTE'
                AND situacion_referencia = 'REFERENCIA_FUERA_DEL_CORTE'
            GROUP BY tipo_normalizado
            ORDER BY tipo_normalizado
            """
        ).fetchall()

        print("\nREFERENCIAS DIRECTAS FUERA DEL CORTE")

        for tipo, cantidad in directas:
            print(f"  {tipo}: {cantidad}")

    print("\nLos netos son observados, no saldos contables certificados.")
    print("No se sumaron importes entre facturas.")
    print("Originales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()