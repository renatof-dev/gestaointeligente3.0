from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QDate, QMarginsF, Qt
from PySide6.QtGui import QPageLayout, QPageSize, QTextDocument
from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.database import Database
from app.services.auth_service import AuthUser
from app.services.printer_service import PrinterService
from app.services.sales_service import SalesService
from app.services.service_order_service import ServiceOrderService, VALID_STATUSES


def _fmt_money(value: float) -> str:
    text = f"{float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {text}"


def _apply_table_preset(table: QTableWidget) -> None:
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)


class ServiceOrderPage(QWidget):
    def __init__(self, db: Database, user: AuthUser, sales_service: SalesService) -> None:
        super().__init__()
        self.setObjectName("ManagementPage")
        self.db = db
        self.user = user
        self.service = ServiceOrderService(db)
        self.printer = PrinterService()
        self._build()
        self.refresh()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)

        header = QHBoxLayout()
        heading = QVBoxLayout()
        heading.setSpacing(3)
        title = QLabel("Assistência Técnica")
        title.setObjectName("ProductsPageTitle")
        subtitle = QLabel("Ordens de serviço, aparelhos, peças, mão de obra e entrega.")
        subtitle.setObjectName("PageSubtitle")
        heading.addWidget(title)
        heading.addWidget(subtitle)
        header.addLayout(heading, 1)

        btn_new = QPushButton("＋  Nova Ordem de Serviço")
        btn_new.setObjectName("ProductsNewButton")
        btn_new.clicked.connect(lambda: self.open_dialog())
        header.addWidget(btn_new)
        root.addLayout(header)

        metrics = QHBoxLayout()
        self.metric_total = self._metric("0", "TOTAL DE OS")
        self.metric_open = self._metric("0", "EM ABERTO")
        self.metric_revenue = self._metric("R$ 0,00", "RECEITA FINALIZADA")
        self.metric_labor = self._metric("R$ 0,00", "MÃO DE OBRA")
        for metric in (self.metric_total, self.metric_open, self.metric_revenue, self.metric_labor):
            metrics.addWidget(metric, 1)
        root.addLayout(metrics)

        toolbar = QFrame()
        toolbar.setObjectName("ProductsToolbar")
        toolbar_layout = QHBoxLayout(toolbar)
        toolbar_layout.setContentsMargins(18, 12, 18, 12)
        toolbar_layout.setSpacing(10)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar por OS, cliente, telefone, modelo ou IMEI...")
        self.search.textChanged.connect(self.refresh)
        toolbar_layout.addWidget(self.search, 1)
        self._quick_status = ""
        self.status_filter = QComboBox()
        self.status_filter.addItem("Todos os status", "")
        for status in VALID_STATUSES:
            self.status_filter.addItem(status.replace("_", " ").title(), status)
        self.status_filter.currentIndexChanged.connect(self._on_status_filter_changed)
        toolbar_layout.addWidget(self.status_filter)
        root.addWidget(toolbar)

        quick_filters = QFrame()
        quick_filters.setObjectName("ServiceOrderQuickFilters")
        quick_layout = QHBoxLayout(quick_filters)
        quick_layout.setContentsMargins(0, 0, 0, 0)
        quick_layout.setSpacing(8)
        quick_layout.addWidget(QLabel("Filtros rápidos"))
        self.quick_filter_buttons = {}
        for label, status in (
            ("Todos", ""),
            ("Em aberto", "OPEN"),
            ("Em reparo", "EM_REPARO"),
            ("Aguardando peça", "AGUARDANDO_PECA"),
            ("Pronto", "PRONTO"),
            ("Entregue", "ENTREGUE"),
        ):
            button = QPushButton(label)
            button.setObjectName("ServiceOrderQuickFilter")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, value=status: self._set_quick_filter(value))
            quick_layout.addWidget(button)
            self.quick_filter_buttons[status] = button
        quick_layout.addStretch(1)
        self.result_count = QLabel("0 ordens encontradas")
        self.result_count.setObjectName("ServiceOrderResultCount")
        quick_layout.addWidget(self.result_count)
        root.addWidget(quick_filters)

        self.table = QTableWidget(0, 10)
        self.table.setObjectName("ServiceOrdersTable")
        self.table.setHorizontalHeaderLabels(
            [
                "OS",
                "CLIENTE",
                "APARELHO",
                "IMEI",
                "STATUS",
                "TÉCNICO",
                "PREVISÃO",
                "TOTAL",
                "ENTRADA",
                "AÇÕES",
            ]
        )
        _apply_table_preset(self.table)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.itemDoubleClicked.connect(lambda: self.open_dialog(self._selected_order_id()))
        self.table.verticalHeader().setDefaultSectionSize(58)
        self.table.horizontalHeader().setFixedHeight(44)
        self.table.setColumnWidth(0, 135)
        self.table.setColumnWidth(1, 180)
        self.table.setColumnWidth(2, 220)
        self.table.setColumnWidth(3, 150)
        self.table.setColumnWidth(4, 160)
        self.table.setColumnWidth(5, 110)
        self.table.setColumnWidth(6, 110)
        self.table.setColumnWidth(7, 110)
        self.table.setColumnWidth(8, 110)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(4, 160)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(8, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(9, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(9, 96)
        root.addWidget(self.table, 1)

        actions = QHBoxLayout()
        btn_edit = QPushButton("Abrir / editar")
        btn_edit.clicked.connect(lambda: self.open_dialog(self._selected_order_id()))
        btn_report = QPushButton("Imprimir termo")
        btn_report.clicked.connect(self.print_report)
        btn_finalize = QPushButton("Finalizar cobrança")
        btn_finalize.setObjectName("SuccessButton")
        btn_finalize.clicked.connect(self.finalize_selected)
        btn_deliver = QPushButton("Registrar entrega")
        btn_deliver.clicked.connect(self.deliver_selected)
        actions.addWidget(btn_edit)
        actions.addWidget(btn_report)
        actions.addStretch(1)
        actions.addWidget(btn_finalize)
        actions.addWidget(btn_deliver)
        root.addLayout(actions)

    def _metric(self, value: str, caption: str) -> QFrame:
        card = QFrame()
        card.setObjectName("ProductMetricCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 12, 16, 12)
        value_label = QLabel(value)
        value_label.setStyleSheet("font-size:24px;font-weight:800;color:#0f172a;")
        caption_label = QLabel(caption)
        caption_label.setStyleSheet("font-size:11px;font-weight:700;color:#64748b;")
        layout.addWidget(value_label)
        layout.addWidget(caption_label)
        card.value_label = value_label
        return card

    def refresh(self) -> None:
        status = self._quick_status or str(self.status_filter.currentData() or "")
        rows = self.service.list_orders(status=status, search=self.search.text())
        self.table.setRowCount(0)
        for row in rows:
            table_row = self.table.rowCount()
            self.table.insertRow(table_row)
            values = (
                str(row["number"]),
                str(row["client_name"]),
                f"{row['brand'] or ''} {row['model'] or ''}".strip(),
                str(row["imei"] or ""),
                "",
                str(row["technician_name"]),
                self._format_date(row["expected_date"]) if row["expected_date"] else "-",
                _fmt_money(row["total"]),
                self._format_date(row["created_at"]),
                "",
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, int(row["id"]))
                self.table.setItem(table_row, column, item)

            status = str(row["status"])
            status_badge = QLabel(status.replace("_", " ").title())
            status_badge.setObjectName("ServiceOrderStatus")
            status_badge.setProperty("status", status)
            status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            status_badge.setMinimumHeight(30)
            status_badge.setWordWrap(True)
            status_badge.setMaximumWidth(150)
            self.table.setCellWidget(table_row, 4, status_badge)

            due_label = self.table.item(table_row, 6)
            if due_label is not None and row["expected_date"] and status not in ("ENTREGUE", "CANCELADO"):
                try:
                    due_date = datetime.fromisoformat(str(row["expected_date"])).date()
                    if due_date < datetime.now().date():
                        due_label.setForeground(Qt.GlobalColor.red)
                        due_label.setToolTip("Previsão atrasada")
                except ValueError:
                    pass

            actions_button = QToolButton()
            actions_button.setObjectName("ServiceOrderActionsButton")
            actions_button.setText("Ações")
            actions_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            actions_button.setCursor(Qt.CursorShape.PointingHandCursor)
            menu = QMenu(actions_button)
            menu.addAction(
                "Abrir / editar",
                lambda _=False, order_id=int(row["id"]): self.open_dialog(order_id),
            )
            menu.addAction(
                "Finalizar cobrança",
                lambda _=False, order_id=int(row["id"]): self.finalize_selected(order_id),
            )
            menu.addAction(
                "Registrar entrega",
                lambda _=False, order_id=int(row["id"]): self.deliver_selected(order_id),
            )
            actions_button.setMenu(menu)
            self.table.setCellWidget(table_row, 9, actions_button)

        self.result_count.setText(f"{len(rows)} {'ordem encontrada' if len(rows) == 1 else 'ordens encontradas'}")
        current_status = self._quick_status
        for value, button in self.quick_filter_buttons.items():
            button.setChecked(value == current_status)

        all_orders = self.service.list_orders()
        open_orders = sum(1 for order in all_orders if order["status"] not in ("ENTREGUE", "CANCELADO"))
        finalized = [order for order in all_orders if order["sale_id"]]
        labor = self.db.fetch_one(
            """
            SELECT COALESCE(SUM(si.line_total),0) AS total
            FROM sale_items si
            JOIN sales s ON s.id = si.sale_id
            WHERE si.item_type = 'LABOR' AND s.status <> 'CANCELADA'
            """
        )
        self.metric_total.value_label.setText(str(len(all_orders)))
        self.metric_open.value_label.setText(str(open_orders))
        self.metric_revenue.value_label.setText(
            _fmt_money(sum(float(order["total"] or 0) for order in finalized))
        )
        self.metric_labor.value_label.setText(_fmt_money(labor["total"] if labor else 0))

    def _selected_order_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return int(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def open_dialog(self, order_id: int | None = None) -> None:
        dialog = ServiceOrderDialog(self.db, self.user, self.service, order_id, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh()

    def print_report(self) -> None:
        order_id = self._selected_order_id()
        if order_id is None:
            QMessageBox.warning(self, "Assistência", "Selecione uma ordem de serviço.")
            return
        try:
            html = self.service.build_report_html(order_id, "ENTRY")
        except ValueError as exc:
            QMessageBox.warning(self, "Assistência", str(exc))
            return
        _show_service_report_preview(self, html, self.service, order_id)

    def finalize_selected(self, order_id: int | None = None) -> None:
        order_id = order_id or self._selected_order_id()
        if order_id is None:
            QMessageBox.warning(self, "Assistência", "Selecione uma ordem de serviço.")
            return
        order = self.service.get_order(order_id)
        if order is None:
            return
        if order["sale_id"]:
            QMessageBox.information(self, "Assistência", "Esta ordem já foi faturada.")
            return
        dialog = FinalizeServiceOrderDialog(order["total"], self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        payment_method = dialog.payment_method()
        additional_discount = dialog.discount()
        try:
            preview = self.service.preview_order(
                order_id,
                payment_method=payment_method,
                discount_total=additional_discount,
            )
            if payment_method == "PIX":
                from app.ui.main_window import show_pix_qr_dialog

                if not show_pix_qr_dialog(self, self.db, float(preview["net_total"])):
                    return
            sale_id = self.service.finalize_order(
                order_id,
                user_id=self.user.id,
                payment_method=payment_method,
                discount_total=additional_discount,
            )
        except Exception as exc:
            QMessageBox.warning(self, "Assistência", str(exc))
            return
        QMessageBox.information(self, "Assistência", f"Venda #{sale_id} criada com sucesso.")
        from app.ui.main_window import _build_receipt_text, _show_receipt_preview

        receipt_text = _build_receipt_text(self.db, sale_id, preview)
        _show_receipt_preview(self, self.db, self.printer, sale_id, receipt_text)
        self.refresh()

    def deliver_selected(self, order_id: int | None = None) -> None:
        order_id = order_id or self._selected_order_id()
        if order_id is None:
            QMessageBox.warning(self, "Assistência", "Selecione uma ordem de serviço.")
            return
        try:
            self.service.update_status(order_id, "ENTREGUE", self.user.id, "Aparelho entregue")
        except ValueError as exc:
            QMessageBox.warning(self, "Assistência", str(exc))
            return
        QMessageBox.information(self, "Assistência", "Entrega registrada.")
        self.refresh()

    def _set_quick_filter(self, status: str) -> None:
        self._quick_status = status
        index = self.status_filter.findData(status if status != "OPEN" else "")
        self.status_filter.setCurrentIndex(index)
        self.refresh()

    def _on_status_filter_changed(self) -> None:
        selected = str(self.status_filter.currentData() or "")
        if selected:
            self._quick_status = selected
        elif self._quick_status != "OPEN":
            self._quick_status = ""
        self.refresh()

    @staticmethod
    def _format_date(value: str) -> str:
        try:
            return datetime.fromisoformat(str(value)).strftime("%d/%m/%Y")
        except ValueError:
            return str(value)


class ServiceOrderDialog(QDialog):
    def __init__(
        self,
        db: Database,
        user: AuthUser,
        service: ServiceOrderService,
        order_id: int | None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.user = user
        self.service = service
        self.order_id = order_id
        self.pending_items: list[dict] = []
        self.setWindowTitle("Ordem de Serviço")
        self.setMinimumSize(760, 560)
        self.resize(760, 560)
        self._build()
        self._load()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll_content = QWidget()
        content_layout = QVBoxLayout(scroll_content)
        content_layout.setContentsMargins(4, 4, 12, 4)
        content_layout.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(10)
        form.setHorizontalSpacing(18)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.client_combo = QComboBox()
        self.client_combo.addItem("Consumidor Final", None)
        for client in self.db.fetch_all("SELECT id,name,phone FROM clients ORDER BY name"):
            label = f"{client['name']} - {client['phone']}" if client["phone"] else str(client["name"])
            self.client_combo.addItem(label, int(client["id"]))

        self.technician_combo = QComboBox()
        self.technician_combo.addItem("Não definido", None)
        for technician in self.db.fetch_all(
            "SELECT id,name FROM users WHERE active=1 ORDER BY name"
        ):
            self.technician_combo.addItem(str(technician["name"]), int(technician["id"]))

        self.status_combo = QComboBox()
        for status in VALID_STATUSES:
            self.status_combo.addItem(status.replace("_", " ").title(), status)

        self.brand = QLineEdit()
        self.model = QLineEdit()
        self.color = QLineEdit()
        self.imei = QLineEdit()
        self.condition = QTextEdit()
        self.condition.setMaximumHeight(70)
        self.received = QLineEdit()
        self.problem = QTextEdit()
        self.problem.setMaximumHeight(80)
        self.requested = QTextEdit()
        self.requested.setMaximumHeight(80)
        self.observations = QTextEdit()
        self.observations.setMaximumHeight(80)
        self.warranty = QSpinBox()
        self.warranty.setRange(0, 3650)
        self.warranty.setValue(90)
        self.expected = QDateEdit()
        self.expected.setCalendarPopup(True)
        self.expected.setDate(QDate.currentDate().addDays(7))
        self.discount = QDoubleSpinBox()
        self.discount.setPrefix("R$ ")
        self.discount.setRange(0, 999999)
        self.discount.setDecimals(2)

        form.addRow("Cliente", self.client_combo)
        form.addRow("Técnico", self.technician_combo)
        form.addRow("Status", self.status_combo)
        form.addRow("Marca", self.brand)
        form.addRow("Modelo", self.model)
        form.addRow("Cor", self.color)
        form.addRow("IMEI", self.imei)
        form.addRow("Estado do aparelho", self.condition)
        form.addRow("Itens recebidos", self.received)
        form.addRow("Problema informado", self.problem)
        form.addRow("Serviço solicitado", self.requested)
        form.addRow("Observações", self.observations)
        form.addRow("Garantia (dias)", self.warranty)
        form.addRow("Previsão", self.expected)
        form.addRow("Desconto", self.discount)
        for field in (
            self.client_combo,
            self.technician_combo,
            self.status_combo,
            self.brand,
            self.model,
            self.color,
            self.imei,
            self.condition,
            self.received,
            self.problem,
            self.requested,
            self.observations,
            self.warranty,
            self.expected,
            self.discount,
        ):
            label = form.labelForField(field)
            if label is not None:
                label.setMinimumWidth(150)
                label.setWordWrap(True)
        content_layout.addLayout(form)

        item_header = QHBoxLayout()
        item_header.addWidget(QLabel("Peças e mão de obra"))
        item_header.addStretch(1)
        btn_product = QPushButton("Adicionar peça")
        btn_product.clicked.connect(self.add_product)
        btn_labor = QPushButton("Adicionar mão de obra")
        btn_labor.clicked.connect(self.add_labor)
        btn_remove = QPushButton("Remover selecionado")
        btn_remove.clicked.connect(self.remove_item)
        for button in (btn_product, btn_labor, btn_remove):
            button.setMinimumWidth(150)
            button.setMinimumHeight(36)
        item_header.addWidget(btn_product)
        item_header.addWidget(btn_labor)
        item_header.addWidget(btn_remove)
        content_layout.addLayout(item_header)

        self.items_table = QTableWidget(0, 5)
        self.items_table.setHorizontalHeaderLabels(["TIPO", "DESCRIÇÃO", "QTD.", "UNITÁRIO", "TOTAL"])
        _apply_table_preset(self.items_table)
        self.items_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.items_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.items_table.setColumnWidth(0, 120)
        self.items_table.setColumnWidth(1, 470)
        self.items_table.setColumnWidth(2, 90)
        self.items_table.setColumnWidth(3, 130)
        content_layout.addWidget(self.items_table, 1)

        scroll.setWidget(scroll_content)
        layout.addWidget(scroll, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _load(self) -> None:
        if self.order_id is None:
            return
        order = self.service.get_order(self.order_id)
        if order is None:
            return
        self._set_combo_value(self.client_combo, order["client_id"])
        self._set_combo_value(self.technician_combo, order["technician_id"])
        self._set_combo_value(self.status_combo, order["status"])
        self.brand.setText(str(order["brand"] or ""))
        self.model.setText(str(order["model"] or ""))
        self.color.setText(str(order["color"] or ""))
        self.imei.setText(str(order["imei"] or ""))
        self.condition.setPlainText(str(order["device_condition"] or ""))
        self.received.setText(str(order["received_items"] or ""))
        self.problem.setPlainText(str(order["problem_reported"] or ""))
        self.requested.setPlainText(str(order["requested_service"] or ""))
        self.observations.setPlainText(str(order["observations"] or ""))
        self.warranty.setValue(int(order["warranty_days"] or 90))
        self.discount.setValue(float(order["discount_total"] or 0))
        if order["expected_date"]:
            try:
                self.expected.setDate(QDate.fromString(str(order["expected_date"]), "yyyy-MM-dd"))
            except Exception:
                pass
        self._reload_items()

    @staticmethod
    def _set_combo_value(combo: QComboBox, value) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _reload_items(self) -> None:
        items = self.service.get_items(self.order_id) if self.order_id else self.pending_items
        self.items_table.setRowCount(0)
        for item in items:
            row = self.items_table.rowCount()
            self.items_table.insertRow(row)
            values = (
                "MÃO DE OBRA" if item["item_type"] == "MAO_OBRA" else "PEÇA",
                str(item["description"]),
                f"{float(item['qty']):g}",
                _fmt_money(item["unit_price"]),
                _fmt_money(item["line_total"]),
            )
            for column, value in enumerate(values):
                table_item = QTableWidgetItem(value)
                if column == 0:
                    table_item.setData(Qt.ItemDataRole.UserRole, int(item["id"]) if item.get("id") else None)
                self.items_table.setItem(row, column, table_item)

    def add_product(self) -> None:
        dialog = ProductItemDialog(self.db, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        product_id, qty, unit_price = dialog.values()
        if self.order_id is None:
            product = self.db.fetch_one(
                "SELECT name,cost_price FROM products WHERE id=?", (product_id,)
            )
            self.pending_items.append(
                {
                    "product_id": product_id,
                    "item_type": "PECA",
                    "description": str(product["name"]),
                    "qty": qty,
                    "unit_cost": float(product["cost_price"]),
                    "unit_price": unit_price,
                    "line_total": round(qty * unit_price, 2),
                }
            )
        else:
            self.service.add_product_item(self.order_id, product_id, qty, unit_price)
        self._reload_items()

    def add_labor(self) -> None:
        dialog = LaborItemDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        description, price = dialog.values()
        if self.order_id is None:
            self.pending_items.append(
                {
                    "item_type": "MAO_OBRA",
                    "description": description,
                    "qty": 1.0,
                    "unit_cost": 0.0,
                    "unit_price": price,
                    "line_total": price,
                }
            )
        else:
            self.service.add_labor_item(self.order_id, description, price)
        self._reload_items()

    def remove_item(self) -> None:
        row = self.items_table.currentRow()
        if row < 0:
            return
        item = self.items_table.item(row, 0)
        item_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        if self.order_id is not None and item_id is not None:
            self.service.delete_item(self.order_id, int(item_id))
        elif self.order_id is None:
            self.pending_items.pop(row)
        self._reload_items()

    def save(self) -> None:
        if not self.model.text().strip() and not self.imei.text().strip():
            QMessageBox.warning(self, "Assistência", "Informe o modelo ou o IMEI do aparelho.")
            return
        data = {
            "client_id": self.client_combo.currentData(),
            "technician_id": self.technician_combo.currentData(),
            "brand": self.brand.text(),
            "model": self.model.text(),
            "color": self.color.text(),
            "imei": self.imei.text(),
            "device_condition": self.condition.toPlainText(),
            "received_items": self.received.text(),
            "problem_reported": self.problem.toPlainText(),
            "requested_service": self.requested.toPlainText(),
            "observations": self.observations.toPlainText(),
            "warranty_days": self.warranty.value(),
            "expected_date": self.expected.date().toString("yyyy-MM-dd"),
            "discount_total": self.discount.value(),
        }
        try:
            if self.order_id is None:
                self.order_id = self.service.create_order(
                    user_id=self.user.id,
                    **data,
                )
                for item in self.pending_items:
                    if item["item_type"] == "MAO_OBRA":
                        self.service.add_labor_item(
                            self.order_id, item["description"], item["unit_price"]
                        )
                    else:
                        self.service.add_product_item(
                            self.order_id,
                            int(item["product_id"]),
                            float(item["qty"]),
                            float(item["unit_price"]),
                        )
                selected_status = str(self.status_combo.currentData())
                if selected_status != "ORCAMENTO":
                    self.service.update_status(
                        self.order_id,
                        selected_status,
                        self.user.id,
                        "Status definido na criação",
                    )
            else:
                self.service.update_order(self.order_id, **data)
                current_status = str(self.service.get_order(self.order_id)["status"])
                selected_status = str(self.status_combo.currentData())
                if current_status != selected_status:
                    self.service.update_status(
                        self.order_id,
                        selected_status,
                        self.user.id,
                        "Status alterado na edição",
                    )
        except Exception as exc:
            QMessageBox.warning(self, "Assistência", str(exc))
            return
        self.accept()


class ProductItemDialog(QDialog):
    def __init__(self, db: Database, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Adicionar peça")
        self.db = db
        layout = QFormLayout(self)
        search_row = QHBoxLayout()
        self.product_search = QLineEdit()
        self.product_search.setPlaceholderText("Pesquisar produto por nome ou código...")
        self.product_search.setClearButtonEnabled(True)
        self.product_search.textChanged.connect(self._filter_products)
        search_icon = QLabel("🔍")
        search_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        search_icon.setFixedWidth(28)
        search_row.addWidget(search_icon)
        search_row.addWidget(self.product_search, 1)
        layout.addRow("Pesquisar", search_row)

        self.product_combo = QComboBox()
        self.product_combo.setMinimumWidth(420)
        self._products = [
            dict(product)
            for product in db.fetch_all(
                """
                SELECT id,name,barcode,cost_price,sale_price
                FROM products
                WHERE active=1
                ORDER BY name
                """
            )
        ]
        self.qty = QDoubleSpinBox()
        self.qty.setRange(0.01, 99999)
        self.qty.setDecimals(2)
        self.qty.setValue(1)
        self.unit_price = QDoubleSpinBox()
        self.unit_price.setPrefix("R$ ")
        self.unit_price.setRange(0, 999999)
        self.unit_price.setDecimals(2)
        self.product_combo.currentIndexChanged.connect(self._sync_price)
        self._filter_products("")
        layout.addRow("Produto", self.product_combo)
        layout.addRow("Quantidade", self.qty)
        layout.addRow("Preço de venda", self.unit_price)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)
        self._sync_price()

    def _filter_products(self, search: str) -> None:
        term = search.strip().lower()
        current_id = self.product_combo.currentData()
        self.product_combo.blockSignals(True)
        self.product_combo.clear()
        for product in self._products:
            searchable = f"{product['name']} {product['barcode'] or ''}".lower()
            if term and term not in searchable:
                continue
            self.product_combo.addItem(
                f"{product['name']} - {_fmt_money(product['sale_price'])}",
                int(product["id"]),
            )
        self.product_combo.blockSignals(False)

        if current_id is not None:
            index = self.product_combo.findData(current_id)
            if index >= 0:
                self.product_combo.setCurrentIndex(index)
        self._sync_price()

    def _sync_price(self) -> None:
        product_id = self.product_combo.currentData()
        product = self.db.fetch_one("SELECT sale_price FROM products WHERE id=?", (product_id,))
        if product:
            self.unit_price.setValue(float(product["sale_price"]))

    def values(self) -> tuple[int, float, float]:
        return (
            int(self.product_combo.currentData()),
            float(self.qty.value()),
            float(self.unit_price.value()),
        )


class LaborItemDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Adicionar mão de obra")
        layout = QFormLayout(self)
        self.description = QLineEdit()
        self.description.setPlaceholderText("Ex.: Troca de tela")
        self.price = QDoubleSpinBox()
        self.price.setPrefix("R$ ")
        self.price.setRange(0, 999999)
        self.price.setDecimals(2)
        layout.addRow("Serviço", self.description)
        layout.addRow("Valor", self.price)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def values(self) -> tuple[str, float]:
        return self.description.text().strip(), float(self.price.value())


class FinalizeServiceOrderDialog(QDialog):
    def __init__(self, total: float, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Finalizar cobrança da assistência")
        layout = QFormLayout(self)
        self.payment = QComboBox()
        for label, method in (
            ("Dinheiro", "DINHEIRO"),
            ("PIX", "PIX"),
            ("Cartão Débito", "DEBITO"),
            ("Cartão Crédito", "CREDITO_AVISTA"),
            ("Crédito Parcelado", "CREDITO_PARCELADO"),
        ):
            self.payment.addItem(label, method)
        self.discount_spin = QDoubleSpinBox()
        self.discount_spin.setPrefix("R$ ")
        self.discount_spin.setRange(0, max(0.0, float(total)))
        self.discount_spin.setDecimals(2)
        layout.addRow("Forma de pagamento", self.payment)
        layout.addRow("Desconto adicional", self.discount_spin)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def payment_method(self) -> str:
        return str(self.payment.currentData())

    def discount(self) -> float:
        return float(self.discount_spin.value())


def _show_service_report_preview(
    parent: QWidget,
    report_html: str,
    service: ServiceOrderService,
    order_id: int,
) -> None:
    dialog = QDialog(parent)
    dialog.setWindowTitle("Termo de assistência")
    dialog.setMinimumSize(620, 720)
    layout = QVBoxLayout(dialog)
    editor = QTextEdit()
    editor.setReadOnly(True)
    editor.setHtml(report_html)
    layout.addWidget(editor, 1)
    actions = QHBoxLayout()
    actions.addStretch(1)
    close = QPushButton("Fechar")
    close.clicked.connect(dialog.accept)
    pdf_button = QPushButton("Salvar PDF")
    pdf_button.setObjectName("SecondaryButton")
    print_button = QPushButton("Imprimir A4")
    print_button.setObjectName("SuccessButton")

    def save_pdf() -> None:
        _save_service_report_pdf(dialog, service, order_id)

    def print_report() -> None:
        if not QPrinterInfo.availablePrinterNames():
            QMessageBox.information(
                dialog,
                "Impressora",
                "Nenhuma impressora encontrada. Escolha onde salvar o PDF para enviar pelo WhatsApp.",
            )
            save_pdf()
            return
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        _configure_a4_printer(printer)
        print_dialog = QPrintDialog(printer, dialog)
        if print_dialog.exec() != QDialog.DialogCode.Accepted:
            return
        _create_a4_document(report_html).print_(printer)
        QMessageBox.information(dialog, "Impressão", "Termo enviado para impressão A4.")

    pdf_button.clicked.connect(save_pdf)
    print_button.clicked.connect(print_report)
    actions.addWidget(close)
    actions.addWidget(pdf_button)
    actions.addWidget(print_button)
    layout.addLayout(actions)
    dialog.exec()


def _save_service_report_pdf(
    parent: QWidget,
    service: ServiceOrderService,
    order_id: int,
) -> bool:
    default_name = f"OS-{datetime.now().strftime('%Y%m%d-%H%M%S')}.pdf"
    path, _ = QFileDialog.getSaveFileName(
        parent,
        "Salvar termo em PDF",
        str(Path.home() / default_name),
        "PDF (*.pdf)",
    )
    if not path:
        return False
    if not path.lower().endswith(".pdf"):
        path += ".pdf"
    try:
        service.build_report_pdf(order_id, path)
    except Exception as exc:
        QMessageBox.warning(parent, "PDF", f"Não foi possível gerar o PDF:\n{exc}")
        return False
    QMessageBox.information(parent, "PDF", f"Termo salvo em:\n{path}")
    return True


def _configure_a4_printer(printer: QPrinter) -> None:
    printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    printer.setPageMargins(QMarginsF(12, 12, 12, 12), QPageLayout.Unit.Millimeter)
    printer.setFullPage(False)


def _create_a4_document(report_html: str) -> QTextDocument:
    document = QTextDocument()
    document.setHtml(report_html)
    return document


