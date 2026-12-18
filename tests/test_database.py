"""Testes do banco de dados: indices de performance."""
from __future__ import annotations

EXPECTED_INDEXES = {
    "idx_products_name",
    "idx_products_barcode",
    "idx_products_active",
    "idx_sales_created_at",
    "idx_sales_status",
    "idx_sales_client",
    "idx_sales_user",
    "idx_sale_items_sale",
    "idx_sale_items_product",
    "idx_sale_payments_sale",
    "idx_cashflow_date",
    "idx_cashflow_sale",
    "idx_clients_name",
}


def test_indices_existem(db):
    with db.connect() as conn:
        indexes = {r[1] for r in conn.execute("SELECT type, name FROM sqlite_master WHERE type='index'")}
    missing = EXPECTED_INDEXES - indexes
    assert not missing, f"Indices faltando: {missing}"


def test_indices_sao_criados_em_banco_existente(tmp_path):
    """Indices devem ser criados mesmo em um banco que ja existia (migracao)."""
    from app.database import Database

    db_file = tmp_path / "existente.db"
    Database(str(db_file))  # cria
    Database(str(db_file))  # reabre (simula cliente que ja tinha o banco)
    db = Database(str(db_file))
    with db.connect() as conn:
        indexes = {r[1] for r in conn.execute("SELECT type, name FROM sqlite_master WHERE type='index'")}
    assert EXPECTED_INDEXES <= indexes


def test_migracao_sale_items_permite_mao_de_obra(tmp_path):
    from app.database import Database

    db_file = tmp_path / "migracao.db"
    db = Database(str(db_file))
    with db.connect() as conn:
        conn.execute("DROP TABLE sale_items")
        conn.execute(
            """
            CREATE TABLE sale_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                qty REAL NOT NULL,
                unit_cost REAL NOT NULL,
                unit_price REAL NOT NULL,
                line_discount REAL NOT NULL,
                line_total REAL NOT NULL,
                line_profit REAL NOT NULL,
                FOREIGN KEY(sale_id) REFERENCES sales(id) ON DELETE CASCADE,
                FOREIGN KEY(product_id) REFERENCES products(id)
            )
            """
        )

    Database(str(db_file))
    migrated = Database(str(db_file))
    with migrated.connect() as conn:
        columns = {row["name"]: row for row in conn.execute("PRAGMA table_info(sale_items)")}

    assert columns["item_type"]["notnull"] == 1
    assert columns["product_id"]["notnull"] == 0
