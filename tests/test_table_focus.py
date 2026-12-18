from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QStyle, QStyleOptionViewItem, QTableWidgetItem

from app.ui.main_window import (
    CashFlowPage,
    ClientsPage,
    ProductsPage,
    SuppliersPage,
    UsersPage,
)
from app.ui.main_window import _NoFocusDelegate


def test_tabelas_de_gestao_nao_exibem_foco_de_celula(qapp, db, user):
    pages = (
        ProductsPage(db, user),
        ClientsPage(db),
        SuppliersPage(db),
        CashFlowPage(db),
        UsersPage(db),
    )

    tables = [page.table for page in pages]
    tables.append(pages[-1].sales_table)

    assert all(table.focusPolicy() == Qt.FocusPolicy.NoFocus for table in tables)
    assert all(isinstance(table.itemDelegate(), _NoFocusDelegate) for table in tables)


def test_selecao_remove_indice_atual_sem_apagar_selecao(qapp, db, user):
    page = ProductsPage(db, user)
    table = page.table
    table.setRowCount(1)
    table.setColumnCount(1)
    table.setItem(0, 0, QTableWidgetItem("Produto"))
    table.selectRow(0)

    table.selectRow(0)
    qapp.processEvents()

    assert table.currentItem() is None
    assert len(table.selectedItems()) == 1


def test_delegate_remove_estado_foco_do_item(qapp, db, user):
    page = ProductsPage(db, user)
    table = page.table
    table.setRowCount(1)
    table.setColumnCount(1)
    table.setItem(0, 0, QTableWidgetItem("Produto"))
    table.selectRow(0)

    option = QStyleOptionViewItem()
    table.itemDelegate().initStyleOption(option, table.model().index(0, 0))

    assert not option.state & QStyle.StateFlag.State_HasFocus
