import unittest
from unittest.mock import MagicMock, Mock, PropertyMock, patch

from selenium.common.exceptions import InvalidSessionIdException, TimeoutException

import status_manager as app


class PortalInterruptionTests(unittest.TestCase):
    def test_blank_tab_at_item_900_interrupts_processing(self):
        browser = Mock(current_url="data:,")
        with self.assertRaisesRegex(app.PortalInterrompido, "item 900.*sem uma página"):
            app.verificar_pagina_portal(browser, "Operação no item 900", apos_login=True)

    def test_navigation_timeout_surfaces_the_stage(self):
        browser = Mock()
        browser.get.side_effect = TimeoutException()
        with self.assertRaisesRegex(app.PortalInterrompido, "Abrir login"):
            app.navegar_portal(browser, app.LOGIN_URL, "Abrir login")
        browser.get.assert_called_once_with(app.LOGIN_URL)

    def test_lost_driver_session_stops_the_batch(self):
        browser = Mock()
        type(browser).current_url = PropertyMock(side_effect=InvalidSessionIdException())
        with self.assertRaisesRegex(app.PortalInterrompido, "conexão com o Chrome"):
            app.verificar_pagina_portal(browser, "Operação no item 900", apos_login=True)

    def test_login_is_allowed_at_start_but_not_after_authentication(self):
        browser = Mock(current_url=app.LOGIN_URL)
        app.verificar_pagina_portal(browser, "Abrir login")
        with self.assertRaisesRegex(app.PortalInterrompido, "autenticação"):
            app.verificar_pagina_portal(browser, "Abrir consulta de ativos", apos_login=True)

    def test_active_portal_page_can_continue(self):
        browser = Mock(current_url=app.ATIVOS_URL)
        app.navegar_portal(browser, app.ATIVOS_URL, "Abrir ativos", apos_login=True)


class RegistrationInterruptionTests(unittest.TestCase):
    def run_registration(self, total, *, fail_form_at=None, fail_on_submit=False):
        table = app.pd.DataFrame({
            "ID": [1] * total,
            "Modelo": ["SIMCARD"] * total,
            "Ativo": [f"TESTE-{i}" for i in range(total)],
        })
        field = Mock(text="SIMCARD")
        button = Mock()
        if fail_on_submit:
            button.click.side_effect = TimeoutException()
        browser = Mock(current_url=app.ATIVOS_URL)
        browser.find_element.return_value = field
        wait = Mock()
        form_loads = 0

        def lookup(locator):
            nonlocal form_loads
            xpath = locator[1]
            if xpath.endswith("/h6/font/b"):
                form_loads += 1
                if form_loads == fail_form_at:
                    raise TimeoutException()
            if xpath.endswith("/table/tbody/tr/td/button"):
                return button
            return field

        wait.until.side_effect = lookup
        progress = Mock()
        logger = Mock()
        with (
            patch.object(app.pd, "read_excel", return_value=table),
            patch.object(app.pd, "ExcelWriter", return_value=MagicMock()),
            patch.object(app.pd.DataFrame, "to_excel") as save,
            patch.object(app.EC, "presence_of_element_located", side_effect=lambda locator: locator),
            patch.object(app, "Select"),
            patch.object(app.time, "sleep"),
        ):
            with self.assertRaises(app.PortalInterrompido) as interruption:
                app.processar_cadastro(browser, wait, "Dados.xlsx", progress, logger)
        return table, button.click.call_count, progress, save.call_count, str(interruption.exception)

    def test_first_missing_form_stops_5101_item_batch_at_893(self):
        table, submitted, progress, saves, alert = self.run_registration(5101, fail_form_at=893)
        self.assertEqual(submitted, 892)
        self.assertEqual(saves, 893)
        progress.assert_called_with(892, 5101)
        self.assertEqual(table.at[891, "Situacao"], "Cadastrado")
        self.assertEqual(table.at[892, "Situacao"], "Interrompido antes do envio.")
        self.assertEqual(table.at[893, "Situacao"], "")
        self.assertIn("item 893/5101", alert)

    def test_timeout_at_submission_marks_item_for_confirmation_and_stops(self):
        table, submitted, progress, saves, alert = self.run_registration(2, fail_on_submit=True)
        self.assertEqual(submitted, 1)
        self.assertEqual(saves, 1)
        progress.assert_called_once_with(0, 2)
        self.assertIn("Envio sem confirmação", table.at[0, "Situacao"])
        self.assertEqual(table.at[1, "Situacao"], "")
        self.assertIn("Confira no portal antes de reenviar", alert)


if __name__ == "__main__":
    unittest.main()
