"""Relaciona netos con facturas sin ocultar excepciones temporales."""

from decimal import Decimal
from pathlib import Path

import duckdb

from cadenas_movimientos import analizar_cadenas
from calidad_ordenes import FECHA_CORTE
from inspeccionar import COLUMNAS_ESPERADAS
from perfil_movimientos import perfilar_movimientos
from seleccionar_facturas import seleccionar_facturas


def vincular_netos(conexion):
    """Requiere resumen_cadenas y facturas_clasificadas preparados."""
    for tabla, clave in [
        ("facturas_clasificadas", "id_factura"),
        ("catalogo_cuentas", "cuenta_contable"),
    ]:
        total, informadas, distintas = conexion.execute(
            f"""
            SELECT
                COUNT(*),
                COUNT(NULLIF(TRIM({clave}), '')),
                COUNT(DISTINCT NULLIF(TRIM({clave}), ''))
            FROM {tabla}
            """
        ).fetchall()[0]

        if total != informadas or total != distintas:
            raise ValueError(f"{tabla}: claves vacias o repetidas.")

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE netos_por_factura_cuenta AS
        SELECT
            factura_clave,
            cuenta_clave,
            COUNT(*) AS cadenas,
            SUM(movimientos) AS movimientos,
            SUM(neto_observado) AS neto_observado,

            COUNT(*) FILTER (
                WHERE resolucion <> 'RAIZ_DISPONIBLE'
                   OR COALESCE(tipo_raiz_al_corte, '') <> 'REGISTRO'
            ) AS cadenas_incompletas,

            COUNT(*) FILTER (
                WHERE signos_por_revisar
                    + reversos_por_revisar
                    + recontabilizaciones_por_interpretar
                    + otras_relaciones_por_revisar > 0
            ) AS cadenas_con_observaciones

        FROM resumen_cadenas
        GROUP BY factura_clave, cuenta_clave
        """
    )

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE netos_factura_contexto AS
        WITH contexto AS (
            SELECT
                n.*,
                f.id_factura IS NOT NULL AS tiene_factura,
                f.moneda_normalizada AS moneda_factura_observada,
                f.estado_observado AS estado_factura_observado,
                f.situacion_temporal AS temporalidad_factura,
                f.grupo_seleccion AS grupo_factura,

                a.cuenta_contable IS NOT NULL AS tiene_catalogo,
                a.nombre_cuenta,
                a.tipo_cuenta,

                CASE
                    WHEN f.situacion_temporal = 'HASTA_EL_CORTE'
                     AND f.moneda_normalizada IN ('COP', 'USD', 'EUR')
                    THEN f.moneda_normalizada
                END AS moneda_atribuida,

                CASE
                    WHEN f.id_factura IS NULL
                        THEN 'SIN_CABECERA_FACTURA'

                    WHEN f.grupo_seleccion <> 'BASE_ESTADO_OBSERVADO'
                        THEN 'FACTURA_' || f.grupo_seleccion

                    WHEN a.cuenta_contable IS NULL
                        THEN 'CUENTA_SIN_CATALOGO'

                    WHEN n.cuenta_clave <> '240800'
                      OR COALESCE(a.tipo_cuenta, '') <> 'PASIVO'
                        THEN 'CUENTA_POR_REVISAR'

                    WHEN n.cadenas_incompletas > 0
                      OR n.cadenas_con_observaciones > 0
                        THEN 'CADENA_POR_REVISAR'

                    ELSE 'APTO_BAJO_SUPUESTOS'
                END AS grupo_neto

            FROM netos_por_factura_cuenta AS n

            LEFT JOIN facturas_clasificadas AS f
                ON n.factura_clave = NULLIF(TRIM(f.id_factura), '')

            LEFT JOIN catalogo_cuentas AS a
                ON n.cuenta_clave
                    = NULLIF(TRIM(a.cuenta_contable), '')
        )
        SELECT
            *,
            CASE
                WHEN grupo_neto = 'APTO_BAJO_SUPUESTOS'
                THEN neto_observado
            END AS neto_para_contraste
        FROM contexto
        """
    )

    antes = conexion.execute(
        """
        SELECT
            factura_clave,
            cuenta_clave,
            COUNT(*),
            SUM(movimientos),
            SUM(neto_observado)
        FROM resumen_cadenas
        GROUP BY factura_clave, cuenta_clave
        ORDER BY factura_clave, cuenta_clave
        """
    ).fetchall()

    despues = conexion.execute(
        """
        SELECT
            factura_clave,
            cuenta_clave,
            cadenas,
            movimientos,
            neto_observado
        FROM netos_factura_contexto
        ORDER BY factura_clave, cuenta_clave
        """
    ).fetchall()

    if antes != despues:
        raise ValueError(
            "El contexto altero la cardinalidad, las cadenas, "
            "los movimientos o el neto por factura y cuenta."
        )

    return despues


