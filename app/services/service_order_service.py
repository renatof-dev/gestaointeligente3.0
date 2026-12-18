from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any

from app.database import Database
from app.services.printer_service import normalize_receipt_text
from app.services.sales_service import CartItem, PaymentPart, SalesService


VALID_STATUSES = (
    "ORCAMENTO",
    "APROVADO",
    "EM_REPARO",
    "AGUARDANDO_PECA",
    "PRONTO",
    "ENTREGUE",
    "CANCELADO",
)


@dataclass
class ServiceOrderItem:
    item_type: str
    description: str
    qty: float
    unit_cost: float
    unit_price: float
    product_id: int | None = None


class ServiceOrderService:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.sales_service = SalesService(db)

    def create_order(
        self,
        *,
        user_id: int,
        client_id: int | None,
        technician_id: int | None,
        brand: str,
        model: str,
        color: str,
        imei: str,
        device_condition: str,
        received_items: str,
        problem_reported: str,
        requested_service: str,
        observations: str,
        warranty_days: int,
        expected_date: str,
        discount_total: float = 0.0,
    ) -> int:
        now = datetime.now().isoformat(timespec="seconds")
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO service_orders(
                    number, created_at, updated_at, client_id, user_id, technician_id,
                    status, brand, model, color, imei, device_condition, received_items,
                    problem_reported, requested_service, observations, warranty_days,
                    expected_date, discount_total
                ) VALUES (?, ?, ?, ?, ?, ?, 'ORCAMENTO', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"TEMP-{now}-{id(object())}",
                    now,
                    now,
                    client_id,
                    user_id,
                    technician_id,
                    brand.strip(),
                    model.strip(),
                    color.strip(),
                    imei.strip(),
                    device_condition.strip(),
                    received_items.strip(),
                    problem_reported.strip(),
                    requested_service.strip(),
                    observations.strip(),
                    max(0, int(warranty_days)),
                    expected_date.strip(),
                    max(0.0, float(discount_total)),
                ),
            )
            order_id = int(cur.lastrowid)
            number = f"OS-{now[:4]}-{order_id:06d}"
            conn.execute("UPDATE service_orders SET number = ? WHERE id = ?", (number, order_id))
            conn.execute(
                """
                INSERT INTO service_order_events(
                    service_order_id, from_status, to_status, user_id, created_at, observation
                ) VALUES (?, NULL, 'ORCAMENTO', ?, ?, 'OS criada')
                """,
                (order_id, user_id, now),
            )
        return order_id

    def update_order(
        self,
        order_id: int,
        *,
        client_id: int | None,
        technician_id: int | None,
        brand: str,
        model: str,
        color: str,
        imei: str,
        device_condition: str,
        received_items: str,
        problem_reported: str,
        requested_service: str,
        observations: str,
        warranty_days: int,
        expected_date: str,
        discount_total: float,
    ) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self.db.connect() as conn:
            conn.execute(
                """
                UPDATE service_orders SET
                    client_id=?, technician_id=?, brand=?, model=?, color=?, imei=?,
                    device_condition=?, received_items=?, problem_reported=?,
                    requested_service=?, observations=?, warranty_days=?, expected_date=?,
                    discount_total=?, updated_at=?
                WHERE id = ?
                """,
                (
                    client_id,
                    technician_id,
                    brand.strip(),
                    model.strip(),
                    color.strip(),
                    imei.strip(),
                    device_condition.strip(),
                    received_items.strip(),
                    problem_reported.strip(),
                    requested_service.strip(),
                    observations.strip(),
                    max(0, int(warranty_days)),
                    expected_date.strip(),
                    max(0.0, float(discount_total)),
                    now,
                    order_id,
                ),
            )
        self._recalculate_totals(order_id)

    def list_orders(self, status: str = "", search: str = "") -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if status == "OPEN":
            clauses.append("so.status NOT IN ('ENTREGUE', 'CANCELADO')")
        elif status:
            clauses.append("so.status = ?")
            params.append(status)
        if search.strip():
            clauses.append(
                "(so.number LIKE ? OR so.imei LIKE ? OR so.model LIKE ? "
                "OR c.name LIKE ? OR c.phone LIKE ?)"
            )
            term = f"%{search.strip()}%"
            params.extend((term, term, term, term, term))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.db.fetch_all(
            f"""
            SELECT so.*, COALESCE(c.name, 'Consumidor Final') AS client_name,
                   COALESCE(c.phone, '') AS client_phone,
                   COALESCE(u.name, 'Não definido') AS technician_name
            FROM service_orders so
            LEFT JOIN clients c ON c.id = so.client_id
            LEFT JOIN users u ON u.id = so.technician_id
            {where}
            ORDER BY so.created_at DESC, so.id DESC
            """,
            tuple(params),
        )
        return [dict(row) for row in rows]

    def get_order(self, order_id: int) -> dict[str, Any] | None:
        row = self.db.fetch_one(
            """
            SELECT so.*, COALESCE(c.name, 'Consumidor Final') AS client_name,
                   COALESCE(c.phone, '') AS client_phone,
                   COALESCE(c.cpf, '') AS client_cpf,
                   COALESCE(u.name, 'Não definido') AS technician_name
            FROM service_orders so
            LEFT JOIN clients c ON c.id = so.client_id
            LEFT JOIN users u ON u.id = so.technician_id
            WHERE so.id = ?
            """,
            (order_id,),
        )
        return dict(row) if row else None

    def get_items(self, order_id: int) -> list[dict[str, Any]]:
        rows = self.db.fetch_all(
            """
            SELECT * FROM service_order_items
            WHERE service_order_id = ?
            ORDER BY id
            """,
            (order_id,),
        )
        return [dict(row) for row in rows]

    def add_product_item(
        self,
        order_id: int,
        product_id: int,
        qty: float,
        unit_price: float | None = None,
    ) -> int:
        product = self.db.fetch_one(
            "SELECT name, cost_price, sale_price FROM products WHERE id = ?",
            (product_id,),
        )
        if product is None:
            raise ValueError("Produto nao encontrado.")
        quantity = max(0.01, float(qty))
        price = float(product["sale_price"] if unit_price is None else unit_price)
        return self._insert_item(
            order_id,
            ServiceOrderItem(
                item_type="PECA",
                description=str(product["name"]),
                qty=quantity,
                unit_cost=float(product["cost_price"]),
                unit_price=max(0.0, price),
                product_id=product_id,
            ),
        )

    def add_labor_item(self, order_id: int, description: str, unit_price: float) -> int:
        description = description.strip()
        if not description:
            raise ValueError("Informe o serviço de mão de obra.")
        return self._insert_item(
            order_id,
            ServiceOrderItem(
                item_type="MAO_OBRA",
                description=description,
                qty=1.0,
                unit_cost=0.0,
                unit_price=max(0.0, float(unit_price)),
            ),
        )

    def _insert_item(self, order_id: int, item: ServiceOrderItem) -> int:
        now = datetime.now().isoformat(timespec="seconds")
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO service_order_items(
                    service_order_id, item_type, product_id, description, qty,
                    unit_cost, unit_price, line_total, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order_id,
                    item.item_type,
                    item.product_id,
                    item.description,
                    item.qty,
                    item.unit_cost,
                    item.unit_price,
                    round(item.qty * item.unit_price, 2),
                    now,
                ),
            )
            item_id = int(cur.lastrowid)
        self._recalculate_totals(order_id)
        return item_id

    def delete_item(self, order_id: int, item_id: int) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "DELETE FROM service_order_items WHERE id = ? AND service_order_id = ?",
                (item_id, order_id),
            )
        self._recalculate_totals(order_id)

    def update_status(
        self,
        order_id: int,
        status: str,
        user_id: int,
        observation: str = "",
    ) -> None:
        status = status.upper()
        if status not in VALID_STATUSES:
            raise ValueError("Status de assistência inválido.")
        order = self.get_order(order_id)
        if order is None:
            raise ValueError("Ordem de serviço não encontrada.")
        previous = str(order["status"])
        if previous == status:
            return

        now = datetime.now().isoformat(timespec="seconds")
        approved_at = now if status == "APROVADO" else order["approved_at"]
        completed_at = now if status == "PRONTO" else order["completed_at"]
        delivered_at = now if status == "ENTREGUE" else order["delivered_at"]
        with self.db.connect() as conn:
            conn.execute(
                """
                UPDATE service_orders SET
                    status=?, approved_at=?, completed_at=?, delivered_at=?, updated_at=?
                WHERE id = ?
                """,
                (status, approved_at, completed_at, delivered_at, now, order_id),
            )
            conn.execute(
                """
                INSERT INTO service_order_events(
                    service_order_id, from_status, to_status, user_id, created_at, observation
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (order_id, previous, status, user_id, now, observation.strip()),
            )

    def finalize_order(
        self,
        order_id: int,
        *,
        user_id: int,
        payment_method: str,
        discount_total: float = 0.0,
    ) -> int:
        order = self.get_order(order_id)
        if order is None:
            raise ValueError("Ordem de serviço não encontrada.")
        if order["sale_id"]:
            raise ValueError("Esta ordem de serviço já foi faturada.")
        if str(order["status"]) in ("CANCELADO", "ENTREGUE"):
            raise ValueError("Não é possível faturar esta ordem de serviço.")

        items = self.get_items(order_id)
        if not items:
            raise ValueError("Adicione pelo menos uma peça ou mão de obra.")

        additional_discount = float(discount_total)
        if additional_discount > 0:
            self.update_order(
                order_id,
                client_id=order["client_id"],
                technician_id=order["technician_id"],
                brand=str(order["brand"] or ""),
                model=str(order["model"] or ""),
                color=str(order["color"] or ""),
                imei=str(order["imei"] or ""),
                device_condition=str(order["device_condition"] or ""),
                received_items=str(order["received_items"] or ""),
                problem_reported=str(order["problem_reported"] or ""),
                requested_service=str(order["requested_service"] or ""),
                observations=str(order["observations"] or ""),
                warranty_days=int(order["warranty_days"] or 90),
                expected_date=str(order["expected_date"] or ""),
                discount_total=float(order["discount_total"] or 0) + additional_discount,
            )
            order = self.get_order(order_id)

        cart_items = [
            CartItem(
                product_id=int(item["product_id"]) if item["product_id"] is not None else None,
                name=str(item["description"]),
                qty=float(item["qty"]),
                unit_price=float(item["unit_price"]),
                unit_cost=float(item["unit_cost"]),
                item_type="LABOR" if item["item_type"] == "MAO_OBRA" else "PRODUCT",
            )
            for item in items
        ]
        net_total = float(order["total"])
        if net_total <= 0:
            raise ValueError("O total da ordem de serviço deve ser maior que zero.")

        preview = self.sales_service.preview_sale(
            cart_items,
            discount=float(order["discount_total"]),
            payments=[PaymentPart(method=payment_method, amount=net_total)],
        )
        sale_id = 0
        try:
            sale_id = self.sales_service.finalize_sale(
                user_id=user_id,
                client_id=order["client_id"],
                preview=preview,
                notes=f"Ordem de serviço {order['number']}",
            )
            now = datetime.now().isoformat(timespec="seconds")
            with self.db.connect() as conn:
                conn.execute(
                    """
                    UPDATE service_orders SET
                        sale_id=?, status='PRONTO', completed_at=?, updated_at=?
                    WHERE id = ?
                    """,
                    (sale_id, now, now, order_id),
                )
                conn.execute(
                    """
                    INSERT INTO service_order_events(
                        service_order_id, from_status, to_status, user_id, created_at, observation
                    ) VALUES (?, ?, 'PRONTO', ?, ?, 'Cobrança finalizada')
                    """,
                    (order_id, order["status"], user_id, now),
                )
        except Exception:
            if sale_id:
                self.sales_service.cancel_sale(sale_id, user_id, "Falha ao finalizar ordem de serviço")
            raise
        return sale_id

    def preview_order(
        self,
        order_id: int,
        *,
        payment_method: str,
        discount_total: float = 0.0,
    ) -> dict[str, Any]:
        order = self.get_order(order_id)
        if order is None:
            raise ValueError("Ordem de serviço não encontrada.")
        items = self.get_items(order_id)
        if not items:
            raise ValueError("Adicione pelo menos uma peça ou mão de obra.")

        cart_items = [
            CartItem(
                product_id=int(item["product_id"]) if item["product_id"] is not None else None,
                name=str(item["description"]),
                qty=float(item["qty"]),
                unit_price=float(item["unit_price"]),
                unit_cost=float(item["unit_cost"]),
                item_type="LABOR" if item["item_type"] == "MAO_OBRA" else "PRODUCT",
            )
            for item in items
        ]
        discount = float(order["discount_total"] or 0) + float(discount_total)
        net_total = round(
            max(
                0.0,
                sum(float(item["line_total"]) for item in items) - discount,
            ),
            2,
        )
        if net_total <= 0:
            raise ValueError("O total da ordem de serviço deve ser maior que zero.")
        return self.sales_service.preview_sale(
            cart_items,
            discount=discount,
            payments=[PaymentPart(method=payment_method, amount=net_total)],
        )

    def _recalculate_totals(self, order_id: int) -> None:
        order = self.get_order(order_id)
        if order is None:
            return
        items = self.get_items(order_id)
        estimated = round(sum(float(item["line_total"]) for item in items), 2)
        discount = min(float(order["discount_total"] or 0), estimated)
        total = round(max(0.0, estimated - discount), 2)
        now = datetime.now().isoformat(timespec="seconds")
        with self.db.connect() as conn:
            conn.execute(
                """
                UPDATE service_orders SET
                    estimated_total=?, total=?, discount_total=?, updated_at=?
                WHERE id = ?
                """,
                (estimated, total, discount, now, order_id),
            )

    def build_report(self, order_id: int, report_type: str = "ENTRY") -> str:
        order = self.get_order(order_id)
        if order is None:
            raise ValueError("Ordem de serviço não encontrada.")
        items = self.get_items(order_id)
        company = self.db.fetch_one("SELECT * FROM company_config WHERE id = 1")
        width = 48
        separator = "-" * width
        store_name = (
            str(company["fantasy_name"] or company["legal_name"] or "Gestão Inteligente").strip()
            if company
            else "Gestão Inteligente"
        )
        title = "TERMO DE ENTRADA" if report_type == "ENTRY" else "TERMO DE ENTREGA"
        lines = [
            store_name.upper()[:width].center(width),
            separator,
            title.center(width),
            f"OS: {order['number']}".ljust(width),
            f"DATA: {self._format_date(order['created_at'])}".ljust(width),
            separator,
            "CLIENTE",
            f"NOME: {order['client_name']}"[:width],
        ]
        if order["client_phone"]:
            lines.append(f"TELEFONE: {order['client_phone']}"[:width])
        if order["client_cpf"]:
            lines.append(f"CPF: {order['client_cpf']}"[:width])
        lines.extend(
            [
                separator,
                "APARELHO",
                f"MARCA: {order['brand'] or '-'}"[:width],
                f"MODELO: {order['model'] or '-'}"[:width],
                f"COR: {order['color'] or '-'}"[:width],
                f"IMEI: {order['imei'] or '-'}"[:width],
                f"ESTADO: {order['device_condition'] or '-'}"[:width],
                f"ITENS RECEBIDOS: {order['received_items'] or '-'}"[:width],
                separator,
                "PROBLEMA INFORMADO",
                str(order["problem_reported"] or "-")[:width],
                "SERVIÇO SOLICITADO",
                str(order["requested_service"] or "-")[:width],
                "OBSERVAÇÕES",
                str(order["observations"] or "-")[:width],
                separator,
                "SERVIÇOS / PEÇAS",
            ]
        )
        for item in items:
            label = "MÃO DE OBRA" if item["item_type"] == "MAO_OBRA" else "PEÇA"
            lines.append(f"{label}: {item['description']}"[:width])
            lines.append(
                f"{float(item['qty']):g} x {self._money(item['unit_price'])} "
                f"= {self._money(item['line_total'])}"
            )
        lines.extend(
            [
                separator,
                f"{'TOTAL':<{width - len(self._money(order['total']))}}{self._money(order['total'])}",
                f"GARANTIA: {int(order['warranty_days'] or 0)} dias",
                separator,
                "Declaro estar de acordo com os dados acima.",
                "",
                "_" * 40,
                "Assinatura do cliente",
                "",
                "_" * 40,
                "Assinatura do atendente",
                separator,
                "Documento gerado pelo Gestão Inteligente.",
            ]
        )
        return normalize_receipt_text("\n".join(lines))

    def build_report_html(self, order_id: int, report_type: str = "ENTRY") -> str:
        order = self.get_order(order_id)
        if order is None:
            raise ValueError("Ordem de serviço não encontrada.")
        items = self.get_items(order_id)
        company = self.db.fetch_one("SELECT * FROM company_config WHERE id = 1")
        title = "TERMO DE ENTRADA" if report_type == "ENTRY" else "TERMO DE ENTREGA"
        store_name = (
            str(company["fantasy_name"] or company["legal_name"] or "Gestão Inteligente").strip()
            if company
            else "Gestão Inteligente"
        )
        address = str(company["address"] or "").strip() if company else ""
        phone = str(company["phone"] or "").strip() if company else ""
        cnpj = str(company["cnpj"] or "").strip() if company else ""
        logo_path = str(company["logo_path"] or "").strip() if company else ""
        logo = ""
        if logo_path:
            path = Path(logo_path)
            if path.is_file():
                logo = f'<img src="{escape(path.as_uri())}" alt="Logo">'

        item_rows = []
        for item in items:
            kind = "Mão de obra" if item["item_type"] == "MAO_OBRA" else "Peça"
            item_rows.append(
                "<tr>"
                f"<td>{escape(kind)}</td>"
                f"<td>{escape(str(item['description']))}</td>"
                f"<td>{float(item['qty']):g}</td>"
                f"<td>{self._money(item['unit_price'])}</td>"
                f"<td>{self._money(item['line_total'])}</td>"
                "</tr>"
            )
        if not item_rows:
            item_rows.append(
                '<tr><td colspan="5" class="empty">Nenhum item informado.</td></tr>'
            )

        contact = " • ".join(value for value in (address, phone, cnpj) if value)
        return f"""
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
@page {{ size: A4; margin: 14mm; }}
body {{
    font-family: Arial, Helvetica, sans-serif;
    color: #1f2937;
    font-size: 11px;
    line-height: 1.45;
}}
.sheet {{
    max-width: 190mm;
    margin: 0 auto;
}}
.header {{
    display: table;
    width: 100%;
    border-bottom: 3px solid #4f46e5;
    padding-bottom: 12px;
    margin-bottom: 18px;
}}
.brand, .document {{
    display: table-cell;
    vertical-align: middle;
}}
.brand {{ width: 65%; }}
.document {{ width: 35%; text-align: right; }}
.logo {{ max-height: 52px; max-width: 150px; margin-bottom: 5px; }}
.store {{ font-size: 19px; font-weight: 700; color: #111827; }}
.contact {{ color: #64748b; font-size: 9px; margin-top: 3px; }}
.document-title {{ font-size: 16px; font-weight: 700; color: #4f46e5; }}
.order-number {{ font-size: 12px; font-weight: 700; margin-top: 5px; }}
.meta {{ color: #64748b; margin-top: 2px; }}
.section {{ margin-top: 15px; }}
.section-title {{
    background: #eef2ff;
    color: #3730a3;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: .6px;
    padding: 6px 9px;
    border-left: 3px solid #4f46e5;
    text-transform: uppercase;
}}
.grid {{
    display: table;
    width: 100%;
    border: 1px solid #e2e8f0;
    border-top: none;
}}
.grid-row {{ display: table-row; }}
.grid-cell {{
    display: table-cell;
    width: 50%;
    padding: 7px 9px;
    border-bottom: 1px solid #edf2f7;
    vertical-align: top;
}}
.grid-cell:last-child {{ border-left: 1px solid #edf2f7; }}
.label {{ color: #64748b; font-size: 9px; font-weight: 700; text-transform: uppercase; }}
.value {{ color: #111827; margin-top: 2px; }}
.text-box {{
    border: 1px solid #e2e8f0;
    border-top: none;
    padding: 8px 9px;
    min-height: 28px;
}}
table {{ width: 100%; border-collapse: collapse; margin-top: 0; }}
th {{
    background: #f8fafc;
    color: #475569;
    border: 1px solid #e2e8f0;
    padding: 7px 8px;
    font-size: 9px;
    text-align: left;
}}
td {{ border: 1px solid #e2e8f0; padding: 7px 8px; vertical-align: top; }}
td:nth-child(3), td:nth-child(4), td:nth-child(5) {{ text-align: right; }}
.empty {{ text-align: center !important; color: #64748b; }}
.total {{
    margin-top: 12px;
    padding: 11px 12px;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    text-align: right;
    font-size: 14px;
    font-weight: 700;
}}
.terms {{
    margin-top: 14px;
    padding: 10px 12px;
    background: #fff7ed;
    border-left: 3px solid #f59e0b;
    color: #7c2d12;
}}
.signatures {{
    width: 100%;
    margin-top: 34px;
    border-collapse: separate;
    border-spacing: 24px 0;
}}
.signatures td {{
    width: 50%;
    border: none;
    padding: 0;
    text-align: center;
    vertical-align: bottom;
}}
.signature-box {{
    position: relative;
    height: 24mm;
    padding: 0 12px;
    background: #ffffff;
}}
.line {{
    position: absolute;
    left: 12px;
    right: 12px;
    bottom: 0;
    border-top: 1px solid #475569;
    padding-top: 7px;
    color: #475569;
    font-size: 9px;
    font-weight: 700;
}}
.footer {{
    margin-top: 28px;
    border-top: 1px solid #e2e8f0;
    padding-top: 7px;
    color: #94a3b8;
    font-size: 8px;
    text-align: center;
}}
</style>
</head>
<body>
<div class="sheet">
<div class="header">
  <div class="brand">
    {logo}
    <div class="store">{escape(store_name)}</div>
    <div class="contact">{escape(contact)}</div>
  </div>
  <div class="document">
    <div class="document-title">{escape(title)}</div>
    <div class="order-number">OS {escape(str(order['number']))}</div>
    <div class="meta">Entrada: {escape(self._format_date(order['created_at']))}</div>
  </div>
</div>

<div class="section">
  <div class="section-title">Dados do cliente</div>
  <div class="grid">
    <div class="grid-row">
      <div class="grid-cell"><div class="label">Nome</div><div class="value">{escape(str(order['client_name']))}</div></div>
      <div class="grid-cell"><div class="label">Telefone</div><div class="value">{escape(str(order['client_phone'] or '-'))}</div></div>
    </div>
    <div class="grid-row">
      <div class="grid-cell"><div class="label">CPF</div><div class="value">{escape(str(order['client_cpf'] or '-'))}</div></div>
      <div class="grid-cell"><div class="label">Técnico</div><div class="value">{escape(str(order['technician_name'] or 'Não definido'))}</div></div>
    </div>
  </div>
</div>

<div class="section">
  <div class="section-title">Dados do aparelho</div>
  <div class="grid">
    <div class="grid-row">
      <div class="grid-cell"><div class="label">Marca</div><div class="value">{escape(str(order['brand'] or '-'))}</div></div>
      <div class="grid-cell"><div class="label">Modelo</div><div class="value">{escape(str(order['model'] or '-'))}</div></div>
    </div>
    <div class="grid-row">
      <div class="grid-cell"><div class="label">Cor</div><div class="value">{escape(str(order['color'] or '-'))}</div></div>
      <div class="grid-cell"><div class="label">IMEI</div><div class="value">{escape(str(order['imei'] or '-'))}</div></div>
    </div>
  </div>
  <div class="text-box"><div class="label">Estado do aparelho</div><div class="value">{escape(str(order['device_condition'] or '-'))}</div></div>
  <div class="text-box"><div class="label">Itens recebidos</div><div class="value">{escape(str(order['received_items'] or '-'))}</div></div>
</div>

<div class="section">
  <div class="section-title">Problema e serviço solicitado</div>
  <div class="text-box"><div class="label">Problema informado</div><div class="value">{escape(str(order['problem_reported'] or '-'))}</div></div>
  <div class="text-box"><div class="label">Serviço solicitado</div><div class="value">{escape(str(order['requested_service'] or '-'))}</div></div>
  <div class="text-box"><div class="label">Observações</div><div class="value">{escape(str(order['observations'] or '-'))}</div></div>
</div>

<div class="section">
  <div class="section-title">Serviços e peças</div>
  <table>
    <thead><tr><th>Tipo</th><th>Descrição</th><th>Qtd.</th><th>Valor unitário</th><th>Total</th></tr></thead>
    <tbody>{''.join(item_rows)}</tbody>
  </table>
  <div class="total">TOTAL: {self._money(order['total'])}</div>
</div>

<div class="terms">
  Declaro estar de acordo com os dados acima e autorizo o serviço solicitado.
  O aparelho poderá apresentar falhas não identificadas antes da intervenção.
  Garantia de {int(order['warranty_days'] or 0)} dias para o serviço realizado.
</div>

<table class="signatures">
  <tr>
    <td><div class="signature-box"><div class="line">Assinatura do cliente</div></div></td>
    <td><div class="signature-box"><div class="line">Assinatura do atendente</div></div></td>
  </tr>
</table>
<div class="footer">Documento gerado pelo Gestão Inteligente • Impressão em formato A4</div>
</div>
</body>
</html>
"""

    def build_report_pdf(self, order_id: int, path: str, report_type: str = "ENTRY") -> None:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_CENTER, TA_RIGHT
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import (
            Image,
            Paragraph,
            SimpleDocTemplate,
            Spacer,
            Table,
            TableStyle,
        )

        order = self.get_order(order_id)
        if order is None:
            raise ValueError("Ordem de serviço não encontrada.")
        items = self.get_items(order_id)
        company = self.db.fetch_one("SELECT * FROM company_config WHERE id = 1")
        title = "TERMO DE ENTRADA" if report_type == "ENTRY" else "TERMO DE ENTREGA"
        store_name = (
            str(company["fantasy_name"] or company["legal_name"] or "Gestão Inteligente").strip()
            if company
            else "Gestão Inteligente"
        )
        address = str(company["address"] or "").strip() if company else ""
        phone = str(company["phone"] or "").strip() if company else ""
        cnpj = str(company["cnpj"] or "").strip() if company else ""
        logo_path = str(company["logo_path"] or "").strip() if company else ""

        styles = getSampleStyleSheet()
        normal = ParagraphStyle(
            "ServiceNormal",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=8.5,
            leading=11,
            textColor=colors.HexColor("#1f2937"),
        )
        label = ParagraphStyle(
            "ServiceLabel",
            parent=normal,
            fontSize=7,
            leading=9,
            textColor=colors.HexColor("#64748b"),
            uppercase=True,
        )
        section = ParagraphStyle(
            "ServiceSection",
            parent=normal,
            fontSize=8,
            leading=10,
            textColor=colors.HexColor("#3730a3"),
            fontName="Helvetica-Bold",
        )
        title_style = ParagraphStyle(
            "ServiceTitle",
            parent=styles["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=15,
            leading=18,
            textColor=colors.HexColor("#4f46e5"),
            alignment=TA_RIGHT,
        )
        store_style = ParagraphStyle(
            "ServiceStore",
            parent=styles["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=17,
            leading=20,
            textColor=colors.HexColor("#111827"),
        )

        def para(text: str, style=normal) -> Paragraph:
            return Paragraph(escape(str(text)).replace("\n", "<br/>"), style)

        def section_header(text: str) -> Table:
            table = Table([[para(text.upper(), section)]], colWidths=[174 * mm])
            table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eef2ff")),
                        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#c7d2fe")),
                        ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor("#4f46e5")),
                        ("LEFTPADDING", (0, 0), (-1, -1), 7),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                        ("TOPPADDING", (0, 0), (-1, -1), 5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ]
                )
            )
            return table

        def field(label_text: str, value: str) -> list:
            return [para(label_text.upper(), label), para(value or "-", normal)]

        story = []
        header_left = []
        if logo_path and Path(logo_path).is_file():
            header_left.append(Image(logo_path, width=36 * mm, height=13 * mm))
        header_left.append(para(store_name, store_style))
        contact = " • ".join(value for value in (address, phone, cnpj) if value)
        if contact:
            header_left.append(para(contact, label))
        header_right = [
            para(title, title_style),
            para(f"OS {order['number']}", normal),
            para(f"Entrada: {self._format_date(order['created_at'])}", normal),
        ]
        header = Table(
            [[header_left, header_right]],
            colWidths=[105 * mm, 69 * mm],
        )
        header.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                    ("LINEBELOW", (0, 0), (-1, -1), 2, colors.HexColor("#4f46e5")),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                ]
            )
        )
        story.extend((header, Spacer(1, 6 * mm)))

        story.append(section_header("Dados do cliente"))
        client_grid = Table(
            [
                field("Nome", str(order["client_name"])) + field("Telefone", str(order["client_phone"] or "-")),
                field("CPF", str(order["client_cpf"] or "-")) + field("Técnico", str(order["technician_name"] or "Não definido")),
            ],
            colWidths=[43.5 * mm, 43.5 * mm, 43.5 * mm, 43.5 * mm],
        )
        client_grid.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                    ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(client_grid)

        story.extend((Spacer(1, 4 * mm), section_header("Dados do aparelho")))
        device_grid = Table(
            [
                field("Marca", str(order["brand"] or "-")) + field("Modelo", str(order["model"] or "-")),
                field("Cor", str(order["color"] or "-")) + field("IMEI", str(order["imei"] or "-")),
                [para("ESTADO DO APARELHO", label), para(str(order["device_condition"] or "-"), normal), "", ""],
                [para("ITENS RECEBIDOS", label), para(str(order["received_items"] or "-"), normal), "", ""],
            ],
            colWidths=[43.5 * mm, 43.5 * mm, 43.5 * mm, 43.5 * mm],
        )
        device_grid.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                    ("SPAN", (1, 2), (3, 2)),
                    ("SPAN", (1, 3), (3, 3)),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(device_grid)

        story.extend((Spacer(1, 4 * mm), section_header("Problema e serviço solicitado")))
        problem_grid = Table(
            [
                [para("PROBLEMA INFORMADO", label), para(str(order["problem_reported"] or "-"), normal)],
                [para("SERVIÇO SOLICITADO", label), para(str(order["requested_service"] or "-"), normal)],
                [para("OBSERVAÇÕES", label), para(str(order["observations"] or "-"), normal)],
            ],
            colWidths=[40 * mm, 134 * mm],
        )
        problem_grid.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(problem_grid)

        story.extend((Spacer(1, 4 * mm), section_header("Serviços e peças")))
        item_rows = [
            [
                para("Tipo"),
                para("Descrição"),
                para("Qtd."),
                para("Valor unitário"),
                para("Total"),
            ]
        ]
        for item in items:
            item_rows.append(
                [
                    para("Mão de obra" if item["item_type"] == "MAO_OBRA" else "Peça"),
                    para(str(item["description"])),
                    para(f"{float(item['qty']):g}"),
                    para(self._money(item["unit_price"])),
                    para(self._money(item["line_total"])),
                ]
            )
        if len(item_rows) == 1:
            item_rows.append([para("Nenhum item informado.", normal), "", "", "", ""])
        items_table = Table(
            item_rows,
            colWidths=[27 * mm, 75 * mm, 18 * mm, 27 * mm, 27 * mm],
            repeatRows=1,
        )
        items_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f8fafc")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#475569")),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                    ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(items_table)

        total_table = Table(
            [[para("TOTAL", label), para(self._money(order["total"]), normal)]],
            colWidths=[135 * mm, 39 * mm],
        )
        total_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                    ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                    ("FONTNAME", (1, 0), (1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (1, 0), (1, 0), 12),
                    ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ]
            )
        )
        story.extend((Spacer(1, 3 * mm), total_table, Spacer(1, 4 * mm)))

        terms = Table(
            [[para(
                "Declaro estar de acordo com os dados acima e autorizo o serviço solicitado. "
                "O aparelho poderá apresentar falhas não identificadas antes da intervenção. "
                f"Garantia de {int(order['warranty_days'] or 0)} dias para o serviço realizado.",
                normal,
            )]],
            colWidths=[174 * mm],
        )
        terms.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fff7ed")),
                    ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor("#f59e0b")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 9),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ]
            )
        )
        story.extend((terms, Spacer(1, 14 * mm)))

        signatures = Table(
            [
                ["", ""],
                [para("Assinatura do cliente", normal), para("Assinatura do atendente", normal)],
            ],
            colWidths=[87 * mm, 87 * mm],
            rowHeights=[18 * mm, None],
        )
        signatures.setStyle(
            TableStyle(
                [
                    ("LINEBELOW", (0, 0), (0, 0), 0.8, colors.HexColor("#475569")),
                    ("LINEBELOW", (1, 0), (1, 0), 0.8, colors.HexColor("#475569")),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 15),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 15),
                ]
            )
        )
        story.append(signatures)

        document = SimpleDocTemplate(
            path,
            pagesize=A4,
            leftMargin=18 * mm,
            rightMargin=18 * mm,
            topMargin=14 * mm,
            bottomMargin=14 * mm,
            title=f"{title} - {order['number']}",
        )
        document.build(story)

    @staticmethod
    def _format_date(value: str) -> str:
        try:
            return datetime.fromisoformat(str(value)).strftime("%d/%m/%Y %H:%M")
        except ValueError:
            return str(value)

    @staticmethod
    def _money(value: float) -> str:
        text = f"{float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"R$ {text}"
