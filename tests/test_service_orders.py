from __future__ import annotations

from unittest import mock

from app.services.sales_service import SalesService
from app.services.service_order_service import ServiceOrderService
from PySide6.QtWidgets import QScrollArea
from app.ui.main_window import DashboardPage, MainWindow
from PySide6.QtWidgets import QToolButton

from app.ui.service_order_page import (
    FinalizeServiceOrderDialog,
    ProductItemDialog,
    ServiceOrderDialog,
    ServiceOrderPage,
)
from app.ui.service_order_page import _save_service_report_pdf


def _create_order(service: ServiceOrderService, user_id: int = 1) -> int:
    return service.create_order(
        user_id=user_id,
        client_id=None,
        technician_id=None,
        brand="Samsung",
        model="Galaxy A54",
        color="Preto",
        imei="123456789012345",
        device_condition="Tela trincada",
        received_items="Carregador",
        problem_reported="Tela sem imagem",
        requested_service="Troca de tela",
        observations="Aparelho liga normalmente",
        warranty_days=90,
        expected_date="2026-12-20",
    )


def test_os_separa_peca_e_mao_de_obra(db, user, product_factory):
    product_id = product_factory("789", "Tela A54", stock=3, price=300, cost=150)
    service = ServiceOrderService(db)
    order_id = _create_order(service, user.id)

    service.add_product_item(order_id, product_id, 1)
    service.add_labor_item(order_id, "Troca de tela", 100)

    order = service.get_order(order_id)
    items = service.get_items(order_id)

    assert order["estimated_total"] == 400
    assert order["total"] == 400
    assert [item["item_type"] for item in items] == ["PECA", "MAO_OBRA"]
    assert items[1]["unit_cost"] == 0


def test_finalizar_os_cria_venda_e_baixa_somente_peca(db, user, product_factory):
    product_id = product_factory("789", "Tela A54", stock=3, price=300, cost=150)
    service = ServiceOrderService(db)
    order_id = _create_order(service, user.id)
    service.add_product_item(order_id, product_id, 1)
    service.add_labor_item(order_id, "Troca de tela", 100)

    sale_id = service.finalize_order(
        order_id,
        user_id=user.id,
        payment_method="DINHEIRO",
    )

    order = service.get_order(order_id)
    sale = db.fetch_one("SELECT * FROM sales WHERE id=?", (sale_id,))
    sale_items = db.fetch_all(
        "SELECT item_type, description, line_total FROM sale_items WHERE sale_id=? ORDER BY id",
        (sale_id,),
    )
    product = db.fetch_one("SELECT stock_qty FROM products WHERE id=?", (product_id,))

    assert order["sale_id"] == sale_id
    assert order["status"] == "PRONTO"
    assert sale["net_total"] == 400
    assert [item["item_type"] for item in sale_items] == ["PRODUCT", "LABOR"]
    assert product["stock_qty"] == 2


def test_preview_os_mantem_valor_e_separa_mao_de_obra(db, user, product_factory):
    product_id = product_factory("789", "Tela A54", stock=3, price=300, cost=150)
    service = ServiceOrderService(db)
    order_id = _create_order(service, user.id)
    service.add_product_item(order_id, product_id, 1)
    service.add_labor_item(order_id, "Troca de tela", 100)

    preview = service.preview_order(
        order_id,
        payment_method="PIX",
        discount_total=20,
    )

    assert preview["net_total"] == 380
    assert preview["payments"][0]["method"] == "PIX"
    assert [item["item_type"] for item in preview["items"]] == ["PRODUCT", "LABOR"]


def test_relatorio_contem_dados_do_aparelho_e_assinatura(db, user):
    service = ServiceOrderService(db)
    order_id = _create_order(service, user.id)
    service.add_labor_item(order_id, "Reparo de placa", 180)

    report = service.build_report(order_id, "ENTRY")

    assert "Galaxy A54" in report
    assert "123456789012345" in report
    assert "Reparo de placa" in report
    assert "Assinatura do cliente" in report
    assert "Assinatura do atendente" in report


def test_relatorio_html_profissional_e_pdf_a4(db, user, tmp_path):
    service = ServiceOrderService(db)
    order_id = _create_order(service, user.id)
    service.add_labor_item(order_id, "Reparo de placa", 180)

    html = service.build_report_html(order_id, "ENTRY")
    pdf_path = tmp_path / "termo.pdf"
    service.build_report_pdf(order_id, str(pdf_path))

    assert "TERMO DE ENTRADA" in html
    assert "Dados do aparelho" in html
    assert "Assinatura do cliente" in html
    assert "height: 24mm" in html
    assert 'class="signatures"' in html
    assert pdf_path.is_file()
    assert pdf_path.stat().st_size > 1000


def test_botao_salvar_pdf_chama_gerador(db, user, tmp_path):
    service = ServiceOrderService(db)
    order_id = _create_order(service, user.id)
    output = tmp_path / "termo.pdf"

    with (
        mock.patch(
            "app.ui.service_order_page.QFileDialog.getSaveFileName",
            return_value=(str(output), "PDF (*.pdf)"),
        ),
        mock.patch.object(service, "build_report_pdf") as build_pdf,
        mock.patch("app.ui.service_order_page.QMessageBox.information"),
    ):
        saved = _save_service_report_pdf(None, service, order_id)

    assert saved is True
    build_pdf.assert_called_once_with(order_id, str(output))


