import pyodbc

from core.database import get_db_connection

try:
    with get_db_connection() as conn:
        print("✅ Conexão com SQL Server OK")
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        print("✅ Consulta executada")
except pyodbc.Error as e:
    print(f"❌ Erro: {e}")