def comprobar_contexto():
    """Prueba agrupación, cadena incompleta y metadatos no utilizables."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE resumen_cadenas AS
            SELECT
                id_cadena,
                factura_clave,
                cuenta_clave,
                resolucion,
                tipo_raiz_al_corte,
                movimientos,
                CAST(neto_texto AS DECIMAL(38, 2)) AS neto_observado,
                0 AS signos_por_revisar,
                0 AS reversos_por_revisar,
                0 AS recontabilizaciones_por_interpretar,
                0 AS otras_relaciones_por_revisar
            FROM (
                VALUES
                    ('C1', 'F1', '240800', 'RAIZ_DISPONIBLE', 'REGISTRO', 3, '100'),
                    ('C1B', 'F1', '240800', 'RAIZ_DISPONIBLE', 'REGISTRO', 1, '20.50'),
                    ('C2', 'F2', '240800', 'REFERENCIA_NO_DISPONIBLE', NULL, 2, '0'),
                    ('C3', 'F3', '240800', 'RAIZ_DISPONIBLE', 'REGISTRO', 1, '50'),
                    ('C4', 'F4', '240800', 'RAIZ_DISPONIBLE', 'REGISTRO', 1, '10'),
                    ('C5', 'F5', '240800', 'RAIZ_DISPONIBLE', 'REGISTRO', 1, '20'),
                    ('C6', 'F6', '240800', 'RAIZ_DISPONIBLE', 'REGISTRO', 1, '30')
            ) AS ejemplo(
                id_cadena,
                factura_clave,
                cuenta_clave,
                resolucion,
                tipo_raiz_al_corte,
                movimientos,
                neto_texto
            )
            """
        )

        conexion.execute(
            """
            CREATE TABLE facturas_clasificadas AS
            SELECT *
            FROM (
                VALUES
                    ('F1', 'COP', 'REGISTRADA', 'HASTA_EL_CORTE', 'BASE_ESTADO_OBSERVADO'),
                    ('F2', 'COP', 'REGISTRADA', 'HASTA_EL_CORTE', 'BASE_ESTADO_OBSERVADO'),
                    ('F3', 'USD', 'REGISTRADA', 'FUERA_DEL_CORTE', 'FUERA_DEL_CORTE'),
                    ('F4', 'JPY', 'REGISTRADA', 'HASTA_EL_CORTE', 'MONEDA_POR_REVISAR'),
                    ('F5', 'EUR', 'ANULADA', 'HASTA_EL_CORTE', 'ANULADA_OBSERVADA')
            ) AS ejemplo(
                id_factura,
                moneda_normalizada,
                estado_observado,
                situacion_temporal,
                grupo_seleccion
            )
            """
        )

        conexion.execute(
            """
            CREATE TABLE catalogo_cuentas AS
            SELECT
                '240800' AS cuenta_contable,
                'Cuentas por pagar' AS nombre_cuenta,
                'PASIVO' AS tipo_cuenta
            """
        )

        assert len(vincular_netos(conexion)) == 6

        resultado = conexion.execute(
            """
            SELECT
                factura_clave,
                neto_observado,
                moneda_atribuida,
                grupo_neto,
                neto_para_contraste
            FROM netos_factura_contexto
            ORDER BY factura_clave
            """
        ).fetchall()

        assert resultado == [
            (
                "F1", Decimal("120.50"), "COP",
                "APTO_BAJO_SUPUESTOS", Decimal("120.50")
            ),
            ("F2", 0, "COP", "CADENA_POR_REVISAR", None),
            ("F3", 50, None, "FACTURA_FUERA_DEL_CORTE", None),
            ("F4", 10, None, "FACTURA_MONEDA_POR_REVISAR", None),
            ("F5", 20, "EUR", "FACTURA_ANULADA_OBSERVADA", None),
            ("F6", 30, None, "SIN_CABECERA_FACTURA", None),
        ]


def main():
    comprobar_contexto()
    print("Autoprueba de contexto de netos: OK")
    print(f"Fecha de corte: {FECHA_CORTE}\n")

    proyecto = Path(__file__).resolve().parents[2]
    carpeta_datos = proyecto.parent / "datos"

    with duckdb.connect(":memory:") as conexion:
        for nombre in [
            "movimientos_contables.csv",
            "facturas.csv",
            "detalle_facturas.csv",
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
        analizar_cadenas(conexion)
        seleccionar_facturas(conexion, FECHA_CORTE)

        control = vincular_netos(conexion)

        print(f"Filas de factura y cuenta: {len(control)}")
        print("Conservacion de cardinalidad y netos por clave: OK")

        grupos = conexion.execute(
            """
            SELECT
                grupo_neto,
                COUNT(*) AS filas,
                SUM(movimientos) AS movimientos,
                SUM(cadenas_incompletas) AS cadenas_incompletas
            FROM netos_factura_contexto
            GROUP BY grupo_neto
            ORDER BY grupo_neto
            """
        ).fetchall()

        print("\nGRUPO / FILAS / MOVIMIENTOS / CADENAS INCOMPLETAS")

        for grupo, filas, movimientos, incompletas in grupos:
            print(f"  {grupo}: {filas} | {movimientos} | {incompletas}")

        monedas = conexion.execute(
            """
            SELECT moneda_atribuida, COUNT(*)
            FROM netos_factura_contexto
            WHERE grupo_neto = 'APTO_BAJO_SUPUESTOS'
            GROUP BY moneda_atribuida
            ORDER BY moneda_atribuida
            """
        ).fetchall()

        print("\nFILAS APTAS SEGUN MONEDA ATRIBUIDA")

        for moneda, filas in monedas:
            print(f"  {moneda}: {filas}")

        pendientes = conexion.execute(
            """
            SELECT
                SUM(cadenas_incompletas),
                SUM(movimientos)
            FROM netos_factura_contexto
            """
        ).fetchall()[0]

        print(f"\nCadenas incompletas conservadas: {pendientes[0]}")
        print(f"Movimientos disponibles conservados: {pendientes[1]}")

    print("\nLa moneda procede de la factura, no del asiento.")
    print("No se calcularon saldos pendientes de pago.")
    print("Originales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()