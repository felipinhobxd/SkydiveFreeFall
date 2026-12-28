"""Ollama local: servidor, modelos e pre-aquecimento para a IA local opcional.

O Windows desta maquina tem OLLAMA_MODELS da maquina apontando para um disco
invalido (E: ...), que vence a variavel do usuario. O servidor
iniciado aqui forca o diretorio valido do usuario/portatil no proprio processo,
sem exigir administrador e sem alterar o servico grafico do Ollama.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

log = logging.getLogger("skydive")

BASE_URL = "http://127.0.0.1:11434"
MODELO_PADRAO = os.environ.get("SKYDIVE_OLLAMA_MODEL", "qwen3.5:4b").strip() or "qwen3.5:4b"
TIMEOUT_PING_S = 0.6

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_trava = threading.Lock()
_processo: subprocess.Popen | None = None
_ultima_verificacao = 0.0
_ultimo_resultado = False


def modelo_padrao() -> str:
    return MODELO_PADRAO


def _ler_registro(raiz: int, caminho: str, nome: str) -> str:
    try:
        import winreg

        with winreg.OpenKey(raiz, caminho) as chave:
            valor, _ = winreg.QueryValueEx(chave, nome)
            return str(valor).strip()
    except Exception:
        return ""


def diretorio_modelos() -> Path:
    """Primeiro diretorio de modelos valido, preferindo o do usuario."""
    candidatos: list[str] = []
    for valor in (
        os.environ.get("SKYDIVE_OLLAMA_MODELS", ""),
        _ler_registro(0x80000001, "Environment", "OLLAMA_MODELS") if sys.platform == "win32" else "",
        _ler_registro(
            0x80000002,
            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
            "OLLAMA_MODELS",
        ) if sys.platform == "win32" else "",
        os.environ.get("OLLAMA_MODELS", ""),
        r"D:\OllamaModels",
        str(Path.home() / ".ollama" / "models"),
    ):
        valor = (valor or "").strip()
        if valor and valor not in candidatos:
            candidatos.append(valor)
    for valor in candidatos:
        caminho = Path(valor)
        try:
            if (caminho / "manifests").is_dir():
                return caminho
        except OSError:
            continue
    return Path(candidatos[0]) if candidatos else Path.home() / ".ollama" / "models"


def caminho_exe() -> Path | None:
    opcoes = []
    if os.environ.get("SKYDIVE_OLLAMA_EXE"):
        opcoes.append(Path(os.environ["SKYDIVE_OLLAMA_EXE"]))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        opcoes.append(Path(local) / "Programs" / "Ollama" / "ollama.exe")
    if os.environ.get("ProgramFiles"):
        opcoes.append(Path(os.environ["ProgramFiles"]) / "Ollama" / "ollama.exe")
    achado = shutil.which("ollama")
    if achado:
        opcoes.append(Path(achado))
    for caminho in opcoes:
        try:
            if caminho.is_file():
                return caminho
        except OSError:
            continue
    return None


def _requisicao(caminho: str, *, corpo: dict | None = None, timeout: float = TIMEOUT_PING_S) -> dict | None:
    url = BASE_URL + caminho
    try:
        if corpo is None:
            req = urllib.request.Request(url, headers={"Accept": "application/json"})
        else:
            dados = json.dumps(corpo).encode("utf-8")
            req = urllib.request.Request(url, data=dados, headers={"Content-Type": "application/json"})
        with _opener.open(req, timeout=timeout) as resposta:
            bruto = resposta.read()
        obj = json.loads(bruto.decode("utf-8", "replace")) if bruto else {}
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def listar_modelos(timeout: float = TIMEOUT_PING_S) -> list[str] | None:
    resposta = _requisicao("/api/tags", timeout=timeout)
    if resposta is None:
        return None
    modelos = resposta.get("models")
    if not isinstance(modelos, list):
        return []
    nomes = []
    for item in modelos:
        if isinstance(item, dict):
            nome = item.get("name") or item.get("model")
            if isinstance(nome, str) and nome:
                nomes.append(nome)
    return nomes


def tem_modelo(modelos: list[str], alvo: str) -> bool:
    if alvo in modelos:
        return True
    base = alvo[:-7] if alvo.endswith(":latest") else alvo
    for nome in modelos:
        if nome == base or nome == base + ":latest":
            return True
        if ":" not in base and nome.split(":", 1)[0] == base:
            return True
    return False


def disponivel(modelo: str | None = None, timeout: float = TIMEOUT_PING_S) -> bool:
    modelos = listar_modelos(timeout=timeout)
    if modelos is None:
        return False
    return tem_modelo(modelos, modelo or MODELO_PADRAO)


def _arquivo_log() -> Path | None:
    base = Path(os.environ.get("LOCALAPPDATA", os.environ.get("TEMP", "."))) / "SkydiveFreefall" / "logs"
    try:
        base.mkdir(parents=True, exist_ok=True)
        return base / "ollama.log"
    except OSError:
        return None


def garantir_servidor(timeout_s: float = 8.0) -> bool:
    """Garante o Ollama ouvindo em 127.0.0.1:11434 com um diretorio de modelos valido."""
    global _processo, _ultima_verificacao, _ultimo_resultado
    if listar_modelos(timeout=0.45) is not None:
        return True
    with _trava:
        # Outra chamada pode ter iniciado o servidor enquanto esperavamos a trava.
        if _processo is not None and _processo.poll() is None:
            return disponivel(timeout=0.6) or listar_modelos(timeout=0.6) is not None
        if time.monotonic() - _ultima_verificacao < 3.0 and not _ultimo_resultado:
            # Nao repetir a tentativa de partida a cada snapshot em caso de falha.
            if listar_modelos(timeout=0.45) is not None:
                _ultimo_resultado = True
                return True
            return False
        exe = caminho_exe()
        if exe is None:
            log.warning("IA local indisponivel: executavel do Ollama nao encontrado")
            _ultima_verificacao = time.monotonic()
            _ultimo_resultado = False
            return False
        modelos_dir = diretorio_modelos()
        ambiente = os.environ.copy()
        # Sobrescreve a variavel da maquina (hoje invalida) so neste processo.
        ambiente["OLLAMA_MODELS"] = str(modelos_dir)
        ambiente["OLLAMA_HOST"] = "127.0.0.1:11434"
        log_path = _arquivo_log()
        log.info("iniciando Ollama em segundo plano (modelos em %s)", modelos_dir)
        try:
            saida = open(log_path, "ab", buffering=0) if log_path is not None else subprocess.DEVNULL
            try:
                flags = 0
                if sys.platform == "win32":
                    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                _processo = subprocess.Popen(
                    [str(exe), "serve"],
                    env=ambiente,
                    stdin=subprocess.DEVNULL,
                    stdout=saida,
                    stderr=subprocess.STDOUT,
                    creationflags=flags,
                    close_fds=True,
                )
            finally:
                if log_path is not None and saida is not subprocess.DEVNULL:
                    saida.close()
        except Exception as exc:
            log.warning("nao consegui iniciar o Ollama: %s", exc)
            _ultima_verificacao = time.monotonic()
            _ultimo_resultado = False
            return False
        prazo = time.monotonic() + max(1.0, timeout_s)
        while time.monotonic() < prazo:
            if listar_modelos(timeout=0.45) is not None:
                _ultima_verificacao = time.monotonic()
                _ultimo_resultado = True
                log.info("Ollama pronto em %s", BASE_URL)
                return True
            if _processo.poll() is not None:
                log.warning("Ollama encerrou ao iniciar (codigo %s); veja logs/ollama.log", _processo.returncode)
                _processo = None
                break
            time.sleep(0.25)
        _ultima_verificacao = time.monotonic()
        _ultimo_resultado = False
        log.warning("Ollama nao respondeu em %s s", timeout_s)
        return False


def preaquecer(modelo: str | None = None, keep_alive: str = "10m", timeout_s: float = 240.0) -> bool:
    """Carrega o modelo na memoria para a primeira tarefa nao pagar a carga fria."""
    alvo = modelo or MODELO_PADRAO
    if not garantir_servidor():
        return False
    inicio = time.monotonic()
    resposta = _requisicao(
        "/api/generate",
        corpo={"model": alvo, "prompt": "", "stream": False, "keep_alive": keep_alive},
        timeout=timeout_s,
    )
    if resposta is None:
        log.warning("falha ao pre-aquecer o modelo local %s", alvo)
        return False
    log.info("modelo local %s pronto em %.1f s", alvo, time.monotonic() - inicio)
    return True
