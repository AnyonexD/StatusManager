"""Windows executable updates and recovery, independent of the Flet UI."""

import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path


RECOVERY_SUFFIX = "-Recuperar"
_TAG = re.compile(r"v?(\d+)\.(\d+)\.(\d+)(?:-rc\.(\d+))?", re.I)
_SHA256 = re.compile(r"[a-f0-9]{64}")


def version_key(value):
    match = _TAG.fullmatch(value)
    if not match:
        raise ValueError(f"Versão inválida: {value}")
    major, minor, patch, rc = match.groups()
    return int(major), int(minor), int(patch), rc is None, int(rc or 0)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def directory(target):
    return target.with_name(f".{target.name}.versoes")


def recovery_exe(target):
    return target.with_name(f"{target.stem}{RECOVERY_SUFFIX}.exe")


def read_state(target):
    try:
        return json.loads((directory(target) / "estado.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def can_rollback(target):
    state = read_state(target)
    previous = state.get("previous")
    return bool(previous and not state.get("restored")
                and _SHA256.fullmatch(previous)
                and (directory(target) / f"{previous}.exe").is_file()
                and recovery_exe(target).is_file())


def is_new_update(target, current, offered):
    return (version_key(offered) > version_key(current)
            and offered.lower().removeprefix("v") not in read_state(target).get("skipped", []))


def write_state(root, state):
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as stream:
        staged = Path(stream.name)
        stream.write(json.dumps(state).encode("utf-8"))
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.replace(staged, root / "estado.json")
    finally:
        staged.unlink(missing_ok=True)


def atomic_copy(source, target, expected):
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as stream:
        staged = Path(stream.name)
    try:
        shutil.copyfile(source, staged)
        if sha256(staged) != expected:
            raise ValueError(f"Falha na verificação de integridade de {source.name}.")
        with staged.open("r+b") as stream:
            os.fsync(stream.fileno())
        for attempt in range(30):
            try:
                os.replace(staged, target)
                break
            except PermissionError:
                if attempt == 29:
                    raise
                time.sleep(1)
    finally:
        staged.unlink(missing_ok=True)


def wait_until_closed(target, timeout=60):
    # Includes every process using this installation, including PyInstaller workers.
    env = dict(os.environ, STATUSMANAGER_UPDATE_TARGET=str(target))
    command = (
        "$ErrorActionPreference='Stop'; "
        "$smName=[IO.Path]::GetFileName($env:STATUSMANAGER_UPDATE_TARGET); "
        "$smDeadline=(Get-Date).AddSeconds(" + str(timeout) + "); "
        "do { "
        "$smRunning=Get-CimInstance Win32_Process | Where-Object { "
        "$_.Name -ieq $smName -and "
        "(!$_.ExecutablePath -or $_.ExecutablePath -ieq $env:STATUSMANAGER_UPDATE_TARGET) }; "
        "if (!$smRunning) { exit 0 }; Start-Sleep -Milliseconds 600 "
        "} while ((Get-Date) -lt $smDeadline); exit 1"
    )
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        env=env, creationflags=flags, capture_output=True, timeout=timeout + 15,
    )
    if result.returncode:
        raise OSError("Feche todas as janelas desta instalação e tente novamente.")


def start_exe(exe, *arguments, **kwargs):
    subprocess.Popen(
        [str(exe), *map(str, arguments)], cwd=kwargs.pop("cwd", exe.parent),
        env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"), **kwargs,
    )


def change_version(source, target, version, *, rollback=False, wait=wait_until_closed):
    root = directory(target)
    root.mkdir(exist_ok=True)
    # The lock is released by Windows even if the updater process crashes.
    import msvcrt
    with (root / "troca.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise OSError("Já existe uma troca de versão em andamento.") from None
        try:
            wait(target)
            state = read_state(target)
            if rollback:
                if not can_rollback(target):
                    raise ValueError("Ainda não existe uma versão anterior guardada.")
                current = sha256(target) if target.is_file() else None
                if current not in (None, state["installed"], state["previous"]):
                    raise ValueError("O executável atual foi alterado fora do atualizador.")
                previous = state["previous"]
                skipped = sorted(set(state.get("skipped", [])) | {state["version"]})
                write_state(root, dict(state, skipped=skipped))
                if current != previous:
                    atomic_copy(root / f"{previous}.exe", target, previous)
                write_state(root, dict(state, skipped=skipped, restored=True))
                return

            current = sha256(target)
            incoming = sha256(source)
            if current == incoming:
                return
            previous = root / f"{current}.exe"
            if not previous.is_file() or sha256(previous) != current:
                atomic_copy(target, previous, current)
            # The running updater may itself be the recovery copy during a rollback,
            # but on install it always runs from a different file.
            atomic_copy(source, recovery_exe(target), incoming)
            next_state = {
                "previous": current,
                "installed": incoming,
                "version": version.lower().removeprefix("v"),
                "skipped": state.get("skipped", []),
            }
            write_state(root, next_state)
            try:
                atomic_copy(source, target, incoming)
            except (OSError, ValueError):
                write_state(root, state)
                raise
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def handle_cli(version):
    source = Path(sys.executable).resolve()
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    manual_recovery = not command and source.stem.endswith(RECOVERY_SUFFIX)
    if command not in ("--apply-update", "--install-pilot", "--rollback") and not manual_recovery:
        return False

    dialog = ctypes.windll.user32.MessageBoxW
    try:
        if manual_recovery:
            target = source.with_name(source.stem.removesuffix(RECOVERY_SUFFIX) + ".exe")
            if dialog(None, "Restaurar a versão anterior desta instalação?", "StatusManager", 0x124) != 6:
                return True
        else:
            target = Path(sys.argv[2]).resolve()
        rollback = manual_recovery or command == "--rollback"
        if target.suffix.lower() != ".exe" or source == target:
            raise ValueError("Escolha o executável da instalação que deseja atualizar.")
        if rollback and source != recovery_exe(target):
            raise ValueError("Abra a recuperação que fica ao lado do StatusManager.")
        if command == "--install-pilot" and "-rc." not in version:
            raise ValueError("Este executável não é um piloto.")
        change_version(source, target, version, rollback=rollback)
        start_exe(target)
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as error:
        dialog(None, str(error), "StatusManager • Troca de versão", 0x10)
    return True
