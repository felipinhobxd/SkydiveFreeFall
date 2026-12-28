"""Camadas de confiabilidade em volta dos provedores do Freefall.

- ComRegras anexa as regras extras de controle de tela (instrucoes.py) a
  mensagem de sistema entregue pelo Brain, sem alterar o Freefall instalado.
- ComFallback tenta modelos de reserva quando o primeiro falha por sobrecarga,
  limite temporario, erro de rede ou demora para comecar a responder. So troca
  de modelo antes do primeiro pedaco da resposta, para nunca misturar duas
  respostas na mesma linha de comando.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import replace
from typing import Any, AsyncIterator, Sequence

import httpx

from freefall.providers import get_provider
from freefall.providers.base import ProviderError

from instrucoes import REGRAS_EFICIENTE, REGRAS_WINDOWS

log = logging.getLogger("skydive")

STATUS_TRANSITORIOS = frozenset({408, 425, 429, 500, 502, 503, 504})
_TEXTO_TRANSITORIO = re.compile(
    r"unavailable|overloaded|high demand|try again|temporar|timeout|timed out|"
    r"connection|connect error|no stream events|remoteprotocol|sem resposta|"
    r"resource[_ ]exhausted|deadline[_ ]exceeded|internal error|bad gateway|"
    r"service unavailable|too many requests",
    re.IGNORECASE,
)
_HTTP_STATUS = re.compile(r"\bHTTP (\d{3})\b")


def _transitorio(exc: BaseException) -> bool:
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return True
    if isinstance(exc, ProviderError):
        status = getattr(exc, "status", None)
        if status is None:
            m = _HTTP_STATUS.search(str(exc))
            status = int(m.group(1)) if m else None
        if status in STATUS_TRANSITORIOS:
            return True
        if status is None and _TEXTO_TRANSITORIO.search(str(exc)):
            return True
        return False
    if isinstance(exc, httpx.HTTPError):
        return True
    return isinstance(exc, (ConnectionError, OSError)) and not isinstance(exc, FileNotFoundError)


def _nome(provedor: Any, padrao: str = "modelo") -> str:
    return str(getattr(provedor, "name", "") or padrao)


class ComRegras:
    """Anexa as regras a todas as mensagens de sistema, uma unica vez."""

    def __init__(self, inner: Any, regras: Sequence[str] | None = None) -> None:
        self._inner = inner
        if regras is None:
            regras = [REGRAS_EFICIENTE]
        self._regras = list(regras)
        if getattr(inner, "coordinate_space", "") == "norm1000" and REGRAS_WINDOWS not in self._regras:
            self._regras.append(REGRAS_WINDOWS)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    @property
    def name(self) -> str:
        return _nome(self._inner)

    def stream(self, messages: Sequence[Any], **kwargs: Any) -> AsyncIterator[str]:
        return self._stream(messages, **kwargs)

    async def _stream(self, messages: Sequence[Any], **kwargs: Any) -> AsyncIterator[str]:
        if self._regras:
            alteradas = []
            mudou = False
            for mensagem in messages:
                conteudo = getattr(mensagem, "content", "") or ""
                if getattr(mensagem, "role", None) == "system":
                    faltando = [r for r in self._regras if r not in conteudo]
                    if faltando:
                        mensagem = replace(mensagem, content=conteudo.rstrip() + "\n\n" + "\n\n".join(faltando))
                        mudou = True
                alteradas.append(mensagem)
            if mudou:
                messages = alteradas
        async for pedaco in self._inner.stream(messages, **kwargs):
            yield pedaco


class ComFallback:
    """Cadeia de provedores com troca apenas antes do primeiro pedaco."""

    def __init__(
        self,
        provedores: Sequence[Any],
        *,
        timeout_s: float = 8.0,
        pausa_s: float = 0.15,
        memoria_s: float = 60.0,
    ) -> None:
        if not provedores:
            raise ValueError("ComFallback precisa de pelo menos um provedor")
        self._provedores = list(provedores)
        self._timeout_s = float(timeout_s)
        self._pausa_s = float(pausa_s)
        self._memoria_s = float(memoria_s)
        self._inicio = 0
        self._voltar_em = 0.0
        self._atual = self._provedores[0]

    def __getattr__(self, name: str) -> Any:
        return getattr(self._atual, name)

    @property
    def name(self) -> str:
        return _nome(self._atual)

    def _ordem(self) -> list[int]:
        total = len(self._provedores)
        if self._inicio and time.monotonic() >= self._voltar_em:
            self._inicio = 0
        return [(self._inicio + passo) % total for passo in range(total)]

    def stream(self, messages: Sequence[Any], **kwargs: Any) -> AsyncIterator[str]:
        return self._gerar(messages, kwargs)

    async def _gerar(self, messages: Sequence[Any], kwargs: dict[str, Any]) -> AsyncIterator[str]:
        ordem = self._ordem()
        ultimo_erro: BaseException | None = None
        for posicao, indice in enumerate(ordem):
            provedor = self._provedores[indice]
            self._atual = provedor
            iterador = provedor.stream(messages, **kwargs).__aiter__()
            enviado = False
            try:
                try:
                    if self._timeout_s > 0:
                        primeiro = await asyncio.wait_for(iterador.__anext__(), self._timeout_s)
                    else:
                        primeiro = await iterador.__anext__()
                except StopAsyncIteration:
                    raise ProviderError(f"{_nome(provedor)} terminou sem responder")
                except asyncio.TimeoutError:
                    raise ProviderError(
                        f"HTTP 504 from {_nome(provedor)}: sem resposta em {self._timeout_s:g}s",
                        status=504,
                    ) from None
                enviado = True
                yield primeiro
                while True:
                    try:
                        pedaco = await iterador.__anext__()
                    except StopAsyncIteration:
                        break
                    yield pedaco
                if indice == 0:
                    self._inicio = 0
                else:
                    self._inicio = indice
                    self._voltar_em = time.monotonic() + self._memoria_s
                    log.info("resposta veio do modelo reserva %s", _nome(provedor))
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if enviado or not _transitorio(exc) or posicao == len(ordem) - 1:
                    raise
                ultimo_erro = exc
                proximo = _nome(self._provedores[ordem[posicao + 1]])
                log.warning(
                    "modelo %s falhou antes de responder (%s); tentando %s",
                    _nome(provedor), str(exc)[:180], proximo,
                )
            finally:
                fechar = getattr(iterador, "aclose", None)
                if fechar is not None:
                    try:
                        await fechar()
                    except Exception:
                        pass
            if self._pausa_s > 0:
                await asyncio.sleep(self._pausa_s)
        if ultimo_erro is not None:
            raise ultimo_erro


def cadeia_modelos(primario: str, reservas: Sequence[str]) -> list[str]:
    vistos: set[str] = set()
    cadeia: list[str] = []
    for modelo in [primario, *reservas]:
        modelo = (modelo or "").strip()
        if modelo and modelo not in vistos:
            vistos.add(modelo)
            cadeia.append(modelo)
    return cadeia


def provedor_gemini(cfg: Any, modelos: Sequence[str], *, timeout_s: float = 8.0) -> ComRegras:
    """Provedores Gemini em cadeia, com regras extras e reserva opcional."""
    lista = [get_provider(f"gemini:{modelo}", cfg) for modelo in modelos]
    base: Any = lista[0] if len(lista) == 1 else ComFallback(lista, timeout_s=timeout_s)
    return ComRegras(base)


def provedor_local(cfg: Any, modelo: str) -> ComRegras:
    """Modelo local servido pelo Ollama, com as mesmas regras extras."""
    return ComRegras(get_provider(f"ollama:{modelo}", cfg))