def test_pagina_assistencia_abre(qapp, db, user):
    page = ServiceOrderPage(db, user, SalesService(db))
    page.refresh()
    assert page.table.columnCount() == 10


def test_listagem_assistencia_tem_status_e_botao(qapp, db, user):
    service = ServiceOrderService(db)
    order_id = _create_order(service, user.id)
    service.update_status(order_id, "EM_REPARO", user.id)
    page = ServiceOrderPage(db, user, SalesService(db))
    page.refresh()

    status = page.table.cellWidget(0, 4)
    action = page.table.cellWidget(0, 9)

    assert status.property("status") == "EM_REPARO"
    assert page.table.columnWidth(4) >= 160
    assert isinstance(action, QToolButton)


def test_filtros_rapidos_e_previsao(qapp, db, user):
    service = ServiceOrderService(db)
    order_id = _create_order(service, user.id)
    service.update_status(order_id, "EM_REPARO", user.id)
    page = ServiceOrderPage(db, user, SalesService(db))

    page._set_quick_filter("EM_REPARO")

    assert page.table.rowCount() == 1
    assert "1 ordem encontrada" in page.result_count.text()


def test_finalizacao_assistencia_abre_pix_e_cupom(qapp, db, user, product_factory):
    product_id = product_factory("789", "Tela A54", stock=3, price=300, cost=150)
    service = ServiceOrderService(db)
    order_id = _create_order(service, user.id)
    service.add_product_item(order_id, product_id, 1)
    service.add_labor_item(order_id, "Troca de tela", 100)

    page = ServiceOrderPage(db, user, SalesService(db))
    page.table.selectRow(0)

    with (
        mock.patch(
            "app.ui.service_order_page.FinalizeServiceOrderDialog.exec",
            return_value=1,
        ),
        mock.patch(
            "app.ui.service_order_page.FinalizeServiceOrderDialog.payment_method",
            return_value="PIX",
        ),
        mock.patch(
            "app.ui.service_order_page.FinalizeServiceOrderDialog.discount",
            return_value=0,
        ),
        mock.patch(
            "app.ui.main_window.show_pix_qr_dialog",
            return_value=True,
        ) as show_pix,
        mock.patch(
            "app.ui.main_window._build_receipt_text",
            return_value="CUPOM TESTE",
        ),
        mock.patch("app.ui.main_window._show_receipt_preview") as show_receipt,
        mock.patch("app.ui.service_order_page.QMessageBox.information"),
    ):
        page.finalize_selected()

    assert show_pix.call_args.args[2] == 400
    assert show_receipt.called


def test_menu_principal_exibe_assistencia(qapp, db, user):
    window = MainWindow(db, user)
    assert "Assistência" in window.pages


def test_dialogo_cria_os_com_status_aprovado(qapp, db, user):
    service = ServiceOrderService(db)
    dialog = ServiceOrderDialog(db, user, service, None)
    dialog.model.setText("Galaxy A54")
    dialog.status_combo.setCurrentIndex(dialog.status_combo.findData("APROVADO"))
    dialog.save()

    order = service.get_order(1)
    assert order["status"] == "APROVADO"


def test_dialogo_assistencia_usa_layout_amplo(qapp, db, user):
    dialog = ServiceOrderDialog(db, user, ServiceOrderService(db), None)

    assert dialog.minimumWidth() == 760
    assert dialog.width() == 760
    scroll = dialog.findChild(QScrollArea)
    assert scroll is not None
    assert scroll.widgetResizable()


def test_dialogo_finalizacao_retorna_desconto(qapp):
    dialog = FinalizeServiceOrderDialog(100)
    dialog.discount_spin.setValue(12.50)

    assert dialog.discount() == 12.50


def test_selecao_peca_pesquisa_por_nome_e_codigo(qapp, db, user, product_factory):
    product_factory("789000001", "Tela Galaxy", stock=2, price=250, cost=120)
    product_factory("789000002", "Bateria iPhone", stock=2, price=180, cost=80)
    dialog = ProductItemDialog(db)

    dialog.product_search.setText("tela")
    assert dialog.product_combo.count() == 1
    assert "Tela Galaxy" in dialog.product_combo.itemText(0)

    dialog.product_search.setText("789000002")
    assert dialog.product_combo.count() == 1
    assert "Bateria iPhone" in dialog.product_combo.itemText(0)


def test_dashboard_separa_receita_de_mao_de_obra(qapp, db, user, product_factory):
    product_id = product_factory("789", "Tela A54", stock=3, price=300, cost=150)
    service = ServiceOrderService(db)
    order_id = _create_order(service, user.id)
    service.add_product_item(order_id, product_id, 1)
    service.add_labor_item(order_id, "Troca de tela", 100)
    service.finalize_order(order_id, user_id=user.id, payment_method="DINHEIRO")

    page = DashboardPage(db, user)
    page.date_start.setDate(page.date_start.date().addDays(-1))
    page.date_end.setDate(page.date_end.date().addDays(1))
    page.refresh()

    assert "100,00" in page.lbl_labor.text()
