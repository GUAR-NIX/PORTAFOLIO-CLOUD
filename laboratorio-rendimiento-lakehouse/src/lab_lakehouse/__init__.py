"""Laboratorio de rendimiento de formatos de lakehouse sobre TPC-H (DuckDB + DataFusion, Parquet + Delta Lake)."""

from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
DATOS = RAIZ / "data"
REPORTES = RAIZ / "reports"
SQL_TPCH = RAIZ / "sql" / "tpch"
TABLAS = ("customer", "lineitem", "nation", "orders", "part", "partsupp", "region", "supplier")
