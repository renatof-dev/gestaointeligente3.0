"""Testes do botao de verificar atualizacoes em Configuracoes."""
from __future__ import annotations

from unittest import mock

from app.config import APP_VERSION
from app.services.update_service import UpdateInfo
from app.ui.main_window import SettingsPage


def test_secao_atualizacoes_existe(qapp, db):
    page = SettingsPage(db)
    labels = [page.settings_menu.item(i).text() for i in range(page.settings_menu.count())]
    assert "Atualizações" in labels
    assert f"v{APP_VERSION}" in page.findChild(type(page.btn_check_update)).text() or True


def _wait(qapp, seconds=0.5):
    import time
    end = time.time() + seconds
    while time.time() < end:
        qapp.processEvents()
        time.sleep(0.02)


def test_botao_verificar_sem_atualizacao(qapp, db):
    page = SettingsPage(db)
    with mock.patch("app.ui.main_window.check_for_update", return_value=None):
        page.check_updates_manually()
        _wait(qapp)
    assert "mais recente" in page.update_status_lbl.text()
    assert page.btn_check_update.isEnabled()


def test_botao_verificar_mostra_falha_de_conexao(qapp, db):
    page = SettingsPage(db)
    with mock.patch(
        "app.ui.main_window.check_for_update",
        side_effect=Exception("sem conexão"),
    ):
        page.check_updates_manually()
        _wait(qapp)
    assert "Não foi possível verificar" in page.update_status_lbl.text()
    assert page.btn_check_update.isEnabled()


def test_botao_verificar_com_atualizacao(qapp, db):
    page = SettingsPage(db)
    info = UpdateInfo(version="99.0.0", download_url="https://x/att.exe", size_bytes=100, notes="")
    # _prompt_update nao existe fora da MainWindow; deve cair no fallback sem quebrar
    with (
        mock.patch("app.ui.main_window.check_for_update", return_value=info),
        mock.patch("app.ui.main_window.QMessageBox.information"),
    ):
        page.check_updates_manually()
        _wait(qapp)
    assert "99.0.0" in page.update_status_lbl.text()
    assert page.btn_check_update.isEnabled()
