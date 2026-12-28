"""Reconhecimento local de comandos em português, sobre o PCM do Freefall."""

import asyncio
from array import array
import re
from contextlib import suppress
import io
import logging
import os
from pathlib import Path
import subprocess
import sys
import wave


_PASTA = Path(__file__).resolve().parent / "whisper"
_CLI = _PASTA / "whisper-cli.exe"
_VULKAN = _PASTA / "vulkan"
_MOTOR = _PASTA.parent / "motor.py"
_LOG = logging.getLogger("skydive")
# Vocabulário de interface, nunca uma regra de substituição do que foi dito.
VOCABULARIO = ("Comandos de voz do Windows em português do Brasil. Pare, cancele, cancela, "
               "volta, avance, role, arraste, clique, selecione, abra, feche. "
               "Botão, aba, ícone, pasta, arquivo, janela.")
MODELOS = {"whisper": ("ggml-base-q8_0.bin", 81_768_585, 512, 4),
           "small": ("ggml-small-q8_0.bin", 264_464_607, 320, 5)}


def ajustar_volume(pcm):
    """Eleva somente a fala baixa já detectada, sem saturar nem puxar silêncio."""
    ondas = array("h", pcm)
    pico = max(abs(min(ondas)), abs(max(ondas)))
    if not 90 <= pico < 9000:
        return pcm
    ganho = min(10, 12000 / pico)
    return array("h", (round(x * ganho) for x in ondas)).tobytes()


def limpar(texto):
    # O decodificador pode devolver a mesma frase completa em laço.
    texto = " ".join(texto.split())
    repetida = re.fullmatch(r"(.{12,}?[.!?])(?: \1)+", texto)
    return repetida[1] if repetida else texto


def disponivel(modo: str = "whisper") -> bool:
    """Confere a instalação sem carregar o modelo nem ligar o microfone."""
    if modo not in MODELOS:
        return False
    try:
        return (
            (_PASTA / MODELOS[modo][0]).stat().st_size == MODELOS[modo][1]
            and _CLI.is_file()
            and all((_PASTA / arquivo).is_file() for arquivo in (
                "whisper.dll", "ggml.dll", "ggml-base.dll", "ggml-cpu-x64.dll"
            ))
        )
    except OSError:
        return False


def criar(modo: str = "whisper"):
    if not disponivel(modo):
        raise RuntimeError("Transcrição local indisponível. Verifique a pasta bridge/whisper.")
    return WhisperLocal(modo)


class Acelerador:
    """Um processo isolado por sessão de microfone, sem arquivos de áudio ou porta TCP."""

    def __init__(self, arquivo, previa=False):
        self.arquivo = arquivo
        self.previa = previa
        self.processo = self.inicio = self.pendente = None
        self.fila = asyncio.Lock()
        self.falhou = False

    def ligar(self):
        if self.inicio is None:
            self.inicio = asyncio.create_task(self._abrir())

    def pronto(self):
        return (self.inicio is not None and self.inicio.done() and not self.falhou
                and self.processo is not None and self.processo.returncode is None)

    async def _abrir(self):
        try:
            modo = ["cpu", "--contexto", "224", "--sem-aquecimento"] if self.previa else [
                "gpu", "--contexto", "320"]
            flags = subprocess.CREATE_NO_WINDOW
            if self.previa:
                flags |= subprocess.BELOW_NORMAL_PRIORITY_CLASS
            self.processo = await asyncio.create_subprocess_exec(
                sys.executable, "-B", "-X", "utf8", str(_MOTOR), str(_PASTA / self.arquivo),
                str(_VULKAN), *modo, "--unico",
                "--prompt", VOCABULARIO,
                cwd=str(_VULKAN), creationflags=flags,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL)
            async with asyncio.timeout(15):
                if (await self.processo.stdout.readline()).strip() != b"OK":
                    raise RuntimeError("Falha ao inicializar o motor de voz.")
            _LOG.info("Legendas locais prontas." if self.previa else "Voz local pronta (Vulkan).")
        except Exception as erro:
            await self._desativar(erro)

    async def _desativar(self, erro):
        self.falhou = True
        _LOG.warning("Motor de %s indisponível (%s).", "legendas" if self.previa else "voz Vulkan",
                     type(erro).__name__)
        await self._encerrar()

    async def _encerrar(self):
        p, self.processo = self.processo, None
        if p is not None:
            p.stdin.close()
            if p.returncode is None:
                with suppress(ProcessLookupError):
                    p.kill()
            await p.wait()
        if self.pendente:
            await asyncio.gather(self.pendente, return_exceptions=True)
            self.pendente = None

    async def fechar(self):
        if self.inicio and not self.inicio.done():
            self.inicio.cancel()
            await asyncio.gather(self.inicio, return_exceptions=True)
        await self._encerrar()

    async def reconhecer(self, pcm):
        async with self.fila:
            if not self.pronto():
                return None
            try:
                async with asyncio.timeout(8):
                    # Uma pausa pode ter sido só uma vírgula. Sempre consumir
                    # a resposta descartada antes de enviar o próximo pedido.
                    if self.pendente:
                        await asyncio.shield(self.pendente)
                    p = self.processo
                    p.stdin.write(len(pcm).to_bytes(4, "little") + pcm)
                    self.pendente = asyncio.create_task(p.stdout.readline())
                    await p.stdin.drain()
                    linha = await asyncio.shield(self.pendente)
                    self.pendente = None
                    if not linha.endswith(b"\n"):
                        raise EOFError()
                    if linha == b"\0\n":
                        return None
                    return limpar(linha.decode("utf-8"))
            except Exception as erro:
                await self._desativar(erro)
                return None


