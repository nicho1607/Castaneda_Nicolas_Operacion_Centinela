"""Lee las fuentes con DuckDB y cuenta repeticiones exactas."""
from pathlib import Path
import duckdb
from inspeccionar import COLUMNAS_ESPERADAS
def resumir_tabla(conexion,nombre):
    """Devuelve filas totales y repeticiones adcionales."""
    # Los nombres de tablas proceden del diccionario, no de entradas externas,
    if nombre not in COLUMNAS_ESPERADAS:
        raise ValueError(f"Fuentes no permitida:{nombre}")
    tabla=Path(nombre).stem
    total=conexion.execute(
        f'SELECT COUNT(*)FROM"{tabla}"'
    ).fetchall()[0][0]
    distintas=conexion.execute(
        f"""
        SELECT COUNT(*)
        FROM(
            SELECT DISTINCT *
            FROM"{tabla}"
            )AS filas_distintas
            """
    ).fetchall()[0][0]
    return total,total-distintas
def comprobar_resumen():
    """Comprueba que una repetición se cuenta sin eliminarla."""
    with duckdb.connect(":memory:")as conexion:
        conexion.execute(
            """
            CREATE TABLE proveedores AS
            SELECT*
            FROM(
                VALUES
                ('P1','Proveedor A'),
                ('P1','Proveedor A'),
                ('P1','Proveedor B')
                )AS ejemplo(id_proveedor,nombre_proveedor)
                """
        )
        assert resumir_tabla(
            conexion,"proveedores.csv"
        )==(3,1)
        assert conexion.execute(
            "SELECT COUNT(*)FROM proveedores"
        ).fetchone()[0]==3

def main():
    comprobar_resumen()
    print("Autoprueba del resumen:OK")        

    proyecto=Path(__file__).resolve().parents[2]
    carpeta_datos=proyecto.parent/"datos"

    print(f"Datos:{carpeta_datos}\n")
    print(f"{'Archivo':<30} {'Filas':>12} {'Repetidas':>12}")
    print("-" * 56)

    total_general = 0

    with duckdb.connect(":memory:") as conexion:
        for nombre, encabezado in COLUMNAS_ESPERADAS.items():
            ruta = carpeta_datos / nombre

            if not ruta.is_file():
                raise FileNotFoundError(f"No existe: {ruta}")

            columnas = {
                columna: "VARCHAR"
                for columna in encabezado.split(",")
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

            total, repetidas = resumir_tabla(conexion, nombre)
            total_general += total

            print(f"{nombre:<30} {total:>12,} {repetidas:>12,}")

    print("-" * 56)
    print(f"Total de registros: {total_general:,}")
    print("No se eliminaron registros ni se modificaron los CSV.")


if __name__ == "__main__":
    main()
