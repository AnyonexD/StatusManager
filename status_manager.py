# ============================================================
# StatusManager
# Layout original (Stack) + lógica completa de status/captura
# Organização: utilitários de caminho/credenciais unificados.
# ============================================================

import sys
import os
import time
import hashlib
import base64
import json
import shutil
import tempfile
import subprocess
import threading
import uuid
from contextlib import contextmanager
from types import SimpleNamespace
import webbrowser
import urllib.request
import re
from pathlib import Path
from datetime import datetime

import statusmanager_update as updates

APP_VERSION = "2.4.0-rc.1"

if __name__ == "__main__" and getattr(sys, "frozen", False):
    if updates.handle_cli(APP_VERSION):
        sys.exit(0)

import flet as ft
import pandas as pd
import numpy as np
import pyautogui as py

from selenium import webdriver
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait, Select
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import NoSuchElementException, SessionNotCreatedException, WebDriverException

import chromedriver_autoinstaller
from dotenv import load_dotenv

from classes import *

# ============================================================
# CONSTANTES
# ============================================================

LOGIN_URL = "http://adm.desktop.com.br/login.jsp?"
ATIVOS_URL = "https://adm.desktop.com.br/Ativos.jsp"
MENU_URL = "https://adm.desktop.com.br/menu.jsp"
MFA_URL = "https://desktop.sso.e-trust.com.br/mfa/login/validate"
WHATSAPP_URL = "https://wa.me/5519920026971"
REGISTRATION_OPERATION = "Cadastrar Ativos"
BOOST_OPERATIONS = ("Procurar", "Histórico (Última Log)", "Histórico (Completo)", REGISTRATION_OPERATION)
HUB_READ_ONLY = frozenset(operation for operation in BOOST_OPERATIONS if operation != REGISTRATION_OPERATION)
HUB_TERMINAL = frozenset(("concluída", "com_erros", "sem_itens", "erro", "interrompida"))
GITHUB_LATEST_RELEASE_API = (
    "https://api.github.com/repos/AnyonexD/StatusManager/releases/latest"
)
UPDATE_ASSET_NAME = "StatusManager.exe"

CHROME_UPDATE_MESSAGE = (
    "Não foi possível iniciar o Google Chrome automaticamente.\n\n"
    "Isso normalmente acontece quando o Google Chrome está desatualizado ou "
    "quando a versão do ChromeDriver não é compatível com o Chrome instalado.\n\n"
    "O que fazer:\n"
    "1. Abra o Google Chrome.\n"
    "2. Vá em Menu > Ajuda > Sobre o Google Chrome.\n"
    "3. Aguarde a atualização terminar.\n"
    "4. Feche e abra o Chrome novamente.\n"
    "5. Abra o StatusManager e tente outra vez."
)

# ============================================================
# PATH BASE (PyInstaller ou script normal)
# ============================================================

if hasattr(sys, "_MEIPASS"):
    BASE_DIR = Path(sys._MEIPASS)
else:
    BASE_DIR = Path(__file__).resolve().parent

ASSETS_DIR = os.path.join(str(BASE_DIR), "assets")

# ============================================================
# UTILITÁRIOS DE CAMINHO
# ============================================================

def _robos_candidates():
    user_home = Path.home()
    desktop_names = ("Desktop", "Área de Trabalho")
    robos_names = (".Robos", "Robos")
    candidates = []

    def add(path):
        if not path:
            return
        normalized = os.path.normpath(os.path.expandvars(str(path)))
        if normalized not in candidates:
            candidates.append(normalized)

    # Se o script ja esta dentro de Robos/.Robos, essa e a melhor referencia.
    try:
        for parent in Path(__file__).resolve().parents:
            if parent.name.lower() in ("robos", ".robos"):
                add(parent)
                break
    except Exception:
        pass

    # Variaveis do OneDrive mudam conforme conta corporativa/pessoal.
    for root in (os.getenv("OneDriveCommercial"), os.getenv("OneDriveConsumer"), os.getenv("OneDrive")):
        for desktop_name in desktop_names:
            for robos_name in robos_names:
                add(Path(root) / desktop_name / robos_name if root else None)

    # Variantes conhecidas usadas pela empresa/maquinas antigas.
    for one_drive_name in ("OneDrive - Desktop SA", "OneDrive - Desktop Sigmanet", "OneDrive"):
        for desktop_name in desktop_names:
            for robos_name in robos_names:
                add(user_home / one_drive_name / desktop_name / robos_name)

    # Desktop local, com ou sem OneDrive.
    for desktop_name in desktop_names:
        for robos_name in robos_names:
            add(user_home / desktop_name / robos_name)

    return candidates


def _can_use_robos_path(path):
    try:
        for folder in (Path(path), Path(path) / ".Logins"):
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=folder):
                pass
        return True
    except OSError:
        return False


def _desktop_folder():
    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as folders:
                desktop, _ = winreg.QueryValueEx(folders, "Desktop")
            return Path(os.path.expandvars(desktop)).resolve()
        except OSError:
            pass
    return (Path.home() / "Desktop").resolve()


def _installed_data_root():
    if not getattr(sys, "frozen", False):
        return None
    folder = Path(sys.executable).resolve().parent
    if folder == _desktop_folder() or folder.name.casefold() in {"desktop", "área de trabalho"}:
        return folder / "StatusManager"
    return folder


def get_robos_base_path(logger=None):
    configured = os.getenv("ROBOS_HOME")
    if configured:
        preferred = Path(os.path.expanduser(os.path.expandvars(configured))).resolve()
    else:
        preferred = _installed_data_root()
    if preferred is not None:
        if not _can_use_robos_path(preferred):
            raise PermissionError(f"Sem permissão para gravar na pasta do StatusManager: {preferred}")
        if logger:
            logger.info(f"Pasta de dados do StatusManager: {preferred}")
        return str(preferred)

    for path in _robos_candidates():
        if os.path.exists(path) and _can_use_robos_path(path):
            if logger:
                logger.info(f"Diretório Robos encontrado: {path}")
            return path
        elif os.path.exists(path) and logger:
            logger.warning(f"Diretório Robos encontrado, mas sem permissão de escrita: {path}")

    default_path = os.path.join(os.path.expanduser("~"), "Desktop", ".Robos")
    os.makedirs(default_path, exist_ok=True)
    if not _can_use_robos_path(default_path):
        raise PermissionError(f"Sem permissão de escrita na pasta Robos padrão: {default_path}")
    if logger:
        logger.info(f"Diretório Robos criado: {default_path}")
    return default_path


def get_logins_dir(base_path):
    logins_dir = os.path.join(base_path, ".Logins")
    os.makedirs(logins_dir, exist_ok=True)
    return logins_dir


def get_env_path(logger=None):
    env_path = os.path.join(get_logins_dir(get_robos_base_path(logger)), ".env")
    if logger:
        logger.info(f"Caminho de credenciais resolvido: {env_path}")
    return env_path


def get_validation_dir(base_path):
    assigned = os.getenv("STATUSMANAGER_DATA_DIR")
    base = Path(base_path)
    standard = base / "Code" / "Alteração"
    if assigned:
        folder = Path(assigned)
    elif (base / "Dados.xlsx").is_file() and not (standard / "Dados.xlsx").is_file():
        folder = base
    else:
        folder = standard
    folder.mkdir(parents=True, exist_ok=True)
    return str(folder)


def get_results_dir(base_path):
    return Path(base_path) / "Resultados"


@contextmanager
def _excel_file_lock(excel_path):
    """Serializa cópias e gravações do mesmo xlsx entre processos no Windows."""
    lock_key = hashlib.sha256(
        os.path.normcase(os.path.abspath(excel_path)).encode("utf-8")
    ).hexdigest()
    lock_root = os.path.join(tempfile.gettempdir(), "StatusManagerLocks")
    os.makedirs(lock_root, exist_ok=True)
    lock_path = os.path.join(lock_root, f"{lock_key}.lock")
    with open(lock_path, "a+b") as lock_file:
        lock_file.seek(0, os.SEEK_END)
        if lock_file.tell() == 0:
            lock_file.write(b"0")
            lock_file.flush()
        lock_file.seek(0)
        try:
            import msvcrt
        except ImportError:
            import fcntl
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        else:
            while True:
                try:
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    time.sleep(0.1)
            try:
                yield
            finally:
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)


def _session_registry_path():
    root = os.getenv("LOCALAPPDATA") or tempfile.gettempdir()
    folder = os.path.join(root, "StatusManager")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "active_sessions.json")


SESSION_STATE_LOCK = threading.Lock()
SESSION_STATE = {
    "pid": os.getpid(),
    "mode": "Aguardando",
    "status": "ociosa",
    "completed": 0,
    "total": 0,
    "active_item": "Pronto para iniciar",
    "result_path": None,
    "boost_batch": "",
    "run_id": None,
    "hub_job_id": "",
}


def _read_session_registry(path):
    try:
        with open(path, "r", encoding="utf-8") as source:
            sessions = json.load(source)
    except (OSError, ValueError):
        return {}
    return sessions if isinstance(sessions, dict) else {}


def _write_session_registry(path, sessions):
    temp_path = f"{path}.{os.getpid()}.tmp"
    with open(temp_path, "w", encoding="utf-8") as target:
        json.dump(sessions, target, ensure_ascii=False)
    os.replace(temp_path, path)


def publish_session_state(**changes):
    with SESSION_STATE_LOCK:
        SESSION_STATE.update(changes)
        SESSION_STATE["updated_at"] = time.time()
        state = dict(SESSION_STATE)

        try:
            registry_path = _session_registry_path()
            with _excel_file_lock(registry_path):
                sessions = _read_session_registry(registry_path)
                now = time.time()
                sessions = {
                    key: value for key, value in sessions.items()
                    if now - float(value.get("updated_at", 0)) <= 20
                }
                key = str(os.getpid())
                previous = sessions.get(key, {})
                if (state["status"] in ("executando", "pausada")
                        and state["run_id"] and previous.get("run_id") == state["run_id"]):
                    state["pause_requested"] = bool(previous.get("pause_requested"))
                sessions[key] = state
                _write_session_registry(registry_path, sessions)
        except OSError:
            # A automação segue mesmo se o painel não conseguir atualizar a lista.
            pass


def set_session_pause(pid, run_id, paused):
    if not run_id:
        return False
    try:
        path = _session_registry_path()
        with _excel_file_lock(path):
            sessions = _read_session_registry(path)
            state = sessions.get(str(pid), {})
            if (state.get("run_id") != run_id or state.get("status") not in ("executando", "pausada")
                    or time.time() - float(state.get("updated_at", 0)) > 20):
                return False
            state["pause_requested"] = paused
            _write_session_registry(path, sessions)
            return True
    except OSError:
        return False


def get_session_pause(pid, run_id):
    if not run_id:
        return None
    try:
        path = _session_registry_path()
        with _excel_file_lock(path):
            state = _read_session_registry(path).get(str(pid), {})
            if state.get("run_id") == run_id:
                return bool(state.get("pause_requested"))
    except OSError:
        pass
    return None


def read_session_states():
    try:
        registry_path = _session_registry_path()
        with _excel_file_lock(registry_path):
            sessions = _read_session_registry(registry_path)
    except OSError:
        sessions = {}

    now = time.time()
    return sorted(
        [
            state for state in sessions.values()
            if now - float(state.get("updated_at", 0)) <= 20
        ],
        key=lambda state: (state.get("status") not in ("executando", "pausada"), state.get("pid", 0)),
    )


def hub_history():
    path = Path(_session_registry_path()).with_name("hub_history.json")
    with _excel_file_lock(path):
        return _read_session_registry(path)


def archive_hub_job(state):
    job_id = state.get("hub_job_id")
    if not job_id or state.get("status") not in HUB_TERMINAL:
        return
    path = Path(_session_registry_path()).with_name("hub_history.json")
    with _excel_file_lock(path):
        history = _read_session_registry(path)
        history[job_id] = {**state, "run_id": None, "updated_at": time.time()}
        latest = sorted(history.values(), key=lambda job: job.get("updated_at", 0), reverse=True)[:100]
        _write_session_registry(path, {job["hub_job_id"]: job for job in latest})


def can_start_hub_job(candidate, running):
    if not running:
        return True
    return (len(running) < 2 and candidate["operation"] in HUB_READ_ONLY
            and all(job["operation"] in HUB_READ_ONLY for job in running))


def open_task_browser(debugger_address=None):
    options = webdriver.ChromeOptions()
    if debugger_address:
        if not re.fullmatch(r"(?:127\.0\.0\.1|localhost):[1-9][0-9]{0,4}", debugger_address):
            raise ValueError("O navegador do hub precisa de um endereço local.")
        options.debugger_address = debugger_address
    else:
        options.add_argument("--start-maximized")
        options.add_argument("--allow-running-insecure-content")
        options.add_argument("--allow-insecure-localhost")

    with _excel_file_lock(Path(tempfile.gettempdir()) / "StatusManager-ChromeDriver"):
        executable = chromedriver_autoinstaller.install()
    service = ChromeService(executable_path=executable)
    driver = webdriver.Chrome(options=options, service=service)
    if debugger_address:
        try:
            driver.switch_to.new_window("tab")
            driver.hub_tab = driver.current_window_handle
        except Exception:
            driver.service.stop()
            raise
    return driver


def close_task_browser(driver):
    if driver is None:
        return
    handle = getattr(driver, "hub_tab", None)
    if not handle:
        driver.quit()
        return
    try:
        if handle in driver.window_handles:
            driver.switch_to.window(handle)
            driver.close()
    finally:
        driver.service.stop()


def authenticate_portal(driver, username, password, progress):
    driver.get(LOGIN_URL)
    wait = WebDriverWait(driver, 30)
    if not driver.current_url.startswith(MENU_URL):
        wait.until(EC.element_to_be_clickable(
            (By.CSS_SELECTOR, 'input[type="text"][name="username"]'))).send_keys(username)
        wait.until(EC.element_to_be_clickable(
            (By.CSS_SELECTOR, 'input[type="password"]'))).send_keys(password)
        wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, 'button[type="submit"]'))).click()
    progress("Aguardando autenticação / MFA no Chrome...")
    WebDriverWait(driver, 120).until(EC.url_matches(MENU_URL))


def get_main_sheet_name(excel_path):
    """Retorna a primeira aba do arquivo, que é a aba principal do StatusManager."""
    import openpyxl
    wb = openpyxl.load_workbook(excel_path, read_only=True)
    try:
        return wb.sheetnames[0] if wb.sheetnames else "Sheet1"
    finally:
        wb.close()


def salvar_tabela_principal(tabela, excel_path, sheet_name, logger=None):
    """Atualiza somente a aba principal, preservando as demais abas do Dados.xlsx."""
    with _excel_file_lock(excel_path):
        with pd.ExcelWriter(
            excel_path,
            engine="openpyxl",
            mode="a",
            if_sheet_exists="replace",
        ) as writer:
            tabela.to_excel(writer, sheet_name=sheet_name, index=False)

    if logger:
        logger.info(f"Aba '{sheet_name}' atualizada sem remover as demais abas")

# ============================================================
# ATUALIZAÇÃO AUTOMÁTICA
# ============================================================