class WhisperLocal:
    key_missing = False
    _reserva = None

    def __init__(self, modo="whisper"):
        self.arquivo, _, self.contexto, self.threads = MODELOS[modo]
        self.name = "whisper:" + self.arquivo[5:-4]
        self.gpu = None
        self.rascunho = None
        if modo == "small":
            if (os.getenv("SKYDIVE_VOZ_GPU") != "0" and _MOTOR.is_file()
                    and (_VULKAN / "ggml-vulkan-whisper.dll").is_file()):
                self.gpu = Acelerador(self.arquivo)
                if os.getenv("SKYDIVE_PREVIAS") != "0":
                    # Outra fila e prioridade baixa para não atrasar o texto
                    # definitivo caso a pessoa pare no meio de uma prévia.
                    self.rascunho = Acelerador(self.arquivo, previa=True)

    def ligar(self):
        if self.gpu:
            self.gpu.ligar()
        if self.rascunho:
            self.rascunho.ligar()

    async def parcial(self, pcm, taxa):
        if taxa != 16000 or not self.rascunho.pronto() or self.gpu.falhou:
            return ""
        return await self.rascunho.reconhecer(bytes(12800) + ajustar_volume(pcm)) or ""

    def preparar(self) -> None:
        """Chame no loop de áudio ao detectar voz. Não lê nem transmite áudio."""
        if self.gpu and self.gpu.pronto():
            return
        if self._reserva and not self._reserva[1].done():
            return
        # A CLI carrega os pesos antes de ler o WAV. Sobreponha o carregamento
        # à fala sem adiantar o reconhecimento nem cortar a última palavra.
        pronto = asyncio.get_running_loop().create_future()
        self._reserva = (pronto, asyncio.create_task(self._ler(self.contexto, pronto)))

    async def fechar(self) -> None:
        """Libera o reconhecimento preparado se o microfone for desligado."""
        if self.gpu:
            await self.gpu.fechar()
        if self.rascunho:
            await self.rascunho.fechar()
        await self._liberar_reserva()

    async def _liberar_reserva(self):
        reserva, self._reserva = self._reserva, None
        if reserva:
            _, tarefa = reserva
            tarefa.cancel()
            await asyncio.gather(tarefa, return_exceptions=True)

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        if rate != 16_000 or len(pcm) % 2:
            raise ValueError("O Whisper local espera PCM16 mono de 16 kHz.")
        if len(pcm) < 6_400 or not any(pcm):
            return ""
        pcm = ajustar_volume(pcm)
        if self.gpu and self.gpu.pronto():
            # Um pequeno intervalo neutro antes do áudio evita que o modelo
            # confunda a primeira sílaba de ordens curtas. Sem esperar no relógio.
            texto = await self.gpu.reconhecer(bytes(12800) + pcm)
            if texto is not None:
                return texto

        # O caminho de ida e volta é um par de pipes. Nenhum áudio ou texto
        # precisa de arquivo temporário, mesmo se a fala for cancelada.
        dados = io.BytesIO()
        with wave.open(dados, "wb") as wav:
            wav.setparams((1, 2, rate, 0, "NONE", ""))
            wav.writeframes(pcm)

        # Cada posição do encoder corresponde a 20 ms. Para comandos curtos,
        # economize CPU sem limitar frases mais longas à mesma janela.
        quadros = (len(pcm) + 639) // 640
        contexto = max(self.contexto, quadros + 100)
        if contexto == self.contexto and self._reserva:
            (pronto, tarefa), self._reserva = self._reserva, None
            if not tarefa.done() and not pronto.done():
                pronto.set_result(dados.getvalue())
                resultado = await tarefa
                if resultado is not None:
                    return resultado
        elif self._reserva:
            # Frases longas precisam da janela de contexto maior.
            await self._liberar_reserva()
        return await self._ler(contexto, dados.getvalue())

    async def _ler(self, contexto, entrada):
        try:
            proc = await asyncio.create_subprocess_exec(
                str(_CLI), "-m", self.arquivo, "-l", "pt", "-t", str(self.threads),
                "-ac", str(contexto if contexto < 1500 else 0),
                "-bs", "1", "-bo", "1", "-ng", "-nf", "-sns",
                "-np", "-nt", "-otxt", "-of", "-", "-f", "-",
                cwd=str(_PASTA), creationflags=subprocess.CREATE_NO_WINDOW,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            # Se apenas a preparação falhou, transcribe ainda pode rodar
            # normalmente assim que o WAV estiver disponível.
            if isinstance(entrada, asyncio.Future):
                return None
            raise
        try:
            if isinstance(entrada, asyncio.Future):
                try:
                    # Se o detector registrou apenas ruído, não mantenha o
                    # processo ocioso. Uma preparação serve só a uma frase.
                    async with asyncio.timeout(9):
                        entrada = await entrada
                except TimeoutError:
                    return None
            async with asyncio.timeout(15):
                texto, _ = await proc.communicate(entrada)
        except TimeoutError:
            raise RuntimeError("O Whisper local demorou para responder.") from None
        finally:
            # A etapa de voz também cancela as prévias ao terminar uma frase.
            if proc.returncode is None:
                with suppress(ProcessLookupError):
                    proc.kill()
                proc.stdin.close()
                await proc.wait()

        if proc.returncode:
            raise RuntimeError(f"O Whisper local falhou (código {proc.returncode}).")
        return limpar(texto.decode("utf-8"))
