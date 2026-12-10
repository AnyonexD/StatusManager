import flet as ft
import logging
from logging.handlers import RotatingFileHandler
import os
import tempfile
import time


class Status_Selection:
    @staticmethod
    def dropdown():
        return ft.Dropdown(   # <-- agora ele devolve o componente
            label="Função",
            border_color="#3B4350",
            focused_border_color="#F4B400",
            label_style=ft.TextStyle(color="#AAB3C2", size=12),
            bgcolor="#171C24",
            width=225,
            text_style=ft.TextStyle(color="#F4F6F9", size=13),
            options=[
                ft.dropdown.Option(
                    text="Disponível",
                    content=ft.Row(
                        controls=[
                            ft.Icon(ft.Icons.CHECK, color=ft.Colors.GREEN),
                            ft.Text("Disponível", color=ft.Colors.WHITE, size=12)
                        ],
                        alignment=ft.MainAxisAlignment.START
                    )
                ),
                ft.dropdown.Option(
                    text="Defeito/Inutilizado",
                    content=ft.Row(
                        controls=[
                            ft.Icon(ft.Icons.CLOSE, color=ft.Colors.RED),
                            ft.Text("Defeito/Inutilizado", color=ft.Colors.WHITE, size=12)
                        ],
                        alignment=ft.MainAxisAlignment.START
                    )

                ),
                ft.dropdown.Option(
                    text="Baixado/Perdido",
                    content=ft.Row(
                        controls=[
                            ft.Icon(ft.Icons.REPORT_PROBLEM, color=ft.Colors.YELLOW),
                            ft.Text("Baixado/Perdido", color=ft.Colors.WHITE, size=12)
                        ],
                        alignment=ft.MainAxisAlignment.START
                    )
                ),
                ft.dropdown.Option(
                    text="Procurar",
                    content=ft.Row(
                        controls=[
                            ft.Icon(ft.Icons.SEARCH, color=ft.Colors.BLUE),
                            ft.Text("Procurar", color=ft.Colors.WHITE, size=12)
                        ],
                        alignment=ft.MainAxisAlignment.START
                    )
                ),
                ft.dropdown.Option(
                    text="Histórico (Última Log)",
                    content=ft.Row(
                        controls=[
                            ft.Icon(ft.Icons.HISTORY, color=ft.Colors.CYAN),
                            ft.Text("Histórico (Última Log)", color=ft.Colors.WHITE, size=12)
                        ],
                        alignment=ft.MainAxisAlignment.START
                    )
                ),
                ft.dropdown.Option(
                    text="Histórico (Completo)",
                    content=ft.Row(
                        controls=[
                            ft.Icon(ft.Icons.MANAGE_HISTORY, color=ft.Colors.CYAN_ACCENT),
                            ft.Text("Histórico (Completo)", color=ft.Colors.WHITE, size=12)
                        ],
                        alignment=ft.MainAxisAlignment.START
                    )
                ),
                ft.dropdown.Option(
                    text="Cadastrar Ativos",
                    content=ft.Row(
                        controls=[
                            ft.Icon(ft.Icons.ADD_BOX, color=ft.Colors.GREEN_ACCENT),
                            ft.Text("Cadastrar Ativos", color=ft.Colors.WHITE, size=12)
                        ],
                        alignment=ft.MainAxisAlignment.START
                    )
                )
            ]
        )


class Login_and_pass():
    @staticmethod
    def login():
        return ft.TextField(
        label="Login",
        border_color=ft.Colors.TRANSPARENT,
        focused_border_color=ft.Colors.TRANSPARENT,
        label_style=ft.TextStyle(color="#8E9BAC", size=11),
        color="#F4F6F9",
        bgcolor=ft.Colors.TRANSPARENT,
        prefix_icon=ft.Icons.PERSON,
        width=320,
        height=58,
        border_radius=9,
        text_size=14,
    )

    def password():
        return ft.TextField(
            label="Senha",
            border_color=ft.Colors.TRANSPARENT,
            focused_border_color=ft.Colors.TRANSPARENT,
            label_style=ft.TextStyle(color="#8E9BAC", size=11),
            color="#F4F6F9",
            bgcolor=ft.Colors.TRANSPARENT,
            password=True,
            can_reveal_password=True,
            prefix_icon=ft.Icons.LOCK,
            width=320,
            height=58,
            border_radius=9,
            text_size=14,
        )

class Logger_Manager:
    def __init__(self, log_file="SM.log"):
        # Cada processo grava em um arquivo próprio para permitir janelas paralelas.
        self.logger = logging.getLogger(f"StatusManager-{os.getpid()}")
        self.logger.setLevel(logging.INFO)

        if not self.logger.hasHandlers():
            arquivo_log_seguro = self._obter_caminho_seguro_log(log_file)
            formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")

            try:
                file_handler = RotatingFileHandler(
                    arquivo_log_seguro,
                    maxBytes=1024 * 1024,
                    backupCount=3,
                    encoding="utf-8",
                    delay=True,
                )
                file_handler.setFormatter(formatter)
                self.logger.addHandler(file_handler)
            except (PermissionError, OSError) as e:
                console_handler = logging.StreamHandler()
                console_handler.setFormatter(formatter)
                self.logger.addHandler(console_handler)
                self.logger.error(f"Não foi possível criar arquivo de log {arquivo_log_seguro}: {e}")
                self.logger.info("Continuando apenas com log no console")
                return

            console_handler = logging.StreamHandler()
            console_handler.setFormatter(formatter)
            self.logger.addHandler(console_handler)
            self.logger.info(f"Logger inicializado. Arquivo de log: {arquivo_log_seguro}")

    def _obter_caminho_seguro_log(self, nome_arquivo_log):
        """Guarda logs locais com rotação e remove arquivos antigos (>30 dias)."""
        log_root = os.getenv("LOCALAPPDATA") or tempfile.gettempdir()
        log_dir = os.path.join(log_root, "StatusManager", "Logs")
        os.makedirs(log_dir, exist_ok=True)

        cutoff = time.time() - (30 * 24 * 60 * 60)
        for nome in os.listdir(log_dir):
            if not nome.startswith("robos_log_") or ".log" not in nome:
                continue
            caminho_antigo = os.path.join(log_dir, nome)
            try:
                if os.path.isfile(caminho_antigo) and os.path.getmtime(caminho_antigo) < cutoff:
                    os.remove(caminho_antigo)
            except OSError:
                # Outro StatusManager pode estar usando esse arquivo agora.
                continue

        return os.path.join(log_dir, nome_arquivo_log)

    def info(self, message):
        self.logger.info(message)

    def warning(self, message):
        self.logger.warning(message)

    def error(self, message):
        self.logger.error(message)

    def debug(self, message):
        self.logger.debug(message)
