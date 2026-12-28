"""Controles acionáveis da janela em foco, em pixels físicos da tela.

O helper nativo usa apenas dois pipes locais. Não há histórico de rótulos.
Sem resposta a tempo, o agente segue normalmente com a imagem da tela.
"""
import asyncio
import ctypes
import json
import os
from pathlib import Path
import subprocess

_EXE = Path(__file__).resolve().parent.parent / "SkydiveFreefall.exe"
_foco = ctypes.windll.user32.GetForegroundWindow
_foco.restype = ctypes.c_void_p
_processo = None
_ocupado = asyncio.Lock()
_pendentes = set()


async def _iniciar():
    global _processo
    if _processo is not None and _processo.returncode is None:
        return
    _processo = await asyncio.create_subprocess_exec(
        str(_EXE), "--uia", str(os.getppid()),
        cwd=str(_EXE.parent), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
        limit=128 * 1024,
    )
    if (await _processo.stdout.readline()).strip() != b"pronto":
        raise OSError("UI Automation indisponível")


def _descartar():
    global _processo
    proc, _processo = _processo, None
    if proc is not None and proc.returncode is None:
        try:
            proc.kill()
        except OSError:
            pass


async def preparar():
    """Aquece apenas o processo e o filtro. Não consulta nenhuma janela."""
    async with _ocupado:
        try:
            async with asyncio.timeout(3):
                await _iniciar()
            return True
        except asyncio.CancelledError:
            _descartar()
            raise
        except (OSError, ValueError, RuntimeError):
            _descartar()
            return False


async def _consultar(janela):
    async with _ocupado:
        try:
            async with asyncio.timeout(1.0):
                await _iniciar()
                _processo.stdin.write(f"{janela}\n".encode("ascii"))
                await _processo.stdin.drain()
                linha = await _processo.stdout.readline()
                if not linha:
                    raise OSError("Pipe encerrado")
                return json.loads(linha) if janela == _foco() else []
        except asyncio.CancelledError:
            _descartar()
            raise
        except (OSError, ValueError, RuntimeError):
            # Um provedor de acessibilidade travado não pode bloquear o mouse.
            # Encerrar o processo também invalida qualquer resposta atrasada.
            _descartar()
            return []


async def ler(timeout=0.12):
    """Obtém nome, tipo, hwnd e rect=[esquerda, topo, direita, base].

    A janela deve permanecer em foco até o fim da consulta. A primeira chamada
    de um provedor lento pode terminar em segundo plano. A resposta atrasada
    é descartada, sem reiniciar o helper aquecido ou atrasar o agente.
    """
    janela = _foco()
    if not janela or _ocupado.locked() or _pendentes or timeout <= 0:
        return []
    pedido = asyncio.create_task(_consultar(janela))
    _pendentes.add(pedido)
    pedido.add_done_callback(_pendentes.discard)
    prontos, _ = await asyncio.wait([pedido], timeout=timeout)
    if pedido in prontos and not pedido.cancelled() and janela == _foco():
        return pedido.result()
    return []


async def fechar():
    global _processo
    for tarefa in tuple(_pendentes):
        tarefa.cancel()
    if _pendentes:
        await asyncio.gather(*_pendentes, return_exceptions=True)
    async with _ocupado:
        proc, _processo = _processo, None
        if proc is None:
            return
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), 0.5)
        except TimeoutError:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()