def _request_json(url, timeout=12):
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"StatusManager/{APP_VERSION}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _download_file(url, target_path, timeout=60, progress_callback=None):
    req = urllib.request.Request(url, headers={"User-Agent": f"StatusManager/{APP_VERSION}"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        total = int(response.headers.get("Content-Length") or 0)
        downloaded = 0
        with open(target_path, "wb") as file:
            while True:
                chunk = response.read(1024 * 256)
                if not chunk:
                    break
                file.write(chunk)
                downloaded += len(chunk)
                if progress_callback and total:
                    progress_callback(downloaded, total)
        if progress_callback and total:
            progress_callback(total, total)


def is_chromedriver_version_error(error):
    text = str(error).lower()
    version_error_terms = (
        "session not created",
        "this version of chromedriver only supports",
        "only supports chrome version",
        "chrome version must be",
        "cannot find chrome binary",
        "chrome failed to start",
        "unable to obtain driver",
    )
    return any(term in text for term in version_error_terms)


def excel_value_to_text(value):
    if pd.isnull(value):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


class BoostInputError(ValueError):
    def __init__(self, rows, identifiers):
        self.rows = rows
        self.identifiers = identifiers
        super().__init__(
            f"O Boost precisa de 2 identificadores distintos. Dados.xlsx: "
            f"{rows} linhas elegíveis, {identifiers} identificadores distintos."
        )


def split_boost_rows(table):
    required = {"Ativo/Mac/Serie", "Tipo", "Horario Processado"}
    if missing := required.difference(table.columns):
        raise ValueError("Colunas ausentes: " + ", ".join(sorted(missing)))

    # Linhas repetidas ficam no mesmo lote. Mantém a ordem dentro de cada lote.
    position_groups = {}
    for position, (raw_id, raw_type, processed_at) in enumerate(
        table[["Ativo/Mac/Serie", "Tipo", "Horario Processado"]].itertuples(index=False, name=None)
    ):
        asset_id = excel_value_to_text(raw_id).upper()
        if not asset_id or excel_value_to_text(processed_at).lower() == "nan":
            continue
        asset_type = excel_value_to_text(raw_type).upper()
        if asset_type == "SÉRIE":
            asset_type = "SERIE"
        if asset_type not in ("ATIVO", "MAC", "SERIE", "FSAN"):
            raise ValueError(f"Na linha {position + 2}, informe Tipo como ATIVO, MAC, SÉRIE ou FSAN.")
        if asset_type == "MAC":
            asset_id = re.sub(r"[:.\-\s]", "", asset_id)
        position_groups.setdefault((asset_type, asset_id), []).append(position)

    if len(position_groups) < 2:
        raise BoostInputError(sum(map(len, position_groups.values())), len(position_groups))

    batches = ([], [])
    for group in sorted(position_groups.values(), key=len, reverse=True):
        min(batches, key=len).extend(group)
    return (
        table.iloc[sorted(batches[0])].reset_index(drop=True),
        table.iloc[sorted(batches[1], reverse=True)].reset_index(drop=True),
    )


class BoostRegistrationError(ValueError):
    pass


def boost_registration_keys(row):
    model = excel_value_to_text(row.get("Modelo", "")).upper()
    fields = ("Ativo", "Serie") if model == "SIMCARD" else ("Ativo", "Mac", "Serie", "Fsan")
    keys = {}
    for field in fields:
        value = excel_value_to_text(row.get(field, "")).upper()
        if field == "Mac":
            value = re.sub(r"[:.\-\s]", "", value)
        if value:
            keys[field] = value
    return keys


def split_boost_registration(table):
    required = {"ID", "Modelo"}
    if missing := required.difference(table.columns):
        raise BoostRegistrationError("Colunas ausentes na aba Cadastrar: " + ", ".join(sorted(missing)))

    pending = []
    seen = {}
    for position, (_, row) in enumerate(table.iterrows()):
        if not any(excel_value_to_text(value) for value in row):
            continue
        row_number = position + 2
        is_pending = excel_value_to_text(row.get("Situacao", "")).upper() in ("", "PENDENTE")
        keys = boost_registration_keys(row)
        if is_pending:
            if not all(excel_value_to_text(row[column]) for column in ("ID", "Modelo")):
                raise BoostRegistrationError(f"Preencha ID e Modelo na linha {row_number}.")
            if not keys:
                raise BoostRegistrationError(f"Preencha um identificador válido na linha {row_number}.")
            pending.append(position)
        for field, value in keys.items():
            key = (field, value)
            previous = seen.get(key)
            if previous and (is_pending or previous[1]):
                raise BoostRegistrationError(
                    f"{field} repetido nas linhas {previous[0]} e {row_number}. "
                    "Revise essas linhas antes de dividir o cadastro."
                )
            seen.setdefault(key, (row_number, is_pending))

    if len(pending) < 2:
        raise BoostRegistrationError(
            f"A aba Cadastrar tem {len(pending)} linha(s) pendente(s) com identificação. "
            "São necessárias pelo menos duas para usar o Boost."
        )
    middle = (len(pending) + 1) // 2
    return (
        table.iloc[pending[:middle]].reset_index(drop=True),
        table.iloc[pending[middle:][::-1]].reset_index(drop=True),
    )


def claim_boost_registration(row):
    keys = boost_registration_keys(row)
    if not keys:
        raise BoostRegistrationError("O Boost não pode enviar um cadastro sem identificação.")
    digests = [hashlib.sha256(f"{field}:{value}".encode("utf-8")).hexdigest()
               for field, value in keys.items()]
    path = Path(_session_registry_path()).with_name("boost_registration_submissions.json")
    with _excel_file_lock(path):
        try:
            with path.open("r", encoding="utf-8") as existing:
                claims = json.load(existing)
        except FileNotFoundError:
            claims = {}
        if not isinstance(claims, dict):
            raise BoostRegistrationError("Histórico local de envios inválido. O cadastro não foi enviado.")
        if any(digest in claims for digest in digests):
            raise BoostRegistrationError("Já houve uma tentativa de cadastro deste identificador. Confira o sistema antes de repetir.")
        claims.update(dict.fromkeys(digests, time.time()))
        # Registra antes do clique. Uma queda após o envio não libera uma nova tentativa.
        _write_session_registry(path, claims)


def prepare_boost_batches(source, batch_root, operation=None):
    source = Path(source)
    batch_root = Path(batch_root)
    seed = batch_root / "origem.xlsx"
    batch_root.mkdir(parents=True, exist_ok=False)
    try:
        with _excel_file_lock(source):
            shutil.copy2(source, seed)
        registration = operation == REGISTRATION_OPERATION
        if registration:
            sheet = "Cadastrar"
            with pd.ExcelFile(seed, engine="openpyxl") as workbook:
                if sheet not in workbook.sheet_names:
                    raise BoostRegistrationError("Adicione a aba Cadastrar ao Dados.xlsx.")
                table = pd.read_excel(workbook, sheet_name=sheet)
            batches = split_boost_registration(table)
        else:
            sheet = get_main_sheet_name(seed)
            table = pd.read_excel(seed, sheet_name=sheet)
            batches = split_boost_rows(table)
        prepared = []
        for index, batch in enumerate(batches, 1):
            folder = batch_root / f"Lote-{index}"
            folder.mkdir()
            target = folder / "Dados.xlsx"
            shutil.copy2(seed, target)
            salvar_tabela_principal(batch, target, sheet)
            prepared.append((folder, len(batch)))
        seed.unlink()
        return prepared
    except Exception:
        # Só remove arquivos gerados nesta preparação; a origem fica fora da pasta.
        shutil.rmtree(batch_root, ignore_errors=True)
        raise


def buscar_release_mais_recente(logger=None):
    release = _request_json(GITHUB_LATEST_RELEASE_API)
    latest_version = str(release.get("tag_name") or "").lstrip("v")
    if release.get("draft") or release.get("prerelease") or not updates.version_key(latest_version)[3]:
        raise ValueError("O atualizador aceita apenas releases estáveis.")
    assets = release.get("assets") or []
    exe_asset = next((asset for asset in assets if asset.get("name") == UPDATE_ASSET_NAME), None)

    if not latest_version:
        raise ValueError("Release sem tag de versão")
    if not exe_asset:
        raise ValueError(f"Release sem o asset {UPDATE_ASSET_NAME}")

    info = {
        "version": latest_version,
        "download_url": exe_asset["browser_download_url"],
        "release_url": release.get("html_url", ""),
        "notes": release.get("body", ""),
        "digest": exe_asset.get("digest"),
        "size": exe_asset.get("size"),
    }
    if logger:
        logger.info(f"Release mais recente encontrada: v{latest_version}")
    return info


def verificar_atualizacao_em_background(page, logger, close_for_update):
    target = Path(sys.executable).resolve()

    def worker():
        try:
            release = buscar_release_mais_recente(logger)
            if not updates.is_new_update(target, APP_VERSION, release["version"]):
                return
            resposta = py.confirm(
                text=f"Nova versão: v{release['version']}\nVersão atual: v{APP_VERSION}\n\nBaixar e atualizar agora?",
                title="Atualização disponível",
                buttons=["Atualizar", "Depois"],
            )
            if resposta != "Atualizar":
                return

            update_dir = Path(tempfile.mkdtemp(prefix="StatusManager-update-"))
            downloaded = update_dir / UPDATE_ASSET_NAME
            _download_file(release["download_url"], downloaded)
            if release["size"] and downloaded.stat().st_size != release["size"]:
                raise ValueError("O download veio incompleto.")
            digest = release["digest"]
            if digest and digest != f"sha256:{updates.sha256(downloaded)}":
                raise ValueError("O executável baixado não confere com o GitHub.")
            if not close_for_update(downloaded):
                shutil.rmtree(update_dir, ignore_errors=True)
        except Exception as error:
            logger.error(f"Erro ao verificar ou baixar atualização: {error}")

    threading.Thread(target=worker, daemon=True).start()


# ============================================================
# CREDENCIAIS
# ============================================================

def _set_env_values_preserving_file(env_path, values):
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as file:
            content = file.read()
    else:
        content = ""

    newline = "\r\n" if "\r\n" in content else "\n"
    lines = content.splitlines(keepends=True)
    updated_keys = set()
    key_pattern = re.compile(r"^(\s*(?:export\s+)?(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*)(.*?)(\r?\n)?$")

    for index, line in enumerate(lines):
        match = key_pattern.match(line)
        if not match:
            continue

        key = match.group("key")
        if key in values:
            line_ending = match.group(4) or ""
            lines[index] = f"{match.group(1)}{values[key]}{line_ending}"
            updated_keys.add(key)

    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] = f"{lines[-1]}{newline}"

    for key, value in values.items():
        if key not in updated_keys:
            lines.append(f"{key}={value}{newline}")

    if not lines:
        lines = [f"{key}={value}{newline}" for key, value in values.items()]

    temp_path = f"{env_path}.tmp"
    with open(temp_path, "w", encoding="utf-8", newline="") as file:
        file.write("".join(lines))
    os.replace(temp_path, env_path)


def save_credentials(username, password, remember, logger):
    if not (remember and username and password):
        return False

    try:
        env_path = get_env_path(logger)
        values = {
            "LOGINADM": base64.b64encode(username.encode()).decode(),
            "SENHAADM": base64.b64encode(password.encode()).decode(),
        }
        with _excel_file_lock(env_path):
            _set_env_values_preserving_file(env_path, values)
        logger.info(f"Credenciais salvas com sucesso em: {env_path}")
        return True
    except Exception as e:
        logger.error(f"Erro ao salvar credenciais: {e}")
        return False


def load_saved_credentials(login_field, password_field, remember_checkbox, logger):
    try:
        env_path = get_env_path(logger)
        if not os.path.exists(env_path):
            logger.info(f"Nenhuma credencial salva encontrada em: {env_path}")
            return False

        load_dotenv(dotenv_path=env_path, override=True)
        login = os.getenv("LOGINADM")
        senha = os.getenv("SENHAADM")
        if login and senha:
            login_field.value = base64.b64decode(login).decode()
            password_field.value = base64.b64decode(senha).decode()
            remember_checkbox.value = True
            logger.info(f"Credenciais carregadas com sucesso de: {env_path}")
            return True
    except Exception as e:
        logger.error(f"Erro ao carregar credenciais: {e}")

    return False

# ============================================================
# HELPERS DE ALTERAÇÃO DE MODELO
# ============================================================

def _norm_modelo(texto):
    """Normaliza nome de modelo: remove '*', espaços extras e maiúsculas."""
    return str(texto).replace("*", "").strip().lower()


def _voltar_para_pesquisa(wait):
    """Volta da tela de edição para a tela de pesquisa, sem salvar."""
    try:
        wait.until(EC.element_to_be_clickable(
            (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/a[1]'))).click()
        wait.until(EC.element_to_be_clickable(
            (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[2]/a[1]'))).click()
    except Exception:
        pass

# ============================================================
# HELPERS DE CONSULTA DE HISTÓRICO (modo "Consultar Histórico")
# ============================================================

def capturar_dados_ativo(chromedriver, wait, logger):
    """Lê os dados do ativo na tela 'Resultado da Pesquisa'.

    Retorna dict com codigo, mac_serial, sn_iccid e status.
    """
    base = '/html/body/table[2]/tbody/tr/td/div/div[1]/div/div/table/tbody/tr'
    dados = {"codigo": "", "mac_serial": "", "sn_iccid": "", "status": ""}
    try:
        dados["codigo"] = chromedriver.find_element(By.XPATH, f"{base}/td[1]").text.strip()

        # Célula MAC/Serial/ICCID: MAC em cima e "(s/n ou iccid: ...)" dentro de <small>
        celula_mac = chromedriver.find_element(By.XPATH, f"{base}/td[2]")
        texto_completo = celula_mac.text.strip()
        try:
            small = celula_mac.find_element(By.TAG_NAME, "small").text.strip()
        except Exception:
            small = ""
        dados["mac_serial"] = texto_completo.replace(small, "").strip()
        dados["sn_iccid"] = (small.replace("(s/n ou iccid:", "").replace(")", "").strip())

        dados["status"] = chromedriver.find_element(
            By.XPATH, f"{base}/td[3]").text.split("\n")[0].strip()

        logger.info(f"Dados do ativo capturados: {dados}")
        return dados
    except Exception as e:
        logger.error(f"Erro ao capturar dados do ativo: {e}")
        return dados


def capturar_ultima_log(chromedriver, wait, logger):
    """Abre o histórico do ativo e retorna a última (mais recente) entrada como dict:
    log_status, log_responsavel, log_evento, log_data.

    A tabela de histórico está em ordem cronológica crescente, então a última
    linha é a mais recente.
    """
    log = {"log_status": "", "log_responsavel": "", "log_evento": "", "log_data": ""}
    try:
        # Abre o histórico do ativo (ícone a[2] na coluna de Ações)
        wait.until(EC.element_to_be_clickable(
            (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[1]/div/div/table/tbody/tr/td[4]/a[2]/img'))).click()
        logger.info("Histórico aberto")

        # A tabela de histórico é a 3ª da página
        wait.until(EC.presence_of_element_located((By.XPATH, '(//table)[3]/tbody/tr')))
        linhas = chromedriver.find_elements(By.XPATH, '(//table)[3]/tbody/tr')

        # Remove cabeçalho e linhas vazias
        linhas_dados = [l for l in linhas[1:] if l.text.strip()]
        if not linhas_dados:
            logger.info("Histórico sem registros")
            return log

        # Mais recente = última linha
        ultima = linhas_dados[-1]
        celulas = ultima.find_elements(By.TAG_NAME, "td")

        # Célula 1: status (linha 1) + responsável (linha 2)
        if len(celulas) > 0:
            partes = [p.strip() for p in celulas[0].text.split("\n") if p.strip()]
            log["log_status"] = partes[0] if len(partes) > 0 else ""
            log["log_responsavel"] = partes[1] if len(partes) > 1 else ""

        # Célula 2: evento + observações (junta tudo numa linha)
        if len(celulas) > 1:
            log["log_evento"] = celulas[1].text.strip().replace("\n", " ")

        # Célula 3: data
        if len(celulas) > 2:
            log["log_data"] = celulas[2].text.strip()

        logger.info(f"Última log capturada: {log}")
        return log
    except Exception as e:
        logger.error(f"Erro ao capturar histórico: {e}")
        return log


def capturar_historico_completo(chromedriver, wait, logger):
    """Abre o histórico do ativo e retorna TODAS as logs como lista de dicts.

    Cada item tem: log_status, log_responsavel, log_evento, log_data.
    A ordem segue a da tabela (cronológica crescente: mais antiga primeiro).
    """
    historico = []
    try:
        # Abre o histórico do ativo (ícone a[2] na coluna de Ações)
        wait.until(EC.element_to_be_clickable(
            (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[1]/div/div/table/tbody/tr/td[4]/a[2]/img'))).click()
        logger.info("Histórico aberto (completo)")

        # A tabela de histórico é a 3ª da página
        wait.until(EC.presence_of_element_located((By.XPATH, '(//table)[3]/tbody/tr')))
        linhas = chromedriver.find_elements(By.XPATH, '(//table)[3]/tbody/tr')

        # Remove cabeçalho e linhas vazias
        linhas_dados = [l for l in linhas[1:] if l.text.strip()]
        if not linhas_dados:
            logger.info("Histórico sem registros")
            return historico

        for linha in linhas_dados:
            celulas = linha.find_elements(By.TAG_NAME, "td")
            log = {"log_status": "", "log_responsavel": "", "log_evento": "", "log_data": ""}

            if len(celulas) > 0:
                partes = [p.strip() for p in celulas[0].text.split("\n") if p.strip()]
                log["log_status"] = partes[0] if len(partes) > 0 else ""
                log["log_responsavel"] = partes[1] if len(partes) > 1 else ""
            if len(celulas) > 1:
                log["log_evento"] = celulas[1].text.strip().replace("\n", " ")
            if len(celulas) > 2:
                log["log_data"] = celulas[2].text.strip()

            historico.append(log)

        logger.info(f"Histórico completo capturado: {len(historico)} registros")
        return historico
    except Exception as e:
        logger.error(f"Erro ao capturar histórico completo: {e}")
        return historico


def gravar_detalhes(excel_path, serie, dados, log, logger):
    """Adiciona uma linha na aba 'Detalhes' do Dados.xlsx com dados do ativo + última log."""
    try:
        import openpyxl
        with _excel_file_lock(excel_path):
            wb = openpyxl.load_workbook(excel_path)
            if "Detalhes" not in wb.sheetnames:
                ws = wb.create_sheet("Detalhes")
                ws.append([
                    "Ativo/Mac/Serie", "Código (Ativo)", "MAC/Serial/ICCID", "S/N ou ICCID",
                    "Status Atual", "Log - Status", "Log - Responsável",
                    "Log - Evento/Observações", "Log - Data", "Horário Processado",
                ])
            else:
                ws = wb["Detalhes"]

            ws.append([
                serie,
                dados.get("codigo", ""),
                dados.get("mac_serial", ""),
                dados.get("sn_iccid", ""),
                dados.get("status", ""),
                log.get("log_status", ""),
                log.get("log_responsavel", ""),
                log.get("log_evento", ""),
                log.get("log_data", ""),
                datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            ])
            wb.save(excel_path)
        logger.info(f"Linha gravada na aba Detalhes para: {serie}")
    except Exception as e:
        logger.error(f"Erro ao gravar na aba Detalhes: {e}")


def gravar_detalhes_completo(excel_path, serie, dados, historico, logger):
    """Adiciona VÁRIAS linhas na aba 'Detalhes' (uma por log do histórico completo),
    repetindo os dados do ativo em cada linha."""
    try:
        import openpyxl
        with _excel_file_lock(excel_path):
            wb = openpyxl.load_workbook(excel_path)
            if "Detalhes" not in wb.sheetnames:
                ws = wb.create_sheet("Detalhes")
                ws.append([
                    "Ativo/Mac/Serie", "Código (Ativo)", "MAC/Serial/ICCID", "S/N ou ICCID",
                    "Status Atual", "Log - Status", "Log - Responsável",
                    "Log - Evento/Observações", "Log - Data", "Horário Processado",
                ])
            else:
                ws = wb["Detalhes"]

            agora = datetime.now().strftime("%d/%m/%Y %H:%M:%S")

            # Se não houver histórico, grava ao menos uma linha com os dados do ativo
            if not historico:
                ws.append([
                    serie, dados.get("codigo", ""), dados.get("mac_serial", ""),
                    dados.get("sn_iccid", ""), dados.get("status", ""),
                    "", "", "(sem registros no histórico)", "", agora,
                ])
            else:
                for log in historico:
                    ws.append([
                        serie,
                        dados.get("codigo", ""),
                        dados.get("mac_serial", ""),
                        dados.get("sn_iccid", ""),
                        dados.get("status", ""),
                        log.get("log_status", ""),
                        log.get("log_responsavel", ""),
                        log.get("log_evento", ""),
                        log.get("log_data", ""),
                        agora,
                    ])

            wb.save(excel_path)
        logger.info(f"{len(historico) or 1} linha(s) gravada(s) na aba Detalhes para: {serie}")
    except Exception as e:
        logger.error(f"Erro ao gravar histórico completo na aba Detalhes: {e}")

# ============================================================
# ROBÔ DE CADASTRO DE ATIVOS (modo "Cadastrar Ativos")
# ============================================================

def processar_cadastro(
    chromedriver, wait, excel_path, update_progress, logger, pause_checkpoint=None, *,
    boost_registration=False,
):
    """Lê a aba 'Cadastrar' do Dados.xlsx e cadastra cada ativo no site.

    Mantém a lógica original do robô CadastrarAtivos: reaproveita a tela quando
    o modelo é o mesmo do item anterior, trata SIMCARD separadamente e grava o
    resultado (Cadastrado / mensagem de erro) na coluna 'Situacao'.

    O login já foi feito pelo StatusManager; aqui só navegamos para a tela de
    cadastro e processamos a planilha.
    """
    import pandas as pd

    # Lê a aba Cadastrar
    try:
        tabela = pd.read_excel(excel_path, sheet_name="Cadastrar")
        logger.info(f"Aba 'Cadastrar' lida: {len(tabela)} linhas")
    except Exception as e:
        logger.error(f"Erro ao ler aba 'Cadastrar': {e}")
        return None

    if "Situacao" not in tabela.columns:
        tabela["Situacao"] = ""
    tabela["Situacao"] = tabela["Situacao"].astype("object")

    def salvar():
        # Salva preservando as outras abas do arquivo
        with _excel_file_lock(excel_path):
            with pd.ExcelWriter(excel_path, engine="openpyxl", mode="a",
                                if_sheet_exists="replace") as writer:
                tabela.to_excel(writer, sheet_name="Cadastrar", index=False)

    def enviar(row):
        submit = wait.until(EC.presence_of_element_located(
            (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/form/div/div/div[2]/table/tbody/tr/td/button')
        ))
        if boost_registration:
            claim_boost_registration(row)
        submit.click()

    # Navega para a tela de cadastro de ativos
    chromedriver.get(ATIVOS_URL)
    time.sleep(0.5)
    wait.until(EC.presence_of_element_located(
        (By.XPATH, '/html/body/table[2]/tbody/tr[8]/td/input'))).click()

    modelo_anterior = None
    total = len(tabela)
    sucesso = 0
    erro = 0
    update_progress(0, total, "Preparando cadastro dos ativos...")

    for i, row in tabela.iterrows():
        if pause_checkpoint is not None:
            pause_checkpoint()
        id_ = excel_value_to_text(row.get("ID", ""))
        modelo = excel_value_to_text(row.get("Modelo", "")).upper()
        ativo = excel_value_to_text(row.get("Ativo", ""))
        mac = excel_value_to_text(row.get("Mac", ""))
        sn = excel_value_to_text(row.get("Serie", ""))
        fsan = excel_value_to_text(row.get("Fsan", ""))
        observacao = excel_value_to_text(row.get("Observacao", ""))
        nota_fiscal = excel_value_to_text(row.get("Nota Fiscal", ""))

        logger.info(f"Cadastro {i + 1}/{total}: {modelo} - {ativo}")
        update_progress(
            i,
            total,
            f"Cadastrando {i + 1}/{total}: {modelo} | ativo {ativo or '(sem código)'}",
        )

        try:
            # --- Seleção do modelo (com reaproveitamento de tela) ---
            if modelo_anterior is None:
                element = wait.until(EC.presence_of_element_located((By.XPATH, '//*[@id="tipoSelect"]')))
                Select(element).select_by_value(str(id_))
                wait.until(EC.presence_of_element_located(
                    (By.XPATH, '/html/body/div[2]/form/div[1]/div[2]/button'))).click()

            elif modelo_anterior == modelo and modelo == "SIMCARD":
                try:
                    if chromedriver.find_element(
                            By.XPATH, '/html/body/table[2]/tbody/tr/td/div/h4/b').text == "A operação solicitada não pôde ser concluída":
                        chromedriver.execute_script("window.history.go(-2)")
                        wait.until(EC.presence_of_element_located((By.XPATH, '//*[@id="tipoSelect"]')))
                        element = chromedriver.find_element(By.XPATH, '//*[@id="tipoSelect"]')
                        Select(element).select_by_value(str(id_))
                        wait.until(EC.presence_of_element_located(
                            (By.XPATH, '/html/body/div[2]/form/div[1]/div[2]/button'))).click()
                except Exception:
                    element = chromedriver.find_element(By.XPATH, '//*[@id="tipoSelect"]')
                    Select(element).select_by_value(str(id_))
                    wait.until(EC.presence_of_element_located(
                        (By.XPATH, '/html/body/div[2]/form/div[1]/div[2]/button'))).click()

            elif modelo_anterior == modelo:
                try:
                    if chromedriver.find_element(
                            By.XPATH, '/html/body/table[2]/tbody/tr/td/div/h4/b').text == "A operação solicitada não pôde ser concluída":
                        chromedriver.execute_script("window.history.go(-2)")
                        wait.until(EC.presence_of_element_located((By.XPATH, '//*[@id="tipoSelect"]')))
                        element = chromedriver.find_element(By.XPATH, '//*[@id="tipoSelect"]')
                        Select(element).select_by_value(str(id_))
                        wait.until(EC.presence_of_element_located(
                            (By.XPATH, '/html/body/div[2]/form/div[1]/div[2]/button'))).click()
                except NoSuchElementException:
                    chromedriver.execute_script("window.history.go(-2)")
                    wait.until(EC.presence_of_element_located(
                        (By.XPATH, '/html/body/div[2]/form/div[1]/div[2]/button'))).click()

            elif modelo_anterior != modelo:
                wait.until(EC.presence_of_element_located(
                    (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/h4/b')))
                try:
                    if chromedriver.find_element(
                            By.XPATH, '/html/body/table[2]/tbody/tr/td/div/h4/b').text == "A operação solicitada não pôde ser concluída":
                        chromedriver.execute_script("window.history.go(-2)")
                        wait.until(EC.presence_of_element_located((By.XPATH, '//*[@id="tipoSelect"]')))
                        element = chromedriver.find_element(By.XPATH, '//*[@id="tipoSelect"]')
                        Select(element).select_by_value(str(id_))
                        wait.until(EC.presence_of_element_located(
                            (By.XPATH, '/html/body/div[2]/form/div[1]/div[2]/button'))).click()
                except Exception:
                    wait.until(EC.presence_of_element_located((By.XPATH, '//*[@id="tipoSelect"]')))
                    element = chromedriver.find_element(By.XPATH, '//*[@id="tipoSelect"]')
                    Select(element).select_by_value(str(id_))
                    wait.until(EC.presence_of_element_located(
                        (By.XPATH, '/html/body/div[2]/form/div[1]/div[2]/button'))).click()

            # --- Confirma modelo carregado ---
            wait.until(EC.presence_of_element_located(
                (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/form/div/div/h6/font/b')))
            modelo_atual = chromedriver.find_element(
                By.XPATH, '/html/body/table[2]/tbody/tr/td/div/form/div/div/h6/font/b').text

            # --- CASO SIMCARD ---
            if modelo == modelo_atual.upper() and modelo == "SIMCARD":
                campo = wait.until(EC.presence_of_element_located((By.XPATH, '//*[@id="codigo"]')))
                campo.clear(); campo.send_keys(ativo)
                campo = wait.until(EC.presence_of_element_located((By.XPATH, '//*[@id="serial"]')))
                campo.clear(); campo.send_keys(sn)
                time.sleep(2)

                if observacao:
                    wait.until(EC.presence_of_element_located((By.XPATH, '//*[@id="observacoes"]')))
                    chromedriver.find_element(By.XPATH, '//*[@id="observacoes"]').clear()
                    chromedriver.find_element(By.XPATH, '//*[@id="observacoes"]').send_keys(observacao)

                enviar(row)

                try:
                    if chromedriver.find_element(
                            By.XPATH, '/html/body/table[2]/tbody/tr/td/div/h4/b').text == "A operação solicitada não pôde ser concluída":
                        errotxt = chromedriver.find_element(
                            By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div/div[1]/p').text
                        tabela.loc[i, "Situacao"] = errotxt
                        erro += 1
                    else:
                        tabela.loc[i, "Situacao"] = "Cadastrado"
                        sucesso += 1
                except Exception:
                    tabela.loc[i, "Situacao"] = "Cadastrado"
                    sucesso += 1

                modelo_anterior = modelo

            # --- CASO outros modelos ---
            elif modelo == modelo_atual.upper():
                if not fsan:
                    wait.until(EC.presence_of_element_located((By.XPATH, '//*[@id="codigo"]')))
                    chromedriver.find_element(By.XPATH, '//*[@id="codigo"]').clear()
                    chromedriver.find_element(By.XPATH, '//*[@id="mac"]').clear()
                    chromedriver.find_element(By.XPATH, '//*[@id="serial"]').clear()
                    chromedriver.find_element(By.XPATH, '//*[@id="info"]').clear()

                    chromedriver.find_element(By.XPATH, '//*[@id="codigo"]').send_keys(ativo)
                    time.sleep(0.3)
                    chromedriver.find_element(By.XPATH, '//*[@id="mac"]').send_keys(mac)
                    time.sleep(0.3)
                    chromedriver.find_element(By.XPATH, '//*[@id="serial"]').send_keys(sn)
                    time.sleep(0.3)

                    if observacao:
                        wait.until(EC.presence_of_element_located((By.XPATH, '//*[@id="observacoes"]')))
                        chromedriver.find_element(By.XPATH, '//*[@id="observacoes"]').clear()
                        chromedriver.find_element(By.XPATH, '//*[@id="observacoes"]').send_keys(observacao)
                else:
                    wait.until(EC.element_to_be_clickable((By.XPATH, '//*[@id="codigo"]'))).clear()
                    wait.until(EC.element_to_be_clickable((By.XPATH, '//*[@id="mac"]'))).clear()
                    wait.until(EC.element_to_be_clickable((By.XPATH, '//*[@id="serial"]'))).clear()
                    wait.until(EC.element_to_be_clickable((By.XPATH, '//*[@id="info"]'))).clear()

                    wait.until(EC.element_to_be_clickable((By.XPATH, '//*[@id="codigo"]'))).send_keys(ativo)
                    time.sleep(0.3)
                    wait.until(EC.element_to_be_clickable((By.XPATH, '//*[@id="mac"]'))).send_keys(mac)
                    time.sleep(0.3)
                    wait.until(EC.element_to_be_clickable((By.XPATH, '//*[@id="serial"]'))).send_keys(sn)
                    time.sleep(0.3)
                    wait.until(EC.element_to_be_clickable((By.XPATH, '//*[@id="info"]'))).send_keys(fsan)
                    time.sleep(0.3)

                    if observacao:
                        wait.until(EC.element_to_be_clickable((By.XPATH, '//*[@id="observacoes"]'))).clear()
                        wait.until(EC.element_to_be_clickable((By.XPATH, '//*[@id="observacoes"]'))).send_keys(observacao)

                if nota_fiscal:
                    chromedriver.find_element(By.XPATH, '//*[@id="nota"]').clear()
                    chromedriver.find_element(By.XPATH, '//*[@id="nota"]').send_keys(nota_fiscal)

                enviar(row)
                time.sleep(1)

                try:
                    if chromedriver.find_element(
                            By.XPATH, '/html/body/table[2]/tbody/tr/td/div/h4/b').text == "A operação solicitada não pôde ser concluída":
                        errotxt = wait.until(EC.presence_of_element_located(
                            (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div/div[1]/p'))).text
                        tabela.loc[i, "Situacao"] = errotxt
                        erro += 1
                    else:
                        tabela.loc[i, "Situacao"] = "Cadastrado"
                        sucesso += 1
                except Exception:
                    tabela.loc[i, "Situacao"] = "Cadastrado"
                    sucesso += 1

                modelo_anterior = modelo

        except Exception as e:
            logger.error(f"Erro ao cadastrar item {i + 1}: {e}")
            tabela.loc[i, "Situacao"] = f"Erro: {e}"
            erro += 1

        salvar()
        update_progress(i + 1, total)

    logger.info(f"Cadastro finalizado. Sucessos: {sucesso}, Erros: {erro}")
    return total, sucesso, erro

# ============================================================
# APP PRINCIPAL
# ============================================================

def main(page: ft.Page):
    # ---- Janela ----
    page.window.width = 1180
    page.window.height = 780
    page.window.min_width = 1060
    page.window.min_height = 720
    page.window.max_width = 1600
    page.window.max_height = 1200
    page.window.center()
    page.window.title_bar_hidden = True
    page.adaptive, page.padding = True, 0
    page.window.icon = os.path.join(ASSETS_DIR, "desk_logo.ico")
    page.fonts = {"Inter": "fonts/Inter-Variable.ttf"}
    page.theme = ft.Theme(
        font_family="Inter",
        use_material3=True,
        color_scheme_seed="#FFD05E",
        scaffold_bgcolor="#0B1322",
        hover_color=ft.Colors.with_opacity(0.08, "#FFD05E"),
        focus_color=ft.Colors.with_opacity(0.12, "#FFD05E"),
    )
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = "#0B1322"
    session_mode = bool(os.getenv("STATUSMANAGER_DATA_DIR"))
    hub_job_id = os.getenv("STATUSMANAGER_HUB_JOB", "") if session_mode else ""
    hub_debugger = os.getenv("STATUSMANAGER_HUB_BROWSER", "") if hub_job_id else ""
    hub_mode = not session_mode and not hub_job_id
    assigned_operation = os.getenv("STATUSMANAGER_HUB_OPERATION") if hub_job_id else None
    boost_batch = os.getenv("STATUSMANAGER_BOOST_BATCH", "") if session_mode else ""
    boost_operation = os.getenv("STATUSMANAGER_BOOST_OPERATION")
    page.title = (
        f"StatusManager v{APP_VERSION} - Boost {boost_batch}" if boost_batch else
        f"StatusManager v{APP_VERSION} - Sessão paralela"
        if session_mode else f"StatusManager v{APP_VERSION}"
    )

    logger = Logger_Manager(f"robos_log_{os.getpid()}.log")

    # ---- Componentes base ----
    login_field = Login_and_pass.login()
    password_field = Login_and_pass.password()
    # O contêiner desenha a única borda. O campo mantém o texto dentro dela.
    field_border = "#1AFFFFFF"
    field_focus_border = "#75E7ED"
    field_surface = "#152137"
    for field, placeholder in ((login_field, "Login"), (password_field, "Senha")):
        field.label = None
        field.hint_text = placeholder
        field.hint_style = ft.TextStyle(color="#A4B2C8", size=14)
        field.border = ft.InputBorder.NONE
        field.content_padding = ft.padding.symmetric(horizontal=12, vertical=0)
        field.text_vertical_align = ft.VerticalAlignment.CENTER
    status_dropdown = Status_Selection.dropdown()
    if boost_batch or hub_job_id:
        status_dropdown.value = assigned_operation or boost_operation
        status_dropdown.disabled = True
    boost_lock = threading.Lock()
    boost_workers = []
    status_dropdown.border_color = "#34445C"
    status_dropdown.focused_border_color = "#83E5EE"
    status_dropdown.bgcolor = "#0C1524"
    progress_accent = "#75E7ED"
    glass_fill = "#0DFFFFFF"  # Flet usa ARGB. 0D equivale a cerca de 5% de branco.
    glass_border = "#29FFFFFF"
    active_snapshot_xlsx = None
    automation_running = False
    run_id = None
    pause_active = False
    hub_guard = threading.RLock()
    hub_waiting = []
    hub_processes = {}
    hub_owner = None
    hub_credentials = None
    hub_authenticating = False
    hub_stopping = threading.Event()
    hub_source = None
    hub_detail = None

    remember_checkbox = ft.Checkbox(
        label="Lembrar Usuário e Senha",
        label_style=ft.TextStyle(size=12, color=ft.Colors.WHITE),
        value=False,
        active_color="#FFD05E",
        check_color="#171408",
    )
    env_display_path = "Sessão autenticada do hub"
    if not hub_job_id:
        try:
            env_display_path = get_env_path(logger)
        except Exception as e:
            env_display_path = f"Erro ao resolver .env: {e}"
            logger.error(env_display_path)

    def compact_path(path):
        path = str(path)
        drive = os.path.splitdrive(path)[0]
        marker = f"{os.sep}Robos{os.sep}"
        marker_hidden = f"{os.sep}.Robos{os.sep}"

        if marker in path:
            return f"{drive}{os.sep}...{path[path.index(marker):]}"
        if marker_hidden in path:
            return f"{drive}{os.sep}...{path[path.index(marker_hidden):]}"
        if ".Logins" in path:
            return f"{drive}{os.sep}...{path[path.index('.Logins'):]}"
        return f"{drive}{os.sep}...{os.path.basename(path)}" if drive else os.path.basename(path)

    env_path_text = ft.Text(
        value=f"Credenciais: {compact_path(env_display_path)}",
        color=ft.Colors.WHITE70,
        size=10,
        expand=True,
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,
        tooltip=env_display_path,
    )

    def copy_env_path(e):
        page.set_clipboard(env_display_path)
        logger.info(f"Caminho do .env copiado: {env_display_path}")
        page.snack_bar = ft.SnackBar(ft.Text("Caminho do .env copiado"))
        page.snack_bar.open = True
        page.update()

    progress_bar_width = max(520, min(1100, int(page.window.width or 1180) - 500))
    task_bar_width = max(500, progress_bar_width - 30)
    progress_bar = ft.ProgressBar(
        width=progress_bar_width,
        bar_height=8,
        border_radius=8,
        color=progress_accent,
        bgcolor="#2B4058",
        value=0,
    )
    progress_shimmer = ft.Container(
        left=0,
        top=0,
        width=190,
        height=8,
        opacity=0,
        offset=ft.Offset(-2, 0),
        gradient=ft.LinearGradient(
            begin=ft.Alignment(-1, 0),
            end=ft.Alignment(1, 0),
            colors=["#0075E7ED", "#C5FFFFFF", "#0075E7ED"],
        ),
        animate_offset=ft.Animation(1450, ft.AnimationCurve.LINEAR),
    )
    progress_shimmer_stack = ft.Stack(
        controls=[progress_bar, progress_shimmer],
        width=progress_bar_width,
        height=8,
        clip_behavior=ft.ClipBehavior.HARD_EDGE,
    )
    progress_counter = ft.Text(
        value="0/0 · 0%", color="#EFF5FF", size=33, weight=ft.FontWeight.BOLD,
    )
    micro_status = ft.Text(
        value="Aguardando execução",
        color="#B3BECD",
        expand=True,
        size=11,
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,
    )
    micro_activity_line = ft.Row(
        controls=[
            ft.Icon(ft.Icons.RADAR, color="#61DEA0", size=15),
            micro_status,
        ],
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        visible=False,
    )
    micro_empty_state = ft.Container(
        content=ft.Row(
            controls=[
                ft.Container(
                    content=ft.Icon(ft.Icons.PLAY_CIRCLE_OUTLINE, color="#93A0B1", size=21),
                    width=38,
                    height=38,
                    alignment=ft.Alignment(0, 0),
                    bgcolor="#202833",
                    border_radius=12,
                ),
                ft.Column(
                    controls=[
                        ft.Text("Pronto para começar", color="#E8EDF4", size=12,
                                weight=ft.FontWeight.W_600),
                        ft.Text("Escolha uma operação e clique em Iniciar execução.",
                                color="#A4B2C8", size=10),
                    ],
                    spacing=3,
                    expand=True,
                ),
            ],
            spacing=11,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        padding=ft.padding.symmetric(horizontal=12, vertical=10),
        bgcolor="#08FFFFFF",
        border=ft.border.all(1, "#10FFFFFF"),
        border_radius=12,
    )
    info_text = ft.Text(
        value=("Sessão paralela · progresso:" if session_mode else "Progresso desta janela:"),
        color="#E9EDF4",
        size=13,
        weight=ft.FontWeight.W_600,
    )

    def update_progress(current, total, activity=None):
        ratio = max(0, min(1, current / total)) if total else 0
        progress_counter.value = f"{current}/{total} · {ratio:.0%}"
        progress_bar.value = ratio
        progress_bar.color = progress_accent
        micro_empty_state.visible = False
        micro_activity_line.visible = True
        if activity is not None:
            micro_status.value = str(activity)
            micro_status.tooltip = str(activity)
        publish_session_state(
            mode=status_dropdown.value or "Função não selecionada",
            status="executando",
            completed=current,
            total=total,
            active_item=micro_status.value,
        )
        page.update()

    task_count_text = ft.Text("0 janelas", color="#B7C1D0", size=11)
    task_cards = ft.ListView(expand=True, spacing=10, padding=0, visible=False)
    empty_tasks_state = ft.Container(
        content=ft.Column(
            controls=[
                ft.Container(
                    content=ft.Icon(ft.Icons.INBOX_OUTLINED, color="#8793A4", size=25),
                    width=52,
                    height=52,
                    alignment=ft.Alignment(0, 0),
                    bgcolor="#202833",
                    border=ft.border.all(1, "#303B49"),
                    border_radius=16,
                ),
                ft.Text("Nenhuma tarefa nesta sessão", color="#E7EBF2", size=13,
                        weight=ft.FontWeight.W_600),
                ft.Text("Inicie uma operação ou abra outra janela para acompanhar o robô.",
                        color="#A4B2C8", size=11, text_align=ft.TextAlign.CENTER),
            ],
            spacing=8,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            alignment=ft.MainAxisAlignment.CENTER,
        ),
        expand=True,
        alignment=ft.Alignment(0, 0),
        visible=True,
    )

    def _animate_shimmer_end(control, is_active):
        if is_active():
            control.offset = ft.Offset(-2 if control.offset.x > 0 else 3.4, 0)
            page.update()

    progress_shimmer.on_animation_end = lambda _: _animate_shimmer_end(
        progress_shimmer, lambda: automation_running and not pause_active
    )

    def pause_checkpoint():
        nonlocal pause_active
        current_run = run_id
        if get_session_pause(os.getpid(), current_run) is not True:
            return

        previous_activity = micro_status.value
        pause_active = True
        micro_status.value = "Pausada. Use Retomar em Janelas e tarefas."
        micro_status.tooltip = micro_status.value
        progress_bar.color = "#F6CA71"
        progress_shimmer.opacity = 0
        progress_shimmer.offset = ft.Offset(-2, 0)
        login_button.content.controls[0].name = ft.Icons.PAUSE
        login_button.content.controls[1].value = "Pausado"
        login_button.scale = 1.0
        publish_session_state(status="pausada", active_item=micro_status.value)
        page.update()

        while get_session_pause(os.getpid(), current_run) is not False:
            time.sleep(0.25)

        pause_active = False
        micro_status.value = previous_activity
        micro_status.tooltip = previous_activity
        progress_bar.color = progress_accent
        progress_shimmer.opacity = 0.8
        progress_shimmer.offset = ft.Offset(3.4, 0)
        login_button.content.controls[0].name = ft.Icons.HOURGLASS_TOP
        login_button.content.controls[1].value = "Processando..."
        login_button.scale = 0.97
        publish_session_state(status="executando", active_item=previous_activity)
        page.update()

    def _status_badge(status, pulse=False):
        badge_styles = {
            "na_fila": ("NA FILA", "#352D22", "#F6CA71", "#F6CA71"),
            "iniciando": ("INICIANDO", "#133447", "#75E7ED", "#75E7ED"),
            "executando": ("EM EXECUÇÃO", "#133447", "#75E7ED", "#75E7ED"),
            "pausando": ("PAUSA SOLICITADA", "#352D22", "#F6CA71", "#F6CA71"),
            "pausada": ("PAUSADA", "#352D22", "#F6CA71", "#F6CA71"),
            "retomando": ("RETOMANDO", "#133447", "#75E7ED", "#75E7ED"),
            "concluída": ("CONCLUÍDA", "#16362D", "#7CE4A9", "#7CE4A9"),
            "com_erros": ("COM ERROS", "#352D22", "#F6CA71", "#F6CA71"),
            "sem_itens": ("SEM ITENS", "#352D22", "#F6CA71", "#F6CA71"),
            "erro": ("ERRO", "#3B2332", "#FF9EA8", "#F87887"),
            "interrompida": ("INTERROMPIDA", "#352D22", "#F6CA71", "#F6CA71"),
            "ociosa": ("OCIOSA", "#352D22", "#F6CA71", "#F6CA71"),
        }
        label, bg, fg, dot = badge_styles.get(
            status, (str(status).upper(), "#232A34", "#A4AFBD", "#7C8796")
        )
        dot_control = ft.Container(
            width=7,
            height=7,
            bgcolor=dot,
            border_radius=5,
            scale=1.0,
            animate_scale=ft.Animation(650, ft.AnimationCurve.EASE_IN_OUT),
        )
        badge = ft.Container(
            content=ft.Row(
                controls=[
                    dot_control,
                    ft.Text(label, color=fg, size=9, weight=ft.FontWeight.BOLD),
                ],
                spacing=7,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=ft.padding.symmetric(horizontal=9, vertical=6),
            bgcolor=bg,
            border=ft.border.all(1, f"#33{dot.lstrip('#')}"),
            border_radius=20,
        )
        if pulse:
            def _pulse(_):
                dot_control.scale = 1.45 if dot_control.scale == 1.0 else 1.0
                page.update()

            dot_control.on_animation_end = _pulse
        return badge

    def _shimmer_for_status(status):
        shimmer = ft.Container(
            left=0,
            top=0,
            width=130,
            height=6,
            opacity=0.82 if status == "executando" else 0,
            offset=ft.Offset(-2, 0),
            gradient=ft.LinearGradient(
                begin=ft.Alignment(-1, 0),
                end=ft.Alignment(1, 0),
                colors=["#00FFFFFF", "#8CFFFFFF", "#00FFFFFF"],
            ),
            animate_offset=ft.Animation(1300, ft.AnimationCurve.LINEAR),
        )
        shimmer.on_animation_end = lambda _: _animate_shimmer_end(
            shimmer, lambda: status == "executando"
        )
        return shimmer

    def _task_card(state):
        total = int(state.get("total", 0) or 0)
        completed = int(state.get("completed", 0) or 0)
        ratio = min(1, completed / total) if total else 0
        status = state.get("status", "ociosa")
        color = {
            "executando": progress_accent,
            "pausada": "#F6CA71",
            "concluída": "#7CE4A9",
            "com_erros": "#F6CA71",
            "sem_itens": "#F6CA71",
            "erro": "#F06572",
            "ociosa": "#687587",
            "interrompida": "#D9AA42",
        }.get(status, ft.Colors.WHITE70)
        item_text = str(state.get("active_item", "Aguardando tarefa"))
        batch = state.get("boost_batch")
        task_title = str(state.get("mode", "StatusManager"))
        if not state.get("hub_job_id"):
            task_title += f" · janela {state.get('pid', '')}"
        if batch:
            task_title = f"Boost {batch} · {task_title}"
        result_path = state.get("result_path")
        detail_text = ft.Text(
            item_text, color="#A8B3C2", size=11, max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS, tooltip=item_text,
        )
        result_actions = []
        view_status = status
        task_run_id = state.get("run_id")
        if task_run_id and status in ("executando", "pausada"):
            pause_requested = bool(state.get("pause_requested"))
            pending = status == "executando" and pause_requested
            resuming = status == "pausada" and not pause_requested
            if pending:
                view_status = "pausando"
            elif resuming:
                view_status = "retomando"

            def change_pause(_):
                if not set_session_pause(state.get("pid"), task_run_id, not pause_requested):
                    show_boost_message("Essa execução mudou de estado. Confira o card atualizado.")

            result_actions.append(
                ft.TextButton(
                    "Retomando..." if resuming else "Retomar" if status == "pausada" else
                    "Cancelar pausa" if pending else "Pausar",
                    icon=ft.Icons.PLAY_ARROW if pause_requested else ft.Icons.PAUSE,
                    icon_color="#F6CA71", style=ft.ButtonStyle(color="#F6CA71"),
                    on_click=change_pause,
                    disabled=resuming,
                )
            )
        if status in ("concluída", "com_erros", "sem_itens", "erro") and is_result_path(result_path):
            def notify_open_error(message):
                detail_text.value = message
                detail_text.tooltip = message

            result_actions.append(
                ft.TextButton(
                    "Abrir resultado", icon=ft.Icons.OPEN_IN_NEW, icon_color="#FFD05E",
                    style=ft.ButtonStyle(color="#FFD05E"),
                    tooltip=os.path.basename(result_path),
                    on_click=lambda _: open_result_file(result_path, notify_open_error),
                )
            )
        if hub_mode and state.get("hub_job_id"):
            result_actions.append(ft.IconButton(
                ft.Icons.INFO_OUTLINE, icon_color="#B7C7DB", icon_size=16,
                tooltip="Detalhes da tarefa", on_click=lambda _: show_hub_details(state),
            ))
        card = ft.Container(
            content=ft.Column(
                controls=[
                    ft.Row(
                        controls=[
                            ft.Text(
                                task_title,
                                color="#EFF5FF",
                                size=12,
                                weight=ft.FontWeight.W_600,
                                expand=True,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            _status_badge(view_status, pulse=view_status == "executando"),
                            *result_actions,
                        ],
                        spacing=8,
                    ),
                    detail_text,
                    ft.Stack(
                        controls=[
                            ft.ProgressBar(
                                width=task_bar_width,
                                bar_height=6,
                                border_radius=6,
                                value=ratio,
                                color=color,
                                bgcolor="#31435D",
                            ),
                            _shimmer_for_status(status),
                        ],
                        width=task_bar_width,
                        height=6,
                        clip_behavior=ft.ClipBehavior.HARD_EDGE,
                    ),
                    ft.Text(f"{completed}/{total} itens · {ratio:.0%}", color="#A4B2C8", size=11),
                ],
                spacing=4,
            ),
            padding=12,
            bgcolor="#59101A2B",
            border=ft.border.all(1, "#12FFFFFF"),
            border_radius=12,
            animate=ft.Animation(240, ft.AnimationCurve.EASE_IN_OUT),
            animate_offset=ft.Animation(280, ft.AnimationCurve.EASE_OUT),
            animate_opacity=ft.Animation(280, ft.AnimationCurve.EASE_OUT),
            animate_scale=ft.Animation(220, ft.AnimationCurve.EASE_OUT),
            opacity=0.72,
            offset=ft.Offset(0, 0.025),
            on_hover=lambda e: _task_card_hover(e, card),
            data=status,
        )
        return card

    def _task_card_hover(e, card):
        hovered = e.data == "true"
        card.scale = 1.012 if hovered else 1.0
        card.border = ft.border.all(1, "#465466" if hovered else "#12FFFFFF")
        page.update()

    def refresh_session_panel():
        previous_signature = None
        while True:
            try:
                states = hub_panel_states()
            except OSError as exc:
                logger.warning(f"Não foi possível ler as tarefas do hub: {exc}")
                time.sleep(1)
                continue
            signature = tuple(
                (
                    state.get("pid"), state.get("mode"), state.get("status"),
                    state.get("completed"), state.get("total"), state.get("active_item"),
                    state.get("result_path"), state.get("boost_batch"),
                    state.get("run_id"), state.get("pause_requested"),
                    state.get("hub_job_id"),
                )
                for state in states
            )
            if signature != previous_signature:
                task_cards.controls = [_task_card(state) for state in states]
                task_cards.visible = bool(states)
                empty_tasks_state.visible = not states
                task_count_text.value = f"{len(states)} tarefa(s)" if hub_mode else f"{len(states)} janela(s)"
                if hub_detail:
                    selected_id = hub_detail[0]
                    selected = next((state for state in states if state.get("hub_job_id") == selected_id), None)
                    if selected:
                        update_hub_detail(selected, hub_detail)
                page.update()
                time.sleep(0.035)
                for card in task_cards.controls:
                    card.opacity = 1
                    card.offset = ft.Offset(0, 0)
                    if card.data == "executando":
                        card.content.controls[0].controls[1].content.controls[0].scale = 1.35
                        card.content.controls[2].controls[1].offset = ft.Offset(3.8, 0)
                page.update()
                previous_signature = signature
            time.sleep(1)

    def heartbeat_session():
        publish_session_state()
        while True:
            time.sleep(5)
            publish_session_state()

    publish_session_state(
        mode=assigned_operation or boost_operation or "Aguardando",
        status="ociosa",
        completed=0,
        total=0,
        active_item="Pronto para iniciar",
        boost_batch=boost_batch,
        hub_job_id=hub_job_id,
    )

    # ========================================================
    # AÇÕES DE UI (pasta, whatsapp, fechar)
    # ========================================================

    def open_whatsapp(e):
        webbrowser.open(WHATSAPP_URL)
        logger.info("Link do WhatsApp aberto")

    def open_project_folder(e):
        try:
            folder = get_robos_base_path(logger)
            if not hub_mode:
                folder = get_validation_dir(folder)
            os.startfile(folder)
            logger.info(f"Pasta do projeto aberta: {folder}")
        except OSError as exc:
            show_boost_message(f"Não foi possível abrir a pasta de dados. {exc}")

    def is_result_path(path):
        return isinstance(path, str) and os.path.isabs(path) and Path(path).suffix.lower() == ".xlsx"

    def open_result_file(path, on_error):
        try:
            if not is_result_path(path) or not os.path.isfile(path):
                raise FileNotFoundError("A planilha de resultado não está disponível.")
            os.startfile(path)
        except OSError as exc:
            logger.error(f"Não foi possível abrir a planilha de resultado: {exc}")
            on_error("Não foi possível abrir o resultado. Confira a planilha na pasta de dados.")
            page.update()

    def launch_session(base_path, folder, **extra_env):
        child_env = os.environ.copy()
        child_env.update(ROBOS_HOME=base_path, STATUSMANAGER_DATA_DIR=str(folder), **extra_env)
        command = [sys.executable]
        if not getattr(sys, "frozen", False):
            command.append(str(Path(__file__).resolve()))
        return subprocess.Popen(
            command,
            cwd=str(BASE_DIR),
            env=child_env,
            close_fds=True,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )

    def show_boost_message(message):
        page.open(ft.SnackBar(ft.Text(message, color="#EFF5FF"), bgcolor="#263348", duration=8000))

    def update_hub_detail(state, details):
        _, badge, count, activity = details
        status = state.get("status", "ociosa")
        if status == "executando" and state.get("pause_requested"):
            status = "pausando"
        badge.content = _status_badge(status)
        completed, total = state.get("completed", 0), state.get("total", 0)
        count.value = f"{completed}/{total} itens"
        activity.value = str(state.get("active_item", "Aguardando tarefa."))

    def show_hub_details(state):
        nonlocal hub_detail
        badge = ft.Container()
        count = ft.Text(size=25, weight=ft.FontWeight.BOLD, color="#EFF5FF")
        activity = ft.Text(color="#B7C7DB", size=13, selectable=True)
        hub_detail = state["hub_job_id"], badge, count, activity
        update_hub_detail(state, hub_detail)

        def close_details(_):
            nonlocal hub_detail
            hub_detail = None
            page.close(dialog)

        def dismiss_details(_):
            nonlocal hub_detail
            hub_detail = None

        title = str(state.get("mode", "Detalhes da tarefa"))
        if state.get("boost_batch"):
            title += f" · Boost {state['boost_batch']}"
        dialog = ft.AlertDialog(
            modal=True, bgcolor="#142035",
            title=ft.Text(title, color="#EFF5FF"),
            content=ft.Column([badge, count, activity], tight=True, width=355, spacing=10),
            actions=[ft.TextButton("Fechar detalhes", on_click=close_details,
                                   style=ft.ButtonStyle(color="#75E7ED"))],
            on_dismiss=dismiss_details,
        )
        page.open(dialog)

    def select_hub_source(result):
        nonlocal hub_source
        if not result.files or not result.files[0].path:
            return
        candidate = Path(result.files[0].path)
        if not is_result_path(str(candidate)):
            show_boost_message("Escolha uma planilha .xlsx.")
            return
        hub_source = candidate
        hub_source_name.value = candidate.name
        hub_source_name.tooltip = str(candidate)
        page.update()

    def hub_job_preview(job, status="na_fila", detail="Aguardando vaga no hub."):
        return {
            "hub_job_id": job["id"], "pid": "", "mode": job["operation"],
            "boost_batch": job["batch"], "status": status, "active_item": detail,
            "completed": 0, "total": job["total"], "updated_at": job["created"],
        }

    def hub_panel_states():
        live = read_session_states()
        if not hub_mode:
            return live
        with hub_guard:
            waiting = list(hub_waiting)
            starting = [entry[0] for entry in hub_processes.values()]
        completed = hub_history()
        active = {state["hub_job_id"]: state for state in live if state.get("hub_job_id")}
        for job in starting:
            if job["id"] not in completed:
                active.setdefault(job["id"], hub_job_preview(job, "iniciando", "Abrindo aba da tarefa."))
        for job in waiting:
            active.setdefault(job["id"], hub_job_preview(job))
        # O registro persistido prevalece após o encerramento do processo.
        active.update(completed)
        statuses = {"executando": 0, "pausada": 0, "iniciando": 1, "na_fila": 2}
        ordered = sorted(active.values(), key=lambda state: (
            statuses.get(state.get("status"), 3), -state.get("updated_at", 0),
        ))
        return ordered + [state for state in live if not state.get("hub_job_id")
                          and state.get("pid") != os.getpid()]

    def set_hub_banner(message):
        micro_empty_state.visible = False
        micro_activity_line.visible = True
        micro_status.value = message
        micro_status.tooltip = message
        connected = message.startswith("Sessão do portal conectada")
        progress_counter.value = "Conectado" if connected else "Sessão do portal"
        progress_bar.value = 1 if connected else 0
        login_field.disabled = connected
        password_field.disabled = connected
        page.update()

    def enqueue_hub_task(boost=False):
        nonlocal hub_credentials
        if hub_stopping.is_set() or not boost_lock.acquire(blocking=False):
            return
        try:
            operation = status_dropdown.value
            if not operation:
                show_boost_message("Escolha a função da nova tarefa.")
                return
            if boost and operation not in BOOST_OPERATIONS:
                show_boost_message("O Boost aceita Procurar, Histórico ou Cadastrar Ativos.")
                return
            username = excel_value_to_text(login_field.value)
            password = excel_value_to_text(password_field.value)
            with hub_guard:
                needs_credentials = hub_owner is None and not hub_authenticating and hub_credentials is None
            if needs_credentials and (not username or not password):
                show_boost_message("Informe login e senha para autenticar o hub.")
                return

            base_path = get_robos_base_path(logger)
            source = hub_source or Path(get_validation_dir(base_path)) / "Dados.xlsx"
            if not source.is_file():
                show_boost_message("Selecione um arquivo .xlsx para iniciar a tarefa.")
                return

            group = uuid.uuid4().hex
            task_root = get_results_dir(base_path) / "Hub" / group
            if boost:
                batches = prepare_boost_batches(source, task_root, operation)
            else:
                task_root.mkdir(parents=True, exist_ok=False)
                with _excel_file_lock(source):
                    shutil.copy2(source, task_root / "Dados.xlsx")
                batches = [(task_root, 0)]
            created = time.time()
            jobs = [
                {
                    "id": f"{group}-{index}", "group": group, "operation": operation,
                    "dir": folder, "base": base_path, "created": created,
                    "batch": f"{index}/2" if boost else "", "total": count,
                }
                for index, (folder, count) in enumerate(batches, 1)
            ]
            with hub_guard:
                if username and password and not hub_authenticating:
                    hub_credentials = (username, password, remember_checkbox.value)
                hub_waiting.extend(jobs)
            show_boost_message(
                "Dois lotes adicionados ao hub." if boost else "Tarefa adicionada ao hub."
            )
        except (BoostInputError, BoostRegistrationError) as exc:
            show_boost_input_notice(exc, source)
        except (OSError, ValueError) as exc:
            logger.error(f"Não foi possível preparar a tarefa do hub: {exc}")
            show_boost_message(f"Não foi possível preparar a tarefa. {exc}")
        finally:
            boost_lock.release()

    def spawn_hub_job(job, address):
        child_env = os.environ.copy()
        for key in ("LOGINADM", "SENHAADM"):
            child_env.pop(key, None)
        child_env.update(
            ROBOS_HOME=job["base"], STATUSMANAGER_DATA_DIR=str(job["dir"]),
            STATUSMANAGER_HUB_JOB=job["id"], STATUSMANAGER_HUB_OPERATION=job["operation"],
            STATUSMANAGER_HUB_BROWSER=address, STATUSMANAGER_BOOST_BATCH=job["batch"],
            STATUSMANAGER_BOOST_OPERATION=job["operation"] if job["batch"] else "",
        )
        command = [sys.executable]
        if not getattr(sys, "frozen", False):
            command.append(str(Path(__file__).resolve()))
        return subprocess.Popen(
            [*command, "--hub-worker"], cwd=str(BASE_DIR), env=child_env, close_fds=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def store_hub_result(state):
        try:
            archive_hub_job(state)
        except OSError as exc:
            logger.error(f"Não foi possível guardar a tarefa do hub: {exc}")

    def monitor_hub():
        nonlocal hub_owner, hub_credentials, hub_authenticating
        while not hub_stopping.wait(0.35):
            with hub_guard:
                finished = [item for item in hub_processes.values() if item[1].poll() is not None]
                for job, process in finished:
                    try:
                        if job["id"] not in hub_history():
                            state = next((item for item in read_session_states()
                                          if item.get("hub_job_id") == job["id"]), {})
                            if state.get("status") in HUB_TERMINAL:
                                store_hub_result(state)
                            else:
                                store_hub_result(hub_job_preview(
                                    job, "erro", f"A tarefa encerrou antes de publicar o resultado ({process.returncode}).",
                                ))
                    except OSError as exc:
                        logger.error(f"Não foi possível guardar a tarefa do hub: {exc}")
                    hub_processes.pop(job["id"], None)

                if not hub_waiting:
                    continue
                if not can_start_hub_job(hub_waiting[0], [item[0] for item in hub_processes.values()]):
                    continue
                needs_check = hub_owner is not None and not hub_processes
                if not hub_processes:
                    hub_authenticating = True
                    credentials = hub_credentials
                    hub_credentials = None
                else:
                    credentials = None

            if not hub_processes:
                try:
                    if needs_check:
                        try:
                            hub_owner.get(MENU_URL)
                            if not hub_owner.current_url.startswith(MENU_URL):
                                raise ValueError("Sessão expirada.")
                        except (WebDriverException, ValueError):
                            try:
                                close_task_browser(hub_owner)
                            except WebDriverException:
                                pass
                            hub_owner = None
                    if hub_owner is None:
                        if not credentials:
                            raise ValueError("Sessão expirada. Informe as credenciais e adicione a tarefa novamente.")
                        username, password, remember = credentials
                        set_hub_banner("Abrindo o Chrome para autenticar o hub...")
                        hub_owner = open_task_browser()
                        authenticate_portal(hub_owner, username, password, set_hub_banner)
                        save_credentials(username, password, remember, logger)
                    set_hub_banner("Sessão do portal conectada. Adicione novas tarefas sem outro login.")
                except Exception as exc:
                    logger.error(f"Não foi possível autenticar o hub: {exc}")
                    try:
                        close_task_browser(hub_owner)
                    except WebDriverException:
                        pass
                    hub_owner = None
                    with hub_guard:
                        failed, hub_waiting[:] = list(hub_waiting), []
                    for job in failed:
                        store_hub_result(hub_job_preview(job, "erro", "Falha na autenticação do hub."))
                    set_hub_banner("Falha na autenticação. Confira o Chrome e tente novamente.")
                    continue
                finally:
                    with hub_guard:
                        hub_authenticating = False

            with hub_guard:
                address = hub_owner.capabilities.get("goog:chromeOptions", {}).get("debuggerAddress")
                while hub_waiting and can_start_hub_job(
                    hub_waiting[0], [item[0] for item in hub_processes.values()]
                ):
                    job = hub_waiting.pop(0)
                    try:
                        if not address:
                            raise ValueError("O Chrome não disponibilizou a sessão local.")
                        hub_processes[job["id"]] = (job, spawn_hub_job(job, address))
                    except (OSError, ValueError) as exc:
                        store_hub_result(hub_job_preview(job, "erro", str(exc)))

    def close_hub(e=None, version_exe=None, *, rollback=False):
        if not hub_mode:
            page.window.close()
            return
        with hub_guard:
            if hub_processes or hub_waiting or hub_authenticating or boost_lock.locked():
                show_boost_message("Aguarde as tarefas do hub. Você pode fechar os detalhes sem interrompê-las.")
                return False
            if version_exe:
                try:
                    command = "--rollback" if rollback else "--apply-update"
                    updates.start_exe(version_exe, command, Path(sys.executable).resolve(), os.getpid())
                except OSError as exc:
                    logger.error(f"Não foi possível iniciar a troca de versão: {exc}")
                    show_boost_message(f"Não foi possível iniciar a troca de versão. {exc}")
                    return False
            hub_stopping.set()
            driver = hub_owner
        try:
            close_task_browser(driver)
        except WebDriverException as exc:
            logger.warning(f"Falha ao fechar o Chrome do hub: {exc}")
        finally:
            page.window.destroy()
        return True

    def request_rollback(_):
        target = Path(sys.executable).resolve()
        try:
            if not getattr(sys, "frozen", False) or not updates.can_rollback(target):
                show_boost_message("Ainda não existe uma versão anterior guardada nesta instalação.")
                return
        except (OSError, ValueError) as exc:
            show_boost_message(f"Não foi possível ler a versão guardada. {exc}")
            return

        def confirm(e):
            page.close(dialog)
            close_hub(e, version_exe=updates.recovery_exe(target), rollback=True)

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Voltar à versão anterior?"),
            content=ft.Text(
                "O hub será fechado e a versão guardada nesta instalação será aberta. "
                "As planilhas, os resultados e as alterações já gravadas no portal serão preservados."
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda e: page.close(dialog)),
                ft.FilledButton("Voltar à versão anterior", on_click=confirm),
            ],
        )
        page.open(dialog)

    def show_boost_input_notice(error, source):
        registration_error = isinstance(error, BoostRegistrationError)
        has_input = not registration_error and error.identifiers == 1
        if registration_error:
            title = "Revise a aba Cadastrar"
            detail = str(error)
            hint = "A planilha original está intacta. Corrija as linhas indicadas e tente de novo."
        elif has_input:
            title = "Só um identificador no lote"
            if error.rows == 1:
                detail = "Há uma linha elegível, com um único identificador."
            else:
                detail = f"As {error.rows} linhas elegíveis usam o mesmo identificador."
            hint = "Use a execução normal ou acrescente outro identificador no Dados.xlsx."
        else:
            title = "Nenhum item para consultar"
            detail = "A planilha não tem linhas elegíveis com identificador preenchido."
            hint = "Preencha a coluna Ativo/Mac/Serie na aba principal e tente novamente."

        def open_input(_):
            open_result_file(str(source), show_boost_message)

        def run_without_boost(event):
            page.close(dialog)
            login_function(event)

        actions = [
            ft.TextButton("Fechar", on_click=lambda _: page.close(dialog),
                          style=ft.ButtonStyle(color="#B7C7DB")),
            ft.TextButton("Abrir planilha", icon=ft.Icons.OPEN_IN_NEW, on_click=open_input,
                          style=ft.ButtonStyle(color="#75E7ED")),
        ]
        if has_input:
            actions.append(ft.FilledButton(
                "Iniciar sem Boost", on_click=run_without_boost,
                style=ft.ButtonStyle(bgcolor="#FFD05E", color="#171408"),
            ))
        dialog = ft.AlertDialog(
            modal=True,
            bgcolor="#142035",
            title=ft.Row([
                ft.Icon(ft.Icons.INFO_OUTLINE, color="#FFD05E"),
                ft.Text(title, color="#EFF5FF", size=19, weight=ft.FontWeight.BOLD),
            ], spacing=10),
            content=ft.Column([
                ft.Text(detail, color="#EFF5FF", size=14),
                ft.Text(hint, color="#B7C7DB", size=12),
            ], width=385, tight=True, spacing=9),
            actions=actions,
            actions_alignment=ft.MainAxisAlignment.END,
        )
        page.open(dialog)

    def boost_is_open():
        return any(worker.poll() is None for worker in boost_workers)

    def open_boost(e):
        if hub_mode:
            enqueue_hub_task(boost=True)
            return
        if boost_batch or not boost_lock.acquire(blocking=False):
            return
        try:
            if automation_running or boost_is_open():
                show_boost_message("Feche as janelas do lote anterior ou aguarde a execução atual.")
                return
            operation = status_dropdown.value
            if operation not in BOOST_OPERATIONS:
                show_boost_message("Para usar o Boost, selecione Procurar, Histórico ou Cadastrar Ativos.")
                return

            boost_button.disabled = True
            page.update()
            base_path = get_robos_base_path(logger)
            source = Path(get_validation_dir(base_path)) / "Dados.xlsx"
            if not source.is_file():
                show_boost_message("Dados.xlsx não encontrado. Prepare a planilha antes de abrir o Boost.")
                return
            batch_root = get_results_dir(base_path) / "Sessoes" / f"Boost-{uuid.uuid4().hex}"
            batches = prepare_boost_batches(source, batch_root, operation)
            boost_workers.clear()
            try:
                for index, (folder, _) in enumerate(batches, 1):
                    boost_workers.append(launch_session(
                        base_path, folder,
                        STATUSMANAGER_BOOST_BATCH=f"{index}/2",
                        STATUSMANAGER_BOOST_OPERATION=operation,
                    ))
            except OSError as exc:
                logger.error(f"Não foi possível abrir todas as janelas do Boost: {exc}")
                show_boost_message(
                    f"Foram abertas {len(boost_workers)} de 2 janelas. O lote local está em {batch_root}."
                )
                return
            counts = " e ".join(str(count) for _, count in batches)
            show_boost_message(
                f"Boost pronto: lotes de {counts} itens. Inicie a execução nas duas janelas."
            )
        except (BoostInputError, BoostRegistrationError) as exc:
            logger.info(f"Não foi possível dividir a planilha em dois lotes: {exc}")
            show_boost_input_notice(exc, source)
        except Exception as exc:
            logger.error(f"Não foi possível preparar o Boost: {exc}")
            show_boost_message(f"Não foi possível preparar o Boost. {exc}")
        finally:
            boost_button.disabled = False
            boost_lock.release()
            page.update()

    def open_parallel_session(e):
        """Abre outra janela com Chrome e uma cópia própria do Dados.xlsx."""
        if hub_mode:
            hub_picker.pick_files(allow_multiple=False, allowed_extensions=["xlsx"],
                                  file_type=ft.FilePickerFileType.CUSTOM)
            return
        if boost_batch or boost_lock.locked() or boost_is_open():
            show_boost_message("O Boost já está usando lotes separados. Use as janelas dos lotes.")
            return
        base_path = get_robos_base_path(logger)
        source_dir = get_validation_dir(base_path)
        source_xlsx = (
            active_snapshot_xlsx
            if active_snapshot_xlsx and os.path.isfile(active_snapshot_xlsx)
            else os.path.join(source_dir, "Dados.xlsx")
        )
        if not os.path.isfile(source_xlsx):
            py.alert(
                "Não encontrei Dados.xlsx para criar uma sessão paralela. "
                "Execute ou prepare o arquivo na janela principal primeiro.",
                title="Arquivo de dados ausente",
            )
            return

        if automation_running and not active_snapshot_xlsx:
            py.alert(
                "Não consegui preparar uma cópia estável dos dados para esta execução. "
                "Tente abrir a janela paralela novamente quando a tarefa terminar.",
                title="Sessão paralela indisponível",
            )
            return

        # Mantém a mesma proteção já usada pelo botão Entrar quando o Excel está aberto.
        try:
            with open(source_xlsx, "r+b"):
                pass
        except OSError:
            py.alert(
                "O arquivo Dados.xlsx está aberto no Excel. Salve e feche o arquivo "
                "antes de abrir uma sessão paralela.",
                title="Feche o arquivo",
            )
            return

        session_name = (
            f"{datetime.now():%Y%m%d_%H%M%S}_{os.getpid()}_{uuid.uuid4().hex[:6]}"
        )
        session_dir = os.path.join(
            get_results_dir(base_path), "Sessoes", session_name, "Code", "Alteração"
        )
        os.makedirs(session_dir, exist_ok=True)
        session_xlsx = os.path.join(session_dir, "Dados.xlsx")

        try:
            with _excel_file_lock(source_xlsx):
                shutil.copy2(source_xlsx, session_xlsx)
            # Confirma que a cópia abriu como um Excel válido antes de iniciar outro processo.
            get_main_sheet_name(session_xlsx)
        except Exception as exc:
            logger.error(f"Não foi possível preparar a sessão paralela: {exc}")
            shutil.rmtree(os.path.dirname(os.path.dirname(session_dir)), ignore_errors=True)
            py.alert(
                f"Não consegui preparar a cópia independente do Dados.xlsx:\n\n{exc}",
                title="Erro ao preparar sessão",
            )
            return

        try:
            launch_session(base_path, session_dir)
            logger.info(f"Sessão paralela iniciada com dados isolados: {session_xlsx}")
            page.snack_bar = ft.SnackBar(
                ft.Text(f"Nova janela aberta. Dados da sessão: {session_xlsx}")
            )
            page.snack_bar.open = True
            page.update()
        except Exception as exc:
            logger.error(f"Erro ao abrir sessão paralela: {exc}")
            shutil.rmtree(os.path.dirname(os.path.dirname(session_dir)), ignore_errors=True)
            py.alert(f"Não consegui abrir outra janela:\n\n{exc}", title="Erro")

    # ========================================================
    # FLUXO PRINCIPAL DE AUTOMAÇÃO (lógica original completa)
    # ========================================================

    def worker_alert(message, title=None):
        if hub_job_id:
            task_workbook = Path(os.environ["STATUSMANAGER_DATA_DIR"]) / "Dados.xlsx"
            publish_session_state(
                status="erro", active_item=message.replace("\n", " ")[:240],
                result_path=str(task_workbook) if task_workbook.is_file() else None,
            )
        else:
            py.alert(message, **({"title": title} if title else {}))

    def process_login():
        nonlocal active_snapshot_xlsx
        username = excel_value_to_text(login_field.value)
        password = excel_value_to_text(password_field.value)
        selected_status = status_dropdown.value

        if not hub_job_id and (not username or not password):
            publish_session_state(status="erro", active_item="Informe login e senha")
            worker_alert("Informe login e senha antes de iniciar.", title="Credenciais obrigatórias")
            restaurar_botao()
            return

        if not selected_status:
            publish_session_state(status="erro", active_item="Selecione uma função")
            worker_alert("Erro: É necessário escolher uma opção: 'Disponível', "
                     "'Defeito/Inutilizado', 'Baixado/Perdido' ou 'Procurar'")
            restaurar_botao()
            return

        if selected_status == "Alterar Modelo":
            worker_alert("A opção 'Alterar Modelo' foi removida desta versão.")
            restaurar_botao()
            return

        base_path = os.environ["ROBOS_HOME"] if hub_job_id else get_robos_base_path(logger)
        validation_dir = get_validation_dir(base_path)
        excel_path = os.path.join(validation_dir, "Dados.xlsx")
        logger.info(f"Caminho do Excel: {excel_path}")

        # Cria planilha se não existir
        if not os.path.exists(excel_path):
            try:
                with _excel_file_lock(excel_path):
                    pd.DataFrame(columns=[
                        "Ativo/Mac/Serie", "Tipo", "Horario Processado",
                        "Ativo", "Antigo Status", "Observação"
                    ]).to_excel(excel_path, sheet_name="Status", index=False)
                logger.info(f"Arquivo Excel criado: {excel_path}")
            except Exception as e:
                logger.error(f"Erro ao criar arquivo Excel: {e}")
                worker_alert(f"Erro ao criar o arquivo Excel: {e}")
                restaurar_botao()
                return
        else:
            # Verifica se o arquivo está aberto
            try:
                with open(excel_path, "r+b"):
                    pass
            except IOError:
                worker_alert("Erro: O arquivo 'Dados.xlsx' está aberto.\n"
                         "Por favor, salve e feche o arquivo antes de continuar.")
                restaurar_botao()
                return

        # Guarda um retrato da planilha no início da execução. As janelas abertas
        # durante o processamento recebem essa cópia inicial, sem dados parciais.
        try:
            snapshot_dir = get_results_dir(base_path) / "Snapshots"
            os.makedirs(snapshot_dir, exist_ok=True)
            snapshot_name = (
                f"Dados_{datetime.now():%Y%m%d_%H%M%S}_{os.getpid()}_{uuid.uuid4().hex[:6]}.xlsx"
            )
            snapshot_path = os.path.join(snapshot_dir, snapshot_name)
            with _excel_file_lock(excel_path):
                shutil.copy2(excel_path, snapshot_path)
            get_main_sheet_name(snapshot_path)
            active_snapshot_xlsx = snapshot_path
            logger.info(f"Cópia base da execução criada: {snapshot_path}")
        except Exception as e:
            active_snapshot_xlsx = None
            logger.error(f"Não foi possível preparar cópia base para sessão paralela: {e}")

        if not hub_job_id:
            save_credentials(username, password, remember_checkbox.value, logger)

        chromedriver = None
        try:
            update_progress(0, 0, "Abrindo aba da tarefa..." if hub_job_id else "Iniciando Chrome...")
            logger.info("Iniciando processo de automação com Chrome")
            try:
                if hub_job_id and not hub_debugger:
                    raise ValueError("A tarefa não recebeu a sessão do hub.")
                chromedriver = open_task_browser(hub_debugger)
            except (SessionNotCreatedException, WebDriverException) as e:
                publish_session_state(status="erro", active_item="Falha ao iniciar Chrome")
                logger.error(f"Erro ao iniciar Chrome/ChromeDriver: {e}")
                if is_chromedriver_version_error(e):
                    worker_alert(CHROME_UPDATE_MESSAGE, title="Atualize o Google Chrome")
                else:
                    worker_alert(f"Erro ao iniciar o Google Chrome:\n\n{e}", title="Erro no Chrome")
                return

            wait = WebDriverWait(chromedriver, 30)

            os.chdir(validation_dir)

            try:
                main_sheet_name = get_main_sheet_name(excel_path)
                tabela = pd.read_excel(excel_path, sheet_name=main_sheet_name)
                logger.info(f"Arquivo Excel lido: {len(tabela)} linhas")

                # Garante que colunas de texto aceitem strings (evita erro float64)
                colunas_texto = [
                    "Modelo", "Modelo Novo", "ID", "Ativo", "Mac", "N.Série",
                    "FSAN", "Antigo Status", "Novo Status", "Observação",
                    "Horario Processado",
                ]
                for col in colunas_texto:
                    if col in tabela.columns:
                        tabela[col] = tabela[col].astype("object")
            except Exception as e:
                logger.error(f"Erro ao ler arquivo Excel: {e}")
                worker_alert(f"Erro ao ler o arquivo Excel: {e}")
                return

            total_rows = len(tabela)
            current_row = 0
            update_progress(current_row, total_rows, "Acessando o sistema...")

            if hub_job_id:
                chromedriver.get(MENU_URL)
                if not chromedriver.current_url.startswith(MENU_URL):
                    worker_alert("O portal não aceitou a sessão compartilhada ou ela expirou.")
                    return
            else:
                try:
                    authenticate_portal(
                        chromedriver, username, password,
                        lambda message: update_progress(0, total_rows, message),
                    )
                except Exception as e:
                    logger.info(f"Houve um erro durante o login: {e}")
                    worker_alert("Falha no login / MFA.")
                    return

            logger.info("Login realizado, aguardando carregamento da página")

            # --- MODO CADASTRAR ATIVOS: fluxo próprio, lê da aba "Cadastrar" ---
            if selected_status == REGISTRATION_OPERATION:
                update_progress(0, 0, "Preparando cadastro de ativos...")
                result = processar_cadastro(
                    chromedriver, wait, excel_path, update_progress, logger, pause_checkpoint,
                    boost_registration=bool(boost_batch or hub_job_id),
                )
                if result is None:
                    show_completion(
                        "erro", "Não foi possível ler a aba Cadastrar",
                        "Confira se a aba existe e se a planilha pode ser aberta.",
                        0, 0, excel_path,
                    )
                else:
                    processed, successes, errors = result
                    if not processed:
                        show_completion(
                            "sem_itens", "Nenhum ativo processado",
                            "A aba Cadastrar não contém linhas de dados.",
                            0, 0, excel_path,
                        )
                    else:
                        show_completion(
                            "com_erros" if errors else "concluída",
                            "Cadastro concluído com erros" if errors else "Cadastro concluído",
                            f"{processed} processados · {successes} cadastrados · {errors} erros",
                            processed, processed, excel_path,
                        )
                return

            chromedriver.get(ATIVOS_URL)
            wait.until(EC.presence_of_element_located(
                (By.XPATH, "/html/body/table[2]/tbody/tr[6]/td/table/tbody/tr/td/font/input[2]"))).click()
            wait.until(EC.presence_of_element_located(
                (By.XPATH, "/html/body/table[2]/tbody/tr[8]/td/input"))).click()
            logger.info("Navegação inicial concluída, iniciando processamento")

            total_rows = len(tabela[tabela["Horario Processado"] != "nan"])
            current_row = 0
            update_progress(0, total_rows, "Preparando lista de ativos...")

            # ---- LOOP DE ITENS ----
            for i, serie in enumerate(tabela["Ativo/Mac/Serie"]):
                if tabela.at[i, "Horario Processado"] == "nan":
                    continue

                pause_checkpoint()
                serie = excel_value_to_text(serie)
                tipo = excel_value_to_text(tabela.at[i, "Tipo"]) if "Tipo" in tabela.columns else ""
                tipo = tipo.upper()
                tabela.at[i, "Horario Processado"] = datetime.now().strftime("%d/%m/%Y %H:%M:%S")

                logger.info(f"Processando item {i + 1}/{total_rows}: {serie}, Tipo: {tipo}")
                update_progress(
                    current_row,
                    total_rows,
                    f"{i + 1}/{total_rows} {selected_status}: "
                    f"{serie or '(sem chave)'} | {tipo or 'identificador'}",
                )

                if not serie:
                    logger.info(f"Item {i + 1} sem série, pulando")
                    tabela.at[i, "Antigo Status"] = "Linha sem Ativo/Mac/Serie preenchido"
                    continue

                try:
                    # --- Preenche chave de busca ---
                    campo_chave = wait.until(EC.presence_of_element_located((By.XPATH, '//*[@id="chave"]')))
                    campo_chave.clear()
                    campo_chave.send_keys(serie)

                    # --- Seleciona o critério de busca conforme o tipo ---
                    if tipo == "ATIVO":
                        wait.until(EC.presence_of_element_located(
                            (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/form/div/div[1]/div/div[2]/select/option[1]'))).click()
                    elif tipo == "MAC":
                        wait.until(EC.presence_of_element_located(
                            (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/form/div/div[1]/div/div[2]/select/option[2]'))).click()
                    elif tipo in ("SERIE", "SÉRIE"):
                        wait.until(EC.presence_of_element_located(
                            (By.XPATH, '//html/body/table[2]/tbody/tr/td/div/form/div/div[1]/div/div[2]/select/option[3]'))).click()
                    elif tipo == "FSAN":
                        wait.until(EC.presence_of_element_located(
                            (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/form/div/div[1]/div/div[2]/select/option[4]'))).click()

                    wait.until(EC.presence_of_element_located(
                        (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/form/div/div[2]/button'))).click()

                    # --- Verifica se nada foi encontrado ---
                    try:
                        nao_encontrado = wait.until(EC.presence_of_element_located(
                            (By.XPATH, "/html/body/table[2]/tbody/tr/td/div/div[1]/div/p"))).text
                        if nao_encontrado == "Total de ativos encontrados: 0":
                            wait.until(EC.presence_of_element_located(
                                (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[2]/a[1]'))).click()
                            tabela.at[i, "Antigo Status"] = (
                                f"Nenhum equipamento localizado utilizando o critério de busca: {tipo}.")
                            salvar_tabela_principal(tabela, excel_path, main_sheet_name, logger)
                            logger.info(f"Item {i + 1} não encontrado")
                            current_row += 1
                            update_progress(current_row, total_rows)
                            continue
                    except Exception:
                        pass

                    try:
                        wait.until(EC.presence_of_element_located(
                            (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[1]/div/div/table/tbody/tr/td[3]')))
                        status_atual = chromedriver.find_element(
                            By.XPATH, "/html/body/table[2]/tbody/tr/td/div/div[1]/div/div/table/tbody/tr/td[3]").text
                        status_atual = status_atual.split("\n")[0]
                        logger.info(f"Status atual do item {i + 1}: {status_atual}")

                        # --- CASO 1: Alocado (e não é modo Procurar) ---
                        if "Alocado" in status_atual and selected_status not in ("Procurar", "Histórico (Última Log)", "Histórico (Completo)"):
                            wait.until(EC.presence_of_element_located(
                                (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[1]/div/div/table/tbody/tr/td[1]/b')))
                            numero_ativo = chromedriver.find_element(
                                By.XPATH, "/html/body/table[2]/tbody/tr/td/div/div[1]/div/div/table/tbody/tr/td[1]/b").text

                            tabela.at[i, "Ativo"] = numero_ativo
                            tabela.at[i, "Antigo Status"] = status_atual
                            tabela.at[i, "Novo Status"] = status_atual
                            salvar_tabela_principal(tabela, excel_path, main_sheet_name, logger)
                            logger.info(f"Item {i + 1} está alocado, pulando")

                            wait.until(EC.element_to_be_clickable(
                                (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[2]/a[1]'))).click()
                            current_row += 1
                            update_progress(current_row, total_rows)
                            continue

                        # --- CASO 2: Modo Procurar (captura dados, não altera) ---
                        try:
                            if selected_status == "Procurar":
                                wait.until(EC.element_to_be_clickable(
                                    (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[1]/div/div/table/tbody/tr/td[4]/a[1]/img'))).click()

                                ativo = wait.until(EC.element_to_be_clickable(
                                    (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/form/div/div[1]/div[1]/div[2]/input'))).get_attribute("value")
                                tabela.at[i, "Ativo"] = ativo

                                mac = wait.until(EC.element_to_be_clickable(
                                    (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/form/div/div[1]/div[1]/div[3]/input[1]'))).get_attribute("value")
                                tabela.at[i, "Mac"] = mac

                                nserie = wait.until(EC.element_to_be_clickable(
                                    (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/form/div/div[1]/div[2]/div[1]/input[1]'))).get_attribute("value")
                                tabela.at[i, "N.Série"] = nserie

                                fsan = wait.until(EC.element_to_be_clickable(
                                    (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/form/div/div[1]/div[2]/div[2]/input[1]'))).get_attribute("value")
                                tabela.at[i, "FSAN"] = fsan

                                modelo_element = wait.until(EC.presence_of_element_located((By.XPATH, '//*[@id="tipo"]')))
                                modelo = Select(modelo_element)
                                wait.until(lambda d: len(modelo.options) > 0)
                                modelo_texto = modelo.first_selected_option.text
                                tabela.at[i, "Modelo"] = modelo_texto.replace("*", "").strip()

                                tabela.at[i, "Antigo Status"] = status_atual
                                tabela.at[i, "Novo Status"] = status_atual

                                wait.until(EC.element_to_be_clickable(
                                    (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/a[1]'))).click()
                                wait.until(EC.element_to_be_clickable(
                                    (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[2]/a[1]/img'))).click()

                                salvar_tabela_principal(tabela, excel_path, main_sheet_name, logger)
                                current_row += 1
                                update_progress(current_row, total_rows)
                                continue
                        except Exception:
                            wait.until(EC.element_to_be_clickable(
                                (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/a[1]'))).click()
                            wait.until(EC.element_to_be_clickable(
                                (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[2]/a[1]'))).click()
                            continue

                        # --- CASO Histórico: captura dados do ativo + log(s) ---
                        if selected_status in ("Histórico (Última Log)", "Histórico (Completo)"):
                            # 1. Captura os dados do ativo na tela de resultado
                            dados = capturar_dados_ativo(chromedriver, wait, logger)

                            # 2. Captura a(s) log(s) conforme o modo escolhido
                            if selected_status == "Histórico (Completo)":
                                historico = capturar_historico_completo(chromedriver, wait, logger)
                                gravar_detalhes_completo(excel_path, serie, dados, historico, logger)
                            else:
                                log = capturar_ultima_log(chromedriver, wait, logger)
                                gravar_detalhes(excel_path, serie, dados, log, logger)

                            # 3. Volta para a tela de pesquisa para o próximo item
                            try:
                                chromedriver.get(ATIVOS_URL)
                                wait.until(EC.presence_of_element_located(
                                    (By.XPATH, "/html/body/table[2]/tbody/tr[6]/td/table/tbody/tr/td/font/input[2]"))).click()
                                wait.until(EC.presence_of_element_located(
                                    (By.XPATH, "/html/body/table[2]/tbody/tr[8]/td/input"))).click()
                            except Exception:
                                _voltar_para_pesquisa(wait)

                            current_row += 1
                            update_progress(current_row, total_rows)
                            continue

                        # --- CASO 3: Status já é o desejado (apenas observação) ---
                        if ((selected_status == "Disponível" and "Livre" in status_atual) or
                                (selected_status == "Defeito/Inutilizado" and "Defeito" in status_atual)):

                            wait.until(EC.presence_of_element_located(
                                (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[1]/div/div/table/tbody/tr/td[1]')))
                            numero_ativo = chromedriver.find_element(
                                By.XPATH, "/html/body/table[2]/tbody/tr/td/div/div[1]/div/div/table/tbody/tr/td[1]").text

                            tabela.at[i, "Ativo"] = numero_ativo
                            tabela.at[i, "Antigo Status"] = status_atual
                            obs = tabela.at[i, "Observação"] if "Observação" in tabela.columns else ""
                            obs = np.nan if str(obs).lower() == "nan" else obs

                            if pd.notna(obs) and obs.strip() != "":
                                wait.until(EC.element_to_be_clickable(
                                    (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[1]/div/div/table/tbody/tr/td[4]/a[1]/img'))).click()
                                campo_obs = wait.until(EC.presence_of_element_located(
                                    (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/form/div/div[1]/div[3]/div[1]/input[1]')))
                                campo_obs.clear()
                                campo_obs.send_keys(obs)
                                wait.until(EC.presence_of_element_located(
                                    (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/form/div/div[2]/table/tbody/tr/td/button'))).click()
                                time.sleep(2)
                                wait.until(EC.element_to_be_clickable(
                                    (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[2]/a[1]'))).click()
                            else:
                                wait.until(EC.element_to_be_clickable(
                                    (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[2]/a[1]'))).click()

                            tabela.at[i, "Novo Status"] = status_atual
                            salvar_tabela_principal(tabela, excel_path, main_sheet_name, logger)
                            current_row += 1
                            update_progress(current_row, total_rows)
                            continue

                        # --- CASO 4: Precisa alterar o status ---
                        else:
                            wait.until(EC.presence_of_element_located(
                                (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[1]/div/div/table/tbody/tr/td[1]/b')))
                            numero_ativo = chromedriver.find_element(
                                By.XPATH, "/html/body/table[2]/tbody/tr/td/div/div[1]/div/div/table/tbody/tr/td[1]/b").text

                            tabela.at[i, "Ativo"] = numero_ativo
                            tabela.at[i, "Antigo Status"] = status_atual
                            obs = tabela.at[i, "Observação"] if "Observação" in tabela.columns else ""
                            obs = np.nan if str(obs).lower() == "nan" else obs

                            wait.until(EC.element_to_be_clickable(
                                (By.XPATH, '//html/body/table[2]/tbody/tr/td/div/div[1]/div/div/table/tbody/tr/td[4]/a[1]/img'))).click()

                            status_value = "L"
                            if selected_status == "Defeito/Inutilizado":
                                status_value = "D"
                            if selected_status == "Baixado/Perdido":
                                status_value = "B"

                            wait.until(EC.presence_of_element_located(
                                (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/form/div/div[1]/div[2]/div[3]/select'))).send_keys(status_value)

                            if not (pd.isnull(obs) or str(obs).strip().lower() in ["nan", "null", "none", ""]):
                                campo_obs = wait.until(EC.presence_of_element_located(
                                    (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/form/div/div[1]/div[3]/div[1]/input[1]')))
                                campo_obs.clear()
                                campo_obs.send_keys(obs)

                            wait.until(EC.presence_of_element_located(
                                (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/form/div/div[2]/table/tbody/tr/td/button'))).click()
                            time.sleep(2)

                            wait.until(EC.presence_of_element_located(
                                (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[1]/div/div/table/tbody/tr/td[3]')))
                            status_new = chromedriver.find_element(
                                By.XPATH, "/html/body/table[2]/tbody/tr/td/div/div[1]/div/div/table/tbody/tr/td[3]").text
                            tabela.at[i, "Novo Status"] = status_new

                            wait.until(EC.presence_of_element_located(
                                (By.XPATH, '/html/body/table[2]/tbody/tr/td/div/div[2]/a[1]'))).click()

                        salvar_tabela_principal(tabela, excel_path, main_sheet_name, logger)
                        current_row += 1
                        update_progress(current_row, total_rows)

                    except Exception:
                        wait.until(EC.element_to_be_clickable(
                            (By.XPATH, '/html/body/table[2]/tbody/tr[8]/td/a[1]/img')))
                        chromedriver.find_element(
                            By.XPATH, "/html/body/table[2]/tbody/tr[8]/td/a[1]/img").click()
                        current_row += 1
                        update_progress(current_row, total_rows)
                        continue

                except Exception:
                    try:
                        wait.until(EC.element_to_be_clickable(
                            (By.XPATH, '/html/body/table[2]/tbody/tr[8]/td/a[1]/img')))
                        chromedriver.find_element(
                            By.XPATH, "/html/body/table[2]/tbody/tr[8]/td/a[1]/img").click()
                    except Exception:
                        pass
                    current_row += 1
                    update_progress(current_row, total_rows)
                    continue

            show_completion(
                "concluída" if current_row else "sem_itens",
                "Execução concluída" if current_row else "Nenhum item processado",
                f"{selected_status} · {current_row}/{total_rows} itens processados"
                if current_row else f"{selected_status} · Confira os dados da planilha.",
                current_row, total_rows, excel_path,
            )

        except Exception as e:
            micro_status.value = f"Erro: {str(e)[:100]}"
            micro_status.tooltip = str(e)
            publish_session_state(status="erro", active_item=micro_status.value)
            page.update()
            worker_alert(f"Erro ao executar o script: {e}")
        finally:
            try:
                close_task_browser(chromedriver)
            except Exception as exc:
                logger.warning(f"Não foi possível fechar o navegador desta tarefa: {exc}")
            restaurar_botao()

    def show_completion(status, title, detail, completed, total, excel_path):
        accent, icon = {
            "concluída": ("#7CE4A9", ft.Icons.CHECK_CIRCLE_OUTLINE),
            "com_erros": ("#F6CA71", ft.Icons.WARNING_AMBER_ROUNDED),
            "sem_itens": ("#F6CA71", ft.Icons.INFO_OUTLINE),
            "erro": ("#FF9EA8", ft.Icons.ERROR_OUTLINE),
        }[status]
        ratio = max(0, min(1, completed / total)) if total else 0
        progress_counter.value = f"{completed}/{total} · {ratio:.0%}"
        progress_bar.value = ratio
        progress_bar.color = accent
        micro_activity_line.visible = False
        micro_empty_state.visible = False

        result_path = os.path.abspath(excel_path)

        def notify_open_error(message):
            completion_detail.value = message
            completion_detail.tooltip = message

        completion_icon.name = icon
        completion_icon.color = accent
        completion_title.value = title
        completion_title.color = accent
        completion_detail.value = detail
        completion_detail.tooltip = detail
        completion_action.on_click = lambda _: open_result_file(result_path, notify_open_error)
        completion_notice.border = ft.border.all(1, f"#50{accent[1:]}")
        completion_notice.bgcolor = f"#19{accent[1:]}"
        completion_notice.visible = True
        progress_counter_container.border = ft.border.all(1, f"#70{accent[1:]}")
        publish_session_state(
            status=status, active_item=f"{title} · {detail}", completed=completed, total=total,
            result_path=result_path,
        )

    # ========================================================
    # COMPONENTES VISUAIS (layout original)
    # ========================================================

    botao_pasta = ft.IconButton(
        icon=ft.Icons.FOLDER,
        icon_color="#B0BED3",
        tooltip="Abrir pasta do StatusManager" if hub_mode else "Abrir pasta de dados",
        on_click=open_project_folder,
    )

    botao_paralelo = ft.IconButton(
        icon=ft.Icons.UPLOAD_FILE if hub_mode else ft.Icons.OPEN_IN_NEW,
        icon_color="#FFD05E",
        tooltip="Escolher planilha da tarefa" if hub_mode else "Abrir sessão paralela",
        on_click=open_parallel_session,
        disabled=bool(boost_batch),
    )
    hub_picker = ft.FilePicker(on_result=select_hub_source) if hub_mode else None
    hub_source_name = ft.Text(
        "Planilha: Dados.xlsx", color="#A4B2C8", size=10, max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS, width=320,
    )

    whatsapp_button = ft.Container(
        content=ft.IconButton(
            icon=ft.Icons.CONTACT_SUPPORT,
            tooltip="Ajuda e contato",
            icon_color="#B0BED3",
            icon_size=18,
            on_click=open_whatsapp,
        ),
        width=40,
        height=40,
    )

    status_pasta_row = ft.Row(
        controls=[status_dropdown, botao_pasta, botao_paralelo],
        alignment=ft.MainAxisAlignment.START,
        spacing=4,
        width=320,
    )
    status_pasta_container = ft.Container(
        content=status_pasta_row,
        width=320,
    )

    # ---- Botão de login com animação ----
    def login_function(e):
        nonlocal automation_running, run_id
        if hub_mode:
            enqueue_hub_task()
            return
        if automation_running:
            return
        if boost_lock.locked() or boost_is_open():
            show_boost_message("Inicie a execução nas janelas dos lotes do Boost.")
            return
        automation_running = True
        run_id = uuid.uuid4().hex
        completion_notice.visible = False
        progress_counter_container.border = ft.border.all(1, glass_border)
        progress_bar.value = 0
        progress_counter.value = "0/0 · 0%"
        micro_status.value = "Iniciando tarefa..."
        micro_status.tooltip = None
        micro_empty_state.visible = False
        micro_activity_line.visible = True
        status_dropdown.disabled = True
        publish_session_state(
            mode=status_dropdown.value or "Função não selecionada",
            status="executando",
            completed=0,
            total=0,
            active_item="Iniciando tarefa...",
            result_path=None,
            run_id=run_id,
        )
        # Estado "processando": muda texto e destaca
        login_button.content.controls[0].name = ft.Icons.HOURGLASS_TOP
        login_button.content.controls[1].value = "Processando..."
        login_button.bgcolor = "#FFD05A"
        login_button.content.controls[0].color = "#171408"
        login_button.content.controls[1].color = "#171408"
        login_button.border = ft.border.all(1, "#FFE096")
        login_button.scale = 0.96
        progress_bar.color = progress_accent
        login_button.shadow = ft.BoxShadow(
            blur_radius=22, spread_radius=1, color="#66FFD05E", offset=(0, 3)
        )
        progress_shimmer.opacity = 0.8
        progress_shimmer.offset = ft.Offset(3.4, 0)
        page.update()

        if hub_job_id:
            process_login()
        else:
            threading.Thread(target=process_login, daemon=True).start()

    def restaurar_botao():
        nonlocal automation_running, run_id, pause_active
        automation_running = False
        run_id = None
        pause_active = False
        status_dropdown.disabled = bool(boost_batch or hub_job_id)
        with SESSION_STATE_LOCK:
            current_status = SESSION_STATE.get("status")
        if current_status in ("executando", "pausada"):
            publish_session_state(status="interrompida", active_item="Execução encerrada", run_id=None)
        else:
            publish_session_state(run_id=None)
        login_button.content.controls[0].name = ft.Icons.PLAY_ARROW
        login_button.content.controls[1].value = "Iniciar execução"
        login_button.bgcolor = "#FFD05E"
        login_button.content.controls[0].color = "#171408"
        login_button.content.controls[1].color = "#171408"
        login_button.border = ft.border.all(1, "#FFD05E")
        login_button.animate_scale = ft.Animation(160, ft.AnimationCurve.EASE_OUT)
        login_button.scale = 1.0
        login_button.shadow = ft.BoxShadow(
            blur_radius=12, spread_radius=0, color="#36FFD05E", offset=(0, 2)
        )
        progress_shimmer.opacity = 0
        progress_shimmer.offset = ft.Offset(-2, 0)
        page.update()

    def _button_animation_end(_):
        if automation_running and not pause_active:
            login_button.animate_scale = ft.Animation(800, ft.AnimationCurve.EASE_IN_OUT)
            login_button.scale = 1.025 if login_button.scale < 1.01 else 1.0
            login_button.shadow = ft.BoxShadow(
                blur_radius=20 if login_button.scale > 1 else 12,
                spread_radius=1 if login_button.scale > 1 else 0,
                color="#70FFD05E" if login_button.scale > 1 else "#36FFD05E",
                offset=(0, 3),
            )
            page.update()

    login_button = ft.Container(
        content=ft.Row([
            ft.Icon(ft.Icons.PLAY_ARROW, color="#171408", size=20),
        ft.Text("Nova tarefa" if hub_mode else "Iniciar execução",
                size=14, color="#171408", weight=ft.FontWeight.BOLD),
        ], alignment=ft.MainAxisAlignment.CENTER, spacing=10),
        width=320 if boost_batch else 216,
        height=52,
        bgcolor="#FFD05E",
        border=ft.border.all(1, "#FFD05E"),
        border_radius=10,
        alignment=ft.Alignment(0, 0),
        shadow=ft.BoxShadow(blur_radius=12, spread_radius=0, color="#36FFD05E", offset=(0, 2)),
        scale=1.0,
        animate=ft.Animation(300, ft.AnimationCurve.EASE_IN_OUT),
        animate_scale=ft.Animation(160, ft.AnimationCurve.EASE_OUT),
        on_animation_end=_button_animation_end,
        on_hover=lambda e: _login_button_hover(e),
        on_click=login_function,
    )

    def _login_button_hover(e):
        hovered = e.data == "true"
        if not automation_running:
            login_button.bgcolor = "#FFD05A" if hovered else "#FFD05E"
            login_button.scale = 1.015 if hovered else 1.0
            page.update()

    # ---- Progresso ----
    progress_bar_container = ft.Container(
        content=progress_shimmer_stack,
        width=progress_bar_width,
        margin=ft.margin.symmetric(vertical=3),
    )
    completion_icon = ft.Icon(ft.Icons.CHECK_CIRCLE_OUTLINE, size=24)
    completion_title = ft.Text(size=15, weight=ft.FontWeight.BOLD)
    completion_detail = ft.Text(
        color="#CFDBEA", size=11, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS,
    )
    completion_action = ft.TextButton(
        "Abrir planilha", icon=ft.Icons.OPEN_IN_NEW, icon_color="#FFD05E",
        style=ft.ButtonStyle(color="#FFD05E", bgcolor="#263348"),
    )
    completion_notice = ft.Container(
        content=ft.Row(
            [
                completion_icon,
                ft.Column([completion_title, completion_detail], spacing=3, expand=True),
                completion_action,
            ],
            spacing=12,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        width=progress_bar_width,
        padding=ft.padding.symmetric(horizontal=12, vertical=8),
        border_radius=12,
        visible=False,
    )
    progress_column = ft.Column(
        controls=[
            ft.Row(
                controls=[
                    ft.Row(
                        controls=[
                            ft.Icon(ft.Icons.DASHBOARD_ROUNDED, color="#FFD05E", size=17),
                            info_text,
                        ],
                        spacing=8,
                    ),
                ],
                spacing=8,
            ),
            progress_counter,
            progress_bar_container,
            micro_activity_line,
            micro_empty_state,
            completion_notice,
        ],
        spacing=10,
        horizontal_alignment=ft.CrossAxisAlignment.START,
    )
    progress_counter_container = ft.Container(
        content=progress_column,
        height=218,
        padding=20,
        bgcolor=glass_fill,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        border=ft.border.all(1, glass_border),
        border_radius=18,
        shadow=ft.BoxShadow(blur_radius=30, spread_radius=0, color="#60000000", offset=(0, 10)),
        animate_offset=ft.Animation(520, ft.AnimationCurve.EASE_OUT_CUBIC),
        animate_opacity=ft.Animation(520, ft.AnimationCurve.EASE_OUT),
        opacity=0.64,
        offset=ft.Offset(0, 0.035),
    )

    task_panel = ft.Container(
        content=ft.Column(
            controls=[
                ft.Row(
                    controls=[
                        ft.Column(
                            controls=[
                                ft.Row(
                                    controls=[
                                        ft.Icon(ft.Icons.WINDOW_ROUNDED, color="#FFD05E", size=18),
                                        ft.Text("Janelas e tarefas", color="#EFF5FF", size=16,
                                                weight=ft.FontWeight.BOLD),
                                    ],
                                    spacing=8,
                                ),
                                ft.Text("Acompanhe o trabalho em todas as sessões.",
                                        color="#A4B2C8", size=11),
                            ],
                            spacing=3,
                            expand=True,
                        ),
                        ft.Container(
                            content=task_count_text,
                            padding=ft.padding.symmetric(horizontal=10, vertical=6),
                            bgcolor="#18263B",
                            border=ft.border.all(1, "#14FFFFFF"),
                            border_radius=20,
                        ),
                    ],
                    spacing=12,
                ),
                empty_tasks_state,
                task_cards,
            ],
            expand=True,
            spacing=14,
        ),
        expand=True,
        padding=20,
        bgcolor=glass_fill,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        border=ft.border.all(1, glass_border),
        border_radius=18,
        shadow=ft.BoxShadow(blur_radius=30, spread_radius=0, color="#60000000", offset=(0, 10)),
        animate_offset=ft.Animation(560, ft.AnimationCurve.EASE_OUT_CUBIC),
        animate_opacity=ft.Animation(560, ft.AnimationCurve.EASE_OUT),
        opacity=0.64,
        offset=ft.Offset(0, 0.035),
    )

    boost_button = ft.OutlinedButton(
        "Boost", icon=ft.Icons.BOLT_ROUNDED, icon_color="#75E7ED",
        tooltip="Dividir uma consulta ou um cadastro em dois lotes",
        width=96, height=52, on_click=open_boost,
        style=ft.ButtonStyle(
            color="#75E7ED", bgcolor="#143146", side=ft.BorderSide(1, "#385971"),
            shape=ft.RoundedRectangleBorder(radius=10),
        ),
    )
    login_button_container = ft.Container(
        content=login_button if boost_batch else ft.Row([login_button, boost_button], spacing=8),
        width=320,
        opacity=0,
        animate_opacity=ft.Animation(480, ft.AnimationCurve.EASE_OUT),
        animate_offset=ft.Animation(480, ft.AnimationCurve.EASE_OUT),
        offset=ft.Offset(0, 0.035),
    )

    # ---- Layout principal ----
    logo_container = ft.Container(
        content=ft.Image(
            src=os.path.join(ASSETS_DIR, "Images", "logo.png"),
            width=210, height=64, fit=ft.ImageFit.CONTAIN,
        ),
        opacity=0,
        animate_opacity=ft.Animation(500, ft.AnimationCurve.EASE_OUT),
        animate_offset=ft.Animation(480, ft.AnimationCurve.EASE_OUT),
        offset=ft.Offset(0, 0.035),
    )
    login_box = ft.Container(
        width=320,
        height=60,
        alignment=ft.Alignment(0, 0),
        content=login_field,
        bgcolor=field_surface,
        border=ft.border.all(1, field_border),
        border_radius=11,
        animate=ft.Animation(220, ft.AnimationCurve.EASE_OUT),
        opacity=0, animate_opacity=ft.Animation(500, ft.AnimationCurve.EASE_OUT),
        animate_offset=ft.Animation(420, ft.AnimationCurve.EASE_OUT),
        offset=ft.Offset(0, 0.035),
    )
    password_box = ft.Container(
        width=320,
        height=60,
        alignment=ft.Alignment(0, 0),
        content=password_field,
        bgcolor=field_surface,
        border=ft.border.all(1, field_border),
        border_radius=11,
        animate=ft.Animation(220, ft.AnimationCurve.EASE_OUT),
        opacity=0, animate_opacity=ft.Animation(500, ft.AnimationCurve.EASE_OUT),
        animate_offset=ft.Animation(440, ft.AnimationCurve.EASE_OUT),
        offset=ft.Offset(0, 0.035),
    )

    def set_input_focus(box, focused):
        box.border = ft.border.all(1, field_focus_border if focused else field_border)
        page.update()

    login_field.on_focus = lambda _: set_input_focus(login_box, True)
    login_field.on_blur = lambda _: set_input_focus(login_box, False)
    password_field.on_focus = lambda _: set_input_focus(password_box, True)
    password_field.on_blur = lambda _: set_input_focus(password_box, False)
    remember_box = ft.Container(
        content=remember_checkbox,
        opacity=0, animate_opacity=ft.Animation(500, ft.AnimationCurve.EASE_OUT),
    )
    env_path_box = ft.Container(
        width=320,
        content=ft.Row(
            controls=[
                env_path_text,
                ft.IconButton(
                    icon=ft.Icons.CONTENT_COPY,
                    icon_color=ft.Colors.WHITE70,
                    icon_size=14,
                    tooltip="Copiar caminho do .env",
                    on_click=copy_env_path,
                ),
            ],
            spacing=4,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        opacity=0,
        animate_opacity=ft.Animation(500, ft.AnimationCurve.EASE_OUT),
        animate_offset=ft.Animation(480, ft.AnimationCurve.EASE_OUT),
        offset=ft.Offset(0, 0.035),
    )

    def bind_hover_scale(control, hover_scale=1.07, base_color=None, hover_color=None):
        control.animate_scale = ft.Animation(180, ft.AnimationCurve.EASE_OUT)

        def _hover(e):
            hovered = e.data == "true"
            control.scale = hover_scale if hovered else 1.0
            if base_color is not None and hasattr(control, "icon_color"):
                control.icon_color = hover_color if hovered else base_color
            page.update()

        control.on_hover = _hover

    bind_hover_scale(botao_pasta, base_color="#B0BED3", hover_color="#E8EDF4")
    bind_hover_scale(botao_paralelo, hover_scale=1.10, base_color="#FFD05E", hover_color="#FFD35F")
    bind_hover_scale(whatsapp_button.content, base_color="#B0BED3", hover_color="#E8EDF4")
    bind_hover_scale(env_path_box.content.controls[1], hover_scale=1.12)
    bind_hover_scale(remember_box, hover_scale=1.008)
    bind_hover_scale(status_pasta_container, hover_scale=1.005)

    close_button = ft.IconButton(
        icon=ft.Icons.CLOSE,
        icon_color="#B0BED3",
        tooltip="Fechar",
        on_click=close_hub,
    )
    bind_hover_scale(close_button, base_color="#B0BED3", hover_color="#FF7B85")
    title_bar = ft.Row(
        controls=[
            ft.WindowDragArea(
                expand=True,
                height=48,
                content=ft.Row(
                    controls=[
                        ft.Container(
                            content=ft.Icon(ft.Icons.MONITOR_HEART_OUTLINED, color="#171408", size=17),
                            width=30, height=30, bgcolor="#FFD05E", border_radius=8,
                            alignment=ft.Alignment(0, 0),
                        ),
                        ft.Text(
                            spans=[
                                ft.TextSpan("Status", ft.TextStyle(color="#EFF5FF")),
                                ft.TextSpan("Manager", ft.TextStyle(color="#FFD05E")),
                            ],
                            size=15, weight=ft.FontWeight.BOLD,
                        ),
                        ft.Container(expand=True),
                        ft.Container(
                            content=ft.Text(
                                f"v{APP_VERSION}" + (
                                    f"  ·  BOOST {boost_batch}" if boost_batch else
                                    "  ·  SESSÃO PARALELA" if session_mode else ""
                                ),
                                color="#A4B2C8", size=10,
                            ),
                            padding=ft.padding.symmetric(horizontal=10, vertical=5),
                            bgcolor="#18263B",
                            border_radius=20,
                        ),
                    ],
                    spacing=9,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ),
            close_button,
        ],
        height=52,
        spacing=4,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )

    sidebar = ft.Container(
        content=ft.Column(
            controls=[
                logo_container,
                ft.Column(
                    controls=[
                        ft.Text("Acesso", color="#EFF5FF", size=20,
                                weight=ft.FontWeight.BOLD),
                        ft.Text("Entre e escolha a operação para esta janela.",
                                color="#A4B2C8", size=11),
                    ],
                    spacing=5,
                ),
                ft.Container(height=2),
                login_box,
                password_box,
                remember_box,
                env_path_box,
                ft.Container(height=4),
                ft.Text("OPERAÇÃO", color="#A4B2C8", size=10,
                        weight=ft.FontWeight.BOLD),
                status_pasta_container,
                *([hub_source_name] if hub_mode else []),
                ft.Container(height=3),
                login_button_container,
                ft.Container(expand=True),
                ft.Row(
                    controls=[
                        ft.Icon(ft.Icons.SHIELD_OUTLINED, color="#A4B2C8", size=15),
                        ft.Text("As credenciais são usadas localmente.",
                                color="#A4B2C8", size=10, expand=True),
                        whatsapp_button,
                    ],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ],
            spacing=13,
            expand=True,
            horizontal_alignment=ft.CrossAxisAlignment.START,
        ),
        width=370,
        padding=ft.padding.only(left=26, right=24, top=14, bottom=18),
        bgcolor="#101A2B",
        border=ft.border.only(right=ft.BorderSide(1, "#26344A")),
    )

    workspace = ft.Container(
        content=ft.Column(
            controls=[
                ft.Row(
                    controls=[
                        ft.Column(
                            controls=[
                                ft.Text("Hub de tarefas" if hub_mode else "Painel de atividade",
                                        color="#EFF5FF", size=30,
                                        weight=ft.FontWeight.BOLD),
                                ft.Text("Uma sessão do portal para acompanhar todas as tarefas." if hub_mode else
                                        "Acompanhe o progresso macro e o ativo em processamento.",
                                        color="#A4B2C8", size=11),
                            ],
                            spacing=4,
                            expand=True,
                        ),
                        ft.Container(
                            content=ft.Row(
                                controls=[
                                    ft.Container(width=7, height=7, bgcolor="#75E7ED",
                                                 border_radius=4),
                                    ft.Text("HUB" if hub_mode else "ESTA JANELA", color="#94E6F2", size=10,
                                            weight=ft.FontWeight.BOLD),
                                ],
                                spacing=7,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            ),
                            padding=ft.padding.symmetric(horizontal=10, vertical=7),
                            bgcolor="#102D40",
                            border=ft.border.all(1, "#385971"),
                            border_radius=20,
                        ),
                    ],
                    spacing=12,
                ),
                progress_counter_container,
                task_panel,
                ft.Row(
                    controls=[
                        ft.Text("© 2026 Desktop · Desenvolvido por Ygor Guedes",
                                color="#A4B2C8", size=10),
                        ft.Container(expand=True),
                        ft.TextButton(
                            "Voltar à versão anterior", icon=ft.Icons.RESTORE,
                            tooltip="Abrir a recuperação do StatusManager", on_click=request_rollback,
                        ) if hub_mode else ft.Text("Gerenciador de tarefas", color="#A4B2C8", size=10),
                    ],
                ),
            ],
            spacing=16,
            expand=True,
        ),
        expand=True,
        padding=ft.padding.only(left=26, right=26, top=12, bottom=15),
        gradient=ft.RadialGradient(
            center=ft.Alignment(0.92, -0.86),
            radius=1.22,
            colors=["#1B4160", "#222A49", "#0B1322"],
            stops=[0, 0.55, 1],
        ),
    )

    main_layout = ft.Container(
        content=ft.Column(
            controls=[
                ft.Container(
                    content=title_bar, bgcolor="#0C1320",
                    padding=ft.padding.symmetric(horizontal=14),
                    border=ft.border.only(bottom=ft.BorderSide(1, "#26344A")),
                ),
                ft.Row(
                    controls=[sidebar, workspace],
                    spacing=0,
                    expand=True,
                    vertical_alignment=ft.CrossAxisAlignment.STRETCH,
                ),
            ],
            spacing=0,
            expand=True,
        ),
        expand=True,
        bgcolor="#0B1322",
        border=ft.border.all(1, "#26344A"),
        border_radius=12,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
    )

    if hub_job_id:
        threading.Thread(target=heartbeat_session, daemon=True).start()
        login_function(None)
        with SESSION_STATE_LOCK:
            final_state = dict(SESSION_STATE)
        store_hub_result(final_state)
        return

    if hub_mode:
        info_text.value = "Sessão do portal"
        progress_counter.value = "Login único"
        page.overlay.append(hub_picker)
        page.window.prevent_close = True
        page.window.on_event = lambda e: close_hub(e) if e.type == ft.WindowEventType.CLOSE else None

    # ---- Carrega credenciais e monta a página ----
    if load_saved_credentials(login_field, password_field, remember_checkbox, logger):
        page.update()

    page.add(main_layout)
    if hub_mode and getattr(sys, "frozen", False):
        verificar_atualizacao_em_background(
            page, logger, lambda downloaded: close_hub(version_exe=downloaded)
        )

    threading.Thread(target=heartbeat_session, daemon=True).start()
    threading.Thread(target=refresh_session_panel, daemon=True).start()
    if hub_mode:
        threading.Thread(target=monitor_hub, daemon=True).start()

    # ---- Fade-in de entrada (em sequência) ----
    def _fade_in():
        time.sleep(0.09)
        for box in (
            progress_counter_container,
            task_panel,
            logo_container,
            login_box,
            password_box,
            remember_box,
            env_path_box,
            login_button_container,
        ):
            box.opacity = 1
            if hasattr(box, "offset"):
                box.offset = ft.Offset(0, 0)
            page.update()
            time.sleep(0.075)

    threading.Thread(target=_fade_in, daemon=True).start()


if __name__ == "__main__":
    if "--hub-worker" in sys.argv:
        main(SimpleNamespace(
            window=SimpleNamespace(center=lambda: None), update=lambda: None,
            add=lambda *_: None, open=lambda *_: None,
        ))
    else:
        ft.app(target=main, assets_dir="assets")
